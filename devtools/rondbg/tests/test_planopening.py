"""The opening of a real match (_opening_match.py) played by the rules and the order the guide starts with: no crowd of
idle Citizens, Science first, no order for what is locked. And the parts that make it so: the Library's next level, the
crews of `work`, a build of several, and an order for what is there already."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
import planask  # noqa: E402
import planpick  # noqa: E402
import planreport  # noqa: E402
import planrules  # noqa: E402
from _opening_match import LINES, RealOpening  # noqa: E402
from _pack_fixtures import Base, house, offer, unit, view  # noqa: E402
from orderwords import WHY  # noqa: E402
from test_plansoak_all import FIRST, START  # noqa: E402

CAMP = "Woodcutter's Camp"


def play(match, seconds, orders=FIRST, rules=START):
    """The Book after so many game seconds, and every stuck text there was."""
    book, stuck = plan.Book(planrules.all_rules()), set()
    assert book.change(rules=rules, orders=list(orders)) == []
    for _ in range(seconds):
        v = match.view_now()
        for s in book.tick(v, match):
            match.carry_out(s.want)             # an order for a locked building ends the test here
            book.answered(s, {'ok': True, 'data': {'lines': ['sent'], 'sent': s.want.args.get('ids') or []}}, v)
        stuck |= {(name, said.stuck) for name, said in book.said.items() if said.stuck}
        match.second()
    return book, stuck


class OpeningTest(unittest.TestCase):
    def test_the_first_five_minutes(self):
        match = RealOpening()
        _book, stuck = play(match, 300)
        told = match.told()
        self.assertEqual(stuck, set())
        citizens = [u for u in match.units.values() if u['type'] == 'Citizen']
        self.assertLessEqual(sum(u['idle'] for u in citizens), 2, told)     # one city has places for thirteen
        self.assertLessEqual(match.idle_s, 230, told)
        self.assertLessEqual(match.done_at.get('Written Word', 999), 75, told)
        camps = [b for b in match.buildings.values() if b['type'] == CAMP]
        self.assertEqual(len(camps), 2, told)
        self.assertEqual(match.cities_begun(), 2, told)
        self.assertGreaterEqual(match.gatherers('food') + match.gatherers('timber'), 11, told)  # others build that city

    def test_the_order_of_the_technologies(self):
        match = RealOpening()
        play(match, 600)
        first = {line: match.done_at.get(names[0], 9999) for line, names in LINES.items()}
        self.assertLess(first['Science'], first['Commerce'], match.told())
        self.assertLess(first['Commerce'], first['Civic'], match.told())
        self.assertLess(first['Civic'], match.done_at.get('Classical Age', 9999), match.told())    # the second city
        self.assertLess(first['Civic'], 300, match.told())

    def test_a_queue_of_builds_goes_up_together(self):
        match = RealOpening()
        match.units.update({i: unit(i) for i in range(5, 10)})
        match.stock.update(food=500, timber=500)
        book, _stuck = play(match, 2, orders=[{'verb': 'build', 'type': CAMP, 'city': 'Washington'},
                                             {'verb': 'build', 'type': 'Farm', 'city': 'Washington', 'count': 5}], rules=[])
        self.assertEqual([o.state for o in book.orders], ['under way'] * 6)
        self.assertEqual(sorted(b['type'] for b in match.buildings.values()), ['Farm'] * 5 + ['Small City', CAMP])
        self.assertEqual(sum(u['idle'] for u in match.units.values()), 0)

    def test_a_queue_with_just_too_little_waits_for_the_rest(self):
        match = RealOpening()               # five Farms are 40 to 56 timber, the real match refuses an unpaid one
        match.units.update({i: unit(i) for i in range(5, 10)})
        match.stock.update(timber=205)
        book, _stuck = play(match, 2, orders=[{'verb': 'build', 'type': 'Farm', 'city': 'Washington', 'count': 5}], rules=[])
        states = [o.state for o in book.orders]
        self.assertEqual((states.count('under way'), states.count('waiting')), (4, 1))


class LibraryTest(unittest.TestCase):
    def test_the_next_level_of_a_line_not_the_last(self):
        match = RealOpening()
        match.put('Library', 24, 16, 0)
        match.states.update({n: 'done' for n in ('Written Word', 'Barter', 'City State')})
        match.stock.update({r: 999 for r in match.stock})
        book, _stuck = play(match, 1, orders=(), rules=[{'rule': 'research'}])
        self.assertEqual(match.states.get('Classical Age'), 'under way')
        self.assertEqual(book.said['research'].stuck, '')

    def test_military_for_the_population_limit(self):
        match = RealOpening()
        match.put('Library', 24, 16, 0)
        match.pop_cap = 6
        match.stock.update({r: 999 for r in match.stock})
        play(match, 1, orders=(), rules=[{'rule': 'pop-cap'}])
        self.assertEqual(match.states, {'The Art of War': 'under way'})


class CrewTest(Base):
    def test_citizens_go_to_one_camp_then_to_the_next_building(self):
        said = self.run_rule('work', view(units=[unit(i) for i in range(6)]), share={'timber': 3, 'food': 1})
        self.assertEqual([(a['type'], len(a['ids'])) for a in self.args(said)], [(CAMP, 4), ('Farm', 1), ('Farm', 1)])
        self.assertEqual(len({(a['x'], a['y']) for a in self.args(said)}), 3)

    def test_they_join_a_camp_that_goes_up(self):
        busy = unit(1, idle=False, job='build', builds=(1, 2001))
        v = view(units=[busy] + [unit(i) for i in range(2, 5)], buildings=[house(2001, CAMP, built=False)])
        self.assertEqual(self.args(self.run_rule('work', v)), [{'verb': 'build', 'ids': [2, 3, 4], 'target': 2001}])

    def test_the_agents_own_site_keeps_the_crew_it_was_given(self):
        busy = unit(1, idle=False, job='build', builds=(1, 2001))
        v = view(units=[busy, unit(2)], buildings=[house(2001, CAMP, built=False)], listed_sites={2001})
        self.assertNotIn('target', self.args(self.run_rule('work', v))[0])

    def test_a_site_it_was_short_for_is_not_used_twice(self):
        self.ask.prices[CAMP] = {'food': 50}
        self.ask.offers.clear()
        poor = dict(per_min={'food': 60}, share={'timber': 1})
        share = poor.pop('share')
        self.run_rule('work', view(t=0.0, units=[unit(1)], treasury={'food': 0}, **poor), share=share)
        said = self.run_rule('work', view(t=1.0, units=[unit(1)], treasury={'food': 60}, **poor), share=share)
        first = self.args(said)[0]
        self.reply(said, 'ok')
        said = self.run_rule('work', view(t=2.0, units=[unit(i) for i in range(1, 8)], treasury={'food': 500}, **poor),
                             share=share)
        tiles = [(a['x'], a['y']) for a in self.args(said) if a['verb'] == 'build' and 'x' in a]
        self.assertTrue(tiles)
        self.assertNotIn((first['x'], first['y']), tiles)

    def test_two_sites_nobody_builds_get_one_citizen_each(self):
        left = [house(2001, 'Farm', built=False), house(2002, 'Farm', 26, 26, built=False)]
        said = self.run_rule('work', view(units=[unit(1), unit(2)], buildings=left))
        self.assertEqual(sorted(a['target'] for a in self.args(said)), [2001, 2002])

    def test_the_price_of_the_places_that_are_missing_is_kept_back(self):
        self.ask.prices[CAMP] = {'food': 50}
        v = view(units=[unit(i) for i in range(3)], treasury={'food': 10, 'timber': 10}, per_min={'food': 60, 'timber': 60})
        said = self.run_rule('work', v)
        self.assertTrue(said.saves)
        self.assertEqual([(w.text, w.cost) for w in said.wants], [(CAMP, {'food': 50})])      # places for all three
        said = self.run_rule('work', view(units=[unit(1)], treasury={'food': 0, 'timber': 0}))    # nothing comes in
        self.assertEqual(said.wants, [])


class TrainTest(Base):
    def test_no_more_citizens_while_three_have_nothing_to_do(self):
        self.ask.offers['Small City'] = [offer('Citizen', 'unit')]
        for idle, trains in ((2, True), (3, False)):
            v = view(units=[unit(i) for i in range(idle)], buildings=[house(2000, 'Small City')])
            said = self.run_rule('citizens', v)
            self.assertEqual((bool(said.wants), said.stuck), (trains, ''))
        self.assertIn('idle Citizens need places first', said.word)
        sent = view(units=[dict(unit(i), taken=True) for i in range(3)], buildings=[house(2000, 'Small City')])
        self.assertTrue(self.run_rule('citizens', sent).wants)          # `work` has just sent them


class OrderTest(Base):
    def book(self, *orders):
        book = plan.Book(planrules.all_rules())
        self.assertEqual(book.change(orders=list(orders)), [])
        return book

    def test_an_order_for_a_building_that_stands_is_done(self):
        self.ask.spots = {}
        book = self.book({'verb': 'build', 'type': 'Library', 'city': 'Washington'},
                         {'verb': 'build', 'type': 'Farm', 'city': 'Washington'})
        for built, state in ((False, 'waiting'), (True, 'done')):
            book.tick(self.ask.see(view(units=[unit(1)], buildings=[house(2001, 'Library', built=built),
                                                                    house(2002, 'Farm')])), self.ask)
            self.assertEqual([o.state for o in book.orders], [state, 'waiting'])        # a city takes several farms
        self.assertEqual(book.orders[0].why, planpick.STANDS)
        self.assertIn(planpick.STANDS, planreport._order_piece(book.orders[0], 4).why)

    def test_a_second_tower_is_never_there_already(self):
        self.ask.spots = {}
        book = self.book({'verb': 'build', 'type': 'Tower', 'city': 'Washington'})
        book.tick(self.ask.see(view(units=[unit(1)], buildings=[house(2001, 'Tower')])), self.ask)
        self.assertEqual(book.orders[0].state, 'waiting')

    def test_working_citizens_are_not_drawn_off_in_a_crew(self):
        for idle, crew in ((True, 4), (False, 2)):
            book = self.book({'verb': 'build', 'type': CAMP, 'city': 'Washington'})
            units = [unit(i, idle=idle, **({} if idle else {'job': 'gather', 'at': 2001})) for i in range(1, 7)]
            sent, = book.tick(self.ask.see(view(units=units, buildings=[house(2001, 'Farm')])), self.ask)
            self.assertEqual(len(sent.want.args['ids']), crew)

    def test_a_technology_you_have_is_done(self):
        self.ask.states['Written Word'], self.ask.prices['Written Word'] = 'done', {'timber': 80}
        book = self.book({'verb': 'research', 'type': 'Written Word'})
        book.tick(self.ask.see(view(buildings=[house(2001, 'Library')])), self.ask)
        self.assertEqual((book.orders[0].state, book.orders[0].why), ('done', WHY['researched']))

    def test_a_count_of_buildings(self):
        book = self.book({'verb': 'halt', 'ids': [1]},
                         {'verb': 'build', 'type': 'Farm', 'city': 'Washington', 'count': 3, 'after': 'last'})
        self.assertEqual([(o.text, o.after) for o in book.orders[1:]], [('Farm in Washington', 1)] * 3)
        for entry, why in (({'city': 'Boston', 'count': 11}, '1 to 10'), ({'city': 'Boston', 'count': 2, 'ids': [1]}, 'ids')):
            refused, = book.change(orders=[dict(entry, verb='build', type='Farm')])
            self.assertIn(why, refused)
        self.assertEqual(book.change(orders=[{'verb': 'build', 'type': 'Farm', 'x': 1, 'y': 1, 'count': 3}]), [])
        self.assertEqual(len(book.orders), 5)           # at a tile it is the Citizens, as ever


class MenuTest(unittest.TestCase):
    def test_locked_is_said_before_the_money(self):
        """planask.GameAsk.menu against a menu of one dimmed button that you cannot pay either."""
        class Daemon:
            _citizen_ids = staticmethod(lambda g, me: [1])
            _options_job = staticmethod(lambda g, me, groups, *more: {'groups': [{'entries': [
                {'type': 0x1A3, 'disabled': 1}, {'type': 0x1A1, 'disabled': 0}]}]})
            _button_name = staticmethod(lambda g, t: 'type %d' % t)

        class One(planask.GameAsk):
            def __init__(self):
                self.d = Daemon()

            def _me(self, g):
                return 1

            def _prices(self, g, types):
                return {t: ([0, 50, 0, 0, 0, 0], [0, 10, 0, 0, 0, 0]) for t in types}
        self.assertEqual([m['why'] for m in One()._menu(None)], [planpick.WHY['other'], planpick.WHY['pay']])


if __name__ == '__main__':
    unittest.main()
