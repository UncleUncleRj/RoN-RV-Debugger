"""planrules_army.py: army and scout over a small hand-made View, and through the Book."""
import unittest
from unittest import mock

from _pack_fixtures import BUILDINGS, UNITS, Base, BookBase, house, offer, unit, view

import plansites  # noqa: E402

BARRACKS = house(2000, 'Barracks', 36, 20)
MIX = {'mix': {'Hoplites': 2, 'Bowmen': 1}, 'to': 6}


class ArmyBase(Base):
    def setUp(self):
        super().setUp()
        self.ask.offers = {'Barracks': [offer('Hoplites', 'unit'), offer('Bowmen', 'unit'), offer('Scout', 'unit')]}


class ArmyTest(ArmyBase):
    def train(self, v, **settings):
        said = self.run_rule('army', v, **dict(MIX, **settings))
        return [(a['ids'][0], a['type']) for a in self.args(said) if a.get('verb') == 'train']

    def test_keeps_the_proportions(self):
        for have, wanted in (((), 'Hoplites'), (('Hoplites',), 'Bowmen'), (('Hoplites', 'Bowmen'), 'Hoplites'),
                             (('Hoplites',) * 4, 'Bowmen')):
            with self.subTest(have=have):
                self.memo.clear()
                units = [unit(i + 1, name) for i, name in enumerate(have)]
                self.assertEqual(self.train(view(units=units, buildings=[BARRACKS])), [(2000, wanted)])

    def test_stops_at_to_and_at_the_population_limit(self):
        full = [unit(i, 'Hoplites') for i in range(4)] + [unit(8, 'Bowmen'), unit(9, 'Bowmen')]
        self.assertEqual(self.train(view(units=full, buildings=[BARRACKS])), [])
        said = self.run_rule('army', view(buildings=[BARRACKS], pop=50), **MIX)
        self.assertEqual((said.wants, said.word), ([], '0 of 6, population limit'))

    def test_without_to_it_grows_with_the_ages(self):
        for age, to in ((0, 12), (1, 18), (6, 48)):
            said = self.run_rule('army', view(buildings=[BARRACKS], pop=50, age_index=age), mix={'Hoplites': 1})
            self.assertEqual(said.word, '0 of %d, population limit' % to)

    def test_counts_what_is_queued_and_at_most_two(self):
        barracks = lambda q: [house(2000, 'Barracks', queued=q)]       # noqa: E731
        for t, queued in ((0, 0), (1, 1)):
            said = self.run_rule('army', view(t=t, buildings=barracks(queued)), **MIX)
            self.reply(said, 'ok')
        self.assertEqual([a['type'] for a in self.args(said)], ['Bowmen'])
        said = self.run_rule('army', view(t=2, buildings=barracks(2)), **MIX)
        self.assertEqual((said.wants, said.word), ([], '0 of 6, the queues are full'))

    def test_the_next_one_follows_at_once(self):
        said = self.run_rule('army', view(buildings=[BARRACKS], units=[unit(1, 'Bowmen')]), mix={'Hoplites': 1}, to=6)
        self.reply(said, 'ok')
        self.assertEqual(self.train(view(t=1, buildings=[house(2000, 'Barracks', queued=1)]), mix={'Hoplites': 1}),
                         [(2000, 'Hoplites')])

    def test_each_type_is_asked_its_line_once_a_run(self):
        asked = []
        root = self.ask.root
        self.ask.root = lambda t: asked.append(t) or root(t)
        self.run_rule('army', view(units=[unit(i, 'Hoplites') for i in range(30)], buildings=[BARRACKS]), **MIX)
        self.assertLess(len(asked), 10)

    def test_a_line_name_means_the_current_upgrade(self):
        self.ask.offers['Barracks'][0] = offer('Phalanx', 'unit')
        units = [unit(1, 'Bowmen'), unit(2, 'Hoplites')]
        self.assertEqual(self.train(view(units=units, buildings=[BARRACKS])), [(2000, 'Phalanx')])

    def test_a_nations_own_unit_stands_for_the_one_it_replaces(self):
        self.ask.offers['Barracks'][0] = offer('Umpakati', 'unit')
        units = [unit(1, 'Bowmen'), unit(2, 'Umpakati')]
        self.assertEqual(self.train(view(units=units, buildings=[BARRACKS])), [(2000, 'Umpakati')])

    def test_one_training_and_no_money_for_the_next_is_not_stuck(self):
        v = lambda t: view(t=t, buildings=[house(2000, 'Barracks', queued=1)], treasury={'food': 0})   # noqa: E731
        self.run_rule('army', v(0.0), **MIX)
        late = self.run_rule('army', v(40.0), **MIX)
        self.assertEqual(late.stuck, '')
        self.assertIn('short of food', late.word)

    def test_a_building_going_up_is_one_that_is_coming(self):
        site = house(2000, 'Barracks', built=False)
        builder = unit(1, idle=False, job='build', builds=(1, 2000))
        v = lambda t: view(t=t, units=[builder], buildings=[site])       # noqa: E731
        self.run_rule('army', v(0.0), **MIX)
        late = self.run_rule('army', v(40.0), **MIX)
        self.assertEqual(late.stuck, '')
        self.assertIn('no building offers Hoplites now', late.word)

    def test_a_unit_not_offered_yet_waits_for_research(self):
        self.ask.buildable.remove('Barracks')
        v = lambda t: view(t=t, opening=True)                      # noqa: E731
        self.run_rule('army', v(0.0), **MIX)
        late = self.run_rule('army', v(40.0), **MIX)
        self.assertEqual(late.stuck, '')
        self.assertIn('waits for research', late.word)

    def test_the_population_limit_that_is_being_raised_is_not_stuck(self):
        v = lambda t: view(t=t, buildings=[BARRACKS], pop=50, pop_raised=True)      # noqa: E731
        self.run_rule('army', v(0.0), **MIX)
        late = self.run_rule('army', v(40.0), **MIX)
        self.assertEqual((late.stuck, late.word), ('', '0 of 6, population limit'))

    def test_rally_is_set_once_a_building(self):
        said = self.run_rule('army', view(buildings=[BARRACKS]), rally=[50, 40], **MIX)
        self.assertEqual(self.args(said)[0], {'verb': 'rally', 'ids': [2000], 'x': 50, 'y': 40})
        self.reply(said, 'ok')
        said = self.run_rule('army', view(t=1, buildings=[BARRACKS]), rally=[50, 40], **MIX)
        self.assertNotIn('rally', [a.get('verb') for a in self.args(said)])

    def test_new_units_join_the_group_once_and_nothing_else_is_ordered(self):
        old = unit(1, 'Hoplites')
        self.run_rule('army', view(units=[old], buildings=[BARRACKS]), group='main', **MIX)
        new = [old, unit(2, 'Hoplites'), unit(3, 'Bowmen', group='guard'), unit(4, 'Horse Archer'),
               unit(5, 'Hoplites', taken=True)]
        said = self.run_rule('army', view(t=1, units=new, buildings=[BARRACKS]), group='main', **MIX)
        joins = [a for a in self.args(said) if a.get('op') == 'group']
        self.assertEqual(joins, [{'op': 'group', 'name': 'main', 'ids': [2], 'add': True}])
        self.reply(said, 'ok')
        said = self.run_rule('army', view(t=2, units=new, buildings=[BARRACKS]), group='main', **MIX)
        self.assertEqual([a for a in self.args(said) if a.get('op') == 'group'], [])
        self.assertEqual({a.get('verb', a.get('op')) for a in self.args(said)} - {'train'}, set())

    def test_an_unknown_name(self):
        v = lambda t: view(t=t, buildings=[BARRACKS])       # noqa: E731
        self.run_rule('army', v(0.0), mix={'Dragons': 1})
        self.assertEqual(self.run_rule('army', v(30.0), mix={'Dragons': 1}).stuck, 'no unit type named Dragons')

    def test_no_building_offers_it(self):
        v = lambda t: view(t=t)       # noqa: E731
        self.run_rule('army', v(0.0), **MIX)
        self.assertEqual(self.run_rule('army', v(30.0), **MIX).stuck, 'no building offers Hoplites now')

    def test_a_refusing_game(self):
        sent, said = self.play('army', lambda t: view(t=t, buildings=[BARRACKS]), 60, 'final', **MIX)
        self.assertLessEqual(len(sent), 12)
        self.assertIn('the game refuses', said.stuck)


class ScoutTest(ArmyBase):
    def test_trains_one_only_when_none_lives_or_is_queued(self):
        said = self.run_rule('scout', view(buildings=[BARRACKS]))
        self.assertEqual(self.args(said), [{'verb': 'train', 'ids': [2000], 'type': 'Scout', 'count': 1}])
        self.reply(said, 'ok')
        queued = [house(2000, 'Barracks', queued=1)]
        for t in (1, 20):
            self.assertEqual(self.run_rule('scout', view(t=t, buildings=queued)).wants, [])
        explorer = [unit(7, 'Explorer')]
        said = self.run_rule('scout', view(t=30, units=explorer, buildings=[BARRACKS]))
        self.assertEqual([a['verb'] for a in self.args(said)], ['auto-explore'])

    def test_a_nations_own_scout_is_a_scout(self):
        said = self.run_rule('scout', view(units=[unit(7, 'Takohs')], buildings=[BARRACKS]))
        self.assertEqual([a['verb'] for a in self.args(said)], ['auto-explore'])

    def test_none_while_the_list_trains_one(self):
        said = self.run_rule('scout', view(buildings=[BARRACKS], training={UNITS['Explorer']}))
        self.assertEqual((said.wants, said.stuck), ([], ''))

    def test_auto_explore_once_a_scout(self):
        v = lambda t, oid: view(t=t, units=[unit(oid, 'Scout')])       # noqa: E731
        said = self.run_rule('scout', v(0, 7))
        self.assertEqual(self.args(said), [{'verb': 'auto-explore', 'ids': [7], 'on': True}])
        self.reply(said, 'ok')
        self.assertEqual(self.run_rule('scout', v(1, 7)).wants, [])
        self.assertEqual(len(self.run_rule('scout', v(2, 8)).wants), 1)

    def test_a_refusing_game(self):
        sent, said = self.play('scout', lambda t: view(t=t, units=[unit(7, 'Scout')]), 60, 'final')
        self.assertLessEqual(len(sent), 6)        # one every ten seconds
        sent, said = self.play('scout', lambda t: view(t=100 + t, buildings=[BARRACKS]), 60, 'final')
        self.assertLessEqual(len(sent), 6)
        self.assertEqual(said.stuck, 'the game refuses Scout')


class StuckForGoodTest(BookBase):
    def stuck(self, seconds=200, kind='ok', **more):
        """{rule: the first game second it was stuck}, against one view that stands still."""
        out = {}
        for t in range(seconds):
            self.tick(view(t=t, units=[unit(i) for i in range(1, 5)], **more), kind)
            out.update({(n, s.stuck): t for n, s in self.book.said.items() if s.stuck and (n, s.stuck) not in out})
        return out

    def test_a_building_never_offered_is_not_coming(self):
        self.ask.offers = {'Barracks': [offer('Hoplites', 'unit')]}
        self.ask.buildable = ['Barracks']
        self.book.change(rules=[{'rule': 'army', 'mix': {'Horse Archer': 1}}, {'rule': 'buildings'}])
        self.assertIn(('army', 'no building offers Horse Archer now'), self.stuck(buildings=[BARRACKS]))

    def test_a_type_the_game_ignores_is_not_coming_and_stays_stuck(self):
        self.book.change(rules=[{'rule': 'trade', 'sell_above': {'timber': 10}, 'buy_below': {}},
                                {'rule': 'buildings', 'types': ['Market']}])
        got = self.stuck(400, 'the engine: nothing')
        self.assertIn(('trade', 'no finished Market'), got)
        self.assertIn(('buildings', 'Market: the game ignores it, left out for this match'), got)

    def test_the_population_limit_with_no_military_technology_on_offer(self):
        for rule in ({'rule': 'pop-cap'}, {'rule': 'research'}):
            with self.subTest(rule['rule']):
                self.setUp()
                self.ask.offers = {'Barracks': [offer('Hoplites', 'unit')]}
                self.book.change(rules=[rule, {'rule': 'army', 'mix': {'Hoplites': 1}}])
                got = self.stuck(buildings=[BARRACKS, house(1000, 'Library')], pop=50)
                self.assertIn(('army', 'population limit'), got)

    def test_one_on_offer_but_not_paid_for_is_a_word(self):
        self.ask.offers = {'Barracks': [offer('Hoplites', 'unit')],
                           'Library': [offer('The Art of War', ok=False, why='too few resources')]}
        self.book.change(rules=[{'rule': 'pop-cap'}, {'rule': 'army', 'mix': {'Hoplites': 1}}])
        got = self.stuck(buildings=[BARRACKS, house(1000, 'Library')], pop=50, treasury={'food': 0})
        self.assertEqual(got, {})


class WhenItIsSaidTest(BookBase):
    """When a thing that is not there reads as stuck, with `research` on and always short of money for more."""
    LIBRARY = house(1000, 'Library')
    ARMY = {'rule': 'army', 'mix': {'Hoplites': 1}, 'to': 3}
    RIDERS = {'rule': 'army', 'mix': {'Horse Archer': 1}, 'to': 3}

    def setUp(self):
        super().setUp()
        self.ask.offers = {'Library': [offer('Written Word', cost={'food': 9999})],
                           'Barracks': [offer('Hoplites', 'unit')], 'Stable': []}
        self.t = 0

    def on(self, *rules, orders=()):
        self.book.change(rules=[{'rule': 'research'}, *rules], orders=list(orders))

    def until(self, end, buildings=(), kind='ok', **more):
        """Runs to game second `end` against a view that stands still: {rule: the stuck text} then."""
        while self.t <= end:
            self.tick(view(t=self.t, units=[unit(i) for i in range(1, 5)], buildings=[self.LIBRARY, *buildings], **more),
                      kind)
            self.t += 1
        return {n: s.stuck for n, s in self.book.said.items() if s.stuck}

    def said_at(self, second, name, text, *buildings, **more):
        """The text comes at `second` and not one before, and then stands."""
        self.assertEqual(self.until(second - 1, buildings, **more), {})
        self.assertEqual(self.until(second + 1, buildings, **more), {name: text})
        self.assertEqual(self.until(second + 200, buildings, **more), {name: text})

    def test_a_barracks_you_could_build_and_nobody_does(self):
        for rules in ([self.ARMY], [self.ARMY, {'rule': 'buildings', 'types': ['Temple']}]):
            with self.subTest(rules=len(rules)):
                self.setUp()
                self.on(*rules)
                self.said_at(30, 'army', 'no building offers Hoplites now', house(3000, 'Temple'))

    def test_a_barracks_that_is_no_help_to_a_unit_of_the_stable(self):
        self.on(self.RIDERS)
        self.said_at(30, 'army', 'no building offers Horse Archer now', BARRACKS)

    def test_a_scout_with_nothing_that_offers_it(self):
        self.on({'rule': 'scout'})
        self.said_at(30, 'scout', 'no building offers Scout now')

    def test_a_barracks_that_a_rule_or_an_order_will_put_up(self):
        for rules, orders in (([{'rule': 'buildings', 'types': ['Barracks']}], []),
                              ([], [{'verb': 'build', 'type': 'Barracks', 'x': 36, 'y': 20, 'within': 9999}])):
            with self.subTest(orders=len(orders)):
                self.setUp()
                self.ask.prices['Barracks'] = {'timber': 9999}
                self.on(self.ARMY, *rules, orders=orders)
                self.assertNotIn('army', self.until(100))

    def test_a_barracks_not_offered_yet(self):
        self.ask.buildable.remove('Barracks')
        self.on(self.ARMY)
        self.assertEqual(self.until(20), {})
        self.assertIn('waits for research', self.book.said['army'].word)
        self.said_at(600, 'army', 'no building offers Hoplites now')

    def test_a_building_that_stands_and_never_offers_the_unit(self):
        self.on(self.RIDERS)
        self.said_at(600, 'army', 'no building offers Horse Archer now', house(2001, 'Stable'))

    def test_a_later_building_of_the_line_stands_for_the_first(self):
        self.on(self.RIDERS)
        self.said_at(600, 'army', 'no building offers Horse Archer now', house(2001, 'Auto Plant'))
        self.setUp()
        self.ask.buildable.remove('Stable')             # the Auto Plant is what is offered now
        self.on(self.RIDERS)
        self.said_at(30, 'army', 'no building offers Horse Archer now', BARRACKS)

    def test_a_scout_the_barracks_never_offers(self):
        self.on({'rule': 'scout'})
        self.said_at(600, 'scout', 'no building offers Scout now', BARRACKS)

    def test_a_unit_shown_but_not_available(self):
        self.ask.offers['Barracks'] = [offer('Hoplites', 'unit', ok=False, why='not available to you yet')]
        self.on(self.ARMY)
        self.said_at(600, 'army', 'Hoplites: not available to you yet', BARRACKS)

    def test_other_rules_buildings_have_the_same_limits(self):
        self.on({'rule': 'scholars'})
        self.said_at(30, 'scholars', 'no finished University')
        self.setUp()
        self.ask.buildable.remove('University')
        self.on({'rule': 'scholars'}, {'rule': 'buildings', 'types': ['University']})
        self.assertEqual(self.until(599), {})
        self.assertEqual(self.until(601), {'scholars': 'no finished University',
                                           'buildings': 'the game does not offer University now'})

    def test_what_a_training_army_still_misses_is_said(self):
        """Losses keep the Barracks busy for good: the Stable nobody builds must not be hidden by that."""
        self.on({'rule': 'army', 'mix': {'Hoplites': 1, 'Horse Archer': 1}, 'to': 8})
        first = None
        for t in range(200):
            self.tick(view(t=t, units=[unit(1)], buildings=[self.LIBRARY, house(2000, 'Barracks', 36, 20,
                                                                                queued=t // 7 % 2)]))
            first = t if first is None and self.book.said['army'].stuck else first
            if first is not None:
                self.assertEqual(self.book.said['army'].stuck, 'no building offers Horse Archer now')
        self.assertEqual(first, 30)

    def test_an_army_that_is_complete_misses_no_building(self):
        self.on(dict(self.ARMY, mix={'Hoplites': 1, 'Horse Archer': 1}, to=4))
        for units, want in ((['Hoplites'] * 2 + ['Horse Archer'] * 2, ''), (['Hoplites'] * 4, ''),
                            (['Hoplites'] + ['Horse Archer'] * 2, ''),
                            (['Hoplites'] * 2 + ['Horse Archer'], 'no building offers Horse Archer now')):
            with self.subTest(units=units):
                for _ in range(40):
                    self.t += 1
                    self.tick(view(t=self.t, units=[unit(i + 1, n) for i, n in enumerate(units)], treasury={'food': 0},
                                   buildings=[self.LIBRARY, BARRACKS]))
                self.assertEqual(self.book.said['army'].stuck, want)

    def test_a_barracks_lost_after_a_normal_opening(self):
        self.on(self.ARMY)
        self.assertEqual(self.until(479, [house(2000, 'Barracks', 36, 20, queued=2)]), {})
        self.said_at(510, 'army', 'no building offers Hoplites now')

    def test_the_wait_starts_over_once_the_thing_was_there(self):
        self.ask.buildable.remove('Barracks')
        self.on(self.ARMY)
        self.assertEqual(self.until(400), {})
        self.assertEqual(self.until(410, [BARRACKS]), {})
        self.said_at(1011, 'army', 'no building offers Hoplites now')

    def test_a_hold_does_not_count(self):
        self.ask.buildable.remove('Barracks')
        self.on(self.ARMY)
        self.assertEqual(self.until(300), {})
        self.book.change(hold=True)
        self.until(1300)
        self.book.change(hold=False)
        self.assertEqual(self.until(1500), {})
        self.assertEqual(self.until(1601), {'army': 'no building offers Hoplites now'})

    def test_research_that_pauses_does_not_start_the_wait_over(self):
        self.ask.buildable.remove('Barracks')
        self.on(self.ARMY)
        self.assertEqual(self.until(400), {})
        library, self.ask.offers['Library'] = self.ask.offers['Library'], []
        self.assertEqual(self.until(410), {})
        self.ask.offers['Library'] = library
        self.said_at(600, 'army', 'no building offers Hoplites now')

    def test_the_last_city_lost_does_not_wait_for_research(self):
        self.ask.buildable = []
        self.on({'rule': 'citizens'})
        self.said_at(30, 'citizens', 'no finished City Center')

    def test_the_population_limit_behind_an_age_never_paid(self):
        self.ask.offers['Library'] = [offer('The Art of War', ok=False, why='not available to you yet'),
                                      offer('Classical Age', ok=False, why='too few resources', cost={'food': 9999})]
        self.on(self.ARMY)
        self.said_at(600, 'army', 'population limit', BARRACKS, pop=50)

    def test_a_population_limit_that_was_raised_is_a_new_one(self):
        self.ask.offers['Library'] = [offer('The Art of War', ok=False, why='too few resources', cost={'food': 9999})]
        self.on(self.ARMY)
        self.assertEqual(self.until(500, [BARRACKS], pop=50), {})
        self.assertEqual(self.until(1000, [BARRACKS], pop=75, pop_cap=75), {})

    def test_said_to_the_agent_once(self):
        import planwatch
        self.ask.buildable.remove('Barracks')
        self.on(self.ARMY)
        watch, wakes = planwatch.Watch(), []
        for end in range(1200):
            self.until(end)
            wakes += [(end, w.text) for w in watch._rules(self.book)]
        self.assertEqual(wakes, [(600, 'rule army stuck: no building offers Hoplites now')])


class ListOrderTest(BookBase):
    def test_a_fort_by_its_first_name_is_built_as_what_the_menu_holds(self):
        with mock.patch.dict(BUILDINGS, {'Fortress': 0x1BD}):
            self.ask.buildable.append('Fortress')
            self.ask.prices['Fortress'] = {'timber': 60}
            self.book.change(orders=[{'verb': 'build', 'type': 'Fort', 'x': 22, 'y': 22}])
            sent = self.tick(view(units=[unit(1)]))
            self.assertEqual([(a['type'], a['ids']) for a in sent], [('Fortress', [1])])
            self.assertIn('Fort (Fortress here)', self.book.orders[0].text)

    def test_the_menus_name_for_a_building(self):
        for name, menu, now in (('Fort', ['Fortress', 'Tower'], 'Fortress'), ('fort', ['Castle'], 'Castle'),
                                ('Castle', ['Fort'], 'Fort'), ('Fort', ['Fort', 'Castle'], None),
                                ('Fort', ['Tower'], None), ('Temple', ['Market'], None)):
            self.assertEqual(plansites.in_menu(name, menu), now, (name, menu))

    def test_an_order_by_the_generic_name_trains_the_nations_own_unit(self):
        self.ask.offers = {'Barracks': [offer('Umpakati', 'unit')]}
        self.book.change(orders=[{'verb': 'train', 'type': 'Hoplites'}])
        self.assertEqual([a['type'] for a in self.tick(view(buildings=[BARRACKS]))], ['Umpakati'])
        self.assertIn('Hoplites (Umpakati here)', self.book.orders[0].text)

    def test_an_order_for_a_later_form_is_not_given_the_earlier_one(self):
        self.ask.offers = {'Barracks': [offer('Hoplites', 'unit')]}
        self.book.change(orders=[{'verb': 'train', 'type': 'Phalanx'}])
        self.assertEqual(self.tick(view(buildings=[BARRACKS])), [])
        self.assertEqual(self.book.orders[0].args['type'], 'Phalanx')

    def test_a_take_by_the_generic_name_takes_the_nations_own_unit(self):
        self.book.change(orders=[{'verb': 'move', 'x': 1, 'y': 1, 'take': {'type': 'Hoplites'}}])
        self.assertEqual([a['ids'] for a in self.tick(view(units=[unit(1, 'Umpakati')]))], [[1]])
        self.assertIn('Hoplites (Umpakati here)', self.book.orders[0].text)


class BookTest(BookBase):
    def test_auto_explore_that_is_on_already_counts_as_done(self):
        self.book.change(rules=[{'rule': 'scout'}])
        v = lambda t: view(t=t, units=[unit(7, 'Scout')])       # noqa: E731
        self.assertEqual(len(self.tick(v(0), 'refused: auto explore already on: 7')), 1)
        for t in (11, 40, 80):
            self.assertEqual(self.tick(v(t)), [])
        self.assertEqual(self.book.said['scout'].stuck, '')

    def test_the_lists_scout_counts_as_queued(self):
        self.ask.offers = {'Barracks': [offer('Scout', 'unit')]}
        self.book.change(orders=[{'verb': 'train', 'type': 'Scout'}], rules=[{'rule': 'scout'}])
        self.assertEqual(len(self.tick(view(buildings=[BARRACKS]))), 1)
        self.assertEqual(self.tick(view(t=1, buildings=[house(2000, 'Barracks', 36, 20, queued=1)])), [])

    def test_two_rules_over_several_ticks(self):
        self.ask.offers = {'Barracks': [offer('Hoplites', 'unit'), offer('Scout', 'unit')]}
        self.book.change(rules=[{'rule': 'scout'}, {'rule': 'army', 'mix': {'Hoplites': 1}, 'to': 2}])
        empty = view(buildings=[BARRACKS])
        self.assertEqual([a['type'] for a in self.tick(empty)], ['Scout', 'Hoplites'])
        busy = house(2000, 'Barracks', queued=2)
        for t in (1, 2, 3):
            self.assertEqual(self.tick(view(t=t, buildings=[busy])), [])


if __name__ == '__main__':
    unittest.main()
