"""planwakes.py and planwatch.py: what wakes the agent, and how soon; the clock is the view's game time."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import plan  # noqa: E402
import planwakes  # noqa: E402
import planwatch  # noqa: E402
from orderwords import WHY  # noqa: E402
from plan import Said  # noqa: E402
from test_plan import Ask, event, house, unit, view  # noqa: E402
from test_planreport import order, wonder  # noqa: E402


class WakesTest(unittest.TestCase):
    def setUp(self):
        self.wakes = planwakes.Wakes()

    def attack(self, t, size=2, place='Boston'):
        """The cause of an early report right after this attack, or None."""
        self.wakes.add('attack', '%s by %d at %d' % (place, size, t), t, key=place, size=size)
        return self.wakes.ready(t)

    def test_a_siege_wakes_at_once_then_once_a_minute(self):
        self.assertIsNone(self.wakes.ready(100))
        told = [t for t in range(100, 401) if self.attack(t)]       # a hit each second for five minutes
        self.assertEqual(told, [100, 160, 220, 280, 340, 400])

    def test_a_held_attack_wakes_when_its_minute_is_over(self):
        self.assertTrue(self.attack(100))
        self.attack(120)
        self.attack(130)
        self.assertIsNone(self.wakes.ready(159))
        self.assertEqual(self.wakes.ready(160), 'Boston by 2 at 130')
        self.assertIsNone(self.wakes.ready(300))

    def test_another_place_wakes_at_once_and_takes_the_held_one_along(self):
        self.assertTrue(self.attack(100))
        self.assertIsNone(self.attack(105, place='Denver'))         # 10 s between any two
        self.assertEqual(self.wakes.ready(110), 'Denver by 2 at 105')
        self.assertIsNone(self.attack(115))
        self.assertEqual(self.attack(120, place='Austin'), 'Boston by 2 at 115; Austin by 2 at 120')
        self.assertIsNone(self.attack(179))                         # its minute counts from 120
        self.assertTrue(self.attack(180))

    def test_attackers_that_grew_a_lot_wake_at_once(self):
        for told, few, many in ((2, 4, 5), (5, 9, 10), (0, 2, 3)):
            with self.subTest(told):
                self.setUp()
                self.assertTrue(self.attack(100, told))
                self.assertIsNone(self.attack(115, few))
                self.assertEqual(self.attack(116, many), 'Boston by %d at 116' % many)
                self.assertIsNone(self.attack(130, many))

    def test_more_attackers_are_not_lost_to_a_smaller_hit_after_them(self):
        self.assertTrue(self.attack(100, 2))
        self.assertIsNone(self.attack(104, 8))
        self.assertIsNone(self.attack(105, 1))
        self.assertEqual(self.wakes.ready(110), 'Boston by 8 at 104')

    def test_fewer_and_then_as_many_as_before_have_not_grown(self):
        self.assertTrue(self.attack(100, 6))
        self.assertTrue(self.attack(160, 1))
        self.assertIsNone(self.attack(175, 6))

    def test_a_report_that_goes_out_anyway_takes_a_held_attack(self):
        self.assertTrue(self.attack(100))
        self.assertIsNone(self.attack(115))
        self.assertEqual(self.wakes.flush(120), ['Boston by 2 at 115'])
        self.assertIsNone(self.attack(179))
        self.assertTrue(self.attack(180))

    def test_places_left_alone_are_forgotten(self):
        for i in range(50):
            self.attack(10 * i, place='Farm #%d' % i)
        self.assertLess(len(self.wakes._places), 25)
        self.assertTrue(self.attack(1000))
        self.assertEqual(list(self.wakes._places), ['Boston'])

    def test_soon_wakes_gather_and_stay_apart(self):
        self.wakes.add('soon', 'a', 100)
        self.wakes.add('soon', 'b', 104)
        self.assertIsNone(self.wakes.ready(109))
        self.assertEqual(self.wakes.ready(110), 'a; b')
        self.wakes.add('soon', 'c', 111)
        self.assertIsNone(self.wakes.ready(124))        # gathered 10 s, but only 14 s after the last
        self.assertEqual(self.wakes.ready(125), 'c')
        self.assertIsNone(self.wakes.ready(200))

    def test_now_wakes_wait_for_nothing_and_take_the_others_along(self):
        self.wakes.add('soon', 'a', 100)
        self.wakes.add('now', 'Boston was lost', 100)
        self.wakes.add('now', 'Boston was lost', 100)
        self.assertEqual(self.wakes.ready(100), 'Boston was lost; a')
        self.assertIsNone(self.wakes.ready(120))

    def test_flush_leaves_out_what_the_report_says_itself(self):
        self.wakes.add('soon', 'order 9 failed: Farm', 100, told=True)
        self.wakes.add('soon', 'the order list is empty', 100)
        self.assertEqual(self.wakes.flush(101), ['the order list is empty'])
        self.assertIsNone(self.wakes.ready(130))


class WatchCase(unittest.TestCase):
    def setUp(self):
        self.book, self.watch = plan.Book({}), planwatch.Watch()

    def see(self, v):
        """[(kind, text)] of this view's wakes."""
        return [(w.kind, w.text) for w in self.watch.see(v, self.book)]


class AttackTest(WatchCase):
    def hit(self, oid=1, x=22, y=21, a=1, b=7, **more):
        return dict(event('attacked', id=oid, b=b), a=a, x=x, y=y, **more)

    def test_the_words(self):
        enemies = [{'who': 2, 'id': i, 'type': 'Hoplites', 'type_index': 0, 'x': 23, 'y': 21, 'military': True}
                   for i in (7, 8)]
        v = view(t=5, units=[unit(1, 22, 21)], enemies=enemies, events=[self.hit(), self.hit(b=8)])
        self.assertEqual(self.see(v), [('attack', 'Washington under attack (2 Hoplites, seen) at (22, 21)')])

    def test_the_size_is_the_attackers_seen(self):
        enemies = [{'who': 2, 'id': i, 'type': 'Hoplites', 'type_index': 0, 'x': 23, 'y': 21, 'military': True}
                   for i in (7, 8)]
        hits = [self.hit(), self.hit(b=8), self.hit(b=8), self.hit(b=30)]
        for seen, size in ((enemies, 2), ([], 0)):
            wake, = planwatch.Watch().see(view(units=[unit(1, 22, 21)], enemies=seen, events=hits), self.book)
            self.assertEqual(wake.size, size)

    def test_away_from_the_cities_the_victims_are_named(self):
        far = [unit(i, 90, 90, type='Bowmen') for i in (1, 2)] + [unit(3, 90, 90)]
        v = view(units=far, events=[self.hit(1, 90, 90, -1, -1, by_unseen=True), self.hit(2, 90, 90, -1, -1, by_unseen=True)])
        self.assertEqual(self.see(v), [('attack', '2 Bowmen under attack (attacker not seen) at (90, 90)')])
        v = view(t=9, buildings=[house(2005, 'Farm', 90, 90)], events=[self.hit(2005, 90, 90)])
        v.nations = {2: 'Greeks'}
        self.assertEqual(self.see(v), [('attack', 'Farm #2005 under attack (Greeks) at (90, 90)')])

    def test_own_fire_is_no_attack(self):
        self.assertEqual(self.see(view(units=[unit(1)], events=[self.hit(a=0, b=2)])), [])

    def test_attrition_is_a_remark_once_a_minute(self):
        def at(t, hp):
            return view(t=t, units=[unit(1, 90, 90, hp=hp, max_hp=100)], events=[self.hit(1, 90, 90, -1, -1)])
        self.see(at(0, 100))
        self.assertEqual(self.watch.remarks(), ['attrition: 1 of your units loses health at (90, 90)'])
        self.assertEqual(self.see(at(5, 90)), [])       # the lost health is the attrition's
        self.assertEqual(self.watch.remarks(), [])
        self.see(at(61, 80))
        self.assertEqual(len(self.watch.remarks()), 1)

    def test_who_is_only_worn_down(self):
        def at(t, **hit):
            return view(t=t, units=[unit(1, 90, 90, hp=90, max_hp=100)], events=[self.hit(1, 90, 90, **hit)])
        self.see(at(5, a=-1, b=-1))
        self.assertEqual(self.watch.worn, {1: 5})
        self.see(at(9, a=1, b=7))                       # an enemy's hit since
        self.assertEqual(self.watch.worn, {})

    def test_lost_health_is_an_attack(self):
        def at(t, hp, wall=200, built=True, born=1, site=True):
            return view(t=t, units=[unit(1, 90, 90, hp=hp, max_hp=100, born=born)],
                        buildings=[dict(house(2005, 'Tower', 90, 80, built=built), hp=wall, max_hp=200)])
        self.assertEqual(self.see(at(0, 100)), [])
        self.assertEqual(self.see(at(1, 90)), [])                           # its event may come with the next view
        self.assertEqual(self.see(at(2, 90, wall=150)), [('attack', '1 Citizen under attack (attacker not seen) at '
                                                                    '(90, 90)')])
        self.assertEqual(self.see(at(3, 95, wall=160)), [('attack', 'Tower #2005 under attack (attacker not seen) at '
                                                                    '(90, 80)')])
        self.assertEqual(self.see(at(4, 40, wall=160, born=2)), [])         # healed, repaired; and another unit now
        self.assertEqual(self.see(at(5, 40, wall=100, built=False)), [])    # a site
        self.assertEqual(self.see(at(6, 40, wall=90, built=True)), [])      # it was one a second ago
        self.assertEqual(self.see(at(7, 40, wall=90, built=True)), [])

    def test_health_read_before_its_event_came(self):
        """The events are drained first and the health is read later: the event of a hit in between is in the next
        view, and says whether it was an attack."""
        def at(t, hp, *events):
            return view(t=t, units=[unit(1, 90, 90, hp=hp, max_hp=100)], events=events)
        for name, late, told in (('attrition', dict(a=-1, b=-1), []), ('own fire', dict(a=0, b=2), []),
                                 ('an enemy', dict(a=1, b=7), ['1 Citizen under attack (player 2) at (90, 90)'])):
            with self.subTest(name):
                self.watch = planwatch.Watch()
                self.assertEqual(self.see(at(0, 100)), [])
                self.assertEqual(self.see(at(1, 90)), [])
                self.assertEqual([text for _kind, text in self.see(at(2, 90, self.hit(1, 90, 90, **late)))], told)
                self.assertEqual(self.see(at(3, 90)), [])

    def test_a_hit_the_events_told_is_not_told_by_its_health_too(self):
        v = view(t=0, units=[unit(1, 90, 90, hp=100, max_hp=100)], events=[self.hit(1, 90, 90)])
        self.assertEqual(len(self.see(v)), 1)
        for t in (1, 5):                        # the hook tells one hit per victim in 5 s
            self.assertEqual(self.see(view(t=t, units=[unit(1, 90, 90, hp=90 - t, max_hp=100)])), [])
        self.assertEqual(self.see(view(t=9, units=[unit(1, 90, 90, hp=50, max_hp=100)])), [])
        self.assertEqual(len(self.see(view(t=10, units=[unit(1, 90, 90, hp=50, max_hp=100)]))), 1)


class ChangesTest(WatchCase):
    def test_a_city_lost_is_told_once(self):
        boston = {'index': 1, 'name': 'Boston', 'tx': 60, 'ty': 60, 'radius': 12}
        first = view()
        first.cities.append(boston)
        self.assertEqual(self.see(first), [])
        gone = dict(event('city', id=1, b=0), a=1)
        still = replace(view(t=1, events=[gone]), cities=list(first.cities), nations={2: 'Greeks'})
        self.assertEqual(self.see(still), [('now', 'Boston was lost to the Greeks')])
        self.assertEqual(self.see(view(t=2)), [])
        self.assertEqual(self.see(replace(view(t=3), cities=list(first.cities))), [])       # taken back
        self.assertEqual(self.see(view(t=4)), [('now', 'Boston was lost')])

    def test_a_city_renamed_is_not_lost(self):
        self.see(view())
        renamed = view(t=1)
        renamed.cities = [dict(c, name='New ' + c['name']) for c in renamed.cities]
        self.assertEqual(self.see(renamed), [])
        self.assertEqual(self.see(replace(view(t=2), cities=[])), [('now', 'New Washington was lost')])

    def test_an_age_and_a_new_city(self):
        self.assertEqual(self.see(view(techs={'civic': 1})), [])
        later = view(t=1, techs={'civic': 2}, age_index=1)
        later.age = 'Classical'
        self.assertEqual(self.see(later), [('soon', 'Classical Age reached'),
                                           ('soon', 'Civic 2: you may found one more city')])
        self.assertEqual(self.see(replace(later, t=2)), [])

    def test_a_failed_order_and_an_empty_list_wake_once(self):
        self.assertEqual(self.see(view()), [])
        self.book.orders = [order(1, 'Farm'), order(2, 'Mine', 'under way')]
        self.assertEqual(self.see(view(t=1)), [])
        self.book.orders[0].state, self.book.orders[0].why = 'failed', 'site blocked'
        self.assertEqual(self.see(view(t=2)), [('soon', 'order 1 failed: Farm, site blocked')])
        self.book.orders[1].state = 'done'
        self.assertEqual(self.see(view(t=3)), [('soon', 'the order list is empty')])
        self.assertEqual(self.see(view(t=4)), [])
        self.book.orders.append(order(3, 'Farm'))
        self.see(view(t=5))
        self.book.orders[2].state = 'dropped'               # the agent emptied it
        self.assertEqual(self.see(view(t=6)), [])

    def test_rules(self):
        self.book.rules_on, self.book.said = {'work': {}}, {'work': Said()}
        self.assertEqual(self.see(view()), [])
        self.book.said['work'] = Said(stuck='no Citizen')
        self.assertEqual(self.see(view(t=1)), [('soon', 'rule work stuck: no Citizen')])
        self.assertEqual(self.see(view(t=2)), [])
        self.book._wakes = ['rule work switched off: KeyError']
        self.assertEqual(self.see(view(t=3)), [('soon', 'rule work switched off: KeyError')])

    def test_an_enemy_army_near_a_city(self):
        def at(t, n, x=30, military=True):
            return view(t=t, enemies=[{'who': 2, 'id': i, 'type': 'Hoplites', 'type_index': 0, 'x': x, 'y': 20,
                                       'military': military} for i in range(n)])
        self.assertEqual(self.see(at(0, 2)), [])
        self.assertEqual(self.see(at(1, 5, x=90)), [])
        self.assertEqual(self.see(at(2, 5, military=False)), [])
        self.assertEqual(self.see(at(3, 5)), [('soon', 'an enemy army near Washington: 5 Hoplites')])
        self.assertEqual(self.see(at(4, 6)), [])
        self.assertEqual(self.see(at(5, 0)), [])
        self.assertEqual(self.see(at(10, 5)), [])           # out of sight for a moment
        self.assertEqual(self.see(at(11, 0)), [])
        self.assertEqual(len(self.see(at(50, 5))), 1)

    def test_a_government_to_choose(self):
        ask = Ask(queue={2009: [{'name': 'Despotism', 'type': 1, 'kind': 'tech', 'ok': True, 'why': None},
                                {'name': 'Republic', 'type': 2, 'kind': 'tech', 'ok': False, 'why': WHY['pay']},
                                {'name': 'Monarchy', 'type': 3, 'kind': 'tech', 'ok': False, 'why': 'not yet'},
                                {'name': 'Patriot', 'type': 4, 'kind': 'unit', 'ok': True, 'why': None}]})

        def at(t, *houses):
            return [w.text for w in self.watch.offers(view(t=t, buildings=houses), ask)]
        self.assertEqual(at(0, house(2009, 'Senate', built=False)), [])
        self.assertEqual(at(1, house(2009, 'Senate')), ['a government can be chosen: Despotism, Republic'])
        self.assertEqual(at(60, house(2009, 'Senate')), [])


class WonderTest(WatchCase):
    def at(self, t, *wonders, **built):
        v = view(t=t)
        v.wonders, v.nations = list(wonders), {1: 'Romans', 2: 'Greeks', 3: 'Aztecs'}
        v.built_wonders = {int(k[1:]): who for k, who in built.items()}
        return v

    def test_rival_starts_your_wonder_wakes(self):
        mine = wonder(1, 10, 2031)
        self.assertEqual(self.see(self.at(0, mine)), [])
        started = [('soon', 'the Greeks started Pyramids, which you are building')]
        self.assertEqual(self.see(self.at(1, mine, wonder(2, 1))), started)
        self.assertEqual(self.see(self.at(2, mine, wonder(2, 2))), [])
        self.assertEqual(self.see(self.at(3, mine)), [])
        self.assertEqual(self.see(self.at(4, mine, wonder(2, 1))), [])      # by name, once

    def test_one_you_have_ordered(self):
        self.book.orders = [plan.Order(4, {'verb': 'build', 'type': 'pyramids', 'x': 1, 'y': 1}, 'pyramids')]
        self.see(self.at(0))
        self.assertEqual(self.see(self.at(1, wonder(3, 1))),
                         [('soon', 'the Aztecs started Pyramids, which you have ordered (order 4)')])

    def test_another_wonder_wakes_too(self):
        self.see(self.at(0))
        self.assertEqual(self.see(self.at(1, wonder(3, 1))),
                         [('soon', 'the Aztecs started Pyramids, which you are not building')])
        self.assertEqual(self.see(self.at(2, w526=3)),
                         [('soon', 'the Aztecs completed Pyramids, which you were not building')])
        self.assertEqual(self.watch.remarks(), [])

    def test_a_rival_completes_one(self):
        both = wonder(1, 10, 2031), wonder(2, 99)
        self.see(self.at(0, *both))
        self.assertEqual(self.see(self.at(1, w526=2)),
                         [('soon', 'the Greeks completed Pyramids, which you were building')])
        self.assertEqual(self.see(self.at(2, w526=2)), [])

    def test_what_stood_at_the_first_view_is_no_news(self):
        self.assertEqual(self.see(self.at(0, wonder(1, 10, 2031), wonder(2, 5), w527=3)), [])
        self.assertEqual(self.watch.remarks(), [])


if __name__ == '__main__':
    unittest.main()
