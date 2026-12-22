import json
import random
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codedeps  # noqa: E402
import sandbox  # noqa: E402
import sweep  # noqa: E402
from battle import SEED_MAX  # noqa: E402
from common import runs_root  # noqa: E402
from daemon import Daemon  # noqa: E402
from test_daemon import FakeGame, P, S  # noqa: E402

HAVE_V8 = codedeps.status()[0]
SETUP = {'players': [{}, {}]}


class SweepGame(FakeGame):
    """A started match that never runs: its stop only marks it stopped."""
    def __init__(self, run):
        super().__init__(playing=True)
        self.run = run
        self.stopped = False

    def needs_stop(self):
        return not self.stopped

    def stop(self, why='stop', quick=False):
        self.stopped = True
        return {'run': str(self.run)}


class SeedsTest(unittest.TestCase):
    def test_seeds_forms(self):
        self.assertEqual(sweep.seeds([5, 0, SEED_MAX]), [5, 0, SEED_MAX])
        self.assertEqual(sweep.seeds(count=3, start=10), [10, 11, 12])
        drawn = sweep.seeds(count=4, rng=random.Random(7))
        self.assertEqual(drawn, sweep.seeds(count=4, rng=random.Random(7)))
        self.assertEqual(len(drawn), 4)
        self.assertTrue(all(1 <= s <= SEED_MAX for s in drawn))

    def test_seeds_limits(self):
        for kw in ({'seeds': []}, {'seeds': list(range(501))}, {'count': 501}, {'count': 0}, {'seeds': [-1]},
                   {'seeds': [SEED_MAX + 1]}, {'seeds': [True]}, {'seeds': ['3']}, {'seeds': 3},
                   {'count': 2, 'start': SEED_MAX}, {}, {'start': 4}, {'seeds': [1], 'count': 1}, {'count': 2.5}):
            with self.assertRaises(ValueError, msg=kw):
                sweep.seeds(**kw)
        self.assertEqual(len(sweep.seeds(list(range(500)))), 500)

    def test_outcome_and_scores(self):
        rows = [{'player': 1, 'name': 'Agent Smith', 'you': True, 'defeated': False, 'team': 0, 'score': 40},
                {'player': 2, 'name': 'Bot', 'you': False, 'defeated': True, 'team': 0, 'score': 9}]
        self.assertEqual(sweep.outcome(rows), 'victory')
        self.assertEqual(sweep.scores(rows), {'Agent Smith': 40, 'Bot': 9})
        rows[0]['defeated'] = True
        self.assertEqual(sweep.outcome(rows), 'defeat')
        rows[0]['defeated'] = rows[1]['defeated'] = False
        self.assertIsNone(sweep.outcome(rows))
        self.assertIsNone(sweep.outcome([]))


class SweepOpsTest(unittest.TestCase):
    def setUp(self):
        self.d = Daemon(sym=S, types=P, game_factory=self._no_game)
        self.started = []           # the seeds the sweep's battles were given
        self.feed = []
        n = [0]

        def battle(setup, cat, head, **kw):
            n[0] += 1
            self.started.append(setup['seed'])
            self.d.game = SweepGame(Path('runs') / ('2026-12-21-%03d' % n[0]))
            return {'lines': ['started']}
        real_record = self.d.actions.record

        def record(source, op, args, result, ms, frame=None, quiet=False):
            if op == 'seed_sweep':
                self.feed.append(result['lines'][0])
            return real_record(source, op, args, result, ms, frame, quiet)
        for p in (mock.patch.object(self.d, '_battle', battle), mock.patch.object(self.d.actions, 'record', record),
                  mock.patch.object(self.d, '_sweep_wait_playing', lambda g, job: None)):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        job = self.d._sweep
        if job is not None:
            job.cancel.set()
            job.done.wait(10)

    @staticmethod
    def _no_game(d):
        raise RuntimeError('test: no game is started here')

    def long_matches(self):
        """Each run plays until the sweep is cancelled."""
        def play(g, job):
            job.cancel.wait(10)
            return 'cancelled' if job.cancel.is_set() else 'time'
        p = mock.patch.object(self.d, '_sweep_play_for', play)
        p.start()
        self.addCleanup(p.stop)

    def wait_done(self, sid):
        self.assertTrue(self.d._sweeps[sid].done.wait(10), 'the sweep did not end')

    def wait_current(self, sid):
        end = time.time() + 10
        while self.d.op_sweep_status(sid)['current'] is None and time.time() < end:
            time.sleep(0.02)

    def test_sweep_three_load_only(self):
        out = self.d.op_sweep_start(SETUP, seeds=[11, 12, 13], load_only=True)
        sid = out['id']
        self.wait_done(sid)
        rows = self.d.op_sweep_result(sid)['rows']
        self.assertEqual([(r['seed'], r['ended']) for r in rows], [(11, 'loaded'), (12, 'loaded'), (13, 'loaded')])
        self.assertEqual([r['run'] for r in rows], ['2026-12-21-001', '2026-12-21-002', '2026-12-21-003'])
        self.assertEqual(self.started, [11, 12, 13])
        self.assertTrue(self.d.game.stopped)
        table = json.loads((runs_root() / 'sweeps' / (sid + '.json')).read_text(encoding='utf-8'))
        self.assertEqual([r['seed'] for r in table['rows']], [11, 12, 13])
        self.assertTrue(self.feed[0].startswith('seed sweep: 3 runs of '), self.feed)
        self.assertEqual(self.feed[1:4], ['seed 11: loaded', 'seed 12: loaded', 'seed 13: loaded'])
        self.assertTrue(self.feed[4].startswith('sweep %s done: 3 runs (loaded 3)' % sid), self.feed)
        st = self.d.op_sweep_status(sid)
        self.assertEqual((st['done'], st['total'], st['current']), (3, 3, None))

    def test_one_sweep_at_a_time(self):
        self.long_matches()
        sid = self.d.op_sweep_start(SETUP, seeds=[1, 2])['id']
        with self.assertRaises(RuntimeError) as cm:
            self.d.op_sweep_start(SETUP, seeds=[3])
        self.assertIn(sid, str(cm.exception))

    def test_bad_start_refused_at_once(self):
        for kw in ({'setup': 'x', 'seeds': [1]}, {'setup': SETUP}, {'setup': SETUP, 'seeds': [1], 'minutes': 0},
                   {'setup': SETUP, 'seeds': [1], 'until_end': 'yes'}, {'setup': dict(SETUP, seed=4), 'seeds': [1]},
                   {'setup': {'options': {'mapsizes': 'nowhere'}}, 'seeds': [1]}):
            with self.assertRaises(ValueError, msg=kw):
                self.d.op_sweep_start(**kw)
        self.assertIsNone(self.d._sweep)

    def test_crash_and_hang_rows_go_on(self):
        ends = iter(['crash', 'hang', 'time'])
        with mock.patch.object(self.d, '_sweep_play_for', lambda g, job: next(ends)):
            sid = self.d.op_sweep_start(SETUP, seeds=[1, 2, 3])['id']
            self.wait_done(sid)
        rows = self.d.op_sweep_result(sid)['rows']
        self.assertEqual([r['ended'] for r in rows], ['crash', 'hang', 'time'])

    def test_play_detects_crash_and_hang(self):
        job = mock.Mock(cancel=threading.Event(), minutes=1, until_end=False)
        g = SweepGame('r')
        with mock.patch.object(g, 'alive', lambda: False):
            self.assertEqual(self.d._sweep_play_for(g, job), 'crash')
        g.link = mock.Mock(dead=lambda: True)
        self.assertEqual(self.d._sweep_play_for(g, job), 'hang')

    def test_refused_start_is_a_row(self):
        with mock.patch.object(self.d, '_battle', mock.Mock(side_effect=ValueError('no such map'))):
            sid = self.d.op_sweep_start(SETUP, seeds=[1, 2])['id']
            self.wait_done(sid)
        rows = self.d.op_sweep_result(sid)['rows']
        self.assertEqual([r['ended'] for r in rows], ['refused', 'refused'])
        self.assertEqual(rows[0]['data'], {'error': 'no such map'})

    @unittest.skipUnless(HAVE_V8, 'mini-racer or the TypeScript compiler is missing')
    def test_collect_fills_data(self):
        collect = ('let held = false; try { await units.units({}); } catch (e) { '
                   'held = e.message.startsWith("a seed sweep holds"); } return {seed: args.seed, held}')
        sid = self.d.op_sweep_start(SETUP, seeds=[21, 22], load_only=True, collect=collect)['id']
        self.wait_done(sid)
        rows = self.d.op_sweep_result(sid)['rows']
        self.assertEqual([r['data'] for r in rows], [{'seed': 21, 'held': False}, {'seed': 22, 'held': False}])

    def test_start_cancels_sweep(self):
        self.long_matches()
        sid = self.d.op_sweep_start(SETUP, seeds=[1, 2, 3])['id']
        self.wait_current(sid)
        seen = []

        def factory(d):
            seen.append(d._sweeps[sid].done.is_set())
            raise RuntimeError('test: no game is started here')
        self.d._game_factory = factory
        with mock.patch('sweepops._log') as log:
            rep = self.d.handle({'op': 'start', 'args': {'_source': 'mcp'}})
        log.assert_called_once_with('sweep %s: cancelled by start from mcp' % sid)
        self.assertFalse(rep['ok'])
        self.assertEqual(seen, [True])          # the sweep had stopped before the start went on
        rows = self.d.op_sweep_result(sid)['rows']
        self.assertEqual([r['ended'] for r in rows], ['cancelled'] * 3)
        self.assertEqual(self.started, [1])

    def test_stop_cancels_sweep(self):
        self.long_matches()
        sid = self.d.op_sweep_start(SETUP, seeds=[1, 2, 3])['id']
        self.wait_current(sid)
        with mock.patch('sweepops._log') as log:
            rep = self.d.handle({'op': 'stop', 'args': {'_source': 'viewer'}})       # the person's End
        self.assertTrue(rep['ok'], rep)
        log.assert_called_once_with('sweep %s: cancelled by stop from viewer' % sid)
        self.assertTrue(self.d._sweeps[sid].done.is_set())
        rows = self.d.op_sweep_result(sid)['rows']
        self.assertEqual([r['ended'] for r in rows], ['cancelled'] * 3)
        self.assertEqual(self.started, [1])
        self.assertTrue(self.d.game.stopped)

    def test_open_calls_are_api_paths(self):
        import codeapi
        import sweepops
        for path in sweepops.OPEN_CALLS:
            self.assertIsNotNone(codeapi.tool_of(path), path)

    def test_run_never_stops_a_game_another_start_took(self):
        # another start won the game between the run's battle and its stop: the run leaves that game alone and the
        # sweep ends cancelled
        theirs = SweepGame(Path('runs') / 'theirs')

        def play(g, job):
            self.d.game = theirs
            return 'time'
        with mock.patch.object(self.d, '_sweep_play_for', play), mock.patch('sweepops._log') as log:
            sid = self.d.op_sweep_start(SETUP, seeds=[1, 2, 3])['id']
            self.wait_done(sid)
        log.assert_any_call('sweep %s: cancelled, another start took the game' % sid)
        self.assertFalse(theirs.stopped)
        self.assertEqual(self.started, [1])
        rows = self.d.op_sweep_result(sid)['rows']
        self.assertEqual([r['ended'] for r in rows], ['cancelled'] * 3)

    def test_job_is_published_with_its_thread(self):
        # a canceller that finds the job between its publication and its thread's start waits for it, never on None
        d, seen, cancelled = self.d, [], []
        self.long_matches()

        class Published(dict):
            def __setitem__(self, sid, job):
                super().__setitem__(sid, job)
                seen.append((d._sweep is job, job.thread is not None, job.thread.ident is None))
                t = threading.Thread(target=lambda: cancelled.append(d.op_sweep_cancel(sid)['lines'][0]))
                t.start()
                time.sleep(0.2)     # the canceller is waiting before the sweep's thread starts
        d._sweeps = Published()
        sid = d.op_sweep_start(SETUP, seeds=[1, 2])['id']
        self.wait_done(sid)
        end = time.time() + 10
        while not cancelled and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(seen, [(True, True, True)])
        self.assertEqual(len(cancelled), 1)
        self.assertTrue(cancelled[0].startswith('cancelled: '), cancelled)

    def test_reads_allowed_during_sweep_others_refused(self):
        self.long_matches()
        sid = self.d.op_sweep_start(SETUP, seeds=[1, 2])['id']
        self.wait_current(sid)
        hold = 'a seed sweep holds the game; sweep.cancel({id:"%s"}) to stop it' % sid
        self.assertEqual(self.d.api_call('units.units', {}), {'e': hold})
        self.assertEqual(self.d.api_call('game.start', {}), {'e': hold})
        for path, args in (('game.state', {}), ('atlas.atlas', {'query': 'x'}), ('memory.notes.get', {'key': 'k'}),
                           ('game.inbox', {}), ('game.notices', {})):
            self.assertNotEqual(self.d.api_call(path, args).get('e'), hold, path)
        self.assertEqual(self.d.api_call('sweep.status', {'id': sid})['v']['total'], 2)
        self.assertIn('v', self.d.api_call('sweep.cancel', {'id': sid}))
        self.assertTrue(self.d._sweeps[sid].done.is_set())
        self.assertNotEqual(self.d.api_call('units.units', {}).get('e'), hold)

    def test_no_idle_exit_while_sweep_runs(self):
        self.long_matches()
        later = time.time() + 10 ** 6
        sid = self.d.op_sweep_start(SETUP, seeds=[1])['id']
        self.assertFalse(self.d.should_idle_exit(later))
        self.d.op_sweep_cancel(sid)
        self.assertTrue(self.d.should_idle_exit(later))

    def test_api_checks_arguments(self):
        self.assertEqual(self.d.api_call('sweep.status', {}), {'e': 'sweep.status needs id'})
        self.assertEqual(self.d.api_call('sweep.start', {'setup': SETUP, 'seed': 1}),
                         {'e': 'sweep.start has no argument seed'})
        self.assertIn('no seed sweep', self.d.api_call('sweep.result', {'id': 'sw-nope'})['e'])

    def test_done_line_once(self):
        sid = self.d.op_sweep_start(SETUP, seeds=[5, 6, 7], load_only=True)['id']
        self.wait_done(sid)
        want = 'sweep %s done: 3 runs (loaded 3); sweep.result({id:"%s"}) for the rows' % (sid, sid)
        first = self.d.add_messages('state', {'ok': True, 'data': {}}, 'mcp').get('messages') or []
        self.assertIn(want, first)
        again = self.d.add_messages('state', {'ok': True, 'data': {}}, 'mcp').get('messages') or []
        self.assertNotIn(want, again)


if __name__ == '__main__':
    unittest.main()
