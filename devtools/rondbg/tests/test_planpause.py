"""planpause.py: pause-build and cancel-build, the orders and rules around them, and the report's unfinished line."""
import unittest
from dataclasses import replace

from _game_fixtures import FakeSym  # noqa: F401,E402  (sets the path and the tests' own state)
import plan  # noqa: E402
import plancustom  # noqa: E402
import planreport  # noqa: E402
import planwatch  # noqa: E402
from plan import Said, Want  # noqa: E402
from planrule import Rule  # noqa: E402
import test_plan  # noqa: E402
from test_plan import builder, house, join, move, no, ok, unit, view  # noqa: E402


def granary(percent=45, built=False, oid=2031, x=20, y=20):
    return dict(house(oid, 'Granary', x, y, built=built), type_index=0x1A9, percent=percent)


def pause(**more):
    return dict({'verb': 'pause-build', 'target': 2031}, **more)


def cancel(**more):
    return dict({'verb': 'cancel-build', 'target': 2031}, **more)


class Base(test_plan.Base):
    def args(self, sends):
        return [s.want.args for s in sends]

    def building(self, *ids):
        """An order of the list under way whose Citizens build the Granary."""
        o, = self.add(join(ids=list(ids)))
        self.start(view(units=[unit(i) for i in ids], buildings=[granary()]))
        self.tick(view(t=1, units=[builder(i) for i in ids], buildings=[granary()]))
        self.assertEqual(o.state, 'under way')
        return o


class EntryTest(Base):
    def test_a_site_by_target_or_by_ids(self):
        a, b, c = self.add(pause(), {'verb': 'cancel-build', 'ids': ['#2031']}, pause(target='#2031'))
        self.assertEqual([(o.text, 'ids' in o.args) for o in (a, b, c)],
                         [('pause-build #2031', False), ('cancel-build #2031', False), ('pause-build #2031', False)])

    def test_what_is_refused(self):
        for entry in (pause(take={'count': 2}), pause(ids=[3]), pause(count=2), pause(target='Granary'),
                      {'verb': 'cancel-build'}, {'verb': 'pause-build', 'ids': [2031, 2032]}, cancel(x=1, y=2)):
            with self.subTest(entry):
                self.assertEqual(len(self.book.change(orders=[entry])), 1)

    def test_only_an_unfinished_building_of_yours(self):
        v = view(units=[unit(1)], buildings=[granary(built=True), granary(oid=2032)])
        self.tick(v)
        for target, why in ((2031, 'Granary #2031 is already finished'), (2099, 'no building of yours is #2099'),
                            ('2:2032', '#2032 is not yours')):
            for verb in ('pause-build', 'cancel-build'):
                self.assertEqual(self.book.change(orders=[{'verb': verb, 'target': target}]),
                                 ['order entry 1 not added: %s: %s' % (verb, why)])
        self.assertEqual(self.book.change(orders=[pause(target='1:2032')]), [])

    def test_a_site_that_is_none_when_its_turn_comes_fails_at_once(self):
        first, a, b = self.add(move([1]), pause(after='last'), cancel(target=2032, after=1))
        self.start(view(units=[unit(1)], buildings=[granary(), granary(oid=2032)]))
        self.assertEqual((a.state, b.state), ('waiting', 'waiting'))
        there = [granary(built=True), granary(oid=2032, x=40)]              # the number is another building's by now
        self.assertEqual(self.tick(view(t=1, units=[unit(1, 50, 50)], buildings=there)), [])
        self.assertEqual((a.state, a.why), ('failed', 'Granary #2031 is already finished'))
        self.assertEqual((b.state, b.why), ('failed', '#2032 is gone'))

    def test_they_are_no_orders_of_a_custom_rule(self):
        with self.assertRaisesRegex(plancustom.RunError, 'pause-build is for the list'):
            plancustom.Answer({'orders': [pause()]})

    def test_the_view_is_asked_for_their_percent(self):
        self.add(pause(), join(target=2040), join(target='2:2050'), cancel(target=2032, after=1))
        self.assertEqual(self.book.sites(), [(None, 2031), (2, 2050), (None, 2032)])


class PauseTest(Base):
    def test_every_builder_halts_whoever_sent_them(self):
        first = self.building(1)
        o, = self.add(pause())
        units = [builder(1), builder(2, 60, 60), unit(3), builder(4, at=2032)]
        v = view(t=2, units=units, buildings=[granary(), granary(oid=2032)])
        self.assertEqual(self.args(self.start(v)), [{'verb': 'halt', 'ids': [1, 2]}])
        self.assertEqual((o.state, o.text), ('under way', 'pause-build Granary #2031 at 45%'))
        self.assertEqual((first.state, first.why), ('dropped', 'paused at 45%'))
        self.assertEqual(self.book.paused_sites, {2031})
        self.assertEqual(self.tick(replace(v, t=3, units=[unit(1), unit(2)])), [])
        self.assertEqual(o.state, 'done')
        self.assertEqual(self.book.paused_sites, {2031})

    def test_a_site_nobody_builds_is_paused_without_a_send(self):
        o, = self.add(pause())
        v = view(units=[unit(1)], buildings=[granary(percent=None)])
        self.assertEqual(self.start(v), [])
        self.tick(replace(v, t=1))
        self.assertEqual((o.state, o.text, self.book.paused_sites), ('done', 'pause-build Granary #2031', {2031}))

    def test_those_who_go_on_are_halted_again_and_the_pause_stands(self):
        o, = self.add(pause())
        sent = [t for t in range(20) if self.start(view(t=t, units=[builder(1)], buildings=[granary()]))]
        self.assertEqual(sent, [0, 3, 6, 9, 12, 15, 18])
        self.assertEqual((o.state, o.text), ('done', 'pause-build Granary #2031 at 45%; the game sends Citizens back '
                                                     'there, and they are halted each time'))
        self.assertEqual(self.book.paused_sites, {2031})

    def test_a_site_finished_before_they_stopped(self):
        o, = self.add(pause())
        self.start(view(units=[builder(1)], buildings=[granary(99)]))
        self.tick(view(t=1, units=[unit(1)], buildings=[granary(built=True)]))
        self.assertEqual((o.state, o.text),
                         ('done', 'pause-build Granary #2031: finished before the pause took hold'))
        self.assertEqual(self.book.paused_sites, set())

    def test_citizens_sent_in_the_same_tick_halt_too(self):
        joined, o = self.add(join(ids=[1]), pause())
        sends = self.start(view(units=[unit(1), builder(2)], buildings=[granary()]))
        self.assertEqual(self.args(sends)[1], {'verb': 'halt', 'ids': [1, 2]})
        self.assertEqual((joined.state, o.state), ('dropped', 'under way'))

    def test_the_builders_go_to_the_next_site(self):
        self.building(1, 2)
        self.add(pause(), join(target=2040, take={'count': 2}, after='last'))
        sites = [granary(), granary(oid=2040, x=30)]
        self.start(view(t=2, units=[builder(1), builder(2)], buildings=sites))
        sends = self.start(view(t=3, units=[unit(1), unit(2)], buildings=sites))
        self.assertEqual([(a['verb'], a['target'], sorted(a['ids'])) for a in self.args(sends)],
                         [('build', 2040, [1, 2])])

    def test_joins_before_it_end_and_those_that_wait_stay(self):
        self.building(1)
        far, now, o, later, chained = self.add(move([5]), join(count=1), pause(), join(ids=[6], after=2),
                                               join(target=2099))
        v = view(t=2, units=[builder(1), unit(5), builder(6, at=2050)], buildings=[granary(), granary(oid=2099)])
        self.start(v)
        self.assertEqual((now.state, now.why), ('dropped', 'paused at 45%'))
        self.assertEqual((later.state, chained.state, far.state), ('waiting', 'waiting', 'under way'))

    def test_dropped_orders_wake_nobody(self):
        self.building(1)
        watch = planwatch.Watch()
        v = view(t=2, units=[builder(1)], buildings=[granary()])
        watch.see(v, self.book)
        self.add(pause(), move([1], after='last'))
        self.start(v)
        self.assertEqual(watch.see(replace(v, t=3), self.book), [])

    def test_a_refused_halt_is_looked_up_again(self):
        o, = self.add(pause())
        v = view(units=[builder(1)], buildings=[granary()])
        send, = self.tick(v)
        self.book.answered(send, no('refused: not your unit: 1'), v)
        self.assertEqual(o.state, 'waiting')
        self.assertEqual(self.args(self.tick(replace(v, t=1, units=[builder(2)]))), [{'verb': 'halt', 'ids': [2]}])

    def test_builders_ordered_away_since_the_tick_are_no_failure(self):
        o, = self.add(pause())
        v = view(units=[builder(1)], buildings=[granary()])
        send, = self.tick(v)
        self.book.direct({1}, 0)
        none, why = self.book.ready(send)
        self.assertIsNone(none)
        self.book.answered(send, {'ok': False, 'held': why}, v)
        self.assertEqual((o.state, self.book.paused_sites), ('waiting', set()))

    def test_a_hold_keeps_it_back(self):
        self.add(pause())
        self.book.change(hold=True)
        v = view(units=[builder(1)], buildings=[granary()])
        self.assertEqual(self.tick(v), [])
        self.book.change(hold=False)
        self.assertEqual(len(self.tick(replace(v, t=1))), 1)


class MarkTest(Base):
    """How long a site stays paused."""
    def setUp(self):
        super().setUp()
        self.o, = self.add(pause())
        self.idle = view(t=2, units=[unit(1)], buildings=[granary()])
        self.start(replace(self.idle, t=0, units=[builder(1)]))
        self.start(self.idle)
        self.assertEqual((self.o.state, self.book.paused_sites), ('done', {2031}))

    def test_it_survives_a_resync(self):
        self.book.tick(self.idle, self.ask, barred=True, gap=True)
        self.book.resync(self.idle, self.ask)
        self.assertEqual(self.book.paused_sites, {2031})

    def test_a_build_order_ends_it(self):
        self.add(join())
        send, = self.tick(self.idle)
        self.assertEqual(self.book.paused_sites, {2031})        # not before it went out
        self.book.answered(send, ok([1]), self.idle)
        self.assertEqual(self.book.paused_sites, set())

    def test_a_repair_that_builds_it_ends_it(self):
        self.add({'verb': 'repair', 'target': 2031, 'ids': [1]})
        self.start(self.idle)
        self.assertEqual(self.book.paused_sites, set())

    def test_a_direct_order_ends_it(self):
        self.book.direct({1}, 2)
        self.assertEqual(self.book.paused_sites, {2031})
        self.book.direct({1}, 2, site=2040)
        self.assertEqual(self.book.paused_sites, {2031})
        self.book.direct({1}, 2, site=2031)
        self.assertEqual(self.book.paused_sites, set())

    def test_finished_gone_or_another_building_by_its_number(self):
        for there in ([granary(built=True)], [], [granary(x=40)]):
            with self.subTest(there):
                self.setUp()
                self.tick(replace(self.idle, t=3, buildings=there))
                self.assertEqual(self.book.paused_sites, set())

    def test_builders_sent_while_it_stops_end_the_order(self):
        self.setUp()
        o, = self.add(pause())
        self.start(replace(self.idle, units=[builder(1)]))
        self.book.direct({3}, 2, site=2031)
        self.assertEqual((o.state, o.why, self.book.paused_sites), ('dropped', 'replaced by a direct order', set()))
        o, = self.add(pause())
        self.start(replace(self.idle, t=3, units=[builder(1), unit(4)]))
        joined, = self.add(join(ids=[4]))
        self.start(replace(self.idle, t=4, units=[builder(1), unit(4)]))
        self.assertEqual((o.state, o.why), ('dropped', 'replaced by %d' % joined.number))


class CancelTest(Base):
    def test_the_site_goes_and_the_text_has_the_percent(self):
        first = self.building(1)
        o, = self.add(cancel())
        v = view(t=2, units=[builder(1)], buildings=[granary()])
        self.assertEqual(self.args(self.start(v)), [{'verb': 'disband', 'ids': [2031], 'unfinished': True}])
        self.assertEqual((first.state, first.why), ('dropped', 'cancelled at 45%'))
        self.tick(replace(v, t=3))
        self.assertEqual(o.state, 'under way')
        self.tick(replace(v, t=4, units=[unit(1)], buildings=[]))
        self.assertEqual((o.state, o.text),
                         ('done', 'cancel-build Granary #2031 at 45%, the 55% not built is paid back'))
        self.assertEqual(self.book.paused_sites, set())

    def test_a_percent_not_known(self):
        o, = self.add(cancel())
        self.start(view(buildings=[granary(None)]))
        self.assertEqual(o.text, 'cancel-build Granary #2031, the part not built is paid back')

    def test_a_game_that_does_not_remove_it(self):
        o, = self.add(cancel())
        for t in range(31):
            self.start(view(t=t, buildings=[granary()]))
        self.assertEqual((o.state, o.why), ('failed', 'the game did not remove it'))

    def test_a_site_finished_first(self):
        o, = self.add(cancel())
        self.start(view(buildings=[granary()]))
        self.tick(view(t=1, buildings=[granary(built=True)]))
        self.assertEqual((o.state, o.why), ('failed', 'Granary #2031 was finished first'))

    def test_a_paused_site_can_be_cancelled(self):
        self.add(pause(), cancel(after='last'))
        self.start(view(units=[builder(1)], buildings=[granary()]))
        self.assertEqual(self.args(self.start(view(t=1, units=[unit(1)], buildings=[granary()])))[0]['verb'], 'disband')


class RulesViewTest(Base):
    """What a rule's view says of the sites, and that none can send anybody there."""
    def setUp(self):
        super().setUp()
        self.seen = []

        def rule(v, ask, settings, memo):
            self.seen.append(v.paused_sites)
            return Said([Want({'verb': 'build', 'ids': [7], 'target': 2031}, {}, 'a Citizen to #2031')])
        self.book = plan.Book({'rule': Rule(rule)})
        self.book.change(rules=[{'rule': 'rule'}])

    def test_from_the_tick_it_goes_out(self):
        for entry in (pause(), cancel()):
            with self.subTest(entry):
                self.setUp()
                self.add(entry)
                sends = self.start(view(units=[builder(1), unit(7)], buildings=[granary()]))
                self.assertEqual([s.owner for s in sends], [1])
                self.assertEqual(self.seen, [{2031}])

    def test_afterwards_the_rules_go_on(self):
        self.assertEqual([s.owner for s in self.start(view(units=[unit(7)], buildings=[granary()]))], ['rule'])
        self.assertEqual(self.seen, [set()])


class ReportTest(Base):
    def setUp(self):
        super().setUp()
        self.rep = planreport.Reporter()

    def lines(self, v, full=False):
        self.start(v)
        self.rep.note(v, self.book)
        text = self.rep.full(1, v, self.book, []) if full else self.rep.text(1, v, self.book)
        return [ln for ln in text.split('\n') if ln.startswith('unfinished: ')]

    def test_every_report_lists_them_the_paused_first(self):
        self.add(pause(target=2044))
        sites = [granary(10), dict(granary(45, oid=2044), type='Temple'), granary(None, oid=2050),
                 granary(built=True, oid=2051)]
        v = view(units=[unit(1)], buildings=sites)
        said = ['unfinished: Temple #2044 45%, paused | Granary #2031 10%, nobody builds it | Granary #2050, nobody '
                'builds it']
        for t in (0, 1, 2):
            self.assertEqual(self.lines(replace(v, t=t)), said)
        self.assertEqual(self.lines(replace(v, t=3), full=True), said)

    def test_not_one_somebody_builds_walks_to_or_was_just_sent_to(self):
        v = view(units=[builder(1), unit(2)], buildings=[granary(), granary(oid=2032)])
        self.add(join(target=2032, ids=[2]))
        self.assertEqual(self.lines(v), [])
        self.assertEqual(self.lines(replace(v, t=1, units=[unit(1), builder(2, at=2032)])),
                         ['unfinished: Granary #2031 45%, nobody builds it'])

    def test_it_is_no_news_and_gives_way_to_the_limit(self):
        many = [granary(oid=2000 + i) for i in range(200)]
        v = view(buildings=many)
        self.start(v)
        self.rep.note(v, self.book)
        for text, limit in ((self.rep.text(1, v, self.book), planreport.LIMIT),
                            (self.rep.full(1, v, self.book, []), planreport.FULL_LIMIT)):
            self.assertLessEqual(len(text), limit + len('\nnothing new'))
            self.assertIn('unfinished: ', text)
            self.assertIn('more left out', text)
        self.assertTrue(self.rep.text(2, view(buildings=many[:1]), self.book).endswith('nothing new'))

    def test_the_dropped_order_says_why(self):
        self.building(1)
        self.rep.text(1, view(t=1, buildings=[granary()]), self.book)
        self.add(pause())
        v = view(t=2, units=[builder(1)], buildings=[granary()])
        self.start(v)
        self.rep.note(v, self.book)
        self.assertIn('1 dropped: a Citizen to #2031, paused at 45%', self.rep.text(2, v, self.book))


if __name__ == '__main__':
    unittest.main()
