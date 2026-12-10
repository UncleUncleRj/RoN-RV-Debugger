"""board.py: the snapshot and the player's memory, the forces, the map, the digest rules and the way warning
(docs/board.md). Pure functions over hand-made objects."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import board  # noqa: E402

ME, FOE = 1, 2


def o(who, oid, x, y, kind=None, name='Hoplite', military=True, reach=0.0, cat=0, city=False, hp=100):
    kind = kind or ('building' if oid >= 2000 else 'unit')
    return {'who': who, 'id': oid, 'kind': kind, 'type': name, 'cat': cat, 'military': military and kind == 'unit',
            'x': x, 'y': y, 'hp': hp, 'max_hp': 100, 'reach': reach, 'city': city}


def tower(oid=2010, x=101, y=98, who=FOE):
    return o(who, oid, x, y, name='Tower', reach=10.0)


def snap(own=(), others=(), seen=(), memory=None, t=100.0, cities=()):
    memory = memory or board.Memory()
    return board.make_snapshot(ME, t, int(t * 15), (200, 200), list(own), list(others),
                               {(x['who'], x['id']): (x['who'], x['id']) in set(seen) for x in others},
                               memory, {FOE}, set(cities))


class SnapshotTest(unittest.TestCase):
    def test_insight_view_never_holds_the_unseen(self):
        s = snap(own=[o(ME, 1, 50, 50)], others=[tower()])
        self.assertEqual([x['id'] for x in board.view(s, 'insight')], [1])
        eng = board.view(s, 'engine')
        self.assertEqual(sorted(x['id'] for x in eng), [1, 2010])
        self.assertFalse([x for x in eng if x['id'] == 2010][0]['seen'])
        self.assertEqual(board.view(s, 'nonsense'), board.view(s, 'insight'))

    def test_seen_now_is_in_both_views(self):
        s = snap(others=[tower()], seen=[(FOE, 2010)])
        self.assertEqual([x['id'] for x in board.view(s, 'insight')], [2010])
        self.assertTrue(board.view(s, 'insight')[0]['seen'])

    def test_cities_are_marked(self):
        s = snap(own=[o(ME, 2000, 10, 10, name='Small City')], cities=[(ME, 2000)])
        self.assertTrue(board.view(s, 'insight')[0]['city'])


class MemoryTest(unittest.TestCase):
    def test_memory_keeps_buildings_until_seen_gone(self):
        m = board.Memory()
        t = tower()
        m.update([t], {(FOE, 2010): True}, {}, 10)
        m.update([t], {(FOE, 2010): False}, {(101, 98): False}, 20)
        known = m.known(20)
        self.assertEqual([x['id'] for x in known], [2010])
        self.assertEqual(known[0]['last_seen'], 10)
        self.assertFalse(known[0]['seen'])
        self.assertEqual(m.tiles(), [(101, 98)])
        m.update([t], {(FOE, 2010): False}, {(101, 98): True}, 30)          # its ground in sight, the tower not seen
        self.assertEqual(m.known(30), [])

    def test_memory_keeps_the_last_seen_state(self):
        m = board.Memory()
        m.update([tower()], {(FOE, 2010): True}, {}, 10)
        m.update([dict(tower(), hp=5)], {(FOE, 2010): False}, {}, 20)        # hurt since, out of sight
        self.assertEqual(m.known(20)[0]['hp'], 100)

    def test_memory_forgets_units_after_60_s(self):
        m = board.Memory()
        u = o(FOE, 5, 30, 30)
        m.update([u], {(FOE, 5): True}, {}, 0)
        m.update([dict(u, x=90)], {(FOE, 5): False}, {}, 59)
        self.assertEqual([(x['id'], x['x']) for x in m.known(59)], [(5, 30)])  # where it was last seen
        m.update([u], {(FOE, 5): False}, {}, 61)
        self.assertEqual(m.known(61), [])

    def test_never_seen_is_never_known(self):
        m = board.Memory()
        m.update([tower(), o(FOE, 5, 30, 30)], {(FOE, 2010): False, (FOE, 5): False}, {}, 10)
        self.assertEqual(m.known(10), [])
        s = snap(others=[tower()], memory=m, t=10)
        self.assertEqual(board.view(s, 'insight'), [])


class ReachTest(unittest.TestCase):
    def test_reach(self):
        self.assertEqual(board.reach({'range': 10, 'xs': 2, 'ys': 2}), 11.0)
        self.assertEqual(board.reach({'range': 0, 'xs': 2, 'ys': 2}), 0.0)
        self.assertEqual(board.reach(None), 0.0)


class ForcesTest(unittest.TestCase):
    def test_forces_groups_then_clusters(self):
        objs = [o(ME, 1, 10, 10), o(ME, 2, 11, 10), o(ME, 3, 50, 50), o(ME, 4, 52, 51), o(ME, 5, 150, 150),
                o(ME, 6, 50, 52, name='Scout'), o(ME, 7, 51, 50, name='Citizen', military=False),
                o(FOE, 8, 12, 10)]
        fs = board.forces(objs, ME, {'attack-blue': [1, 2, 99]}, {'attack-blue': {'verb': 'move', 'x': 5, 'y': 5}})
        self.assertEqual([(f['name'], sorted(u['id'] for u in f['units'])) for f in fs],
                         [('attack-blue', [1, 2]), ('other units', [3, 4]), ('other units', [5])])
        self.assertEqual(fs[0]['centre'], (10.5, 10.0))
        self.assertEqual(fs[0]['order']['verb'], 'move')
        self.assertTrue(fs[0]['group'])
        self.assertFalse(fs[1]['group'])

    def test_clusters_link_chains(self):
        us = [o(ME, i, 10 + 3 * i, 10) for i in range(4)]                     # 3 tiles apart: one chain
        self.assertEqual(len(board.clusters(us, 4.0)), 1)
        self.assertEqual(len(board.clusters(us, 2.0)), 4)


if __name__ == '__main__':
    unittest.main()
