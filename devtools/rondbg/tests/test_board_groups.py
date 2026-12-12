"""The agent's named groups as its forces (docs/board.md, 1b): a new group is named for its make-up by the game's own
rule for control groups (@infantry-1), renamed for its task (@attack-blue), merged by adding; a unit is in one group
at a time, the dead leave, a group remembers its last order, and a new battle starts with none."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402
import board  # noqa: E402
from daemon import Daemon  # noqa: E402
from _order_fixtures import FakeGame, ME, daemon  # noqa: E402

INF, CAV = 0x100, 0x104                 # type pointers of the fake units
CATS = {INF: 0, CAV: 1}


def unit(oid, ptype=INF, x=10, y=10, military=True, name='Hoplite'):
    return {'who': ME, 'id': oid, 'kind': 'unit', 'x': x, 'y': y, 'military': military, 'type': name,
            'ptype': ptype, 'hp': 100, 'max_hp': 100}


class MakeupNameTest(unittest.TestCase):
    def test_makeup_word_follows_the_game(self):
        self.assertEqual(board.makeup_word([0, 0, 0, 0]), 'infantry')
        self.assertEqual(board.makeup_word([0, 0, 0, 0, 1, 1]), 'mixed-army')      # the second has half: "Army"
        self.assertEqual(board.makeup_word([0, 0, 0, 0, 0, 1]), 'infantry')
        self.assertEqual(board.makeup_word([2, 2, 6]), 'mixed-expedition')        # armor with a ship
        self.assertEqual(board.makeup_word([0, 0, 1, 1, 6]), 'mixed-expedition')  # an army with a ship
        self.assertEqual(board.makeup_word([6, 7]), 'mixed-navy')
        self.assertEqual(board.makeup_word([8]), 'air')
        self.assertEqual(board.makeup_word([4, 5]), 'support')
        self.assertEqual(board.makeup_word([3]), 'artillery')
        self.assertEqual(board.makeup_word([]), 'mixed-army')

    def test_next_name(self):
        self.assertEqual(board.next_name('infantry', {'infantry-1', 'infantry-3'}), 'infantry-2')
        self.assertEqual(board.next_name('air', set()), 'air-1')


class GroupOpTest(unittest.TestCase):
    def make(self, units=None, frame=900):
        self.g = FakeGame()
        self.frame = frame
        self.g.rpc.status = lambda: {'mp': False, 'playing': True, 'frame': self.frame, 'paused': False,
                                     'pumpCalls': 1}
        d = daemon(self.g, sight='engine')
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        self.units = units if units is not None else [unit(1), unit(2), unit(3, CAV), unit(9)]
        for p in (mock.patch.object(Daemon, '_units_of', lambda s, g, who: [dict(u) for u in self.units]
                                    if who == ME else []),
                  mock.patch.object(Daemon, '_type_cat', lambda s, g, ptype: CATS.get(ptype, 0))):
            p.start()
            self.addCleanup(p.stop)
        return d

    def group(self, d, **args):
        rep = d.handle({'op': 'group', 'args': args})
        self.assertTrue(rep['ok'], rep.get('error'))
        return rep['data']

    def test_nameless_save_takes_the_makeup_name(self):
        d = self.make()
        out = self.group(d, ids='1 2')
        self.assertEqual(out['groups'], {'infantry-1': [1, 2]})
        self.assertTrue(out['lines'][0].startswith('group infantry-1: 2 units'), out['lines'])
        out = self.group(d, ids='9')
        self.assertIn('infantry-2', out['groups'])

    def test_a_unit_is_in_one_group(self):
        d = self.make()
        self.group(d, name='a', ids='1 2')
        out = self.group(d, name='b', ids='2 3')
        self.assertEqual(out['groups'], {'a': [1], 'b': [2, 3]})
        out = self.group(d, name='b', add=True, ids='@a')
        self.assertEqual(out['groups'], {'b': [2, 3, 1]})
        self.assertTrue(any('a' in ln and 'merged' in ln for ln in out['lines']), out['lines'])

    def test_rename_keeps_units_and_order(self):
        d = self.make()
        self.group(d, ids='1 2')
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '@infantry-1', 'x': 10, 'y': 12}})
        self.assertTrue(rep['ok'], rep.get('error'))
        out = self.group(d, name='infantry-1', rename='attack-blue')
        self.assertEqual(out['groups'], {'attack-blue': [1, 2]})
        self.assertIn('attack-blue', d._group_orders_of(self.g))
        self.assertNotIn('infantry-1', d._group_orders_of(self.g))
        self.group(d, name='guard', ids='3')
        rep = d.handle({'op': 'group', 'args': {'name': 'guard', 'rename': 'attack-blue'}})
        self.assertFalse(rep['ok'])
        self.assertIn('attack-blue', rep['error'])
        rep = d.handle({'op': 'group', 'args': {'name': 'guard', 'rename': 'reinforce-@cavalry-3'}})
        self.assertFalse(rep['ok'])

    def test_dead_leave(self):
        d = self.make()
        self.group(d, name='a', ids='1 2 9')
        self.units = [u for u in self.units if u['id'] != 9]
        self.assertEqual(d._expand_ids(self.g, '@a'), '1 2')
        out = self.group(d)
        self.assertEqual(out['groups'], {'a': [1, 2]})
        self.assertTrue(any('1 lost since the last list' in ln for ln in out['lines']), out['lines'])
        self.units = [unit(3, CAV)]
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '@a', 'x': 10, 'y': 12}})
        self.assertFalse(rep['ok'])
        self.assertIn('group a has no living units', rep['error'])

    def test_order_by_group_is_remembered(self):
        d = self.make()
        self.group(d, name='a', ids='1 2')
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '@a', 'x': 10, 'y': 12}})
        self.assertTrue(rep['ok'], rep.get('error'))
        o = d._group_orders_of(self.g)['a']
        self.assertEqual((o['verb'], o['x'], o['y']), ('move', 10, 12))
        out = self.group(d)
        self.assertTrue(any('last order move to (10,12)' in ln for ln in out['lines']), out['lines'])

    def test_list_shows_makeup_and_centre(self):
        d = self.make([unit(1, x=10, y=20), unit(2, x=12, y=22), unit(3, CAV, x=11, y=21, name='Light Horse')])
        self.group(d, name='a', ids='1 2 3')
        line = self.group(d)['lines'][0]
        self.assertIn('2 Hoplite', line)
        self.assertIn('1 Light Horse', line)
        self.assertIn('around (11,21)', line)

    def test_new_battle_resets_groups(self):
        d = self.make()
        self.group(d, name='a', ids='1 2')
        self.frame = 30                     # the frame went back: a new battle in the same game and run
        self.assertEqual(self.group(d)['groups'], {})


if __name__ == '__main__':
    unittest.main()
