"""Runs the rondbg engine tests in a few parallel worker processes and prints a short summary.

    python -P -E tools\ptest.py <repo> [-j N] [-p PATTERN ...] [--expect COUNT] [--counts] [--log FILE]

Where the time of a serial run goes ("python -m unittest discover -s tests", about 3.5 minutes): five
YouGameStartTest tests wait out Game.start timeouts (45, 30, 30, 15 and 15 s); the other ~1230 tests take about 50 s;
the first load of the game's symbols and PDB types in a process (S = Symbols.load(MAP), P = PdbTypes.load(PDB) at
import in 14 test files) takes about 12 s even from the disk cache. A parallel run pays that load once per worker.

So the files are spread over -j workers (default 6) by estimated cost: 12 s for a file that loads S/P, 0.05 s a
test, and each slow test alone (12 s import + its wait). Each worker is one process in <repo>/devtools/rondbg that loads
its files the way discover does (unittest.defaultTestLoader.discover('tests', pattern=<file>)), drops or keeps the
slow tests by name, and runs them in one TextTestRunner. Nothing in the tests is changed or patched.
-p narrows the files (default test*.py, the whole engine suite). --expect fails the run unless exactly COUNT tests
ran. --counts prints the test count of every file.
Output: failing workers with the tail of their output, then
    TOTAL <tests> tests in <files> files (<workers> workers): <failing> failing, <skipped> skipped, wall <s> s
Exit status 0 only when every worker ran OK (and the count matches --expect).
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

# Test method name -> seconds it waits (from a serial run); keep it up to date when these waits change.
SLOW = {'test_run_json_steam_signed_in': 45, 'test_agent_start_logs_on': 30,
        'test_agent_stop_closes_a_recorded_game': 30, 'test_message_boxes_one_replacement': 15,
        'test_agent_start_unchanged': 15}
LOAD_S = 12.0      # one file's S/P load at import
PER_TEST_S = 0.05

WORKER_CODE = r'''
import json, sys, unittest
jobs = json.loads(sys.argv[1])
def walk(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            yield from walk(t)
        else:
            yield t
suite, counts = unittest.TestSuite(), {}
for pattern, keep, drop in jobs:
    tests = list(walk(unittest.defaultTestLoader.discover('tests', pattern=pattern)))
    if keep:
        tests = [t for t in tests if t.id().rsplit('.', 1)[-1] in keep]
    if drop:
        tests = [t for t in tests if t.id().rsplit('.', 1)[-1] not in drop]
    counts[pattern] = counts.get(pattern, 0) + len(tests)
    suite.addTests(tests)
result = unittest.TextTestRunner(verbosity=1).run(suite)
print(json.dumps({'counts': counts, 'ran': result.testsRun, 'ok': result.wasSuccessful(),
                  'skipped': len(result.skipped)}))
'''


def plan(engine, patterns, workers):
    """Returns one job list per worker: [(file pattern, keep names, drop names), ...], balanced by estimated cost."""
    files = sorted({os.path.basename(p) for pat in patterns for p in glob.glob(os.path.join(engine, 'tests', pat))})
    items = []
    for name in files:
        with open(os.path.join(engine, 'tests', name), encoding='utf-8') as fh:
            text = fh.read()
        loads = LOAD_S if re.search(r'^\w[\w, ]* = (Symbols|PdbTypes)\.load\(', text, re.M) else 0.0
        slow_here = [s for s in SLOW if re.search(r'def %s\(' % s, text)]
        tests = len(re.findall(r'^\s+def test\w*\(', text, re.M))
        items.append((loads + PER_TEST_S * (tests - len(slow_here)), [(name, [], slow_here)]))
        for s in slow_here:
            items.append((loads + SLOW[s], [(name, [s], [])]))
    items.sort(key=lambda i: -i[0])
    bins = [[0.0, []] for _ in range(workers)]
    for cost, jobs in items:
        b = min(bins, key=lambda x: x[0])
        b[0] += cost
        b[1].extend(jobs)
    return [b[1] for b in bins if b[1]], len(files)


def run_worker(engine, jobs, timeout):
    start = time.time()
    try:
        out = subprocess.run([sys.executable, '-B', '-P', '-E', '-c', WORKER_CODE, json.dumps(jobs)], cwd=engine,
                             capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
        stdout, stderr = out.stdout, out.stderr
    except subprocess.TimeoutExpired as e:
        stdout, stderr = '', 'TIMEOUT after %d s' % timeout
    summary = None
    for line in reversed(stdout.strip().splitlines()):
        if line.startswith('{'):
            summary = json.loads(line)
            break
    return {'jobs': jobs, 'summary': summary, 'text': stderr + stdout, 'secs': time.time() - start}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('dbg')
    ap.add_argument('-j', type=int, default=6)
    ap.add_argument('-p', dest='patterns', action='append')
    ap.add_argument('--expect', type=int)
    ap.add_argument('--counts', action='store_true')
    ap.add_argument('--timeout', type=int, default=1200)
    ap.add_argument('--log')
    a = ap.parse_args()
    engine = os.path.join(a.dbg, 'devtools', 'rondbg')
    t0 = time.time()
    worker_jobs, nfiles = plan(engine, a.patterns or ['test*.py'], a.j)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(len(worker_jobs)) as pool:
        results = list(pool.map(lambda jobs: run_worker(engine, jobs, a.timeout), worker_jobs))
    wall = time.time() - t0
    failing = [r for r in results if not (r['summary'] and r['summary']['ok'])]
    ran = sum(r['summary']['ran'] for r in results if r['summary'])
    counts = {}
    for r in results:
        for f, n in (r['summary'] or {}).get('counts', {}).items():
            counts[f] = counts.get(f, 0) + n
    log = []
    for r in failing:
        tail = '\n'.join(r['text'].strip().splitlines()[-30:])
        log.append('FAIL worker with %s\n%s' % (', '.join(j[0] for j in r['jobs'])[:300], tail))
    if a.expect is not None and ran != a.expect:
        log.append('COUNT expected %d tests but %d ran' % (a.expect, ran))
    if a.counts:
        log += ['COUNT %s %d' % (f, counts[f]) for f in sorted(counts)]
    log.append('WORKERS ' + ', '.join('%.0fs' % r['secs'] for r in sorted(results, key=lambda r: -r['secs'])))
    log.append('TOTAL %d tests in %d files (%d workers): %d failing, %d skipped, wall %.0f s'
               % (ran, nfiles, len(results), len(failing),
                  sum(r['summary']['skipped'] for r in results if r['summary']), wall))
    text = '\n'.join(log)
    print(text)
    if a.log:
        with open(a.log, 'w', encoding='utf-8', newline='\r\n') as fh:
            fh.write(text + '\n')
            for r in failing:
                fh.write('\n==== worker %s\n%s\n' % ([j[0] for j in r['jobs']], r['text']))
    bad = failing or (a.expect is not None and ran != a.expect)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
