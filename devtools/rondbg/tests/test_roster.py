"""roster and unitwatch: what each unit does, the groups and their lines, and which unit is which."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  (the tests' own state)
import roster  # noqa: E402
import unitorders as uo  # noqa: E402
import unitwatch  # noqa: E402
from plan import View  # noqa: E402

FARM, CAMP, MINE, UNI, WELL, PLATFORM, TEMPLE, FORT = 0x1A1, 0x1A2, 0x1A3, 0x1A4, 0x1A5, 0x1A6, 0x1B8, 0x1C0
CITIZEN, SCHOLAR, HOPLITES, BOWMEN = 0x32, 0x34, 0x60, 0x70
CITIES = [{'index': 0, 'name': 'Washington', 'tx': 20, 'ty': 40, 'radius': 12},
          {'index': 1, 'name': 'Boston', 'tx': 80, 'ty': 90, 'radius': 12}]


def house(oid, kind, name, x=20, y=40, city=0, room=0, built=True):
    return {'id': oid, 'type': name, 'type_index': kind, 'x': x, 'y': y, 'city': city, 'built': built, 'queued': 0,
            'room': room, 'hurt': False}


def order(index, target=None, point=None, walk=False):
    return {'index': index, 'walk': walk, 'target': target, 'point': point}


def walk_to(x, y):
    return order(uo.MOVE_TO, point=(x * 192, y * 192), walk=True)


def reading(*chain, inside=-1, inside_who=1, on_map=None):
    return {'on_map': inside < 0 if on_map is None else on_map, 'inside': inside, 'inside_who': inside_who,
            'count': len(chain), 'chain': list(chain)}


def man(oid, own, *chain, kind=CITIZEN, name='Citizen', x=20, y=40, military=False, hurt=False, **read):
    u = {'id': oid, 'type': name, 'type_index': kind, 'x': x, 'y': y, 'military': military, 'hurt': hurt}
    u.update(roster.describe(kind, reading(*chain, **read), 1, own))
    return u


def view(units, buildings, t=100.0, cities=CITIES, goods=()):
    return View(t=t, frame=int(t * 15), paused=False, me=1, age='Ancient', age_index=0, treasury={}, per_min={},
                pop=0, pop_cap=0, techs={}, units=units, buildings=buildings, cities=cities, goods=list(goods),
                caravan_max=None, enemies=[], events=[])


def town():
    """The spec's example match: (units, buildings)."""
    buildings = [house(2001 + i, FARM, 'Farm', 10 + 3 * (i % 5), 30 + 3 * (i // 5), room=1) for i in range(9)]
    buildings.append(house(2011, FARM, 'Farm', 24, 55, room=1))       # ten farms in Washington
    buildings += [house(2020, CAMP, "Woodcutter's Camp", room=5), house(2030, MINE, 'Mine', 80, 90, 1, room=5),
                  house(2040, TEMPLE, 'Temple', built=False), house(2050, FORT, 'Fort', 60, 80, 1)]
    own = {b['id']: b for b in buildings}
    farms = [b['id'] for b in buildings if b['type_index'] == FARM and b['id'] != 2011]
    units = [man(12, own, x=24, y=58)]
    units += [man(i, own, order(uo.GATHER, (1, farm))) for i, farm in zip((14, 15, 16, 20, 21, 22), farms)]
    units += [man(i, own, order(uo.GATHER, (1, 2020))) for i in (23, 24, 25, 26)]
    units += [man(i, own, order(uo.BUILD_AT, (1, 2040))) for i in (30, 31)]
    units += [man(i, own, order(uo.GATHER, (1, 2030)), x=80, y=90) for i in (33, 34, 35, 36, 37)]
    units += [man(i, own, order(uo.MOVE_TO, point=(60 * 192, 90 * 192)), kind=HOPLITES, name='Hoplites', x=78, y=86,
                  military=True, hurt=i < 52) for i in range(50, 58)]
    units += [man(i, own, kind=BOWMEN, name='Bowmen', x=60, y=80, military=True, inside=2050)
              for i in range(60, 64)]
    return units, buildings


EXAMPLE = [
    'Citizens 18: 15 gathering, 2 building, 1 idle',
    'Washington: Farms 6 of 10 (#14 15 16 20 21 22) | Wood 4 of 5 (#23 24 25 26) | building Temple #2040 (#30 31)',
    'Boston: Mine 5 of 5 (#33 34 35 36 37)',
    'idle Citizens 1: #12 at (24, 58), nearest free work: Farm #2011 in Washington',
    'army 12: 8 Hoplites near Boston, 2 hurt, moving to (60, 90) (#50 51 52 53 54 55 56 57) | '
    '4 Bowmen inside Fort #2050 (#60 61 62 63)']


class JobTest(unittest.TestCase):
    def test_job_of_each_order(self):
        want = {uo.NONE: 'other', uo.MOVE_TO: 'move', uo.ATTACK_TO: 'attack', uo.EXPLORE_TO: 'move',
                uo.FLEE_TO: 'move', uo.PATROL: 'guard', uo.BUILD_AT: 'build', uo.GATHER: 'gather',
                uo.BOARD_SHIP: 'move', uo.AWAIT_BOARD: 'other', uo.ATTACK: 'attack', uo.FOLLOW: 'move',
                uo.GUARD: 'guard', uo.REPAIR: 'repair', uo.CAST_SPELL: 'other', uo.TRADE_ROUTE: 'other',
                uo.STRAFE: 'attack', uo.AIR_PATROL: 'guard', uo.CHANGE_FORM: 'other', uo.GROUP_MOVE: 'move',
                uo.GROUP_ATTACK: 'attack', uo.GROUP_ATTACK_TO: 'attack', uo.GROUP_PATROL: 'guard',
                uo.ATTACK_GROUND: 'attack', uo.AIR_ATTACK_GROUND: 'attack', uo.SPECIAL_ANIM: 'other',
                uo.GARRISON: 'move', uo.THINK: 'other'}
        self.assertEqual(sorted(want), list(range(28)))
        for index, job in want.items():
            got = roster.describe(CITIZEN, reading(order(index)), 1, {})
            self.assertEqual((got['job'], got['idle']), (job, False), index)

    def test_an_order_of_no_known_class_is_other_and_no_order_idle(self):
        self.assertEqual(roster.describe(CITIZEN, reading(dict(uo.UNKNOWN)), 1, {})['job'], 'other')
        got = roster.describe(CITIZEN, reading(), 1, {})
        self.assertEqual((got['job'], got['idle'], got['at'], got['goal']), ('idle', True, None, None))

    def test_gatherer_has_building_city_and_resource(self):
        own = {2020: house(2020, CAMP, "Woodcutter's Camp", city=1, room=5)}
        u = man(5, own, order(uo.GATHER, (1, 2020)))
        self.assertEqual((u['job'], u['at'], u['target'], u['gathers']), ('gather', 2020, (1, 2020), 'timber'))
        self.assertEqual(roster.groups(view([u], list(own.values())))[0]['city'], 'Boston')

    def test_walking_to_a_farm_counts_there(self):
        own = {2001: house(2001, FARM, 'Farm', room=1)}
        u = man(5, own, walk_to(11, 12), order(uo.GATHER, (1, 2001)))
        self.assertEqual((u['job'], u['at'], u['goal'], u['gathers']), ('gather', 2001, (11, 12), 'food'))
        self.assertEqual(roster.lines(view([u], list(own.values())))[1], 'Washington: Farms 1 of 1 (#5)')
        self.assertEqual(man(6, own, walk_to(11, 12), order(uo.BUILD_AT, (1, 2001)))['job'], 'build')

    def test_a_move_somebody_gave_stands_before_the_queued_work(self):
        own = {2001: house(2001, FARM, 'Farm', room=1)}
        u = man(5, own, order(uo.MOVE_TO, point=(192, 192)), order(uo.GATHER, (1, 2001)))
        self.assertEqual((u['job'], u['at'], u['goal']), ('move', None, (1, 1)))

    def test_inside_a_building(self):
        own = {2050: house(2050, FORT, 'Fort'), 2060: house(2060, UNI, 'University', room=7),
               2070: house(2070, PLATFORM, 'Oil Platform', room=3)}
        u = man(5, own, inside=2050)
        self.assertEqual((u['job'], u['at'], u['inside'], u['idle']), ('inside', 2050, True, False))
        scholar = man(6, own, kind=SCHOLAR, name='Scholar', inside=2060)
        self.assertEqual((scholar['job'], scholar['at'], scholar['gathers']), ('gather', 2060, 'knowledge'))
        oil = man(7, own, inside=2070)
        self.assertEqual((oil['job'], oil['gathers']), ('gather', 'oil'))
        dug = man(7, own, order(uo.GATHER, (1, 2070)), inside=2070)
        self.assertEqual((dug['job'], dug['at'], dug['gathers']), ('gather', 2070, oil['gathers']))
        hid = man(7, own, order(uo.GATHER, (1, 2070)), inside=2050)     # the alarm: its work waits behind it
        self.assertEqual((hid['job'], hid['at'], hid['gathers']), ('inside', 2050, None))
        ally = man(8, own, inside=2050, inside_who=3)
        self.assertEqual((ally['job'], ally['at']), ('inside', None))
        boat = man(9, own, inside=40)
        self.assertEqual((boat['job'], boat['at'], boat['target']), ('inside', None, (1, 40)))
        lost = man(10, own, inside=2050, inside_who=0)                 # its chain did not lead to a container
        self.assertEqual((lost['job'], lost['at'], lost['inside'], lost['target']), ('inside', None, True, None))
        got = roster.lines(view([u, scholar], list(own.values())))
        self.assertIn('Washington: University 1 of 7 (#6) | 1 inside Fort #2050 (#5)', got)

    def test_what_a_unit_builds_stands_whatever_it_does_now(self):
        u = man(5, {}, order(uo.ATTACK, (2, 7)), order(uo.REPAIR, (1, 2001)))
        self.assertEqual((u['job'], u['builds']), ('attack', (1, 2001)))


class LinesTest(unittest.TestCase):
    def setUp(self):
        self.units, self.buildings = town()
        self.view = view(self.units, self.buildings)

    def test_the_spec_example(self):
        self.assertEqual(roster.lines(self.view), EXAMPLE)

    def test_counts_without_ids_in_the_report(self):
        got = roster.lines(self.view, ids=False)
        self.assertEqual(got[1], 'Washington: Farms 6 of 10 | Wood 4 of 5 | building Temple #2040 (2)')
        self.assertEqual(got[2], 'Boston: Mine 5 of 5')
        self.assertEqual(got[3], EXAMPLE[3])
        self.assertEqual(got[4], 'army 12: 8 Hoplites near Boston, 2 hurt, moving to (60, 90) | '
                                 '4 Bowmen inside Fort #2050')
        self.assertEqual(got[0], EXAMPLE[0])
        standing = [man(i, {}, kind=HOPLITES, name='Hoplites', military=True) for i in range(1, 31)]
        head, pieces = roster.parts(view(standing, []), ids=False, most=20)[0]
        self.assertEqual(head, 'idle military 30: ')
        self.assertTrue(pieces[0][1])
        self.assertTrue(pieces[0][0].startswith('30 Hoplites near Washington (#1 2 3 '))
        self.assertTrue(pieces[0][0].endswith(' 20 ...)'), pieces[0][0])

    def test_the_sheltering_are_counted_and_their_ids_shown(self):
        own = {2000: house(2000, FORT, 'City')}
        units = [man(i, own, inside=2000) for i in range(1, 9)]
        units += [man(i, own, kind=BOWMEN, name='Bowmen', military=True, inside=2000) for i in (20, 21)]
        v = view(units, list(own.values()))
        self.assertEqual(roster.lines(v)[1:], ['Washington: 8 inside City #2000 (#1 2 3 4 5 6 7 8)',
                                               'army 2: 2 Bowmen inside City #2000 (#20 21)'])
        self.assertEqual(roster.lines(v, ids=False)[1:], ['Washington: 8 inside City #2000',
                                                          'army 2: 2 Bowmen inside City #2000'])

    def test_a_line_each_is_capped_and_says_what_it_left_out(self):
        got = roster.lines(self.view, job='gather', most=4)
        self.assertEqual([g.split()[0] for g in got[:4]], ['#14', '#15', '#16', '#20'])
        self.assertEqual(got[4:], ['... 11 more units (max raises the limit)'])
        self.assertEqual(len(roster.lines(self.view, city='Boston', most=40)), 17)
        self.assertEqual(roster.lines(self.view, most=1), EXAMPLE)           # the groups are not cut

    def test_nearest_free_work(self):
        def said(x, y, buildings, units=()):
            idle = man(1, {}, x=x, y=y)
            return roster.lines(view([idle] + list(units), buildings))[-1]
        near_other = house(2001, FARM, 'Farm', 36, 40, 1, room=1)         # nearer, but the other city's
        own_far = house(2002, FARM, 'Farm', 11, 40, 0, room=1)
        self.assertIn('Farm #2002 in Washington', said(29, 40, [near_other, own_far]))
        busy = man(2, {2002: own_far}, order(uo.GATHER, (1, 2002)))
        got = roster.lines(view([man(1, {}, x=29, y=40), busy], [near_other, own_far]))
        self.assertEqual(got[-1], 'idle Citizens 1: #1 at (29, 40), nearest free work: Farm #2001 in Boston')
        for none in ([], [house(2003, UNI, 'University', room=7)], [house(2004, FARM, 'Farm', room=1, built=False)],
                     [house(2005, FARM, 'Farm', room=0)]):
            self.assertTrue(said(20, 40, none).endswith('(20, 40), no free work'), none)

    def test_one_line_each_for_a_city(self):
        for u in self.units:
            u['since'] = 60.0
        got = roster.lines(self.view, city='boston')
        self.assertEqual(len(got), 5 + 8 + 4)
        self.assertEqual(got[0], '#33 Citizen at (80, 90) near Boston: gathering metal at Mine #2030, for 40 s')
        self.assertEqual(got[5], '#50 Hoplites at (78, 86) near Boston: moving to (60, 90), for 40 s, hurt')
        self.assertEqual(got[-1], '#63 Bowmen at (60, 80) near Boston: inside Fort #2050, for 40 s')
        self.assertEqual([g.split()[0] for g in roster.lines(self.view, job='wood')], ['#23', '#24', '#25', '#26'])
        self.assertEqual(len(roster.lines(self.view, job='gather')), 15)
        self.assertEqual(len(roster.lines(self.view, job='gather', city='Washington')), 10)
        self.assertEqual(roster.lines(self.view, id=12), [
            '#12 Citizen at (24, 58) near Washington: standing, nearest free work: Farm #2011 in Washington, for 40 s'])
        self.assertEqual(roster.lines(self.view, job='attack'), ['no units'])
        for bad in ({'city': 'Paris'}, {'job': 'fishing'}, {'id': 999}):
            with self.assertRaises(ValueError):
                roster.lines(self.view, **bad)

    def test_army_by_place_and_task(self):
        own = {2000: house(2000, FORT, 'Fort')}

        def hop(i, x, y, *chain, **more):
            return man(i, own, *chain, kind=HOPLITES, name='Hoplites', military=True, x=x, y=y, **more)

        def to(x, y):
            return order(uo.MOVE_TO, point=(x * 192, y * 192))
        units = [hop(1, 20, 40), hop(2, 22, 42), hop(3, 80, 90), hop(4, 20, 40, to(60, 60)),
                 hop(5, 21, 40, to(62, 61)), hop(6, 20, 40, to(30, 30)), hop(7, 20, 40, order(uo.ATTACK, (2, 9))),
                 hop(8, 20, 40, order(uo.GARRISON, (1, 2000))), hop(9, 20, 40, order(uo.ATTACK_TO, point=(0, 0)))]
        v = view(units, list(own.values()))
        v.enemies = [{'who': 2, 'id': 9, 'type': 'Barracks'}]
        got = roster.lines(v, ids=False)
        self.assertEqual(got[0], 'idle military 3: 2 Hoplites near Washington (#1 2) | 1 Hoplites near Boston (#3)')
        self.assertEqual(got[1].split(' | '), [
            'army 9: 2 Hoplites near Washington, moving to (60, 60)', '1 Hoplites near Washington, moving to (30, 30)',
            '1 Hoplites near Washington, attacking Barracks #9', '1 Hoplites near Washington, moving into Fort #2000',
            '1 Hoplites near Washington, attacking toward (0, 0)'])

    def test_others_and_a_nomad(self):
        units = [man(1, {}, order(uo.TRADE_ROUTE), kind=0x3A, name='Caravan'),
                 man(2, {}, kind=0x3B, name='Merchant'),
                 man(3, {}, order(uo.MOVE_TO, point=(192, 192)))]
        self.assertEqual(roster.lines(view(units, [], cities=[])), [
            'Citizens 1: 1 moving', 'no city: moving to (1, 1) (#3)', 'idle Merchants 1: #2 at (20, 40)',
            'others 1: 1 Caravan, busy otherwise (#1)'])


SPICE = {'type': 'Spice', 'type_index': 20, 'x': 60.0, 'y': 61.0}
COTTON = {'type': 'Cotton', 'type_index': 21, 'x': 70.0, 'y': 20.0}


class IdleTest(unittest.TestCase):
    """Every idle unit is told in the line of its class."""

    def lines(self, units, goods=(), **kw):
        return roster.lines(view(units, [], goods=goods), **kw)

    def soldier(self, oid, name='Hoplites', *chain, cat=None, **more):
        return dict(man(oid, {}, *chain, name=name, kind=HOPLITES, military=True, **more), cat=cat)

    def test_a_line_for_each_class_in_order(self):
        units = [man(6, {}, kind=SCHOLAR, name='Scholar', x=10, y=10),
                 self.soldier(60, 'Biplane', cat=8), self.soldier(50, 'Trireme', cat=6), self.soldier(51, 'Trireme', cat=7),
                 self.soldier(31, cat=0), self.soldier(32, cat=0, hurt=True), self.soldier(40, 'Bowmen'),
                 self.soldier(9, 'Scout', cat=0, x=40, y=52),
                 self.soldier(1, 'Armed Merchant', cat=4, x=18, y=21), self.soldier(2, 'Armed Merchant', x=18, y=22),
                 man(12, {}, x=24, y=58)]
        self.assertEqual(self.lines(units), [
            'Citizens 1: 1 idle',
            'idle Citizens 1: #12 at (24, 58), no free work',
            'idle Merchants 2: #1 at (18, 21) | #2 at (18, 22)',
            'idle Scouts 1: #9 at (40, 52)',
            'idle military 3: 2 Hoplites near Washington, 1 hurt (#31 32) | 1 Bowmen near Washington (#40)',
            'idle ships 2: 2 Triremes near Washington (#50 51)',
            'idle aircraft 1: 1 Biplane near Washington (#60)',
            'idle others 1: Scholar #6 at (10, 10)',
            'army 9: all idle'])
        self.assertEqual(self.lines(units, job='idle'), self.lines(units)[1:-1])

    def test_an_unknown_category_is_military_or_others(self):
        self.assertEqual(self.lines([self.soldier(50, 'Trireme', cat=-1), man(3, {}, name='Caravan', kind=0x3A)]), [
            'idle military 1: 1 Trireme near Washington (#50)', 'idle others 1: Caravan #3 at (20, 40)', 'army 1: all idle'])

    def test_types_are_named_where_a_class_has_more_than_one(self):
        units = [self.soldier(1, 'Armed Merchant'), man(2, {}, name='Merchant', kind=0x3D)]
        self.assertEqual(self.lines(units)[0], 'idle Merchants 2: Armed Merchant #1 at (20, 40) | Merchant #2 at (20, 40)')

    def test_a_set_up_merchant_is_at_work(self):
        units = [self.soldier(1, 'Armed Merchant', x=61, y=62), self.soldier(2, 'Armed Merchant')]
        self.assertEqual(self.lines(units, [SPICE, COTTON]), [
            'idle Merchants 1: #2 at (20, 40); free: Cotton (70, 20)',
            'army 2: 1 Armed Merchant near Boston, on Spice (#1)'])
        self.assertEqual(self.lines(units[:1], [SPICE], ids=False), ['army 1: 1 Armed Merchant near Boston, on Spice'])
        self.assertEqual(self.lines(units[:1], [SPICE], job='idle'), ['no units'])
        self.assertEqual(self.lines(units, [SPICE], city='Boston', job='idle'), ['no units'])
        self.assertEqual(self.lines([man(3, {}, x=60, y=61)], [SPICE])[1][:15], 'idle Citizens 1')    # no Merchant

    def test_the_free_resources_are_those_nobody_stands_at_or_walks_to(self):
        idle = self.soldier(2, 'Armed Merchant')
        walks = self.soldier(1, 'Armed Merchant', order(uo.MOVE_TO, point=(60 * 192, 60 * 192)))
        self.assertEqual(self.lines([idle], [SPICE, COTTON])[0],
                         'idle Merchants 1: #2 at (20, 40); free: Spice (60, 61), Cotton (70, 20)')
        self.assertEqual(self.lines([idle, walks], [SPICE])[0], 'idle Merchants 1: #2 at (20, 40)')

    def test_who_is_not_idle(self):
        units = [dict(man(1, {}), group='builders-washington'), man(2, {}, inside=2050),
                 self.soldier(3, 'Hoplites', order(uo.GUARD))]
        self.assertFalse([line for line in self.lines(units) if line.startswith('idle')])

    def test_the_army_line_leaves_out_its_idle(self):
        units = [self.soldier(1), self.soldier(2, 'Hoplites', order(uo.GUARD))]
        self.assertEqual(self.lines(units), ['idle military 1: 1 Hoplites near Washington (#1)',
                                             'army 2: 1 Hoplites near Washington, guarding (#2)'])


class WatchTest(unittest.TestCase):
    LINE = {0x61: 0x60, 0x62: 0x61}                     # the type before each in its line

    def setUp(self):
        self.watch = unitwatch.Watch()

    def read(self, t, *units, died=()):
        got = [{'id': i, 'type_index': kind, 'job': job, 'at': None, 'target': None, 'goal': None}
               for i, kind, job in units]
        self.watch.stamp(got, t, int(t * 15), self.LINE.get, died)
        return {u['id']: (u['born'], u['since']) for u in got}

    def test_since_is_counted_from_the_reading_that_found_the_change(self):
        a = self.read(10, (1, 0x60, 'idle'))[1]
        self.assertEqual(self.read(12, (1, 0x60, 'idle'))[1], a)
        self.assertEqual(self.read(14, (1, 0x60, 'move'))[1], (a[0], 14))
        self.assertEqual(self.read(20, (1, 0x60, 'move'))[1], (a[0], 14))

    def test_reused_id_is_a_new_unit(self):
        first = self.read(10, (1, 0x60, 'idle'), (2, 0x60, 'idle'))
        self.assertNotEqual(first[1][0], first[2][0])
        self.assertEqual(self.read(11, (1, 0x62, 'idle'))[1][0], first[1][0])       # upgraded, a step skipped
        changed = self.read(12, (1, 0x32, 'idle'))[1][0]
        self.assertNotEqual(changed, first[1][0])                                   # no upgrade leads there
        self.read(13)                                                               # gone
        back = self.read(14, (1, 0x32, 'idle'))[1][0]
        self.assertNotEqual(back, changed)
        died = self.read(16, (1, 0x32, 'idle'), died=[(1, 15 * 15)])[1][0]          # died between two readings
        self.assertNotEqual(died, back)
        self.assertEqual(self.read(17, (1, 0x32, 'idle'), died=[(1, 15 * 15)])[1][0], died)

    def test_a_chased_target_keeps_its_since(self):
        def read(t, target, goal):
            got = [{'id': 1, 'type_index': 0x60, 'job': 'attack', 'at': None, 'target': target, 'goal': goal}]
            self.watch.stamp(got, t, int(t * 15), self.LINE.get)
            return got[0]['since']
        self.assertEqual([read(10, (2, 9), (5, 5)), read(12, (2, 9), (6, 7))], [10, 10])
        self.assertEqual(read(14, (2, 8), (6, 7)), 14)                        # another target
        self.assertEqual([read(16, None, (9, 9)), read(18, None, (30, 30))], [16, 18])

    def test_an_older_reading_changes_nothing(self):
        new = self.read(20, (1, 0x60, 'idle'), (2, 0x60, 'move'))
        old = self.read(19, (1, 0x32, 'attack'), (3, 0x60, 'idle'))
        self.assertEqual(old[1], new[1])
        now = self.read(21, (1, 0x60, 'idle'), (2, 0x60, 'move'), (3, 0x60, 'idle'))
        self.assertEqual((now[1], now[2], now[3]), (new[1], new[2], old[3]))


if __name__ == '__main__':
    unittest.main()
