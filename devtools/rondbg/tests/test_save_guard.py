"""The agent's mouse and keys never press Save in the game's save window unless the person asked (save=true):
a Save in a match the engine started ends the match after the save is written."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import daemon  # noqa: E402
import windows  # noqa: E402

LOADWIN = 0x900


def save_rec(**kw):
    return dict({'addr': 0x910, 'class': 'Button', 'depth': 2, 'id': -1, 'name': 'save', 'text': 'Save',
                 'caption': '', 'disabled': False, 'screen': (100, 100, 160, 120), 'center': (130, 110)}, **kw)


class FakeRpc:
    def __init__(self, modal):
        self.modal = modal

    def status(self):
        return {'modal': self.modal, 'playing': False, 'mp': False, 'frame': 7}


class FakeGame:
    def __init__(self, modal=True):
        self.rpc = FakeRpc(modal)


class SaveGuardTest(unittest.TestCase):
    def setUp(self):
        self.d = daemon.Daemon(sym=object(), types=object())
        self.d.source = 'mcp'
        self.g = FakeGame()
        self.d._game = lambda: self.g
        self.sent = []
        self.d._input = lambda kind, args, steps: self.sent.append(kind) or {'lines': ['%s done' % kind]}
        self.cls = 'LoadWin'
        self.recs = [save_rec()]
        self.patches = [mock.patch.object(self.d, '_modal_now', lambda g: (LOADWIN, self.cls)),
                        mock.patch.object(self.d, '_control_at', lambda g, x, y: None),
                        mock.patch.object(windows, 'controls', lambda g, p: self.recs)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def refused(self, fn, *a, **kw):
        with self.assertRaises(RuntimeError) as e:
            fn(*a, **kw)
        self.assertEqual(str(e.exception), windows.SAVE_REFUSED)
        self.assertEqual(self.sent, [])

    def test_left_click_on_save_is_refused(self):
        self.refused(self.d.op_click, 130, 110)
        self.refused(self.d.op_click, 130, 110, double=True)

    def test_save_true_lets_it_through(self):
        self.d.op_click(130, 110, save=True)
        self.d.op_key('enter', save=True)
        self.d.op_type('done\n', save=True)
        self.d.op_drag(10, 10, 130, 110, save=True)
        self.assertEqual(self.sent, ['click', 'key', 'type', 'drag'])

    def test_other_points_and_buttons_go_through(self):
        self.d.op_click(10, 10)
        self.d.op_click(160, 110)               # the right edge is outside
        self.d.op_click(130, 110, button='right')
        self.d.op_drag(130, 110, 10, 10)        # starts on Save, ends off it
        self.assertEqual(self.sent, ['click', 'click', 'click', 'drag'])

    def test_drag_ending_on_save_is_refused(self):
        self.refused(self.d.op_drag, 10, 10, 130, 110)

    def test_enter_is_refused_even_with_force(self):
        self.refused(self.d.op_key, 'enter')
        self.refused(self.d.op_key, 'Enter', force=True)
        self.refused(self.d.op_key, '0x0D')

    def test_other_keys_go_through(self):
        self.d.op_key('esc')
        self.d.op_key('a', force=True)
        self.assertEqual(self.sent, ['key', 'key'])

    def test_a_newline_typed_is_refused(self):
        self.refused(self.d.op_type, 'my game\n')
        self.refused(self.d.op_type, 'my game\r')
        self.d.op_type('my game')
        self.assertEqual(self.sent, ['type'])

    def test_the_persons_own_input_goes_through(self):
        for source in ('viewer', 'host'):
            self.d.source = source
            self.d.op_click(130, 110)
            self.d.op_key('enter')
        self.assertEqual(self.sent, ['click', 'key'] * 2)

    def test_a_program_or_a_sweep_is_the_agent(self):
        for source in ('cli', 'sweep'):
            self.d.source = source
            self.refused(self.d.op_click, 130, 110)

    def test_no_save_button_shown(self):
        cases = [('LoadWin', [save_rec(name='load', text='Load')]),      # the window loading a game
                 ('LoadWin', [save_rec(disabled=True)]),
                 ('LoadWin', [save_rec(screen=(0, 0, 0, 0))]),
                 ('BasePop', [save_rec()])]
        for cls, recs in cases:
            self.cls, self.recs = cls, recs
            self.d.op_click(130, 110)
            self.d.op_key('enter')
        self.assertEqual(self.sent, ['click', 'key'] * len(cases))

    def test_no_modal_window(self):
        self.g.rpc.modal = False
        self.d.op_click(130, 110)
        self.d.op_key('enter')
        self.assertEqual(self.sent, ['click', 'key'])

    def test_a_window_it_cannot_read_is_let_through(self):
        def broken(g, p):
            raise RuntimeError('read failed')
        with mock.patch.object(windows, 'controls', broken):
            self.d.op_click(130, 110)
        self.assertEqual(self.sent, ['click'])


class SaveButtonTest(unittest.TestCase):
    def test_is_save_button(self):
        self.assertTrue(windows.is_save_button('LoadWin', {'name': 'save'}))
        self.assertTrue(windows.is_save_button('loadwin', {'name': 'SAVE'}))
        self.assertFalse(windows.is_save_button('LoadWin', {'name': 'load'}))
        self.assertFalse(windows.is_save_button('MainMenu', {'name': 'save'}))
        self.assertFalse(windows.is_save_button(None, {}))


if __name__ == '__main__':
    unittest.main()
