"""What was cancelled is not put up again by the rules (planpause.Cancels), through the Book with the real pack."""
import unittest
from dataclasses import replace

from _pack_fixtures import BookBase, house, unit, view  # noqa: E402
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
        self.assertEqual([(a['type'], a['x'], a['y']) for a in sent], [('Farm', 24, 24)])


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
