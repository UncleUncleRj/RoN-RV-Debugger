import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import vinput  # noqa: E402
from rules import input_allowed  # noqa: E402


class VinputTest(unittest.TestCase):
    def test_vk_names(self):
        self.assertEqual(vinput.vk('a'), 0x41)
        self.assertEqual(vinput.vk('A'), 0x41)
        self.assertEqual(vinput.vk('F5'), 0x74)
        self.assertEqual(vinput.vk('esc'), 0x1B)
        self.assertEqual(vinput.vk('7'), 0x37)
        self.assertEqual(vinput.vk('0x41'), 0x41)
        with self.assertRaises(ValueError):
            vinput.vk('nonsense')

    def test_mouse_lparam(self):
        self.assertEqual(vinput.mouse_lparam(10, 20), 0x0014000A)
        self.assertEqual(vinput.mouse_lparam(-1, 0), 0x0000FFFF)

    def test_key_lparam_up_alt(self):
        down = vinput.key_lparam(0x41)
        up = vinput.key_lparam(0x41, up=True, alt=True)
        self.assertEqual(down & 0xFFFF, 1)
        self.assertEqual(down >> 30, 0)
        self.assertEqual(up >> 30, 3)
        self.assertTrue(up & (1 << 29))
        self.assertTrue(vinput.key_lparam(0x25) & (1 << 24))       # left arrow is an extended key

    def test_click_steps(self):
        s = vinput.steps('click', x=5, y=6)
        ops = [x['op'] for x in s]
        self.assertEqual(ops[0], 'cursor')
        downs = [i for i, x in enumerate(s) if x.get('msg') == vinput.WM_LBUTTONDOWN]
        ups = [i for i, x in enumerate(s) if x.get('msg') == vinput.WM_LBUTTONUP]
        self.assertEqual(len(downs), 1)
        gaps = [x for x in s[downs[0]:ups[0]] if x['op'] == 'gap']
        self.assertTrue(gaps and gaps[0]['passes'] >= 1)
        right = vinput.steps('click', x=5, y=6, button='right')
        self.assertTrue(any(x.get('msg') == vinput.WM_RBUTTONDOWN for x in right))

    def test_drag_ends_at_target(self):
        s = vinput.steps('drag', x1=0, y1=0, x2=100, y2=50, n=4)
        cur = [(x['x'], x['y']) for x in s if x['op'] == 'cursor']
        self.assertEqual(cur[0], (0, 0))
        self.assertEqual(cur[-1], (100, 50))

    def test_key_with_modifiers_releases_in_reverse(self):
        s = vinput.steps('key', key='s', ctrl=True, shift=True)
        keys = [(x['vk'], x['down']) for x in s if x['op'] == 'key']
        self.assertEqual(keys, [(0x11, True), (0x10, True), (0x53, True), (0x53, False), (0x10, False), (0x11, False)])

    def test_type_sends_chars(self):
        s = vinput.steps('type', text='Hi?')
        self.assertEqual([x['code'] for x in s if x['op'] == 'char'], [ord('H'), ord('i'), ord('?')])
        # characters only: the game's message pump (d3dgl.dll) runs TranslateMessage, so a posted key-down
        # would make a second character, and the key itself would work as a hotkey
        self.assertFalse(any(x['op'] == 'key' for x in s))

    def test_type_control_keys(self):
        s = vinput.steps('type', text='a\b\n')
        self.assertEqual([x['code'] for x in s if x['op'] == 'char'], [ord('a')])
        self.assertEqual([(x['vk'], x['down']) for x in s if x['op'] == 'key'],
                         [(0x08, True), (0x08, False), (0x0D, True), (0x0D, False)])

    def test_click_with_modifiers(self):
        s = vinput.steps('click', x=10, y=20, shift=True)
        keys = [(x['vk'], x['down']) for x in s if x['op'] == 'key']
        self.assertEqual(keys, [(0x10, True), (0x10, False)])
        first_mouse = next(i for i, x in enumerate(s) if x['op'] == 'mouse')
        shift_up = next(i for i, x in enumerate(s) if x['op'] == 'key' and not x['down'])
        self.assertLess(first_mouse, shift_up)                     # the click happens while Shift is held
        s = vinput.steps('click', x=10, y=20, ctrl=True)
        self.assertEqual([x['vk'] for x in s if x['op'] == 'key'], [0x11, 0x11])
        self.assertFalse(any(x['op'] == 'key' for x in vinput.steps('click', x=1, y=1)))

    def test_drag_with_modifiers(self):
        s = vinput.steps('drag', x1=1, y1=1, x2=50, y2=50, shift=True)
        self.assertEqual([(x['vk'], x['down']) for x in s if x['op'] == 'key'], [(0x10, True), (0x10, False)])

    def test_coordinates_checked(self):
        with self.assertRaises(ValueError):
            vinput.steps('move', x=99999, y=0)

    def test_input_refused_in_mp(self):
        self.assertFalse(input_allowed(True)[0])
        self.assertTrue(input_allowed(False)[0])

    def test_input_allowed_in_mp_online(self):
        self.assertTrue(input_allowed(True, online=True)[0])
        self.assertTrue(input_allowed(False, online=True)[0])


if __name__ == '__main__':
    unittest.main()
