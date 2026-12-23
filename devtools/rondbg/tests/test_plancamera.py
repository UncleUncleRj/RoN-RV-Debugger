"""plancamera.py: what the camera shows while the plan runs, when it keeps still, and that the runner and the
orders it sends leave the person's view to these rules."""
import unittest
from unittest import mock

from _order_fixtures import ME, FakeGame, daemon  # noqa: E402  (sets the path and the tests' own state)
import plancamera  # noqa: E402
from daemon import Daemon  # noqa: E402
from test_plan import house, unit, view  # noqa: E402


def soldier(oid, x, y, hp=100, type='Hoplites', **more):
    return unit(oid, x, y, type=type, idle=False, hp=hp, **more)


def foe(oid, x, y, type='Bowmen'):
    return {'who': 2, 'id': oid, 'type': type, 'x': x, 'y': y, 'military': True}


class PickTest(unittest.TestCase):
    def test_nothing_new_shows_nothing(self):
        last = {}
        calm = view(units=[soldier(1, 10, 10)], buildings=[house(2000)])
        self.assertIsNone(plancamera.pick(calm, last))      # the first look has nothing to compare with
        self.assertIsNone(plancamera.pick(calm, last))

    def test_fight_beats_army_beats_building(self):
        last = {}
        plancamera.pick(view(units=[soldier(1, 10, 10), soldier(2, 80, 80)]), last)
        march = view(units=[soldier(1, 20, 10), soldier(2, 80, 80)], buildings=[house(2000, x=40, y=40)])
        self.assertEqual(plancamera.pick(march, last), (20, 10))                    # the army before the new house
        both = view(units=[soldier(1, 30, 10), soldier(2, 80, 80, hp=60)],
                    buildings=[house(2000, x=40, y=40), house(2001, x=60, y=60)])
        self.assertEqual(plancamera.pick(both, last), (80, 80))                     # the fight before both
        built = view(units=both.units, buildings=both.buildings + [house(2002, x=70, y=20)])
        self.assertEqual(plancamera.pick(built, last), (70, 20))                    # else what was made last

    def test_an_enemy_at_your_men_is_a_fight(self):
        self.assertEqual(plancamera.pick(view(units=[soldier(1, 10, 10)], enemies=[foe(9, 13, 10)]), {}), (10, 10))
        self.assertIsNone(plancamera.pick(view(units=[soldier(1, 10, 10)], enemies=[foe(9, 60, 10)]), {}))

    def test_a_building_under_attack_is_a_fight(self):
        last = {}
        plancamera.pick(view(buildings=[house(2000, x=40, y=40)]), last)
        hit = view(buildings=[dict(house(2000, x=40, y=40), hp=70)])
        self.assertEqual(plancamera.pick(hit, last), (40, 40))

    def test_attrition_is_no_fight(self):
        at = lambda t, x, hp: view(t=t, units=[soldier(1, x, 10, 100), soldier(2, 80, 80, hp)])
        last = {}
        plancamera.pick(at(0, 10, 100), last)
        self.assertEqual(plancamera.pick(at(8, 20, 90), last, worn={2: 6}), (20, 10))    # the march is the news
        self.assertEqual(plancamera.pick(at(40, 30, 80), last, worn={2: 6}), (80, 80))   # an old hit explains nothing

    def test_the_newest_is_what_came_last(self):
        old, new = soldier(1, 10, 10), soldier(7, 60, 60, born=3)
        for later, spot in (('unit', (60, 60)), ('building', (40, 40))):
            last = {}
            plancamera.pick(view(units=[old]), last)
            first = view(t=1, units=[old], buildings=[house(2000, x=40, y=40)]) if later == 'unit' else \
                view(t=1, units=[old, new])
            plancamera.note(first, last)
            both = view(t=2, units=[old, new], buildings=[house(2000, x=40, y=40)])
            self.assertEqual(plancamera.pick(both, last), spot, later)

    def test_a_reused_id_is_a_new_unit(self):
        last = {}
        plancamera.pick(view(units=[soldier(1, 10, 10, born=1), soldier(9, 20, 20, born=2)]), last)
        again = view(t=8, units=[soldier(1, 10, 10, born=5), soldier(9, 20, 20, born=2)])
        self.assertEqual(plancamera.pick(again, last), (10, 10))

    def test_two_fights_stay_with_one(self):
        last = {}
        far = lambda hp1, hp2, hp3=100: view(units=[soldier(1, 10, 10, hp1), soldier(2, 90, 90, hp2),
                                                    soldier(3, 92, 90, hp3)])
        plancamera.pick(far(100, 100), last)
        self.assertEqual(plancamera.pick(far(90, 100), last), (10, 10))
        self.assertEqual(plancamera.pick(far(80, 90, 90), last), (10, 10))          # bigger elsewhere: stays
        self.assertEqual(plancamera.pick(far(80, 80, 80), last), (91, 90))          # this one is over

    def test_never_a_scout(self):
        last = {}
        scout = lambda x, hp: view(units=[soldier(1, x, 10, hp, type='Scout')], enemies=[foe(9, x + 1, 10)])
        self.assertIsNone(plancamera.pick(scout(10, 100), last))
        self.assertIsNone(plancamera.pick(scout(30, 50), last))                     # hurt, moving, seen by a foe
        new = view(units=[soldier(1, 30, 10, type='Scout'), soldier(2, 50, 50, type='Explorer')])
        self.assertIsNone(plancamera.pick(new, last))

    def test_an_upgraded_building_is_not_a_new_one(self):
        last = {}
        plancamera.pick(view(buildings=[dict(house(2000, x=40, y=40), type_index=0x19E, hp=100)]), last)
        grown = view(buildings=[dict(house(2000, x=40, y=40), type_index=0x19F, hp=150)])
        self.assertIsNone(plancamera.pick(grown, last))
        hit = view(buildings=[dict(house(2000, x=40, y=40), type_index=0x1A0, hp=120)])
        self.assertEqual(plancamera.pick(hit, last), (40, 40))              # its health is still followed
        another = view(buildings=[dict(house(2000, x=70, y=20), type_index=0x1A0, hp=100)])
        self.assertEqual(plancamera.pick(another, last), (70, 20))          # the id was given to a new one

    def test_an_enemy_scout_is_no_fight(self):
        self.assertIsNone(plancamera.pick(view(units=[soldier(1, 10, 10)], enemies=[foe(9, 11, 10, 'Scout')]), {}))


class ShowTest(unittest.TestCase):
    """Camera.step over a daemon whose clock and camera are the test's."""

    def setUp(self):
        self.g = FakeGame()
        self.d = daemon(self.g)
        self.addCleanup(lambda: [p.stop() for p in self.d._patches])
        self.now, self.spot, self.moves = 1000.0, (500, 500), []
        self.d._camera_clock = lambda: self.now
        self.d._camera_spot = lambda g: self.spot
        self.d.op_eval = lambda expr, **kw: self.moves.append(expr)
        self.status = {'mp': False, 'playing': True, 'paused': False, 'modal': False}
        self.camera = plancamera.Camera(self.d)
        self.x = 10
        self.view = view()

    def run_for(self, seconds, march=True):
        """A step a second; the army walks on, so there is always something new to show."""
        for _ in range(seconds):
            self.now += 1
            if march:
                self.x += 1
            self.camera.step(view(units=[soldier(1, self.x, 10)]), self.status)

    def test_shows_the_army_about_every_8s(self):
        self.run_for(33)
        self.assertEqual(len(self.moves), 4)
        self.assertEqual(self.moves[0], 'move_camera(19, 10)')

    def test_nothing_new_keeps_still(self):
        self.run_for(20)
        n = len(self.moves)
        self.run_for(30, march=False)
        self.assertEqual(len(self.moves), n + 1)            # the last steps of the march, then nothing

    def test_quiet_20s_after_agent_or_person(self):
        for by in ('agent', 'follow'):
            self.moves.clear()
            self.run_for(9)
            self.moves.clear()
            self.d._camera_touched(by)
            self.run_for(19)
            self.assertEqual(self.moves, [], by)
            self.run_for(10)
            self.assertTrue(self.moves, by)
        self.run_for(20)                        # the camera rests again, then the person scrolls
        self.moves.clear()
        self.spot = (700, 500)
        self.run_for(19)
        self.assertEqual(self.moves, [])
        self.assertEqual(self.d._camera_touch[1], 'person')
        self.run_for(10)
        self.assertTrue(self.moves)

    def test_its_own_pan_is_not_the_person(self):
        self.run_for(9)
        self.assertEqual(len(self.moves), 1)
        for x in (520, 560, 600):               # the pan it asked for
            self.spot = (x, 500)
            self.run_for(1)
        self.run_for(14)
        self.assertEqual(len(self.moves), 3)
        self.assertIsNone(getattr(self.d, '_camera_touch', None))

    def test_the_person_scrolling_against_the_pan_wins(self):
        self.run_for(9)
        for x in range(520, 700, 20):           # still moving long after a pan would have ended
            self.spot = (x, 500)
            self.run_for(1)
        self.assertEqual(self.d._camera_touch[1], 'person')

    def test_not_online(self):
        self.status['mp'] = True
        self.run_for(30)
        self.assertEqual(self.moves, [])

    def test_still_while_paused_a_window_is_open_or_the_person_plays(self):
        for key in ('paused', 'modal'):
            self.status[key] = True
            self.run_for(20)
            self.status[key] = False
            self.assertEqual(self.moves, [], key)
        for stop, go in (({'play_mode': 'lmh'}, {'play_mode': 'wire'}),
                         ({'you_playing': lambda: True}, {'you_playing': lambda: False})):
            self.d.__dict__.update(stop)
            self.run_for(20)
            self.d.__dict__.update(go)
            self.assertEqual(self.moves, [], stop)

    def test_a_camera_that_fails_does_not_raise(self):
        def boom(g):
            raise MemoryError('no')
        self.d._camera_spot = boom
        with mock.patch.object(plancamera, '_log') as log:
            self.run_for(30)
        self.assertEqual((self.moves, log.call_count), ([], 1))     # said once


class TouchTest(unittest.TestCase):
    def setUp(self):
        self.g = FakeGame()
        self.d = daemon(self.g, play='hybrid')            # the mouse and keys are Hybrid's
        self.addCleanup(lambda: [p.stop() for p in self.d._patches])
        self.follows = []

    def test_rule_orders_do_not_follow(self):
        with mock.patch.object(Daemon, '_set_follow', lambda s, who, ids: self.follows.append(ids)):
            self.d.source = 'plan'
            self.assertIsNone(self.d._follow_order(self.g, {'mp': False}, ME, 'move', [1, 2]))
            self.assertFalse(self.d._orders_follow())
            self.assertEqual(self.follows, [])
            self.d.source = 'mcp'
            self.assertIsNotNone(self.d._follow_order(self.g, {'mp': False}, ME, 'move', [1, 2]))
        self.assertEqual(self.follows, [[1, 2]])

    def test_the_agents_camera_and_hands_hold_it_still(self):
        self.d.op_eval = lambda expr, **kw: None
        for op, args in (('camera', {'x': 5, 'y': 5}), ('key', {'key': 'a'}), ('look', {})):
            self.d._camera_touch = None
            self.d._dispatch({'op': op, 'args': dict(args, _source='mcp')})
            self.assertEqual(self.d._camera_touch[1], 'agent', op)
        self.d._camera_touch = None
        self.d._dispatch({'op': 'key', 'args': {'key': 'a', '_source': 'plan'}})
        self.assertIsNone(self.d._camera_touch)


if __name__ == '__main__':
    unittest.main()
