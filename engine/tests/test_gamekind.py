"""The toolbar's two answers: which game (mods.py) and what kind of game (gamekind.py)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import

import gamekind  # noqa: E402
import mods  # noqa: E402

REVIVED_INI = '[Plugin]\nName=RON Revived\nVersion=2026.12.01\nAuthor=Someone\nDescription=A smoother camera\nFolder=RON Revived\n'


class Mods(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name) / 'Rise of Nations'
        (self.game / 'plugins').mkdir(parents=True)
        self.sys = [r'C:\Windows\SYSTEM32\ntdll.dll', str(self.game / 'riseofnations.exe')]

    def tearDown(self):
        self.tmp.cleanup()

    def plug(self, stem, ini=None):
        p = self.game / 'plugins' / (stem + '.dll')
        p.write_bytes(b'MZ')
        if ini is not None:
            (self.game / 'plugins' / (stem + '.ini')).write_text(ini, encoding='utf-8')
        return str(p)

    def test_no_plugin_is_vanilla(self):
        self.plug('RON Revived', REVIVED_INI)                 # on disk but not loaded: does not count
        d = mods.describe(self.game, self.sys)
        self.assertEqual((d['kind'], d['label'], d['plugins']), ('vanilla', 'Vanilla Rise of Nations', []))

    def test_revived_alone(self):
        p = self.plug('RON Revived', REVIVED_INI)
        d = mods.describe(self.game, self.sys + [p.upper()])   # paths compare without case
        self.assertEqual((d['kind'], d['label']), ('revived', 'RoN: Revived'))
        self.assertEqual(d['plugins'][0]['version'], '2026.12.01')
        self.assertEqual(d['plugins'][0]['author'], 'Someone')

    def test_two_plugins_are_modded(self):
        a = self.plug('RON Revived', REVIVED_INI)
        b = self.plug('Other', '[Plugin]\nName=Another Mod\nVersion=1.0\n')
        d = mods.describe(self.game, self.sys + [a, b])
        self.assertEqual((d['kind'], d['label']), ('modded', 'Modded Game'))
        self.assertEqual(sorted(p['name'] for p in d['plugins']), ['Another Mod', 'RON Revived'])

    def test_one_other_plugin_is_modded_and_named_by_file_without_ini(self):
        d = mods.describe(self.game, self.sys + [self.plug('Lonely')])
        self.assertEqual(d['kind'], 'modded')
        self.assertEqual(d['plugins'][0]['name'], 'Lonely')

    def test_dll_in_a_plugin_subfolder_is_not_a_plugin(self):
        sub = self.game / 'plugins' / 'RON Revived'
        sub.mkdir()
        d = mods.describe(self.game, self.sys + [str(sub / 'helper.dll')])
        self.assertEqual(d['kind'], 'vanilla')

    def test_old_winmm_revived(self):
        (self.game / 'winmm.dll').write_bytes(b'MZ')
        (self.game / 'ron_camera.ini').write_text('[qol]\n', encoding='utf-8')
        d = mods.describe(self.game, self.sys + [str(self.game / 'winmm.dll')])
        self.assertEqual(d['kind'], 'revived')

    def test_winmm_without_ron_camera_is_not_revived(self):
        (self.game / 'winmm.dll').write_bytes(b'MZ')
        d = mods.describe(self.game, self.sys + [str(self.game / 'winmm.dll')])
        self.assertEqual(d['kind'], 'vanilla')

    def test_loader_reported(self):
        (self.game / 'shfolder.dll').write_bytes(b'MZ')
        d = mods.describe(self.game, self.sys + [str(self.game / 'shfolder.dll')])
        self.assertEqual(d['loader']['file'], 'shfolder.dll')
        self.assertEqual(d['kind'], 'vanilla')


LISTS = gamekind.option_lists(b'')          # the stock English lists


class Kind(unittest.TestCase):
    def test_quick_battle(self):
        st = {'gameType': 1, 'mp': False, 'playing': 1, 'opts': [0, 2, 1, 1, 0, 2, 0] + [0] * 23}
        d = gamekind.describe(st, lists=LISTS)
        self.assertEqual((d['where'], d['kind']), ('single', 'Quick Battle'))
        self.assertEqual(d['options']['map_style'], 'Random Sea Map')       # the #ICON code is dropped
        self.assertEqual(d['detail'], 'Diplomacy, Standard rules, Random Sea Map, Arena')
        self.assertEqual(gamekind.text(d), 'Single player, Quick Battle: Diplomacy, Standard rules, Random Sea Map, Arena')

    def test_ctw_map_and_battle(self):
        d = gamekind.describe({'gameType': 9, 'playing': 0, 'opts': [0] * 30}, lists=LISTS)
        self.assertEqual((d['kind'], d['detail']), ('Conquer the World', 'the campaign map'))
        d = gamekind.describe({'gameType': 9, 'playing': 1, 'opts': [0] * 30}, lists=LISTS)
        self.assertEqual((d['kind'], d['detail']), ('Conquer the World', None))

    def test_online(self):
        d = gamekind.describe({'gameType': 3, 'mp': True, 'playing': 1, 'opts': [4] + [0] * 29}, lists=LISTS)
        self.assertEqual((d['where'], d['where_label'], d['kind']), ('online', 'Online multiplayer', 'Online game'))
        self.assertTrue(d['detail'].startswith('Teams of 2'))
        # started with --online but game_type not (yet) an online one
        d = gamekind.describe({'gameType': 0, 'mp': False, 'playing': 0}, online=True, lists=LISTS)
        self.assertEqual(d['where'], 'online')

    def test_lan(self):
        d = gamekind.describe({'gameType': 2, 'mp': True, 'playing': 1, 'opts': [0] * 30}, lists=LISTS)
        self.assertEqual((d['where'], d['kind']), ('lan', 'Multiplayer'))

    def test_menus_and_out_of_range(self):
        d = gamekind.describe({'gameType': 0, 'playing': 0}, lists=LISTS)
        self.assertEqual((d['where'], d['kind'], d['detail']), ('single', None, None))
        d = gamekind.describe({'gameType': 1, 'playing': 1, 'opts': [99] * 30}, lists=LISTS)
        self.assertIsNone(d['detail'])
        self.assertIsNone(gamekind.describe(None))

    def test_quick_match_names_the_roll(self):
        st = {'gameType': 1, 'mp': False, 'playing': 1, 'opts': [0, 2, 1, 1, 0, 2, 0] + [0] * 23}
        quick = {'roll': 9, 'players': 4, 'teams': '2 v 2, you with 1 ally'}
        d = gamekind.describe(st, lists=LISTS, quick=quick)
        self.assertEqual(d['kind'], 'Random Quick Match')
        self.assertEqual(d['detail'], 'Random Sea Map, Arena, 4 players, teams 2 v 2, you with 1 ally')
        d = gamekind.describe(dict(st, gameType=9), lists=LISTS, quick=quick)   # not a battle: no roll
        self.assertEqual(d['kind'], 'Conquer the World')

    def test_lists_from_the_games_options(self):
        data = b'[OPTIONS]\r\nmapstyles=#ICON1Karte A,#ICON2Karte B\r\n'
        self.assertEqual(gamekind.option_lists(data)['mapstyles'], ['Karte A', 'Karte B'])


if __name__ == '__main__':
    unittest.main()
