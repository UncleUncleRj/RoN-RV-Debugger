"""App mode (appmode.py): the state folder, the version, the rvdbg names, no walks up the folder tree, the port
file and Frida's temporary folder. The engine's lifetime in app mode is tested in test_engine_lifetime.py,
coexistence with upstream rondbg in test_coexistence.py, and RON Revived's PLAY in test_revived_play.py."""
import argparse
import ast
import importlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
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
    """Import appmode and common again, under the environment as it is now."""
    importlib.reload(appmode)
    importlib.reload(common)


def load_copy(path):
    """A copy of appmode.py loaded from another folder (its own version.txt), outside sys.modules."""
    spec = importlib.util.spec_from_file_location('appmode_copy', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def docstrings(tree):
    """The ids of every docstring's string node in tree (the name check skips them)."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and \
                    isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


class AppModeTest(unittest.TestCase):
    """appmode and common, imported again under each test's own environment."""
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
    def test_port_file_fields(self):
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


if __name__ == '__main__':
    unittest.main()
