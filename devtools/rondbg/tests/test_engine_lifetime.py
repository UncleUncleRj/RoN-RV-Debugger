"""The engine's lifetime in app mode: the TCP port's token, no idle exit, clients that never start an engine,
the settings a killed program left, and view."""
import json
import os
import socket
import subprocess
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
import appmode  # noqa: E402
import daemon  # noqa: E402
import mcp_server  # noqa: E402
import rondbg  # noqa: E402
import settings  # noqa: E402
import winproc  # noqa: E402


# The shared contracts' exact texts: what a client says without an engine, and what view says.
NOT_RUNNING = ("RoN-RV-Debugger's engine is not running. Open RoN-RV-Debugger (or press Restart engine), "
               "then try again.")


VIEW_TEXT = 'The RoN-RV-Debugger window shows the game (%d viewer connection(s)).'


class QuietGame:
    """A running game with nothing to report: status() answers None."""
    rpc = None
    run = None
    owned = False
    pid = 1

    def status(self):
        return None

    def alive(self):
        return True

    def needs_stop(self):
        return False


class LifetimeTest(unittest.TestCase):
    """The program owns the engine: the TCP port wants the port file's token, there is no idle exit, clients
    never start an engine, a killed program's settings come back at the next start, and view names the window.
    The HTTP secret is in test_viewer.py."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.base = Path(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.marker = self.base / 'state' / 'restore.json'      # no marker unless a test makes one
        self.logged = []                                         # what the daemon writes to daemon.log
        for p in (mock.patch.object(daemon, 'MARKER', self.marker),
                  mock.patch.object(daemon, '_log', self.logged.append)):
            p.start()
            self.addCleanup(p.stop)

    def app_mode(self):
        p = mock.patch.object(appmode, 'APP', True)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def new_daemon():
        return daemon.Daemon(sym=object(), types=object())     # nothing here reads symbols or types

    def serve_tcp(self, d):
        srv = daemon._Server(('127.0.0.1', 0), daemon._Handler)
        srv.daemon_obj = d
        threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)               # cleanups run last-in first-out: shutdown, then close
        return srv.server_address[1]

    @staticmethod
    def ask(port, req):
        with socket.create_connection(('127.0.0.1', port), timeout=5) as s:
            s.sendall((json.dumps(req) + '\n').encode('utf-8'))
            buf = b''
            while not buf.endswith(b'\n'):
                chunk = s.recv(1 << 16)
                if not chunk:
                    break
                buf += chunk
        return json.loads(buf.decode('utf-8'))

    # -- the TCP port ----------------------------------------------------------------------------------
    def test_tcp_requires_token_in_app_mode(self):
        self.app_mode()
        d = self.new_daemon()
        d.game = QuietGame()
        self.assertRegex(d.token, r'^[0-9a-f]{32}$')
        port = self.serve_tcp(d)
        bad = {'ok': False, 'error': 'bad token'}
        self.assertEqual(self.ask(port, {'id': 4, 'op': 'status', 'args': {}}), dict(bad, id=4))
        self.assertEqual(self.ask(port, {'id': 5, 'op': 'status', 'args': {}, 'token': 'f' * 32}), dict(bad, id=5))
        rep = self.ask(port, {'id': 6, 'op': 'status', 'args': {}, 'token': d.token})
        self.assertEqual((rep['id'], rep['ok']), (6, True), rep)
        self.assertNotEqual(self.new_daemon().token, d.token)       # a new token at every start

    def test_tcp_token_only_in_app_mode(self):
        d = self.new_daemon()
        port = self.serve_tcp(d)
        rep = self.ask(port, {'id': 1, 'op': 'status', 'args': {}})
        self.assertTrue(rep['ok'], rep)

    # -- lifetime --------------------------------------------------------------------------------------
    def test_no_idle_exit_in_app_mode(self):
        d = self.new_daemon()
        d.last = 1000.0
        later = 1000.0 + daemon.IDLE_S + 1
        self.assertTrue(d.should_idle_exit(later))                  # outside app mode the idle exit stays
        self.assertFalse(d.should_idle_exit(1000.0 + daemon.IDLE_S - 1))
        self.app_mode()
        self.assertFalse(d.should_idle_exit(later))
        self.assertFalse(d.should_idle_exit(later + 365 * 86400))

    # -- clients ---------------------------------------------------------------------------------------
    def test_client_never_spawns_in_app_mode(self):
        self.app_mode()
        port_file = self.base / 'port.json'
        with mock.patch.object(rondbg, 'PORT_FILE', port_file), \
                mock.patch.object(rondbg, 'ensure_daemon', side_effect=AssertionError('a client started an engine')), \
                mock.patch('subprocess.Popen') as popen:
            self.assertEqual(rondbg.request('status', {}), {'ok': False, 'error': NOT_RUNNING})
            # the port file of an engine that was killed: nothing answers at its port
            with socket.socket() as s:
                s.bind(('127.0.0.1', 0))
                gone = s.getsockname()[1]
            port_file.write_text(json.dumps({'port': gone, 'http_port': 0, 'pid': 4242, 'version': '0.1.0',
                                             'token': 'ab' * 16}), encoding='utf-8')
            self.assertEqual(rondbg.request('status', {}), {'ok': False, 'error': NOT_RUNNING})
        popen.assert_not_called()
        self.assertEqual(rondbg.format_reply({'ok': False, 'error': NOT_RUNNING}), [NOT_RUNNING])

    def test_client_without_port_file_says_not_running(self):
        self.app_mode()
        with mock.patch.object(rondbg, 'PORT_FILE', self.base / 'port.json'), \
                mock.patch.object(rondbg, 'ensure_daemon', side_effect=AssertionError('a client started an engine')), \
                mock.patch('subprocess.Popen') as popen:
            rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                                     'params': {'name': 'status', 'arguments': {}}})
        self.assertEqual(rep['result'], {'content': [{'type': 'text', 'text': NOT_RUNNING}], 'isError': True})
        popen.assert_not_called()

    # -- the settings a killed program left ------------------------------------------------------------
    def make_marker(self, pid):
        """A killed run's leftovers: test settings in the game's settings folder, their backups, and the
        restore marker naming pid. -> (settings folder, the original rise2.ini bytes)."""
        user = self.base / 'Rise of Nations'
        user.mkdir()
        original = b'[RISE OF NATIONS]\r\nWindowed Width=3840\r\nFullscreen=2\r\n'
        (user / 'rise2.ini').write_bytes(original)
        b = settings.Backup(user, self.marker, self.base / 'state' / 'backup')
        b.save(['rise2.ini', 'autostart.ini'], run='2026-12-01-001')
        b.set_pid(pid)
        (user / 'rise2.ini').write_bytes(b'[RISE OF NATIONS]\r\nFullscreen=0\r\n')
        (user / 'autostart.ini').write_bytes(b'[CONTROL]\r\nUSEAUTOSTART=1\r\n')
        return user, original

    def test_daemon_start_restores_dead_marker(self):
        ended = subprocess.Popen([sys.executable, '-P', '-E', '-c', 'pass'])
        ended.wait()
        user, original = self.make_marker(ended.pid)
        self.app_mode()
        self.new_daemon()
        self.assertEqual((user / 'rise2.ini').read_bytes(), original)
        self.assertFalse((user / 'autostart.ini').exists())             # there was none before the run
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.logged, ['settings: restored what run 2026-12-01-001 left: rise2.ini, '
                                       'autostart.ini (removed)'])

    def stand_in(self):
        """A process standing in for the game a crashed engine left running (the only process a test ends)."""
        p = subprocess.Popen([sys.executable, '-P', '-E', '-c', 'import time; time.sleep(120)'])

        def end():
            if p.poll() is None:
                p.kill()
            p.wait(10)
        self.addCleanup(end)
        return p

    def test_daemon_start_ends_the_game_its_engine_left(self):
        # the engine crashed in a game: the game runs on, hidden, on the test settings; <state>'s marker is
        # always this program's, so the next engine ends that game and puts the person's settings back
        left = self.stand_in()
        user, original = self.make_marker(left.pid)
        test_settings = (user / 'rise2.ini').read_bytes()
        is_game = lambda pid: pid == left.pid and winproc.alive(pid)      # noqa: E731  the stand-in is "the game"
        with mock.patch.object(winproc, 'game_running', is_game):
            self.new_daemon()                           # outside app mode the restore op does it
            self.assertIsNone(left.poll())
            self.assertTrue(self.marker.exists())
            self.assertEqual((user / 'rise2.ini').read_bytes(), test_settings)
            self.app_mode()
            self.new_daemon()
        self.assertIsNotNone(left.wait(10))
        self.assertEqual((user / 'rise2.ini').read_bytes(), original)
        self.assertFalse((user / 'autostart.ini').exists())
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.logged, ['settings: ended the game run 2026-12-01-001 left running (pid %d)' % left.pid,
                                       'settings: restored what run 2026-12-01-001 left: rise2.ini, '
                                       'autostart.ini (removed)'])

    def test_daemon_start_keeps_a_game_it_cannot_end(self):
        user, _original = self.make_marker(4242)
        test_settings = (user / 'rise2.ini').read_bytes()
        self.app_mode()
        with mock.patch.object(winproc, 'game_running', lambda pid: pid == 4242), \
                mock.patch.object(winproc, 'kill', return_value=False) as kill, \
                mock.patch.object(winproc, 'wait_exit', return_value=False):
            self.assertIsNotNone(self.new_daemon().token)       # the engine starts all the same
        kill.assert_called_once_with(4242)
        self.assertTrue(self.marker.exists())
        self.assertEqual((user / 'rise2.ini').read_bytes(), test_settings)
        self.assertEqual(len(self.logged), 1)
        self.assertIn('could not end the game run 2026-12-01-001 left running (pid 4242)', self.logged[0])

    def test_daemon_start_never_ends_a_reused_pid(self):
        # the marker's pid now belongs to another program (this test's own process): never ended, and the
        # settings come back since the game is gone
        user, original = self.make_marker(os.getpid())
        self.app_mode()
        with mock.patch.object(winproc, 'kill') as kill:
            self.new_daemon()
        kill.assert_not_called()
        self.assertEqual((user / 'rise2.ini').read_bytes(), original)
        self.assertFalse(self.marker.exists())

    def test_daemon_start_survives_a_broken_marker(self):
        ended = subprocess.Popen([sys.executable, '-P', '-E', '-c', 'pass'])
        ended.wait()
        self.make_marker(ended.pid)
        (self.base / 'state' / 'backup' / 'rise2.ini').unlink()        # a backup someone deleted
        self.app_mode()
        self.assertIsNotNone(self.new_daemon().token)                   # the engine starts all the same
        self.assertTrue(self.marker.exists())                           # kept for "restore"
        self.assertEqual(len(self.logged), 1)
        self.assertIn('could not restore what run 2026-12-01-001 left', self.logged[0])
        for text in ('["not", "an", "object"]', '{"run": "x", "pid": "not a pid", "files": {}}'):
            self.marker.write_text(text, encoding='utf-8')               # a marker someone edited
            self.assertIsNotNone(self.new_daemon().token)
        self.assertEqual(len(self.logged), 3, self.logged)

    # -- view ------------------------------------------------------------------------------------------
    def test_view_in_app_mode(self):
        self.app_mode()
        d = self.new_daemon()
        d.viewer = types.SimpleNamespace(url='http://127.0.0.1:5185/', port=5185, started=time.time())
        with mock.patch.object(winproc, 'open_in_browser') as browser:
            t0 = time.time()
            rep = d.handle({'op': 'view', 'args': {'open': True}})
            self.assertLess(time.time() - t0, 2)                        # no wait for a tab to come back
            self.assertEqual(rep['data']['lines'], [VIEW_TEXT % 0])
            d.hub.subscribe()                                           # the window's event stream
            rep = d.handle({'op': 'view', 'args': {'open': True}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['lines'], [VIEW_TEXT % 1])
        browser.assert_not_called()


if __name__ == '__main__':
    unittest.main()
