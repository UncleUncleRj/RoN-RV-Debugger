"""The game's link (rpclink.py) and the message queue (gamemessages.py): a game notice's handler that waits on
Frida's message thread for a lock the Recorder's tick holds across a call to the game hangs every call to the game
while the game runs on. No game here: fake clocks, fake exports and a Game without its agent script."""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import game  # noqa: E402
import rpclink  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.dead, self.alive = [], []
        self.w = rpclink.Watch(clock=self.clock, on_dead=self.dead.append, on_alive=lambda: self.alive.append(1))

    def test_answered_calls_keep_it_alive(self):
        for _ in range(5):
            n = self.w.begin('status')
            self.clock.t += 10
            self.w.end(n)
        self.assertIsNone(self.w.check())
        self.assertFalse(self.w.dead())
        self.assertIsNone(self.w.state())

    def test_a_call_with_no_reply_kills_the_link_once(self):
        n0 = self.w.begin('status')
        self.w.end(n0)                                  # the last reply
        self.w.begin('units')
        self.clock.t += rpclink.GRACE_S - 1
        self.assertIsNone(self.w.check())               # not yet: within the grace
        self.clock.t += 2
        rep = self.w.check()
        self.assertIsNotNone(rep)
        self.assertTrue(self.w.dead())
        self.assertEqual([c['call'] for c in rep['late']], ['units'])
        self.assertEqual(len(self.dead), 1)
        self.clock.t += 30
        self.assertIsNone(self.w.check())               # one report per dead spell
        self.assertEqual(len(self.dead), 1)
        self.assertEqual(self.w.state(), {'dead': True, 'silent_s': round(rpclink.GRACE_S + 31, 1)})

    def test_a_late_reply_brings_it_back(self):
        n = self.w.begin('status')
        self.clock.t += rpclink.GRACE_S + 1
        self.assertIsNotNone(self.w.check())
        self.w.end(n)
        self.assertFalse(self.w.dead())
        self.assertEqual(self.alive, [1])

    def test_a_job_waits_for_its_own_deadline(self):
        self.w.begin('job', ('wait', {}, 60000))        # a 60 s job: not late at 30 s
        self.clock.t += 30
        self.assertIsNone(self.w.check())
        self.clock.t += 60 + rpclink.GRACE_S - 30
        self.assertIsNotNone(self.w.check())

    def test_one_stuck_call_while_others_answer_is_no_dead_link(self):
        self.w.begin('job', ('stuck', {}, 1000))
        for _ in range(10):
            self.clock.t += 5
            self.w.end(self.w.begin('status'))
            self.assertIsNone(self.w.check())
        self.assertFalse(self.w.dead())

    def test_probe_one_at_a_time(self):
        self.w.begin('status')
        self.clock.t += rpclink.GRACE_S + 1
        self.w.check()
        self.assertFalse(self.w.probe_due())            # the first probe waits PROBE_S after the death
        self.clock.t += rpclink.PROBE_S
        self.assertTrue(self.w.probe_due())
        self.clock.t += rpclink.PROBE_S
        self.assertFalse(self.w.probe_due())            # the first one still runs
        self.w.probe_done()
        self.assertTrue(self.w.probe_due())


class CallsTest(unittest.TestCase):
    def test_calls_pass_through_and_fail_fast_while_dead(self):
        clock = Clock()
        w = rpclink.Watch(clock=clock)
        exports = mock.Mock()
        exports.status.return_value = {'frame': 3}
        calls = rpclink.Calls(exports, w)
        self.assertEqual(calls.status(), {'frame': 3})
        self.assertEqual(w.pending(), [])
        w.begin('units')
        clock.t += rpclink.GRACE_S + 1
        w.check()
        exports.status.reset_mock()
        with self.assertRaises(rpclink.LinkDead) as cm:
            calls.status()
        self.assertIn('End stops the game', str(cm.exception))
        self.assertIsInstance(cm.exception, RuntimeError)     # the daemon reports it as the op's error
        exports.status.assert_not_called()
        clock.t += rpclink.PROBE_S
        self.assertTrue(w.probe_due())
        calls.probe()                                   # the probe goes through, and its answer revives the link
        self.assertFalse(w.dead())
        self.assertEqual(calls.status(), {'frame': 3})

    def test_an_error_is_an_answer(self):
        w = rpclink.Watch(clock=Clock())
        exports = mock.Mock()
        exports.job.side_effect = ValueError('refused')
        with self.assertRaises(ValueError):
            rpclink.Calls(exports, w).job('x', {}, 100)
        self.assertEqual(w.pending(), [])
        self.assertIsNotNone(w.last_reply)


class DumpTest(unittest.TestCase):
    def test_dump_names_threads_and_the_late_call(self):
        stop = threading.Event()
        t = threading.Thread(target=stop.wait, name='a waiting thread', daemon=True)
        t.start()
        try:
            lines = rpclink.dump_lines({'silent_s': 17.0, 'pending': 2,
                                        'late': [{'call': 'units', 'thread': 'Thread-9', 'waiting_s': 16.0}]})
        finally:
            stop.set()
        text = '\n'.join(lines)
        self.assertIn('no reply for 17.0 s; calls waiting: 2', text)
        self.assertIn('units on thread Thread-9, waiting 16.0 s', text)
        self.assertIn('--- thread a waiting thread', text)
        self.assertIn(', in wait\n', text)              # its stack shows where it waits (Event.wait)


def bare_game():
    with mock.patch.object(game.frida, 'get_local_device', lambda: None):
        return game.Game(None, lambda: None)


class QueueTest(unittest.TestCase):
    def test_a_blocked_handler_never_blocks_frida_s_thread(self):
        # the incident's shape: a notice's handler waits for a lock held elsewhere; Frida's thread must go on (it
        # delivers the game's replies), and the messages are handled in order once the lock is free
        g = bare_game()
        held = threading.Lock()
        held.acquire()
        got = []

        def on_gametext(ev):
            with held:
                got.append(ev['text'])
        g.on_gametext = on_gametext
        t0 = time.time()
        g._on_message({'type': 'send', 'payload': {'type': 'gametext', 'kind': 'log', 'text': 'first'}}, None)
        g._on_message({'type': 'send', 'payload': {'type': 'gametext', 'kind': 'log', 'text': 'second'}}, None)
        self.assertLess(time.time() - t0, 0.5)
        self.assertFalse(g.drain(0.2))                  # still waiting for the lock
        held.release()
        self.assertTrue(g.drain(2))
        self.assertEqual(got, ['first', 'second'])

    def test_detached_comes_after_the_messages_before_it(self):
        g = bare_game()
        g._on_message({'type': 'send', 'payload': {'type': 'log', 'src': 'A', 'text': 'last words', 'frame': 1}}, None)
        g._on_detached(999, 'process-terminated')       # not our game's pid: no finalize
        self.assertTrue(g.drain(2))
        self.assertEqual([e['type'] for e in g.events], ['log', 'detached'])

    def test_a_failing_handler_does_not_stop_the_rest(self):
        g = bare_game()
        g.on_gametext = mock.Mock(side_effect=[RuntimeError('boom'), None])
        with mock.patch('sys.stderr'):
            g._on_message({'type': 'send', 'payload': {'type': 'gametext', 'kind': 'log', 'text': 'a'}}, None)
            g._on_message({'type': 'send', 'payload': {'type': 'log', 'src': 'A', 'text': 'b', 'frame': 1}}, None)
            self.assertTrue(g.drain(2))
        self.assertEqual([e['text'] for e in g.events], ['b'])

    def test_finalize_s_end_mark_lets_a_later_message_through(self):
        g = bare_game()
        g._msgq.put(None)                               # finalize's mark, with nothing queued
        g._on_message({'type': 'send', 'payload': {'type': 'log', 'src': 'A', 'text': 'after', 'frame': 1}}, None)
        self.assertTrue(g.drain(2))
        self.assertEqual([e['text'] for e in g.events], ['after'])


class StopTest(unittest.TestCase):
    def dead_game(self):
        g = bare_game()
        g.pid, g.owned = 4242, True
        g.link = rpclink.Watch(clock=Clock())
        g.link.dead_since = 1.0
        g.finalize = lambda why: {'why': why}
        return g

    def test_a_game_that_does_not_answer_is_end_tasked(self):
        g = self.dead_game()
        calls = []
        with mock.patch.multiple(game.winproc, alive=lambda pid: True, kill=lambda pid: calls.append(('kill', pid)),
                                 wait_exit=lambda pid, s: True, main_window=lambda pid: [1],
                                 post_close=lambda w: calls.append(('close', w))):
            out = g.stop('End')
        self.assertEqual(calls, [('kill', 4242)])       # no window close and 8 s wait first
        self.assertEqual(out, {'why': 'End'})

    def test_quick_stop_end_tasks_a_live_game_without_the_recording_close(self):
        # the session ends: Windows allows seconds, so no window close, no 8 s wait and no recording close
        g = self.dead_game()
        g.link.dead_since = None                        # the game answers
        g.recording, g.rpc = True, object()
        g.alive = lambda: True
        g.job = mock.Mock(side_effect=AssertionError('no recording close on a quick stop'))
        calls = []
        with mock.patch.multiple(game.winproc, alive=lambda pid: True, kill=lambda pid: calls.append(('kill', pid)),
                                 wait_exit=lambda pid, s: True, main_window=lambda pid: [1],
                                 post_close=lambda w: calls.append(('close', w))):
            out = g.stop('session end', quick=True)
        self.assertEqual(calls, [('kill', 4242)])
        self.assertEqual(out, {'why': 'session end'})

    def test_shutdown_quick_stops_the_game_quickly(self):
        from daemon import Daemon
        d = Daemon(sym=None, types=None)
        g = mock.Mock()
        g.needs_stop.return_value = True
        g.stop.return_value = {'run': 'r1'}
        d.game = g
        with mock.patch.object(d, '_exit_soon'), mock.patch.object(d, '_you_end'):
            d.op_shutdown(quick=True)
        g.stop.assert_called_once_with('session end', quick=True)

    def test_the_recording_close_is_bounded(self):
        g = self.dead_game()
        g.link.dead_since = None                        # not yet found dead: the call itself hangs
        g.recording, g.rpc = True, object()
        g.alive = lambda: True
        g.job = lambda *a: threading.Event().wait()     # never answers
        with mock.patch.object(game, 'RECORD_CLOSE_WAIT_S', 0.2):
            t0 = time.time()
            r = g._you_close_recording()
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(r['closed'], False)
        self.assertIn('no answer from the game', r['why'])


class StatusTest(unittest.TestCase):
    def test_status_names_the_game_that_does_not_answer(self):
        from daemon import Daemon
        d = Daemon(sym=None, types=None)
        g = bare_game()
        g.pid, g.owned = 77, True
        g.alive = lambda: True
        g.link = rpclink.Watch(clock=Clock())
        g.link.dead_since = 1.0
        g.status = mock.Mock(side_effect=AssertionError('no call to a dead game'))
        d.game = g
        out = d.op_status()
        self.assertEqual(out['game']['pid'], 77)
        self.assertTrue(out['game']['link']['dead'])
        self.assertIn('the game does not answer the engine', out['lines'][0])

    def test_the_window_keeps_the_game_and_says_why(self):
        import viewer
        d = mock.Mock()
        d.game.rpc = object()
        d.game.alive.return_value = True
        d.game.pid = 5
        d.game.link_state.return_value = {'dead': True, 'silent_s': 20.0}
        d.game.status.side_effect = AssertionError('no call to a dead game')
        for name in ('capture_status', 'audio_status', 'players', 'revived_status'):
            getattr(d, name).return_value = None
        d.inbox.unread.return_value = []
        v = viewer.ViewerServer.__new__(viewer.ViewerServer)
        v.daemon, v.port = d, 1
        v._last_game = {'pid': 5, 'frame': 6342, 'playing': 1}
        snap = v.snapshot()
        self.assertEqual(snap['link'], {'dead': True, 'silent_s': 20.0})
        self.assertEqual(snap['game']['frame'], 6342)
        self.assertTrue(snap['game']['link_dead'])


if __name__ == '__main__':
    unittest.main()
