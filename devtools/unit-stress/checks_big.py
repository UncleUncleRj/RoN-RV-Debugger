r"""The bigger unit list's checks, on a stand-in folder with the plugin (RON_DIR).

    python -P -E devtools/unit-stress/checks_big.py [part ...]

Parts (all by default): shortlist, starttown, layouts, roundtrip, cross, size, broken, editor, fullroom,
sync. Each prints PASS/FAIL lines; the exit code is the number of failures.

Saves without the menus: Game::do_frame saves to autosaveload.svx and loads it straight back every
Game::auto_save_load frames (game+0x8A4, a developer setting), in the game's folder. With that file made
read-only, the save fails and the load reads the file that is there, so a save made in one layout can be
loaded into a match running the other.
"""
import json
import re
import os
import shutil
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stress  # noqa: E402

RUNS = stress.RUNS
FAILS = []


def check(name, ok, detail=''):
    if not ok:
        FAILS.append(name)
    print(('PASS ' if ok else 'FAIL ') + name + ((': ' + str(detail)) if detail != '' else ''), flush=True)


def mirror():
    return Path(os.environ['RON_DIR'])


def layout():
    return [stress.read_va(stress.OBJ_BASE_VA + 4 * k) for k in range(3)]


def debug_keys(force=0, size=0, broken=0):
    stress.set_plugin_ini('debug', 'big_unit_list_force', force)
    stress.set_plugin_ini('debug', 'big_unit_list_size', size)
    stress.set_plugin_ini('debug', 'big_unit_list_broken', broken)


def fill(player_who, n):
    """Knights for script player `player_who` until its unit mark reaches n (or stops moving)."""
    p = player_who - 1
    sx, sy = SPOTS[player_who]
    while True:
        m = stress.get_int('objects.unit_mark[%d]' % p)
        if m >= n:
            return m
        stress.console_eval('create_unit_in_group(%d, %d, %d, "Knight", %d)' % (player_who, sx, sy, min(150, n - m)))
        if stress.get_int('objects.unit_mark[%d]' % p) == m:
            return m


def roundtrip(wait=9):
    """One or more save-and-load round trips through autosaveload.svx (or a load only, read-only)."""
    stress.rondbg('set', 'game.auto_save_load', '60', '--allow-write')
    time.sleep(wait)
    try:
        stress.rondbg('set', 'game.auto_save_load', '0', '--allow-write')
    except RuntimeError:
        pass  # the game may have closed: a refused save ends it
    time.sleep(2)


def start(force=0, size=0, broken=0):
    global PID, RUN, SPOTS
    debug_keys(force, size, broken)
    PID, RUN, centre, SPOTS = stress.start_match(2)
    print('  run', RUN, flush=True)


def stop():
    try:
        stress.rondbg('stop', timeout=120)
    except RuntimeError:
        pass


def save_file():
    return mirror() / 'autosaveload.svx'


def set_readonly(path, ro):
    if path.exists():
        os.chmod(path, stat.S_IREAD if ro else stat.S_IREAD | stat.S_IWRITE)


def make_save(stash, force, size, units=2100):
    """A save in the given layout, kept at `stash`."""
    set_readonly(save_file(), False)
    if save_file().exists():
        save_file().unlink()
    start(force=force, size=size)
    try:
        if force:
            fill(1, units)
        roundtrip()
        shutil.copy2(save_file(), stash)
        return layout()
    finally:
        stop()


def load_into(stash, force, size, broken=0):
    """Start a match in one layout, then load the save at `stash` through a failing save."""
    set_readonly(save_file(), False)
    shutil.copy2(stash, save_file())
    set_readonly(save_file(), True)
    start(force=force, size=size, broken=broken)
    before = layout()
    try:
        roundtrip()
        try:
            after = layout()
            census = stress.census(PID, 1)[0]
            steps = stress.rondbg('count', 'Game::do_frame', '--for', 5)['counts']['Game::do_frame']
        except Exception as e:
            after, census, steps = None, None, None
            print('  game gone:', str(e)[-160:], flush=True)
        return before, after, census, steps
    finally:
        stop()
        set_readonly(save_file(), False)


INCREASE_SIZE = '?increase_size@?$ArrayBaseSimpleCopy@PAVHierObj@@@@UAEHH@Z'


def make_stale(pid, arr, n):
    """The list an empty player slot keeps from an earlier match of the same process: n entries, all
    empty, length n (Objects::close empties the entries and keeps the buffer, length and size; Objects::init
    leaves a slot outside the match alone)."""
    import frida  # user site (python -P -E)
    session = frida.attach(pid)
    try:
        script = session.create_script(
            'var a = ptr("%s"); a.add(0x10).readPointer().writeByteArray(new Uint8Array(%d).buffer);'
            'a.add(4).writeS32(%d);' % (hex(arr), 4 * n, n))
        script.load()
    finally:
        session.detach()


def part_shortlist():
    """A slot outside the match with a 3000-entry list left by an earlier stock match (made here on list 2
    of a 2-player big match), then a save and its load: the load gives that list its saved 3000 entries,
    and walk_data's units-view rebuild reads every list up to N, so the list must hold N + 1000 empty
    entries by then."""
    print('shortlist', flush=True)
    start(force=1)
    try:
        arr = stress.live_of(stress.lines(stress.rondbg('get', 'objects.lists[2]'))[0])
        before = stress.read(arr + 0x10)
        stress.call(INCREASE_SIZE, arr, 3000)
        make_stale(PID, arr, 3000)
        size, length = stress.read(arr + 0x8), stress.read(arr + 0x4)
        check('list 2 left as an earlier match leaves it: 3000 empty entries', before == 0 and size == 3000
              and length == 3000, (hex(before or 0), size, length))
        fill(1, 2100)
        roundtrip()
        try:
            steps = stress.rondbg('count', 'Game::do_frame', '--for', 5)['counts']['Game::do_frame']
            now = layout()
            ok, detail = steps > 50 and now == [0, 31000, 32000], (steps, now)
        except Exception as e:
            ok, detail = False, str(e)[-120:]
        check('the save loads back and the game runs on', ok, detail)
        try:
            size, length, lst = stress.read(arr + 0x8), stress.read(arr + 0x4), stress.read(arr + 0x10)
            tail = [stress.read(lst + 4 * i) for i in (3000, 16000, 31999)] if lst else None
        except Exception as e:
            size, length, tail = None, None, str(e)[-120:]
        check('list 2 holds N + 1000 empty entries after the load',
              (size or 0) >= 32000 and length == 32000 and tail == [0, 0, 0], (size, length, tail))
    finally:
        stop()


def part_starttown():
    """Setup::build_units places the citizens a start adds beyond the town's own (Deathmatch resources: 8)
    at the player's second building, which it reads as list[2001] in the game's code: a big match with a
    Small Town and Deathmatch resources must start and run."""
    print('starttown', flush=True)
    debug_keys(force=1)
    sets = []
    for k, v in stress.setup_overrides(2, resources='Deathmatch').items():
        sets += ['--set', '%s=%s' % (k, v)]
    sets += ['--set', 'startingtowns=Small Town']
    try:
        st = stress.launch(sets)
        print('  run', st['run'], flush=True)
        steps = stress.rondbg('count', 'Game::do_frame', '--for', 5)['counts']['Game::do_frame']
        ok, detail = steps > 50 and layout() == [0, 31000, 32000], (steps, layout())
    except Exception as e:
        ok, detail = False, str(e)[-160:]
    try:
        check('a big match with a Small Town and Deathmatch resources starts and runs', ok, detail)
        if ok:
            units = stress.get_int('objects.unit_mark[0]')
            check('  with the start\'s extra citizens', units is not None and units > 8, units)
    finally:
        stop()
        debug_keys()


def part_layouts():
    print('layouts', flush=True)
    start()
    try:
        check('a stock match keeps the stock layout', layout() == [0, 2000, 3000], layout())
        check('num_objects 3000', stress.get_int('game.num_objects') == 3000, stress.get_int('game.num_objects'))
    finally:
        stop()
    start(force=1)
    try:
        check('a forced match gets N = 31000', layout() == [0, 31000, 32000], layout())
        check('num_objects 32000', stress.get_int('game.num_objects') == 32000, stress.get_int('game.num_objects'))
        m = fill(1, 2100)
        check('units past 2000 at N = 31000', m >= 2100, m)
    finally:
        stop()


def part_roundtrip():
    print('roundtrip', flush=True)
    start(force=1)
    try:
        fill(1, 2100)
        before = stress.census(PID, 2)
        roundtrip()
        after = stress.census(PID, 2)
        check('a save and its load keep the layout', layout() == [0, 31000, 32000], layout())
        check('and the units', [(r['mark'], r['in_use']) for r in after] == [(r['mark'], r['in_use']) for r in before],
              [(r['mark'], r['in_use']) for r in after])
        steps = stress.rondbg('count', 'Game::do_frame', '--for', 5)['counts']['Game::do_frame']
        check('the game runs on', steps > 50, steps)
    finally:
        stop()


def part_cross():
    print('cross', flush=True)
    work = mirror() / 'test-saves'
    work.mkdir(exist_ok=True)
    stock_save, big_save = work / 'stock.svx', work / 'big.svx'
    check('a stock save made', make_save(stock_save, 0, 0) == [0, 2000, 3000])
    check('a big save made', make_save(big_save, 1, 0) == [0, 31000, 32000])
    before, after, census, steps = load_into(stock_save, 1, 0)
    check('a stock save loaded into a big match: stock layout',
          before == [0, 31000, 32000] and after == [0, 2000, 3000], (before, after))
    check('  and the game runs on', bool(steps and steps > 50), steps)
    before, after, census, steps = load_into(big_save, 0, 0)
    check('a big save loaded into a stock match: big layout', before == [0, 2000, 3000] and after == [0, 31000, 32000],
          (before, after))
    check('  with its units', bool(census and census['in_use'] >= 2100), census)
    check('  and the game runs on', bool(steps and steps > 50), steps)


def part_size():
    print('size', flush=True)
    work = mirror() / 'test-saves'
    work.mkdir(exist_ok=True)
    small = work / 'n2100.svx'
    check('a save at N = 2100 made', make_save(small, 1, 2100) == [0, 2100, 3100])
    before, after, census, steps = load_into(small, 1, 0)
    check('it loads at its own N', before == [0, 31000, 32000] and after == [0, 2100, 3100], (before, after))
    check('  and the game runs on', bool(steps and steps > 50), steps)


def part_broken():
    print('broken', flush=True)
    big = mirror() / 'test-saves' / 'big.svx'
    if not big.exists():
        check('a big save to load (run the cross part first)', False)
        return
    before, after, census, steps = load_into(big, 0, 0, broken=1)
    log = (mirror() / 'plugins' / 'RON Revived' / 'ron_camera.log').read_text(encoding='utf-8', errors='replace')
    ended = stress.ended_how(RUN)
    check('a big save where the bigger list is off: refused', after is None and 'cannot switch to' in log,
          (after, ended))


EXPORT_DATA = '?export_data@ScenarioWrite@@QAE?AW4Liberr@@ABVString@@0PAVChunkRead@@@Z'


def part_editor():
    """The console's `editor` opens the scenario editor on the running match, objects and layout as they
    are (and itself sometimes fails with a null read in this build), so a scenario save
    (ScenarioWrite::export_data) is called directly: it must be refused while the layout is big. The call
    passes no real arguments: the guard returns before reading them (without it the game crashes)."""
    print('editor', flush=True)
    start(force=1)
    try:
        check('a forced match: big', layout() == [0, 31000, 32000], layout())
        try:
            r = stress.call(EXPORT_DATA, 1, 0, 0, 0)
        except RuntimeError as e:
            r = 'error: ' + str(e)[-120:]
        check('a scenario save from it is refused (LIBERR_GENERAL)', str(r) == '1', r)
        log = (mirror() / 'plugins' / 'RON Revived' / 'ron_camera.log').read_text(encoding='utf-8', errors='replace')
        check('  and logged', 'save refused' in log)
        try:
            check('  and the game runs on', stress.rondbg('status')['game'] is not None)
        except Exception as e:
            check('  and the game runs on', False, str(e)[-120:])
    finally:
        stop()


def part_fullroom():
    print('fullroom (N = 2100)', flush=True)
    debug_keys(force=1, size=2100)
    try:
        n = stress.check_room(20)
    finally:
        debug_keys()
    check('the full-list checks at N = 2100', n == 0, '%d failure(s)' % n)


def synclog(run):
    logs = sorted((RUNS / run / 'game-logs').glob('SyncLog Standard*.txt'))
    return logs[0].read_text(encoding='utf-8', errors='replace').splitlines() if logs else []


def sync_run(force):
    """The game's own checksum (CheckSums::check_all, every turn, single player too) by frame, for a
    match on a fixed seed."""
    debug_keys(force=force)
    sets = []
    for k, v in stress.setup_overrides(2).items():
        sets += ['--set', '%s=%s' % (k, v)]
    sets += ['--set', 'SEED=12345']
    run = stress.launch(sets)['run']
    try:
        r = stress.rondbg('--max', '400', 'trace', 'CheckSums::check_all', '--n', '300', '--for', '20', '--ret',
                          '--no-args', timeout=200)
    finally:
        stop()
    sums = {}
    for line in r.get('lines', []):
        m = re.search(r'f(\d+).*?->\s*(\S+)', line)
        if m:
            sums[int(m.group(1))] = m.group(2)
    return run, sums


def part_sync():
    """Same seed: two stock matches and two big ones. The game's checksum agrees frame by frame within
    each pair, so the bigger list is as deterministic as the game. A stock and a big match can agree too,
    because the checksum does not see object numbers: machines that disagree on the layout drift apart only
    once a command names an object. That comparison is printed, not checked."""
    print('sync', flush=True)
    (ra, a), (rb, b), (rc, c), (rd, d) = sync_run(0), sync_run(0), sync_run(1), sync_run(1)

    def agree(x, y):
        common = sorted(set(x) & set(y))
        return common, all(x[f] == y[f] for f in common)

    ab, same_ab = agree(a, b)
    cd, same_cd = agree(c, d)
    ac, same_ac = agree(a, c)
    print('  runs', ra, rb, rc, rd, 'common frames', len(ab), len(cd), len(ac),
          '; stock and big', 'agree' if same_ac else 'differ', flush=True)
    check('checksums traced at common frames', len(ab) > 5 and len(cd) > 5, (len(ab), len(cd)))
    check('two stock matches with one seed agree', same_ab, '%d frames' % len(ab))
    check('two big matches with one seed agree', same_cd, '%d frames' % len(cd))
    debug_keys()


PARTS = {'shortlist': part_shortlist, 'starttown': part_starttown, 'layouts': part_layouts,
         'roundtrip': part_roundtrip, 'cross': part_cross, 'size': part_size, 'broken': part_broken,
         'editor': part_editor, 'fullroom': part_fullroom, 'sync': part_sync}


def main():
    names = sys.argv[1:] or list(PARTS)
    try:
        for n in names:
            PARTS[n]()
    finally:
        debug_keys()
        set_readonly(save_file(), False)
    print('%d failure(s)' % len(FAILS), flush=True)
    sys.exit(len(FAILS))


if __name__ == '__main__':
    main()
