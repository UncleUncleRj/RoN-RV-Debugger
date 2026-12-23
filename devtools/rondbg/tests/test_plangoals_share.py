"""What the goals of the list and the rules leave each other: what stays reserved, what growth may spend, what is kept
for a building of a goal, and what is no surplus to take from."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _goal_fixtures import CAMP, FARM, MINE, ORDER, GoalBase, cutters, house, market, mine, unit, worker  # noqa: E402
from _pack_fixtures import offer  # noqa: E402
from orderwords import WHY  # noqa: E402

BARRACKS = 2020
TRAIN = {'verb': 'train', 'type': 'Hoplites'}


def collect(**amounts):
    return {'verb': 'collect', 'amounts': amounts}


class ReserveTest(GoalBase):
    """A done `collect` has saved 220 metal and 220 timber for the order after it."""

    def setUp(self):
        super().setUp()
        self.ask.prices.update(Hoplites={'metal': 200}, Temple={'wealth': 100, 'metal': 50}, Tower={'timber': 150})
        self.ask.offers['Barracks'] = [offer('Hoplites', 'unit')]

    def see(self, t, metal=220, timber=220, **more):
        """The sends of a second in which nothing comes in fast."""
        income = {'metal': 10, 'timber': 10, 'wealth': 10}
        return self.sends(self.match(t=float(t), units=[unit(80), unit(81), *cutters(2)], income=income,
                                     buildings=[house(BARRACKS, 'Barracks', 30, 30), market()],
                                     treasury={'metal': metal, 'timber': timber, **more.pop('stock', {})}, **more))

    def test_what_a_direct_order_spent_is_not_there_any_more(self):
        _c, o = self.order(collect(metal=200), dict(TRAIN, after='last'))
        self.see(0, pop=50)                                         # at the population limit
        self.see(1, metal=20, pop=50)
        sent = self.see(2, metal=20)
        self.assertEqual([a for _o, a in sent if a['verb'] == 'train'], [])
        self.assertEqual((o.state, o.why, self.seen.sought), ('waiting', 'short 180 metal', {'metal': 198}))
        self.assertEqual(self.verbs(self.see(3, metal=218), 'train')[0]['type'], 'Hoplites')

    def test_what_is_saved_beside_the_missing_resource_stays(self):
        temple = {'verb': 'build', 'type': 'Temple', 'x': 36, 'y': 22, 'ids': [80], 'after': 1}
        _c, o = self.order(collect(metal=200, timber=200), temple, rules=[{'rule': 'buildings', 'types': ['Tower']}])
        for t in range(3):
            sent = self.see(t)
            self.assertEqual(self.verbs(sent, 'build') + self.verbs(sent, 'use'), [], t)    # no Tower, no lot sold
            self.assertGreaterEqual(self.seen.spoken['metal'], 220)
            self.assertGreaterEqual(self.seen.spoken['timber'], 220)
        self.assertEqual(o.why, 'short 110 wealth')

    def test_what_it_does_not_need_goes_to_the_next_that_waits_for_the_collect(self):
        temple = {'verb': 'build', 'type': 'Temple', 'x': 36, 'y': 22, 'ids': [80], 'after': 1}
        tower = {'verb': 'build', 'type': 'Tower', 'x': 38, 'y': 22, 'ids': [81], 'after': 1}
        self.order(collect(metal=200, timber=200), temple, tower)
        self.assertEqual([a['type'] for a in self.verbs(self.see(0), 'build')], ['Tower'])
        self.assertEqual(self.book.orders[1].state, 'waiting')
        self.see(1, timber=70)
        self.assertGreaterEqual(self.seen.spoken['timber'], 70)
        self.assertEqual(self.verbs(self.see(2, timber=70, stock={'wealth': 110}), 'build')[0]['type'], 'Temple')


class BuildingTest(GoalBase):
    """A goal for metal without a Mine, which costs 80 timber."""

    def setUp(self):
        super().setUp()
        self.ask.prices.update(Mine={'timber': 80}, Farm={'timber': 50}, Temple={'timber': 50}, Tower={'timber': 100})

    def built(self, timber, *orders, rules=(), t=0.0, **more):
        if orders:
            self.order(*orders, rules=rules)
        return [(str(o), a['type']) for o, a in self.sends(self.match(
            t=t, units=[unit(77), unit(78), *cutters(4)], treasury={'timber': timber}, **more)) if a['verb'] == 'build']

    def test_the_rules_leave_it_the_money(self):
        rules = [{'rule': 'work', 'share': {'food': 1}}, {'rule': 'buildings', 'types': ['Temple']}]
        self.assertEqual(self.built(60, ORDER, rules=rules), [])
        self.assertIn(('a Mine, to collect metal', {'timber': 80}), self.book.claims)
        self.assertEqual(self.built(80, t=1.0), [('goal work', 'Mine')])

    def test_nothing_is_kept_without_a_citizen_for_it(self):
        self.order()
        self.sends(self.match(units=[], treasury={'timber': 60}))
        self.assertNotIn('a Mine, to collect metal', [who for who, _cost in self.book.claims])

    def test_what_later_orders_keep_back_pays_it(self):
        self.assertEqual(self.built(90, ORDER, collect(timber=1500)), [('goal work', 'Mine')])
        self.setUp()
        tower = {'verb': 'build', 'type': 'Tower', 'x': 38, 'y': 22, 'ids': [78]}
        self.assertEqual(self.built(90, ORDER, tower, income={'metal': 9}), [('goal work', 'Mine')])

    def test_what_earlier_ones_keep_back_does_not(self):
        tower = {'verb': 'build', 'type': 'Tower', 'x': 38, 'y': 22, 'ids': [78]}
        self.assertEqual(self.built(90, tower, ORDER, income={'metal': 9}), [])

    def test_what_a_rule_saves_pays_it(self):
        self.ask.offers['Library'] = [offer('Written Word', cost={'timber': 100})]
        library = [house(2030, 'Library', 14, 14)]
        self.assertEqual(self.built(60, ORDER, rules=[{'rule': 'research'}], buildings=library), [])
        self.assertEqual(self.built(80, t=1.0, buildings=library), [('goal work', 'Mine')])


class SurplusTest(GoalBase):
    """The goal is for timber, and `research` saves food for the next age."""

    def setUp(self):
        super().setUp()
        self.ask.offers['Library'] = [offer('Classical Age', cost={'food': 400})]
        self.ask.prices['Barracks'] = {'timber': 300}

    def at(self, t, *more, food=300, **match):
        farmers = [worker(i, FARM, 'food') for i in range(30, 36)]
        return self.sends(self.match(t=float(t), units=[*farmers, *cutters(2)], income={'food': 120, 'timber': 40},
                                     treasury=dict({'food': food, 'timber': 50}, **match),
                                     buildings=[house(FARM, 'Farm', 16, 20, room=6), house(2030, 'Library', 14, 14),
                                                *more]))

    def test_its_gatherers_stay(self):
        self.order(rules=[{'rule': 'research'}])
        self.assertEqual([self.at(t) for t in range(3)], [[]] * 3)          # the first second too

    def test_they_go_when_nothing_is_saved(self):
        self.order()
        self.assertEqual([str(o) for o, _a in self.at(0)], ['goal work'])

    def test_they_stay_a_while_after_it_was_bought(self):
        self.order(rules=[{'rule': 'research'}])
        self.at(0)
        self.ask.offers['Library'], self.ask.states = [], {'Classical Age': 'under way'}
        self.assertEqual(self.at(30), [])
        self.assertEqual([str(o) for o, _a in self.at(91)], ['goal work'])

    def dry(self, farmers=6, cut=0, units=(), income=None):
        """Who is sent to the Mine for a goal for metal, while `research` saves food and timber: [ids]."""
        self.ask.prices['Barracks'] = {'metal': 200}
        self.ask.offers['Library'] = [offer('Classical Age', cost={'food': 400, 'timber': 400})]
        people = [*(worker(i, FARM, 'food') for i in range(30, 30 + farmers) if i not in {u['id'] for u in units}),
                  *cutters(cut), *units]
        out = []
        for t in range(3):
            sent = self.sends(self.match(
                t=float(t), units=people, income=dict({'food': 90, 'timber': 90}, **(income or {})),
                treasury={'food': 90, 'timber': 50},
                buildings=[house(FARM, 'Farm', 16, 20, room=6), house(2030, 'Library', 14, 14), mine()]))
            out += [i for o, a in sent if str(o) == 'goal work' for i in a['ids'] if i != 90]
        return out

    def test_two_go_all_the_same_where_nobody_gathers(self):
        self.order(rules=[{'rule': 'research'}])
        self.assertEqual(len(self.dry()), 2)

    def test_the_second_follows_the_first(self):
        """He puts up the Mine first, and gathers there while the other is sent."""
        self.order(rules=[{'rule': 'research'}])
        self.dry()
        first = self.book.goals._hands.moved.pop(next(iter(self.book.goals._hands.moved)))
        self.assertEqual(first.now, 'metal')
        kept, = self.book.goals._hands.moved
        there = worker(kept, MINE, 'metal')
        self.assertEqual(len(set(self.dry(units=[there]))), 1)

    def test_but_never_the_last_two_nor_what_an_order_lacks(self):
        self.order(rules=[{'rule': 'research'}])
        self.assertEqual(len(self.dry(farmers=3, cut=2)), 1)
        self.setUp()
        self.ask.prices['Tower'] = {'food': 900}
        tower = {'verb': 'build', 'type': 'Tower', 'x': 38, 'y': 22, 'ids': [77]}
        self.order(tower, ORDER, rules=[{'rule': 'research'}])
        self.assertEqual(self.dry(units=[unit(77, idle=False, job='move')]), [])

    def test_nor_when_something_brings_it(self):
        for what, match in {'a gatherer': {'units': [worker(50, MINE, 'metal')]}, 'an income': {'income': {'metal': 5}},
                            'an unknown one': {'income': {'metal': None}}}.items():
            with self.subTest(what):
                self.setUp()
                self.order(rules=[{'rule': 'research'}])
                self.assertEqual(self.dry(**match), [])

    def test_nor_is_its_stock_sold(self):
        self.ask.prices['Barracks'] = {'wealth': 300}
        self.ask.offers['Library'] = [offer('Classical Age', cost={'food': 700})]
        self.order(rules=[{'rule': 'research'}])
        self.assertEqual([self.at(t, market(), food=600) for t in range(3)], [[]] * 3)
        self.setUp()
        self.ask.prices['Barracks'] = {'wealth': 300}
        self.order()
        self.assertEqual([a['button'] for _o, a in self.at(0, market(), food=600)], ['sell food'])

    def test_builders_are_not_taken_from_what_is_sought(self):
        """There is most metal, but a goal seeks more."""
        self.ask.prices.update(Barracks={'metal': 900}, Temple={'food': 10})
        self.order(rules=[{'rule': 'buildings', 'types': ['Temple']}])
        people = [worker(i, MINE, 'metal') for i in range(1, 6)] + cutters(3, 10)
        sent = self.sends(self.match(units=people, buildings=[mine()], income={'metal': 100},
                                     treasury={'metal': 400, 'food': 50, 'timber': 20}))
        temple, = self.verbs(sent, 'build')
        self.assertTrue(set(temple['ids']) <= {10, 11, 12}, temple)


class GrowthTest(GoalBase):
    """The rules that give Citizens work spend what a goal still collects, until its last 15 seconds; `towers` does not."""

    def setUp(self):
        super().setUp()
        self.ask.offers['Small City'] = [offer('Citizen', 'unit')]
        self.ask.prices.update(Citizen={'food': 30}, Farm={'timber': 50}, Tower={'food': 20}, Temple={'food': 20},
                               Barracks={'food': 500})

    def grown(self, t, food, income, **more):
        """What the rules had made in a second."""
        more.setdefault('units', [unit(77), *cutters(2)])
        sent = self.sends(self.match(t=float(t), treasury={'food': food, 'timber': 60}, income={'food': income}, **more))
        return [a['type'] for o, a in sent if o in ('citizens', 'work', 'buildings', 'towers') and 'type' in a]

    def start(self, *orders, rules=('citizens',)):
        self.order(*orders, rules=[{'rule': r} for r in rules] + [{'rule': 'towers'}])

    def test_a_building_goes_up_meanwhile(self):
        self.start(collect(food=500), rules=())
        self.book.change(rules=[{'rule': 'buildings', 'types': ['Temple']}])
        self.assertEqual(self.grown(0, 400, 200), ['Temple'])
        self.setUp()
        self.start(collect(food=500), rules=())
        self.book.change(rules=[{'rule': 'buildings', 'types': ['Temple']}])
        self.assertEqual(self.grown(0, 505, 200), [])

    def saving(self, *foods, rules=({'rule': 'buildings', 'types': ['Temple']},), cost=200):
        """What goes up in seconds with this much food, at 120 a minute, while `research` saves up for an age."""
        self.book.change(rules=[{'rule': 'research'}, *rules])
        self.ask.offers['Library'] = [offer('Classical Age', ok=False, why=WHY['pay'], cost={'food': cost})]
        library = [house(2050, 'Library', 26, 26)]
        return [self.grown(t, food, 120, buildings=library) for t, food in enumerate(foods)]

    def test_what_a_technology_saves_up_for_may_be_built_with_until_its_last_seconds(self):
        self.assertEqual(self.saving(20), [['Temple']])                     # 180 food in 90 s
        self.setUp()
        self.assertEqual(self.saving(175, 165, 145, 135), [[], [], [], ['Temple']])         # 12 17 27 32 s

    def test_but_no_tower_is(self):
        self.assertEqual(self.saving(20, 20, rules=({'rule': 'towers'},)), [[], []])

    def test_with_more_than_its_last_seconds_to_go(self):
        for order in (ORDER, collect(food=500)):
            with self.subTest(order['verb']):
                self.setUp()
                self.start(order)
                self.assertEqual(self.grown(0, 100, 200), ['Citizen'])      # 450 food in 135 s; and no Tower
                self.assertEqual(self.grown(1, 510, 200), [])               # 40 food in 12 s
                self.assertEqual(self.book.orders[0].claim['food'], 550 if order['verb'] == 'collect' else 540)

    def test_the_last_stretch_does_not_flicker(self):
        self.start(collect(food=500))
        got = [self.grown(t, food, 200) for t, food in enumerate((480, 510, 480, 460, 440, 480, 510))]
        self.assertEqual(got, [['Citizen'], [], [], [], ['Citizen'], ['Citizen'], []])      # 21 12 21 27 33 21 12 s

    def test_a_deadline_ends_it_early(self):
        """Food comes in at 200 a minute: 430 more take 129 s, and 30 s are kept in hand."""
        for order, at in ((dict(collect(food=500), within=300), 141), (dict(ORDER, within=300), 141), (ORDER, 441)):
            with self.subTest(order=order):
                self.setUp()
                self.ask.prices['Barracks'] = {'food': 550}
                self.start(order)
                stock = 120 if order['verb'] == 'collect' else 159         # with the margin 430 short of it
                self.book.goals._pace.per_min = lambda r, stated: 200.0
                got = [t for t in range(at + 60) if self.grown(t, stock, 200) == ['Citizen']]
                self.assertEqual(got, list(range(at)))

    def due(self, order, *steps):
        """What was made in each of the steps (t, food), at 200 food a minute."""
        self.start(order)
        self.book.goals._pace.per_min = lambda r, stated: 200.0
        return [bool(self.grown(t, food, 200)) for t, food in steps]

    def test_growth_begins_again_with_enough_time_in_hand(self):
        """Seconds in hand: 165, 25, 59, 92, 61, 25."""
        self.assertEqual(self.due(dict(collect(food=500), within=300), (0, 100), (140, 100), (141, 217), (142, 330),
                                  (143, 230), (170, 200)), [True, False, False, True, True, False])

    def test_the_engines_own_limit_counts_only_near_its_end(self):
        """What it lacks takes 297 s."""
        self.ask.prices['Barracks'] = {'food': 1000}
        self.assertEqual(self.due(ORDER, (0, 100), (280, 100), (301, 100)), [True, True, False])
        self.setUp()
        self.ask.prices['Barracks'] = {'food': 1000}
        self.assertEqual(self.due(dict(ORDER, within=320), (0, 100)), [False])

    def test_what_does_not_come_in_makes_no_deadline_near(self):
        """No metal comes at all: to keep the food back would not help."""
        self.start(dict(collect(food=500, metal=100), within=600))
        self.assertEqual(self.grown(0, 100, 200), ['Citizen'])

    def test_the_rule_work_and_the_goal_itself_put_up_places(self):
        """All timber is kept for the collect, and every place is taken."""
        self.start(collect(timber=600), rules=('work',))
        sent = self.sends(self.match(units=[unit(77), *cutters(5)], treasury={'timber': 120}))
        self.assertEqual([(str(o), a['type']) for o, a in sent if a['verb'] == 'build'],
                         [('goal work', "Woodcutter's Camp"), ('work', 'Farm')])

    def test_nothing_is_said_of_the_time_while_the_income_is_not_known(self):
        self.start(collect(food=500))
        sent = self.sends(self.match(units=[unit(77)], treasury={'food': 100}, income={}))
        self.assertEqual(self.verbs(sent, 'train'), [])

    def test_what_a_finished_collect_saved_is_not_spent(self):
        self.ask.prices['Barracks'] = {'food': 500, 'metal': 900}
        self.start(collect(food=300), dict(ORDER, after=1))
        for t in range(3):
            self.assertEqual(self.grown(t, 330, 200), [])
        self.assertEqual(self.grown(3, 370, 200), ['Citizen'])              # what is more than that is
        self.assertGreaterEqual(self.seen.spoken['food'], 330)

    def test_nor_the_price_of_an_order_that_needs_no_goal(self):
        self.start(ORDER)
        self.assertEqual(self.grown(0, 400, 200), [])                       # 100 food in 30 s
        self.assertIsNone(self.seen.sought.get('food'))

    def test_nor_what_is_kept_for_the_goals_building(self):
        self.ask.prices.update(Mine={'food': 80}, Barracks={'metal': 200, 'food': 100})
        self.start(ORDER)
        self.assertEqual(self.grown(0, 70, 200), [])

    def test_the_budget_holds(self):
        self.start(collect(food=500))
        self.book.change(rules=[{'rule': 'budget', 'keep': {'food': 80}}])
        self.assertEqual(self.grown(0, 100, 200), [])
        self.assertEqual(self.grown(1, 111, 200), ['Citizen'])


class MomentTest(GoalBase):
    def setUp(self):
        super().setUp()
        self.ask.prices['Hoplites'] = {'metal': 200}
        self.ask.offers['Barracks'] = [offer('Hoplites', 'unit')]

    def tick(self, t, people, **more):
        """[(owner, ids)] of the Citizens sent, the idle 90 apart."""
        return [(str(o), sorted(set(a['ids']) - {90})) for o, a in self.sends(self.match(
            t=float(t), units=people, buildings=[mine(), house(BARRACKS, 'Barracks', 30, 30)], **more))
            if a['verb'] == 'gather' and a['ids'] != [90]]

    def test_another_reason_for_a_moment_does_not_end_a_goal(self):
        self.order(dict(TRAIN, ids=[BARRACKS]))
        self.assertEqual(self.tick(0, cutters(4)), [('goal work', [1, 2])])
        there = [worker(1, MINE, 'metal'), worker(2, MINE, 'metal'), *cutters(2, 3)]
        for t in (1, 2, 3):
            self.assertEqual(self.tick(t, there, pop=50 if t == 2 else 49), [])
        for t in range(4, 14):
            self.assertNotIn('goal back', [o for o, _ids in self.tick(t, there, pop=50)], t)
        self.assertEqual(self.tick(14, there, pop=50), [('goal back', [1, 2])])

    def test_after_a_fault_the_citizens_go_back(self):
        self.order()
        self.tick(0, cutters(4))
        there = [worker(1, MINE, 'metal'), worker(2, MINE, 'metal'), *cutters(2, 3)]
        find = self.book.goals._see
        self.book.goals._see = None
        self.assertEqual(self.tick(1, there), [])
        self.assertEqual(len(self.book.take_wakes()), 1)
        self.assertEqual(self.tick(2, there), [('goal back', [1, 2])])
        self.assertEqual(self.tick(3, there), [])
        self.book.goals._see = find
        self.assertEqual((self.book.take_wakes(), self.book.goals.pieces()), ([], []))

    def test_a_fault_on_the_way_back_too_ends_it(self):
        self.order()
        self.tick(0, cutters(4))
        self.book.goals._see = self.book.goals._hands.back = None
        for t in (1, 2, 3):
            self.assertEqual(self.tick(t, cutters(4)), [])
        self.assertEqual(len(self.book.take_wakes()), 1)

    def test_what_a_market_makes_brings_only_what_it_sells(self):
        for resource, state in (('knowledge', 'failed'), ('metal', 'waiting')):
            with self.subTest(resource):
                self.setUp()
                self.ask.spots, self.ask.untraded = {}, ('metal',)
                self.ask.prices['Barracks'] = {resource: 200}
                o, = self.order()
                for t in range(40):
                    self.sends(self.match(t=float(t), units=cutters(2), buildings=[market(queued=1)]))
                self.assertEqual(o.state, state)


if __name__ == '__main__':
    unittest.main()
