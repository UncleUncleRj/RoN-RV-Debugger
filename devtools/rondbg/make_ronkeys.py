"""Write ronkeys.md: every hotkey of the running game (rvdbg keys), with the game's defaults beside the
ones this player's profile changed.

    python -P -E engine/make_ronkeys.py      (a game must be running: rvdbg start)

The rows come from the `keys` command twice: as JSON (key, mouse, mode, dep, name, display) and as text (the
"[needs ...]" selection of each row). The defaults come from the exe's KeyMap::default_keys (0xAEE4F0) and
KeyMap::default_mouse (0xAED630) arrays, one dword per key-map row (461 rows).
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
    """The keys command's output, with a line cap of 500 and the options in a (raises when the command fails)."""
    return subprocess.run([sys.executable, '-P', '-E', str(TOOL / 'rondbg.py'), '--max', '500', *a, 'keys'],
                          capture_output=True, text=True, encoding='utf-8', check=True).stdout


EXE = str(find_game() / 'riseofnations.exe')
rows = json.loads(_run('--json'))['data']['rows']
text_rows = [l for l in _run().splitlines()[1:] if l.startswith('  ')]
assert len(rows) == len(text_rows) == 461
pe = pefile.PE(EXE, fast_load=True)
base = pe.OPTIONAL_HEADER.ImageBase


def default_table(va, fmt):
    """The 461 dwords of a KeyMap default array at va."""
    raw = pe.get_data(va - base, 461 * 4)
    return [struct.unpack_from(fmt, raw, i * 4)[0] for i in range(461)]


default_keys, default_mouse = default_table(0xAEE4F0, '<I'), default_table(0xAED630, '<I')

groups, nokey, changed, unbound = {}, 0, 0, []
for i, (r, line) in enumerate(zip(rows, text_rows)):
    if r['name'] != line.split()[0]:
        raise SystemExit('order mismatch at %d' % i)
    # A dependent row (dep: the row it follows) takes that row's default key with its own modifier bits
    # (Shift, Ctrl, Alt: 0x70000) and that row's default mouse button.
    has_parent = 0 <= r['dep'] < 461
    key_default = ((default_keys[r['dep']] & 0xFFFF) | (default_keys[i] & 0x70000)) if has_parent else default_keys[i]
    mouse_default = default_mouse[r['dep']] if has_parent else default_mouse[i]
    if not r['key'] and not r['mouse']:
        nokey += 1
        if key_default & 0xFFFF or mouse_default:
            unbound.append('%s (default %s)' % (r['name'].replace('OPTION_', ''),
                                                key_text(key_default, mouse_default)))
        continue
    key = key_text(r['key'], r['mouse'])
    note = ''
    if (key_default, mouse_default) != (r['key'], r['mouse']):
        changed += 1
        note = ' (default %s)' % (key_text(key_default, mouse_default) if (key_default or mouse_default) else 'none')
    m = re.search(r'\[needs (.*)\]\s*$', line)
    needs = re.sub(r'^an? ', '', m.group(1)).replace(' selected', '') if m else ''
    display = r['display'] if r['display'].upper() != r['name'] else ''     # only when it differs from the row name
    name = r['name'].replace('OPTION_', '')
    item = '%s%s | %s%s' % (key, note, name, ' | ' + display if display else '')
    mode = MODES.get(r['mode'], 'mode %d' % r['mode'])
    groups.setdefault((mode, needs), []).append(item)

# sections: normal play first, then the build menu, then the other modes by name; within a mode "any selection"
# first, then the selections by name
rank = {'normal play': 0, 'build menu': 1}
order = sorted(groups, key=lambda g: (rank.get(g[0], 2), g[0], g[1] != '', g[1].lower()))
lines = [
    '# ronkeys: every RoN hotkey (EE, stock game, this profile)',
    'Line: `KEY | ROW | what the hotkey screen calls it`. A key works only in its section\'s menu and with its',
    'section\'s selection (a Temple, units, a Citizen): the same key means other things elsewhere.',
    'Press with `input.key({key: "KEY"})` in a run_code program (modifiers: `ctrl`, `shift`, `alt`), or',
    '`input.key({command: "ROW"})` when its table works.',
    'Build-menu keys need the build menu open (Citizen selected, then B). "(default X)" = this PC\'s profile changed it.',
    '%d rows with a key; %d rows have none (not listed); %d differ from the game\'s defaults.' % (
        461 - nokey, nokey, changed), 'Unbound by this profile: ' + ('; '.join(unbound) or 'none') + '.', '']
for g in order:
    lines.append('## %s%s (%d)' % (g[0], ', with ' + g[1] + ' selected' if g[1] else ', any selection', len(groups[g])))
    lines.extend('- ' + it for it in groups[g])
    lines.append('')
open(OUT, 'w', encoding='utf-8', newline='\r\n').write('\n'.join(lines))
print('wrote', OUT, 'groups', {g: len(v) for g, v in groups.items()}, 'changed', changed, 'nokey', nokey)
