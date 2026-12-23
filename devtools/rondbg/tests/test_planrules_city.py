"""The rule `cities`: one more city as soon as the game allows it."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import planpick  # noqa: E402
from _pack_fixtures import Base, BookBase, enemy, house, unit, view  # noqa: E402

CITY = house(2000, 'Small City', room=None)
IDLE = [unit(i) for i in range(1, 7)]


class CitiesTest(Base):
    def setUp(self):
        super().setUp()
        self.ask.prices['Small City'] = {'food': 60, 'timber': 60}

    def said(self, **more):
        more.setdefault('units', IDLE)
        more.setdefault('buildings', [CITY])
        return self.run_rule('cities', view(**more))

    def test_founds_one_with_four_idle_citizens(self):
        said = self.said()
        self.assertEqual(self.args(said), [{'verb': 'build', 'ids': [1, 2, 3, 4], 'type': 'Small City', 'x': 60, 'y': 20}])
        self.assertEqual(said.wants[0].cost, {'food': 60, 'timber': 60})
        self.reply(said, 'ok')
        self.assertEqual(self.said(t=1.0).wants, [])                        # one at a time
        site = house(2009, 'Small City', 60, 20, built=False)
        busy = [dict(unit(1, idle=False, job='build'), builds=(1, 2009)), unit(2)]
        self.assertEqual(self.said(t=2.0, units=busy, buildings=[CITY, site]).wants, [])

    def test_with_nobody_idle_two_leave_their_work(self):
        at_work = [unit(i, idle=False, job='gather', gathers='food', at=5) for i in range(1, 7)]
        self.assertEqual(len(self.args(self.said(units=at_work))[0]['ids']), 2)

    def test_not_before_the_game_allows_it(self):
        self.ask.menu = lambda: [{'name': 'Small City', 'type': 0x19E, 'ok': False, 'why': planpick.WHY['other'], 'cost': {}}]
        said = self.play('cities', lambda t: view(t=t, units=IDLE, buildings=[CITY]), 60, 'ok')[1]
        self.assertEqual((said.wants, said.word, said.stuck), ([], '', ''))

    def test_its_price_is_kept_back_only_when_it_is_near(self):
        near = self.said(treasury={'timber': 40}, per_min={'timber': 60})
        self.assertEqual((len(near.wants), near.saves, near.word), (1, True, 'short of timber'))
        far = self.said(treasury={'timber': 10}, per_min={'timber': 60})
        self.assertEqual((far.wants, far.word), ([], 'short of timber'))

    def test_an_order_of_the_list_goes_first(self):
        self.assertEqual(self.said(planned={'Small City'}).wants, [])

    def test_one_the_agent_cancelled_is_not_put_up_again(self):
        gone = {'id': 9, 'type': 'Small City', 'type_index': 0x19E, 'x': 60, 'y': 20, 'city': 0, 'near': 0, 'freed': set()}
        self.assertEqual(self.said(cancelled=[gone]).wants, [])
        self.assertEqual(len(self.said(cancelled=[dict(gone, freed={'cities'})]).wants), 1)

    def test_a_site_nobody_builds_gets_citizens(self):
        site = house(2009, 'Small City', 60, 20, built=False)
        self.assertEqual(self.args(self.said(buildings=[CITY, site])), [{'verb': 'build', 'ids': [1, 2, 3, 4], 'target': 2009}])

    def test_a_refused_tile_is_passed_over_at_once(self):
        self.reply(self.said(), 'blocked')
        self.assertEqual([(a['x'], a['y']) for a in self.args(self.said(t=1.0))], [(20, 60)])

    def test_not_beside_an_enemy(self):
        said = self.said(enemies=[enemy(62, 22)])
        self.assertEqual([(a['x'], a['y']) for a in self.args(said)], [(20, 60)])

    def test_no_spot_is_told_after_a_while(self):
        self.ask.spots[None] = []
        at = lambda t: view(t=t, units=IDLE, buildings=[CITY])      # noqa: E731
        self.assertEqual(self.play('cities', at, 20, 'ok')[1].stuck, '')
        self.memo = {}
        self.assertIn('no spot near yours', self.play('cities', at, 40, 'ok')[1].stuck)


class OrderTest(BookBase):
    def test_an_order_for_one_needs_no_tile(self):
        self.ask.prices['Small City'] = {'food': 60}
        v = lambda t: view(t=t, units=IDLE, buildings=[CITY])      # noqa: E731
        order = {'verb': 'build', 'type': 'Small City'}
        self.assertEqual(self.book.change(orders=[order], rules=[{'rule': 'cities'}]), [])
        sent = self.book.tick(self.ask.see(v(0.0)), self.ask)
        self.assertEqual([(s.owner, s.want.args['x'], s.want.args['y']) for s in sent], [(1, 60, 20)])
        self.assertEqual(self.book.orders[0].text, 'Small City')
        self.book.answered(sent[0], {'ok': False, 'error': 'the site is blocked: BLOCKED_ROAD'}, v(0.0))
        again = self.book.tick(self.ask.see(v(1.0)), self.ask) + self.book.tick(self.ask.see(v(20.0)), self.ask)
        self.assertEqual([(s.owner, s.want.args['x'], s.want.args['y']) for s in again], [(1, 20, 60)])


class HelpTest(Base):
    """`work`: a Citizen with no place helps at a site, once the other rules have had their chance at it."""

    def full(self, t, *more, **said):
        self.ask.buildable = ['Temple']
        return view(t=t, units=[unit(i) for i in range(1, 7)], buildings=[CITY, *more], **said)

    def test_they_help_after_a_few_seconds(self):
        temple = house(2005, 'Temple', 24, 24, built=False)
        self.assertEqual(self.run_rule('work', self.full(0.0, temple)).wants, [])
        got = self.args(self.run_rule('work', self.full(4.0, temple)))
        self.assertEqual(got, [{'verb': 'build', 'ids': [1, 2, 3, 4, 5], 'target': 2005}])

    def test_not_at_a_paused_site_nor_a_wonder(self):
        temple = house(2005, 'Temple', 24, 24, built=False)
        wonder = [{'who': 1, 'name': 'Colosseum', 'type_index': 0x20E, 'id': 2005, 'percent': 3}]
        for more in ({'paused_sites': {2005}}, {'wonders': wonder}):
            self.memo = {}
            self.run_rule('work', self.full(0.0, temple, **more))
            self.assertEqual(self.run_rule('work', self.full(4.0, temple, **more)).wants, [])

    def test_several_with_nothing_to_do_are_told_of(self):
        said = self.play('work', self.full, 40, 'ok')[1]
        self.assertIn('idle Citizens, no place left in your cities', said.stuck)
        self.memo = {}
        two = lambda t: view(t=t, units=[unit(1), unit(2)], buildings=[CITY])       # noqa: E731
        self.assertNotIn('idle Citizens', self.play('work', two, 40, 'ok')[1].stuck)


if __name__ == '__main__':
    unittest.main()
