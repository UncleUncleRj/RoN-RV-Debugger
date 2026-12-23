"""planrules_tech.py: research, upgrades and pop-cap over a small hand-made View, and through the Book."""
import unittest

from _pack_fixtures import Base, BookBase, house, offer, unit, view

import plan  # noqa: E402
import planrules  # noqa: E402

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
        self.past_level_1()
        self.ask.offers['Library'].append(offer('Classical Age'))
        self.assertEqual(self.next_research(), ['Classical Age'])
        self.assertEqual(self.next_research(ages=False), ['The Art of War'])
        self.ask.states['Classical Age'] = 'under way'
        self.assertEqual(self.next_research(), ['The Art of War'])

    def past_level_1(self):
        """Science, Commerce and Civic at level 1: the Library offers only Military of the lines' first levels."""
        self.ask.offers['Library'] = [offer(n) for n in ('Mathematics', 'The Art of War')]

    def test_level_1_of_three_lines_comes_before_the_first_age(self):
        self.ask.offers['Library'].append(offer('Classical Age'))
        for name in ('Written Word', 'Barter', 'City State'):
            self.assertEqual(self.next_research(), [name])
            self.ask.states[name] = 'done'
        self.assertEqual(self.next_research(), ['Classical Age'])       # Military is the rule pop-cap's

    def test_only_the_lines_of_the_order_come_before_the_age(self):
        self.ask.offers['Library'].append(offer('Classical Age'))
        self.assertEqual(self.next_research(order=['military']), ['Classical Age'])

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
        self.past_level_1()
        self.ask.offers['Library'].append(offer('Classical Age'))
        said = self.run_rule('research', view(buildings=[LIBRARY]))
        self.reply(said, 'ok')
        self.ask.states['Classical Age'] = 'under way'
        self.assertEqual(self.next_research(view(t=20, buildings=[LIBRARY])), ['The Art of War'])

    def test_a_research_under_way_is_not_stuck(self):
        self.ask.offers['Library'] = [offer('Written Word', ok=False, why='being researched'),
                                      offer('Classical Age', ok=False, why='not available to you yet')]
        self.ask.states['Written Word'] = 'under way'
        v = lambda t: view(t=t, buildings=[LIBRARY])       # noqa: E731
        self.run_rule('research', v(0.0))
        late = self.run_rule('research', v(60.0))
        self.assertEqual((late.stuck, late.word), ('', 'Written Word under way'))

    def test_a_library_going_up_is_one_that_is_coming(self):
        site = house(2000, 'Library', built=False)
        v = lambda t: view(t=t, buildings=[site], units=[unit(1, idle=False, job='build', builds=(1, 2000))])  # noqa
        self.run_rule('research', v(0.0))
        self.assertEqual(self.run_rule('research', v(40.0)).stuck, '')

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

    def test_the_age_is_saved_for_though_its_food_comes_slowly(self):
        self.past_level_1()
        self.ask.offers['Library'].append(offer('Classical Age', ok=False, why='too few resources', cost={'food': 250}))
        poor = view(buildings=[LIBRARY], treasury={'food': 60}, per_min={'food': 40})      # nearly five minutes away
        for settings in ({}, {'ages': False, 'order': ['Classical Age', 'science']}):
            said = self.run_rule('research', poor, **settings)
            self.assertEqual(([a['type'] for a in self.args(said)], said.word),
                             (['Classical Age'], 'saving for Classical Age'))
        none = view(buildings=[LIBRARY], treasury={'food': 60}, per_min={'food': 0, 'timber': 40})
        self.assertEqual(self.next_research(none), ['The Art of War'])

    def test_an_age_too_far_off_lets_the_others_go_on(self):
        self.ask.offers['Library'].append(offer('Classical Age', ok=False, why='too few resources',
                                                cost={'food': 100, 'oil': 500}))
        trickle = view(buildings=[LIBRARY], treasury={'oil': 0}, per_min={'food': 100, 'oil': 20})     # 25 minutes away
        self.assertEqual(self.next_research(trickle), ['Written Word'])

    def test_nothing_else_to_buy_is_not_claimed(self):
        self.ask.offers['Library'] = [offer('Written Word', ok=False, why='too few resources', cost={'knowledge': 9})]
        v = lambda t: view(t=t, buildings=[LIBRARY], treasury={'knowledge': 0}, per_min={'knowledge': 0})  # noqa: E731
        self.assertEqual(self.next_research(v(0.0)), [])
        late = self.run_rule('research', v(30.0))
        self.assertEqual((late.stuck, late.word), ('', 'Written Word: short of knowledge'))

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

    def test_presses_the_button_the_building_shows(self):
        named = dict(offer('Phalanx', 'upgrade'), button='type 217')
        self.ask.offers = {'Barracks': [named]}
        said = self.run_rule('upgrades', view(buildings=[house(2005, 'Barracks')]))
        self.assertEqual(self.args(said), [{'verb': 'use', 'ids': [2005], 'button': 'type 217'}])

    def test_a_refused_one_holds_up_none_of_the_others(self):
        self.ask.offers = {'Temple': [offer('Religion')], 'Barracks': [offer('Phalanx', 'upgrade')]}
        said = self.run_rule('upgrades', view(buildings=[house(2005, 'Barracks')]))
        self.reply(said, 'final')
        said = self.run_rule('upgrades', view(t=1, buildings=[house(2005, 'Barracks'), house(2001, 'Temple')]))
        self.assertEqual([a.get('type') for a in self.args(said)], ['Religion'])

    def test_a_city_grows_by_itself(self):
        self.ask.offers = {'Small City': [dict(offer('Phalanx', 'upgrade'), name='Large City', type=0x19F)]}
        self.assertEqual(self.run_rule('upgrades', view(buildings=[house(2000, 'Small City')])).wants, [])

    def test_a_wonder_is_the_agents_to_choose(self):
        self.ask.offers = {'Library': [dict(offer('Religion'), name='Colossus', type=0x210)]}
        self.assertEqual(self.run_rule('upgrades', view(buildings=[house(2004, 'Library')])).wants, [])

    def test_queues_that_are_full_are_a_word(self):
        full = [house(2005, 'Barracks', queued=2)]
        self.run_rule('upgrades', view(buildings=full))
        late = self.run_rule('upgrades', view(t=40, buildings=full))
        self.assertEqual((late.stuck, late.word), ('', 'the queues are full'))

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
        said = self.run_rule('pop-cap', view(t=100, buildings=[LIBRARY], pop=50))
        self.assertEqual(said.stuck, "the population limit is at the match's maximum")     # nothing raises it


class BookTest(BookBase):
    def test_research_and_pop_cap_buy_and_save_for_one_technology_once(self):
        lines = ('Written Word', 'The Art of War')
        for order in ([{'rule': 'research', 'order': ['military']}, {'rule': 'pop-cap', 'margin': 60}],
                      [{'rule': 'pop-cap', 'margin': 60}, {'rule': 'research', 'order': ['military']}]):
            with self.subTest(order=order[0]['rule']):
                self.setUp()
                self.ask.offers = {'Library': [offer(n) for n in lines]}
                self.book.change(rules=order)
                self.assertEqual([a['type'] for a in self.tick(view(buildings=[LIBRARY]))], ['The Art of War'])
                self.ask.states['The Art of War'] = 'under way'
                self.assertEqual(self.tick(view(t=1, buildings=[LIBRARY])), [])
                self.setUp()
                self.ask.offers = {'Library': [offer(n, ok=False, why='too few resources') for n in lines]}
                self.book.change(rules=order)
                for t in range(3):
                    self.assertEqual(self.tick(view(t=t, buildings=[LIBRARY], treasury={'food': 0},
                                                    per_min={'food': 90})), [])
                    self.assertEqual([c[1] for c in self.book.claims], [{'food': 60}])

    def test_the_lists_research_counts_as_under_way(self):
        self.ask.offers = {'Library': [offer('The Art of War')]}
        self.book.change(orders=[{'verb': 'research', 'type': 'The Art of War'}], rules=[{'rule': 'research'}])
        self.assertEqual(len(self.tick(view(buildings=[LIBRARY]))), 1)

    def test_the_book_tells_a_rule_whether_the_limit_is_being_raised(self):
        seen = []
        def look(v, ask, cfg, memo):
            seen.append(v.pop_raised)
            return plan.Said()
        cases = (([], [], False), ([{'rule': 'pop-cap'}], [], True),
                                    ([{'rule': 'research'}], [], True),
                                    ([{'rule': 'research', 'order': ['science']}], [], False),
                                    ([], [{'verb': 'research', 'type': 'The Art of War'}], True))
        for rules, orders, want in cases:
            book = plan.Book(dict(planrules.all_rules(), look=look))
            book.change(rules=rules + [{'rule': 'look'}], orders=orders)
            self.ask.offers = {'Library': [offer('The Art of War')]}
            self.ask.prices['The Art of War'] = {'food': 60}
            book.tick(self.ask.see(view(buildings=[LIBRARY])), self.ask)
            self.assertEqual(seen[-1], want, (rules, orders))
            if want:                                        # nothing raises it with no Military technology to have
                book = plan.Book(dict(planrules.all_rules(), look=look))
                book.change(rules=rules + [{'rule': 'look'}], orders=orders)
                self.ask.offers = {'Library': [offer('The Art of War', ok=False, why='not available to you yet')]}
                book.tick(self.ask.see(view(buildings=[LIBRARY])), self.ask)
                self.assertFalse(seen[-1], (rules, orders))

    def seen(self, field, rules, offers, orders=()):
        """What the rules' view holds in `field`, a second into a match with a Library and these offers."""
        out = []
        def look(v, ask, cfg, memo):
            out.append(getattr(v, field))
            return plan.Said()
        book = plan.Book(dict(planrules.all_rules(), look=look))
        book.change(rules=rules + [{'rule': 'look'}], orders=list(orders))
        self.ask.offers = {'Library': offers}
        book.tick(self.ask.see(view(buildings=[LIBRARY], treasury={'food': 0})), self.ask)
        return out[-1]

    def test_opening_while_research_has_something_to_buy(self):
        research = [{'rule': 'research'}]
        unpaid = [offer('Barter', ok=False, why='too few resources')]
        locked = [offer('Barter', ok=False, why='not available to you yet')]
        self.assertTrue(self.seen('opening', research, unpaid))
        self.assertTrue(self.seen('opening', research, [offer('Barter', ok=False, why='being researched')]))
        self.assertFalse(self.seen('opening', research, locked))        # it goes nowhere
        self.assertFalse(self.seen('opening', research, []))            # it is through
        self.assertFalse(self.seen('opening', [], unpaid))              # nothing researches

    def test_research_that_is_stuck_opens_nothing(self):
        self.book.change(rules=[{'rule': 'research'}, {'rule': 'scholars'}])
        self.ask.offers = {'Library': [offer('Barter', ok=False, why='cannot be queued now')]}
        for t in range(80):
            self.tick(view(t=t, buildings=[LIBRARY]))
        self.assertEqual(self.book.said['scholars'].stuck, 'no finished University')

    def test_a_military_level_behind_an_age_on_its_way_is_being_raised(self):
        locked = offer('The Art of War', ok=False, why='not available to you yet')
        age = offer('Classical Age', ok=False, why='too few resources')
        rules = [{'rule': 'pop-cap'}, {'rule': 'research'}]
        self.assertTrue(self.seen('pop_raised', rules, [locked, age]))
        self.assertFalse(self.seen('pop_raised', [{'rule': 'pop-cap'}], [locked, age]))         # nothing buys the age
        self.assertFalse(self.seen('pop_raised', [{'rule': 'pop-cap'}, {'rule': 'research', 'ages': False}],
                                   [locked, age]))

    def test_no_later_rule_eats_the_food_of_the_age(self):
        self.ask.offers = {'Library': [offer('Classical Age', ok=False, why='too few resources', cost={'food': 250})],
                           'Barracks': [offer('Hoplites', 'unit')]}
        self.book.change(rules=[{'rule': 'research'}, {'rule': 'army', 'mix': {'Hoplites': 1}}])
        v = view(buildings=[LIBRARY, house(2001, 'Barracks')], treasury={'food': 90}, per_min={'food': 40})
        self.assertEqual(self.tick(v), [])
        self.assertEqual([c[1] for c in self.book.claims], [{'food': 250}])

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
