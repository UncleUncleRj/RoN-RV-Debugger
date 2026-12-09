"""Tests for stress.py's pure parts (no game needed).

    python -I devtools/unit-stress/test_stress.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stress  # noqa: E402


class Classify(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(stress.classify(15.0, 60), 'good')
        self.assertEqual(stress.classify(14.6, 30), 'good')
        self.assertEqual(stress.classify(15.0, 29), 'acceptable')
        self.assertEqual(stress.classify(7.5, 10), 'acceptable')
        self.assertEqual(stress.classify(7.4, 60), 'rethink')
        self.assertEqual(stress.classify(15.0, 9), 'rethink')
        self.assertEqual(stress.classify(12.0, None), 'acceptable')
        self.assertEqual(stress.classify(14.6, None), 'good')


class Parse(unittest.TestCase):
    def test_value_of_get_line(self):
        self.assertEqual(stress.value_of('objects.unit_mark[3] = 75  int @0xBEACD8 (va 0xC0ACD8)'), 75)
        self.assertEqual(stress.value_of('objects.obj_ctr[0] = -2  ushort @0x1'), -2)
        self.assertIsNone(stress.value_of('no value here'))
        self.assertEqual(stress.value_of('objects.lists[0].list = 0x1A2B3C4D  Object** @0x9'), 0x1A2B3C4D)

    def test_live_address_of_get_line(self):
        self.assertEqual(stress.live_of('va:0xE3AB74 = 200  int @0xE1AB74 (va 0xE3AB74)'), 0xE1AB74)
        self.assertIsNone(stress.live_of('no address'))

    def test_setup_for_four_players(self):
        s = stress.setup_overrides(4)
        self.assertEqual(s['numberofplayers'], '3')
        self.assertEqual(s['mapsizes'], 'Huge (7/8-player)')  # armies far from enemy cities
        self.assertEqual(s['eliminations'], 'Conquest')
        self.assertEqual(s['victories'], 'Conquest')
        self.assertEqual(s['PLAYER3_IS_HUMAN'], '0')
        self.assertNotIn('PLAYER4_IS_HUMAN', s)
        self.assertEqual(s['PLAYER0_IS_HUMAN'], '1')


if __name__ == '__main__':
    unittest.main()
