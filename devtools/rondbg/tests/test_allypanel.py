"""allypanel.py: RON Revived's ally request panel found among the Console's children, read, and pressed (a fake
game's memory laid out as rise.pdb's Window: flags +0x08, children_order +0x80, rect_client +0x126, rect_nonclient
+0x12E, rect_screen_clip +0x13E)."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import allypanel  # noqa: E402
from common import IMAGE_BASE  # noqa: E402

CONSOLE, LIST, PANEL, OTHER, CARD = 0x10000, 0x20000, 0x30000, 0x40000, 0x50000


def window(flags=0, rect=(0, 0, 0, 0), nonclient=(0, 0, 0, 0), screen=(0, 0, 0, 0), children=None):
    """A Window head: rects given (left, top, right, bottom), stored left, right, top, bottom."""
    b = bytearray(allypanel.HEAD)
    struct.pack_into('<I', b, 0x08, flags)
    if children is not None:
        n, data = children
        struct.pack_into('<iI', b, 0x84, n, 0)
        struct.pack_into('<I', b, 0x90, data)
    for off, (l, t, r, bt) in ((0x126, rect), (0x12E, nonclient), (0x13E, screen)):
        struct.pack_into('<4h', b, off, l, r, t, bt)
    return bytes(b)


class FakeGame:
    def __init__(self, panel_flags=1, screen=None):
        self.base = IMAGE_BASE
        self.pid = 42
        self.jobs = []
        self.mem = {}
        self.mem[allypanel.CONSOLE_REF] = struct.pack('<I', CONSOLE)
        self.mem[CONSOLE] = window(flags=1, rect=(0, 0, 1920, 1080), children=(3, LIST))
        self.mem[LIST] = struct.pack('<3I', OTHER, CARD, PANEL)
        self.mem[OTHER] = window(flags=1, rect=(0, 0, 460, 178))         # the panel's size, another class
        self.mem[CARD] = window(flags=1, rect=(10, 10, 330, 362))        # an IFaceButton of another size
        self.set_panel(panel_flags, screen)

    def set_panel(self, flags, screen=None):
        # allyreq_tick: x = (parent width - 460) / 2, y = 190
        self.mem[PANEL] = window(flags=flags, rect=(730, 190, 1190, 368),
                                 screen=screen if screen is not None else (0, 0, 0, 0))

    def read(self, addr, n):
        for start, data in self.mem.items():
            if start <= addr and addr + n <= start + len(data):
                return data[addr - start:addr - start + n]
        raise OSError('unmapped 0x%X' % addr)

    def job(self, name, args, timeout):
        self.jobs.append((name, args))
        return {}


CLASSES = {OTHER: 'Window', CARD: 'IFaceButton', PANEL: 'IFaceButton'}
cls_of = CLASSES.get


class FindReadTest(unittest.TestCase):
    def test_found_by_size_and_class(self):
        g = FakeGame()
        self.assertEqual(allypanel.find(g, cls_of), PANEL)
        g.mem[allypanel.CONSOLE_REF] = struct.pack('<I', 0)
        self.assertIsNone(allypanel.find(g, cls_of))                 # no Console yet: the menus

    def test_buttons_from_the_parents_place(self):
        st = allypanel.read(FakeGame(), PANEL)
        self.assertTrue(st['shown'])
        self.assertEqual(st['screen'], (730, 190, 1190, 368))
        # Accept: left 730 + 166 + 66, top 190 + 130 + 15; Decline 730 + 310 + 66
        self.assertEqual((allypanel.ACCEPT_L, allypanel.DECLINE_L, allypanel.BTN_T), (166, 310, 130))
        self.assertEqual(st['accept'], (962, 335))
        self.assertEqual(st['decline'], (1106, 335))

    def test_the_screen_clip_wins_when_whole(self):
        g = FakeGame(screen=(700, 200, 1160, 378))
        self.assertEqual(allypanel.read(g, PANEL)['accept'], (700 + 232, 200 + 145))

    def test_hidden_and_not_the_panel(self):
        g = FakeGame(panel_flags=0)
        self.assertFalse(allypanel.read(g, PANEL)['shown'])
        self.assertIsNone(allypanel.read(g, CARD))


class WatchPressTest(unittest.TestCase):
    def setUp(self):
        self.t = [100.0]
        self.watch = allypanel.Watch(clock=lambda: self.t[0])
        self.slept = []

    def sleep(self, s):
        self.slept.append(s)
        self.t[0] += s

    def test_tick_reports_changes_and_finds_rarely(self):
        g = FakeGame(panel_flags=0)
        self.assertIsNone(self.watch.tick(g, cls_of))
        g.set_panel(1)
        self.assertEqual(self.watch.tick(g, cls_of), 'shown')
        self.assertEqual(self.watch.shown_at, 100.0)
        self.assertIsNone(self.watch.tick(g, cls_of))
        g.set_panel(0)
        self.assertEqual(self.watch.tick(g, cls_of), 'hidden')
        # a game without the panel is searched again only after 10 s
        bare = FakeGame()
        bare.pid = 43
        bare.mem[LIST] = struct.pack('<3I', OTHER, CARD, CARD)
        self.assertIsNone(self.watch.now(bare, cls_of))
        bare.mem[LIST] = struct.pack('<3I', OTHER, CARD, PANEL)
        self.assertIsNone(self.watch.now(bare, cls_of))
        self.t[0] += 10
        self.assertIsNotNone(self.watch.now(bare, cls_of))

    def test_press_waits_out_the_guard_and_for_the_log(self):
        g = FakeGame()
        self.watch.now(g, cls_of)                                    # shown at 100.0
        answers = iter([False, False, True])
        res = allypanel.press(g, self.watch, 'accept', confirm=lambda: next(answers), sleep=self.sleep,
                              cls_of=cls_of)
        self.assertEqual(res, {'button': 'accept', 'point': (962, 335), 'closed': True})
        self.assertGreaterEqual(self.slept[0], allypanel.GUARD_S)     # the mod ignores a click this soon
        name, args = g.jobs[0]
        self.assertEqual(name, 'input')
        self.assertIn({'op': 'cursor', 'x': 962, 'y': 335}, args['steps'])

    def test_press_not_taken_and_refusals(self):
        g = FakeGame()
        self.t[0] = 100.0
        self.watch.now(g, cls_of)
        self.t[0] += 5                                               # long shown: no guard wait
        res = allypanel.press(g, self.watch, 'decline', confirm=lambda: False, sleep=self.sleep, cls_of=cls_of)
        self.assertFalse(res['closed'])
        self.assertEqual(res['point'], (1106, 335))
        with self.assertRaises(ValueError):
            allypanel.press(g, self.watch, 'maybe', sleep=self.sleep, cls_of=cls_of)
        g.set_panel(0)
        with self.assertRaises(RuntimeError) as cm:
            allypanel.press(g, self.watch, 'accept', sleep=self.sleep, cls_of=cls_of)
        self.assertIn('not on screen', str(cm.exception))

    def test_press_without_confirm_waits_for_it_to_hide(self):
        g = FakeGame()
        self.watch.now(g, cls_of)
        self.t[0] += 5

        def sleep(s):
            self.t[0] += s
            g.set_panel(0)
        self.assertTrue(allypanel.press(g, self.watch, 'accept', sleep=sleep, cls_of=cls_of)['closed'])


if __name__ == '__main__':
    unittest.main()
