import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import winproc  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402


def req(*argv):
    return to_request(build_parser().parse_args(list(argv)))


class StartFlagsTest(unittest.TestCase):
    def test_defaults_are_headless(self):
        op, a, _t = req('start')
        self.assertEqual(op, 'start')
        self.assertTrue(a['headless'])
        self.assertTrue(a['draw'])
        self.assertEqual(a['activation'], 'pointer')

    def test_start_flags(self):
        _op, a, _t = req('start', '--visible', '--no-draw', '--activation', 'patch')
        self.assertFalse(a['headless'])
        self.assertFalse(a['draw'])
        self.assertEqual(a['activation'], 'patch')

    def test_size(self):
        from settings import parse_size
        self.assertEqual(req('start')[1]['size'], '1920x1080')
        self.assertEqual(req('start', '--size', '1280x720')[1]['size'], '1280x720')
        self.assertEqual(parse_size('1920x1080'), (1920, 1080))
        for bad in ('big', '100x100', '8000x4000'):
            with self.assertRaises(ValueError):
                parse_size(bad)

    def test_clean_shots_request(self):
        op, a, _t = req('clean-shots', '--run', '2026-11-29-081', '--keep', 'bug')
        self.assertEqual((op, a), ('clean_shots', {'run': '2026-11-29-081', 'keep': ['bug']}))

    def test_look_is_its_own_request(self):
        self.assertEqual(req('look')[:2], ('look', {}))

    def test_activation_choices(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            req('start', '--activation', 'other')


class WindowTest(unittest.TestCase):
    def test_virtual_screen(self):
        vs = winproc.virtual_screen()
        self.assertEqual(len(vs), 4)
        self.assertTrue(all(isinstance(v, int) for v in vs))
        self.assertGreater(vs[2], 0)
        self.assertGreater(vs[3], 0)

    def test_offscreen_rect(self):
        vs = (0, 0, 1920, 1080)
        self.assertFalse(winproc.is_onscreen((1920 + 200, 0, 1280, 720), vs))
        self.assertTrue(winproc.is_onscreen((0, 0, 10, 10), vs))
        self.assertTrue(winproc.is_onscreen((1900, 0, 1280, 720), vs))     # partly on screen
        self.assertFalse(winproc.is_onscreen((-3000, 0, 1280, 720), vs))


if __name__ == '__main__':
    unittest.main()
