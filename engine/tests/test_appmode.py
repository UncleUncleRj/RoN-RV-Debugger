"""App mode (appmode.py): the state folder, the version, the rvdbg names, no walks up the folder tree,
the port file, Frida's temporary folder, and the engine's lifetime (token, no idle exit, clients that never
start an engine, the settings a killed program left, view)."""
import argparse
import ast
import importlib
import importlib.util
import io
import json
import os
import shutil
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

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import appmode  # noqa: E402
import atlas  # noqa: E402
import common  # noqa: E402
import daemon  # noqa: E402
import mcp_server  # noqa: E402
import rondbg  # noqa: E402
import settings  # noqa: E402
import winproc  # noqa: E402

# The shared contracts' exact texts: what a client says without an engine, and what view says.
NOT_RUNNING = ("RoN-RV-Debugger's engine is not running. Open RoN-RV-Debugger (or press Restart engine), "
               "then try again.")
VIEW_TEXT = 'The RoN-RV-Debugger window shows the game (%d viewer connection(s)).'

# Strings that may still say rondbg: internal names, never shown to anyone.
INTERNAL_RONDBG = {
    'rondbg_cap.dll',               # the capture DLL's file (capture/build.ps1 names it)
    'Local\\rondbg-frame-%d',       # shared memory names fixed in capture/rondbg_cap.c
    'Local\\rondbg-audio-%d',
    'rondbg.py',                    # the CLI module's file (module names stay)
}

# Run with a copy of the engine inside a tree that looks like the RoN workspace (argv[1] = that copy).
WALK_PROBE = r'''
import json
import sys
sys.path.insert(0, sys.argv[1])
import atlas
import common
import settings

def get(url, timeout=30):
    if url.endswith('sitemap.xml'):
        return '<urlset><url><loc>%sre/online.html</loc></url></urlset>' % atlas.SITE
    return '<main><h2 id="online">Online page</h2><p>kingfisher</p></main>'

run = settings.new_run_dir(common.runs_root())
index = atlas.AtlasIndex.load(get=get)
print(json.dumps({'run': str(run), 'pdb_types': str(common.pdb_types_script()), 'source': index.source,
                  'online': len(index.search('kingfisher')), 'local': len(index.search('zebrafish'))}))
'''


def reload_engine():
    importlib.reload(appmode)
    importlib.reload(common)


def load_copy(path):
    """A copy of appmode.py loaded from another folder (its own version.txt), outside sys.modules."""
    spec = importlib.util.spec_from_file_location('appmode_copy', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def docstrings(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and \
                    isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


class AppModeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.base = Path(tmp.name)
        self.addCleanup(tmp.cleanup)            # cleanups run last-in first-out:
        self.addCleanup(reload_engine)          # 2. the modules again, under the run's own environment
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)               # 1. the environment

    def fresh(self, **env):
        """Reload appmode and common under env: a str sets a variable, None unsets it. Every other RVDBG_
        variable is dropped, and RVDBG_STATE is a new folder unless given."""
        for k in [k for k in os.environ if k.upper().startswith('RVDBG_')]:
            del os.environ[k]
        env.setdefault('RVDBG_STATE', str(self.base / 'state'))
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        reload_engine()

    # -- folders -------------------------------------------------------------------------------------
    def test_state_from_env(self):
        state = self.base / 'my state'
        self.fresh(RVDBG_STATE=str(state))
        self.assertEqual(appmode.STATE, state)
        self.assertTrue(state.is_dir())                         # created on import
        self.assertTrue(common.TMP.is_relative_to(appmode.STATE))
        self.assertEqual(appmode.state_path('runs', 'x'), state / 'runs' / 'x')
        self.assertEqual(appmode.PORT_FILE, state / 'port.json')
        self.assertEqual(common.PORT_FILE, appmode.PORT_FILE)
        self.assertEqual(common.MARKER, state / 'restore.json')
        self.assertEqual(common.BACKUP_DIR, state / 'backup')
        self.assertEqual(common.runs_root(), state / 'runs')
        self.assertTrue(common.CACHE_DIR.is_relative_to(state))

    def test_default_state_outside_app_mode(self):
        self.fresh(RVDBG_STATE=None, LOCALAPPDATA=str(self.base / 'Local'))
        self.assertFalse(appmode.APP)
        self.assertEqual(appmode.STATE, self.base / 'Local' / 'RoN-RV-Debugger' / 'state')
        self.assertTrue(appmode.STATE.is_dir())

    def test_app_mode_needs_state(self):
        self.fresh(RVDBG_APP='1')
        self.assertTrue(appmode.APP)
        with self.assertRaises(SystemExit) as e:
            self.fresh(RVDBG_APP='1', RVDBG_STATE=None, LOCALAPPDATA=str(self.base / 'Local'))
        self.assertIn('RVDBG_STATE', str(e.exception.code))
        self.assertFalse((self.base / 'Local').exists())

    def test_no_project_walk(self):
        tree = self.base / 'RoN'
        (tree / 'decomp' / 'ron-ee-6674863f' / 'runs').mkdir(parents=True)
        (tree / 'decomp' / 'ron-ee-6674863f' / 'scripts').mkdir()
        (tree / 'decomp' / 'ron-ee-6674863f' / 'scripts' / 'pdb_types.py').write_text('', encoding='utf-8')
        pages = tree / 'RoN-Engine-Atlas' / 'deploy' / 're'
        pages.mkdir(parents=True)
        (pages / 'local.html').write_text('<main><h2 id="local">Checkout only</h2><p>zebrafish</p></main>',
                                          encoding='utf-8')
        eng = tree / 'RoN-RV-Debugger' / 'engine'
        eng.mkdir(parents=True)
        for f in ENGINE.glob('*.py'):
            shutil.copy2(f, eng / f.name)
        probe = self.base / 'probe.py'
        probe.write_text(WALK_PROBE, encoding='utf-8')
        state = self.base / 'state'
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith('RVDBG_')}
        env.update(RVDBG_APP='1', RVDBG_STATE=str(state))
        p = subprocess.run([sys.executable, '-P', '-E', str(probe), str(eng)], env=env, cwd=str(eng),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(Path(out['run']).parent, state / 'runs')
        self.assertEqual(list((tree / 'decomp' / 'ron-ee-6674863f' / 'runs').iterdir()), [])
        self.assertEqual(Path(out['pdb_types']), eng / 'vendor' / 'pdb_types.py')
        self.assertTrue(out['source'].startswith('online Atlas'), out['source'])
        self.assertEqual((out['online'], out['local']), (1, 0))

    def test_shots_default(self):
        self.fresh(RVDBG_USER_SHOTS=None)
        self.assertEqual(appmode.USER_SHOTS.name, 'RoN-RV-Debugger')
        self.assertEqual(common.user_shots_dir(), appmode.USER_SHOTS)
        shots = self.base / 'shots'
        self.fresh(RVDBG_USER_SHOTS=str(shots))
        self.assertEqual(appmode.USER_SHOTS, shots)
        self.assertEqual(common.user_shots_dir(), shots)

    # -- version and names ---------------------------------------------------------------------------
    def test_version_from_env(self):
        self.fresh(RVDBG_VERSION='9.9.9')
        self.assertEqual(appmode.VERSION, '9.9.9')
        self.assertEqual(common.VERSION, '9.9.9')
        self.fresh()
        copy = self.base / 'engine' / 'appmode.py'
        copy.parent.mkdir()
        shutil.copy2(ENGINE / 'appmode.py', copy)
        (copy.parent / 'version.txt').write_text('﻿0.1.0\r\n', encoding='utf-8')   # as PowerShell writes it
        self.assertEqual(load_copy(copy).VERSION, '0.1.0')
        (copy.parent / 'version.txt').unlink()
        self.assertEqual(load_copy(copy).VERSION, '0.0.0-dev')

    def test_user_facing_names(self):
        init = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}})['result']
        self.assertEqual(init['serverInfo']['name'], 'rvdbg')
        self.assertNotIn('rondbg', init['instructions'].lower())
        parser = rondbg.build_parser()
        usage = parser.format_help()
        self.assertIn('rvdbg', usage)
        self.assertNotIn('rondbg', usage.lower())
        subs = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        for name, sub in subs.choices.items():
            self.assertNotIn('rondbg', sub.format_help().lower(), name)
        seen = {}

        def urlopen(req, timeout=None):
            seen['ua'] = req.get_header('User-agent')
            return io.BytesIO(b'page')
        with mock.patch.object(atlas.urllib.request, 'urlopen', urlopen):
            self.assertEqual(atlas._get(atlas.SITE + 'sitemap.xml'), 'page')
        self.assertTrue(seen['ua'].startswith('rvdbg/'), seen['ua'])
        self.assertEqual(appmode.MUTEX, 'Local\\rvdbg-daemon')

    def test_no_rondbg_strings_left(self):
        """Every string the engine shows (messages, help, names, headers) says rvdbg; only internal names
        keep rondbg. Docstrings are for developers and are not counted."""
        found = []
        for f in sorted(ENGINE.glob('*.py')):
            tree = ast.parse(f.read_text(encoding='utf-8'))
            docs = docstrings(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs \
                        and 'rondbg' in node.value.lower() and node.value not in INTERNAL_RONDBG:
                    found.append('%s:%d %r' % (f.name, node.lineno, node.value[:80]))
        self.assertEqual(found, [])

    # -- the daemon's files ----------------------------------------------------------------------------
    def test_port_file_c3_fields(self):
        path = self.base / 'port.json'
        daemon._write_port_file(path, 50001, 5185, 'ab' * 16)
        info = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(info, {'port': 50001, 'http_port': 5185, 'pid': os.getpid(), 'version': appmode.VERSION,
                                'token': 'ab' * 16})
        self.assertEqual([p.name for p in self.base.iterdir()], ['port.json'])     # nothing half-written left

    def test_tmp_cleanup_skips_locked(self):
        self.fresh()
        tmp = appmode.state_path('tmp')
        busy, stale, recent = tmp / 'frida-busy', tmp / 'frida-stale', tmp / 'frida-recent'
        for d in (busy, stale, recent):
            d.mkdir(parents=True)
            (d / 'frida-agent-32.dll').write_bytes(b'MZ')
            (d / 'frida-helper-32.exe').write_bytes(b'MZ')
        old = time.time() - 2 * 3600
        for d in (busy, stale):
            os.utime(d, (old, old))
        logs = []
        with open(busy / 'frida-agent-32.dll', 'rb'):
            removed, kept = appmode.use_state_tmp(log=logs.append)
        self.assertEqual((os.environ['TEMP'], os.environ['TMP']), (str(tmp), str(tmp)))
        self.assertEqual((removed, kept), (['frida-stale'], ['frida-busy']))
        self.assertFalse(stale.exists())
        self.assertEqual(sorted(p.name for p in busy.iterdir()),          # kept whole, not half deleted
                         ['frida-agent-32.dll', 'frida-helper-32.exe'])
        self.assertTrue(recent.exists())
        self.assertTrue(any('frida-busy' in line for line in logs), logs)

    def test_tmp_cleanup_never_follows_a_junction(self):
        try:
            import _winapi
            create = _winapi.CreateJunction
        except (ImportError, AttributeError):
            self.skipTest('no junctions here')
        self.fresh()
        tmp = appmode.state_path('tmp')
        tmp.mkdir(parents=True)
        outside = self.base / 'outside'
        outside.mkdir()
        (outside / 'keep.txt').write_text('keep', encoding='utf-8')
        old = time.time() - 2 * 3600
        os.utime(outside, (old, old))               # old enough to go, seen through the link
        link = tmp / 'link'
        create(str(outside), str(link))
        removed, _kept = appmode.use_state_tmp(log=lambda s: None)
        self.assertEqual(removed, [])
        self.assertTrue(os.path.lexists(link))      # left alone: not even renamed
        self.assertTrue((outside / 'keep.txt').exists())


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

    def test_daemon_start_keeps_a_live_marker(self):
        user, _original = self.make_marker(4242)
        test_settings = (user / 'rise2.ini').read_bytes()
        self.new_daemon()                               # outside app mode the restore op does it
        self.assertTrue(self.marker.exists())
        self.app_mode()
        with mock.patch.object(winproc, 'game_running', lambda pid: pid == 4242):
            self.new_daemon()                           # its game still runs on the test settings
        self.assertTrue(self.marker.exists())
        self.assertEqual((user / 'rise2.ini').read_bytes(), test_settings)
        self.assertEqual(len(self.logged), 1)
        self.assertIn('left its game running (pid 4242)', self.logged[0])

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
