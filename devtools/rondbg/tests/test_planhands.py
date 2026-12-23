"""planhands.py: the Citizens a goal puts to work, the gathering building it puts up, and the way back."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
from _goal_fixtures import CAMP, FARM, MINE, ORDER, GoalBase, cutters, house, mine, unit, worker  # noqa: E402
from _pack_fixtures import enemy  # noqa: E402

MONEY = {'timber': 500}


class FillTest(GoalBase):
    def gathered(self, *orders, rules=(), kind='ok', **match):
        """{building: ids} of a first tick's gather orders."""
        self.order(*orders, rules=rules)
        match.setdefault('buildings', [mine()])
        return {a['target']: sorted(a['ids']) for a in self.verbs(self.sends(self.match(**match), kind), 'gather')}

    def test_idle_ones_first_then_half_of_the_others(self):
        self.assertEqual(self.gathered(units=[unit(7), *cutters(4)]), {MINE: [1, 2, 7]})

    def test_half_is_rounded_down(self):
        self.assertEqual(self.gathered(units=cutters(3)), {MINE: [1]})
        self.setUp()
        self.assertEqual(self.gathered(units=cutters(1)), {})

    def test_no_more_than_half_however_long_it_takes(self):
        self.order()
        moved = 0
        for t in range(9):
            people = [worker(i, MINE, 'metal') if i <= moved else worker(i, CAMP, 'timber') for i in range(1, 9)]
            sent = self.verbs(self.sends(self.match(t=float(t), units=people, buildings=[mine(room=9)])), 'gather')
            moved += sum(len(a['ids']) for a in sent)
        self.assertEqual(moved, 4)

    def test_no_more_than_there_is_room(self):
        self.assertEqual(self.gathered(units=[*cutters(8), worker(20, MINE, 'metal')], buildings=[mine(room=3)]),
                         {MINE: [1, 2]})

    def test_from_the_resource_there_is_most_of(self):
        people = [*cutters(4), *[worker(i, FARM, 'food') for i in range(11, 15)]]
        farm = house(FARM, 'Farm', room=5)
        got = self.gathered(units=people, buildings=[mine(), farm], treasury={'food': 90, 'timber': 80})
        self.assertEqual(got, {MINE: [11, 12]})

    def test_not_from_a_resource_a_goal_or_another_order_is_short_of(self):
        self.ask.prices['Farm'] = {'timber': 100}
        farm = {'verb': 'build', 'type': 'Farm', 'x': 24, 'y': 26, 'ids': [90]}
        self.assertEqual(self.gathered(ORDER, farm, units=cutters(4)), {})

    def test_builders_fighters_and_those_an_order_holds_stay(self):
        busy = [unit(1, idle=False, job='build', builds=(1, 2050)), unit(2, 'Hoplites'), unit(3), unit(4)]
        self.book.direct({4}, 0)
        self.assertEqual(self.gathered({'verb': 'move', 'ids': [3], 'x': 5, 'y': 5}, ORDER, units=busy), {})

    def test_not_near_an_enemy_soldier(self):
        self.assertEqual(self.gathered(units=cutters(4), enemies=[enemy(18, 22)]), {})

    def test_the_rule_work_does_not_fill_the_same_place(self):
        got = self.gathered(rules=[{'rule': 'work'}], units=[unit(1), unit(2)],
                            buildings=[mine(room=1), house(2011, 'Farm', room=1)])
        self.assertEqual(got, {MINE: [1], 2011: [2]})

    def test_the_rule_work_fills_what_a_goal_seeks_first(self):
        """By its shares it would send the Citizen to the farm; the goal's own order was refused."""
        self.order(rules=[{'rule': 'work'}])
        v = self.match(units=[unit(1)], buildings=[mine(), house(2011, 'Farm', room=1)])
        self.sends(v, 'refused: no')
        got = [(str(o), a['target']) for o, a in self.sends(self.later(v, 5)) if a.get('verb') == 'gather']
        self.assertEqual(got, [('work', MINE)])


class PutUpTest(GoalBase):
    def built(self, *orders, rules=(), kind='ok', t=0.0, **match):
        if not self.book.orders:
            self.order(*orders, rules=rules)
        return [(str(o), a.get('type') or a['target']) for o, a in self.sends(self.match(t=t, **match), kind)
                if a.get('verb') == 'build']

    def test_one_more_with_no_free_place(self):
        self.assertEqual(self.built(units=cutters(4), treasury=MONEY), [('goal work', 'Mine')])
        self.assertEqual(self.built(t=1.0, units=cutters(4), treasury=MONEY), [])       # not shown yet

    def test_one_at_a_time(self):
        people = [unit(1, idle=False, job='build', builds=(1, MINE)), *cutters(4, 2)]
        self.assertEqual(self.built(units=people, treasury=MONEY, buildings=[mine(built=False)]), [])

    def test_a_site_nobody_builds_is_finished_first(self):
        self.assertEqual(self.built(units=cutters(4), treasury=MONEY, buildings=[mine(built=False)]),
                         [('goal work', MINE)])

    def test_none_while_the_income_brings_it_soon(self):
        self.order()
        full = {'units': [*cutters(4), worker(20, MINE, 'metal')], 'buildings': [mine(room=1)], 'treasury': MONEY}
        for t in range(70):
            self.assertEqual(self.built(t=float(t), income={'metal': 210}, **full), [])
        self.assertEqual(self.built(t=71.0, income={'metal': 10}, **full), [('goal work', 'Mine')])

    def test_the_kept_back_price_pays_the_only_way(self):
        """All timber is kept for the order, which would wait for metal for ever."""
        self.ask.prices['Barracks'] = {'metal': 200, 'timber': 100}
        self.assertEqual(self.built(units=cutters(4), treasury={'timber': 100}), [('goal work', 'Mine')])

    def test_but_not_another_orders_nor_with_an_income(self):
        temple = {'verb': 'build', 'type': 'Temple', 'x': 1, 'y': 1, 'ids': [77], 'within': 900}
        self.ask.prices.update(Barracks={'metal': 200}, Temple={'timber': 100, 'oil': 9})
        self.assertEqual(self.built(temple, ORDER, units=[unit(77), *cutters(4)], treasury={'timber': 100}), [])
        self.setUp()
        self.ask.prices['Barracks'] = {'metal': 200, 'timber': 100}
        self.assertEqual(self.built(units=cutters(4), treasury={'timber': 100}, income={'metal': 9}), [])

    def test_not_near_an_enemy_soldier(self):
        self.assertEqual(self.built(units=cutters(4), treasury=MONEY, enemies=[enemy(22, 22)]), [])

    def test_not_what_a_rule_or_an_order_has_sent(self):
        own = {'verb': 'build', 'type': 'Mine', 'x': 28, 'y': 28, 'ids': [77]}
        self.assertEqual(self.built(own, ORDER, units=[unit(77), *cutters(4)], treasury=MONEY), [('1', 'Mine')])
        self.setUp()
        self.order({'verb': 'move', 'ids': [77], 'x': 1, 'y': 1}, rules=[{'rule': 'work', 'share': {'metal': 1}}])
        first = self.built(units=[unit(77), unit(1), *cutters(4, 2)], treasury=MONEY)
        self.assertEqual(first, [('work', 'Mine')])
        self.assertEqual(self.book.change(orders=[ORDER]), [])
        self.assertEqual(self.built(t=1.0, units=[unit(77), *cutters(4, 2)], treasury=MONEY), [])


class BackTest(GoalBase):
    def setUp(self):
        super().setUp()
        self.o, = self.order()
        self.sends(self.match(units=cutters(4), buildings=[mine()]))       # 1 and 2 go to the Mine

    def now(self, *extra, **places):
        """Everyone where the goal put them."""
        return [worker(1, MINE, 'metal'), worker(2, MINE, 'metal'), *cutters(2, 3), *extra]

    def back(self, t=2.0, units=None, kind='ok', **match):
        sent = self.sends(self.match(t=t, units=self.now() if units is None else units, buildings=[mine()], **match),
                          kind)
        return {a['target']: sorted(a['ids']) for o, a in sent if str(o) == 'goal back'}

    def test_when_the_order_is_sent(self):
        self.assertEqual(self.back(1.0), {})
        self.assertEqual(self.back(treasury={'metal': 200}), {})
        self.assertEqual(self.back(3.0), {CAMP: [1, 2]})
        self.assertEqual(self.back(4.0), {})

    def test_when_it_is_dropped_or_fails(self):
        self.book.change(drop=[1])
        self.assertEqual(self.back(), {CAMP: [1, 2]})
        self.setUp()
        self.o.within = 1
        self.assertEqual(self.back(), {CAMP: [1, 2]})

    def test_without_asking_the_game(self):
        self.book.change(drop=[1, 'spy'])
        self.ask.asked = []
        self.back()
        self.assertEqual([a for a in self.ask.asked if a != 'menu'], [])

    def test_after_a_hold(self):
        self.book.change(drop=[1], hold=True)
        self.assertEqual(self.back(), {})
        self.book.change(hold=False)
        self.assertEqual(self.back(3.0), {CAMP: [1, 2]})

    def test_not_one_ordered_directly_since(self):
        self.book.direct({1}, 1)
        self.book.change(drop=[1])
        self.assertEqual(self.back(100.0), {CAMP: [2]})

    def test_not_one_another_order_or_a_rule_took(self):
        self.book.change(orders=[{'verb': 'garrison', 'ids': [1], 'target': 2000}])
        self.back(1.0)
        self.book.change(drop=[1, 2])
        self.assertEqual(self.back(), {CAMP: [2]})
        self.setUp()
        repair = plan.Send('spy', plan.Want({'verb': 'repair', 'ids': [1], 'target': 2000}, {}, 'repair'))
        self.book.answered(repair, {'ok': True, 'data': {'lines': [], 'sent': [1]}}, self.match())
        self.book.change(drop=[1])
        self.assertEqual(self.back(), {CAMP: [2]})

    def test_not_one_that_works_elsewhere_or_is_another_by_now(self):
        """The person moved one by hand; the other died, and a new Citizen has its number."""
        self.book.change(drop=[1])
        people = [worker(1, FARM, 'food'), worker(2, MINE, 'metal', born=77), *cutters(2, 3)]
        self.assertEqual(self.back(units=people), {})

    def test_a_builder_finishes_first(self):
        self.book.change(drop=[1])
        building = [unit(1, idle=False, job='build', builds=(1, MINE)), worker(2, MINE, 'metal'), *cutters(2, 3)]
        self.assertEqual(self.back(units=building), {CAMP: [2]})
        self.assertEqual(self.back(60.0), {CAMP: [1]})

    def test_a_refused_way_back_is_tried_again(self):
        self.book.change(drop=[1])
        self.assertEqual(self.back(kind='refused: no'), {CAMP: [1, 2]})
        self.assertEqual(self.back(3.0), {})
        self.assertEqual(self.back(14.0), {CAMP: [1, 2]})

    def test_with_no_free_place_they_stay(self):
        self.book.change(drop=[1])
        full = [*self.now(), *cutters(3, 10)]
        self.assertEqual(self.back(units=full), {})
        self.assertEqual(self.back(40.0, units=full), {})
        self.assertEqual(self.back(41.0), {})                   # not minutes later

    def test_they_stay_for_another_goal_of_the_same_resource(self):
        self.book.change(orders=[dict(ORDER, x=40)], drop=[1])
        self.assertEqual(self.back(), {})
        self.book.change(drop=[2])
        self.assertEqual(self.back(3.0), {CAMP: [1, 2]})

    def test_a_refused_citizen_was_never_moved(self):
        super().setUp()
        self.order()
        self.sends(self.match(units=cutters(4), buildings=[mine()]), 'refused: no')
        self.book.change(drop=[1])
        self.assertEqual(self.back(units=cutters(4)), {})


if __name__ == '__main__':
    unittest.main()
