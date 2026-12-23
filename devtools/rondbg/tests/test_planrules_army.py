"""planrules_army.py: army and scout over a small hand-made View, and through the Book."""
import unittest

from _pack_fixtures import UNITS, Base, BookBase, house, offer, unit, view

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


class ListOrderTest(BookBase):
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
