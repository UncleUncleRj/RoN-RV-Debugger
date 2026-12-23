"""planstray.py: a paused building stays paused, though the game sends idle Citizens to unfinished sites itself."""
import unittest
from dataclasses import replace

from _pack_fixtures import BookBase, enemy, house, unit, view  # noqa: E402
import planreport  # noqa: E402
import planrule  # noqa: E402
import planwatch  # noqa: E402
import roster  # noqa: E402
from plan import Said  # noqa: E402

CITY, SITE = house(2000, 'Small City'), dict(house(2031, 'Granary', 22, 22, built=False), percent=45)
FARM = house(2040, 'Farm', 26, 22, room=1)
PAUSE = {'verb': 'pause-build', 'target': 2031}


def stray(oid=1, at=2031, **more):
    return unit(oid, idle=False, job='build', at=at, builds=(1, at), **more)


class Base(BookBase):
    def setUp(self):
        super().setUp()
        self.v = view(units=[unit(1), unit(2)], buildings=[CITY, SITE])

    def paused(self, *buildings):
        """The site was paused at t 0 and its builder stood idle at t 1."""
        self.v = replace(self.v, buildings=[CITY, SITE, *buildings])
        self.book.change(orders=[PAUSE])
        self.assertEqual(self.tick(replace(self.v, units=[stray(), unit(2, x=60)])), [{'verb': 'halt', 'ids': [1]}])
        self.tick(replace(self.v, t=1.0, units=[]))
        self.assertEqual(self.book.orders[0].state, 'done')

    def at(self, t, *units, kind='ok', **more):
        return self.tick(replace(self.v, t=float(t), units=list(units), **more), kind)


class StrayTest(Base):
    def test_whoever_the_game_sends_there_is_halted_as_often_as_it_takes(self):
        self.paused()
        sent = [t for t in range(2, 41) if self.at(t, stray())]
        self.assertEqual(sent, list(range(3, 41, 3)))
        self.assertEqual(self.at(60, stray(1), stray(7)), [{'verb': 'halt', 'ids': [1, 7]}])
        self.assertEqual((self.book.orders[0].state, self.book.paused_sites), ('done', {2031}))

    def test_he_gets_other_work_when_there_is_a_free_place(self):
        self.paused(FARM)
        self.assertEqual(self.at(5, stray(1), stray(7)), [{'verb': 'gather', 'ids': [1], 'target': 2040},
                                                         {'verb': 'halt', 'ids': [7]}])

    def test_a_place_that_is_full_far_from_safe_or_refused_is_none(self):
        self.paused(FARM)
        halt = [{'verb': 'halt', 'ids': [1]}]
        self.assertEqual(self.at(5, stray(), unit(3, idle=False, job='gather', at=2040)), halt)
        self.assertEqual(self.at(10, stray(), enemies=[enemy(27, 22)]), halt)
        self.assertEqual(self.at(15, stray(), kind='refused: no room')[0]['verb'], 'gather')
        self.assertEqual(self.at(20, stray()), halt)

    def test_one_who_cannot_gather_is_halted(self):
        self.paused(FARM)
        self.assertEqual(self.at(5, dict(stray(), type='Scout', type_index=0x45)), [{'verb': 'halt', 'ids': [1]}])

    def test_the_rule_work_does_not_fill_the_same_place(self):
        self.paused(FARM)
        self.book.change(rules=[{'rule': 'work', 'share': {'food': 1}}])
        sent = self.at(5, stray(1), unit(2))
        self.assertEqual([a['ids'] for a in sent if a['verb'] == 'gather'], [[1]])

    def test_one_who_has_it_further_down_his_queue_is_halted_when_he_gets_there(self):
        def queued(*sites):
            chain = [{'index': roster.BUILD_AT, 'walk': False, 'target': (1, s), 'point': None} for s in sites]
            read = {'chain': chain, 'inside': -1, 'inside_who': None, 'on_map': True, 'count': len(chain)}
            return unit(1, **roster.describe(0x32, read, 1, {2031: SITE, 2041: other}))
        other = house(2041, 'Temple', 30, 22, built=False)
        self.v = replace(self.v, buildings=[CITY, SITE, other])
        self.book.change(orders=[PAUSE])
        self.assertEqual(self.at(0, queued(2041, 2031)), [])
        self.assertEqual(self.at(5, queued(2041, 2031)), [])
        self.v = replace(self.v, buildings=[CITY, SITE, dict(other, built=True)])
        self.assertEqual(self.at(9, queued(2031)), [{'verb': 'halt', 'ids': [1]}])

    def test_nobody_is_halted_on_hold_and_on_a_pause_of_the_match(self):
        self.paused()
        self.book.change(hold=True)
        self.assertEqual(self.at(5, stray()), [])
        self.book.change(hold=False)
        v = replace(self.v, t=6.0, units=[stray()])
        self.assertEqual(self.book.tick(v, self.ask, barred=True), [])
        send, = self.book.tick(replace(v, t=7.0), self.ask)
        self.book.change(hold=True)
        self.assertEqual(self.book.ready(send), (None, 'on hold'))

    def test_an_order_for_the_site_ends_it(self):
        for direct in (True, False):
            with self.subTest(direct):
                self.setUp()
                self.paused()
                send, = self.book.tick(replace(self.v, t=5.0, units=[stray()]), self.ask)
                self.assertEqual(self.book.ready(send), (send, ''))
                if direct:
                    self.book.direct({9}, 5.0, site=2031)
                    self.assertEqual(self.book.ready(send), (None, 'the building is paused no more'))
                else:
                    self.book.change(orders=[{'verb': 'build', 'target': 2031, 'ids': [1]}])
                    self.assertEqual([a['verb'] for a in self.at(9, stray())], ['build'])
                self.assertEqual([self.at(t, stray()) for t in (12, 20, 30)], [[], [], []])

    def test_one_just_ordered_elsewhere_has_time_to_obey(self):
        self.paused()
        self.book.change(orders=[{'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}])
        self.assertEqual([a['verb'] for a in self.at(10, stray())], ['move'])
        self.assertEqual(self.at(12, stray()), [])
        self.book.direct({1}, 12.5)
        self.assertEqual(self.at(15, stray()), [])
        self.assertEqual(self.at(16, stray()), [{'verb': 'halt', 'ids': [1]}])

    def test_one_ordered_directly_since_the_tick_is_left_alone(self):
        self.paused()
        send, = self.book.tick(replace(self.v, t=5.0, units=[stray(1), stray(7)]), self.ask)
        self.book.direct({1}, 5.0)
        self.assertEqual(self.book.ready(send)[0].want.args['ids'], [7])
        self.book.direct({7}, 5.0)
        self.assertEqual(self.book.ready(send), (None, 'its units were ordered directly'))

    def test_it_wakes_nobody_and_the_report_goes_on_saying_paused(self):
        self.paused()
        watch, reporter = planwatch.Watch(), planreport.Reporter()
        watch.see(replace(self.v, t=2.0), self.book)
        for t in range(3, 30):
            v = replace(self.v, t=float(t), units=[stray()])
            self.tick(v)
            reporter.note(v, self.book)
            self.assertEqual(watch.see(v, self.book), [])
            self.assertIn('unfinished: Granary #2031 45%, paused', reporter.text(t, v, self.book))
        self.assertIn((None, 2031), self.book.sites())      # its percent is read though he builds

    def test_the_rules_do_not_take_him_for_its_builder(self):
        seen = []
        self.paused()
        self.book._rules['other'] = lambda v, ask, cfg, memo: seen.append(planrule.worked_on(v)) or Said()
        self.book.change(rules=[{'rule': 'other'}])
        self.at(5, stray(1), stray(2, at=2050))
        self.assertEqual(seen, [{2050}])


if __name__ == '__main__':
    unittest.main()
