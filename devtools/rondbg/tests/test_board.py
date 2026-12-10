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

    def test_memory_holds_while_paused(self):
        m = board.Memory()                                  # two scans at the same game time (the game paused)
        m.update([tower()], {(FOE, 2010): True}, {}, 60)
        m.update([tower()], {(FOE, 2010): False}, {(101, 98): False}, 60)
        self.assertEqual([x['id'] for x in m.known(60)], [2010])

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

    def test_memory_drops_a_unit_seen_to_die(self):
        m = board.Memory()                                  # seen at (30,30), dead by the next scan, its tile in sight
        m.update([o(FOE, 5, 30, 30)], {(FOE, 5): True}, {}, 0)
        self.assertEqual(m.tiles(), [(30, 30)])
        m.update([], {}, {(30, 30): True}, 3)
        self.assertEqual(m.known(3), [])

    def test_memory_keeps_a_unit_that_walked_out_of_sight(self):
        m = board.Memory()                                  # alive, now out of sight: its last tile is still in sight
        u = o(FOE, 5, 30, 30)
        m.update([u], {(FOE, 5): True}, {}, 0)
        m.update([dict(u, x=40)], {(FOE, 5): False}, {(30, 30): True}, 3)
        self.assertEqual([(x['id'], x['x']) for x in m.known(3)], [(5, 30)])

    def test_memory_keeps_a_unit_that_died_unseen(self):
        m = board.Memory()                                  # gone where the player does not see: still remembered
        m.update([o(FOE, 5, 30, 30)], {(FOE, 5): True}, {}, 0)
        m.update([], {}, {(30, 30): False}, 3)
        self.assertEqual([x['id'] for x in m.known(3)], [5])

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



def force(name, units, order=None, group=True):
    return {'name': name, 'units': units, 'centre': board.centre(units), 'order': order, 'group': group}


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.army = [o(ME, i, 110, 98) for i in range(1, 4)]
        self.fs = [force('attack-blue', self.army, {'verb': 'attack', 'x': 104, 'y': 100})]
        self.objs = self.army + [dict(tower(), seen=True), dict(o(FOE, 2000, 100, 100, name='Small City', reach=10.0,
                                                                  city=True), seen=True)]

    def render(self, **kw):
        args = dict(objs=self.objs, me=ME, enemies={FOE}, forces=self.fs, bounds=(200, 200), t=100.0)
        args.update(kw)
        return board.render(**args)

    def test_whole_map_scales_to_48_columns(self):
        r = self.render()
        self.assertTrue(r['map'])
        self.assertTrue(all(len(row) <= 2 + 48 for row in r['map']), max(len(x) for x in r['map']))
        self.assertIn('1 char = 5x5 tiles', r['lines'][0])

    def test_around_is_one_tile_per_char(self):
        r = self.render(around=(105, 94), radius=12, label='@attack-blue')
        self.assertEqual(len(r['map']), 25)
        self.assertTrue(all(len(row) == 2 + 25 for row in r['map']))
        self.assertTrue(r['lines'][0].startswith('board around @attack-blue (105,94), 1 char = 1 tile'), r['lines'][0])

    def test_cell_priority(self):
        r = self.render(around=(105, 98), radius=12)
        row = r['map'][98 - 86]
        self.assertEqual(row[2 + 110 - 93], '1')             # the force stands inside the reach: its number wins
        self.assertEqual(row[2 + 101 - 93], 'T')
        self.assertEqual(r['map'][100 - 86][2 + 100 - 93], 'X')

    def test_reach_is_shaded(self):
        r = self.render(around=(105, 98), radius=12)
        self.assertEqual(r['map'][98 - 86][2 + 106 - 93], ':')   # 5 tiles from the tower: inside its reach
        self.assertEqual(r['map'][86 - 86][2 + 117 - 93], '.')   # far from both

    def test_unexplored_is_blank_only_with_fog(self):
        r = self.render(around=(105, 98), radius=12, explored=lambda x, y: x < 100)
        self.assertEqual(r['map'][0][2], '.')
        self.assertEqual(r['map'][0][-1], ' ')
        self.assertIn('blank: unexplored', r['lines'][1])
        r = self.render(around=(105, 98), radius=12)
        self.assertNotIn(' ', r['map'][0][2:])

    def test_key_names_distances(self):
        text = '\n'.join(self.render()['key'])
        self.assertIn('T Tower 2:2010 (101,98) reach 10+, 9 tiles from @attack-blue', text)
        self.assertIn('1 @attack-blue: 3 (3 Hoplite) around (110,98), last order attack to (104,100)', text)

    def test_key_marks_engine_knowledge(self):
        objs = self.army + [dict(tower(), seen=False)]
        text = '\n'.join(self.render(objs=objs)['key'])
        self.assertIn('[engine] T Tower 2:2010', text)

    def test_key_marks_memory(self):
        objs = self.army + [dict(tower(), seen=False, last_seen=54.0)]
        text = '\n'.join(self.render(objs=objs)['key'])
        self.assertIn('last seen 0:54', text)
        self.assertNotIn('[engine]', text)

    def test_key_marks_remembered_armies(self):
        foes = [dict(o(FOE, 100 + i, 130, 98), seen=False, last_seen=54.0) for i in range(3)]
        text = '\n'.join(self.render(objs=self.army + foes)['key'])
        self.assertIn('S 3 3 Hoplite around (130,98)', text)
        self.assertIn('last seen 0:54', text)

    def test_key_is_capped_at_25(self):
        objs = self.army + [dict(o(FOE, 2100 + i, 3 * i, 3 * i, name='Tower', reach=8.0), seen=True) for i in range(40)]
        r = self.render(objs=objs)
        self.assertLessEqual(len(r['key']), 25)
        self.assertIn('more', r['key'][-1])

    def test_changes_line(self):
        first = self.render(objs=self.army)
        r = self.render(t=154.0, prev=first['state'])
        self.assertIn('changes since 0:54 ago: spotted Tower 2:2010', r['lines'][-1])
        r2 = self.render(t=160.0, prev=r['state'])
        self.assertIn('changes since 0:06 ago: none', r2['lines'][-1])


class DigestTest(unittest.TestCase):
    def setUp(self):
        self.d = board.Digest()

    def army(self, n=12, x=110, y=98):
        return [o(ME, i, x, y) for i in range(1, n + 1)]

    def lines(self, objs, fs, t, first=False):
        return self.d.lines(objs, ME, {FOE}, fs, t, first=first)

    def test_in_reach_line(self):
        a = self.army()
        out = self.lines(a + [dict(tower(), seen=True)], [force('attack-blue', a)], 0)
        self.assertEqual(len(out), 2)                       # in reach, and the tower found
        self.assertTrue(out[0].startswith('BOARD: @attack-blue (12 units around (110,98)) is inside the reach of '
                                          'Tower 2:2010 (101,98), reach 10'), out[0])

    def test_calm_board_says_nothing(self):
        a = self.army(x=10, y=10)
        self.assertEqual(self.lines(a, [force('attack-blue', a)], 0), [])

    def test_same_situation_once_then_after_60_s(self):
        a = self.army()
        objs, fs = a + [dict(tower(), seen=True)], [force('attack-blue', a)]
        self.assertTrue(any('inside the reach' in x for x in self.lines(objs, fs, 0)))
        self.assertEqual(self.lines(objs, fs, 3), [])
        self.assertTrue(any('inside the reach' in x for x in self.lines(objs, fs, 61)))

    def test_key_change_repeats(self):
        objs12 = self.army(12) + [dict(tower(), seen=True)]
        self.lines(objs12, [force('attack-blue', self.army(12))], 0)
        out = self.lines(self.army(20) + [dict(tower(), seen=True)], [force('attack-blue', self.army(20))], 3)
        self.assertTrue(any('20 units' in x for x in out), out)

    def test_two_loose_clusters_each_said_once(self):
        a = [o(ME, i, 110, 98) for i in range(1, 6)]                     # near the tower at (101,98)
        b = [o(ME, i, 110, 158) for i in range(6, 11)]                   # near the tower at (101,158)
        objs = a + b + [dict(tower(), seen=True), dict(tower(2011, 101, 158), seen=True)]
        fs = [force('other units', a, group=False), force('other units', b, group=False)]
        out = self.lines(objs, fs, 0) + self.lines(objs, fs, 3)     # 4 lines: the cap of 3 holds one back
        self.assertEqual(sum('inside the reach' in x for x in out), 2, out)
        for t in (6, 9, 12):
            self.assertEqual(self.lines(objs, fs, t), [])

    def test_closing_in_only_when_nearer(self):
        a = self.army(x=50, y=50)
        fs = [force('guard', a)]
        foes = lambda x: [dict(o(FOE, 100 + i, x, 50), seen=True) for i in range(8)]
        out = self.lines(a + foes(62), fs, 0)
        self.assertTrue(any(x.startswith('BOARD: 8 enemy soldiers (8 Hoplite) around (62,50), 12 tiles from @guard')
                            for x in out), out)
        self.assertEqual(self.lines(a + foes(63), fs, 3), [])          # farther: nothing
        out = self.lines(a + foes(54), fs, 6)                           # nearer, another band
        self.assertTrue(any('4 tiles from @guard' in x for x in out), out)

    def test_closing_in_on_a_city(self):
        city = dict(o(ME, 2000, 50, 50, name='Small City', city=True), seen=True)
        foes = [dict(o(FOE, 100 + i, 60, 50), seen=True) for i in range(3)]
        out = self.lines([city] + foes, [], 0)
        self.assertTrue(any('10 tiles from your Small City 2000' in x for x in out), out)

    def test_found_once(self):
        a = self.army(x=10, y=10)
        objs = a + [dict(tower(), seen=True)]
        out = self.lines(objs, [force('attack-blue', a)], 0)
        self.assertEqual(out, ['BOARD: found Tower 2:2010 (101,98), reach 10, 127 tiles from @attack-blue'])
        self.assertEqual(self.lines(objs, [force('attack-blue', a)], 61), [])
        hidden = a + [dict(tower(2011, 150, 150), seen=False)]
        self.assertEqual(self.lines(hidden, [force('attack-blue', a)], 62), [])   # Matrix Vision: not seen, no line

    def test_found_summary_first_scan(self):
        objs = [dict(tower(), seen=True), dict(tower(2011, 150, 150), seen=False),
                dict(o(FOE, 2000, 100, 100, name='Small City', reach=10.0, city=True), seen=False)]
        out = self.lines(objs, [], 0, first=True)
        self.assertEqual(out, ['BOARD: enemy defences: 1 city, 2 Towers (board shows where)'])
        objs[1]['seen'] = True                               # first seen after the summary
        out = self.lines(objs, [], 3)
        self.assertEqual(out, ['BOARD: found Tower 2:2011 (150,150), reach 10'])

    def test_ungrouped_after_30_s_only_with_groups(self):
        a, new = self.army(4, 10, 10), [o(ME, 50 + i, 40, 40) for i in range(3)]
        self.assertEqual(self.lines(a + new, [force('other units', a + new, group=False)], 0), [])   # no group yet
        fs = [force('guard', a), force('other units', new, group=False)]
        self.assertEqual(self.lines(a + new, fs, 1), [])
        self.assertEqual(self.lines(a + new, fs, 30), [])
        out = self.lines(a + new, fs, 32)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith('BOARD: 3 soldiers in no group (3 Hoplite around (40,40)): group --ids '
                                          '50 51 52 makes @infantry-N, or group NAME --add --ids ...'), out[0])

    def test_at_most_3_lines(self):
        a = self.army()
        objs = a + [dict(tower(2010 + i, 101, 98 + i), seen=True) for i in range(6)]
        self.assertEqual(len(self.lines(objs, [force('attack-blue', a)], 0)), 3)


class WayTest(unittest.TestCase):
    def test_seg_hits_circle(self):
        self.assertTrue(board.seg_hits_circle((0, 0), (20, 0), (10, 3), 5))
        self.assertFalse(board.seg_hits_circle((0, 0), (20, 0), (10, 6), 5))
        self.assertFalse(board.seg_hits_circle((0, 0), (4, 0), (10, 0), 5))     # ends before the circle
        self.assertTrue(board.seg_hits_circle((0, 0), (7, 0), (10, 0), 5))      # ends inside

    def test_way_warning(self):
        objs = [dict(tower(), seen=True)]
        w = board.way_warning(objs, {FOE}, (130, 98), (90, 98))
        self.assertEqual(w, 'WARNING: the way from (130,98) to (90,98) passes through the reach of Tower 2:2010 '
                            '(101,98), reach 10; board around=90,98 shows the ground')
        self.assertIsNone(board.way_warning(objs, {FOE}, (130, 130), (90, 130)))

    def test_way_warning_skips_the_target(self):
        objs = [dict(tower(), seen=True)]
        self.assertIsNone(board.way_warning(objs, {FOE}, (130, 98), (101, 98), skip_id=(FOE, 2010)))

if __name__ == '__main__':
    unittest.main()
