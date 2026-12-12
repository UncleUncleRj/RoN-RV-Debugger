"""The engine slot (slot.py): the app's engine takes it back from a standalone rondbg, an idle one at once and
one that runs a game only on Restart engine, and says in one sentence what stands in the way otherwise."""
import json
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import slot  # noqa: E402


class FakeDaemon:
    """A stand-in standalone rondbg on a local port: answers status (with or without a game) and shutdown,
    and records what it was asked."""

    def __init__(self, game=False):
        self.game = game
        self.requests = []
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                for raw in self.rfile:
                    req = json.loads(raw.decode('utf-8'))
                    outer.requests.append(req)
                    data = {'game': {'pid': 99} if outer.game else None} if req['op'] == 'status' else \
                        {'lines': ['daemon exiting']}
                    self.wfile.write((json.dumps({'id': req['id'], 'ok': True, 'data': data}) + '\n').encode())
                    self.wfile.flush()

        self.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def ops(self):
        return [r['op'] for r in self.requests]

    def port_file(self, folder):
        path = Path(folder) / 'port.json'
        path.write_text(json.dumps({'port': self.server.server_address[1], 'http_port': 0, 'pid': 4242,
                                    'version': '0.5.1', 'token': 'tok'}), encoding='utf-8')
        return path

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Lock:
    """try_lock: taken until the stand-in daemon has been asked to shut down (or never, with stuck=True)."""

    def __init__(self, daemon=None, stuck=False):
        self.daemon, self.stuck, self.calls = daemon, stuck, 0

    def __call__(self):
        self.calls += 1
        if self.stuck or self.daemon is None or 'shutdown' not in self.daemon.ops:
            return None
        return 'HANDLE'


class SlotTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='slot-')
        self.lines = []

    def take(self, lock, holder, take_over=False, **kw):
        return slot.take(lock, holder, take_over, self.lines.append, sleep=lambda s: None, **kw)

    def daemon(self, game=False):
        d = FakeDaemon(game)
        self.addCleanup(d.close)
        return d

    def test_free_slot_is_taken_without_looking_further(self):
        self.assertEqual(self.take(lambda: 'HANDLE', Path(self.dir) / 'missing.json'), ('HANDLE', None))
        self.assertEqual(self.lines, [])

    def test_holder_without_port_file(self):
        self.assertEqual(self.take(Lock(), Path(self.dir) / 'port.json'), (None, slot.UNKNOWN))

    def test_holder_that_does_not_answer(self):
        d = self.daemon()
        holder = d.port_file(self.dir)
        d.close()
        h, why = self.take(Lock(), holder)
        self.assertIsNone(h)
        self.assertEqual(why, slot.NO_ANSWER % 4242)

    def test_idle_holder_is_shut_down_and_the_slot_taken(self):
        d = self.daemon()
        self.assertEqual(self.take(Lock(d), d.port_file(self.dir)), ('HANDLE', None))
        self.assertEqual(d.ops, ['status', 'shutdown'])
        self.assertTrue(all(r['token'] == 'tok' and r['args'] == {'_source': 'host'} for r in d.requests))
        self.assertIn('asking it to shut down', self.lines[0])
        self.assertIn('the engine slot is ours', self.lines[-1])

    def test_holder_with_a_game_is_left_alone_at_start(self):
        d = self.daemon(game=True)
        h, why = self.take(Lock(d), d.port_file(self.dir))
        self.assertIsNone(h)
        self.assertEqual(why, slot.GAME % 4242)
        self.assertEqual(d.ops, ['status'])
        self.assertIn('press Restart engine', why)

    def test_restart_engine_takes_over_a_game(self):
        d = self.daemon(game=True)
        self.assertEqual(self.take(Lock(d), d.port_file(self.dir), take_over=True), ('HANDLE', None))
        self.assertEqual(d.ops, ['status', 'shutdown'])
        self.assertIn('runs a game', self.lines[0])

    def test_slot_still_taken_after_shutdown(self):
        d = self.daemon()
        now = [0.0]

        def sleep(s):
            now[0] += s
        h, why = slot.take(Lock(d, stuck=True), d.port_file(self.dir), False, self.lines.append, sleep=sleep,
                           clock=lambda: now[0])
        self.assertIsNone(h)
        self.assertEqual(why, slot.STILL % (4242, slot.FREE_WAIT_S))
        self.assertGreaterEqual(now[0], slot.FREE_WAIT_S)

    def test_runs_game_reads_only_an_ok_reply(self):
        self.assertTrue(slot.runs_game({'ok': True, 'data': {'game': {}}}))
        self.assertFalse(slot.runs_game({'ok': True, 'data': {'game': None}}))
        self.assertFalse(slot.runs_game({'ok': False, 'error': 'x', 'data': {'game': {}}}))

    def test_sentences_fit_the_banner(self):
        # app.js capitalises the first letter and adds the full stop; viewer-app/status.js (renderPicState)
        # adds ". Restart it ..."
        for text in (slot.UNKNOWN, slot.GAME % 1, slot.NO_ANSWER % 1, slot.STILL % (1, 30)):
            self.assertFalse(text.endswith('.'), text)
            self.assertNotIn('\n', text)


if __name__ == '__main__':
    unittest.main()
