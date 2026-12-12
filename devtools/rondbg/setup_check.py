"""Setup check and cache warm-up, before the daemon runs.

  python -P -E setup_check.py [--game DIR] [--json] [--warm]

Without --warm: find the game folder (--game, else RON_DIR, else Steam) and check it: the exe's variant, the
symbol files, rise2.ini, RON Revived and the plugin loader. --json prints the report as one JSON object,
else as text. Exit 0 = ok, 1 = problems found, 2 = bad arguments.

--warm builds the symbol and PDB caches in <state>\\cache (RVDBG_STATE), printing one JSON line per step,
{"step": "symbols"|"types", "state": "start"|"done"|"failed", "ms": int, "error"?: str}, then {"done": true}.
Exit 0 when every step is done, else 1.

common.py fixes the game folder when it is imported, so this file imports only gamefind until it has
decided the folder; --warm then sets RON_DIR before it imports the engine's loaders.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gamefind  # noqa: E402


def _warm_symbols(game):
    """The symbol caches of rise_z.map and, when it is there, d3dgl.map."""
    os.environ['RON_DIR'] = str(game)
    from symbols import Symbols
    Symbols.load(game / 'sbl' / 'rise_z.map')
    d3dgl = game / 'sbl' / 'd3dgl.map'
    if d3dgl.exists():
        Symbols.load(d3dgl)


def _warm_types(game):
    """The type cache of rise.pdb."""
    os.environ['RON_DIR'] = str(game)
    from pdbtypes import PdbTypes
    PdbTypes.load(game / 'sbl' / 'rise.pdb')


def _line(obj):
    """One JSON line on stdout, flushed at once (the host reads the steps as they come)."""
    print(json.dumps(obj), flush=True)


def warm(game):
    """Build the caches step by step, one JSON line per change -> exit code."""
    failed = False
    for step, fn in (('symbols', _warm_symbols), ('types', _warm_types)):
        _line({'step': step, 'state': 'start', 'ms': 0})
        t0 = time.monotonic()
        try:
            if game is None:
                raise FileNotFoundError('no game folder found')
            fn(game)
        except Exception as e:
            failed = True
            _line({'step': step, 'state': 'failed', 'ms': int((time.monotonic() - t0) * 1000),
                   'error': '%s: %s' % (type(e).__name__, e)})
        else:
            _line({'step': step, 'state': 'done', 'ms': int((time.monotonic() - t0) * 1000)})
    _line({'done': True})
    return 1 if failed else 0


def _text(r):
    """The report for a person."""
    lines = ['game folder: %s (found by %s)' % (r['game_dir'] or '-', r['found_by'])]
    e = r['exe']
    lines.append('exe: %s' % ('%s, sha256 %s' % (e['variant'], e['sha256']) if e['present'] else 'missing'))
    lines.append('sbl: ' + ', '.join('%s %s' % (k, 'ok' if v else 'MISSING') for k, v in r['sbl'].items()))
    lines.append('settings: %s, rise2.ini %s' % (r['user_dir'], 'ok' if r['rise2_ini'] else 'MISSING'))
    rv = r['revived']
    if not rv:
        lines.append('RON Revived: no')
    elif rv.get('kind') == 'winmm':
        lines.append('RON Revived: the older winmm.dll build (play_button=%s)' % rv['play_button'])
    else:
        lines.append('RON Revived: %s (folder %s, play_button=%s)' % (rv['version'], rv['folder'], rv['play_button']))
    lines.append('plugin loader: %s' % ((r['loader']['version'] or 'version unknown') if r['loader'] else 'no'))
    for p in r['problems']:
        lines.append('PROBLEM %s: %s' % (p['code'], p['text']))
    lines.append('ok' if r['ok'] else '%d problem(s)' % len(r['problems']))
    return '\n'.join(lines)


def main(argv=None):
    """The command line -> exit code (see the module docstring)."""
    ap = argparse.ArgumentParser(prog='setup_check.py', description='Check the game folder, or warm the caches.')
    ap.add_argument('--game', metavar='DIR', help='the game folder (else RON_DIR, else Steam)')
    ap.add_argument('--json', action='store_true', help='print the report as one JSON object')
    ap.add_argument('--warm', action='store_true', help='build the symbol and PDB caches')
    a = ap.parse_args(argv)
    game, found_by = gamefind.find_game(a.game)
    if a.warm:
        return warm(game)
    r = gamefind.check_game(game, found_by)
    print(json.dumps(r) if a.json else _text(r), flush=True)
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
