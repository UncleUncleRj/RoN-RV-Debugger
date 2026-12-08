"""You play: the agent's gate while the person plays, and the Main Menu start's Play lock (docs/you-play.md)."""
import os
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from rules import MODE_TABLE, PLAY_LOCK_REASON, YOU_ALLOWED, you_refusal  # noqa: E402
from symbols import Symbols  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)


class FakeRpc:
    def __init__(self, playing=False):
        self.playing = playing

    def status(self):
        return {'mp': False, 'playing': self.playing, 'frame': 5 if self.playing else 0, 'frames': 0}


class FakeGame:
    def __init__(self, playing=False):
        self.rpc = FakeRpc(playing)
        self.altered = []
        self.pid = 1
        self.run = None
        self.owned = True

    def alive(self):
        return True

    def needs_stop(self):
        return True

    def job(self, kind, args, deadline_ms):
        raise AssertionError('the agent reached the game: %s' % kind)


ACTING = ('click order army pause resume step unpause camera set call console eval explore restart stop start battle '
          'quick_match ctw trace watch chat options can').split()


class YouRulesTest(unittest.TestCase):
    def test_you_allows_reads_and_talk(self):
        for op in YOU_ALLOWED:
            self.assertIsNone(you_refusal(op), op)
        for op in ('state', 'look', 'inbox', 'reply', 'say', 'atlas', 'status', 'wait', 'mark', 'agent_event',
                   'agent-event'):
            self.assertIsNone(you_refusal(op), op)

    def test_you_refuses_acting(self):
        for op in ACTING:
            why = you_refusal(op)
            self.assertIsNotNone(why, op)
            self.assertIn('You play', why)
            self.assertTrue(why.startswith('refused: the person is playing this game (You play): %s'
                                           % op.replace('_', '-')), why)

    def test_unknown_op_refused(self):
        self.assertIsNotNone(you_refusal('zzz'))

    def test_modal_reads_but_never_presses(self):
        self.assertIsNone(you_refusal('modal'))
        self.assertIsNone(you_refusal('modal', {'all': True}))
        why = you_refusal('modal', {'press': 'OK'})
        self.assertTrue(why.startswith('refused: the person is playing this game (You play): modal --press'), why)
        self.assertIsNotNone(you_refusal('modal', {'press': 1}))

    def test_new_ops_classified(self):
        for op in ('menu', 'mark'):
            self.assertEqual(MODE_TABLE[op], ('run', 'run', 'run', 'run'), op)

    def test_handle_gates_agent_not_viewer(self):
        d = Daemon(sym=S, types=P)
        d.player = 'you'
        d.game = FakeGame(playing=True)
        rep = d.handle({'op': 'click', 'args': {'x': 5, 'y': 5}})
        self.assertFalse(rep['ok'])
        self.assertIn('You play', rep['error'])
        rep = d.handle({'op': 'eval', 'args': {'expr': 'get_age(1)', '_source': 'mcp'}})
        self.assertIn('You play', rep['error'])
        rep = d.handle({'op': 'modal', 'args': {'press': 'OK', '_source': 'mcp'}})     # the args reach the gate
        self.assertIn('modal --press', rep['error'])
        rep = d.handle({'op': 'chat', 'args': {'text': 'gg', '_source': 'mcp'}})
        self.assertIn('You play', rep['error'])
        rep = d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'x'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        rep = d.handle({'op': 'inbox'})                           # talk stays allowed
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(len(rep['data']['messages']), 1)

    def test_gate_only_while_the_you_game_runs(self):
        d = Daemon(sym=S, types=P)
        d.player = 'you'
        g = FakeGame()
        g.needs_stop = lambda: False                             # the person's game has ended
        d.game = g
        rep = d.handle({'op': 'battle', 'args': {'setup': {}}})
        self.assertNotIn('You play', rep.get('error') or '')

    def test_host_is_not_the_agent(self):
        d = Daemon(sym=S, types=P)
        d.player = 'you'
        d.game = FakeGame()
        with mock.patch.object(d, 'op_shutdown', return_value={'lines': ['daemon exiting']}):
            rep = d.handle({'op': 'shutdown', 'args': {'_source': 'host'}})
        self.assertTrue(rep['ok'], rep.get('error'))

    def test_dev_env_lifts_gate(self):
        d = Daemon(sym=S, types=P)
        d.player = 'you'
        d.game = FakeGame()
        with mock.patch.dict(os.environ, {'RVDBG_YOU_DEV': '1'}):
            rep = d.handle({'op': 'click', 'args': {'x': 5, 'y': 5}})
        self.assertNotIn('You play', rep.get('error') or '')

    def test_play_lock_refuses_wire_at_menus(self):
        d = Daemon(sym=S, types=P)
        d.menu_start, d.player, d.play_mode = True, 'agent', 'lmh'
        d.game = FakeGame(playing=False)
        self.assertTrue(d.play_locked())
        with self.assertRaises(RuntimeError) as cm:
            d.set_play_mode('wire')
        self.assertEqual(str(cm.exception), PLAY_LOCK_REASON)
        self.assertEqual(d.set_play_mode('lmh')['play_mode'], 'lmh')    # LMH stays possible
        d.game.rpc.playing = True                                        # a battle runs: unlocked
        self.assertFalse(d.play_locked())
        self.assertEqual(d.set_play_mode('wire')['play_mode'], 'wire')
        d.game.rpc.playing = False                                       # back at the menus: LMH again, locked
        self.assertTrue(d.play_locked())
        self.assertEqual(d.play_mode, 'lmh')

    def test_play_lock_only_for_a_menu_start(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(playing=False)
        self.assertFalse(d.play_locked())
        d.menu_start, d.player = True, 'you'
        self.assertFalse(d.play_locked())

    def test_switches_refused_while_you_play(self):
        d = Daemon(sym=S, types=P)
        d.player = 'you'
        with self.assertRaises(RuntimeError) as cm:
            d.set_play_mode('lmh')
        self.assertIn('the person is playing', str(cm.exception))
        with self.assertRaises(RuntimeError):
            d.set_sight('insight')

    def test_status_names_player_and_lock(self):
        d = Daemon(sym=S, types=P)
        lines = d.handle({'op': 'status'})['data']['lines']
        self.assertIn('player: agent  recording: on', lines)
        d.player, d.recording = 'you', False
        lines = d.handle({'op': 'status'})['data']['lines']
        self.assertIn('player: you  recording: off', lines)
        d.player, d.menu_start = 'agent', True
        d.game = FakeGame(playing=False)
        d.game.status = lambda: None
        lines = d.op_status()['lines']
        self.assertIn('play: locked on LMH until a battle starts', lines)


if __name__ == '__main__':
    unittest.main()
