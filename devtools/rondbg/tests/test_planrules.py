"""planrules.py and planrule.py: the economy rules of the pack over a small hand-made View, and through the Book."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
import planrules  # noqa: E402
from plan import View, Want  # noqa: E402
from units import FIRST_BUILDING_ID  # noqa: E402

CITY, FARM, CAMP, MINE, UNI, MARKET = 0x19E, 0x1A1, 0x1A2, 0x1A3, 0x1A4, 0x1B4
NAMES = {CITY: 'Small City', FARM: 'Farm', CAMP: "Woodcutter's Camp", MINE: 'Mine', UNI: 'University',
         MARKET: 'Market'}
UNIT_TYPES = {'Citizen': 0x32, 'Scholar': 0x34, 'Caravan': 0x3B, 'Armed Caravan': 0x3C, 'Merchant': 0x3D,
              'Hoplites': 0x60}
BUILD_TYPES = {'Farm': FARM, "Woodcutter's Camp": CAMP, 'Mine': MINE}
PRICES = {'Citizen': {'food': 40}, 'Scholar': {'wealth': 30}, 'Caravan': {'food': 10, 'timber': 30},
          'Armed Caravan': {'food': 10, 'timber': 30},
          'Merchant': {'timber': 30, 'wealth': 10}, 'Farm': {'timber': 50}, "Woodcutter's Camp": {'timber': 60},
          'Mine': {'timber': 70}}


def unit(oid, type='Citizen', x=20, y=20, idle=True, **more):
    return dict({'id': oid, 'type': type, 'type_index': UNIT_TYPES[type], 'x': x, 'y': y, 'military': False,
                 'hurt': False, 'idle': idle, 'orders': 0, 'inside': False, 'job': 'idle' if idle else 'other',
                 'at': None, 'target': None, 'goal': None, 'gathers': None, 'builds': None}, **more)


def worker(oid, at, resource='food', **more):
    return unit(oid, idle=False, job='gather', at=at, gathers=resource, **more)


def house(oid, kind, x=20, y=20, city=0, built=True, queued=0, room=None):
    return {'id': oid, 'type': NAMES[kind], 'type_index': kind, 'x': x, 'y': y, 'city': city, 'built': built,
            'queued': queued, 'room': room, 'hp': 100, 'max_hp': 100, 'hurt': False}


def center(oid=2000, x=20, y=20, city=0, **more):
    return house(oid, CITY, x, y, city, **more)


def enemy(x, y, military=True):
    return {'who': 2, 'id': 1, 'type': 'Hoplites', 'type_index': 0x60, 'x': x, 'y': y, 'military': military}


def view(t=0.0, units=(), buildings=(), goods=(), caravan_max=None, pop=10, pop_cap=50, treasury=None, cities=1,
         enemies=(), **more):
    rich = {r: 500 for r in ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')}
    places = [{'index': 0, 'name': 'Washington', 'tx': 20, 'ty': 20, 'radius': 12},
              {'index': 1, 'name': 'Boston', 'tx': 80, 'ty': 80, 'radius': 12}]
    return View(t=t, frame=int(t * 15), paused=False, me=1, age='Ancient', age_index=0,
                treasury=dict(rich if treasury is None else treasury), per_min={}, pop=pop, pop_cap=pop_cap, techs={},
                units=list(units), buildings=list(buildings), cities=places[:cities], goods=list(goods),
                caravan_max=caravan_max, enemies=list(enemies), events=[], **more)


class Ask(plan.Ask):
    def __init__(self):
        self.prices = dict(PRICES)
        self.spots = {0: [(22, 22), (24, 24), (26, 26)], 1: [(82, 82)]}
        self.offers = {CITY: ['Citizen'], UNI: ['Scholar'], MARKET: ['Caravan', 'Merchant']}
        self.buildable = ['Farm', "Woodcutter's Camp", 'Mine']
        self.dimmed = []
        self.cost = {}                  # resource -> wealth for one lot bought, 120 unless said
        self.untraded = []              # buttons the Market shows dimmed
        self.sites = []                 # (name, city, outside) asked of site()
        self.kinds = {}                 # building id -> type index, filled by the tests' views

    def see(self, v):
        self.kinds = {b['id']: b['type_index'] for b in v.buildings}
        return v

    def queueable(self, building_id):
        if building_id < FIRST_BUILDING_ID:
            return []
        return [{'name': n, 'type': UNIT_TYPES[n], 'kind': 'unit', 'ok': True, 'why': None, 'cost': {}}
                for n in self.offers.get(self.kinds.get(building_id), ())]

    def menu(self):
        return [{'name': n, 'type': BUILD_TYPES[n], 'ok': n not in self.dimmed,
                 'why': 'cannot be queued now' if n in self.dimmed else None, 'cost': {}} for n in self.buildable]

    def market(self, building_id):
        return {'%s %s' % (verb, r): {'price': self.cost.get(r, 120), 'ok': '%s %s' % (verb, r) not in self.untraded}
                for verb in ('buy', 'sell') for r in ('food', 'timber', 'metal', 'oil')}

    def site(self, name, city_index, outside=False, skip=()):
        skip = tuple(sorted((int(x), int(y)) for x, y in skip))       # GameAsk.site's own first line
        self.sites.append((name, city_index, outside))
        return next((s for s in self.spots.get(city_index, ())         # a footprint of 2 tiles
                     if not any(abs(s[0] - a) < 2 and abs(s[1] - b) < 2 for a, b in skip)), None)

    def price(self, name, verb):
        got = None if self.resolve(name, verb) is None else self.prices.get(name)
        return None if got is None else dict(got)

    def resolve(self, name, verb):
        return {'build': BUILD_TYPES, 'train': UNIT_TYPES, 'research': {}}[verb].get(name)


class Base(unittest.TestCase):
    def setUp(self):
        self.ask, self.memo = Ask(), {}

    def run_rule(self, name, v, **settings):
        self.ask.see(v)
        said = planrules.RULES[name](v, self.ask, settings, self.memo)
        self.memo.pop('replies', None)      # as the Book does after each run
        return said

    def args(self, said):
        return [w.args for w in said.wants]

    def stuck_after(self, name, at, **settings):
        """The stuck text once the same view has stood 30 game seconds."""
        first = self.run_rule(name, at(0.0), **settings)
        self.assertEqual((first.wants, first.stuck), ([], ''))
        late = self.run_rule(name, at(30.0), **settings)
        self.assertEqual(late.wants, [])
        return late.stuck

    def reply(self, said, kind):
        self.memo['replies'] = [(w, kind) for w in said.wants]

    def series(self, name, at, kind, seconds=60, **settings):
        """Run once a second, every want answered with `kind`: [(t, Said)]."""
        out = []
        for t in range(seconds):
            said = self.run_rule(name, at(float(t)), **settings)
            self.reply(said, kind)
            out.append((t, said))
        return out

    def sends(self, run):
        return [t for t, said in run if said.wants]

    def waits_after(self, name, at, **settings):
        """The word, with no stuck text, once the same view has stood 30 game seconds."""
        self.run_rule(name, at(0.0), **settings)
        late = self.run_rule(name, at(30.0), **settings)
        self.assertEqual((late.wants, late.stuck), ([], ''))
        return late.word

    def first_stuck(self, run):
        return next(((t, said.stuck) for t, said in run if said.stuck), None)


class CheckTest(unittest.TestCase):
    def test_the_pack_and_its_defaults(self):
        self.assertEqual(list(planrules.RULES), ['citizens', 'work', 'scholars', 'caravans', 'merchants', 'trade'])
        self.assertEqual(planrules.check('citizens', {}), {'to': 30})
        self.assertEqual(planrules.check('work', {'camps': 1}),
                         {'share': {'food': 3, 'timber': 3, 'metal': 2}, 'farms': 5, 'camps': 1})
        self.assertEqual(planrules.check('scholars', {}), {'per': 7})
        self.assertEqual([n for n, r in planrules.RULES.items() if r.saves], ['work'])

    def test_refusals_name_the_setting(self):
        for name, settings, words in (
                ('citizens', {'upto': 3}, 'unknown setting upto: citizens takes to'),
                ('caravans', {'to': 3}, 'unknown setting to: caravans takes none'),
                ('citizens', {'to': 'many'}, 'to is a whole number'),
                ('work', {'share': {'wealth': 1}}, 'share is {resource: number} of food, timber, metal'),
                ('work', {'share': {'food': 0}}, 'share needs a number above 0'),
                ('work', {'share': {}}, 'share needs a number above 0'),
                ('trade', {}, 'trade needs sell_above, buy_below'),
                ('trade', {'sell_above': {'timber': 100}, 'buy_below': {'timber': 300}},
                 'timber: sell_above must not be below buy_below'),
                ('nope', {}, 'there is no such rule')):
            with self.assertRaisesRegex(ValueError, words.replace('{', r'\{').replace('}', r'\}')):
                planrules.check(name, settings)

    def test_the_book_refuses_what_check_refuses(self):
        book = plan.Book(planrules.all_rules())
        refused = book.change(rules=[{'rule': 'trade'}, {'rule': 'citizens', 'to': 12}])
        self.assertEqual(refused, ['rule trade: trade needs sell_above, buy_below'])
        self.assertEqual(book.rules_on, {'citizens': {'to': 12}})


class CitizensTest(Base):
    def test_spreads_over_the_city_centers(self):
        v = view(units=[unit(1)], buildings=[center(2000, queued=1), center(2001, 80, 80, 1)], cities=2)
        said = self.run_rule('citizens', v)
        self.assertEqual([a['ids'] for a in self.args(said)], [[2001], [2000]])
        self.assertEqual(said.wants[0], Want({'verb': 'train', 'ids': [2001], 'type': 'Citizen', 'count': 1},
                                             {'food': 40}, 'Citizen'))
        self.assertEqual(said.word, '1 of 30')

    def test_never_past_two_a_building(self):
        said = self.run_rule('citizens', view(buildings=[center(queued=2)]))
        self.assertEqual((said.wants, said.stuck), ([], ''))

    def test_up_to_the_number_queued_ones_counted(self):
        v = view(units=[unit(1), unit(2)], buildings=[center(2000, queued=1), center(2001)])
        self.assertEqual(len(self.run_rule('citizens', v, to=4).wants), 1)
        done = self.run_rule('citizens', v, to=3)
        self.assertEqual((done.wants, done.word, done.stuck), ([], '', ''))

    def test_all_trained_says_so_while_the_population_has_room(self):
        men = [worker(i, 2001) for i in (1, 2, 3)]
        v = view(units=men, buildings=[center(2000)])
        self.assertEqual(self.run_rule('citizens', v, to=3).word, 'all 3 trained (`to` 3): a higher `to` trains more')
        full = view(units=men, buildings=[center(2000)], pop=48, pop_cap=50)
        self.assertEqual(self.run_rule('citizens', full, to=3).word, '')
        crew = view(units=men, buildings=[center(2000, queued=1)], crew_per=1)
        self.assertEqual(self.run_rule('citizens', crew, to=3).word, '')         # the builder is still in the queue
        self.assertEqual(self.run_rule('citizens', crew, to=2).word, 'all 3 trained (`to` 2): a higher `to` trains more')

    def test_all_trained_is_not_said_while_citizens_are_idle(self):
        v = view(units=[unit(1), unit(2), unit(3)], buildings=[center(2000)])
        self.assertNotIn('all 3 trained', self.run_rule('citizens', v, to=3).word)

    def test_population_limit(self):
        at = lambda t: view(t=t, buildings=[center()], pop=50, pop_cap=50)      # noqa: E731
        self.assertEqual(self.stuck_after('citizens', at), 'population limit')

    def test_short_of_food_counting_what_is_spoken_for(self):
        at = lambda t: view(t=t, buildings=[center()], treasury={'food': 100}, spoken={'food': 70})    # noqa: E731
        self.assertEqual(self.waits_after('citizens', at), '0 of 30, short of food')

    def test_waits_for_a_price(self):
        del self.ask.prices['Citizen']
        at = lambda t: view(t=t, buildings=[center()])      # noqa: E731
        self.assertEqual(self.stuck_after('citizens', at), 'the price of Citizen cannot be read')

    def test_no_city_center(self):
        self.assertEqual(self.stuck_after('citizens', lambda t: view(t=t)), 'no finished City Center')

    def test_a_type_the_game_ignores_twice_is_dropped(self):
        run = self.series('citizens', lambda t: view(t=t, buildings=[center()]), 'nothing')
        self.assertEqual(self.sends(run), [0, 10])
        self.assertEqual(run[-1][1].word, 'Citizen: the game ignores it, left out for this match')
        self.assertEqual(run[-1][1].stuck, run[-1][1].word)     # the agent's to put right

    def test_one_nothing_drops_nothing_and_ok_starts_over(self):
        at = lambda t: view(t=t, buildings=[center()])      # noqa: E731
        for t, kind in ((0, 'nothing'), (10, 'ok'), (20, 'nothing'), (30, 'ok')):
            said = self.run_rule('citizens', at(t))
            self.assertEqual(len(said.wants), 1)
            self.reply(said, kind)
        self.assertEqual(len(self.run_rule('citizens', at(40)).wants), 1)

    def test_two_buildings_ignored_in_one_tick_are_one_time(self):
        at = lambda t: view(t=t, buildings=[center(2000), center(2001)])        # noqa: E731
        said = self.run_rule('citizens', at(0))
        self.reply(said, 'nothing')
        self.assertEqual(len(self.run_rule('citizens', at(10)).wants), 2)

    def test_a_type_you_own_is_paused_not_dropped(self):
        run = self.series('citizens', lambda t: view(t=t, units=[unit(1)], buildings=[center()]), 'nothing')
        self.assertEqual(self.sends(run), [0, 10, 20, 30, 40, 50])
        self.assertEqual(self.first_stuck(run), (31, 'the game refuses Citizen'))
        self.assertNotIn('left out', run[-1][1].word)

    def test_every_refusal_pauses_and_a_lasting_one_is_stuck(self):
        for kind in ('pay', 'pop_cap', 'can_queue', 'package_full', 'unfinished', 'final'):
            self.memo = {}
            run = self.series('citizens', lambda t: view(t=t, buildings=[center()]), kind)
            self.assertEqual(self.sends(run), [0, 10, 20, 30, 40, 50], kind)
            self.assertEqual(self.first_stuck(run), (31, 'the game refuses Citizen'), kind)
            self.assertEqual({said.stuck for t, said in run if t > 31}, {'the game refuses Citizen'}, kind)

    def test_an_ok_ends_the_refusal(self):
        at = lambda t: view(t=t, buildings=[center()])      # noqa: E731
        self.series('citizens', at, 'final', 41)
        said = self.run_rule('citizens', at(50))
        self.reply(said, 'ok')
        self.assertEqual(self.run_rule('citizens', at(51)).stuck, '')

    def test_a_send_that_was_held_is_no_failure(self):
        v = view(buildings=[center()])
        for _ in range(3):
            said = self.run_rule('citizens', v)
            self.assertEqual(len(said.wants), 1)
            self.reply(said, 'held')

    def test_a_refusal_is_not_repeated_at_once(self):
        said = self.run_rule('citizens', view(buildings=[center()]))
        self.reply(said, 'final')
        self.assertEqual(self.run_rule('citizens', view(t=1, buildings=[center()])).wants, [])
        self.assertEqual(len(self.run_rule('citizens', view(t=11, buildings=[center()])).wants), 1)


class WorkTest(Base):
    def test_fills_places_by_share_nearest_first_own_city_first(self):
        farms = [house(2001, FARM, 30, 30, room=5), house(2002, FARM, 22, 22, room=5),
                 house(2003, FARM, 80, 80, city=1, room=5)]
        v = view(units=[unit(1), worker(9, 2001)], cities=2,
                 buildings=farms + [house(2004, CAMP, 25, 25, room=4), house(2005, MINE, 26, 26, room=4)])
        said = self.run_rule('work', v)
        self.assertEqual(self.args(said), [{'verb': 'gather', 'ids': [1], 'target': 2004}])     # timber has none
        v = view(units=[unit(1, x=81, y=81)], buildings=farms, cities=2)
        self.assertEqual(self.args(self.run_rule('work', v))[0]['target'], 2003)

    def test_several_idle_citizens_keep_the_proportions_and_the_room(self):
        v = view(units=[unit(i) for i in range(1, 5)],
                 buildings=[house(2001, FARM, room=1), house(2002, CAMP, room=2), house(2003, MINE, room=4)])
        got = [a['target'] for a in self.args(self.run_rule('work', v))]
        self.assertEqual(got, [2001, 2002, 2003, 2002])

    def test_a_paused_site_gets_nobody_and_holds_nothing_up(self):
        site, share = house(2001, FARM, 30, 30, built=False, room=1), {'food': 1}
        at = lambda t: view(t=t, units=[unit(1)], buildings=[center(), site], paused_sites={2001})     # noqa: E731
        said = self.run_rule('work', at(0), share=share)
        self.assertEqual([(a['verb'], a['type']) for a in self.args(said)], [('build', 'Farm')])
        self.assertEqual(self.run_rule('work', at(0), share=share, farms=1).wants, [])      # it counts as had
        self.assertEqual(self.stuck_after('work', at, share=share, farms=1), 'no free place and no site for another')

    def test_never_takes_a_working_or_held_citizen(self):
        v = view(units=[worker(1, 2001), unit(2, idle=False, job='move'), unit(3, taken=True)],
                 buildings=[house(2001, FARM, room=5)])
        said = self.run_rule('work', v)
        self.assertEqual((said.wants, said.word, said.stuck), ([], '', ''))

    def test_builds_the_next_gatherer_when_none_is_free(self):
        v = view(units=[unit(1), worker(9, 2001)], buildings=[center(), house(2001, FARM, room=1)])
        said = self.run_rule('work', v)
        self.assertEqual(said.wants, [Want({'verb': 'build', 'ids': [1], 'type': "Woodcutter's Camp", 'x': 22,
                                            'y': 22}, {'timber': 60}, "Woodcutter's Camp")])

    def test_a_camp_going_up_takes_the_next_ones(self):
        site = house(2001, CAMP, 22, 22, built=False, room=4)
        v = view(units=[unit(1), unit(2, idle=False, job='build', builds=(1, 2001))], buildings=[site])
        said = self.run_rule('work', v)
        self.assertEqual(self.args(said), [{'verb': 'build', 'ids': [1], 'target': 2001}])

    def test_joins_a_site_nobody_builds(self):
        v = view(units=[unit(1)], buildings=[house(2001, FARM, built=False, room=1)])
        self.assertEqual(self.args(self.run_rule('work', v)), [{'verb': 'build', 'ids': [1], 'target': 2001}])

    def test_five_farms_and_two_camps_a_city(self):
        full = [house(2000 + i, FARM, room=0) for i in range(5)]
        full += [house(2010 + i, CAMP, room=0) for i in range(2)]
        said = self.run_rule('work', view(units=[unit(1)], buildings=full))
        self.assertEqual(said.wants[0].args['type'], 'Mine')
        self.ask.spots = {}
        at = lambda t: view(t=t, units=[unit(1)], buildings=full)      # noqa: E731
        self.memo.clear()
        self.assertEqual(self.stuck_after('work', at), 'no free place and no site for another')

    def test_short_for_the_next_one(self):
        at = lambda t: view(t=t, units=[unit(1)], treasury={'timber': 10})      # noqa: E731
        self.assertEqual(self.waits_after('work', at), 'short of timber')

    def test_farm_is_dropped_when_the_game_ignores_it(self):
        v = view(units=[unit(1)])
        for t in (0, 10):
            said = self.run_rule('work', view(t=t, units=[unit(1)]))
            self.assertEqual(said.wants[0].args['type'], 'Farm')
            self.reply(said, 'nothing')
        said = self.run_rule('work', view(t=20, units=[unit(1)]))
        self.assertEqual(said.wants[0].args['type'], "Woodcutter's Camp")
        self.assertEqual(said.word, 'Farm: the game ignores it, left out for this match')

    def test_a_build_that_never_shows_twice_counts_as_ignored(self):
        for t in (0, 31):
            said = self.run_rule('work', view(t=t, units=[unit(1)]))
            self.assertEqual(said.wants[0].args['type'], 'Farm')
            self.reply(said, 'ok')
            self.assertNotIn('Farm', [a['type'] for a in self.args(self.run_rule('work', view(t=t + 1,
                                                                                             units=[unit(1)])))])
        said = self.run_rule('work', view(t=62, units=[unit(1)]))
        self.assertNotEqual(said.wants[0].args['type'], 'Farm')
        self.assertIn('Farm: the game ignores it', said.word)

    def test_a_refused_tile_and_place_are_not_tried_again_at_once(self):
        said = self.run_rule('work', view(units=[unit(1)]))
        self.reply(said, 'blocked')
        again = self.run_rule('work', view(t=11, units=[unit(1)]))
        self.assertNotEqual((again.wants[0].args['x'], again.wants[0].args['y']),
                            (said.wants[0].args['x'], said.wants[0].args['y']))
        farms = [house(2001, FARM, room=1), house(2002, FARM, 30, 30, room=1)]
        said = self.run_rule('work', view(t=20, units=[unit(1)], buildings=farms))
        self.reply(said, 'final')
        again = self.run_rule('work', view(t=21, units=[unit(2)], buildings=farms))
        self.assertEqual(again.wants[0].args['target'], 2002)

    def test_a_lasting_refusal_is_paused_and_stuck(self):
        for kind, at in (('pay', lambda t: view(t=t, units=[unit(1)])),
                         ('final', lambda t: view(t=t, units=[unit(1)],
                                                  buildings=[house(2000 + i, FARM, room=1) for i in range(1, 6)]))):
            self.memo, self.ask.spots = {}, {0: [(20 + 4 * i, 20) for i in range(12)]}
            run = self.series('work', at, kind)
            self.assertLess(len(self.sends(run)), 20, kind)
            self.assertTrue(all(run[t][1].stuck.startswith('the game refuses') for t in range(35, 60)), kind)

    def test_a_build_that_goes_well_ends_the_refusal(self):
        said = self.run_rule('work', view(units=[unit(1)]))
        self.reply(said, 'final')
        other = self.run_rule('work', view(t=1, units=[unit(2)]))
        self.assertEqual(other.wants[0].args['type'], "Woodcutter's Camp")
        self.reply(other, 'ok')
        self.run_rule('work', view(t=2, units=[unit(3)]))
        self.assertEqual(self.memo['refusing'], {})

    def test_a_dropped_type_is_no_longer_refused(self):
        for t in (0, 10):
            said = self.run_rule('work', view(t=t, units=[unit(1)]))
            self.reply(said, 'nothing')
        run = [self.run_rule('work', view(t=t, units=[unit(2)])) for t in range(20, 70, 5)]
        self.assertNotIn('the game refuses Farm', {said.stuck for said in run})

    def test_a_site_nobody_builds_or_will_does_not_silence_the_word(self):
        full = [house(2000 + i, FARM, room=0) for i in range(5)]
        full += [house(2010 + i, CAMP, room=0) for i in range(2)]
        left = house(2020, MINE, 75, 75, city=1, built=False, room=4)      # in the enemy's reach: nobody is sent
        foe = {'who': 2, 'id': 9, 'type': 'Hoplites', 'type_index': 0x60, 'x': 75, 'y': 75, 'military': True}
        self.ask.spots = {}
        def at(t):
            v = view(t=t, units=[unit(1)], buildings=full + [left], cities=2)
            v.enemies.append(foe)
            return v
        self.assertEqual(self.stuck_after('work', at), 'no free place and no site for another')

    def test_a_gatherer_not_offered_is_a_word_while_a_building_goes_up(self):
        self.ask.buildable = ['Farm']
        text = 'the game does not offer Mine now'
        builder = unit(2, idle=False, job='build', builds=(1, 2001))
        for site, builds, stuck in ((FARM, True, ''), (MARKET, True, ''), (FARM, False, text)):
            with self.subTest(site=site, builds=builds):
                self.memo = {}
                v = lambda t: view(t=t, units=[unit(1)] + [builder] * builds,      # noqa: E731
                                   buildings=[house(2001, site, built=not builds, room=0)])
                settings = {'share': {'metal': 1}}
                self.run_rule('work', v(0.0), **settings)
                self.assertEqual(self.run_rule('work', v(40.0), **settings).stuck, stuck)

    def test_waiting_for_a_site_is_not_stuck(self):
        self.ask.spots = {}
        sites = [house(2000 + i, k, 22 + 4 * i, 22, built=False, room=1) for i, k in enumerate((FARM, CAMP, MINE))]
        # each site with all the hands it takes
        builders = [unit(10 * i + n, idle=False, job='build', builds=(1, 2000 + i)) for i in range(3) for n in range(4)]
        at = lambda t: view(t=t, units=builders + [unit(99)], buildings=sites)      # noqa: E731
        self.assertEqual(self.stuck_after('work', at), '')

    def test_the_new_build_is_asked_for_inside_the_circle(self):
        self.run_rule('work', view(units=[unit(1)]))
        self.assertEqual(self.ask.sites, [('Farm', 0, False)])

    def test_no_citizen_is_sent_to_an_enemy(self):
        farms = [house(2001, FARM, 22, 22, room=1), house(2002, FARM, 60, 60, room=1)]
        said = self.run_rule('work', view(units=[unit(1)], buildings=farms, enemies=[enemy(24, 22)]))
        self.assertEqual(said.wants[0].args['target'], 2002)
        said = self.run_rule('work', view(units=[unit(1)], buildings=farms, enemies=[enemy(24, 22, False)]))
        self.assertEqual(said.wants[0].args['target'], 2001)
        site = [house(2001, FARM, 22, 22, built=False, room=1)]
        at = lambda t: view(t=t, units=[unit(1)], buildings=site, enemies=[enemy(24, 22)])      # noqa: E731
        self.ask.spots = {0: [(23, 23)]}
        self.memo = {}
        self.assertEqual(self.stuck_after('work', at), 'an enemy is near')

    def test_a_dimmed_button_is_not_sent(self):
        self.ask.dimmed = ['Farm']
        said = self.run_rule('work', view(units=[unit(1)]))
        self.assertEqual(said.wants[0].args['type'], "Woodcutter's Camp")

    def test_a_type_you_have_is_never_dropped(self):
        v = view(units=[unit(1), worker(9, 2001)], buildings=[house(2001, FARM, room=1)])
        for _ in range(3):
            said = self.run_rule('work', v)
            self.assertEqual(said.wants[0].args['type'], "Woodcutter's Camp")
            self.memo['replies'] = [(Want({'verb': 'build', 'type': 'Farm', 'x': 1, 'y': 1}, {}, 'Farm'), 'nothing')]
        self.assertEqual(said.word, '')


class ScholarsTest(Base):
    def test_fills_each_university_two_at_a_time(self):
        inside = [unit(i, 'Scholar', idle=False, job='gather', at=2001, inside=True) for i in range(1, 7)]
        v = view(units=inside, buildings=[house(2001, UNI, room=7), house(2002, UNI, room=7, queued=1),
                                          house(2003, UNI, room=7, queued=2)])
        said = self.run_rule('scholars', v)
        self.assertEqual([a['ids'] for a in self.args(said)], [[2002], [2001]])
        self.assertEqual(said.wants[0].args['type'], 'Scholar')
        self.assertEqual(said.word, '6 of 21')

    def test_per(self):
        said = self.run_rule('scholars', view(buildings=[house(2001, UNI, room=7, queued=1)]), per=1)
        self.assertEqual((said.wants, said.word, said.stuck), ([], '', ''))

    def test_at_the_population_limit(self):
        at = lambda t: view(t=t, buildings=[house(2001, UNI, room=7)], pop=50)      # noqa: E731
        self.assertEqual(self.stuck_after('scholars', at), 'population limit')

    def test_no_university(self):
        self.assertEqual(self.stuck_after('scholars', lambda t: view(t=t)), 'no finished University')


class CaravansTest(Base):
    def test_trains_up_to_the_maximum_and_never_past_it(self):
        v = view(units=[unit(1, 'Caravan')], buildings=[house(2001, MARKET)], caravan_max=2)
        said = self.run_rule('caravans', v)
        self.assertEqual(self.args(said), [{'verb': 'train', 'ids': [2001], 'type': 'Caravan', 'count': 1}])
        self.assertEqual(said.word, '1 of 2')
        for units, queued, maximum in (([unit(1, 'Caravan')], 1, 2), ([unit(1, 'Caravan')] * 2, 0, 2), ([], 0, 0)):
            said = self.run_rule('caravans', view(units=units, buildings=[house(2001, MARKET, queued=queued)],
                                                  caravan_max=maximum))
            self.assertEqual((said.wants, said.stuck), ([], ''))

    def test_a_unit_the_market_does_not_offer(self):
        self.ask.offers[MARKET] = []
        self.assertEqual(self.stuck_after('caravans', lambda t: view(t=t, buildings=[house(2001, MARKET)],
                                                                     caravan_max=1)),
                         'no building offers Caravan now')

    def test_a_market_offering_only_the_other_name(self):
        self.ask.offers[MARKET] = ['Armed Caravan']
        at = lambda t: view(t=t, buildings=[house(2001, MARKET)], caravan_max=2)     # noqa: E731
        self.assertEqual(self.args(self.run_rule('caravans', at(0)))[0]['type'], 'Armed Caravan')
        self.memo = {}
        run = self.series('caravans', at, 'nothing')
        self.assertEqual(self.sends(run), [0, 10])
        self.assertIn('Armed Caravan: the game ignores it', run[-1][1].word)

    def test_at_the_population_limit(self):
        at = lambda t: view(t=t, buildings=[house(2001, MARKET)], caravan_max=2, pop=50)     # noqa: E731
        self.assertEqual(self.stuck_after('caravans', at), 'population limit')

    def test_a_queue_is_told_only_when_it_has_not_moved_longer_than_any_training(self):
        for queued, cap, words in ((2, 4, 'the Market queue is full'), (2, 2, 'the Market queue is busy'),
                                   (1, 1, 'the Market queue is busy')):
            self.memo = {}
            run = [self.run_rule('caravans', view(t=t, buildings=[house(2001, MARKET, queued=queued)],
                                                  caravan_max=cap)).stuck for t in range(0, 341, 10)]
            self.assertEqual(set(run[:31]), {''}, words)        # 300 s: training
            self.assertEqual(run[-1], words)

    def test_a_queue_that_moves_is_never_stuck(self):
        for t in range(0, 900, 10):
            queued = 2 - (t // 200) % 2
            said = self.run_rule('caravans', view(t=t, buildings=[house(2001, MARKET, queued=queued)], caravan_max=2))
            self.assertEqual(said.stuck, '', t)

    def test_two_markets_together_stay_under_it(self):
        v = view(buildings=[house(2001, MARKET), house(2002, MARKET)], caravan_max=1)
        self.assertEqual(len(self.run_rule('caravans', v).wants), 1)

    def test_maximum_unread_and_no_market(self):
        self.assertEqual(self.stuck_after('caravans', lambda t: view(t=t, buildings=[house(2001, MARKET)])),
                         'the caravan maximum cannot be read')
        self.memo.clear()
        self.assertEqual(self.stuck_after('caravans', lambda t: view(t=t, caravan_max=2)), 'no finished Market')


SILK = {'type_index': 10, 'type': 'Silk', 'x': 60, 'y': 61}
SALT = {'type_index': 11, 'type': 'Salt', 'x': 30, 'y': 30}


class MerchantsTest(Base):
    def test_gather_point_then_merchant_for_the_nearest_resource(self):
        v = view(buildings=[house(2001, MARKET, 20, 20)], goods=[SILK, SALT])
        said = self.run_rule('merchants', v)
        self.assertEqual(self.args(said), [{'verb': 'rally', 'ids': [2001], 'x': 30, 'y': 30},
                                           {'verb': 'train', 'ids': [2001], 'type': 'Merchant', 'count': 1}])
        self.assertEqual(said.word, '0 of 2')

    def test_a_served_resource_is_left(self):
        there = unit(1, 'Merchant', x=30, y=31)
        walking = unit(2, 'Merchant', idle=False, job='move', goal=(60, 60))
        said = self.run_rule('merchants', view(units=[there], buildings=[house(2001, MARKET)], goods=[SILK, SALT]))
        self.assertEqual(self.args(said)[0], {'verb': 'rally', 'ids': [2001], 'x': 60, 'y': 61})
        said = self.run_rule('merchants', view(units=[there, walking], buildings=[house(2001, MARKET)],
                                               goods=[SILK, SALT]))
        self.assertEqual((said.wants, said.word, said.stuck), ([], '', ''))

    def test_one_at_a_time_and_no_more_than_resources(self):
        busy = view(buildings=[house(2001, MARKET, queued=1)], goods=[SILK, SALT])
        self.assertEqual(self.run_rule('merchants', busy).wants, [])
        lost = view(units=[unit(1, 'Merchant', x=5, y=5, idle=False, job='move')], buildings=[house(2001, MARKET)],
                    goods=[SILK])
        self.assertEqual(self.run_rule('merchants', lost).wants, [])

    HOME = [unit(1, 'Merchant', x=5, y=5), unit(2, 'Merchant', x=6, y=5)]       # the Dutch start with two
    MOVES = [{'verb': 'move', 'ids': [2], 'x': 30, 'y': 30}, {'verb': 'move', 'ids': [1], 'x': 60, 'y': 61}]

    def answer(self, said, kind='ok'):
        self.memo['replies'] = [(want, kind) for want in said.wants]

    def test_idle_merchants_are_sent_first_with_or_without_a_market(self):
        for buildings in ([], [house(2001, MARKET, 20, 20)]):
            self.memo = {}
            said = self.run_rule('merchants', view(units=self.HOME, buildings=buildings, goods=[SILK, SALT]))
            self.assertEqual(self.args(said), self.MOVES)
            self.assertEqual((said.word, said.stuck), ('0 of 2', ''))

    def test_a_merchant_just_sent_is_not_sent_again_nor_another_to_its_resource(self):
        self.answer(self.run_rule('merchants', view(units=self.HOME[:1], goods=[SILK])))
        said = self.run_rule('merchants', view(t=1, units=self.HOME, buildings=[house(2001, MARKET)], goods=[SILK]))
        self.assertEqual((said.wants, said.word), ([], ''))
        walks = dict(self.HOME[0], idle=False, job='move', goal=(60, 61))
        said = self.run_rule('merchants', view(t=9, units=[walks, self.HOME[1]], goods=[SILK]))
        self.assertEqual(said.wants, [])
        there = dict(self.HOME[0], x=60, y=60)
        self.assertEqual(self.run_rule('merchants', view(t=60, units=[there, self.HOME[1]], goods=[SILK])).wants, [])

    def test_one_is_trained_for_what_the_idle_leave(self):
        said = self.run_rule('merchants', view(units=self.HOME[:1], buildings=[house(2001, MARKET, 60, 60)],
                                               goods=[SILK, SALT]))
        self.assertEqual(self.args(said), [{'verb': 'move', 'ids': [1], 'x': 30, 'y': 30},
                                           {'verb': 'rally', 'ids': [2001], 'x': 60, 'y': 61},
                                           {'verb': 'train', 'ids': [2001], 'type': 'Merchant', 'count': 1}])

    def test_one_the_agent_uses_is_left_and_counts(self):
        used = dict(self.HOME[0], taken=True)
        said = self.run_rule('merchants', view(units=[used], buildings=[house(2001, MARKET)], goods=[SILK]))
        self.assertEqual(said.wants, [])

    def test_a_refused_send_is_tried_again_after_a_while(self):
        at = lambda t: view(t=t, units=self.HOME[:1], goods=[SILK])     # noqa: E731
        self.answer(self.run_rule('merchants', at(0)), 'refused')
        self.assertEqual(self.run_rule('merchants', at(5)).wants, [])
        self.assertEqual(len(self.run_rule('merchants', at(15)).wants), 1)

    def test_a_resource_no_merchant_gets_to_is_given_up_and_told(self):
        sent, said = 0, None
        for t in range(0, 100, 2):              # it takes each order and stands idle at home again
            said = self.run_rule('merchants', view(t=t, units=self.HOME[:1], goods=[SILK]))
            sent += len(said.wants)
            self.answer(said)
        self.assertEqual((sent, said.stuck), (planrules.TRIES, 'no Merchant gets to Silk (60, 61)'))
        there = dict(self.HOME[0], x=60, y=61)      # once it stood there the count starts over
        self.run_rule('merchants', view(t=101, units=[there], goods=[SILK]))
        self.assertEqual(len(self.run_rule('merchants', view(t=110, units=self.HOME[:1], goods=[SILK])).wants), 1)

    def test_its_own_merchant_in_training_is_not_stuck(self):
        run = [self.run_rule('merchants', view(t=t, buildings=[house(2001, MARKET, queued=1)], goods=[SILK])).stuck
               for t in range(0, 341, 10)]
        self.assertEqual(set(run[:31]), {''})
        self.assertEqual(run[-1], 'the Market queue is busy')

    def test_another_markets_queue_counts_as_one_merchant(self):
        def at(goods):
            return view(buildings=[house(2001, MARKET, queued=1), house(2002, MARKET)], goods=goods)
        said = self.run_rule('merchants', at([SILK, SALT]))
        self.assertEqual(said.wants[1].args['ids'], [2002])
        self.memo = {}
        self.assertEqual(self.run_rule('merchants', at([SILK])).wants, [])

    def test_two_markets_do_not_aim_at_one_resource(self):
        said = self.run_rule('merchants', view(buildings=[house(2001, MARKET), house(2002, MARKET, 90, 90)],
                                               goods=[SILK, SALT]))
        first = said.wants[1].args['ids'][0], (said.wants[0].args['x'], said.wants[0].args['y'])
        busy = [house(i, MARKET, queued=int(i == first[0])) for i in (2001, 2002)]
        later = self.run_rule('merchants', view(t=1, buildings=busy, goods=[SILK, SALT]))
        self.assertNotEqual((later.wants[0].args['x'], later.wants[0].args['y']), first[1])

    def test_no_gather_point_without_the_money(self):
        at = lambda t: view(t=t, buildings=[house(2001, MARKET)], goods=[SILK], treasury={'timber': 5})   # noqa: E731
        self.assertEqual(self.waits_after('merchants', at), '0 of 1, short of timber, wealth')

    def test_silent_without_resources(self):
        said = self.run_rule('merchants', view(buildings=[house(2001, MARKET)]))
        self.assertEqual((said.wants, said.stuck), ([], ''))


class TradeTest(Base):
    SET = {'sell_above': {'timber': 300, 'metal': 300}, 'buy_below': {'food': 100}}

    def market(self, t=0.0, **treasury):
        return view(t=t, buildings=[house(2001, MARKET)],
                    treasury=dict({'food': 200, 'timber': 0, 'metal': 0, 'wealth': 500}, **treasury))

    def test_sells_the_largest_surplus_one_lot(self):
        said = self.run_rule('trade', self.market(timber=450, metal=600), **self.SET)
        self.assertEqual(said.wants, [Want({'verb': 'use', 'ids': [2001], 'button': 'sell metal'}, {'metal': 100},
                                           'sell metal')])

    def test_never_below_sell_above_nor_what_is_kept_back(self):
        self.assertEqual(self.run_rule('trade', self.market(timber=399), **self.SET).wants, [])
        for kept in ({'spoken': {'timber': 100}}, {'saving': {'timber': 100}}):
            v = self.market(timber=450)
            v = view(buildings=v.buildings, treasury=v.treasury, **kept)
            self.assertEqual(self.run_rule('trade', v, **self.SET).wants, [])

    def test_buys_what_is_short(self):
        said = self.run_rule('trade', self.market(food=50), **self.SET)
        self.assertEqual(said.wants, [Want({'verb': 'use', 'ids': [2001], 'button': 'buy food'}, {'wealth': 120},
                                           'buy food')])

    def test_a_buy_leaves_claimed_wealth(self):
        v = self.market(food=50)
        self.ask.cost['food'] = 400
        for kept in ({'spoken': {'wealth': 101}}, {'saving': {'wealth': 101}}):
            self.memo = {}
            at = lambda t: view(t=t, buildings=v.buildings, treasury=v.treasury, **kept)     # noqa: E731
            self.assertEqual(self.waits_after('trade', at, **self.SET), 'short of wealth')

    def test_a_price_grown_too_high_stops_the_buying(self):
        self.ask.cost['food'] = 100
        self.assertEqual(len(self.run_rule('trade', self.market(food=50), **self.SET).wants), 1)
        self.ask.cost['food'] = 200
        self.assertEqual(len(self.run_rule('trade', self.market(t=10, food=50), **self.SET).wants), 1)
        self.ask.cost['food'] = 201
        said = self.run_rule('trade', self.market(t=20, food=50), **self.SET)
        self.assertEqual((said.wants, said.stuck), ([], ''))
        late = self.run_rule('trade', self.market(t=50, food=50), **self.SET)
        self.assertEqual((late.wants, late.stuck), ([], 'buying food costs over twice its first price'))

    def test_a_market_that_does_not_trade_yet(self):
        shut = 'buying and selling needs Coinage (Commerce 2); you have Commerce 1'
        self.ask.market = lambda building_id: {}
        self.ask.trading = lambda: shut
        at = lambda t: self.market(t=t, food=50)           # noqa: E731
        self.assertEqual(self.waits_after('trade', at, **self.SET), shut)

    def test_a_dimmed_trade_button(self):
        self.ask.untraded = ['sell timber']
        at = lambda t: self.market(t=t, timber=900)      # noqa: E731
        self.assertEqual(self.stuck_after('trade', at, **self.SET), 'the Market does not sell timber now')

    def test_one_step_then_a_pause(self):
        self.assertEqual(len(self.run_rule('trade', self.market(timber=900), **self.SET).wants), 1)
        self.assertEqual(self.run_rule('trade', self.market(t=9, timber=900), **self.SET).wants, [])
        self.assertEqual(len(self.run_rule('trade', self.market(t=10, timber=900), **self.SET).wants), 1)

    def test_a_refusal_becomes_stuck(self):
        said = self.run_rule('trade', self.market(timber=900), **self.SET)
        self.reply(said, 'final')
        self.assertEqual(self.run_rule('trade', self.market(t=1, timber=900), **self.SET).stuck, '')
        late = self.run_rule('trade', self.market(t=31, timber=900), **self.SET)
        self.assertEqual(late.stuck, 'the game refuses to sell timber')

    def test_a_refused_button_lets_the_next_surplus_through(self):
        said = self.run_rule('trade', self.market(timber=900, metal=600), **self.SET)
        self.reply(said, 'final')
        again = self.run_rule('trade', self.market(t=10, timber=900, metal=600), **self.SET)
        self.assertEqual([a['button'] for a in self.args(again)], ['sell metal'])

    def test_nothing_to_do(self):
        said = self.run_rule('trade', self.market(), **self.SET)
        self.assertEqual((said.wants, said.word, said.stuck), ([], '', ''))


class BookTest(unittest.TestCase):
    """The rules through the Book, several ticks, the match moved on by hand."""

    def setUp(self):
        self.ask = Ask()
        self.book = plan.Book(planrules.all_rules())

    def tick(self, v):
        sends = self.book.tick(self.ask.see(v), self.ask)
        for s in sends:
            self.book.answered(s, {'ok': True, 'data': {'lines': ['the engine: 1 of 1 took the order'],
                                                        'sent': s.want.args.get('ids') or []}}, v)
        return [s.want.args for s in sends]

    def test_work_stays_on_after_a_refusal(self):
        self.book.change(rules=[{'rule': 'work'}])
        v = view(units=[unit(1), unit(2)], buildings=[house(2001, FARM, room=1)])
        for s in self.book.tick(self.ask.see(v), self.ask):
            self.book.answered(s, {'ok': False, 'error': 'refused: no'}, v)
        for t in (1, 2, 11):
            self.tick(view(t=t, units=[unit(1), unit(2), unit(3)], buildings=[house(2001, FARM, room=1)]))
        self.assertEqual((list(self.book.rules_on), self.book.take_wakes()), (['work'], []))

    def test_two_rules_do_not_take_one_citizen_and_orders_do_not_repeat(self):
        self.book.change(rules=[{'rule': 'work'}, {'rule': 'citizens', 'to': 3}])
        farm = house(2001, FARM, room=5)
        first = self.tick(view(units=[unit(1)], buildings=[center(), farm]))
        self.assertEqual([(a['verb'], a['ids']) for a in first], [('gather', [1]), ('train', [2000])])
        for t in (1, 2, 3):
            later = self.tick(view(t=t, units=[worker(1, 2001)], buildings=[center(queued=2), farm]))
            self.assertEqual(later, [])
        self.book.change(rules=[{'rule': 'work'}])
        self.assertEqual(self.tick(view(t=4, units=[worker(1, 2001)], buildings=[center(queued=2), farm])), [])

    def test_a_build_under_way_is_not_repeated(self):
        self.book.change(rules=[{'rule': 'work'}])
        first = self.tick(view(units=[unit(1)]))
        self.assertEqual([a['type'] for a in first], ['Farm'])
        site = house(2001, FARM, 22, 22, built=False, room=1)
        builder = unit(1, idle=False, job='build', builds=(1, 2001))
        for t in (1, 2, 40):
            self.assertEqual(self.tick(view(t=t, units=[builder], buildings=[site])), [])

    def test_the_budget_and_a_claim_are_left_alone(self):
        self.book.change(rules=[{'rule': 'budget', 'keep': {'timber': 100}},
                                {'rule': 'trade', 'sell_above': {'timber': 0}, 'buy_below': {}}])
        market = house(2001, MARKET)
        self.assertEqual(self.tick(view(buildings=[market], treasury={'timber': 199})), [])
        sold = self.tick(view(t=1, buildings=[market], treasury={'timber': 200}))
        self.assertEqual([a['button'] for a in sold], ['sell timber'])

    def test_a_later_rules_claim_is_not_sold(self):
        def saver(v, ask, cfg, memo):
            return plan.Said([Want({'verb': 'research', 'ids': [2002], 'type': 'X'}, {'timber': 400}, 'X')],
                             saves=True)
        book = plan.Book(dict(planrules.all_rules(), saver=saver))
        book.change(rules=[{'rule': 'trade', 'sell_above': {'timber': 0}, 'buy_below': {}}, {'rule': 'saver'}])
        v = view(buildings=[house(2001, MARKET)], treasury={'timber': 150})
        self.assertEqual([s.owner for s in book.tick(v, self.ask)], ['trade'])      # nothing kept back yet
        v = view(t=20, buildings=[house(2001, MARKET)], treasury={'timber': 300})
        self.assertEqual([s.owner for s in book.tick(v, self.ask)], [])


if __name__ == '__main__':
    unittest.main()
