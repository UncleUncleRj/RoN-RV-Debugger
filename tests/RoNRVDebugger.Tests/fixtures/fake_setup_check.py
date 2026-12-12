"""A stand-in for the engine's setup_check.py, for the host's setup tests.

  python -P -E setup_check.py [--game DIR] [--json] [--warm]

The tests copy it into a temporary engine folder as setup_check.py. It never looks at a real game:

- The game folder is --game, else "default_game" of fake_setup.json beside this file, else RON_DIR
  (the config before RON_DIR, unlike the real one, so that a RON_DIR on the test PC changes nothing).
  A folder that does not exist gives the problem no-game; otherwise <game>\\fake_problems.txt, when
  present, lists further problem codes, one per line. The report is canned JSON in the real report's shape
  (exit 0 ok, 1 not).
- --warm prints warm lines in the real format for the steps symbols and types, then {"done": true}. fake_setup.json
  "warm_fail" names a step that fails, "warm_step_ms" the time each step takes (default 50).
- Every call is appended to <RVDBG_STATE>\\fake_setup_calls.jsonl: its arguments, Python flags,
  the app-mode variables and the working folder.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CODES = {
    'no-game': 'No Rise of Nations in that folder.',
    'no-exe': 'riseofnations.exe is missing.',
    'exe-unsupported': 'riseofnations.exe is not a build RoN-RV-Debugger knows.',
    'no-sbl-map': 'sbl\\rise_z.map is missing.',
    'no-sbl-pdb': 'sbl\\rise.pdb is missing.',
    'no-d3dgl-map': 'sbl\\d3dgl.map is missing.',
    'no-rise2-ini': 'rise2.ini is missing: start the game once.',
}


def config():
    try:
        with open(os.path.join(HERE, 'fake_setup.json'), encoding='utf-8') as f:
            return json.load(f)
    except OSError:
        return {}


def record(argv):
    state = os.environ.get('RVDBG_STATE')
    if not state:
        return
    os.makedirs(state, exist_ok=True)
    entry = {'argv': argv, 'safe_path': bool(sys.flags.safe_path),
             'ignore_environment': bool(sys.flags.ignore_environment), 'cwd': os.getcwd(),
             'env': {k: os.environ.get(k) for k in ('RVDBG_APP', 'RVDBG_STATE', 'RVDBG_VERSION', 'TEMP', 'TMP')}}
    with open(os.path.join(state, 'fake_setup_calls.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry) + '\n')


def find(arg, cfg):
    if arg:
        return arg, 'argument'
    if cfg.get('default_game'):
        return cfg['default_game'], 'steam-default'
    if os.environ.get('RON_DIR'):
        return os.environ['RON_DIR'], 'RON_DIR'
    return None, 'none'


def report(game, found_by):
    present = bool(game) and os.path.isdir(game)
    codes = []
    if not present:
        codes.append('no-game')
    else:
        try:
            with open(os.path.join(game, 'fake_problems.txt'), encoding='utf-8') as f:
                codes += [line.strip() for line in f if line.strip()]
        except OSError:
            pass
    return {'ok': not codes, 'game_dir': game, 'found_by': found_by,
            'exe': {'present': present, 'variant': 'stock' if present else None,
                    'sha256': '30478a44' + '0' * 56 if present else None},
            'sbl': {'rise_z.map': present, 'rise.pdb': present, 'd3dgl.map': present},
            'user_dir': 'C:\\Users\\Zo\u00eb\\AppData\\Roaming\\Microsoft Games\\Rise of Nations',
            'rise2_ini': 'no-rise2-ini' not in codes, 'revived': None, 'loader': {'version': '1.1.0'},
            'problems': [{'code': c, 'text': CODES.get(c, c)} for c in codes]}


def line(obj):
    print(json.dumps(obj), flush=True)


def warm(game, cfg):
    pause = cfg.get('warm_step_ms', 50) / 1000.0
    failed = False
    for step in ('symbols', 'types'):
        line({'step': step, 'state': 'start', 'ms': 0})
        time.sleep(pause)
        if game is None or step == cfg.get('warm_fail'):
            failed = True
            line({'step': step, 'state': 'failed', 'ms': int(pause * 1000), 'error': 'OSError: fake %s failure' % step})
        else:
            line({'step': step, 'state': 'done', 'ms': int(pause * 1000)})
    line({'done': True})
    return 1 if failed else 0


def main(argv):
    record(argv)
    ap = argparse.ArgumentParser(prog='setup_check.py')
    ap.add_argument('--game')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--warm', action='store_true')
    a = ap.parse_args(argv)
    cfg = config()
    game, found_by = find(a.game, cfg)
    if a.warm:
        return warm(game, cfg)
    r = report(game, found_by)
    print(json.dumps(r) if a.json else ('ok' if r['ok'] else 'problems'), flush=True)
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
