"""Write ronkeys.md: every hotkey of the running game (rvdbg keys), with the game's defaults beside the
ones this player's profile changed.

    python -P -E engine/make_ronkeys.py      (a game must be running: rvdbg start)
"""
import json, re, struct, subprocess, sys
from pathlib import Path
import pefile

TOOL = Path(__file__).resolve().parent
OUT = TOOL / 'ronkeys.md'
sys.path.insert(0, str(TOOL))
from common import find_game  # noqa: E402
from interfaceops import key_text, MODES  # noqa: E402

def _run(*a):
    return subprocess.run([sys.executable, '-P', '-E', str(TOOL / 'rondbg.py'), '--max', '500', *a, 'keys'],
                          capture_output=True, text=True, encoding='utf-8', check=True).stdout

EXE = str(find_game() / 'riseofnations.exe')
rows = json.loads(_run('--json'))['data']['rows']
txt = [l for l in _run().splitlines()[1:] if l.startswith('  ')]
assert len(rows) == len(txt) == 461
pe = pefile.PE(EXE, fast_load=True)
base = pe.OPTIONAL_HEADER.ImageBase
def arr(va, fmt):
    raw = pe.get_data(va - base, 461 * 4)
    return [struct.unpack_from(fmt, raw, i * 4)[0] for i in range(461)]
dkeys, dmouse = arr(0xAEE4F0, '<I'), arr(0xAED630, '<I')

groups, nokey, changed, unbound = {}, 0, 0, []
for i, (r, line) in enumerate(zip(rows, txt)):
    if r['name'] != line.split()[0]:
        raise SystemExit('order mismatch at %d' % i)
    dep = 0 <= r['dep'] < 461
    dk = ((dkeys[r['dep']] & 0xFFFF) | (dkeys[i] & 0x70000)) if dep else dkeys[i]
    dm = dmouse[r['dep']] if dep else dmouse[i]
    if not r['key'] and not r['mouse']:
        nokey += 1
        if dk & 0xFFFF or dm:
            unbound.append('%s (default %s)' % (r['name'].replace('OPTION_', ''), key_text(dk, dm)))
        continue
    k = key_text(r['key'], r['mouse'])
    note = ''
    if (dk, dm) != (r['key'], r['mouse']):
        changed += 1
        note = ' (default %s)' % (key_text(dk, dm) if (dk or dm) else 'none')
    m = re.search(r'\[needs (.*)\]\s*$', line)
    needs = re.sub(r'^an? ', '', m.group(1)).replace(' selected', '') if m else ''
    disp = r['display'] if r['display'].upper() != r['name'] else ''
    name = r['name'].replace('OPTION_', '')
    item = '%s%s | %s%s' % (k, note, name, ' | ' + disp if disp else '')
    mode = MODES.get(r['mode'], 'mode %d' % r['mode'])
    groups.setdefault((mode, needs), []).append(item)

rank = {'normal play': 0, 'build menu': 1}
order = sorted(groups, key=lambda g: (rank.get(g[0], 2), g[0], g[1] != '', g[1].lower()))
L = ['# ronkeys: every RoN hotkey (EE, stock game, this profile)',
     'Line: `KEY | ROW | what the hotkey screen calls it`. A key works only in its section\'s menu and with its',
     'section\'s selection (a Temple, units, a Citizen): the same key means other things elsewhere.',
     'Press with `rvdbg key <KEY>` (modifiers: `--ctrl --shift --alt`); `key --command ROW` when its table works.',  # app mode
     'Build-menu keys need the build menu open (Citizen selected, then B). "(default X)" = this PC\'s profile changed it.',
     '%d rows with a key; %d rows have none (not listed); %d differ from the game\'s defaults.' % (
         461 - nokey, nokey, changed), 'Unbound by this profile: ' + ('; '.join(unbound) or 'none') + '.', '']
for g in order:
    L.append('## %s%s (%d)' % (g[0], ', with ' + g[1] + ' selected' if g[1] else ', any selection', len(groups[g])))
    L.extend('- ' + it for it in groups[g])
    L.append('')
open(OUT, 'w', encoding='utf-8', newline='\r\n').write('\n'.join(L))
print('wrote', OUT, 'groups', {g: len(v) for g, v in groups.items()}, 'changed', changed, 'nokey', nokey)
