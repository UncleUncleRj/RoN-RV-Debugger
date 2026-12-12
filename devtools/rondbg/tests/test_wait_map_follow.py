"""Faults a Conquer the World game showed (Hybrid, Matrix Vision on): wait --seconds ran on with no end under a game
window, wait --playing sat out 120 s on the campaign map, status and state called the map "menu/setup" and "a modal
window is open", and the camera stood still all battle (orders never started the follow)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402
import campaign  # noqa: E402
import play  # noqa: E402
from daemon import Daemon  # noqa: E402
from test_orders import FakeGame, ME, daemon, obj  # noqa: E402

NOT_REACHED = 'Error: wait {"frame":930} not reached within 5000 ms (frame 900, playing 1, last pump 21 ms ago)'


class StillGame(FakeGame):
    """A match whose frame never moves; every wait slice times out."""
    def __init__(self, modal=False, paused=False):
        super().__init__()
        self.modal = modal
        self.paused = paused
        self.slices = 0

    def status(self):
        return {'mp': False, 'playing': True, 'frame': 900, 'paused': self.paused, 'modal': self.modal,
                'pumpCalls': 1}

    def job(self, kind, args, deadline_ms):
        if kind == 'wait':
            self.slices += 1
            if self.slices > 50:
                raise AssertionError('the wait never ended')
            raise RuntimeError(NOT_REACHED)
        return super().job(kind, args, deadline_ms)


class WaitSecondsWindowTest(unittest.TestCase):
    def make(self, g):
        if hasattr(g, 'status'):
            g.rpc.status = g.status
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        p = mock.patch.object(Daemon, 'players', lambda self, g, shared=False: [])
        p.start()
        self.addCleanup(p.stop)
        return d

    def test_a_game_window_ends_it(self):
        g = StillGame(modal=True)
        d = self.make(g)
        rep = d.handle({'op': 'wait', 'args': {'seconds': 40}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(g.slices, 1)                                   # noticed after one slice
        self.assertIn('a game window is open', rep['data']['lines'][0])
        self.assertIn('modal', rep['data']['lines'][0])

    def test_a_frame_that_stands_still_ends_it(self):
        g = StillGame()
        d = self.make(g)
        d.WAIT_STALL_S = 0
        rep = d.handle({'op': 'wait', 'args': {'seconds': 40}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertIn('did not move', rep['data']['lines'][0])

    def test_a_window_that_lets_frames_run_does_not_end_it(self):
        g = FakeGame()
        state = {'frame': 900}
        g.rpc.status = lambda: {'mp': False, 'playing': True, 'frame': state['frame'], 'paused': False,
                                'modal': True, 'pumpCalls': 1}

        def job(kind, args, deadline_ms):
            state['frame'] = args['frame']
            return {'frame': state['frame'], 'playing': True}
        g.job = job
        d = self.make(g)
        rep = d.handle({'op': 'wait', 'args': {'seconds': 10}})
        self.assertIn('waited 10 s of game time', rep['data']['lines'][0])
        self.assertNotIn('window', rep['data']['lines'][0])


class WaitPlayingMapTest(unittest.TestCase):
    def make(self, views, plays_after=None):
        g = FakeGame()
        calls = {'n': 0}

        def job(kind, args, deadline_ms):
            calls['n'] += 1
            if plays_after is not None and calls['n'] > plays_after:
                return {'frame': 0, 'playing': True}
            raise RuntimeError('Error: wait {"playing":true} not reached within %d ms (frame 0, playing 0)'
                               % deadline_ms)
        g.job = job
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        it = iter(views)
        last = {'v': None}

        def read_view(_g, neighbors='armies'):
            last['v'] = next(it, last['v'])
            return last['v']
        for p in (mock.patch.object(campaign, 'read_view', read_view),
                  mock.patch.object(campaign, 'view_lines',
                                    lambda v, *a, **k: ['Conquer the World, round 2, Ancient Age: your turn'])):
            p.start()
            self.addCleanup(p.stop)
        return d, calls

    def test_returns_when_the_map_waits_for_you(self):
        d, calls = self.make([None, {'phase': 'busy'}, {'phase': 'turn'}, {'phase': 'turn'}])
        rep = d.handle({'op': 'wait', 'args': {'playing': True, 'timeout': 120}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['ctw_map'], 'turn')
        self.assertFalse(rep['data']['playing'])
        self.assertIn('the Conquer the World map waits for you', rep['data']['lines'][0])
        self.assertIn('your turn', rep['data']['lines'][0])
        self.assertEqual(calls['n'], 4)                 # seen twice in a row, not at the first sight

    def test_a_window_over_the_map_counts_too(self):
        d, _calls = self.make([{'phase': 'window'}, {'phase': 'window'}])
        rep = d.handle({'op': 'wait', 'args': {'playing': True, 'timeout': 120}})
        self.assertEqual(rep['data']['ctw_map'], 'window')

    def test_the_other_nations_turn_waits_on(self):
        d, _calls = self.make([{'phase': 'busy'}], plays_after=None)
        d.MAP_POLL_MS = 10
        rep = d.handle({'op': 'wait', 'args': {'playing': True, 'timeout': 0.2}})
        self.assertFalse(rep['ok'])
        self.assertIn('not reached within 200 ms', rep['error'])

    def test_a_battle_that_starts_is_reached(self):
        d, _calls = self.make([None], plays_after=2)
        rep = d.handle({'op': 'wait', 'args': {'playing': True, 'timeout': 120}})
        self.assertTrue(rep['data']['playing'])
        self.assertIn('reached', rep['data']['lines'][0])


class MapWordsTest(unittest.TestCase):
    def status_lines(self, on_map, last_start=None, starting=None):
        d = daemon(FakeGame())
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        d.last_start = last_start
        d._ctw_starting = starting
        d.game.status = lambda: {'pid': 1, 'run': 'r', 'exe_variant': 'stock', 'frame': 0, 'playing': False,
                                 'pumpAgeMs': -1, 'hooks': 0, 'pumpCalls': 0, 'frames': 0, 'mp': False,
                                 'automation': True}
        d._on_ctw_map = lambda: on_map
        with mock.patch.object(d, 'capture_status', return_value=None), \
                mock.patch.object(d, 'audio_status', return_value=None):
            return d.op_status()['lines']

    def test_status_names_the_map(self):
        lines = self.status_lines(True, {'ctw': 'Americans'})
        self.assertIn('on the Conquer the World map', lines[0])
        self.assertNotIn('menu/setup', lines[0])
        self.assertFalse([l for l in lines if l.startswith('starting:')], lines)   # it is there, not starting

    def test_starting_while_the_ctw_start_still_runs(self):
        # _ctw_agent's op_start sets its own last_start (no ctw key); status must still name the starting campaign
        lines = self.status_lines(False, {'autostart': False}, starting='Americans')
        self.assertIn('starting: a Conquer the World campaign as Americans', lines[1])
        self.assertIn('menu/setup', lines[0])

    def test_state_on_the_map_is_no_modal_window(self):
        g = FakeGame()
        g.rpc.status = lambda: {'mp': False, 'playing': False, 'frame': 0, 'paused': False, 'modal': True,
                                'pumpCalls': 1}
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        d._on_ctw_map = lambda: True
        for view, want, unwanted in (({'phase': 'turn', 'window': None}, 'on the Conquer the World map', 'window'),
                                     ({'phase': 'window', 'window': {'class': 'ConquestNewsWin', 'hint': 'news'}},
                                      'a window over the map is open: ConquestNewsWin', 'modal window')):
            with mock.patch.object(campaign, 'read_view', lambda _g, neighbors='armies', v=view: v):
                first = d.op_state()['lines'][0]
            self.assertIn(want, first)
            self.assertNotIn(unwanted, first.replace(want, ''))


class FollowTest(unittest.TestCase):
    def make(self, g=None, units=None):
        g = g or FakeGame()
        d = daemon(g, sight='engine', play='hybrid')
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        self.follows = []
        d._set_follow = lambda who, ids: self.follows.append((who, list(ids)))
        if units is not None:
            p = mock.patch.object(Daemon, '_units_of', lambda self, g, who: [dict(u) for u in units])
            p.start()
            self.addCleanup(p.stop)
        return d

    def test_order_move_and_attack_follow_military_units(self):
        d = self.make()
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '1 2', 'x': 10, 'y': 12}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.follows, [(ME, [1, 2])])
        self.assertIn('camera follows them', ' '.join(rep['data']['lines']))
        rep = d.handle({'op': 'order', 'args': {'verb': 'attack', 'ids': '1', 'x': 10, 'y': 12}})   # attack-move
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.follows[-1], (ME, [1]))

    def test_no_follow_for_citizens_other_verbs_online_or_off(self):
        d = self.make()
        self.assertIsNone(d._follow_order(None, {'mp': False}, ME, 'move', '3'))         # a Citizen
        self.assertIsNone(d._follow_order(None, {'mp': False}, ME, 'build', '1 2'))      # not a sending order
        self.assertIsNone(d._follow_order(None, {'mp': True}, ME, 'move', '1 2'))        # camera is refused online
        self.assertIsNone(d._follow_order(None, {'mp': False}, ME, 'move', '2:5'))       # not yours
        d._follow_auto = False                                                          # camera --follow off
        self.assertIsNone(d._follow_order(None, {'mp': False}, ME, 'move', '1 2'))
        self.assertEqual(self.follows, [])

    def test_scouts_are_never_followed(self):
        units = [obj(ME, 20, name='Scout'), obj(ME, 21, name='Special Forces'), obj(ME, 1, name='Slinger')]
        d = self.make(units=units)
        self.assertIsNone(d._follow_order(None, {'mp': False}, ME, 'move', [20, 21]))
        self.assertIsNotNone(d._follow_order(None, {'mp': False}, ME, 'move', [20, 21, 1]))
        self.assertEqual(self.follows, [(ME, [1])])

    def test_follow_on_again_after_off(self):
        d = self.make()
        d._follow_auto = False
        d.handle({'op': 'camera', 'args': {'follow': 'army'}})
        self.assertTrue(d._follow_auto)


if __name__ == '__main__':
    unittest.main()
