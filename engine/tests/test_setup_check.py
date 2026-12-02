"""setup_check.py and gamefind.py: the game folder check (contract C5) and the cache warm-up, on fake game
folders in a temporary folder. The real game folder, %TEMP%\\rondbg and %LOCALAPPDATA%\\rondbg are never read
or written."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import gamefind  # noqa: E402
import setup_check  # noqa: E402

EXE_BYTES = b'not the game, a stand-in exe for the tests'
EXE_SHA = hashlib.sha256(EXE_BYTES).hexdigest()
SBL = ('rise_z.map', 'rise.pdb', 'd3dgl.map')


class FakeGame:
    """A game folder and an APPDATA folder under one temporary folder."""

    def __init__(self, sbl=SBL, ini=True, exe=EXE_BYTES):
        self._tmp = tempfile.TemporaryDirectory(prefix='rvdbg-game-')
        root = Path(self._tmp.name)
        self.dir = root / 'Rise of Nations'
        (self.dir / 'sbl').mkdir(parents=True)
        if exe is not None:
            (self.dir / 'riseofnations.exe').write_bytes(exe)
        for name in sbl:
            (self.dir / 'sbl' / name).write_bytes(b'x')
        self.appdata = root / 'Roaming'
        self.user_dir = self.appdata / 'Microsoft Games' / 'Rise of Nations'
        self.user_dir.mkdir(parents=True)
        if ini:
            (self.user_dir / 'rise2.ini').write_text('[x]\r\n', encoding='ascii')

    def cleanup(self):
        self._tmp.cleanup()

    def env(self, **more):
        """os.environ for this game: APPDATA here, no RON_DIR unless given."""
        e = {k: v for k, v in os.environ.items() if k != 'RON_DIR'}
        e['APPDATA'] = str(self.appdata)
        e.update(more)
        return e


def run_main(argv, env):
    """setup_check.main in this process -> (exit code, stdout text)."""
    out = io.StringIO()
    with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
        code = setup_check.main(argv)
    return code, out.getvalue()


class SetupCheckTest(unittest.TestCase):
    def setUp(self):
        self.game = FakeGame()
        self.addCleanup(self.game.cleanup)
        self.hashes = mock.patch.dict(gamefind.EXE_HASHES, {EXE_SHA: 'stock'})
        self.hashes.start()
        self.addCleanup(self.hashes.stop)

    def check(self, game=None):
        with mock.patch.dict(os.environ, (game or self.game).env(), clear=True):
            return gamefind.check_game((game or self.game).dir)

    def codes(self, r):
        return [p['code'] for p in r['problems']]

    def test_ok_stock(self):
        r = self.check()
        self.assertTrue(r['ok'])
        self.assertEqual(r['exe'], {'present': True, 'variant': 'stock', 'sha256': EXE_SHA})
        self.assertEqual(r['sbl'], {'rise_z.map': True, 'rise.pdb': True, 'd3dgl.map': True})
        self.assertEqual(r['problems'], [])
        self.assertEqual(r['game_dir'], str(self.game.dir))
        self.assertEqual(r['user_dir'], str(self.game.user_dir))
        self.assertTrue(r['rise2_ini'])
        self.assertIsNone(r['revived'])
        self.assertIsNone(r['loader'])
        self.assertEqual(set(r), {'ok', 'game_dir', 'found_by', 'exe', 'sbl', 'user_dir', 'rise2_ini',
                                  'revived', 'loader', 'problems'})

    def test_missing_map_and_ini(self):
        g = FakeGame(sbl=('rise.pdb', 'd3dgl.map'), ini=False)
        self.addCleanup(g.cleanup)
        r = self.check(g)
        self.assertEqual(self.codes(r), ['no-sbl-map', 'no-rise2-ini'])
        self.assertFalse(r['ok'])
        self.assertTrue(all(p['text'] for p in r['problems']))
        # The CLI, from another working folder. Its own EXE_HASHES does not know the stand-in exe, so it
        # also reports exe-unsupported.
        p = subprocess.run([sys.executable, '-P', '-E', str(ENGINE / 'setup_check.py'), '--game', str(g.dir), '--json'],
                           env=g.env(), cwd=str(g.appdata), capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1, p.stderr)
        cli = json.loads(p.stdout)
        self.assertFalse(cli['ok'])
        self.assertLessEqual({'no-sbl-map', 'no-rise2-ini'}, set(self.codes(cli)))
        self.assertEqual(cli['found_by'], 'argument')

    def test_cli_ok_exit_0_and_bad_arguments_exit_2(self):
        stock = FakeGame()
        self.addCleanup(stock.cleanup)
        code, out = run_main(['--game', str(stock.dir), '--json'], stock.env())
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)['ok'])
        p = subprocess.run([sys.executable, '-P', '-E', str(ENGINE / 'setup_check.py'), '--nonsense'],
                           env=stock.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 2)

    def test_unsupported_exe(self):
        g = FakeGame(exe=b'some other build')
        self.addCleanup(g.cleanup)
        r = self.check(g)
        self.assertEqual(r['exe']['variant'], 'unsupported')
        self.assertEqual(r['exe']['sha256'], hashlib.sha256(b'some other build').hexdigest())
        self.assertEqual(self.codes(r), ['exe-unsupported'])
        self.assertFalse(r['ok'])

    def test_no_exe_and_no_game(self):
        g = FakeGame(exe=None)
        self.addCleanup(g.cleanup)
        r = self.check(g)
        self.assertEqual(r['exe'], {'present': False, 'variant': None, 'sha256': None})
        self.assertEqual(self.codes(r), ['no-exe'])
        with mock.patch.dict(os.environ, self.game.env(), clear=True):
            r = gamefind.check_game(None, 'none')
            self.assertEqual(self.codes(r), ['no-game'])
            self.assertIsNone(r['game_dir'])
            self.assertEqual(r['found_by'], 'none')
            self.assertEqual(self.codes(gamefind.check_game(self.game.dir / 'missing')), ['no-game'])

    def test_revived_detected(self):
        plugins = self.game.dir / 'plugins'
        (plugins / 'RON Revived').mkdir(parents=True)
        (plugins / 'RON Revived.ini').write_text(
            '[Plugin]\r\nName=RON Revived\r\nVersion=2026.11.30\r\nFolder=RON Revived\r\n', encoding='utf-8')
        (plugins / 'RON Revived' / 'ron_camera.ini').write_text(
            '[camera]\r\nplay_button=0\r\n[qol]\r\n; a comment\r\neditor_play_button=0\r\nplay_button=1\r\n',
            encoding='utf-8')
        r = self.check()
        self.assertEqual(r['revived'], {'kind': 'plugin', 'version': '2026.11.30', 'folder': 'RON Revived',
                                        'play_button': 1})
        self.assertTrue(r['ok'])
        (plugins / 'RON Revived' / 'ron_camera.ini').write_text('[qol]\r\nplay_button=0\r\n', encoding='utf-8')
        self.assertEqual(self.check()['revived']['play_button'], 0)

    def test_revived_winmm_build_detected(self):
        # the older RON Revived: a winmm.dll proxy straight in the game folder, ron_camera.ini beside it
        (self.game.dir / 'winmm.dll').write_bytes(b'MZ')
        self.assertIsNone(self.check()['revived'])                  # a winmm.dll alone may be anything
        self.assertIsNone(gamefind.revived_winmm(self.game.dir))
        (self.game.dir / 'ron_camera.ini').write_text('[camera]\r\nplay_button=0\r\n[qol]\r\nplay_button=1\r\n',
                                                      encoding='utf-8')
        self.assertEqual(gamefind.revived_winmm(self.game.dir), self.game.dir / 'winmm.dll')
        r = self.check()
        self.assertEqual(r['revived'], {'kind': 'winmm', 'version': None, 'folder': None, 'play_button': 1})
        self.assertTrue(r['ok'])                                    # the engine answers its PLAY too
        (self.game.dir / 'ron_camera.ini').write_text('[qol]\r\nplay_button=0\r\n', encoding='utf-8')
        self.assertEqual(self.check()['revived']['play_button'], 0)
        # with the plugin there as well the loader loads no plugins (it stops at any winmm.dll): the old one runs
        plugins = self.game.dir / 'plugins'
        plugins.mkdir()
        (plugins / 'RON Revived.ini').write_text('[Plugin]\r\nVersion=2026.11.30\r\nFolder=RON Revived\r\n',
                                                 encoding='utf-8')
        self.assertEqual(self.check()['revived']['kind'], 'winmm')
        code, out = run_main(['--game', str(self.game.dir)], self.game.env())
        self.assertEqual(code, 0)
        self.assertIn('RON Revived: the older winmm.dll build (play_button=0)', out)

    def test_loader_version(self):
        self.assertIsNone(self.check()['loader'])
        (self.game.dir / 'shfolder.dll').write_bytes(b'MZ')
        with mock.patch.object(gamefind, 'file_version', return_value='1.1.0') as reader:
            self.assertEqual(self.check()['loader'], {'version': '1.1.0'})
        reader.assert_called_once_with(self.game.dir / 'shfolder.dll')

    def test_file_version_reads_the_resource(self):
        v = gamefind.file_version(Path(sys.executable))
        self.assertRegex(v, r'^\d+\.\d+\.\d+(\.\d+)?$')
        self.assertIsNone(gamefind.file_version(self.game.dir / 'sbl' / 'rise.pdb'))

    def test_found_by_argument_and_env(self):
        code, out = run_main(['--game', str(self.game.dir), '--json'], self.game.env(RON_DIR=r'C:\elsewhere'))
        self.assertEqual(json.loads(out)['found_by'], 'argument')
        code, out = run_main(['--json'], self.game.env(RON_DIR=str(self.game.dir)))
        r = json.loads(out)
        self.assertEqual((r['found_by'], r['game_dir']), ('RON_DIR', str(self.game.dir)))
        self.assertEqual(code, 0)

    def test_find_game_steam(self):
        steam = Path(self.game.dir).parent / 'Steam'
        lib = steam / 'steamapps' / 'common' / 'Rise of Nations'
        lib.mkdir(parents=True)
        (lib / 'riseofnations.exe').write_bytes(b'x')
        env = self.game.env()
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch.object(gamefind, 'DEFAULT_GAME', str(self.game.dir)):
                self.assertEqual(gamefind.find_game(None), (self.game.dir, 'steam-default'))
            with mock.patch.object(gamefind, 'DEFAULT_GAME', str(steam / 'none')), \
                    mock.patch.object(gamefind, 'steam_libraries', return_value=[steam / 'x', steam]):
                self.assertEqual(gamefind.find_game(None), (lib, 'steam-library'))
            with mock.patch.object(gamefind, 'DEFAULT_GAME', str(steam / 'none')), \
                    mock.patch.object(gamefind, 'steam_libraries', return_value=[]):
                self.assertEqual(gamefind.find_game(None), (None, 'none'))

    def test_steam_libraries_from_vdf(self):
        steam = Path(self.game.dir).parent / 'Steam'
        (steam / 'steamapps').mkdir(parents=True)
        (steam / 'steamapps' / 'libraryfolders.vdf').write_text(
            '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"D:\\\\Games\\\\SteamLibrary"\n\t}\n}\n', encoding='utf-8')
        with mock.patch.object(gamefind, '_steam_roots', return_value=[steam]):
            self.assertEqual(gamefind.steam_libraries(), [steam, Path(r'D:\Games\SteamLibrary')])

    def test_variant_4gb(self):
        # The fallback for a 4 GB exe whose hash is not listed: the flag and checksum cleared give the stock hash.
        import struct
        b = bytearray(0x200)
        b[0:2] = b'MZ'
        struct.pack_into('<I', b, 0x3C, 0x80)
        b[0x80:0x84] = b'PE\0\0'
        struct.pack_into('<H', b, 0x80 + 22, 0x0102)
        stock = bytes(b)
        struct.pack_into('<H', b, 0x80 + 22, 0x0122)
        struct.pack_into('<I', b, 0x80 + 88, 0x1234)
        hashes = {hashlib.sha256(stock).hexdigest(): 'stock'}
        self.assertEqual(gamefind.exe_variant(stock, hashes), 'stock')
        self.assertEqual(gamefind.exe_variant(bytes(b), hashes), 'stock+4gb')
        self.assertIsNone(gamefind.exe_variant(b'MZ', hashes))
        self.assertEqual(set(gamefind.EXE_HASHES.values()), {'stock', 'stock+4gb'})

    def test_warm_lines(self):
        calls = []
        with mock.patch.object(setup_check, '_warm_symbols', side_effect=lambda g: calls.append(('symbols', g))), \
                mock.patch.object(setup_check, '_warm_types', side_effect=lambda g: calls.append(('types', g))):
            code, out = run_main(['--game', str(self.game.dir), '--warm'], self.game.env())
        lines = [json.loads(s) for s in out.splitlines()]
        self.assertEqual([(x.get('step'), x.get('state')) for x in lines],
                         [('symbols', 'start'), ('symbols', 'done'), ('types', 'start'), ('types', 'done'), (None, None)])
        self.assertEqual(lines[-1], {'done': True})
        self.assertTrue(all(isinstance(x['ms'], int) for x in lines[:-1]))
        self.assertEqual(calls, [('symbols', self.game.dir), ('types', self.game.dir)])
        self.assertEqual(code, 0)

    def test_warm_failed_step(self):
        def boom(_game):
            raise OSError('rise.pdb is unreadable')
        with mock.patch.object(setup_check, '_warm_symbols', return_value=None), \
                mock.patch.object(setup_check, '_warm_types', side_effect=boom):
            code, out = run_main(['--game', str(self.game.dir), '--warm'], self.game.env())
        lines = [json.loads(s) for s in out.splitlines()]
        self.assertEqual(lines[3]['state'], 'failed')
        self.assertIn('rise.pdb is unreadable', lines[3]['error'])
        self.assertEqual(lines[-1], {'done': True})
        self.assertEqual(code, 1)

    def test_warm_sets_ron_dir_and_uses_the_game_files(self):
        seen = {}

        class FakeSymbols:
            @staticmethod
            def load(path):
                seen.setdefault('maps', []).append(path)
                seen['RON_DIR'] = os.environ.get('RON_DIR')

        class FakeTypes:
            @staticmethod
            def load(path):
                seen['pdb'] = path
        with mock.patch.dict(os.environ, self.game.env(), clear=True), \
                mock.patch.dict(sys.modules, {'symbols': mock.Mock(Symbols=FakeSymbols),
                                              'pdbtypes': mock.Mock(PdbTypes=FakeTypes)}):
            setup_check._warm_symbols(self.game.dir)
            setup_check._warm_types(self.game.dir)
        sbl = self.game.dir / 'sbl'
        self.assertEqual(seen, {'maps': [sbl / 'rise_z.map', sbl / 'd3dgl.map'], 'RON_DIR': str(self.game.dir),
                                'pdb': sbl / 'rise.pdb'})


if __name__ == '__main__':
    unittest.main()
