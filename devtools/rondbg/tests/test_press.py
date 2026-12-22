"""modal --press: on Play-by-Wire and Hybrid a button is pressed by the engine (modalops.py _press,
hooks/deferred-calls.js); any other control is clicked, which Play-by-Wire refuses during a match; Play-by-LMH
clicks."""
import contextlib
import struct
import sys
import types
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import daemon  # noqa: E402
import windows  # noqa: E402

ROOT, NEXT, BTN, LIST = 0x1000, 0x2000, 0x1100, 0x1200
MODAL_VAR = 0x50


class Clock:
    """time.time and time.sleep for modalops.py: a sleep moves the clock, so the 3 s waits take no real time."""
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeCtx:
    def __init__(self, game):
        self.game = game

    def read(self, addr, n):
        assert addr == MODAL_VAR
        return struct.pack('<I', self.game.modal)


class FakeRpc:
    def __init__(self, mp):
        self.mp = mp

    def status(self):
        return {'mp': self.mp, 'playing': True, 'frame': 7}


class FakeGame:
    """states: what each defer_state answers in turn (the last repeats); on 'done' the modal window becomes
    after_done, on 'running' it becomes on_running (a window the press opened)."""
    def __init__(self, states=('done',), after_done=0, on_running=None, defer_error=None, mp=False, modals=None):
        self.modal = ROOT
        self.modals = list(modals or [])        # the modal window after each defer_state, in turn (overrides)
        self.states = list(states)
        self.after_done, self.on_running, self.defer_error = after_done, on_running, defer_error
        self.rpc = FakeRpc(mp)
        self.info = {}
        self.jobs = []

    def ctx(self):
        return FakeCtx(self)

    def job(self, kind, args, ms):
        self.jobs.append((kind, dict(args)))
        if kind == 'defer':
            if self.defer_error:
                raise RuntimeError(self.defer_error)
            return {'id': 3}
        if kind == 'defer_state':
            if args.get('cancel'):
                return {'id': 3, 'state': 'error', 'error': 'cancelled before it ran'}
            s = self.states.pop(0) if len(self.states) > 1 else self.states[0]
            if s == 'done':
                self.modal = self.after_done
            elif s == 'running' and self.on_running:
                self.modal = self.on_running
            if self.modals:
                self.modal = self.modals.pop(0) if len(self.modals) > 1 else self.modals[0]
            return {'id': 3, 'state': s, 'error': 'the button is disabled' if s == 'error' else None, 'frame': 9}
        raise AssertionError('unexpected job ' + kind)


def recs():
    return [{'addr': BTN, 'class': 'Button', 'depth': 1, 'id': -1, 'name': 'OK_BTN', 'text': 'OK', 'caption': '',
             'disabled': False, 'screen': (0, 0, 20, 20), 'center': (10, 10)},
            {'addr': LIST, 'class': 'ListBox2', 'depth': 1, 'id': 4, 'name': 'MAPS', 'caption': 'Maps',
             'disabled': False, 'screen': (0, 30, 20, 50), 'center': (10, 40)}]


class PressTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.d = daemon.Daemon(sym=object(), types=object())
        self.d._tl.playing = True
        self.clicks = []
        self.records = []
        self.d.op_click = lambda x, y, **k: self.clicks.append((x, y)) or {'lines': ['click done at frame 9']}
        self.d._record = lambda op, args, result, t0, frame=None: self.records.append((op, args))
        names = {ROOT: 'BasePop', NEXT: 'BasePop2'}
        self.patches = [mock.patch('modalops.time', types.SimpleNamespace(time=self.clock.time, sleep=self.clock.sleep)),
                        mock.patch('paths.root_value', lambda ctx, name: types.SimpleNamespace(addr=MODAL_VAR)),
                        mock.patch.object(windows, 'controls', lambda g, root: recs()),
                        mock.patch.object(windows, '_class', lambda ctx, p: names.get(p, 'Window')),
                        mock.patch.object(windows, '_text', lambda ctx, a: '')]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def press(self, g, what, play):
        self.d.game = g
        self.d._game = lambda: g
        self.d.play_mode = play
        return self.d.op_modal(press=what)

    def test_hybrid_button_is_an_engine_press(self):
        g = FakeGame(states=('queued', 'done'))
        out = self.press(g, 'OK', 'hybrid')
        self.assertEqual(self.clicks, [])
        self.assertIn('by the engine', out['lines'][0])
        self.assertIn('none (the game takes input)', out['lines'][0])
        self.assertEqual(g.jobs[0], ('defer', {'kind': 'press', 'btn': BTN, 'root': ROOT}))
        self.assertEqual(self.records, [('modal', {'press': 'OK'})])
        self.assertFalse(out['waiting'])

    def test_wire_button_in_a_match_is_an_engine_press(self):
        out = self.press(FakeGame(), 'OK', 'wire')
        self.assertEqual(self.clicks, [])
        self.assertTrue(out['engine'])

    def test_press_that_opens_a_window_waits_inside_it(self):
        out = self.press(FakeGame(states=('running',), on_running=NEXT), 'OK', 'wire')
        self.assertTrue(out['waiting'])
        self.assertIn('BasePop2', out['lines'][0])
        self.assertIn('answer it with modal --press', out['lines'][0])

    def test_gap_between_two_windows_is_not_the_end(self):
        # Resign Game: the game menu closes, and for a moment no window is up before the Resign pop-up opens
        out = self.press(FakeGame(states=('running',), modals=[0, 0, NEXT]), 'OK', 'hybrid')
        self.assertTrue(out['waiting'])
        self.assertIn('BasePop2', out['lines'][0])

    def test_pressed_window_that_stays(self):
        # a check box or a page button: pressed, the window stays; the wait ends a second after the press
        out = self.press(FakeGame(states=('done',), after_done=ROOT), 'OK', 'hybrid')
        self.assertIn('modal window now: BasePop', out['lines'][0])
        self.assertLess(self.clock.t - 1000.0, 3.0)

    def test_wire_refuses_a_click_in_a_match(self):
        with self.assertRaises(RuntimeError) as e:
            self.press(FakeGame(), 'Maps', 'wire')
        self.assertTrue(str(e.exception).startswith('refused by Play-by-Wire'))
        self.assertIn('ListBox2', str(e.exception))
        self.assertEqual(self.clicks, [])

    def test_wire_refuses_a_click_on_the_campaign_map(self):
        # SwitchOps.mode_of: the Conquer the World map counts as a match does for the hands (rules.map_rule)
        self.d._tl.on_map = True
        with self.assertRaises(RuntimeError) as e:
            self.press(FakeGame(), 'Maps', 'wire')
        self.assertTrue(str(e.exception).startswith('refused by Play-by-Wire (engine routes only, no mouse or keys) '
                                                    'on the Conquer the World map'), str(e.exception))
        self.assertEqual(self.clicks, [])

    def test_wire_refuses_a_button_the_agent_will_not_press(self):
        g = FakeGame(defer_error='not a button: no engine press for this control (its on_left_click is 0x534250)')
        with self.assertRaises(RuntimeError) as e:
            self.press(g, 'OK', 'wire')
        self.assertIn('not a button', str(e.exception))
        self.assertEqual(self.clicks, [])

    def test_wire_clicks_outside_a_match(self):
        self.d._tl.playing = False
        self.press(FakeGame(), 'Maps', 'wire')
        self.assertEqual(self.clicks, [(10, 40)])

    def test_hybrid_clicks_what_the_engine_cannot_press(self):
        self.press(FakeGame(), 'Maps', 'hybrid')
        self.assertEqual(self.clicks, [(10, 40)])
        g = FakeGame(defer_error='not a button: no engine press for this control')
        self.press(g, 'OK', 'hybrid')
        self.assertEqual(self.clicks, [(10, 40), (10, 10)])

    def test_lmh_clicks(self):
        g = FakeGame()
        self.press(g, 'OK', 'lmh')
        self.assertEqual(self.clicks, [(10, 10)])
        self.assertEqual(g.jobs, [])

    def test_error_from_the_game(self):
        with self.assertRaises(RuntimeError) as e:
            self.press(FakeGame(states=('error',)), 'OK', 'hybrid')
        self.assertIn('the button is disabled', str(e.exception))

    def test_a_press_that_never_runs_is_cancelled(self):
        g = FakeGame(states=('queued',))
        with self.assertRaises(RuntimeError) as e:
            self.press(g, 'OK', 'hybrid')
        self.assertIn('did not run', str(e.exception))
        self.assertEqual(g.jobs[-1], ('defer_state', {'id': 3, 'cancel': True}))

    def test_multiplayer_needs_online_mode(self):
        with self.assertRaises(RuntimeError):
            self.press(FakeGame(mp=True), 'OK', 'hybrid')

    @contextlib.contextmanager
    def loadwin(self):
        # the Save Game window: its Save button is the XML name "save"
        save = dict(recs()[0], name='save', text='Save')
        with mock.patch.object(windows, 'controls', lambda g, root: [save]), \
                mock.patch.object(windows, '_class', lambda ctx, p: 'LoadWin'):
            yield

    def test_loadwin_save_is_refused_unless_the_person_asked(self):
        for play in ('hybrid', 'wire', 'lmh'):
            g = FakeGame()
            with self.loadwin(), self.assertRaises(RuntimeError) as e:
                self.press(g, 'Save', play)
            self.assertEqual(str(e.exception), windows.SAVE_REFUSED)
            self.assertIn('save=true only when the person asked', str(e.exception))
            self.assertEqual(g.jobs, [])
            self.assertEqual(self.clicks, [])

    def test_loadwin_save_with_save_true_is_an_engine_press(self):
        g = FakeGame()
        with self.loadwin():
            self.d.game = g
            self.d._game = lambda: g
            self.d.play_mode = 'hybrid'
            out = self.d.op_modal(press='Save', save=True)
        self.assertEqual(g.jobs[0], ('defer', {'kind': 'press', 'btn': BTN, 'root': ROOT}))
        self.assertEqual(self.clicks, [])
        self.assertTrue(out['engine'])

    def test_loadwin_save_with_save_true_on_lmh_is_clicked(self):
        g = FakeGame()
        with self.loadwin():
            self.d.game = g
            self.d._game = lambda: g
            self.d.play_mode = 'lmh'
            self.d.op_modal(press='Save', save=True)
        self.assertEqual(self.clicks, [(10, 10)])
        self.assertEqual(g.jobs, [])


class PressableTest(unittest.TestCase):
    def test_engine_pressable(self):
        for cls in ('Button', 'IFaceButton', 'CheckBox', 'DropButton'):
            self.assertTrue(windows.engine_pressable(cls), cls)
        for cls in ('ListBox2', 'Scroll', 'MapSpot', 'ComboBox'):
            self.assertFalse(windows.engine_pressable(cls), cls)


if __name__ == '__main__':
    unittest.main()
