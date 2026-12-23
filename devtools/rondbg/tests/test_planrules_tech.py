"""planrules_tech.py: research, upgrades and pop-cap over a small hand-made View, and through the Book."""
import unittest

from _pack_fixtures import Base, BookBase, house, offer, unit, view

LIBRARY = house(2000, 'Library')
LINES = ('Written Word', 'Barter', 'City State', 'The Art of War')


class TechBase(Base):
    def setUp(self):
        super().setUp()
        self.ask.offers = {'Library': [offer(n) for n in LINES]}

    def next_research(self, v=None, **settings):
        said = self.run_rule('research', v or view(buildings=[LIBRARY]), **settings)
        return [a['type'] for a in self.args(said)]


class ResearchTest(TechBase):
    def test_takes_the_lines_in_turn(self):
        self.assertEqual(self.next_research(), ['Written Word'])
        self.ask.offers['Library'][0] = offer('Mathematics')
        self.assertEqual(self.next_research(), ['Barter'])

    def test_the_order_sent(self):
        self.assertEqual(self.next_research(order=['military', 'science']), ['The Art of War'])

    def test_named_technologies_first(self):
        self.ask.offers['Temple'] = [offer('Religion')]
        v = view(buildings=[LIBRARY, house(2001, 'Temple')])
        said = self.run_rule('research', v, order=['science', 'Religion'])
        self.assertEqual(self.args(said), [{'verb': 'research', 'ids': [2001], 'type': 'Religion'}])
        self.ask.states['Religion'] = 'done'
        self.assertEqual(self.next_research(v, order=['science', 'Religion']), ['Written Word'])

    def test_the_age_as_soon_as_it_is_offered(self):
        self.ask.offers['Library'].append(offer('Classical Age'))
        self.assertEqual(self.next_research(), ['Classical Age'])
        self.assertEqual(self.next_research(ages=False), ['Written Word'])
        self.ask.states['Classical Age'] = 'under way'
        self.assertEqual(self.next_research(), ['Written Word'])

    def test_one_line_at_a_time(self):
        said = self.run_rule('research', view(buildings=[LIBRARY]))
        self.reply(said, 'ok')
        self.assertEqual(self.next_research(view(t=1, buildings=[LIBRARY])), [])
        self.ask.states['Written Word'] = 'under way'
        said = self.run_rule('research', view(t=20, buildings=[LIBRARY]))
        self.assertEqual((said.wants, said.word, said.stuck), ([], 'Written Word under way', ''))
        self.ask.states['Written Word'] = 'done'
        self.ask.offers['Library'][0] = offer('Mathematics')
        self.assertEqual(self.next_research(view(t=40, buildings=[LIBRARY])), ['Barter'])

    def test_only_a_line_under_way_holds_the_lines(self):
        self.ask.offers['Library'].append(offer('Classical Age'))
        said = self.run_rule('research', view(buildings=[LIBRARY]))
        self.reply(said, 'ok')
        self.ask.states['Classical Age'] = 'under way'
        self.assertEqual(self.next_research(view(t=20, buildings=[LIBRARY])), ['Written Word'])

    def test_saves_for_what_it_cannot_pay_yet(self):
        self.ask.offers['Library'] = [offer(n, ok=False, why='too few resources', cost={'food': 90}) for n in LINES]
        v = view(buildings=[LIBRARY], treasury={'food': 60}, per_min={'food': 40})
        said = self.run_rule('research', v)
        self.assertEqual((said.saves, self.args(said)[0]['type']), (True, 'Written Word'))
        self.assertEqual((said.word, said.stuck), ('saving for Written Word', ''))

    def test_a_wait_without_end_lets_the_next_go_first(self):
        self.ask.offers['Library'][0] = offer('Written Word', ok=False, why='too few resources',
                                              cost={'knowledge': 90})
        v = view(buildings=[LIBRARY], treasury={'knowledge': 0}, per_min={'knowledge': 0, 'food': 40})
        said = self.run_rule('research', v)
        self.assertEqual([a['type'] for a in self.args(said)], ['Barter'])
        self.assertEqual(said.word, 'Barter ahead of Written Word (short of knowledge)')
        slow = view(buildings=[LIBRARY], treasury={'knowledge': 0}, per_min={'knowledge': 10})
        self.assertEqual(self.next_research(slow), ['Barter'])             # nine minutes away
        soon = view(buildings=[LIBRARY], treasury={'knowledge': 0}, per_min={'knowledge': 90})
        self.assertEqual(self.next_research(soon), ['Written Word'])

    def test_nothing_else_to_buy_is_not_claimed(self):
        self.ask.offers['Library'] = [offer('Written Word', ok=False, why='too few resources', cost={'knowledge': 9})]
        v = lambda t: view(t=t, buildings=[LIBRARY], treasury={'knowledge': 0}, per_min={'knowledge': 0})  # noqa: E731
        self.assertEqual(self.next_research(v(0.0)), [])
        self.assertEqual(self.run_rule('research', v(30.0)).stuck, 'Written Word: short of knowledge')

    def test_what_cannot_be_bought_says_why(self):
        self.ask.offers['Library'] = [offer('Classical Age', ok=False, why='cannot be queued now')]
        v = lambda t: view(t=t, buildings=[LIBRARY])       # noqa: E731
        said = self.run_rule('research', v(0.0))
        self.assertEqual((said.wants, said.word), ([], 'Classical Age: cannot be queued now'))
        self.assertEqual(self.run_rule('research', v(30.0)).stuck, 'Classical Age: cannot be queued now')

    def test_no_price_is_not_free(self):
        self.ask.offers['Library'] = [offer('Written Word', cost={})]
        self.assertEqual(self.next_research(), [])

    def test_no_library(self):
        self.run_rule('research', view())
        self.assertEqual(self.run_rule('research', view(t=30)).stuck, 'no finished Library')

    def test_a_full_library_gives_a_word(self):
        said = self.run_rule('research', view(buildings=[house(2000, 'Library', queued=2)]))
        self.assertEqual((said.wants, said.word), ([], 'the queues are full'))

    def test_a_refusing_game(self):
        sent, said = self.play('research', lambda t: view(t=t, buildings=[LIBRARY]), 60, 'final')
        self.assertLessEqual(len(sent), 6)
        self.assertIn('the game refuses', said.stuck)

    def test_dropped_after_two_nothings(self):
        sent, said = self.play('research', lambda t: view(t=t, buildings=[LIBRARY]), 120, 'nothing',
                               order=['science'])
        self.assertEqual(len(sent), 2)
        self.assertIn('Written Word: the game ignores it', said.word)


class UpgradesTest(Base):
    def setUp(self):
        super().setUp()
        self.ask.offers = {'Temple': [offer('Religion'), offer('Taxation')], 'Senate': [offer('Despotism')],
                           'Library': [offer('Written Word')],
                           'Barracks': [offer('Phalanx', 'upgrade'), offer('Hoplites', 'unit')]}
        self.town = [house(2001, 'Temple'), house(2002, 'Temple'), house(2003, 'Senate'), house(2004, 'Library'),
                     house(2005, 'Barracks')]

    def test_buys_what_finished_buildings_offer_never_a_government(self):
        said = self.run_rule('upgrades', view(buildings=self.town))
        self.assertEqual(self.args(said), [
            {'verb': 'research', 'ids': [2001], 'type': 'Religion'},
            {'verb': 'research', 'ids': [2002], 'type': 'Taxation'},
            {'verb': 'use', 'ids': [2005], 'button': 'upgrade to Phalanx'}])
        self.assertEqual(said.wake, '')

    def test_skip_and_unfinished(self):
        v = view(buildings=[house(2001, 'Temple'), house(2005, 'Barracks', built=False)])
        said = self.run_rule('upgrades', v, skip=['religion'])
        self.assertEqual([a['type'] for a in self.args(said)], ['Taxation'])

    def test_only_what_the_money_covers_and_no_claim(self):
        v = view(buildings=self.town, treasury={'food': 70})
        said = self.run_rule('upgrades', v)
        self.assertEqual((len(said.wants), said.saves), (1, False))

    def test_not_again_while_under_way(self):
        said = self.run_rule('upgrades', view(buildings=self.town))
        self.reply(said, 'ok')
        self.assertEqual(self.run_rule('upgrades', view(t=1, buildings=self.town)).wants, [])

    def test_a_refusing_game(self):
        sent, said = self.play('upgrades', lambda t: view(t=t, buildings=self.town), 60, 'final')
        self.assertLessEqual(len(sent), 18)
        self.assertIn('the game refuses', said.stuck)


class PopCapTest(TechBase):
    def test_within_the_margin_only(self):
        for pop, wanted in ((41, []), (42, ['The Art of War'])):
            said = self.run_rule('pop-cap', view(buildings=[LIBRARY], pop=pop))
            self.assertEqual([a['type'] for a in self.args(said)], wanted)
        self.assertTrue(said.saves)

    def test_margin(self):
        said = self.run_rule('pop-cap', view(buildings=[LIBRARY], pop=30), margin=20)
        self.assertEqual(len(said.wants), 1)

    def test_at_the_match_maximum_it_stops(self):
        said = self.run_rule('pop-cap', view(buildings=[LIBRARY], pop=48))
        self.reply(said, 'ok')
        self.ask.states['The Art of War'] = 'done'
        self.ask.offers['Library'][3] = offer('Mercenaries')
        said = self.run_rule('pop-cap', view(t=60, buildings=[LIBRARY], pop=50))
        self.assertEqual(said.wants, [])
        self.assertEqual(said.word, "the population limit is at the match's maximum")


class BookTest(BookBase):
    def test_research_saving_holds_back_buildings(self):
        self.ask.offers = {'Library': [offer('Written Word', ok=False, why='too few resources',
                                             cost={'timber': 120})]}
        self.book.change(rules=[{'rule': 'research'}, {'rule': 'buildings', 'types': ['Market']}])
        v = view(units=[unit(1)], buildings=[house(2009, 'Small City'), LIBRARY], treasury={'timber': 100},
                 per_min={'timber': 90})
        self.assertEqual(self.tick(v), [])
        self.assertEqual([c[1] for c in self.book.claims], [{'timber': 120}])
        v = view(t=1, units=[unit(1)], buildings=[house(2009, 'Small City'), LIBRARY], treasury={'timber': 190},
                 per_min={'timber': 90})
        self.assertEqual([a['verb'] for a in self.tick(v)], ['research', 'build'])
        self.ask.states['Written Word'] = 'under way'
        for t in (2, 3):
            later = self.tick(view(t=t, buildings=[LIBRARY]))
            self.assertEqual(later, [])


if __name__ == '__main__':
    unittest.main()
