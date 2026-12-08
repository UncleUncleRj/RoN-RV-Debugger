"""A crash caught before the game dies (docs/debug-sessions.md "The memory dump"): agent.js waits in
UnhandledExceptionFilter for crash-dumped; the engine dumps on a thread of its own and always answers, within
CRASH_REPLY_S whatever happened. Fakes only: the game is never started."""
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import daemon as daemon_mod  # noqa: E402
import game  # noqa: E402
import incident  # noqa: E402
import test_dumpwriter  # noqa: E402  its 32-bit child process (Child)
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from symbols import Symbols  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)


class FakeGame:
    """The game as _on_crash_filter sees it: a pid (none: no module is found) and post()."""
    def __init__(self):
        self.pid = None
        self.posts = []
        self.cond = threading.Condition()

    def post(self, msg):
        with self.cond:
            self.posts.append((time.monotonic(), msg))
            self.cond.notify_all()
        return True

    def wait_posts(self, n, timeout):
        with self.cond:
            self.cond.wait_for(lambda: len(self.posts) >= n, timeout)
            return list(self.posts)


def crash_event(n, code):
    return {'type': 'crash-filter', 'id': n, 'code': code, 'address': 0x00401234, 'threadId': 4242,
            'ptrs': 0x0019F000, 'frame': 900}


class CrashReplyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='crash-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.book = incident.Book(self.tmp / 'run', clock=time.time, free_bytes=lambda p: 1 << 40, player='agent')
        q = mock.patch.object(daemon_mod, '_log', lambda line: None)     # daemon.log lines: not the test's output
        q.start()
        self.addCleanup(q.stop)
        self.d = Daemon(sym=S, types=P)
        self.g = FakeGame()
        self.d.game = self.g
        self.opened = []

        def crash_filter(text, where):
            inc = self.book.open('crash', text, frame=900, game_time=None, where=where)
            inc.dump_pending = threading.Event()
            self.opened.append(inc)
            return inc
        self.d.recorder = types.SimpleNamespace(crash_filter=crash_filter)

    def test_crash_reply_always_sent(self):
        self.assertEqual(daemon_mod.CRASH_REPLY_S, 10.0)

        # the dump fails: the faulting thread is released at once, incident.txt still written
        def broken(inc, crash=None):
            raise RuntimeError('dbghelp went away')
        self.d._dump = broken
        t0 = time.monotonic()
        self.d._on_crash_filter(crash_event(1, 0xC0000005), self.g)
        self.assertLess(time.monotonic() - t0, 0.5)             # never on Frida's message thread
        posts = self.g.wait_posts(1, 5)
        self.assertEqual([m for _t, m in posts], [{'type': 'crash-dumped', 'id': 1}])
        inc1 = self.opened[0]
        self.assertTrue(inc1.dump_pending.wait(5))
        self.assertEqual(inc1.text, 'the game crashed: exception 0xC0000005 (access violation) in no module')

        # the dump hangs (20 s): the timer releases the game (10 s in the app, 0.5 s here); one reply only
        gate = threading.Event()
        self.addCleanup(gate.set)
        started = threading.Event()

        def hangs(inc, crash=None):
            started.set()
            gate.wait(20)
            with inc.book.lock:
                inc.files['dump.txt'] = inc.files['game.dmp'] = 'written'
        self.d._dump = hangs
        with mock.patch.object(daemon_mod, 'CRASH_REPLY_S', 0.5):
            t0 = time.monotonic()
            self.d._on_crash_filter(crash_event(2, 0xC0000094), self.g)
            self.assertLess(time.monotonic() - t0, 0.5)
            self.assertTrue(started.wait(5))
            posts = self.g.wait_posts(2, 10)
            self.assertEqual(posts[-1][1], {'type': 'crash-dumped', 'id': 2})
            self.assertLess(posts[-1][0] - t0, 10)
            inc2 = self.opened[1]
            text = (inc2.path / 'incident.txt').read_text(encoding='utf-8')
            self.assertRegex(text, r'dump\.txt +dump not finished \(0\.5 s\)')
            self.assertRegex(text, r'game\.dmp +dump not finished \(0\.5 s\)')
            gate.set()                                          # the dump finishes after all
            self.assertTrue(inc2.dump_pending.wait(5))
        self.assertEqual(len(self.g.wait_posts(3, 0.3)), 2)     # no second reply
        text = (inc2.path / 'incident.txt').read_text(encoding='utf-8')
        self.assertRegex(text, r'game\.dmp +dump not finished \(0\.5 s\); later: written')

    def test_no_recorder_releases_at_once(self):
        self.d.recorder = None
        self.d._dump = lambda inc, crash=None: self.fail('nothing to dump into')
        self.d._on_crash_filter(crash_event(7, 0xC0000005), self.g)
        self.assertEqual([m for _t, m in self.g.wait_posts(1, 5)], [{'type': 'crash-dumped', 'id': 7}])

    def test_filter_incident_is_not_dumped_twice(self):
        # the Recorder's on_severe for the filter's incident waits for that dump and only tells the agent
        inc = self.book.open('crash', 'the game crashed: x', frame=1, game_time=None)
        inc.dump_pending = threading.Event()
        inc.dump_pending.set()
        told = []
        self.d._dump = lambda inc, crash=None: self.fail('dumped twice')
        self.d._tell_severe = told.append
        self.d._on_severe(inc)
        self.assertEqual(told, [inc])

    def test_dump_of_an_ended_game(self):
        # the real _dump: the process is gone; incident.txt says why there is no dump
        inc = self.book.open('crash', 'the game crashed: y', frame=1, game_time=None)
        with mock.patch.object(daemon_mod.winproc, 'alive', lambda pid: False):
            self.g.pid = 7
            self.d._dump(inc)
        text = (inc.path / 'incident.txt').read_text(encoding='utf-8')
        self.assertRegex(text, r'dump\.txt +not made \(the game had ended\)')
        self.assertRegex(text, r'game\.dmp +not made \(the game had ended\)')


class DumpFilesTest(unittest.TestCase):
    """The real _dump on a 32-bit child that does not answer threads(): read from outside, eip only."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='dumpfiles-Usuário-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name, value in (('_log', lambda line: None), ('DUMP_RPC_S', 0.3)):
            q = mock.patch.object(daemon_mod, name, value)
            q.start()
            self.addCleanup(q.stop)
        self.child = test_dumpwriter.Child(self)
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.d = Daemon(sym=S, types=P)
        self.d.game = types.SimpleNamespace(pid=self.child.pid, rpc=types.SimpleNamespace(
            threads=lambda n: gate.wait(10)))                   # a hung game: no answer
        self.d._you_status_line = lambda: 'you (player 1, Greeks): Classical age, score 120'
        self.free = 1 << 40
        self.book = incident.Book(self.tmp / 'run', clock=time.time, free_bytes=lambda p: self.free, player='you')
        (self.tmp / 'run').mkdir()
        (self.tmp / 'run' / 'timeline.txt').write_text('03:07  2805  severe  something broke\n', encoding='utf-8')

    def test_dump_from_outside(self):
        inc = self.book.open('freeze', 'the game froze', frame=2805, game_time=None)
        self.d._dump(inc)
        dmp = (inc.path / 'game.dmp').read_bytes()
        self.assertEqual(dmp[:4], b'MDMP')
        self.assertEqual(self.book.dump_bytes, len(dmp))
        text = (inc.path / 'dump.txt').read_bytes().decode('utf-8')
        self.assertIn('Note: the game did not answer in 0.3 s: the threads were read from outside', text)
        self.assertIn('you (player 1, Greeks): Classical age, score 120', text)
        self.assertIn('03:07  2805  severe  something broke', text)
        self.assertRegex(text, r'Thread \d+\r\n  eax=')
        self.assertIn('cmd.exe', text.split('== Modules ==')[1])
        txt = (inc.path / 'incident.txt').read_text(encoding='utf-8')
        self.assertRegex(txt, r'dump\.txt +written \(threads read from outside, eip only\)')
        self.assertRegex(txt, r'game\.dmp +written, small minidump, \d+\.\d MB')

    def test_report_stack_in_dump_txt(self):
        # a severe Error::report: its stack from the report (agent.js) is dump.txt's first section
        inc = self.book.open('error', 'Unit lost its path', frame=30, game_time=None)
        inc.report_stack = {'thread_id': 4242, 'level': 2, 'text': 'Unit lost its path',
                            'frames': [0x00A2E550, 0x0057F1A3], 'regs': {'ecx': 0x10, 'eip': 0x00A2E550}}
        self.d._dump(inc)
        text = (inc.path / 'dump.txt').read_bytes().decode('utf-8')
        self.assertLess(text.index('== Stack at the report =='), text.index('== Threads =='))
        self.assertIn('ERROR report on thread 4242: Unit lost its path', text)
        self.assertIn('#01 0x0057F1A3', text)
        self.assertEqual(inc.report_stack['frames'], [0x00A2E550, 0x0057F1A3])   # the incident's own copy unchanged

    def test_low_disk_skips_the_dump_not_the_text(self):
        self.free = 1 << 30
        inc = self.book.open('error', 'Something broke', frame=30, game_time=None)
        self.d._dump(inc)
        self.assertFalse((inc.path / 'game.dmp').exists())
        self.assertTrue((inc.path / 'dump.txt').exists())
        txt = (inc.path / 'incident.txt').read_text(encoding='utf-8')
        self.assertRegex(txt, r'game\.dmp +skipped \(less than 2 GB free\)')


class GameRouteTest(unittest.TestCase):
    def game(self):
        with mock.patch.object(game.frida, 'get_local_device', lambda: None):
            g = game.Game(S, lambda: P)
        g.posted = []
        g.post = lambda msg: (g.posted.append(msg), True)[1]
        return g

    def test_crash_filter_goes_to_on_crash(self):
        g = self.game()
        got = []
        g.on_crash = got.append
        g._on_message({'type': 'send', 'payload': {'type': 'crash-filter', 'id': 3, 'threadId': 1}}, None)
        self.assertEqual([e['id'] for e in got], [3])
        self.assertEqual(g.posted, [])                          # the daemon answers, from its own thread
        self.assertEqual(list(g.events), [])                    # not the agent's ring

    def test_crash_filter_without_handler_is_released(self):
        g = self.game()
        g._on_message({'type': 'send', 'payload': {'type': 'crash-filter', 'id': 4}}, None)
        self.assertEqual(g.posted, [{'type': 'crash-dumped', 'id': 4}])


if __name__ == '__main__':
    unittest.main()
