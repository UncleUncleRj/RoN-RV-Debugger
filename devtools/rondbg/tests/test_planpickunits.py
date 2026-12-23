"""planpickunits.py: which units an order takes by description, in what order, and the words that say so."""
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ordertargets  # noqa: E402
import planpickunits  # noqa: E402
import planwords  # noqa: E402

FARM, CAMP, MINE = 0x1A1, 0x1A2, 0x1A3


def unit(oid, x=10, y=10, type='Citizen', job='idle', **more):
    return dict({'id': oid, 'type': type, 'type_index': 0, 'x': x, 'y': y, 'military': type != 'Citizen',
                 'idle': job == 'idle', 'job': job, 'at': None, 'gathers': None, 'builds': None, 'target': None,
                 'goal': None, 'inside': False}, **more)


def at(oid, building, x=10, y=10, **more):
    """A Citizen gathering at one of the BUILDINGS."""
    res = {2001: 'food', 2002: 'timber', 2003: 'metal'}[building]
    return unit(oid, x, y, job='gather', at=building, gathers=res, **more)


def work(oid, building, kind, city=0, room=5, x=20, y=20):
    return {'id': oid, 'type': building, 'type_index': kind, 'x': x, 'y': y, 'city': city, 'built': True,
            'room': room}


BUILDINGS = [work(2001, 'Farm', FARM, room=10), work(2002, 'Woodcutters Camp', CAMP), work(2003, 'Mine', MINE)]
CITIES = [{'index': 0, 'name': 'Washington', 'tx': 20, 'ty': 20, 'radius': 12},
          {'index': 1, 'name': 'Boston', 'tx': 80, 'ty': 80, 'radius': 12}]


def view(*units, treasury=None):
    return types.SimpleNamespace(t=0.0, me=1, units=list(units), buildings=list(BUILDINGS), cities=list(CITIES),
                                 enemies=[], treasury=treasury or {'food': 100, 'timber': 400, 'metal': 200})


def pick(v, count=None, take=None, near=(20, 20), held=(), short=(), **more):
    return planpickunits.pick(v, near, count, take or {}, set(held), set(short), **more)


class OrderTest(unittest.TestCase):
    def test_nearest_idle_first(self):
        v = view(unit(1, 60, 60), unit(2, 21, 20), at(3, 2002, 20, 20))
        self.assertEqual(pick(v, 1)[0], [2])

    def test_then_any_other_idle(self):
        v = view(at(3, 2002, 20, 20), unit(1, 90, 90), unit(2, 21, 20))
        self.assertEqual(pick(v, 2)[0], [2, 1])

    def test_then_the_most_plentiful_resource(self):
        v = view(at(1, 2001, 20, 20), at(2, 2003, 20, 20), at(3, 2002, 40, 20), at(4, 2002, 30, 20))
        self.assertEqual(pick(v, 2)[0], [4, 3])                             # timber is the most
        self.assertEqual(pick(v, 2, short={'timber'})[0], [2, 1])           # metal next, then the nearest others

    def test_then_other_gatherers(self):
        v = view(at(1, 2001, 25, 20), at(2, 2003, 21, 20), at(3, 2002, 40, 20))
        self.assertEqual(pick(v)[0], [3, 2, 1])

    def test_builders_stay_unless_named(self):
        v = view(unit(1, job='build', builds=(1, 2040)), unit(2, job='repair'), unit(3, job='move', builds=(1, 2040)),
                 unit(4))
        self.assertEqual(pick(v)[0], [4])
        self.assertEqual(pick(v, take={'job': 'build'})[0], [1])
        self.assertEqual(pick(v, take={'job': 'repair'})[0], [2])

    def test_held_and_commanded_units_stay(self):
        v = view(unit(1, 20, 20), unit(2, 30, 20))
        self.assertEqual(pick(v, 1, held={1})[0], [2])

    def test_job_and_city_narrow_it(self):
        v = view(unit(1), at(2, 2002, 20, 20), at(3, 2001, 20, 20), unit(4, 81, 80))
        self.assertEqual(pick(v, take={'job': 'wood'})[0], [2])
        self.assertEqual(pick(v, take={'job': 'timber'})[0], [2])
        self.assertEqual(pick(v, take={'job': 'gather'})[0], [2, 3])
        self.assertEqual(pick(v, take={'city': 'boston'})[0], [4])
        self.assertEqual(pick(v, take={'near': 'Boston'})[0], [4])

    def test_an_unknown_city_is_refused_with_the_names(self):
        with self.assertRaisesRegex(ValueError, 'Paris.*Washington, Boston'):
            pick(view(unit(1)), take={'city': 'Paris'})

    def test_without_a_tile_the_city_given_else_the_lowest_id(self):
        v = view(unit(5, 20, 20), unit(3, 22, 20))
        self.assertEqual(pick(v, 1, near=None)[0], [3])
        self.assertEqual(pick(v, 1, {'near': 'Washington'}, near=None)[0], [5])

    def test_fewer_than_asked(self):
        ids, words = pick(view(unit(12), unit(13)), 3)
        self.assertEqual((ids, words), ([12, 13], 'took #12 13 (idle); 2 of 3'))

    def test_none_waits(self):
        v = view(unit(1, job='build'))
        self.assertEqual(pick(v, 1), ([], ''))
        ids, why = planpickunits.choose(v, {'verb': 'move', 'x': 1, 'y': 1}, {'job': 'wood', 'city': 'Washington'},
                                        set(), set())
        self.assertEqual((ids, why), ([], 'no unit fits (job wood, city Washington)'))

    def test_says_what_it_leaves(self):
        v = view(*[at(i, 2002, 20 + i - 23, 20) for i in (23, 24, 25, 26)], unit(12, 90, 90))
        self.assertEqual(pick(v, 3, {'job': 'wood', 'city': 'Washington'})[1],
                         'took #23 24 25 from wood in Washington (now 1 of 5)')
        self.assertEqual(pick(v, 1)[1], 'took #12 (idle)')
        self.assertEqual(pick(v, 2)[1], 'took #12 (idle), #23 from wood in Washington (now 3 of 5)')

    def test_units_inside_are_left_and_said(self):
        v = view(unit(1, job='inside', inside=True))
        self.assertEqual(pick(v), ([], ''))
        ids, why = planpickunits.choose(v, {'verb': 'move', 'x': 1, 'y': 1}, {'job': 'inside'}, set(), set())
        self.assertEqual(ids, [])
        self.assertIn('1 inside a building', why)
        self.assertEqual(planpickunits.choose(v, {'verb': 'come-out'}, {'job': 'inside'}, set(), set())[0], [1])

    def test_army_take_by_type_and_place(self):
        v = view(unit(50, 81, 80, 'Hoplites'), unit(51, 79, 80, 'Hoplites'), unit(52, 21, 20, 'Hoplites'),
                 unit(60, 80, 80, 'Bowmen'), unit(1, 80, 80))
        args = {'army': True, 'order': 'attack-to', 'x': 60, 'y': 90}
        self.assertEqual(planpickunits.choose(v, args, {'type': 'Hoplite', 'near': 'Boston'}, set(), set())[0],
                         [51, 50])
        self.assertEqual(sorted(planpickunits.choose(v, args, {'near': 'Boston'}, set(), set())[0]), [50, 51, 60])

    def test_a_move_takes_the_military_unless_a_job_or_type_says_else(self):
        v = view(unit(1), unit(50, type='Hoplites'))
        args = {'verb': 'move', 'x': 1, 'y': 1}
        self.assertEqual(planpickunits.choose(v, args, {}, set(), set())[0], [50])
        self.assertEqual(planpickunits.choose(v, args, {'job': 'idle'}, set(), set())[0], [1, 50])
        self.assertEqual(planpickunits.choose(v, args, {'type': 'citizens'}, set(), set())[0], [1])

    def test_a_build_takes_two_idle_else_two_gatherers(self):
        args = {'verb': 'build', 'x': 20, 'y': 20}
        v = view(unit(1, 21, 20), at(2, 2002, 20, 20), at(3, 2002, 20, 21))
        self.assertEqual(planpickunits.choose(v, args, None, set(), set())[0], [1])
        self.assertEqual(planpickunits.choose(v, args, None, {1}, set())[0], [2, 3])
        self.assertEqual(planpickunits.choose(v, args, {'count': 3}, set(), set())[0], [1, 2, 3])

    def test_a_gather_leaves_those_already_there(self):
        v = view(at(1, 2002), unit(2, 30, 30))
        self.assertEqual(planpickunits.choose(v, {'verb': 'gather', 'target': 2002}, {}, set(), set())[0], [2])


class NoCountTest(unittest.TestCase):
    """What a take without count takes."""
    def choose(self, v, args, take=None):
        return planpickunits.choose(v, args, take or {}, set(), set())

    def test_a_gather_takes_what_the_building_has_room_for(self):
        v = view(at(1, 2002), *[unit(i) for i in range(2, 10)])
        self.assertEqual(self.choose(v, {'verb': 'gather', 'target': 2002})[0], [2, 3, 4, 5])
        self.assertEqual(self.choose(v, {'verb': 'gather', 'target': 2002}, {'count': 6})[0], [2, 3, 4, 5, 6, 7])

    def test_a_gather_takes_one_when_the_room_is_not_known(self):
        v = view(unit(1), unit(2))
        v.buildings = [dict(b, room=None) for b in BUILDINGS]
        for args in ({'target': 2002}, {'target': 2099}, {'x': 90, 'y': 90}):
            self.assertEqual(self.choose(v, dict({'verb': 'gather'}, **args))[0], [1], args)

    def test_a_full_building_takes_nobody(self):
        v = view(*[at(i, 2002) for i in range(1, 6)], unit(9))
        self.assertEqual(self.choose(v, {'verb': 'gather', 'target': 2002}), ([], 'no room at Woodcutters Camp #2002'))

    def test_a_repair_takes_one_and_a_move_all(self):
        v = view(unit(1), unit(2), unit(3, type='Hoplites'), unit(4, type='Hoplites'))
        self.assertEqual(self.choose(v, {'verb': 'repair', 'target': 2001})[0], [1])
        self.assertEqual(self.choose(v, {'verb': 'move', 'x': 1, 'y': 1})[0], [3, 4])

    def test_a_gather_at_a_tile_leaves_those_at_the_building_there(self):
        v = view(at(1, 2002, 20, 20), unit(2, 30, 30))
        v.buildings = [work(2002, 'Woodcutters Camp', CAMP, x=40, y=40)]
        self.assertEqual(self.choose(v, {'verb': 'gather', 'x': 41, 'y': 40})[0], [2])


class OneParserTest(unittest.TestCase):
    def test_targets_are_parsed_in_one_place(self):
        self.assertIs(planwords.target_of, ordertargets.target_of)
        self.assertIs(planpickunits.target_of, ordertargets.target_of)
        self.assertEqual(ordertargets.target_of({'target': '2 : 15'}, 1), (2, 15))
        self.assertEqual(ordertargets.target_of({'target': '15'}, None), (None, 15))
        self.assertEqual(ordertargets.target_of({'target': 'x'}, 1), (None, None))


class ReadTakeTest(unittest.TestCase):
    def test_what_is_refused(self):
        bad = [('move', False, {'job': 'fly'}, {}, 'no job'), ('move', False, {'who': 1}, {}, 'unknown'),
               ('move', False, {'count': 0}, {}, 'count'), ('move', False, 'wood', {}, 'object'),
               ('train', False, {}, {}, 'takes no units'), ('disband', False, {}, {}, 'takes no units'),
               ('move', False, {}, {'ids': '1'}, 'not both'), ('move', True, {}, {'type': 'Hop'}, 'type or idle'),
               ('move', False, {'near': {'x': 1, 'y': 2}}, {}, 'city name')]
        for verb, army, take, more, words in bad:
            with self.assertRaisesRegex(ValueError, words):
                planpickunits.read_take(verb, army, take, **more)
        self.assertEqual(planpickunits.read_take('build', False, {'count': '3', 'job': 'Wood'}),
                         {'count': 3, 'job': 'wood'})

    def test_unknown_type(self):
        v = view(unit(50, type='Hoplites'))
        self.assertIsNone(planpickunits.unknown_type(v, 'hoplite', lambda n: None))
        self.assertIsNone(planpickunits.unknown_type(v, 'Archers', lambda n: 7 if n == 'Archer' else None))
        self.assertEqual(planpickunits.unknown_type(v, 'Dragons', lambda n: None),
                         "no unit type 'Dragons': you have Hoplites")


if __name__ == '__main__':
    unittest.main()
