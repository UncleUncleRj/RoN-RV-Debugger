"""BoardOps (boardops.py): the board's scan, the board tool, the digest on replies and the way warning on orders
(docs/board.md). The game is faked at the engine's own read methods."""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402
import sight  # noqa: E402
from daemon import Daemon  # noqa: E402
from rules import FILTER_BUILT, YOU_ALLOWED, mode_rule  # noqa: E402
from _order_fixtures import FakeGame, ME, daemon  # noqa: E402

FOE = 2
HOP, TOWER = 0x100, 0x200
INFO = {HOP: {'cat': 0, 'range': 0, 'xs': 0, 'ys': 0}, TOWER: {'cat': 0, 'range': 10, 'xs': 0, 'ys': 0}}


def u(oid, x, y, ptype=HOP, name='Hoplite', military=True):
    return {'id': oid, 'type': name, 'ptype': ptype, 'military': military, 'x': x, 'y': y, 'hp': 100, 'max_hp': 100}


class BoardOpsTest(unittest.TestCase):
    def make(self, sight_mode='engine', play='wire', mp=False, seen=()):
        self.g = g = FakeGame(mp=mp)
        self.frame = 900
        g.rpc.status = lambda: {'mp': mp, 'playing': True, 'frame': self.frame, 'paused': False, 'pumpCalls': 1}
        d = daemon(g, sight=sight_mode, play=play)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        self.mine = [u(1, 110, 98), u(2, 110, 99), u(3, 111, 98)]
        self.foe_units = [u(5, 30, 30)]
        self.foe_buildings = [u(2010, 101, 98, TOWER, 'Tower', False)]
        self.seen = set(seen)
        self.job_ms = 1

        self.block = None

        def check_all(g, me, objects=(), tiles=(), bounds=None, timing=None):
            if self.block is not None:
                self.entered.set()
                self.block.wait(2)
            if timing is not None:
                timing.append(self.job_ms)
            objects = [tuple(k) for k in objects]
            return ({k: k in self.seen for k in objects}, {t: False for t in tiles}, {t: False for t in tiles}, None)
        for p in (mock.patch.object(Daemon, '_units_of', lambda s, g, who: [dict(x) for x in (
                      self.mine if who == ME else self.foe_units if who == FOE else [])]),
                  mock.patch.object(Daemon, '_buildings_of', lambda s, g, who: [dict(x) for x in (
                      self.foe_buildings if who == FOE else [])]),
                  mock.patch.object(Daemon, 'players', lambda s, g, shared=False, calls=True: [
                      {'player': ME, 'defeated': False}, {'player': FOE, 'defeated': False}]),
                  mock.patch.object(Daemon, '_site_world', lambda s, g, me: ({'tiles_x': 200, 'tiles_y': 200}, [])),
                  mock.patch.object(Daemon, '_board_bounds', lambda s, g: (200, 200)),
                  mock.patch.object(Daemon, '_type_info', lambda s, g, ptype: INFO.get(ptype)),
                  mock.patch.object(Daemon, 'you_playing', lambda s: False),
                  mock.patch.object(sight, 'check_all', check_all)):
            p.start()
            self.addCleanup(p.stop)
        return d

    def ok(self, d, op, **args):
        rep = d.handle({'op': op, 'args': args})
        self.assertTrue(rep['ok'], rep.get('error'))
        return rep

    def test_board_tool_renders(self):
        d = self.make()
        self.ok(d, 'group', name='attack-blue', ids='1 2 3')
        text = '\n'.join(self.ok(d, 'board', around='@attack-blue')['data']['lines'])
        self.assertTrue(text.startswith('board around @attack-blue (110,98)'), text[:80])
        self.assertIn('[engine] T Tower 2:2010 (101,98) reach 10+', text)       # Matrix Vision on, not seen

    def test_a_rules_look_leaves_the_agents_changes_alone(self):
        """What changed is told since the agent's own last board, not since one a plan rule read."""
        d = self.make()
        self.ok(d, 'board')
        self.foe_buildings.append(u(2011, 60, 60, TOWER, 'Tower', False))
        rep = d._dispatch({'op': 'board', 'args': {'_source': 'plan'}})[0]
        self.assertTrue(rep['ok'], rep)
        for told in (True, False):
            lines = [x for x in self.ok(d, 'board')['data']['lines'] if x.startswith('changes')]
            self.assertEqual(any('Tower 2:2011' in x for x in lines), told, lines)

    def test_insight_switch_hides_engine_objects(self):
        d = self.make()
        d._board_scan(self.g)                                   # scanned with Matrix Vision on
        d.sight = 'insight'
        self.assertNotIn('Tower', '\n'.join(self.ok(d, 'board')['data']['lines']))
        self.assertFalse([x for x in d._board_digest() if 'Tower' in x])
        self.assertIsNone(d._board_warning(self.g, ME, 'move', '1 2 3', 90, 98, None))

    def test_digest_rides_on_replies(self):
        d = self.make(seen=[(FOE, 2010)])
        d._board_scan(self.g)
        rep = self.ok(d, 'group')
        board_lines = [x for x in rep.get('messages') or [] if x.startswith('BOARD: ')]
        self.assertTrue(any('inside the reach of Tower 2:2010' in x for x in board_lines), rep.get('messages'))
        rep = self.ok(d, 'group')
        self.assertFalse([x for x in rep.get('messages') or [] if x.startswith('BOARD: ')])

    def test_no_digest_when_stale_or_other_match(self):
        d = self.make(seen=[(FOE, 2010)])
        d._board_scan(self.g)
        d._board['snap']['wall'] -= 16
        self.assertEqual(d._board_digest(), [])
        d._board_scan(self.g)
        self.frame = 30                                        # a new battle: the old snapshot is not this match's
        self.assertEqual(d._board_digest(), [])

    def test_new_battle_starts_a_new_memory(self):
        d = self.make(sight_mode='insight', seen=[(FOE, 2010)])
        d._board_scan(self.g)
        self.seen = set()
        self.assertIn(2010, [x['id'] for x in d._board_scan(self.g)['insight']])     # remembered
        self.frame = 30
        self.assertNotIn(2010, [x['id'] for x in d._board_scan(self.g)['insight']])  # a new battle forgets

    def test_no_scan_on_lmh_without_matrix_vision_or_you_play(self):
        d = self.make(seen=[(FOE, 2010)])
        d._board_scan(self.g)
        d.play_mode, d.sight = 'lmh', 'insight'
        self.assertFalse(d._board_allowed())
        self.assertEqual(d._board_digest(), [])
        d.play_mode, d.sight = 'wire', 'engine'
        self.assertTrue(d._board_allowed())
        with mock.patch.object(Daemon, 'you_playing', lambda s: True):
            self.assertFalse(d._board_allowed())

    def test_online_slow_sight_turns_the_digest_off(self):
        d = self.make(mp=True, seen=[(FOE, 2010)])
        self.job_ms = 9
        d._board_scan(self.g)
        self.assertFalse(d._board_live(self.g.rpc.status()))
        self.assertEqual(d._board_digest(), [])
        self.ok(d, 'board')                                     # asked for, it still answers
        self.job_ms = 2
        d._board_scan(self.g)
        self.assertTrue(d._board_live(self.g.rpc.status()))

    def test_order_through_reach_is_sent_with_a_warning(self):
        d = self.make(seen=[(FOE, 2010)])
        d._board_scan(self.g)
        rep = self.ok(d, 'order', verb='move', ids='1 2', x=90, y=98)
        self.assertTrue([j for j in self.g.jobs if j[0] == 'order'])
        self.assertTrue(rep['data']['lines'][-1].startswith('WARNING: the way from (110,98) to (90,98) passes '
                                                            'through the reach of Tower 2:2010'),
                        rep['data']['lines'])
        self.foe_buildings = []                                 # the tower is gone: no warning
        d._board_scan(self.g)
        rep = self.ok(d, 'order', verb='move', ids='1 2', x=90, y=98)
        self.assertFalse([x for x in rep['data']['lines'] if x.startswith('WARNING')])

    def test_changes_line_restarts_after_a_vision_switch(self):
        d = self.make()
        self.ok(d, 'board')                                     # drawn with Matrix Vision on: the tower on it
        d.sight = 'insight'
        text = '\n'.join(self.ok(d, 'board')['data']['lines'])
        self.assertNotIn('Tower', text)                         # not "gone": the player never saw it

    def test_match_key_ignores_an_older_read_that_lands_late(self):
        d = self.make()
        d._match_key(self.g)
        b_done, keys = threading.Event(), {}

        def status():
            if threading.current_thread().name == 'late':
                f = self.frame                                  # read first, delivered after the other thread's
                b_done.wait(0.5)
                return {'mp': False, 'playing': True, 'frame': f, 'paused': False, 'pumpCalls': 1}
            return {'mp': False, 'playing': True, 'frame': self.frame + 3, 'paused': False, 'pumpCalls': 1}
        self.g.rpc.status = status
        late = threading.Thread(target=lambda: keys.__setitem__('late', d._match_key(self.g)), name='late')
        late.start()
        time.sleep(0.05)
        now = d._match_key(self.g)
        b_done.set()
        late.join()
        self.assertEqual(keys['late'], now)
        self.assertEqual(now[2], 0)                             # no new battle

    def test_match_key_knows_a_loaded_save(self):
        """A save with a higher frame than the match before it: the count of matches the engine set up rises."""
        d = self.make()
        now = {'mp': False, 'playing': True, 'frame': 100, 'paused': False, 'pumpCalls': 1, 'matches': 3}
        self.g.rpc.status = lambda: dict(now)
        d._group_store(self.g)['guard'] = {1}
        first = d._match_key(self.g)
        now.update(frame=101)
        self.assertEqual(d._match_key(self.g), first)
        now.update(frame=9000, matches=4)
        second = d._match_key(self.g)
        self.assertNotEqual(second, first)
        self.assertEqual(d._group_store(self.g), {})
        now.update(frame=20, matches=5)                         # both signs at once are one new match
        self.assertEqual(d._match_key(self.g)[2], second[2] + 1)

    def test_digest_does_not_wait_for_a_running_scan(self):
        d = self.make(seen=[(FOE, 2010)])
        d._board_scan(self.g)                                   # a snapshot to answer from
        self.block, self.entered = threading.Event(), threading.Event()
        scan = threading.Thread(target=d._board_scan, args=(self.g,))
        scan.start()
        self.assertTrue(self.entered.wait(2))                   # the scan waits inside its sight job
        t0 = time.time()
        d._board_digest()
        took = time.time() - t0
        self.block.set()
        scan.join()
        self.assertLess(took, 0.5)

    def test_rules_row(self):
        self.assertEqual([mode_rule('board', {}, p, s) for p in ('wire', 'hybrid', 'lmh') for s in ('insight', 'engine')],
                         ['filtered', 'run', 'filtered', 'run', 'refused', 'run'])
        self.assertIn('board', FILTER_BUILT)
        self.assertIn('board', YOU_ALLOWED)


if __name__ == '__main__':
    unittest.main()
