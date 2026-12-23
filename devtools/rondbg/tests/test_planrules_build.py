"""planrules_build.py: buildings, towers and repair over a small hand-made View, and through the Book."""
import unittest

from _pack_fixtures import Ask, Base, BookBase, enemy, house, offer, unit, view  # noqa: F401

import planrules  # noqa: E402

CITY = house(2000, 'Small City')


def town(*more, **kw):
    """Washington with these buildings beside its centre."""
    return [CITY] + [house(2001 + i, name, **kw) for i, name in enumerate(more)]


class PackTest(unittest.TestCase):
    def test_the_whole_pack(self):
        self.assertEqual(list(planrules.all_rules()), [
            'citizens', 'work', 'scholars', 'caravans', 'merchants', 'trade', 'builders', 'buildings', 'towers', 'repair',
            'recover', 'cities', 'research', 'upgrades', 'pop-cap', 'army', 'scout', 'defend', 'focus'])
        self.assertEqual({n for n, r in planrules.all_rules().items() if r.saves}, {'work', 'cities', 'research', 'pop-cap'})

    def test_defaults(self):
        self.assertEqual(planrules.check('buildings', {}), {'types': None, 'cities': 'all'})
        self.assertEqual(planrules.check('towers', {}), {'per': 1})
        self.assertEqual(planrules.check('army', {'mix': {'Hoplites': 2}}),
                         {'mix': {'Hoplites': 2}, 'to': None, 'rally': None, 'group': None})

    def test_odd_settings_are_refused(self):
        for name, settings in (
                ('buildings', {'types': []}), ('buildings', {'types': ['Pyramids']}), ('buildings', {'types': 'Market'}),
                ('buildings', {'cities': []}), ('buildings', {'cities': [1]}), ('towers', {'per': 0}),
                ('towers', {'per': -1}), ('towers', {'per': '2'}), ('repair', {'n': 1}),
                ('research', {'order': []}), ('research', {'order': 'science'}), ('research', {'order': [3]}),
                ('research', {'ages': 'no'}), ('upgrades', {'skip': 'Taxation'}), ('pop-cap', {'margin': -1}),
                ('army', {}), ('army', {'mix': {}}), ('army', {'mix': {'Hoplites': 0}}),
                ('army', {'mix': {'Hoplites': '2'}}), ('army', {'mix': ['Hoplites']}),
                ('army', {'mix': {'Hoplites': 1}, 'to': 0}), ('army', {'mix': {'Hoplites': 1}, 'rally': [1]}),
                ('army', {'mix': {'Hoplites': 1}, 'rally': [-1, 4]}), ('army', {'mix': {'Hoplites': 1}, 'group': 'a b'}),
                ('scout', {'x': 1})):
            with self.subTest(name=name, settings=settings):
                with self.assertRaises(ValueError) as caught:
                    planrules.check(name, settings)
                self.assertNotIn('\n', str(caught.exception))


class BuildingsTest(Base):
    def test_puts_up_the_next_one_in_order_in_the_circle(self):
        said = self.run_rule('buildings', view(units=[unit(1), unit(2)], buildings=town()))
        self.assertEqual(self.args(said), [{'verb': 'build', 'ids': [1, 2], 'type': 'Market', 'x': 22, 'y': 22}])
        self.assertEqual(said.wants[0].cost, {'timber': 60})
        said = self.run_rule('buildings', view(units=[unit(1)], buildings=town('Market', 'Temple')))
        self.assertEqual(said.wants[0].args['type'], 'Library')

    def test_unit_production_goes_outside(self):
        said = self.run_rule('buildings', view(units=[unit(1)], buildings=town()), types=['Barracks'])
        self.assertEqual((said.wants[0].args['x'], said.wants[0].args['y']), (36, 20))
        self.assertEqual(self.ask.asked_sites, [('Barracks', 0, True)])

    def test_a_barracks_outside_counts_for_its_city(self):
        v = view(units=[unit(1)], buildings=town() + [house(2010, 'Barracks', 36, 20, city=-1)])
        self.assertEqual(self.run_rule('buildings', v, types=['Barracks']).wants, [])

    def test_a_line_name_covers_its_upgrade(self):
        v = view(units=[unit(1)], buildings=town() + [house(2010, 'Auto Plant', 36, 20, city=-1)])
        self.assertEqual(self.run_rule('buildings', v, types=['Stable']).wants, [])
        self.ask.buildable = ['Auto Plant']
        said = self.run_rule('buildings', view(units=[unit(1)], buildings=town()), types=['Stable'])
        self.assertEqual(said.wants[0].args['type'], 'Auto Plant')

    def test_nothing_to_serve_is_skipped(self):
        helpers = ['Granary', 'Lumber Mill', 'Smelter']
        said = self.run_rule('buildings', view(units=[unit(1)], buildings=town()), types=helpers)
        self.assertEqual((said.wants, said.stuck), ([], ''))
        said = self.run_rule('buildings', view(units=[unit(1)], buildings=town("Woodcutter's Camp")), types=helpers)
        self.assertEqual(said.wants[0].args['type'], 'Lumber Mill')

    def test_one_at_a_time_a_city(self):
        builder = unit(3, idle=False, job='build', builds=(1, 2005))
        v = view(units=[unit(1, x=80, y=80), builder], cities=2,
                 buildings=town() + [house(2005, 'Market', built=False), house(2100, 'Small City', 80, 80, city=1)])
        said = self.run_rule('buildings', v)
        self.assertEqual([(a['type'], a['x']) for a in self.args(said)], [('Market', 82)])

    def test_more_at_a_time_for_idle_citizens(self):
        def sites(idle, going):
            builders = [unit(20 + i, idle=False, job='build', builds=(1, 2005 + i)) for i in range(going)]
            up = [house(2005 + i, n, built=False) for i, n in enumerate(('Market', 'Temple', 'Library')[:going])]
            v = view(units=[unit(i) for i in range(1, idle + 1)] + builders, buildings=town() + up)
            self.memo = {}
            return len(self.run_rule('buildings', v).wants)
        self.assertEqual([sites(1, 1), sites(2, 1), sites(2, 2), sites(4, 2), sites(9, 3)], [0, 1, 0, 1, 0])

    def test_a_city_short_of_money_while_another_builds_is_not_stuck(self):
        second = house(2100, 'Small City', 80, 80, city=1)
        site = house(2005, 'Market', 22, 22, built=False)
        builder = unit(2, idle=False, job='build', builds=(1, 2005))
        v = lambda t: view(t=t, units=[unit(1, x=80, y=80), builder], cities=2, treasury={'timber': 0},   # noqa: E731
                           buildings=[CITY, second, site])
        self.run_rule('buildings', v(0.0))
        late = self.run_rule('buildings', v(40.0))
        self.assertEqual((late.stuck, late.word), ('', 'short of timber'))

    def test_a_site_nobody_builds_gets_a_citizen_and_does_not_block(self):
        left = house(2005, 'Market', 22, 22, built=False)
        said = self.run_rule('buildings', view(units=[unit(1)], buildings=town() + [left]))
        self.assertEqual(self.args(said)[0], {'verb': 'build', 'ids': [1], 'target': 2005})
        self.reply(said, 'ok')
        builder = unit(1, idle=False, job='build', builds=(1, 2005))
        said = self.run_rule('buildings', view(t=10, units=[builder, unit(2)], buildings=town() + [left]))
        self.assertEqual(said.wants, [])

    def test_the_agents_wonder_neither_blocks_nor_is_joined(self):
        wonder = house(2005, 'Temple', 22, 22, built=False)
        wonder.update(type='Pyramids', type_index=0x200)
        said = self.run_rule('buildings', view(units=[unit(1)], buildings=town() + [wonder]), types=['Market'])
        self.assertEqual(said.wants[0].args['type'], 'Market')
        builder = unit(2, idle=False, job='build', builds=(1, 2005))
        said = self.run_rule('buildings', view(t=40, units=[unit(1), builder], buildings=town() + [wonder]),
                             types=['Market'])
        self.assertEqual(said.wants[0].args['type'], 'Market')

    def test_the_lists_own_site_is_not_joined(self):
        left = house(2005, 'Market', 22, 22, built=False)
        said = self.run_rule('buildings', view(units=[unit(1)], buildings=town() + [left], listed_sites={2005}),
                             types=['Market'])
        self.assertEqual(said.wants, [])

    def test_sites_lost_with_their_city_do_not_drop_the_type(self):
        both = [CITY, house(2100, 'Small City', 80, 80, city=1)]
        v = view(units=[unit(1), unit(2, x=80, y=80)], cities=2, buildings=both)
        for t in (0.0, 1.0):
            said = self.run_rule('buildings', view(t=t, units=v.units, cities=2, buildings=both), types=['Market'])
            self.reply(said, 'ok')
        said = self.run_rule('buildings', view(t=40, units=v.units, cities=0, buildings=[]), types=['Market'])
        self.assertNotIn('ignores', said.word)

    def test_one_senate_for_the_nation(self):
        v = view(units=[unit(1)], cities=2,
                 buildings=[CITY, house(2100, 'Small City', 80, 80, city=1), house(2101, 'Senate', 80, 80, city=1)])
        self.assertEqual(self.run_rule('buildings', v, types=['Senate']).wants, [])

    def test_only_the_cities_named(self):
        v = view(units=[unit(1)], cities=2, buildings=[CITY, house(2100, 'Small City', 80, 80, city=1)])
        said = self.run_rule('buildings', v, cities=['boston'])
        self.assertEqual([a['x'] for a in self.args(said)], [82])
        said = self.run_rule('buildings', v, cities=['Paris'])
        self.assertIn('no city of yours is named Paris', said.word)

    def test_waits_for_the_money(self):
        at = lambda t: view(t=t, units=[unit(1)], buildings=town(), treasury={'timber': 10})     # noqa: E731
        self.assertEqual(self.run_rule('buildings', at(0.0)).wants, [])
        late = self.run_rule('buildings', at(30.0))
        self.assertEqual((late.stuck, late.word), ('', 'short of timber'))

    def test_what_costs_none_of_the_food_kept_back_goes_ahead(self):
        self.ask.prices['Lumber Mill'] = {'food': 80}
        types = ['Lumber Mill', 'Smelter', 'Barracks']
        self.ask.prices['Smelter'] = {'food': 50, 'timber': 10}
        at = lambda **more: view(units=[unit(1)], treasury={'food': 90}, **more,      # noqa: E731
                                 buildings=town("Woodcutter's Camp", 'Mine'))
        said = self.run_rule('buildings', at(spoken={'food': 90}), types=types)
        self.assertEqual([a['type'] for a in self.args(said)], ['Barracks'])
        self.ask.prices['Barracks'] = {'food': 5, 'timber': 60}         # it would put the Lumber Mill off further
        self.assertEqual(self.run_rule('buildings', at(spoken={'food': 70}), types=types).wants, [])
        self.ask.prices['Barracks'] = {'timber': 60}
        self.ask.prices['Lumber Mill'] = {'food': 95}                   # nobody keeps the food back: it comes soon
        self.assertEqual(self.run_rule('buildings', at(), types=types).wants, [])

    def test_no_worker_near_an_enemy(self):
        v = view(units=[unit(1)], buildings=town(), enemies=[enemy(24, 24)])
        said = self.run_rule('buildings', v)
        self.assertEqual(said.wants, [])
        v = view(units=[unit(1, x=60, y=60), unit(2)], buildings=town(), enemies=[enemy(62, 62)])
        self.assertEqual(self.run_rule('buildings', v).wants[0].args['ids'], [2])

    def test_a_refusing_game_gets_few_sends_and_a_stuck_word(self):
        at = lambda t: view(t=t, units=[unit(1)], buildings=town())       # noqa: E731
        sent, said = self.play('buildings', at, 60, 'final', types=['Market'])
        self.assertLessEqual(len(sent), 3)
        self.assertEqual(said.stuck, 'the game refuses Market in Washington')

    def test_given_up_after_three_sites(self):
        at = lambda t: view(t=t, units=[unit(1)], buildings=town())       # noqa: E731
        sent, said = self.play('buildings', at, 100, 'blocked', types=['Market'])
        self.assertEqual([(a['x'], a['y']) for a in sent], [(22, 22), (24, 24), (26, 26)])
        self.assertEqual(said.stuck, 'the game refuses Market in Washington')

    def test_dropped_only_after_two_nothings_apart(self):
        v = lambda t: view(t=t, units=[unit(1)], buildings=town())       # noqa: E731
        first = self.run_rule('buildings', v(0.0), types=['Market', 'Temple'])
        self.reply(first, 'nothing')
        self.assertEqual(self.run_rule('buildings', v(1.0), types=['Market', 'Temple']).wants, [])
        turn = self.run_rule('buildings', v(11.0), types=['Market', 'Temple'])
        self.assertEqual(turn.wants[0].args['type'], 'Temple')                 # the next one's turn
        self.reply(turn, 'held')
        again = self.run_rule('buildings', v(22.0), types=['Market', 'Temple'])
        self.assertEqual(again.wants[0].args['type'], 'Market')
        self.reply(again, 'nothing')
        self.run_rule('buildings', v(33.0), types=['Market', 'Temple'])
        said = self.run_rule('buildings', v(44.0), types=['Market', 'Temple'])
        self.assertEqual(said.wants[0].args['type'], 'Temple')
        self.assertIn('Market: the game ignores it', said.word)

    def test_a_type_you_have_is_never_dropped(self):
        v = lambda t: view(t=t, units=[unit(1)], cities=2,      # noqa: E731
                           buildings=[CITY, house(2010, 'Market', 80, 80, city=1),
                                      house(2100, 'Small City', 80, 80, city=1)])
        for t in (0.0, 1.0, 11.0, 22.0, 33.0, 44.0):
            said = self.run_rule('buildings', v(t), types=['Market'], cities=['Washington'])
            self.reply(said, 'nothing')
        self.assertNotIn('ignores', said.word)
        self.assertNotIn('dead', self.memo)

    def test_a_paused_site_is_passed_over_and_counts_as_had(self):
        site = house(2005, 'Market', 22, 22, built=False)
        v = view(units=[unit(1)], buildings=[CITY, site], paused_sites={2005})
        said = self.run_rule('buildings', v, types=['Market', 'Temple'])
        self.assertEqual([(a['verb'], a.get('type')) for a in self.args(said)], [('build', 'Temple')])
        self.assertEqual(self.run_rule('buildings', v, types=['Market']).wants, [])

    def test_a_paused_site_is_not_on_its_way(self):
        rule, site = planrules.all_rules()['buildings'], house(2005, 'Market', 22, 22, built=False)
        v = view(buildings=[CITY, site])
        settings = {'types': ['Market', 'Temple']}
        self.assertEqual(rule.puts_up(settings, {}, v, self.ask), {'Market', 'Temple'})
        v.paused_sites = {2005}
        self.assertEqual(rule.puts_up(settings, {}, v, self.ask), {'Temple'})

    def test_a_held_send_is_no_failure(self):
        at = lambda t: view(t=t, units=[unit(1)], buildings=town())       # noqa: E731
        sent, said = self.play('buildings', at, 4, 'held', types=['Market'])
        self.assertEqual((len(sent), said.stuck), (4, ''))


class TowersTest(Base):
    def test_one_tower_a_city(self):
        said = self.run_rule('towers', view(units=[unit(1)], buildings=town()))
        self.assertEqual(said.wants[0].args['type'], 'Tower')
        self.assertEqual(self.run_rule('towers', view(units=[unit(1)], buildings=town('Keep'))).wants, [])
        said = self.run_rule('towers', view(units=[unit(1)], buildings=town('Tower')), per=2)
        self.assertEqual(said.wants[0].args['type'], 'Tower')

    def test_a_paused_tower_counts_and_holds_no_other_up(self):
        paused = {'buildings': [CITY, house(2005, 'Tower', 22, 22, built=False)], 'paused_sites': {2005}}
        self.assertEqual(self.run_rule('towers', view(units=[unit(1)], **paused)).wants, [])
        said = self.run_rule('towers', view(units=[unit(1)], **paused), per=2)
        self.assertEqual([a['verb'] + a['type'] for a in self.args(said)], ['buildTower'])


class RepairTest(Base):
    def test_the_most_damaged_first_two_citizens_at_most(self):
        v = view(units=[unit(1), unit(2), unit(3)],
                 buildings=[house(2001, 'Market', hp=90), house(2002, 'Temple', hp=20), house(2003, 'Mine', hp=50)])
        said = self.run_rule('repair', v)
        self.assertEqual([(a['verb'], a['target']) for a in self.args(said)], [('repair', 2002), ('repair', 2003)])
        self.assertEqual(said.word, '3 damaged')

    def test_those_on_repairs_count(self):
        v = view(units=[unit(1), unit(2, idle=False, job='repair', builds=(1, 2002)),
                        unit(3, idle=False, job='repair', builds=(1, 2002))], buildings=[house(2002, 'Temple', hp=20)])
        self.assertEqual(self.run_rule('repair', v).wants, [])

    def test_one_who_gathers_is_called_only_for_what_is_worn(self):
        busy = [unit(i, idle=False, job='gather', at=1) for i in (1, 2, 3)]
        self.assertEqual(self.run_rule('repair', view(units=busy, buildings=[house(2002, 'Temple', hp=90)])).wants, [])
        worn = self.run_rule('repair', view(units=busy, buildings=[house(2002, 'Temple', hp=20)]))
        self.assertEqual([(a['ids'], a['target']) for a in self.args(worn)], [([1], 2002)])

    def test_the_city_center_comes_first_and_calls_those_who_gather_near(self):
        busy = [unit(i, idle=False, job='gather', at=1) for i in range(1, 7)]
        far = unit(9, x=80, y=80, idle=False, job='gather', at=1)
        said = self.run_rule('repair', view(units=[far, *busy], buildings=[house(2002, 'Temple', hp=5),
                                                                           house(2000, 'Small City', hp=95)]))
        self.assertEqual([(a['ids'], a['target']) for a in self.args(said)], [([1, 2, 3, 4], 2000)])
        self.ask.see(view())
        on = [unit(i, idle=False, job='repair', builds=(1, 2000)) for i in (1, 2, 3, 4)]
        later = view(t=30, units=[*on, *busy[4:]], buildings=[house(2000, 'Small City', hp=95)])
        self.assertEqual(self.run_rule('repair', later).wants, [])

    def test_none_near_an_enemy_soldier_though_under_aircraft(self):
        temple = [house(2002, 'Temple', hp=20)]
        bomber = dict(enemy(21, 21), type='Bomber', cat=8)
        self.assertEqual(len(self.run_rule('repair', view(units=[unit(1)], buildings=temple, enemies=[bomber])).wants), 1)
        self.memo = {}
        near = view(units=[unit(1)], buildings=temple, enemies=[enemy(25, 25)])
        self.assertEqual(self.run_rule('repair', near).wants, [])
        site = view(units=[unit(1)], buildings=[house(2002, 'Temple', hp=20, built=False)])
        self.assertEqual(self.run_rule('repair', site).wants, [])

    def test_a_refusing_game(self):
        at = lambda t: view(t=t, units=[unit(1), unit(2)], buildings=[house(2002, 'Temple', hp=20)])    # noqa: E731
        sent, said = self.play('repair', at, 60, 'final')
        self.assertLessEqual(len(sent), 7)
        self.assertEqual(said.stuck, 'the game refuses a repair of Temple #2002')


class NoWorkerTest(Base):
    def test_damage_with_no_free_citizen_is_a_word(self):
        v = lambda t: view(t=t, units=[unit(1, idle=False, job='gather', at=1)],       # noqa: E731
                           buildings=[house(2002, 'Temple', hp=80)])
        self.run_rule('repair', v(0.0))
        late = self.run_rule('repair', v(40.0))
        self.assertEqual((late.stuck, late.word), ('', '1 damaged'))


class TurnTest(BookBase):
    def test_one_refusal_is_quiet_while_its_retry_waits_for_money_or_a_citizen(self):
        for case, more in (('money', {'treasury': {'timber': 0}}), ('citizen', {'units': []})):
            with self.subTest(case):
                self.setUp()
                self.book.change(rules=[{'rule': 'buildings', 'types': ['Market']}])
                self.assertEqual(len(self.tick(view(units=[unit(1)], buildings=town()), 'cannot pay for it')), 1)
                for t in range(1, 90):
                    self.tick(view(**dict({'units': [unit(1)]}, t=t, buildings=town(), **more))
                              if case == 'money' else view(t=t, buildings=town(), units=[]))
                self.assertEqual(self.book.said['buildings'].stuck, 'no Citizen free' if case == 'citizen' else '')

    def test_after_a_refusal_the_next_building_gets_its_turn(self):
        self.book.change(rules=[{'rule': 'buildings', 'types': ['Market', 'Temple', 'Library']}])
        sent = []
        for t in range(60):
            v = view(t=t, units=[unit(1)], buildings=town())
            for a in self.tick(v, 'cannot pay for it'):
                sent.append(a['type'])
        self.assertEqual(sent[:4], ['Market', 'Temple', 'Market', 'Library'])


class BookTest(BookBase):
    def test_a_build_is_not_repeated_and_two_rules_do_not_take_one_citizen(self):
        self.book.change(rules=[{'rule': 'buildings', 'types': ['Market']}, {'rule': 'repair'}])
        damaged = house(2002, 'Temple', hp=20)
        first = self.tick(view(units=[unit(1)], buildings=[CITY, damaged]))
        self.assertEqual([(a['verb'], a['ids']) for a in first], [('build', [1])])
        site = house(2005, 'Market', 22, 22, built=False)
        for t in (1, 2, 3):
            builder = unit(1, idle=False, job='build', builds=(1, 2005))
            self.assertEqual(self.tick(view(t=t, units=[builder], buildings=[CITY, damaged, site])), [])


if __name__ == '__main__':
    unittest.main()
