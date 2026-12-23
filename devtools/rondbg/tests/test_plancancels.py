"""What was cancelled is not put up again by the rules (planpause.Cancels), through the Book with the real pack."""
import unittest
from dataclasses import replace

from _pack_fixtures import BookBase, house, unit, view  # noqa: E402
import plancustom  # noqa: E402
import planrules  # noqa: E402

CITY, BOSTON = house(2000, 'Small City'), house(2100, 'Small City', 80, 80, city=1)
CANCEL = {'verb': 'cancel-build', 'target': 2005}


class Base(BookBase):
    def site(self, name, x=22, y=22, **more):
        return house(2005, name, x, y, built=False, **more)

    def cancelled(self, site, *rules, buildings=(CITY,), **more):
        """The rules are on, and the site was cancelled at t 0 and is gone: the view from then on."""
        self.book.change(rules=list(rules))
        v = view(units=[unit(1), unit(2)], buildings=[*buildings, site], **more)
        self.book.change(orders=[CANCEL])
        self.first = self.tick(v)
        self.assertIn('disband', [a['verb'] for a in self.first])
        return replace(v, buildings=list(buildings))

    def types(self, v, seconds=1):
        """The types built in each second from t 1, as the game takes them and never shows them."""
        return [a['type'] for t in range(1, seconds + 1) for a in self.tick(replace(v, t=float(t)))
                if a['verb'] == 'build']

    def quiet(self, v, rule, seconds=60):
        self.assertEqual(self.types(v, seconds), [])
        self.assertEqual(self.book.said[rule].stuck, '')


class RulesTest(Base):
    def test_buildings_goes_on_to_the_next(self):
        v = self.cancelled(self.site('Market'), {'rule': 'buildings', 'types': ['Market', 'Temple']})
        self.assertEqual([a['type'] for a in self.first if a['verb'] == 'build'], ['Temple'])
        self.assertNotIn('Market', self.types(v, 60))

    def test_with_nothing_else_wanted_the_rule_is_done_and_not_stuck(self):
        self.quiet(self.cancelled(self.site('Market'), {'rule': 'buildings', 'types': ['Market']}), 'buildings')

    def test_another_city_still_gets_one(self):
        v = self.cancelled(self.site('Market'), {'rule': 'buildings', 'types': ['Market']}, cities=2,
                           buildings=(CITY, BOSTON))
        built = [a for a in self.first + self.tick(replace(v, t=40.0)) if a['verb'] == 'build']
        self.assertTrue(built)
        self.assertEqual({(a['x'], a['y']) for a in built} - {(82, 82), (84, 84)}, set())

    def test_one_outside_the_circle_counts_for_the_nearest_city(self):
        self.quiet(self.cancelled(self.site('Barracks', 36, 20, city=-1), {'rule': 'buildings', 'types': ['Barracks']}),
                   'buildings')

    def test_a_later_form_is_the_same_type(self):
        v = self.cancelled(self.site('Stable', 36, 20, city=-1), {'rule': 'buildings', 'types': ['Stable']})
        self.ask.buildable = ['Auto Plant']
        self.quiet(v, 'buildings')

    def test_the_senate_is_the_nations(self):
        self.quiet(self.cancelled(self.site('Senate'), {'rule': 'buildings', 'types': ['Senate']}, cities=2,
                                  buildings=(CITY, BOSTON)), 'buildings')

    def test_towers(self):
        v = self.cancelled(self.site('Tower'), {'rule': 'towers', 'per': 2})
        self.assertEqual([a['verb'] for a in self.first], ['disband'])      # nor a second one as the cancel goes out
        self.quiet(v, 'towers')

    def test_it_is_not_on_its_way(self):
        for name, rule in (('Market', {'types': ['Market', 'Temple']}), ('Tower', {'per': 1})):
            with self.subTest(name):
                self.setUp()
                v = self.cancelled(self.site(name))
                v.cancelled = self.book._cancels.sites
                pack = planrules.all_rules()['towers' if name == 'Tower' else 'buildings']
                self.assertNotIn(name, pack.puts_up(rule, {}, v, self.ask))

    def test_work_passes_over_the_tile_only(self):
        v = self.cancelled(self.site('Farm'), {'rule': 'work', 'share': {'food': 1}})
        sent = [a for a in self.first + self.tick(replace(v, t=1.0)) if a['verb'] == 'build']
        self.assertEqual({a['type'] for a in sent}, {'Farm'})
        self.assertNotIn((22, 22), [(a['x'], a['y']) for a in sent])


class EndTest(Base):
    """Until when."""
    RULE = {'rule': 'buildings', 'types': ['Market']}

    def setUp(self):
        super().setUp()
        self.v = self.cancelled(self.site('Market'), self.RULE)
        self.assertEqual(self.types(self.v), [])

    def left(self):
        return [s['type'] for s in self.book._cancels.sites]

    def test_an_order_of_the_list_for_the_type_there(self):
        self.book.change(orders=[{'verb': 'build', 'type': 'Market', 'x': 24, 'y': 24, 'ids': [1]}])
        self.tick(replace(self.v, t=2.0))
        self.assertEqual(self.left(), [])

    def test_an_order_for_another_type_or_city_does_not(self):
        v = replace(self.v, t=2.0, buildings=[CITY, BOSTON], cities=view(cities=2).cities)
        self.book.change(orders=[{'verb': 'build', 'type': 'Temple', 'x': 24, 'y': 24, 'ids': [1]},
                                 {'verb': 'build', 'type': 'Market', 'x': 82, 'y': 82, 'ids': [2]}])
        self.tick(v)
        self.assertEqual(self.left(), ['Market'])

    def test_a_direct_order(self):
        market = self.ask.resolve('Market', 'build')
        self.book.direct({1}, 2.0, build=(market + 1, 'Temple', 24, 24))
        self.assertEqual(self.left(), ['Market'])
        self.book.direct({1}, 2.0, build=(market, 'Market', 24, 24))
        self.assertEqual(self.left(), [])

    def test_a_repair_of_a_finished_one_does_not(self):
        v = replace(self.v, t=2.0, buildings=[CITY, house(2010, 'Market', 24, 24, hp=50)])
        self.book.change(orders=[{'verb': 'repair', 'target': 2010, 'ids': [1]}])
        self.assertEqual([a['verb'] for a in self.tick(v)], ['repair'])
        self.book.direct({1}, 2.0, site=2010)
        self.assertEqual(self.left(), ['Market'])

    def test_an_order_that_goes_on_with_another_site_of_the_type(self):
        v = replace(self.v, t=2.0, buildings=[CITY, house(2010, 'Market', 24, 24, built=False)])
        self.book.change(orders=[{'verb': 'build', 'target': 2010, 'ids': [1]}])
        self.tick(v)
        self.assertEqual(self.left(), [])

    def test_in_its_own_city_though_another_is_nearer(self):
        cities = [dict(self.v.cities[0], radius=16), dict(self.v.cities[0], index=1, name='Boston', tx=44, radius=12)]
        for order in ({'city': 'Washington'}, {'x': 33, 'y': 20}, {'x': 24, 'y': 24}, {'x': 48, 'y': 20}):
            with self.subTest(order):
                BookBase.setUp(self)
                self.ask.spots[0] = [(33, 20)]
                v = self.cancelled(self.site('Market', 33, 20), self.RULE)
                v = replace(v, t=2.0, cities=cities)
                self.assertEqual(self.left(), ['Market'])
                self.book.change(orders=[dict({'verb': 'build', 'type': 'Market', 'ids': [1]}, **order)])
                self.tick(v)
                self.assertEqual(self.left(), ['Market'] if order.get('x') == 48 else [])

    def test_the_rule_sent_anew(self):
        self.book.change(rules=[{'rule': 'repair'}])
        self.assertEqual(self.types(self.v), [])
        self.assertEqual(len(self.book.change(rules=[dict(self.RULE, types=['Pub'])])), 1)      # refused: not sent
        self.assertEqual(self.types(self.v), [])
        self.book.change(rules=[self.RULE])
        self.assertEqual(self.types(self.v), ['Market'])

    def test_it_survives_a_resync(self):
        self.book.tick(self.v, self.ask, barred=True, gap=True)
        self.book.resync(self.v, self.ask)
        self.assertEqual(self.types(self.v, 5), [])

    def test_a_cancel_that_came_to_nothing_leaves_no_mark(self):
        for reply in ({'ok': False, 'error': 'refused'}, {'ok': False, 'held': 'on hold'},
                      {'ok': True, 'data': {'lines': ['the engine: nothing: it stands']}}):
            with self.subTest(reply):
                BookBase.setUp(self)
                self.book.change(orders=[CANCEL])
                v = view(units=[unit(1)], buildings=[CITY, self.site('Market')])
                send, = self.book.tick(self.ask.see(v), self.ask)
                self.assertEqual(self.left(), ['Market'])
                self.book.answered(send, reply, v)
                self.assertEqual(self.left(), [])


class OwnRuleTest(Base):
    """A rule the agent wrote is held to the same."""
    def on(self, *orders):
        """A rule that returns these orders at each run."""
        rule = plancustom.CustomRule('mine', '', 5, 'why', None)
        rule.run = lambda view, memo: plancustom.Answer({'orders': list(orders)})
        self.assertEqual(self.book.change(rules=[rule]), [])

    def runs(self, v, since=1, until=60):
        sent = []
        for t in range(since, until):
            sent += self.tick(replace(v, t=float(t)))
            run = self.book._own['mine']._run
            if run:
                run._thread.join()
        return sent

    def after_the_cancel(self, name, order, **more):
        v = view(units=[unit(1), unit(2)], buildings=[CITY, self.site(name)], **more)
        self.on(order)
        self.book.change(orders=[CANCEL])
        self.assertEqual([a['verb'] for a in self.tick(v)], ['disband'])
        return replace(v, buildings=[CITY])

    def test_it_does_not_put_up_again_what_was_cancelled(self):
        for order in ({'city': 'Washington'}, {'x': 24, 'y': 24}):
            with self.subTest(order):
                self.setUp()
                v = self.after_the_cancel('Market', dict({'verb': 'build', 'type': 'Market'}, **order))
                self.assertEqual(self.runs(v), [])
                said = self.book.said['mine']
                self.assertIn('you cancelled Market #2005 there', said.word)
                self.assertEqual((said.stuck, said.wake), ('', ''))

    def test_another_city_another_type_and_the_rule_sent_anew(self):
        for order in ({'type': 'Market', 'city': 'Boston'}, {'type': 'Temple', 'city': 'Washington'}):
            with self.subTest(order):
                self.setUp()
                v = self.after_the_cancel('Market', dict(order, verb='build'), cities=2)
                self.assertEqual({a['type'] for a in self.runs(v)}, {order['type']})
        market = {'verb': 'build', 'type': 'Market', 'city': 'Washington'}
        self.setUp()
        v = self.after_the_cancel('Market', market)
        self.on(market)
        self.assertEqual({a['type'] for a in self.runs(v)}, {'Market'})

    def test_of_a_farm_only_the_tile(self):
        v = self.after_the_cancel('Farm', {'verb': 'build', 'type': 'Farm', 'city': 'Washington'})
        self.assertEqual((self.runs(v)[0]['x'], self.runs(v, 70, 71)), (24, []))
        self.setUp()
        v = self.after_the_cancel('Farm', {'verb': 'build', 'type': 'Farm', 'x': 22, 'y': 22})
        self.assertEqual(self.runs(v), [])

    def test_it_sends_nobody_to_a_paused_site(self):
        for verb in ('build', 'repair'):
            with self.subTest(verb):
                self.setUp()
                self.on({'verb': verb, 'target': 2005, 'ids': [2]})
                self.book.change(orders=[{'verb': 'pause-build', 'target': 2005}])
                v = view(units=[unit(1), unit(2)], buildings=[CITY, self.site('Market')])
                self.assertEqual(self.runs(v), [])
                said = self.book.said['mine']
                self.assertIn('#2005 is paused', said.word)
                self.assertEqual((said.stuck, said.wake), ('', ''))


class UndoTest(Base):
    def test_a_dropped_builds_site_counts_the_same(self):
        self.book.change(orders=[{'verb': 'build', 'type': 'Market', 'x': 22, 'y': 22, 'ids': [1]}])
        self.tick(view(units=[unit(1)], buildings=[CITY]))
        self.book.change(drop=[1], undo=True, rules=[{'rule': 'buildings', 'types': ['Market']}])
        builder = unit(1, idle=False, job='build', builds=(1, 2005))
        sent = self.tick(view(t=1.0, units=[builder], buildings=[CITY, self.site('Market')]))
        self.assertEqual([a['verb'] for a in sent], ['halt', 'disband'])
        self.quiet(view(units=[unit(1)], buildings=[CITY]), 'buildings')


if __name__ == '__main__':
    unittest.main()
