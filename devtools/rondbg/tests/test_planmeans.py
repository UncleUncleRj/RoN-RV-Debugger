"""planmeans.py: what a goal does to get its resources, the Citizens apart: the Market, Caravans and Scholars,
technologies; and that no rule or order does the same twice."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _goal_fixtures import MARKET, ORDER, GoalBase, cutters, house, market, unit  # noqa: E402
from _pack_fixtures import TECHS, offer  # noqa: E402

TECHS.update({'Crop Rotation': (710, None, 0), 'Carpentry': (711, None, 0), 'Metal Casting': (712, None, 0)})
TRADE = {'rule': 'trade', 'sell_above': {'timber': 100, 'metal': 0}, 'buy_below': {'food': 100}}


class MarketTest(GoalBase):
    def trades(self, *orders, rules=(), seconds=1, t=0, buildings=None, **match):
        """[(second, owner, button)]"""
        if not self.book.orders:
            self.order(*orders, rules=rules)
        buildings = [market()] if buildings is None else buildings
        out = []
        for t in range(t, t + seconds):
            sends = self.sends(self.match(t=float(t), buildings=buildings, **match))
            out += [(t, str(owner), args['button']) for owner, args in sends if args.get('verb') == 'use']
        return out

    def test_buys_one_lot_in_ten_seconds(self):
        self.assertEqual([(t, b) for t, _o, b in self.trades(treasury={'wealth': 900}, seconds=21)],
                         [(0, 'buy metal'), (10, 'buy metal'), (20, 'buy metal')])

    def test_only_with_wealth_nobody_has_spoken_for(self):
        self.ask.prices['Temple'] = {'wealth': 400}
        for what, orders, rules, kept in (
                ('an order', [{'verb': 'build', 'type': 'Temple', 'x': 1, 'y': 1, 'ids': [77]}], [], ()),
                ('the budget', [], [{'rule': 'budget', 'keep': {'wealth': 400}}], ()),
                ('a rule', [], [], [('Science (rule research)', {'wealth': 400})])):
            with self.subTest(what=what):
                self.setUp()
                self.ask.prices['Temple'] = {'wealth': 500}
                self.order(*orders, ORDER, rules=rules)
                self.book._kept_claims['research'] = list(kept)
                self.assertEqual(self.trades(treasury={'wealth': 490}, units=[unit(77)]), [])
                self.assertEqual(len(self.trades(t=30, treasury={'wealth': 625 if orders else 520},
                                                 units=[unit(77)])), 1)

    def test_not_over_twice_the_first_price(self):
        self.assertEqual(len(self.trades(treasury={'wealth': 900})), 1)
        self.ask.lot['metal'] = 241
        self.assertEqual(self.trades(t=20, treasury={'wealth': 900}), [])
        self.ask.lot['metal'] = 240
        self.assertEqual(len(self.trades(t=30, treasury={'wealth': 900})), 1)

    def test_sells_the_largest_surplus_when_wealth_is_short(self):
        self.assertEqual(self.trades(treasury={'food': 250, 'timber': 300}), [(0, 'goal trade', 'sell timber')])

    def test_a_hundred_stay_after_the_sale_and_all_that_is_kept(self):
        self.ask.prices['Barracks'] = {'metal': 200, 'timber': 100}
        self.assertEqual(self.trades(treasury={'timber': 299, 'food': 199}), [])
        self.assertEqual(len(self.trades(t=1, treasury={'timber': 300, 'food': 199})), 1)

    def test_does_not_sell_what_the_rule_would_buy_back(self):
        rule = dict(TRADE, buy_below={'food': 400}, sell_above={})
        self.assertEqual(self.trades(rules=[rule], treasury={'food': 450}), [])

    def test_sells_nothing_when_wealth_is_not_what_is_missing(self):
        self.assertEqual([b for _t, _o, b in self.trades(treasury={'food': 900, 'wealth': 200})], ['buy metal'])
        self.ask.lot['metal'] = 900
        self.assertEqual(self.trades(t=20, treasury={'food': 900, 'wealth': 200}), [])

    def test_sells_for_an_order_that_lacks_wealth(self):
        self.ask.prices['Barracks'] = {'wealth': 300}
        self.assertEqual(self.trades(treasury={'food': 900, 'wealth': 200}), [(0, 'goal trade', 'sell food')])

    def test_the_rule_shares_the_time_and_sells_nothing_a_goal_seeks(self):
        """The rule alone would sell the metal and the timber."""
        self.ask.untraded = ('metal',)
        got = self.trades(rules=[TRADE], treasury={'metal': 150, 'timber': 900, 'food': 500}, seconds=11)
        self.assertEqual(got, [(0, 'trade', 'sell timber'), (10, 'trade', 'sell timber')])
        self.ask.untraded = ()
        got = self.trades(t=11, treasury={'metal': 150, 'timber': 900, 'food': 500, 'wealth': 500}, seconds=20)
        self.assertEqual([(t, o) for t, o, _b in got], [(20, 'goal trade'), (30, 'goal trade')])

    def test_a_refused_lot_is_not_sent_again_at_once(self):
        self.order()
        v = self.match(buildings=[market()], treasury={'wealth': 900})
        self.assertEqual(len(self.sends(v, 'refused: no')), 1)
        self.assertEqual(self.sends(self.later(v, 5)), [])

    def test_no_market_that_trades(self):
        self.assertEqual(self.trades(buildings=[market(built=False)], treasury={'wealth': 900}), [])


class TrainTest(GoalBase):
    def setUp(self):
        super().setUp()
        self.ask.offers.update({'University': [offer('Scholar', 'unit')], 'Market': [offer('Caravan', 'unit')]})
        self.ask.prices['Caravan'] = {'food': 40}

    def trained(self, cost, rules=(), **match):
        self.ask.prices['Barracks'] = cost
        self.order(rules=rules)
        return [(str(o), a['type']) for o, a in self.sends(self.match(
            buildings=[market(), house(2011, 'University', room=7)], **match)) if a['verb'] == 'train']

    def test_caravans_for_wealth(self):
        self.assertEqual(self.trained({'wealth': 300}, treasury={'food': 90}, caravan_max=2),
                         [('goal caravans', 'Caravan')])

    def test_scholars_for_knowledge(self):
        self.assertEqual(self.trained({'knowledge': 300}, treasury={'wealth': 90}), [('goal scholars', 'Scholar')])

    def test_not_with_what_is_kept_back(self):
        self.assertEqual(self.trained({'wealth': 300, 'food': 60}, treasury={'food': 90}, caravan_max=2), [])

    def test_the_rules_do_not_train_the_same_ones_again(self):
        """Room for one Caravan: the goal's; and the goal keeps to what the rule was set to."""
        self.assertEqual(self.trained({'wealth': 300}, [{'rule': 'caravans'}], treasury={'food': 900}, caravan_max=1),
                         [('goal caravans', 'Caravan')])
        self.setUp()
        self.assertEqual(self.trained({'knowledge': 300}, [{'rule': 'scholars', 'per': 1}], treasury={'wealth': 900}),
                         [('goal scholars', 'Scholar')])


class TechnologyTest(GoalBase):
    def setUp(self):
        super().setUp()
        self.cost = {'food': 60}
        self.houses = [house(2011, 'Granary'), house(2012, 'Smelter'), house(2013, 'Lumber Mill')]

    def bought(self, rules=(), kind='ok', **match):
        for name, tech in (('Granary', 'Crop Rotation'), ('Smelter', 'Metal Casting'), ('Lumber Mill', 'Carpentry')):
            self.ask.offers[name] = [offer(tech, cost=self.cost)]
        self.order(rules=rules)
        return [(str(o), a['type']) for o, a in self.sends(self.match(buildings=self.houses, **match), kind)
                if a['verb'] == 'research']

    def test_what_the_smelter_offers_for_metal(self):
        self.assertEqual(self.bought(treasury={'food': 60}), [('goal upgrades', 'Metal Casting')])

    def test_each_resource_has_its_building(self):
        self.ask.prices['Barracks'] = {'food': 900, 'timber': 900}
        self.cost = {'oil': 5}
        self.assertEqual(sorted(name for _o, name in self.bought(treasury={'oil': 90})), ['Carpentry', 'Crop Rotation'])

    def test_not_for_a_resource_a_goal_seeks(self):
        self.cost = {'metal': 10}
        self.assertEqual(self.bought(treasury={'metal': 100}), [])

    def test_not_with_what_is_kept_back(self):
        self.ask.prices['Barracks'] = {'metal': 200, 'food': 50}
        self.assertEqual(self.bought(treasury={'food': 109}), [])
        self.setUp()
        self.ask.prices['Barracks'] = {'metal': 200, 'food': 50}
        self.assertEqual(len(self.bought(treasury={'food': 110})), 1)

    def test_the_rule_neither_buys_it_again_nor_is_overruled(self):
        self.assertEqual(self.bought([{'rule': 'upgrades', 'skip': ['Crop Rotation', 'Carpentry']}],
                                     treasury={'food': 900}), [('goal upgrades', 'Metal Casting')])
        self.setUp()
        self.assertEqual(self.bought([{'rule': 'upgrades', 'skip': ['metal casting', 'Crop Rotation', 'Carpentry']}],
                                     treasury={'food': 900}), [])

    def test_a_failed_read_stops_only_what_asked(self):
        self.ask.unread = ('market',)
        self.houses.append(market())
        self.assertEqual(self.bought(treasury={'food': 60, 'wealth': 500}, units=cutters(1)),
                         [('goal upgrades', 'Metal Casting')])


if __name__ == '__main__':
    unittest.main()
