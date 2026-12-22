"""battle.map_option / check_map_options: a start's map style and map size are checked against the game's own lists
(autostart.ini's [OPTIONS], battle.STOCK without it) before the game starts. A wrong icon number
('#ICON91Great Lakes') started an all-land map with no error."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import battle  # noqa: E402

INI = (b'[OPTIONS]\r\nmapstyles=#ICON84Random,#ICON85Random Land Map,#ICON98Great Lakes,#ICON105Nile Delta,'
       b'#ICON200My Mod Map\r\nmapsizes=Tiny,Small (2/3-player),Standard (4-player),Big Huge\r\n')
LISTS = battle.catalog(INI, nations=['Americans', 'British'])['lists']


class MapOptionTest(unittest.TestCase):
    def test_full_entry_any_case(self):
        self.assertEqual(battle.map_option('mapstyles', '#ICON98Great Lakes', LISTS['mapstyles']), '#ICON98Great Lakes')
        self.assertEqual(battle.map_option('mapstyles', '#icon98great lakes ', LISTS['mapstyles']),
                         '#ICON98Great Lakes')

    def test_plain_name_gets_the_icon(self):
        self.assertEqual(battle.map_option('mapstyles', 'Great Lakes', LISTS['mapstyles']), '#ICON98Great Lakes')
        self.assertEqual(battle.map_option('mapstyles', 'my mod map', LISTS['mapstyles']), '#ICON200My Mod Map')

    def test_wrong_icon_is_refused_with_the_right_one(self):
        with self.assertRaises(ValueError) as e:
            battle.map_option('mapstyles', '#ICON91Great Lakes', LISTS['mapstyles'])
        msg = str(e.exception)
        self.assertIn("'#ICON91Great Lakes'", msg)
        self.assertIn('close: #ICON98Great Lakes', msg)

    def test_unknown_name_lists_close_ones(self):
        with self.assertRaises(ValueError) as e:
            battle.map_option('mapstyles', 'Nile Delt', LISTS['mapstyles'])
        self.assertIn('close: #ICON105Nile Delta', str(e.exception))
        with self.assertRaises(ValueError) as e:
            battle.map_option('mapstyles', 'Atlantis', LISTS['mapstyles'])
        self.assertNotIn('close:', str(e.exception))
        self.assertIn('Great Lakes', str(e.exception))      # the game's list, plain names

    def test_map_size_short_name(self):
        sizes = LISTS['mapsizes']
        self.assertEqual(battle.map_option('mapsizes', 'standard', sizes), 'Standard (4-player)')
        self.assertEqual(battle.map_option('mapsizes', 'Big Huge', sizes), 'Big Huge')
        with self.assertRaises(ValueError) as e:
            battle.map_option('mapsizes', 'Huge', sizes)
        self.assertIn('close: Big Huge', str(e.exception))

    def test_check_map_options_rewrites_only_map_keys(self):
        got = battle.check_map_options({'MapStyles': 'Great Lakes', 'mapsizes': 'Tiny', 'gamespeeds': 'Whatever'},
                                       LISTS)
        self.assertEqual(got, {'MapStyles': '#ICON98Great Lakes', 'mapsizes': 'Tiny', 'gamespeeds': 'Whatever'})
        self.assertEqual(battle.check_map_options({'PLAYER0_TRIBE': 'Americans'}, None),
                         {'PLAYER0_TRIBE': 'Americans'})             # no map key: the lists are not read
        with self.assertRaises(ValueError):
            battle.check_map_options({'mapstyles': '#ICON91Great Lakes'}, LISTS)

    def test_stock_list_has_the_extended_edition_maps(self):
        stock = battle.catalog(b'', nations=['Americans', 'British'])['lists']['mapstyles']
        self.assertEqual(len(stock), 23)
        self.assertEqual(battle.map_option('mapstyles', 'British Isles', stock), '#ICON106British Isles')


if __name__ == '__main__':
    unittest.main()
