"""The two switches, Play (Wire | Hybrid | LMH) and the Sees Through Shroud toggle (off 'insight' | on 'engine'): one
rule per op for the six combinations (docs/pure-wire.md, "Tool by tool, during a match")."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from daemon import Daemon  # noqa: E402
from rules import CAPTIONS, COMBINATIONS, MODE_CELLS, MODE_TABLE, SIGHT_MODES, by_hand, mode_rule, refusal  # noqa: E402

CELLS = (('wire', 'insight'), ('wire', 'engine'), ('hybrid', 'insight'), ('hybrid', 'engine'),
         ('lmh', 'insight'), ('lmh', 'engine'))
SHROUD = 'refused by Sees Through Shroud: off'


class ModeRuleTest(unittest.TestCase):
    def row(self, op, want, args=None):
        """Every cell of one op's row: want is (Wire off, Wire on, Hybrid off, Hybrid on, LMH off, LMH on), on/off
        the Sees Through Shroud toggle."""
        got = tuple(mode_rule(op, args or {}, play, sight) for play, sight in CELLS)
        self.assertEqual(got, want, op)

    def test_cells(self):
        self.assertEqual(MODE_CELLS, CELLS)
        self.assertEqual(set(COMBINATIONS), set(CELLS))
        self.assertEqual(set(CAPTIONS), set(CELLS))

    def test_sight_modes(self):
        self.assertEqual(SIGHT_MODES, {'insight': 'Sees Through Shroud off', 'engine': 'Sees Through Shroud on'})

    def test_screen(self):
        for op in ('look', 'frame', 'modal', 'panel', 'keys', 'screenshot'):
            self.row(op, ('run',) * 6)

    def test_hands(self):
        # pure Wire: engine routes only, no mouse or keys during a match
        for op in ('move', 'click', 'drag', 'wheel', 'key', 'type'):
            self.row(op, ('refused', 'refused', 'run', 'run', 'run', 'run'))
        # modal --press runs everywhere: the engine presses a button on Wire and Hybrid (play.py _press); op_modal
        # itself refuses a click on Wire during a match
        self.row('modal', ('run',) * 6, {'press': 'OK'})

    def test_orders(self):
        for op in ('order', 'army'):
            self.row(op, ('run', 'run', 'run', 'run', 'refused', 'refused'))

    def test_reads(self):
        for op in ('state', 'units', 'seen', 'tile'):
            self.row(op, ('filtered', 'run', 'filtered', 'run', 'refused', 'run'))
        self.row('units', ('filtered', 'run', 'filtered', 'run', 'refused', 'run'), {'enemies': True})

    def test_events(self):
        self.row('events', ('filtered', 'run', 'filtered', 'run', 'refused', 'run'))

    def test_view_and_clock(self):
        for op in ('camera', 'pause', 'resume', 'step', 'unpause'):
            self.row(op, ('run', 'run', 'run', 'run', 'refused', 'refused'))

    def test_script_orders(self):
        self.row('army', ('limited', 'run', 'limited', 'run', 'refused', 'refused'), {'who': 2})
        self.row('explore', ('limited', 'run', 'limited', 'run', 'refused', 'refused'))

    def test_raw_tools(self):
        for op in ('eval', 'get', 'watch', 'trace', 'hooks', 'unhook', 'results', 'count', 'log'):
            self.row(op, ('limited', 'run', 'limited', 'run', 'refused', 'run'))

    def test_engine_writes(self):
        for op in ('set', 'call', 'console'):
            self.row(op, ('limited', 'run', 'limited', 'run', 'refused', 'run'))

    def test_always(self):
        for op in ('start', 'stop', 'restart', 'battle', 'ctw', 'status', 'shutdown', 'view', 'inbox', 'reply',
                   'say', 'wait', 'atlas', 'sym', 'members', 'find_class', 'chat'):
            self.row(op, ('run',) * 6)

    def test_dashes(self):
        self.row('find-class', ('run',) * 6)

    def test_unknown_op_refused_on_insight(self):
        self.row('frobnicate', ('refused', 'run', 'refused', 'run', 'refused', 'run'))

    def test_every_daemon_op_classified(self):
        # an op added later without a row would be refused with the shroud off: name it here on purpose instead
        ops = sorted(n[3:] for n in dir(Daemon) if n.startswith('op_'))
        self.assertEqual([op for op in ops if op not in MODE_TABLE], [])

    def test_by_hand(self):
        self.assertTrue(by_hand('click', {}, 'hybrid', True))
        self.assertTrue(by_hand('modal', {'press': 2}, 'hybrid', True))
        self.assertFalse(by_hand('modal', {}, 'hybrid', True))         # reading the window is no hand
        self.assertFalse(by_hand('click', {}, 'hybrid', False))         # the menus: not a fallback
        self.assertFalse(by_hand('click', {}, 'lmh', True))             # LMH plays by hand anyway
        self.assertFalse(by_hand('order', {}, 'hybrid', True))

    def test_refusal_names_switch(self):
        self.assertTrue(refusal('eval', 'lmh', 'insight').startswith(SHROUD))
        self.assertTrue(refusal('state', 'lmh', 'insight').startswith(SHROUD))
        self.assertTrue(refusal('frobnicate', 'wire', 'insight').startswith(SHROUD))
        self.assertTrue(refusal('frobnicate', 'hybrid', 'insight').startswith(SHROUD))
        self.assertTrue(refusal('camera', 'lmh', 'insight').startswith('refused by Play-by-LMH'))
        self.assertTrue(refusal('army', 'lmh', 'engine').startswith('refused by Play-by-LMH'))
        for sight in ('insight', 'engine'):
            self.assertTrue(refusal('click', 'wire', sight).startswith('refused by Play-by-Wire'))
        self.assertIn('Hybrid', refusal('key', 'wire', 'engine'))
        self.assertIn('not filtered yet', refusal('state', 'wire', 'insight', 'filtered'))
        self.assertIn('not classified yet', refusal('eval', 'hybrid', 'insight', 'limited'))
        for op, play, sight in (('eval', 'lmh', 'insight'), ('camera', 'lmh', 'engine'), ('drag', 'wire', 'insight')):
            text = refusal(op, play, sight)
            self.assertNotIn('\n', text)
            self.assertIn(op, text)


class DebugModeTest(unittest.TestCase):
    """The multiplayer debug mode (docs/debug-sessions.md): reads only for what the debug sessions add, the message
    log line the one game call left."""

    def test_mp_mode_refuses_writes_but_line(self):
        from types import SimpleNamespace
        from rules import MP_DEBUG_CALLS, debug_call_refusal
        self.assertEqual(MP_DEBUG_CALLS, frozenset({'dbgline'}))
        for op in ('set', 'call', 'write', 'you_record_close', 'console'):
            self.assertIsNone(debug_call_refusal('single', op))
            why = debug_call_refusal('multiplayer', op)
            self.assertTrue(why.startswith('refused by the multiplayer debug mode'), why)
            self.assertIn(op, why)
        self.assertIsNone(debug_call_refusal('multiplayer', 'dbgline'))

        d = Daemon.__new__(Daemon)                  # no game: the mode from the Recorder alone
        d.game = None
        d.recorder = SimpleNamespace(mp=False)
        self.assertEqual(d.debug_mode(), 'single')
        self.assertEqual(d.debug_mode({'playing': 1, 'mp': True}), 'multiplayer')   # the game's own flag
        self.assertEqual(d.debug_mode({'playing': 0, 'mp': True}), 'single')        # a lobby is not a match
        d.recorder.mp = True
        self.assertEqual(d.debug_mode(), 'multiplayer')
        ran = []
        with self.assertRaises(RuntimeError) as cm:
            d._plan_call('set', lambda: ran.append('set'))
        self.assertIn('multiplayer debug mode', str(cm.exception))
        self.assertEqual(d._plan_call('dbgline', lambda: ran.append('line') or 'posted'), 'posted')
        self.assertEqual(ran, ['line'])
        self.assertEqual(d._debug_mode_line('multiplayer'), 'debug mode: multiplayer (reads only)')
        self.assertEqual(d._debug_mode_line('single'), 'debug mode: single')


if __name__ == '__main__':
    unittest.main()
