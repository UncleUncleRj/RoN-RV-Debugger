"""The order `collect`: how it is read, when it is done, what it keeps back and for whom; and that all else goes on
beside a goal (plangoals.py, planreserve.py)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
import planreport  # noqa: E402
from _goal_fixtures import CAMP, MINE, ORDER, GoalBase, cutters, house, market, mine, unit  # noqa: E402
from _pack_fixtures import offer  # noqa: E402

METAL = {'verb': 'collect', 'amounts': {'metal': 300}}
FAST = {'metal': 9000}          # an income that would bring it in seconds


class ReadTest(unittest.TestCase):
    def test_refusals(self):
        for entry, words in (
                ({}, 'needs amounts'), ({'amounts': {}}, 'needs amounts'), ({'amounts': 300}, 'needs amounts'),
                ({'amounts': {'gold': 5}}, 'there is no resource gold: food, timber'),
                ({'amounts': {'metal': 0}}, 'above 0'), ({'amounts': {'metal': -5}}, 'above 0'),
                ({'amounts': {'metal': 'much'}}, 'above 0'), ({'amounts': {'metal': True}}, 'above 0'),
                ({'amounts': {'metal': 5}, 'ids': [4]}, 'not ids'),
                ({'amounts': {'metal': 5}, 'take': {'count': 2}}, 'not take')):
            with self.subTest(entry=entry):
                book = plan.Book({})
                why, = book.change(orders=[dict(entry, verb='collect')])
                self.assertIn(words, why)
                self.assertEqual(book.orders, [])

    def test_amounts_are_only_for_collect(self):
        why, = plan.Book({}).change(orders=[{'verb': 'move', 'ids': [1], 'x': 1, 'y': 1, 'amounts': {'metal': 5}}])
        self.assertIn('unknown field amounts', why)


class CollectTest(GoalBase):
    def tick(self, t, metal, income=None, **more):
        """A tick with this much metal in stock; none of it comes from anywhere unless said."""
        return self.sends(self.match(t=float(t), treasury=dict({'metal': metal}, **more.pop('treasury', {})),
                                     income=income or {'metal': 5}, **more))

    def test_a_goal_at_once_whatever_the_income(self):
        o, = self.order(METAL)
        self.tick(0, 100, FAST)
        self.assertEqual((o.state, self.seen.sought), ('under way', {'metal': 230}))
        self.assertEqual(self.seen.spoken['metal'], 330)

    def test_the_amount_is_a_level_of_the_stock(self):
        """100 in stock count, and 100 spent on the way have to come again."""
        o, = self.order(METAL)
        for t, metal in enumerate((100, 200, 300, 200, 260, 329)):
            self.tick(t, metal)
            self.assertEqual((o.state, self.seen.sought), ('under way', {'metal': 330 - metal}))
        self.tick(9, 330)
        self.assertEqual((o.state, self.seen.sought), ('done', {}))

    def test_done_at_once_when_it_is_there(self):
        o, = self.order(METAL)
        self.tick(0, 330)
        self.assertEqual(o.state, 'done')

    def test_all_of_it_at_the_same_time(self):
        o, = self.order({'verb': 'collect', 'amounts': {'metal': 300, 'timber': 200}})
        self.tick(0, 330, treasury={'timber': 100})
        self.assertEqual(self.seen.sought, {'timber': 120})
        self.tick(1, 300, treasury={'timber': 220})
        self.assertEqual((o.state, self.seen.sought), ('under way', {'metal': 30}))
        self.tick(2, 330, treasury={'timber': 220})
        self.assertEqual(o.state, 'done')

    def test_what_orders_before_it_keep_back_does_not_count(self):
        self.ask.prices['Barracks'] = {'metal': 200, 'oil': 50}
        barracks, o = self.order(ORDER, METAL)
        self.tick(0, 400, {'oil': 900})
        self.assertEqual((barracks.state, o.state), ('waiting', 'under way'))
        self.assertEqual(self.seen.sought, {'metal': 130})

    def test_the_same_means(self):
        self.order(METAL)
        sent = self.tick(0, 0, units=cutters(4), buildings=[mine(), market()], treasury={'wealth': 500})
        self.assertEqual([(o, a.get('button') or a['target']) for o, a in sent],
                         [('goal work', MINE), ('goal trade', 'buy metal')])

    def test_no_way(self):
        self.ask.spots = {}
        o, = self.order(METAL)
        for t in range(31):
            self.tick(t, 100, {'metal': 0}, units=cutters(2))
        self.assertEqual((o.state, o.why), ('failed', 'no way to get metal: no Market, no Mine and no site for one'))

    def test_it_takes_its_time(self):
        o, = self.order(METAL)
        for t in (0, 700, 1400):
            self.tick(t, 10)
        self.assertEqual(o.state, 'under way')

    def test_within_is_the_time_to_be_done(self):
        late, kept, bare = self.order(dict(METAL, within=20), {'verb': 'move', 'ids': [90], 'x': 1, 'y': 1,
                                                               'after': 'last'}, ORDER)
        for t in range(21):
            self.assertEqual(late.state, 'under way' if t else 'waiting')
            self.tick(t, 100)
        self.assertEqual((late.state, late.why), ('failed', 'not collected in 20 s: short 200 metal'))
        self.assertEqual((kept.state, kept.why), ('failed', 'order 1 failed'))

    def test_the_time_on_hold_does_not_count(self):
        o, = self.order(dict(METAL, within=20))
        self.tick(0, 0)
        self.book.change(hold=True)
        self.tick(500, 0)
        self.book.change(hold=False)
        self.tick(501, 0)
        self.assertEqual(o.state, 'under way')

    def test_a_drop_frees_what_it_kept(self):
        self.order(METAL)
        self.tick(0, 100)
        self.book.change(drop=[1])
        self.tick(1, 100)
        self.assertEqual((self.seen.sought, self.seen.spoken['metal']), ({}, 0))

    def test_a_resync_leaves_it(self):
        o, = self.order(METAL)
        self.tick(0, 100)
        v = self.match(t=1.0, treasury={'metal': 100})
        self.assertEqual(self.book.tick(v, self.ask, barred=True, gap=True), [])
        self.assertEqual(self.book.resync(v, self.ask), [])
        self.tick(2, 100)
        self.assertEqual((o.state, self.seen.sought), ('under way', {'metal': 230}))

    def test_the_report(self):
        self.order(METAL)
        reporter = planreport.Reporter()

        def lines(t, metal):
            v = self.match(t=float(t), treasury={'metal': metal}, income={'metal': 60})
            self.sends(v)
            reporter.note(v, self.book)
            return reporter.text(1, v, self.book)
        self.assertIn('\ngoal: 330 metal, 210 so far, about 2:00 (order 1)\n', lines(0, 210) + '\n')
        after = lines(1, 110) + '\n'                    # less than before: 100 were spent
        self.assertIn('\ngoal: 330 metal, 110 so far, about 3:40 (order 1)\n', after)
        self.assertIn('orders: 1 open', after)


class KeptTest(GoalBase):
    """What was saved up stays with the order after the collect."""

    def setUp(self):
        super().setUp()
        self.ask.prices.update(Barracks={'metal': 300}, Temple={'metal': 100}, Farm={'metal': 30})
        self.barracks = dict(ORDER, after=1)
        self.temple = {'verb': 'build', 'type': 'Temple', 'x': 1, 'y': 1, 'ids': [77]}

    def run_at(self, t, metal, **more):
        more.setdefault('units', [unit(77)])
        return [a.get('type') for _o, a in self.sends(self.match(t=float(t), treasury={'metal': metal},
                                                                 income={'metal': 5}, **more))]

    def test_the_next_order_goes_out_in_the_same_tick(self):
        self.order(METAL, dict(ORDER, after='last'))
        self.assertEqual(self.run_at(0, 300), [])
        self.assertEqual(self.run_at(1, 330), ['Barracks'])
        self.assertEqual(self.seen.spoken['metal'], 300)            # the margin is free again

    def test_no_order_between_takes_it(self):
        self.order(METAL, self.temple, self.barracks)
        self.run_at(0, 0)
        self.assertEqual(self.run_at(1, 330), ['Barracks'])
        self.assertEqual(self.book.orders[1].state, 'waiting')

    def test_nor_a_rule_or_an_order_while_the_next_one_waits_for_something_else(self):
        self.ask.offers['Small City'] = [offer('Citizen', 'unit')]
        self.ask.prices['Citizen'] = {'metal': 300}
        self.order(METAL, self.temple, {'verb': 'train', 'type': 'Citizen', 'after': 1})
        self.assertEqual(self.run_at(0, 330, pop=50), [])           # at the population limit
        self.assertEqual(self.seen.spoken['metal'], 330 + 100)
        self.assertIn(('Citizen (order 3)', {'metal': 330}), self.book.claims)
        self.assertEqual(self.run_at(1, 340, pop=50), [])
        self.assertEqual(self.run_at(2, 340), ['Citizen'])

    def test_an_order_before_the_collect_that_uses_it(self):
        self.order(METAL, dict(ORDER, after=1), self.temple)
        self.book.change(first=[2])
        self.assertEqual(self.run_at(0, 330), [])
        self.assertEqual(self.seen.spoken['metal'], 330 + 100)
        self.assertEqual(self.run_at(1, 330), ['Barracks'])

    def test_what_one_leaves_is_for_the_next_of_the_same_collect(self):
        self.ask.prices['Barracks'] = {'metal': 200}
        self.order(METAL, self.barracks, dict(self.temple, x=9), dict(self.temple, after=1))
        self.assertEqual(self.run_at(0, 330), ['Barracks'])
        self.assertEqual(self.run_at(1, 130), ['Temple'])
        self.assertEqual([o.state for o in self.book.orders], ['done', 'under way', 'waiting', 'under way'])

    def test_a_refused_send_keeps_it(self):
        o = self.order(METAL, self.barracks, self.temple)[1]
        self.sends(self.match(treasury={'metal': 330}, units=[unit(77)]), 'refused: the command package is full')
        o.state, o.pending = 'waiting', False
        self.book.change(orders=[], hold=True)
        self.run_at(1, 330)
        self.book.change(hold=False)
        self.assertEqual(self.run_at(2, 330), ['Barracks'])

    def test_it_is_free_when_no_order_waits_for_it(self):
        self.order(METAL, self.barracks)
        self.run_at(0, 330, pop=50)
        self.setUp()
        self.order(METAL, {'verb': 'train', 'type': 'Citizen', 'after': 1})
        self.run_at(0, 330)
        self.book.change(drop=[2])
        self.run_at(1, 330)
        self.assertEqual(self.seen.spoken['metal'], 0)
        self.setUp()
        self.order(METAL)
        self.run_at(0, 330)
        self.assertEqual(self.seen.spoken['metal'], 0)

    def test_one_that_costs_more_collects_the_rest(self):
        self.ask.prices['Barracks'] = {'metal': 500}
        o = self.order(METAL, self.barracks)[1]
        self.run_at(0, 330)
        self.assertEqual((o.state, self.seen.sought), ('waiting', {'metal': 170 + 17}))
        self.assertEqual(self.seen.spoken['metal'], 500)


class GoesOnTest(GoalBase):
    def test_everything_else_goes_on(self):
        """A goal for metal, before and after which orders are paid with what is not kept back, while rules train and
        build and fighters move."""
        self.ask.offers['Small City'] = [offer('Citizen', 'unit')]
        self.ask.prices.update(Farm={'timber': 60, 'food': 40}, Tower={'timber': 60}, Temple={'timber': 60})
        farm = {'verb': 'build', 'type': 'Farm', 'x': 24, 'y': 26, 'ids': [77]}
        tower = {'verb': 'build', 'type': 'Tower', 'x': 50, 'y': 26, 'ids': [78]}
        fight = {'army': True, 'order': 'attack-to', 'x': 60, 'y': 90, 'ids': [80]}
        orders = self.order(tower, ORDER, METAL, farm, fight, rules=[{'rule': 'citizens'},
                                                                    {'rule': 'buildings', 'types': ['Temple']}])
        people = [unit(77), unit(78), unit(80, 'Hoplites'), *cutters(6)]
        sent = self.sends(self.match(units=people, treasury={'metal': 50, 'timber': 400, 'food': 400}))
        self.assertEqual([o.state for o in orders], ['under way', 'waiting', 'under way', 'under way', 'under way'])
        self.assertEqual([(o, a['type']) for o, a in sent if o in ('citizens', 'buildings')],
                         [('citizens', 'Citizen'), ('buildings', 'Temple')])
        self.assertEqual(self.seen.sought, {'metal': 165 + 330})


if __name__ == '__main__':
    unittest.main()
