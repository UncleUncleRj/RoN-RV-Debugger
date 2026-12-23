"""plangoals.py: when an order that lacks only resources gets a goal, how much it collects, how it ends, and its line
in the report."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
import planreport  # noqa: E402
import planrules  # noqa: E402
import planwatch  # noqa: E402
from _goal_fixtures import ORDER, GoalBase, cutters, house, market, mine, unit  # noqa: E402
from _pack_fixtures import offer  # noqa: E402

FARM = {'verb': 'build', 'type': 'Farm', 'x': 24, 'y': 26, 'ids': [90]}


class WhenTest(GoalBase):
    def goal_at(self, seconds, **match):
        """The first game second with a goal, None when there is none."""
        self.order()
        for t in range(seconds):
            self.sends(self.match(t=float(t), units=cutters(4), buildings=[mine()], **match))
            if self.seen.sought:
                return t
        return None

    def test_no_income_or_a_slow_one_at_once(self):
        self.assertEqual(self.goal_at(2), 0)
        self.setUp()
        self.assertEqual(self.goal_at(2, income={'metal': 190}), 0)         # 200 metal in 63 s

    def test_what_comes_within_a_minute_is_waited_for_a_minute(self):
        self.assertEqual(self.goal_at(100, income={'metal': 210}), 60)      # 57 s, but it does not come

    def test_an_unknown_income_says_nothing(self):
        self.assertEqual(self.goal_at(100, income={}), 60)

    def test_an_order_that_waits_for_more_than_money_has_none(self):
        self.order({'verb': 'move', 'ids': [90], 'x': 1, 'y': 1, 'after': None}, dict(ORDER, after='last'))
        self.sends(self.match(units=cutters(4), buildings=[mine()]))
        self.assertEqual(self.seen.sought, {})

    def test_the_time_on_hold_does_not_count(self):
        self.order()
        v = self.match(units=cutters(4), buildings=[mine()], income={'metal': 210})
        self.sends(v)
        self.book.change(hold=True)
        self.assertEqual(self.sends(self.later(v, 500)), [])
        self.book.change(hold=False)
        self.sends(self.later(v, 501))
        self.assertEqual(self.seen.sought, {})

    def test_without_a_goal_the_game_is_asked_nothing(self):
        self.order()
        self.sends(self.match(units=cutters(4), buildings=[mine(), market()], income={'metal': 210}))
        self.assertEqual([a for a in self.ask.asked if a != 'menu'], [])    # the rules' own question


class HowMuchTest(GoalBase):
    def test_the_price_and_a_tenth_of_what_is_missing(self):
        self.order()
        self.sends(self.match(treasury={'metal': 50}))
        self.assertEqual(self.seen.sought, {'metal': 165})          # 200 and a tenth of 150, less the 50 there
        self.sends(self.match(t=1.0, treasury={'metal': 100}))
        self.assertEqual(self.seen.sought, {'metal': 115})          # the margin stays as it was
        self.assertEqual(self.seen.spoken['metal'], 215)            # and all of it is kept back

    def test_goals_add_up_in_the_order_of_the_list(self):
        self.ask.prices['Farm'] = {'timber': 100, 'metal': 40}
        self.order(ORDER, FARM)
        self.sends(self.match(income={'timber': 0}))
        self.assertEqual(self.seen.sought, {'metal': 220 + 44, 'timber': 110})
        self.assertEqual(list(self.seen.sought), ['metal', 'timber'])

    def test_a_later_order_waits_for_the_earlier_ones_too(self):
        """100 metal a minute bring the second one's 60 in time, but not after the first one's."""
        self.ask.prices.update(Barracks={'metal': 60}, Farm={'metal': 60})
        self.order(ORDER, FARM)
        self.sends(self.match(income={'metal': 100}))
        self.assertEqual(self.seen.sought, {'metal': 66})

    def test_the_order_goes_out_with_its_margin(self):
        order, = self.order()
        self.sends(self.match())
        self.assertEqual(self.sends(self.match(t=1.0, treasury={'metal': 219})), [])
        self.assertEqual(self.seen.sought, {'metal': 1})
        sent = self.sends(self.match(t=2.0, treasury={'metal': 220}))
        self.assertEqual(self.verbs(sent, 'build')[0]['type'], 'Barracks')
        self.assertEqual(order.state, 'under way')
        self.assertEqual(self.seen.spoken['metal'], 200)
        self.sends(self.match(t=3.0))
        self.assertEqual(self.seen.sought, {})

    def test_an_order_without_a_goal_goes_out_at_its_price(self):
        order, = self.order()
        self.sends(self.match(income={'metal': 900}))
        self.sends(self.match(t=1.0, treasury={'metal': 200}))
        self.assertEqual(order.state, 'under way')

    def test_a_resource_it_lacks_only_later_has_no_margin(self):
        self.ask.prices['Barracks'] = {'metal': 200, 'timber': 50}
        self.order()
        self.sends(self.match(treasury={'timber': 50}))
        self.sends(self.match(t=1.0, treasury={'timber': 20}))
        self.assertEqual(self.seen.sought, {'metal': 220, 'timber': 30})

    def test_what_is_spent_meanwhile_has_to_come_again(self):
        order, = self.order()
        for t, metal, lacks in ((0, 0, 220), (1, 150, 70), (2, 50, 170), (3, 219, 1)):
            self.sends(self.match(t=float(t), treasury={'metal': metal}))
            self.assertEqual((self.seen.sought, order.state), ({'metal': lacks}, 'waiting'))

    def test_the_margin_alone_does_not_fail_an_order(self):
        """Its price is there: when nothing brings the margin, or the time is over, it goes out without."""
        self.ask.spots = {}
        for within, last in ((900, 31), (10, 10)):
            with self.subTest(within=within):
                self.book = plan.Book(dict(planrules.all_rules(), spy=self.spy))
                order, = self.order(dict(ORDER, within=within))
                self.sends(self.match(units=cutters(2)))
                for t in range(1, last):
                    self.sends(self.match(t=float(t), units=cutters(2), treasury={'metal': 210}))
                    self.assertEqual(order.state, 'waiting', t)
                self.sends(self.match(t=float(last), units=cutters(2), treasury={'metal': 210}))
                self.assertEqual(order.state, 'under way')


class NoWayTest(GoalBase):
    def fails_at(self, seconds=100, change=None, **match):
        """(second, why) the order failed, None when it did not. change: {second: a call before its tick}."""
        order, = self.order()
        match.setdefault('units', cutters(2))
        for t in range(seconds):
            if t in (change or {}):
                change[t]()
            self.sends(self.match(t=float(t), **match))
            if order.state != 'waiting':
                return t, order.why
        return None

    def no_site(self):
        self.ask.spots = {}

    def test_it_says_what_is_missing(self):
        self.no_site()
        self.assertEqual(self.fails_at(), (30, 'no way to get metal: no Market, no Mine and no site for one'))

    def test_it_wakes_as_any_failure(self):
        self.no_site()
        watch = planwatch.Watch()
        watch.see(self.match(), self.book)
        self.fails_at()
        self.assertIn('no way to get metal', ' '.join(w.text for w in watch.see(self.match(t=30.0), self.book)))

    def test_each_resource_is_named(self):
        self.no_site()
        self.ask.prices['Barracks'] = {'metal': 200, 'knowledge': 50}
        self.assertEqual(self.fails_at()[1], 'no way to get knowledge: no University; '
                                             'no way to get metal: no Market, no Mine and no site for one')

    def test_a_market_that_cannot_be_paid(self):
        self.no_site()
        why = self.fails_at(buildings=[market()], income={'food': 0, 'timber': 0}, caravan_max=0,
                            units=[dict(cutters(1)[0], at=None, gathers=None)])     # no timber comes to be sold
        self.assertEqual(why, (30, 'no way to get metal: no wealth to buy it with, no Mine and no site for one'))

    def test_a_market_that_does_not_trade_it(self):
        self.no_site()
        self.ask.untraded = ('metal',)
        self.assertEqual(self.fails_at(buildings=[market()], treasury={'wealth': 900})[1],
                         'no way to get metal: the Market does not buy metal, no Mine and no site for one')

    def test_a_mine_that_nothing_pays(self):
        self.ask.prices['Mine'] = {'wealth': 60}
        self.assertEqual(self.fails_at()[1], 'no way to get metal: no Market, no Mine and no wealth for one')

    def test_a_building_not_offered(self):
        self.ask.buildable.remove('Mine')
        self.assertEqual(self.fails_at()[1], 'no way to get metal: no Market, no Mine to be had now')

    def test_never_while_something_can_bring_it(self):
        for what, match in {
                'an income': {'income': {'metal': 5}}, 'an unknown income': {'income': {}},
                'a Citizen on the way to a Mine': {'units': cutters(2) + [dict(cutters(1, 9)[0], gathers='metal')]},
                'a Mine': {'buildings': [mine()], 'enemies': [dict(house(1, 'Farm', 18, 20), who=2, military=True)]},
                'a Mine being built': {'buildings': [mine(built=False)]},
                'a Market being built': {'buildings': [market(built=False)]},
                'wealth for the Market': {'buildings': [market()], 'treasury': {'wealth': 60}, 'income': {'wealth': 9}},
                'something to sell': {'buildings': [market()], 'treasury': {'food': 200}},
                'a Merchant on its way': {'units': cutters(2) + [unit(8, 'Merchant', idle=False, job='move')]},
        }.items():
            with self.subTest(what=what):
                self.setUp()
                self.no_site()
                self.assertIsNone(self.fails_at(**match))

    def test_not_while_a_rule_or_an_order_will_bring_it(self):
        for rules, orders in (([{'rule': 'buildings', 'types': ['Market']}], []),
                              ([], [{'verb': 'build', 'type': 'Mine', 'x': 1, 'y': 1, 'ids': [77], 'within': 900}])):
            with self.subTest(rules=rules, orders=orders):
                self.setUp()
                self.no_site()
                self.ask.prices['Mine'] = {'oil': 10}
                self.ask.spots = {}
                self.book.change(rules=rules)
                goal = self.order(*orders, ORDER)[-1]
                for t in range(60):
                    self.sends(self.match(t=float(t), units=[*cutters(2), unit(77)], income={'oil': 1}))
                self.assertEqual(goal.state, 'waiting')

    def test_not_while_research_may_open_the_building(self):
        self.ask.buildable = ['Library']
        self.ask.offers['Library'] = [offer('Written Word')]
        self.book.change(rules=[{'rule': 'research'}])
        self.assertIsNone(self.fails_at(buildings=[house(2020, 'Library')]))

    def test_not_before_the_first_citizens_work(self):
        self.no_site()
        self.assertIsNone(self.fails_at(units=[unit(1), unit(2)]))
        order = self.book.orders[-1]
        for t in range(100, 129):
            self.sends(self.match(t=float(t), units=cutters(2)))
        self.assertEqual(order.state, 'waiting')
        for t in range(129, 132):
            self.sends(self.match(t=float(t), units=cutters(2)))
        self.assertEqual(order.state, 'failed')

    def test_a_way_that_opens_starts_the_time_over(self):
        self.no_site()
        order, = self.order()
        for t in range(56):
            self.sends(self.match(t=float(t), units=cutters(2), income={'metal': 5 if t == 25 else 0}))
        self.assertEqual(order.state, 'waiting')
        self.sends(self.match(t=56.0, units=cutters(2)))
        self.assertEqual(order.state, 'failed')

    def test_time_in_which_the_game_cannot_be_asked_does_not_count(self):
        self.no_site()
        self.ask.untraded = ('metal',)

        def unread(what):
            return lambda: setattr(self.ask, 'unread', what)
        got = self.fails_at(buildings=[market()], change={10: unread(('market',)), 20: unread(())})
        self.assertEqual(got[0], 40)

    def test_time_on_hold_paused_or_unwatched_does_not_count(self):
        for how in ('hold', 'barred', 'resync'):
            with self.subTest(how=how):
                self.setUp()
                self.no_site()
                order, = self.order()
                at = lambda t: self.match(t=float(t), units=cutters(2))      # noqa: E731
                for t in range(20):
                    self.sends(at(t))
                if how == 'hold':
                    self.book.change(hold=True)
                    self.assertEqual(self.sends(at(200)), [])
                    self.book.change(hold=False)
                else:
                    self.assertEqual(self.book.tick(at(200), self.ask, barred=True, gap=how == 'resync'), [])
                    if how == 'resync':
                        self.book.resync(at(200), self.ask)
                self.sends(at(201))
                self.sends(at(209))
                self.assertEqual(order.state, 'waiting')
                for t in range(210, 235):
                    self.sends(at(t))
                self.assertEqual(order.state, 'failed')

    def test_the_orders_own_within_still_ends_it(self):
        order, = self.order(dict(ORDER, within=20))
        for t in range(21):
            self.sends(self.match(t=float(t), units=cutters(2), buildings=[mine()]))
        self.assertEqual((order.state, order.why), ('failed', 'not started in 20 s: short 200 metal'))


class ReportTest(GoalBase):
    def line(self, v, full=False):
        reporter = planreport.Reporter()
        reporter.note(v, self.book)
        text = reporter.full(1, v, self.book, []) if full else reporter.text(1, v, self.book)
        return next((line for line in text.splitlines() if line.startswith('goal: ')), None)

    def test_the_line(self):
        self.order()
        v = self.match(units=cutters(6), buildings=[mine(room=3), market()], treasury={'wealth': 500})
        self.sends(v)
        said = 'goal: 220 metal for Barracks at (36, 20) (order 1), 0 so far | buying at the Market | ' \
               '3 Citizens moved from wood'
        self.assertEqual((self.line(v), self.line(v, True)), (said, said))

    def test_the_time_left_is_from_what_really_came(self):
        """The game says 60 a minute; what came is twice that."""
        self.order()
        for t in range(41):
            v = self.match(t=float(t), treasury={'metal': 2 * t}, income={'metal': 60})
            self.sends(v)
        self.assertEqual(self.line(v), 'goal: 220 metal for Barracks at (36, 20) (order 1), 80 so far, about 1:10')

    def test_the_games_own_figure_until_enough_came(self):
        self.order()
        v = self.match(income={'metal': 60})
        self.sends(v)
        self.assertTrue(self.line(v).endswith('0 so far, about 3:40'), self.line(v))

    def test_a_goal_that_is_over_is_not_told(self):
        self.order()
        v = self.match()
        self.sends(v)
        self.book.change(drop=[1])
        self.assertIsNone(self.line(v))

    def test_the_report_keeps_its_limit(self):
        self.ask.prices['Farm'] = {'timber': 9000, 'metal': 9000}
        self.order(*[dict(FARM, x=i) for i in range(60)])
        v = self.match()
        self.sends(v)
        reporter = planreport.Reporter()
        reporter.note(v, self.book)
        self.assertLessEqual(len(reporter.text(1, v, self.book)), planreport.LIMIT)
        self.assertLessEqual(len(reporter.full(2, v, self.book, [])), planreport.FULL_LIMIT)

    def test_nothing_wakes_the_agent(self):
        self.order()
        watch = planwatch.Watch()
        for t in range(20):
            v = self.match(t=float(t), units=cutters(6), buildings=[mine(), market()], treasury={'wealth': 500})
            self.sends(v)
            self.assertEqual(watch.see(v, self.book), [])
        self.assertEqual(self.book.take_wakes(), [])

    def test_an_idle_citizen_it_sent_is_not_told_as_idle(self):
        self.order()
        v = self.match(units=[unit(1)], buildings=[mine()])
        self.sends(v)
        reporter = planreport.Reporter()
        reporter.note(v, self.book)
        self.assertNotIn('#1 at', reporter.text(1, v, self.book))


class GuardTest(GoalBase):
    def test_a_fault_ends_the_goals_and_nothing_else(self):
        self.order(rules=[{'rule': 'citizens'}])
        self.ask.offers['Small City'] = [offer('Citizen', 'unit')]
        self.ask.market = lambda building: {}['x']
        v = self.match(buildings=[market()], treasury={'food': 500, 'wealth': 500})
        self.assertEqual(len(self.verbs(self.sends(v), 'train')), 1)
        wake, = self.book.take_wakes()
        self.assertIn('collecting for orders switched off: KeyError', wake)
        self.assertEqual(len(self.verbs(self.sends(self.later(v, 1)), 'train')), 1)
        self.assertEqual(self.book.take_wakes(), [])

    def test_a_send_whose_order_was_dropped_meanwhile_stays(self):
        self.order()
        v = self.match(buildings=[market()], treasury={'wealth': 500})
        send, = self.book.tick(v, self.ask)
        self.assertEqual(self.book.ready(send), (send, ''))
        self.book.change(drop=[1])
        self.assertEqual(self.book.ready(send), (None, 'no order needs it any more'))

    def test_its_sends_are_held_with_the_rest(self):
        self.order()
        v = self.match(buildings=[market()], treasury={'wealth': 500})
        send, = self.book.tick(v, self.ask)
        self.book.hold()
        self.assertEqual(self.book.ready(send), (None, 'on hold'))


if __name__ == '__main__':
    unittest.main()
