r"""Masses of units in an unattended match: spawn them, then measure how the game keeps up.

    python -P -E devtools/unit-stress/stress.py run --players 2 --per-player 500 [--unit Pikemen]
        [--fight] [--seconds 30] [--settle 20] [--front] [--keep]
    python -P -E devtools/unit-stress/stress.py matrix [--seconds 30]
    python -P -E devtools/unit-stress/stress.py census [--players 8]

RON_DIR names the stand-in game folder (devtools/game-mirror), as for rondbg; the folder's exe decides
2 or 4 GB (`mirror.py make --laa`). `run` starts a match through rondbg (autostart, -automation,
windowed, muted, Steam kept out), gives every player its units at its starting place with the script
function create_unit_in_group (console `eval`; 30% of the way from the starting spot to the map's
centre, since units made on the spot itself cost the player a building), lets them settle, or with
--fight sends every group to
the map's centre (group_attack_to_order), then measures for --seconds: simulation steps a second
(`count Game::do_frame`) and the process's memory. With --front it also counts pictures a second
(`count Scene::render`) while the window is in front: the game draws nothing behind other windows, so
--front takes focus (tell the person at the PC first). It prints one JSON line and writes stress.json into the
rondbg run folder. Elimination and victory are set to Conquest: under the Capital rule an army spawned
beside an enemy capital takes it, the match is decided, and autostart then quits the program.

Script functions count players from 1 (`who` 1 is the object table's player 0).

The band is the pass mark: good = full speed (at least 14.5 steps a
second) with at least 30 pictures a second; acceptable = at least half speed (7.5 steps) with at least
10 pictures; anything slower, or a crash, is rethink. Without --front the picture rate is unknown and
only the speed counts.

`census` attaches to the running game with Frida and counts, per player, the unit places below the
mark that are in use, held (dead less than hold_frames ago), linked (dead but still in a squad's
chain, so find_free skips them), free, and the room left: free places plus the places above the mark.
"""
import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
RONDBG = HERE.parent / 'rondbg' / 'rondbg.py'
RUNS = next((p / 'decomp' / 'ron-ee-6674863f' / 'runs' for p in HERE.parents     # the RoN workspace above,
             if (p / 'decomp' / 'ron-ee-6674863f').is_dir()),                     # as rondbg's common.py
            HERE.parents[1] / 'decomp' / 'ron-ee-6674863f' / 'runs')

FULL_SPEED, HALF_SPEED = 14.5, 7.5     # steps a second; the game makes 15 at Normal speed
GOOD_FPS, MIN_FPS = 30, 10
SOLDIERS = {'Pikemen': 3, 'Hoplites': 3, 'Knight': 1, 'Light Cavalry': 1}

# the exe's own addresses (rebased in the census script)
OBJECTS_VA = 0x00C0AB70        # ?objects@@3VObjects@@A
OBJ_END_VA = 0x00CAB2F0        # ?obj_end@@3PAHA: int[3], [0] = the end of the unit range


def classify(steps, fps):
    if (fps is not None and fps < MIN_FPS) or steps < HALF_SPEED:
        return 'rethink'
    if steps >= FULL_SPEED and (fps is None or fps >= GOOD_FPS):
        return 'good'
    return 'acceptable'


def value_of(line):
    """The integer after '=' in one of rondbg's `get` lines (decimal or 0x hex), or None."""
    m = re.search(r'=\s*(-?0x[0-9A-Fa-f]+|-?\d+)', line)
    return int(m.group(1), 0) if m else None


def live_of(line):
    """The live address rondbg prints after '@' in a `get` line, or None."""
    m = re.search(r'@0x([0-9A-Fa-f]+)', line)
    return int(m.group(1), 16) if m else None


def setup_overrides(players, ai_only=False, difficulty='Easiest', resources='Standard', techs='Medieval Age',
                    limit='200'):
    """autostart.ini [DEFAULT] options for a free-for-all of `players`: player 0 the (idle) human, or
    with ai_only a computer player too."""
    s = {'numberofplayers': str(players - 1), 'mapsizes': 'Huge (7/8-player)',  # far from enemy cities
         'mapstyles': '#ICON91Great Sahara', 'gamestyles': 'Survival of the Fittest', 'gamerules': 'Custom',
         'gamespeeds': 'Normal', 'difficulties': difficulty, 'startingtechs': techs,
         'startingresources': resources, 'poplimits': limit, 'revealmaps': 'Normal',
         'eliminations': 'Conquest', 'victories': 'Conquest'}
    for i in range(players):
        s['PLAYER%d_IS_HUMAN' % i] = '1' if i == 0 and not ai_only else '0'
        s['PLAYER%d_TRIBE' % i] = 'Random'
        s['PLAYER%d_WHO' % i] = str(i)
        s['PLAYER%d_HANDICAP' % i] = 'Standard'
        s['PLAYER%d_NAME' % i] = 'Player %d' % (i + 1)
    return s


def rondbg(*args, timeout=600):
    """One rondbg command with --json; its reply's data. Retries while an old daemon is exiting."""
    cmd = [sys.executable, '-P', '-E', str(RONDBG), '--json'] + [str(a) for a in args]
    for attempt in range(4):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding='utf-8',
                           errors='replace')
        text = r.stdout.strip()
        reply = None
        if '{' in text:
            try:
                reply = json.loads(text[text.index('{'):])
            except ValueError:
                reply = None
        problem = (r.stdout + r.stderr) if reply is None else ('' if reply.get('ok') else str(reply))
        if not problem:
            return reply.get('data') or {}
        if 'run the command again' in problem and attempt < 3:
            time.sleep(2)
            continue
        raise RuntimeError('rondbg %s: %s' % (' '.join(str(a) for a in args), problem.strip()[-500:]))


def lines(data):
    return data.get('lines') or []


def get_int(path):
    out = lines(rondbg('get', path))
    return value_of(out[0]) if out else None


def console_eval(expr):
    """A script expression through the developer console's eval; the first line it prints."""
    out = lines(rondbg('console', 'eval ' + expr, '--allow-sim'))
    return out[0].strip() if out else ''


def exe_is_laa(exe):
    """The exe carries the 4 GB (LAA) flag."""
    b = Path(exe).read_bytes()[:0x400]
    pe = int.from_bytes(b[0x3C:0x40], 'little')
    return bool(int.from_bytes(b[pe + 22:pe + 24], 'little') & 0x20)


def memory_mb(pid, laa=False):
    """(private bytes, address space in use), in MB; None where Windows refuses. The address space
    counted ends at 2 GB, or 4 GB with the LAA flag: Windows reserves 2-4 GB in a 32-bit process
    without the flag, out of its reach."""
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    h = k32.OpenProcess(0x0400 | 0x0010, False, pid)  # QUERY_INFORMATION | VM_READ
    if not h:
        return None, None

    class PMC(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ('PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                                           'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                                           'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage',
                                           'PrivateUsage')]

    class MBI(ctypes.Structure):
        _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p),
                    ('AllocationProtect', wintypes.DWORD), ('PartitionId', wintypes.WORD),
                    ('RegionSize', ctypes.c_size_t), ('State', wintypes.DWORD), ('Protect', wintypes.DWORD),
                    ('Type', wintypes.DWORD)]

    try:
        pmc = PMC()
        pmc.cb = ctypes.sizeof(pmc)
        k32.K32GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD)
        private = round(pmc.PrivateUsage / 2 ** 20, 1) if k32.K32GetProcessMemoryInfo(
            h, ctypes.byref(pmc), pmc.cb) else None
        k32.VirtualQueryEx.argtypes = (wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t)
        k32.VirtualQueryEx.restype = ctypes.c_size_t
        used, at, mbi = 0, 0, MBI()
        top = 1 << (32 if laa else 31)
        while at < top and k32.VirtualQueryEx(h, ctypes.c_void_p(at), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            if mbi.State != 0x10000:  # anything but MEM_FREE, clipped at the top
                used += min((mbi.BaseAddress or 0) + mbi.RegionSize, top) - (mbi.BaseAddress or 0)
            at = (mbi.BaseAddress or 0) + mbi.RegionSize
        return private, round(used / 2 ** 20, 1)
    finally:
        k32.CloseHandle(h)


CENSUS_JS = r"""
rpc.exports = {
  census(players, objectsVa, objEndVa) {
    const m = Process.getModuleByName('riseofnations.exe');
    const at = va => m.base.add(va - 0x400000);
    const objs = at(objectsVa), unitEnd = at(objEndVa).readS32();
    const out = [];
    for (let p = 0; p < players; p++) {
      const list = objs.add(0x4 + p * 0x1C + 0x10).readPointer();
      const mark = objs.add(0x15C + 4 * p).readS32();
      let inUse = 0, held = 0, linked = 0, free = 0, empty = 0;
      for (let i = 0; i < mark; i++) {
        const o = list.add(i * 4).readPointer();
        if (o.isNull()) { empty++; continue; }
        if (o.add(8).readU8() & 1) inUse++;
        else if (o.add(0x32).readU16() !== 0) held++;
        else if (o.add(0x8E).readS16() >= 0) linked++;
        else free++;
      }
      out.push({player: p, mark: mark, in_use: inUse, held: held, linked_dead: linked, free: free,
                empty: empty, unit_end: unitEnd, room: free + unitEnd - mark});
    }
    return out;
  }
};
"""


def census(pid, players):
    import frida  # user site (python -P -E)
    session = frida.attach(pid)
    try:
        script = session.create_script(CENSUS_JS)
        script.load()
        return script.exports_sync.census(players, OBJECTS_VA, OBJ_END_VA)
    finally:
        session.detach()


def ended_how(run_name):
    """'crash' or 'exit' from the run's last detached event, or None while the game runs."""
    ev_file = RUNS / run_name / 'events.jsonl'
    try:
        for line in reversed(ev_file.read_text(encoding='utf-8', errors='replace').splitlines()):
            if '"detached"' in line:
                return 'crash' if json.loads(line).get('crash') else 'exit'
    except OSError:
        pass
    return None


def run(players, per_player, unit='Pikemen', fight=False, seconds=30, settle=20, front=False, keep=False,
        soldiers=None):
    mirror = os.environ.get('RON_DIR')
    if not mirror:
        raise SystemExit('stress: set RON_DIR to a stand-in game folder (devtools/game-mirror)')
    soldiers = soldiers or SOLDIERS.get(unit, 1)
    sets = []
    for k, v in setup_overrides(players).items():
        sets += ['--set', '%s=%s' % (k, v)]
    st = launch(sets)
    pid, run_name = st['pid'], st['run']
    result = {'players': players, 'per_player': per_player, 'unit': unit, 'fight': fight, 'run': run_name}
    try:
        size = int(console_eval('get_map_size()'))
        centre = size // 2
        t0 = time.time()
        for who in range(1, players + 1):
            sx = int(console_eval('get_starting_loc_x(%d)' % who))
            sy = int(console_eval('get_starting_loc_y(%d)' % who))
            if sx < 0 or sy < 0:
                sx = sy = centre
            # not on the starting spot itself: units made there cost the player a building or its city
            # (Leader::lost_a_city, then defeat); 30% of the way to the centre does not
            sx, sy = sx + (centre - sx) * 3 // 10, sy + (centre - sy) * 3 // 10
            while True:
                mark = get_int('objects.unit_mark[%d]' % (who - 1))
                left = (per_player - mark) // soldiers
                if left <= 0:
                    break
                console_eval('create_unit_in_group(%d, %d, %d, "%s", %d)'
                             % (who, sx, sy, unit, min(left, 150 // soldiers)))
                if get_int('objects.unit_mark[%d]' % (who - 1)) == mark:
                    result['spawn_stopped'] = {'player': who - 1, 'mark': mark}
                    break
        result['spawn_s'] = round(time.time() - t0, 1)
        if fight:
            for who in range(1, players + 1):
                console_eval('group_attack_to_order(%d, %d, %d)' % (who, centre, centre))
        time.sleep(settle)
        c = rondbg('count', 'Game::do_frame', '--for', seconds, timeout=seconds + 180)
        result['steps_per_s'] = round(c['counts']['Game::do_frame'] / seconds, 2)
        result['fps'] = None
        if front:
            rondbg('window', 'front')
            time.sleep(3)
            f = rondbg('count', 'Game::do_frame', 'Scene::render', '--for', 10, timeout=200)
            result['steps_front'] = round(f['counts']['Game::do_frame'] / 10, 2)
            result['fps'] = round(f['counts']['Scene::render'] / 10, 1)
            rondbg('window', 'back')
        result['marks'] = [get_int('objects.unit_mark[%d]' % p) for p in range(players)]
        result['objects'] = sum(result['marks'])
        try:
            result['in_use'] = sum(row['in_use'] for row in census(pid, players))
        except Exception as e:  # the census is a bonus; frida may refuse
            result['census_error'] = str(e)[-200:]
        result['laa'] = exe_is_laa(Path(mirror) / 'riseofnations.exe')
        result['private_mb'], result['address_mb'] = memory_mb(pid, result['laa'])
        steps = result.get('steps_front', result['steps_per_s'])
        result['band'] = classify(steps, result['fps'])
    except (RuntimeError, KeyError, ValueError) as e:
        result['error'] = str(e)[-300:]
        result['ended'] = ended_how(run_name)
        result['band'] = 'rethink' if result['ended'] == 'crash' else 'unknown'
    finally:
        if not keep:
            try:
                rondbg('stop', timeout=120)
            except RuntimeError:
                pass
    try:
        (RUNS / run_name / 'stress.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
    except OSError:
        pass
    return result


def reference(players=8, minutes=10, limit='200'):
    """Computer players only (Toughest, infinite resources, limit 200), no spawning: a sample of steps a
    second every minute, then the marks, units in use and memory."""
    mirror = os.environ.get('RON_DIR')
    sets = []
    for k, v in setup_overrides(players, ai_only=True, difficulty='Toughest', resources='Infinite',
                                techs='Ancient Age', limit=limit).items():
        sets += ['--set', '%s=%s' % (k, v)]
    st = launch(sets)
    pid, run_name = st['pid'], st['run']
    rows = []
    try:
        for minute in range(1, minutes + 1):
            time.sleep(40)
            c = rondbg('count', 'Game::do_frame', '--for', 20, timeout=200)
            row = {'minute': minute, 'run': run_name, 'frame': rondbg('status')['game']['frame'],
                   'steps_per_s': round(c['counts']['Game::do_frame'] / 20, 2),
                   'marks': [get_int('objects.unit_mark[%d]' % p) for p in range(players)]}
            row['private_mb'], row['address_mb'] = memory_mb(pid, exe_is_laa(Path(mirror) / 'riseofnations.exe'))
            try:
                row['in_use'] = sum(r['in_use'] for r in census(pid, players))
            except Exception as e:
                row['census_error'] = str(e)[-200:]
            rows.append(row)
            yield row
    except (RuntimeError, KeyError, TypeError) as e:
        yield {'run': run_name, 'error': str(e)[-300:], 'ended': ended_how(run_name)}
    finally:
        try:
            rondbg('stop', timeout=120)
        except RuntimeError:
            pass
        try:
            (RUNS / run_name / 'stress.json').write_text(json.dumps(rows, indent=1), encoding='utf-8')
        except OSError:
            pass


LEADERS_VA, LEADER_SIZE = 0x00E3A390, 0x6EEC     # ?leaders: one LeaderData per player
POP_CAP = 0x7E4                                  # LeaderData pop_cap (a plain int)
UNIT_END_IMM_VA = 0x0065E12E                     # Objects::init_unit's push 0x7D0: the unit range end
CHECK_POPULATION = '?check_population@LeaderData@@QBEHW4TypeIndex@@@Z'
QUEUE_UP = '?queue_up@Build@@QAEHW4TypeIndex@@H@Z'
FINISHED = '?finished@Build@@UAEHW4TypeIndex@@@Z'
SWAP_TEAM = '?swap_team@Unit@@UAEHH@Z'


def launch(sets, tries=3):
    """A fresh daemon and an autostarted match with these --set arguments; the game's status. A start or
    status that reached a daemon on its way out is tried again; a game that died while starting is not."""
    mirror = os.environ.get('RON_DIR')
    if not mirror:
        raise SystemExit('stress: set RON_DIR to a stand-in game folder (devtools/game-mirror)')
    marker = Path(mirror) / 'plugins' / '.start-marker'
    for attempt in range(tries):
        if marker.exists():
            marker.unlink()  # a start that never drew the menu leaves it, and the next start loads no plugins
        rondbg('shutdown')
        try:
            # --no-draw: headless (nothing drawn), so every run measures its speed the same way
            rondbg('start', '--autostart', '--switch=-automation', '--unpause', '--no-draw', *sets)
            st = rondbg('status').get('game')
            if not st or not st.get('pid'):
                raise RuntimeError('rondbg status: no game after start')
            return st
        except RuntimeError as e:
            if attempt == tries - 1 or 'run the command again' not in str(e):
                raise
            print('  (the daemon was exiting; starting again)', flush=True)
            time.sleep(10)


def start_match(players, **opts):
    """A fresh match through rondbg: (pid, run name, centre, {who: spawn (x, y)})."""
    sets = []
    for k, v in setup_overrides(players, **opts).items():
        sets += ['--set', '%s=%s' % (k, v)]
    st = launch(sets)
    centre = int(console_eval('get_map_size()')) // 2
    spots = {}
    for who in range(1, players + 1):
        sx, sy = int(console_eval('get_starting_loc_x(%d)' % who)), int(console_eval('get_starting_loc_y(%d)' % who))
        if sx < 0 or sy < 0:
            sx = sy = centre
        spots[who] = (sx + (centre - sx) * 3 // 10, sy + (centre - sy) * 3 // 10)
    return st['pid'], st['run'], centre, spots


def read(addr, typ='int'):
    """A value at a live address."""
    return value_of(lines(rondbg('get', '@0x%X:%s' % (addr, typ)))[0])


def read_va(va, typ='int'):
    """A value at an exe address (rebased by rondbg)."""
    return value_of(lines(rondbg('get', 'va:0x%X:%s' % (va, typ)))[0])


def obj_ptr(p, i):
    """objects.lists[p].list[i]: the Object* at place i of player p (0 when empty)."""
    lst = value_of(lines(rondbg('get', 'objects.lists[%d].list' % p))[0])
    return read(lst + 4 * i) & 0xFFFFFFFF


def call(fn, *args):
    """A game function on the main thread through rondbg; its return value."""
    vals = [('0x%X' % a) if isinstance(a, int) and a > 0xFFFF else str(a) for a in args]
    return rondbg('call', fn, *vals, '--allow-write')['ret']


def check_room(seconds=30):
    """Full-list safety on the human player (player 0) of a 2-player match: its list is
    filled with one-number units to 2000 - k and its population cap raised, so that only the list can say
    no; then a 3-soldier squad is made whole or not at all, check_population and Build::finished say no
    when it does not fit, a queued job waits, a swap onto the full player is refused with the unit kept,
    and the game keeps its speed. Prints PASS/FAIL lines; returns the number of failures."""
    fails = []

    def check(name, ok, detail=''):
        if not ok:
            fails.append(name)
        print(('PASS ' if ok else 'FAIL ') + name + ((': ' + detail) if detail else ''), flush=True)

    pid, run_name, centre, spots = start_match(2)
    print('run', run_name, flush=True)
    sx, sy = spots[1]
    end = read_va(UNIT_END_IMM_VA)

    def mark():
        return get_int('objects.unit_mark[0]')

    leader0 = live_of(lines(rondbg('get', 'va:0x%X:int' % LEADERS_VA))[0])

    def lift_pop_cap():
        rondbg('set', '@0x%X:int' % (leader0 + POP_CAP), '100000', '--allow-write')

    try:
        # a Pikemen squad for its type, a barracks, an enemy Pikemen squad to swap (3 numbers)
        m0 = mark()
        console_eval('create_unit_in_group(1, %d, %d, "Pikemen", 1)' % (sx, sy))
        pike = read(read(obj_ptr(0, m0) + 0x18) + 0x4)
        console_eval('create_building(1, %d, %d, "Barracks")' % (sx + 8, sy + 8))
        barracks = obj_ptr(0, get_int('objects.build_mark[0]') - 1)
        em = get_int('objects.unit_mark[1]')
        console_eval('create_unit_in_group(2, %d, %d, "Pikemen", 1)' % spots[2])
        enemy = obj_ptr(1, em)
        print('pikemen type %d, barracks 0x%X, enemy captain 0x%X, unit end %d' % (pike, barracks, enemy, end),
              flush=True)
        while mark() < end - 5:
            console_eval('create_unit_in_group(1, %d, %d, "Knight", %d)' % (sx, sy, min(150, end - 5 - mark())))
        # a job queued while there is room; the list then fills before it is trained
        lift_pop_cap()
        rq = call(QUEUE_UP, barracks, pike, 0)
        queued0 = read(barracks + 0x88)
        print('queue_up returned %s, queued %s, barracks flags 0x%X' % (rq, queued0, read(barracks + 8, 'uchar')),
              flush=True)
        console_eval('create_unit_in_group(1, %d, %d, "Knight", 3)' % (sx, sy))
        rows = census(pid, 1)
        check('job queued, then the list filled to end - 2', queued0 >= 1 and mark() == end - 2 and
              rows[0]['room'] == 2, 'queued %s, %s' % (queued0, json.dumps(rows[0])))

        def full_list_checks(k):
            lift_pop_cap()
            before = mark()
            console_eval('create_unit_in_group(1, %d, %d, "Pikemen", 1)' % (sx, sy))
            check('k=%d: no partial squad' % k, mark() == before, 'mark %d -> %d' % (before, mark()))
            lift_pop_cap()
            r = call(CHECK_POPULATION, leader0, pike)
            check('k=%d: check_population says no' % k, int(r) == 1, 'returned %s' % r)
            lift_pop_cap()
            before = mark()
            r = call(FINISHED, barracks, pike)
            check('k=%d: Build::finished waits' % k, int(r) == 0 and mark() == before,
                  'returned %s, mark %d -> %d' % (r, before, mark()))
            r = call(SWAP_TEAM, enemy, 0)
            kept = read(enemy + 8, 'uchar') & 1 == 1 and read(enemy + 9, 'uchar') == 1
            check('k=%d: swap of a squad refused, squad kept' % k, int(r) == -1 and kept,
                  'returned %s, kept %s' % (r, kept))

        full_list_checks(2)
        for _ in range(8):  # longer than the job's training time; the cap kept up
            time.sleep(5)
            lift_pop_cap()
        queued = read(barracks + 0x88)
        check('k=2: the queued job waits, nothing made', queued >= 1 and mark() == end - 2,
              'queued %s, mark %d' % (queued, mark()))
        console_eval('create_unit_in_group(1, %d, %d, "Knight", 1)' % (sx, sy))
        full_list_checks(1)
        # three slots freed below the mark: three Knights handed to player 1 (a swap closes the old unit at
        # once, with the normal 30-frame hold; a killed unit's slot stays held while its corpse lasts)
        killed = []
        for i in range(end - 1, 0, -1):
            o = obj_ptr(0, i)
            if o and read(o + 8, 'uchar') & 1 and read(read(o + 0x18) + 0x4) != pike:
                killed.append((i, call(SWAP_TEAM, o, 1)))
                if len(killed) == 3:
                    break
        print('handed over', killed, flush=True)
        for _ in range(30):
            time.sleep(1)
            if census(pid, 1)[0]['room'] >= 3:
                break
        print('after the hand-over', json.dumps(census(pid, 1)[0]), flush=True)
        lift_pop_cap()
        before = census(pid, 1)[0]['in_use']
        console_eval('create_unit_in_group(1, %d, %d, "Pikemen", 1)' % (sx, sy))
        after = census(pid, 1)[0]['in_use']
        check('k=3: a whole squad', after - before == 3, 'in use %d -> %d' % (before, after))
        c = rondbg('count', 'Game::do_frame', '--for', seconds, timeout=seconds + 180)
        steps = round(c['counts']['Game::do_frame'] / seconds, 2)
        check('speed on a full list', classify(steps, None) != 'rethink', '%s steps a second' % steps)
    finally:
        try:
            rondbg('stop', timeout=120)
        except RuntimeError:
            pass
    print('%d failure(s)' % len(fails), flush=True)
    return len(fails)


ISSUE_UNQUEUE = '?issue_unqueue@UnitOut@@QBEXXZ'


def check_uid():
    """The serial-number compare: the human player's object counter is set just below
    0x8000, Knights are made across it, and an unqueue command is issued for one on each side
    (UnitOut::issue_unqueue, which goes through the command queue to CommandPackage::process_unqueue);
    a background trace of Unit::action_unqueue shows which of them the command reached. Prints PASS/FAIL
    lines; returns the number of failures."""
    fails = []

    def check(name, ok, detail=''):
        if not ok:
            fails.append(name)
        print(('PASS ' if ok else 'FAIL ') + name + ((': ' + detail) if detail else ''), flush=True)

    pid, run_name, centre, spots = start_match(2)
    print('run', run_name, flush=True)
    sx, sy = spots[1]
    try:
        rondbg('set', 'objects.obj_ctr[0]', '0x7FF0', '--allow-write')
        m0 = get_int('objects.unit_mark[0]')
        console_eval('create_unit_in_group(1, %d, %d, "Knight", 20)' % (sx, sy))
        knights = [obj_ptr(0, i) for i in range(m0, get_int('objects.unit_mark[0]'))]
        uids = {k: read(k + 0x30, 'ushort') & 0xFFFF for k in knights}
        high = [k for k in knights if uids[k] >= 0x8000]
        low = [k for k in knights if uids[k] < 0x8000]
        check('knights on both sides of 0x8000', bool(high and low),
              ' '.join('%04X' % uids[k] for k in knights))
        if not (high and low):
            return len(fails)
        a, b = high[-1], low[0]
        cmd = [sys.executable, '-P', '-E', str(RONDBG), '--json', '--max', '200', 'trace', 'Unit::action_unqueue',
               '--n', '200', '--for', '12']
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                                errors='replace')
        time.sleep(2)
        call(ISSUE_UNQUEUE, b)
        call(ISSUE_UNQUEUE, a)
        out = proc.communicate(timeout=120)[0]
        seen = out.lower()
        check('a uid below 0x8000 gets its command (uid %04X)' % uids[b], ('this=0x%x' % b) in seen)
        check('a uid past 0x8000 gets its command (uid %04X)' % uids[a], ('this=0x%x' % a) in seen)
    finally:
        try:
            rondbg('stop', timeout=120)
        except RuntimeError:
            pass
    print('%d failure(s)' % len(fails), flush=True)
    return len(fails)


OBJ_BASE_VA, OBJ_END_VA = 0x00CAB2FC, 0x00CAB2F0  # ?obj_base@@3PAHA / ?obj_end@@3PAHA: int[3] each


def set_plugin_ini(section, key, value):
    """Set a key in the stand-in folder's plugins/RON Revived/ron_camera.ini (CRLF kept); False when
    there is no plugin there."""
    path = Path(os.environ.get('RON_DIR', '')) / 'plugins' / 'RON Revived' / 'ron_camera.ini'
    if not path.exists():
        return False
    raw = path.read_bytes()
    nl = b'\r\n' if b'\r\n' in raw else b'\n'
    rows = raw.split(nl)
    head = ('[%s]' % section).encode()
    start = rows.index(head)
    stop = next((j for j in range(start + 1, len(rows)) if rows[j].startswith(b'[')), len(rows))
    kv = ('%s=%s' % (key, value)).encode()
    for j in range(start + 1, stop):
        if rows[j].split(b'=', 1)[0].strip() == key.encode():
            rows[j] = kv
            break
    else:
        k = stop
        while k > start + 1 and not rows[k - 1].strip():
            k -= 1
        rows.insert(k, kv)
    path.write_bytes(nl.join(rows))
    return True


def check_big(size=2100):
    """The bigger unit list, forced on with N = `size` through the plugin's [debug] keys:
    the range tables, num_objects and the code's unit range end follow N, buildings get numbers from N,
    and a player takes units past 2000. Prints PASS/FAIL lines; returns the number of failures."""
    fails = []

    def check(name, ok, detail=''):
        if not ok:
            fails.append(name)
        print(('PASS ' if ok else 'FAIL ') + name + ((': ' + str(detail)) if detail != '' else ''), flush=True)

    if not (set_plugin_ini('debug', 'big_unit_list_force', 1) and set_plugin_ini('debug', 'big_unit_list_size', size)):
        print('FAIL no plugin in the stand-in folder', flush=True)
        return 1
    try:
        pid, run_name, centre, spots = start_match(2)
        print('run', run_name, flush=True)
        base = [read_va(OBJ_BASE_VA + 4 * k) for k in range(3)]
        end = [read_va(OBJ_END_VA + 4 * k) for k in range(3)]
        check('obj_base = {0, N, N+1000}', base == [0, size, size + 1000], base)
        check('obj_end = {N, N+1000, N+1000}', end == [size, size + 1000, size + 1000], end)
        check('num_objects = N+1000', get_int('game.num_objects') == size + 1000, get_int('game.num_objects'))
        check('unit range end in the code = N', read_va(UNIT_END_IMM_VA) == size, read_va(UNIT_END_IMM_VA))
        marks = [get_int('objects.build_mark[%d]' % p) for p in range(2)]
        check('buildings numbered from N', all(m >= size for m in marks), marks)
        sx, sy = spots[1]
        while True:
            m = get_int('objects.unit_mark[0]')
            if m >= 2050:
                break
            console_eval('create_unit_in_group(1, %d, %d, "Knight", %d)' % (sx, sy, min(150, 2050 - m)))
            if get_int('objects.unit_mark[0]') == m:
                break
        row = census(pid, 1)[0]
        check('units past 2000', row['mark'] >= 2050 and row['in_use'] > 2000, json.dumps(row))
        c = rondbg('count', 'Game::do_frame', '--for', 10, timeout=200)
        check('the game runs on', c['counts']['Game::do_frame'] > 100, c['counts']['Game::do_frame'])
    finally:
        try:
            rondbg('stop', timeout=120)
        except RuntimeError:
            pass
        set_plugin_ini('debug', 'big_unit_list_force', 0)
        set_plugin_ini('debug', 'big_unit_list_size', 0)
    print('%d failure(s)' % len(fails), flush=True)
    return len(fails)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run')
    r.add_argument('--players', type=int, required=True)
    r.add_argument('--per-player', type=int, required=True)
    r.add_argument('--unit', default='Pikemen')
    r.add_argument('--soldiers', type=int)
    r.add_argument('--fight', action='store_true')
    r.add_argument('--seconds', type=int, default=30)
    r.add_argument('--settle', type=int, default=20)
    r.add_argument('--front', action='store_true')
    r.add_argument('--keep', action='store_true')
    m = sub.add_parser('matrix')
    m.add_argument('--seconds', type=int, default=30)
    f = sub.add_parser('reference')
    f.add_argument('--players', type=int, default=8)
    f.add_argument('--minutes', type=int, default=10)
    f.add_argument('--limit', default='200', help='the Population choice, as autostart.ini names it')
    k = sub.add_parser('check-room')
    k.add_argument('--seconds', type=int, default=30)
    sub.add_parser('check-uid')
    g = sub.add_parser('check-big')
    g.add_argument('--size', type=int, default=2100)
    c = sub.add_parser('census')
    c.add_argument('--players', type=int, default=8)
    a = ap.parse_args()
    if a.cmd == 'run':
        print(json.dumps(run(a.players, a.per_player, a.unit, a.fight, a.seconds, a.settle, a.front, a.keep,
                             a.soldiers)))
    elif a.cmd == 'matrix':
        for players in (2, 4, 8):
            for per_player in (500, 1000, 1990):
                for fight in (False, True):
                    print(json.dumps(run(players, per_player, fight=fight, seconds=a.seconds)), flush=True)
    elif a.cmd == 'check-room':
        sys.exit(1 if check_room(a.seconds) else 0)
    elif a.cmd == 'check-uid':
        sys.exit(1 if check_uid() else 0)
    elif a.cmd == 'check-big':
        sys.exit(1 if check_big(a.size) else 0)
    elif a.cmd == 'reference':
        for row in reference(a.players, a.minutes, a.limit):
            print(json.dumps(row), flush=True)
    else:
        pid = rondbg('status')['game']['pid']
        for row in census(pid, a.players):
            print(json.dumps(row))


if __name__ == '__main__':
    main()
