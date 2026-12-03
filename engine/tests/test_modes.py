"""The two switches, Play (Wire | LMH) and Sight (In sight | Engine): one rule per op for the four combinations
(docs/wire-play.md, "Tool by tool, during a match")."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from daemon import Daemon  # noqa: E402
from rules import MODE_TABLE, SIGHT_MODES, mode_rule, refusal  # noqa: E402

CELLS = (('wire', 'insight'), ('wire', 'engine'), ('lmh', 'insight'), ('lmh', 'engine'))


class ModeRuleTest(unittest.TestCase):
    def row(self, op, want, args=None):
        """Every cell of one op's row: want is (Wire + In sight, Wire + Engine, LMH + In sight, LMH + Engine)."""
        got = tuple(mode_rule(op, args or {}, play, sight) for play, sight in CELLS)
        self.assertEqual(got, want, op)

    def test_sight_modes(self):
        self.assertEqual(SIGHT_MODES, {'insight': 'In sight', 'engine': 'Engine'})

    def test_screen(self):
        for op in ('look', 'frame', 'modal', 'panel', 'keys', 'screenshot'):
            self.row(op, ('run', 'run', 'run', 'run'))

    def test_hands(self):
        for op in ('move', 'click', 'drag', 'wheel', 'key', 'type'):
            self.row(op, ('run', 'run', 'run', 'run'))

    def test_orders(self):
        for op in ('order', 'army'):
            self.row(op, ('run', 'run', 'refused', 'refused'))

    def test_reads(self):
        for op in ('state', 'units', 'seen', 'tile'):
            self.row(op, ('filtered', 'run', 'refused', 'run'))
        self.row('units', ('filtered', 'run', 'refused', 'run'), {'enemies': True})

    def test_events(self):
        self.row('events', ('filtered', 'run', 'refused', 'run'))

    def test_view_and_clock(self):
        for op in ('camera', 'pause', 'resume', 'step', 'unpause'):
            self.row(op, ('run', 'run', 'refused', 'refused'))

    def test_script_orders(self):
        self.row('army', ('limited', 'run', 'refused', 'refused'), {'who': 2})
        self.row('explore', ('limited', 'run', 'refused', 'refused'))

    def test_raw_tools(self):
        for op in ('eval', 'get', 'watch', 'trace', 'hooks', 'unhook', 'results', 'count', 'log'):
            self.row(op, ('limited', 'run', 'refused', 'run'))

    def test_engine_writes(self):
        for op in ('set', 'call', 'console'):
            self.row(op, ('limited', 'run', 'refused', 'run'))

    def test_always(self):
        for op in ('start', 'stop', 'restart', 'battle', 'ctw', 'status', 'shutdown', 'view', 'inbox', 'reply',
                   'say', 'wait', 'atlas', 'sym', 'members', 'find_class'):
            self.row(op, ('run', 'run', 'run', 'run'))

    def test_dashes(self):
        self.row('find-class', ('run', 'run', 'run', 'run'))

    def test_unknown_op_refused_on_insight(self):
        self.row('frobnicate', ('refused', 'run', 'refused', 'run'))

    def test_every_daemon_op_classified(self):
        # an op added later without a row would be refused on In sight: name it here on purpose instead
        ops = sorted(n[3:] for n in dir(Daemon) if n.startswith('op_'))
        self.assertEqual([op for op in ops if op not in MODE_TABLE], [])

    def test_refusal_names_switch(self):
        self.assertTrue(refusal('eval', 'lmh', 'insight').startswith('refused by Sight: In sight'))
        self.assertTrue(refusal('state', 'lmh', 'insight').startswith('refused by Sight: In sight'))
        self.assertTrue(refusal('frobnicate', 'wire', 'insight').startswith('refused by Sight: In sight'))
        self.assertTrue(refusal('camera', 'lmh', 'insight').startswith('refused by Play-by-LMH'))
        self.assertTrue(refusal('army', 'lmh', 'engine').startswith('refused by Play-by-LMH'))
        self.assertIn('not filtered yet', refusal('state', 'wire', 'insight', 'filtered'))
        self.assertIn('not classified yet', refusal('eval', 'wire', 'insight', 'limited'))
        for op, play, sight in (('eval', 'lmh', 'insight'), ('camera', 'lmh', 'engine')):
            text = refusal(op, play, sight)
            self.assertNotIn('\n', text)
            self.assertIn(op, text)


if __name__ == '__main__':
    unittest.main()
