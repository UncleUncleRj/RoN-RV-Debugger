"""Builders: two Citizens a city who build and repair, so that nobody is called from a farm, camp or mine."""
import functools
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _pack_fixtures  # noqa: E402
from _pack_fixtures import BUILDINGS, Base, BookBase, enemy, house, unit  # noqa: E402

import roster  # noqa: E402

view = functools.partial(_pack_fixtures.view, age_index=1)       # past the opening
CITY, BOSTON = house(2000, 'Small City'), house(2100, 'Small City', 80, 80, city=1)


def gatherers(first, n, x=20, y=20):
    return [unit(i, x=x, y=y, idle=False, job='gather', at=2001, gathers='food') for i in range(first, first + n)]


class CrewTest(Base):
    def crew(self):
        return {i: city for i, (_born, city) in self.memo['crew'].items()}

    def test_none_while_there_are_few_citizens(self):
        self.run_rule('builders', view(units=[unit(i) for i in range(1, 8)], buildings=[CITY]))
        self.assertEqual(self.crew(), {})

    def test_none_in_the_opening(self):
        self.run_rule('builders', view(units=[unit(i) for i in range(1, 13)], buildings=[CITY], age_index=0))
        self.assertEqual(self.crew(), {})

    def test_two_a_city_from_the_idle_ones_and_a_third_of_all_at_most(self):
        us = [unit(1), unit(2), unit(3, x=80, y=80), unit(4, x=80, y=80), unit(5), *gatherers(6, 7)]
        self.run_rule('builders', view(units=us, buildings=[CITY, BOSTON], cities=2))
        self.assertEqual(self.crew(), {1: 0, 2: 0, 3: 1, 4: 1})
        self.memo = {}
        self.run_rule('builders', view(units=us[:9], buildings=[CITY, BOSTON], cities=2))
        self.assertEqual(self.crew(), {1: 0, 3: 1, 2: 0})

    def test_they_are_named_for_their_city(self):
        said = self.run_rule('builders', view(units=[unit(1), unit(2), *gatherers(3, 8)], buildings=[CITY]))
        self.assertEqual(self.args(said), [{'op': 'group', 'name': 'builders-washington', 'ids': [1, 2], 'add': True}])

    def test_with_nobody_idle_one_who_gathers_is_made_a_builder_after_a_while(self):
        at = lambda t: view(t=t, units=gatherers(1, 12), buildings=[CITY])      # noqa: E731
        self.run_rule('builders', at(0.0))
        self.assertEqual(self.crew(), {})
        self.run_rule('builders', at(50.0))
        self.assertEqual(len(self.crew()), 2)

    def test_the_dead_are_replaced(self):
        self.run_rule('builders', view(units=[unit(1), unit(2), *gatherers(3, 8)], buildings=[CITY]))
        self.run_rule('builders', view(t=5.0, units=[unit(2), unit(20), *gatherers(3, 8)], buildings=[CITY]))
        self.assertEqual(self.crew(), {2: 0, 20: 0})

    def test_with_nothing_to_build_at_home_they_work_together_elsewhere_on_a_wonder_too(self):
        us = [unit(1), unit(2), unit(3, x=80, y=80), unit(4, x=80, y=80), *gatherers(5, 8)]
        wonder = dict(house(2200, 'Temple', 84, 84, city=1, built=False), type='Colossus', type_index=0x210)
        at = lambda t: view(t=t, units=us, buildings=[CITY, BOSTON, wonder], cities=2, wonders=[   # noqa: E731
            {'who': 1, 'name': 'Colossus', 'type_index': 0x210, 'id': 2200, 'percent': 5}])
        self.run_rule('builders', at(0.0))
        said = self.run_rule('builders', at(6.0))
        self.assertIn({'verb': 'build', 'ids': [1, 2, 3, 4], 'target': 2200}, self.args(said))
        self.assertIn({'op': 'group', 'name': 'builders', 'ids': [1, 2], 'add': True}, self.args(said))

    def test_none_go_to_a_site_an_enemy_threatens(self):
        us = [unit(1), unit(2), *gatherers(3, 8)]
        site = house(2200, 'Temple', 80, 80, city=1, built=False)
        for t in (0.0, 6.0):
            said = self.run_rule('builders', view(t=t, units=us, buildings=[CITY, site], enemies=[enemy(82, 82)]))
        self.assertEqual([a for a in self.args(said) if a.get('verb')], [])


class PickTest(BookBase):
    def setUp(self):
        super().setUp()
        self.book.change(rules=[{'rule': 'builders'}, {'rule': 'work'}, {'rule': 'buildings', 'types': ['Temple']}, {'rule': 'repair'}])
        self.farm = house(2001, 'Farm', room=5)

    def test_the_builders_build_and_the_others_gather_on(self):
        us = [unit(1), unit(2), *gatherers(3, 8)]
        sent = self.tick(view(units=us, buildings=[CITY, self.farm]))
        self.assertEqual([a['ids'] for a in sent if a.get('op') == 'group'], [[1, 2]])
        self.assertEqual([(a['verb'], a.get('type'), a['ids']) for a in sent if a.get('verb')], [('build', 'Temple', [1, 2])])

    def test_with_the_builders_busy_nobody_is_called_from_a_farm(self):
        us = [unit(1), unit(2), *gatherers(3, 8)]
        self.tick(view(units=us, buildings=[CITY, self.farm]))
        site = house(2300, 'Market', 24, 24, built=False)
        on = [unit(i, idle=False, job='build', builds=(1, 2300)) for i in (1, 2)]
        self.book.change(orders=[{'verb': 'build', 'type': 'Library', 'city': 'Washington'}])
        sent = self.tick(view(t=9.0, units=[*on, *us[2:]], buildings=[CITY, self.farm, site]))
        self.assertEqual([a for a in sent if a.get('verb') == 'build'], [])
        self.assertEqual(self.book.orders[0].why, 'the builders are busy')

    def test_an_order_of_the_list_takes_the_builders(self):
        us = [unit(1), unit(2), *gatherers(3, 8)]
        self.tick(view(units=us, buildings=[CITY, self.farm]))
        self.book.change(drop=['buildings'], orders=[{'verb': 'build', 'type': 'Library', 'city': 'Washington'}])
        sent = self.tick(view(t=9.0, units=us, buildings=[CITY, self.farm]))
        self.assertEqual([(a['type'], a['ids']) for a in sent if a.get('verb') == 'build'], [('Library', [1, 2])])


class CountTest(Base):
    def test_citizens_are_trained_for_the_builders_on_top(self):
        us = [unit(1), unit(2), *gatherers(3, 8)]
        v = view(units=us, buildings=[CITY], builders={1: 0, 2: 0}, crew_per=2)
        self.ask.offers = {'Small City': [{'name': 'Citizen', 'type': 0x32, 'kind': 'unit', 'ok': True, 'why': None,
                                           'cost': {'food': 25}}]}
        self.assertEqual(self.run_rule('citizens', v, to=8).wants, [])
        self.assertEqual(len(self.run_rule('citizens', v, to=9).wants), 1)

    def test_a_ready_builder_does_not_read_as_idle(self):
        v = view(units=[unit(1, group='builders-washington'), unit(2)], buildings=[CITY])
        lines = roster.lines(v)
        self.assertTrue(any('1 ready to build' in ln for ln in lines), lines)
        self.assertFalse(any(ln.startswith('idle') and '#1 ' in ln for ln in lines), lines)


class DesertedTest(Base):
    """What an attack leaves: a city with farms and nobody to work them."""
    def test_new_citizens_come_to_the_city_that_lost_them_over_the_number_too(self):
        self.ask.offers = {'Small City': [{'name': 'Citizen', 'type': 0x32, 'kind': 'unit', 'ok': True, 'why': None,
                                           'cost': {'food': 25}}]}
        farms = [house(2101 + n, 'Farm', 82, 80 + n, city=1, room=1) for n in range(5)]
        v = view(units=gatherers(1, 10), buildings=[CITY, BOSTON, *farms], cities=2)
        self.assertEqual([a['ids'] for a in self.args(self.run_rule('citizens', v, to=10))][0], [2100])
        self.memo = {}
        siege = view(units=gatherers(1, 10), buildings=[CITY, BOSTON, *farms], cities=2, enemies=[enemy(82, 82)])
        self.assertEqual(self.run_rule('citizens', siege, to=10).wants, [])


class RecoverTest(Base):
    def hidden(self, t, **more):
        us = [unit(i, idle=False, job='inside', inside=True, at=2000) for i in (1, 2)]
        return view(t=t, units=us, buildings=[CITY], **more)

    def test_they_come_out_once_it_is_calm(self):
        self.assertEqual(self.run_rule('recover', self.hidden(0.0, enemies=[enemy(24, 24)])).wants, [])
        self.assertEqual(self.run_rule('recover', self.hidden(5.0)).wants, [])
        said = self.run_rule('recover', self.hidden(16.0))
        self.assertEqual(self.args(said), [{'verb': 'all-clear', 'ids': [2000]}])
        self.reply(said, 'final')           # no alarm was raised: they hid by an order
        said = self.run_rule('recover', self.hidden(17.0))
        self.assertEqual(self.args(said), [{'verb': 'come-out', 'ids': [1, 2]}])
        self.reply(said, 'ok')
        self.assertEqual(self.run_rule('recover', self.hidden(18.0)).wants, [])


if __name__ == '__main__':
    unittest.main()
