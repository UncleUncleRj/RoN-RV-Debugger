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
import game  # noqa: E402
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
    'rondbg',                       # upstream rondbg's own state folder, %TEMP%\rondbg (coexistence guard)
    # the coexistence refusal names the other program, upstream rondbg (contract text)
    "Another rondbg engine owns the game's settings (its marker names a running game). Stop it first.",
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
        self.assertEqual(appmode.STATE, self.base / 'Local' / 'rondbg' / 'state')
        self.assertTrue(appmode.STATE.is_dir())

    def test_standalone_runs_in_the_workspace(self):
        # standalone rondbg with its default state keeps run folders in the RoN workspace it sits in
        tree = self.base / 'RoN'
        (tree / 'decomp' / 'ron-ee-6674863f').mkdir(parents=True)
        here = tree / 'RoN-RV-Debugger' / 'devtools' / 'rondbg'
        self.fresh(RVDBG_STATE=None, LOCALAPPDATA=str(self.base / 'Local'))
        self.assertEqual(common.runs_root(here), tree / 'decomp' / 'ron-ee-6674863f' / 'runs')
        self.assertEqual(common.runs_root(self.base / 'elsewhere' / 'rondbg'), appmode.state_path('runs'))
        with mock.patch.dict(os.environ, {'RVDBG_RUNS': str(self.base / 'my runs')}):
            self.assertEqual(common.runs_root(here), self.base / 'my runs')
        self.fresh(LOCALAPPDATA=str(self.base / 'Local'))                   # a state folder given: runs in it
        self.assertEqual(common.runs_root(here), appmode.state_path('runs'))
        self.fresh(RVDBG_APP='1')                                           # app mode: never the workspace
        self.assertEqual(common.runs_root(here), appmode.state_path('runs'))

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


# The contracts' exact refusal texts (Task 4).
RONDBG_OWNS = "Another rondbg engine owns the game's settings (its marker names a running game). Stop it first."
FOREIGN_GAME = ('Rise of Nations is already running (pid %d) and this program did not start it. Close it first '
                '(in Task Manager if you cannot see its window).')
PLAY_LINE = 'play: pressed PLAY (RON Revived)'


class PastGuard(Exception):
    """Raised by the first step after the coexistence guard: the start got past it."""


def no_frida(test):
    """Game() asks Frida for the local device, which unpacks Frida's helpers into TEMP: never in these tests."""
    p = mock.patch.object(game.frida, 'get_local_device', lambda: None)
    p.start()
    test.addCleanup(p.stop)


def dead_pid():
    ended = subprocess.Popen([sys.executable, '-P', '-E', '-c', 'pass'])
    ended.wait()
    return ended.pid


class CoexistenceTest(unittest.TestCase):
    """One-way coexistence: no start while upstream rondbg's restore marker names a live process, or while a
    riseofnations.exe this engine did not start runs; attach skips the second check. The user's own
    %TEMP%\\rondbg and the registry are never read: TEMP, TMP and LOCALAPPDATA point into a temporary folder."""

    def setUp(self):
        no_frida(self)
        tmp = tempfile.TemporaryDirectory()
        self.base = Path(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.user_temp = self.base / 'Temp'
        (self.user_temp / 'rondbg').mkdir(parents=True)
        self.games = []                                  # what the process lister finds
        for p in (mock.patch.dict(os.environ, {'TEMP': str(self.user_temp), 'TMP': str(self.user_temp),
                                               'LOCALAPPDATA': str(self.base / 'Local')}),
                  mock.patch.object(settings, '_registry_temp_dirs', lambda: []),
                  mock.patch.object(game, 'game_pids', lambda: list(self.games)),
                  mock.patch.object(game.Backup, 'recover', side_effect=PastGuard),
                  mock.patch.object(game, 'current_variant', side_effect=PastGuard)):
            p.start()
            self.addCleanup(p.stop)

    def rondbg_marker(self, pid, folder=None):
        (folder or self.user_temp / 'rondbg').mkdir(parents=True, exist_ok=True)
        (folder or self.user_temp / 'rondbg').joinpath('restore.json').write_text(json.dumps(
            {'folder': 'x', 'files': {}, 'run': 'C:\\runs\\2026-12-01-001', 'pid': pid}), encoding='utf-8')

    def new_game(self):
        return game.Game(None, lambda: None)

    def as_game(self, pid):
        """pid counts as a running riseofnations.exe (rondbg's marker names its game's pid)."""
        p = mock.patch.object(winproc, 'game_running', lambda q: q == pid and winproc.alive(q))
        p.start()
        self.addCleanup(p.stop)

    def test_refuses_when_rondbg_marker_live(self):
        self.rondbg_marker(os.getpid())
        self.as_game(os.getpid())
        for start in (lambda g: g.start(), lambda g: g.start(autostart_on=True), lambda g: g.attach(4242)):
            with self.assertRaises(RuntimeError) as cm:
                start(self.new_game())
            self.assertEqual(str(cm.exception), RONDBG_OWNS)
        game.Backup.recover.assert_not_called()          # refused before any backup or restore

    def test_refuses_when_marker_in_default_user_temp(self):
        # the engine's own TEMP points into its state folder (C2): rondbg's TEMP is then Windows' default one
        state_tmp = Path(game.TMP) / 'tmp'
        local_marker = self.base / 'Local' / 'Temp' / 'rondbg'
        self.rondbg_marker(os.getpid(), local_marker)
        self.as_game(os.getpid())
        with mock.patch.dict(os.environ, {'TEMP': str(state_tmp), 'TMP': str(state_tmp)}):
            with self.assertRaises(RuntimeError) as cm:
                self.new_game().start()
        self.assertEqual(str(cm.exception), RONDBG_OWNS)

    def test_ignores_rondbg_marker_dead(self):
        self.rondbg_marker(dead_pid())
        with self.assertRaises(PastGuard):
            self.new_game().start()

    def test_ignores_rondbg_marker_of_a_reused_pid(self):
        # its pid is alive but belongs to another program now (this test's own process), not to a game
        self.rondbg_marker(os.getpid())
        with self.assertRaises(PastGuard):
            self.new_game().start()

    def test_foreign_refusal_names_no_attach(self):
        # strangers have no Attach: the text says how to close a game they cannot see
        self.assertNotIn('Attach', game.FOREIGN_GAME)
        self.assertIn('Task Manager', game.FOREIGN_GAME)

    def test_ignores_marker_without_live_pid(self):
        for pid in (None, 'not a pid', True, 0):
            self.rondbg_marker(pid)
            with self.assertRaises(PastGuard):
                self.new_game().start()
        (self.user_temp / 'rondbg' / 'restore.json').write_text('{broken', encoding='utf-8')
        with self.assertRaises(PastGuard):
            self.new_game().start()

    def test_refuses_foreign_game_process(self):
        self.games = [4242]
        with self.assertRaises(RuntimeError) as cm:
            self.new_game().start()
        self.assertEqual(str(cm.exception), FOREIGN_GAME % 4242)
        game.Backup.recover.assert_not_called()

    def test_own_game_process_is_not_foreign(self):
        self.games = [4242]
        with mock.patch.object(game, '_SPAWNED', {4242}):
            with self.assertRaises(PastGuard):
                self.new_game().start()

    def test_attach_skips_foreign_check(self):
        self.games = [4242]
        with self.assertRaises(PastGuard):
            self.new_game().attach(4242)

    def test_daemon_ops_report_the_refusal(self):
        # start, battle and ctw all reach Game.start; restart replays one of them
        self.games = [4242]
        d = daemon.Daemon(sym=FakeSym(), types=FakeTypes(), game_factory=lambda dd: self.new_game())
        rep = d.handle({'op': 'start', 'args': {'autostart': True}})
        self.assertFalse(rep['ok'])
        self.assertIn(FOREIGN_GAME % 4242, rep['error'])


class FakeSym:
    def addr(self, name):
        return 0x401000


class FakeTypes:
    def member(self, cls, name):
        return types.SimpleNamespace(offset=4)


class PlayTest(unittest.TestCase):
    """RON Revived's PLAY: the agent cfg's autoPlay (RVDBG_AUTO_PLAY), the event line, and agent.js's press and
    release run against a copy of RON Revived's wait loop (play_button.c c_play_wait) under node."""

    def setUp(self):
        no_frida(self)

    def cfg(self):
        g = game.Game(FakeSym(), FakeTypes)
        with mock.patch.object(game, 'd3dgl_cfg', lambda: {}):
            return g.agent_cfg()

    def test_auto_play_cfg(self):
        with mock.patch.dict(os.environ, {'RVDBG_AUTO_PLAY': '0'}):
            self.assertIs(self.cfg()['autoPlay'], False)
        with mock.patch.dict(os.environ):
            os.environ.pop('RVDBG_AUTO_PLAY', None)
            self.assertIs(self.cfg()['autoPlay'], True)
        with mock.patch.dict(os.environ, {'RVDBG_AUTO_PLAY': '1'}):
            self.assertIs(self.cfg()['autoPlay'], True)

    def test_revived_winmm_cfg(self):
        # the older RON Revived (winmm.dll with ron_camera.ini in the game folder) gets the same press
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(game, 'GAME', Path(tmp)):
            self.assertIs(self.cfg()['revivedWinmm'], False)
            (Path(tmp) / 'winmm.dll').write_bytes(b'MZ')
            self.assertIs(self.cfg()['revivedWinmm'], False)       # a winmm.dll alone may be another program's
            (Path(tmp) / 'ron_camera.ini').write_text('[qol]\r\nplay_button=1\r\n', encoding='utf-8')
            self.assertIs(self.cfg()['revivedWinmm'], True)

    def test_play_event_logged(self):
        g = game.Game(None, lambda: None)
        published = []
        g.hub = types.SimpleNamespace(publish=published.append)
        g._on_message({'type': 'send', 'payload': {'type': 'play', 'frame': 12}}, None)
        self.assertTrue(g.drain())                  # handled by the message worker (Game._on_message)
        evs, _ = g.events_since(0, ('log',))
        self.assertEqual([e['text'] for e in evs], [PLAY_LINE])
        self.assertEqual(evs[0]['frame'], 12)
        log = [e for e in published if e['type'] == 'log']
        acts = [e for e in published if e['type'] == 'action']
        self.assertEqual([e['text'] for e in log], [PLAY_LINE])
        self.assertEqual(len(acts), 1)
        self.assertEqual((acts[0]['source'], acts[0]['op'], acts[0]['result']['lines']),
                         ('engine', 'play', [PLAY_LINE]))
        d = daemon.Daemon(sym=FakeSym(), types=FakeTypes(), game_factory=lambda dd: g)
        d.game = g
        rep = d.handle({'op': 'log', 'args': {'grep': '^play:'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['lines'][1:], ['  f12 ' + PLAY_LINE])

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_press_and_release_against_revived_loop(self):
        src = (ENGINE / 'agent.js').read_text(encoding='utf-8')
        begin, end = src.index(PLAY_BLOCK_BEGIN), src.index(PLAY_BLOCK_END)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'play_harness.js'
            script.write_text(PLAY_HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        first = r['first']
        self.assertEqual((first['broke'], first['key'], first['passes']), (True, 0x0D, 1))
        self.assertEqual(first['events'], [{'type': 'play', 'frame': 7, 'text': 'pressed PLAY (RON Revived)'}])
        self.assertEqual(first['gameSawEnter'], 0)              # the game's own queries never see the key
        self.assertFalse(first['heldAfter'])
        self.assertEqual(r['unarmed'], {'broke': False, 'events': 0})        # one press per wait
        self.assertEqual((r['rearmed']['broke'], r['rearmed']['events']), (True, 1))
        self.assertEqual(r['off'], {'broke': False, 'events': 0})            # RVDBG_AUTO_PLAY=0
        self.assertEqual(r['mp'], {'broke': False, 'events': 0})
        self.assertEqual(r['gameSpace'], {'events': 0, 'held': False})       # Space asked by the game itself
        self.assertEqual(r['agentEnter'], {'broke': True, 'events': 0, 'released': True})   # the agent's own Enter
        self.assertEqual(r['dropped'], {'held': False, 'timers': 0})         # a hold nobody asked about
        # the older build's wait runs in winmm.dll in the game folder: pressed only when cfg.revivedWinmm says it
        # is there, and never for the system's own winmm.dll
        self.assertEqual(r['winmmOff'], {'broke': False, 'events': 0})
        self.assertEqual(r['winmmOn'], {'broke': True, 'key': 0x0D, 'events': 1})
        self.assertEqual(r['systemWinmm'], {'broke': False, 'events': 0})


PLAY_BLOCK_BEGIN = "// -- RON Revived's PLAY"
PLAY_BLOCK_END = "// -- end of RON Revived's PLAY"

# agent.js's PLAY block with the agent's globals stubbed, driven by a JS copy of RON Revived's wait loop
# (play_button.c c_play_wait: was_* before the loop; per pass idle, then left button, Enter, Space while the
# game is in front; break on a new Enter or Space; then wait for the key's release).
PLAY_HARNESS = r'''
const vi = {keys: new Uint8Array(256)};
let sent = [];
function send(m) { sent.push(m); }
function frame() { return 7; }
let mp = false;
function isMp() { return mp; }
const timers = new Map();
let timerN = 0;
function setTimeout(fn, ms) { timers.set(++timerN, fn); return timerN; }
function clearTimeout(id) { timers.delete(id); }
const MODULES = {
  REV: {name: 'Ron Revived.DLL', path: 'C:\\Games\\Rise of Nations\\plugins\\Ron Revived.DLL'},
  OLDWINMM: {name: 'WINMM.dll', path: 'C:\\Games\\Rise of Nations\\WINMM.dll'},
  SYSWINMM: {name: 'winmm.dll', path: 'C:\\Windows\\SysWOW64\\winmm.dll'},
  GAME: {name: 'riseofnations.exe', path: 'C:\\Games\\Rise of Nations\\riseofnations.exe'},
};
const Process = {findModuleByAddress(a) { return a === 'NONE' ? null : MODULES[a]; }};
/*BLOCK*/
const isDown = (vk, ret) => (asyncKeyState(vk, ret) & 0x8000) !== 0;
let gameSawEnter = 0;
function playWait(maxPasses, onIdle, mod) {
  const down = (vk) => isDown(vk, mod || 'REV');
  let wasMouse = down(0x01), wasEnter = down(0x0D), wasSpace = down(0x20);
  let key = 0, passes = 0;
  for (;;) {
    if (++passes > maxPasses) return {broke: false};
    if (onIdle) onIdle(passes);
    if (isDown(0x0D, 'GAME') || isDown(0x0D, 'NONE')) gameSawEnter++;     // idle(): the game's own polls
    const mouse = down(0x01), enter = down(0x0D), space = down(0x20);
    if ((enter && !wasEnter) || (space && !wasSpace)) { key = enter ? 0x0D : 0x20; break; }
    wasMouse = mouse; wasEnter = enter; wasSpace = space;
  }
  let n = 0;
  while (key && down(key)) {
    if (++n > 20) return {broke: true, key: key, passes: passes, stuck: true};
    if (key === 0x0D && vi.keys[0x0D]) vi.keys[0x0D] = 0;             // the agent lets go of its own key
  }
  return {broke: true, key: key, passes: passes};
}
function run(maxPasses, onIdle, mod) {
  sent = []; const r = playWait(maxPasses, onIdle, mod); r.events = sent.length; return r;
}
const out = {};
pb.auto = true;
sent = [];
const first = playWait(20);
first.events = sent;
first.gameSawEnter = gameSawEnter;
first.heldAfter = pb.held;
out.first = first;
const u = run(20); out.unarmed = {broke: u.broke, events: u.events};
playRearm();
const ra = run(20); out.rearmed = {broke: ra.broke, events: ra.events};
playRearm(); pb.auto = false;
const off = run(20); out.off = {broke: off.broke, events: off.events};
pb.auto = true; mp = true;
const m = run(20); out.mp = {broke: m.broke, events: m.events};
mp = false;
sent = []; isDown(0x20, 'GAME'); isDown(0x20, 'NONE'); out.gameSpace = {events: sent.length, held: pb.held};
pb.auto = false;
const ag = run(20, (n) => { if (n === 2) vi.keys[0x0D] = 0x80; });      // the agent presses Enter in pass 2
out.agentEnter = {broke: ag.broke, events: ag.events, released: vi.keys[0x0D] === 0};
pb.auto = true; playRearm();
sent = []; isDown(0x20, 'REV');
for (const fn of [...timers.values()]) fn();
out.dropped = {held: pb.held, timers: timers.size};
const game = 'C:/Games/Rise of Nations/riseofnations.exe';      // Frida's path of the exe (any slash, any case)
playSetup({autoPlay: true, revivedWinmm: false}, game); playRearm();
const wo = run(20, null, 'OLDWINMM'); out.winmmOff = {broke: wo.broke, events: wo.events};
playSetup({autoPlay: true, revivedWinmm: true}, game); playRearm();
const sw = run(20, null, 'SYSWINMM'); out.systemWinmm = {broke: sw.broke, events: sw.events};
const wn = run(20, null, 'OLDWINMM'); out.winmmOn = {broke: wn.broke, key: wn.key, events: wn.events};
console.log(JSON.stringify(out));
'''


if __name__ == '__main__':
    unittest.main()
