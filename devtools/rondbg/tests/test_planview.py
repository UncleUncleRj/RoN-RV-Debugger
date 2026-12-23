"""planview: one read of the match for the plan (View) and the questions it asks the game (GameAsk)."""
import struct
import unittest
from unittest import mock

from _game_fixtures import FakeSym  # noqa: E402  (sets the path and the tests' own state)
from daemon import Daemon  # noqa: E402
import dumpwriter  # noqa: E402
import events  # noqa: E402
import planask  # noqa: E402
import planview  # noqa: E402
import techlines  # noqa: E402
import typeops  # noqa: E402
import units  # noqa: E402
from paths import Ctx  # noqa: E402
from addrs import LEADER_BYTES, LEADERS_VA  # noqa: E402
import playcheck  # noqa: E402
import sitereads  # noqa: E402
import tiles  # noqa: E402
import unitorders  # noqa: E402

ME = 1
E = events.entry
ROWS = [{'player': 1, 'age': 'Classical', 'age_index': 1, 'treasury': {'food': 100, 'timber': 50},
         'per_min': {'food': 60}, 'pop': 12, 'pop_cap': 25, 'techs': {'science': 1}, 'defeated': False},
        {'player': 2, 'defeated': False}, {'player': 3, 'defeated': False}]
NAMES = {0x32: 'Citizen', 0x60: 'Archer', 0x1AB: 'Barracks', 0x1A5: 'Farm', 600: 'Mathematics'}


def unit(oid, x=10, y=10, t=0x32, hp=50, max_hp=50):
    return {'id': oid, 'type': NAMES[t], 'type_index': t, 'military': t == 0x60, 'x': x, 'y': y, 'hp': hp,
            'max_hp': max_hp}


OWN = [unit(1), unit(2, hp=20), unit(3, t=0x60)]
THEIRS = {2: [unit(7, 40, 40, 0x60), unit(8, 80, 80, 0x60)], 3: [unit(9, 12, 12, 0x60)]}
CITY = {'who': 0, 'index': 0, 'name': 'Alpha', 'tx': 30, 'ty': 30, 'radius': 8, 'o': 2000}


class Rpc:
    def __init__(self):
        self.playing, self.frame, self.drains = True, 900, []

    def status(self):
        return {'playing': self.playing, 'frame': self.frame, 'paused': False, 'mp': False}

    def events_drain(self):
        return self.drains.pop(0) if self.drains else {'events': [], 'dropped': 0}


class Game:
    def __init__(self):
        self.rpc, self.pid, self.run, self.base, self.sym = Rpc(), 9, 'run-t', 0x400000, None
        self.jobs, self.seen, self.fail = [], {(1, 7)}, None     # seen: (leader index, id)

    def alive(self):
        return True

    def read(self, addr, n):
        return struct.pack('<I', 0x1000)[:n]

    def job(self, kind, args, ms):
        self.jobs.append(kind)
        if self.fail == kind:
            raise RuntimeError('the job timed out')
        if kind == 'sees':
            return {'objects': [[(w, o) in self.seen, False] for w, o in args['objects']], 'tiles': []}
        if kind == 'sites':
            return {'codes': [0] * len(args['tiles'])}
        if kind == 'call':
            return {'ret': str(int(args['va'] in self.truths))}
        raise AssertionError(kind)

    truths = ()


def under_way(*chain, inside=-1):
    """What unitorders.read gives for a unit with these orders."""
    return {'on_map': inside < 0, 'inside': inside, 'inside_who': 1, 'count': len(chain), 'chain': list(chain)}


def order(index, target=None):
    return {'index': index, 'walk': False, 'target': target, 'point': None}


class World:
    def __init__(self, me):
        self.me = me

    def is_enemy(self, who, strict=False):
        return who == 2

    def state(self, name, oid, strict=False):
        return True


class Case(unittest.TestCase):
    def setUp(self):
        self.g = Game()
        self.d = Daemon(sym=FakeSym(), types=object())
        self.d.game, self.d.sight, self.d.play_mode = self.g, 'insight', 'wire'
        nothing = mock.patch.object(dumpwriter, 'Reader', side_effect=OSError('no such process'))
        nothing.start()
        self.addCleanup(nothing.stop)
        self.sites, self.done, self.winners = {}, [], {}
        moving = under_way(order(unitorders.MOVE_TO), order(unitorders.MOVE_TO))
        self.reads = {1: under_way(), 2: under_way(*moving['chain'], inside=2000), 3: moving}
        for name, fn in dict(unbuilt=lambda g, who: [dict(s) for s in self.sites.get(who, [])],
                             finished=lambda g: list(self.done),
                             has_wonder=lambda g, who, t: self.winners[t] == who).items():
            p = mock.patch.object(sitereads, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.d.recorder = None
        self.clock = [100.0]
        self.cities = [CITY]
        self.own = OWN
        patches = dict(
            _me=lambda s, g: ME, players=lambda s, g, calls=True: ROWS,
            _units_of=lambda s, g, who, strict=False: [dict(u) for u in (self.own if who == ME else THEIRS.get(who, []))],
            _buildings_of=lambda s, g, who, strict=False: [],
            _own_buildings=lambda s, g, me, strict=False: [{'id': 2000, 'type': 'Barracks', 'type_index': 0x1AB, 'x': 28, 'y': 28,
                                              'hp': 100, 'max_hp': 200, 'city': 0, 'built': True, 'queued': 1}],
            _unit_orders=lambda s, g, me, ids: {i: self.reads[i] for i in ids},
            _type_from=lambda s, g, t: None,
            _order_world=lambda s, g, me, insight: World(me),
            _site_world=lambda s, g, me: ({'tiles_x': 100, 'tiles_y': 100}, [dict(c) for c in self.cities]),
            _play_check_goods=lambda s, g, me, w, filtered, why=None: [{'x': 33, 'y': 33, 'type': 'Silk'}],
            _caravan_max=lambda s, g, me: 3, _income_terms=lambda s, g, ask=True: None,
            _events_sync=lambda s, force=False: s._ev,
            type_name=lambda s, g, i, shown=True: NAMES.get(i),
            order_type_index=self.type_index)
        for name, fn in patches.items():
            p = mock.patch.object(Daemon, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.d._ev = {'rpc': self.g.rpc, 'on': True, 'keep_all': True, 'me': 0, 'asked': 0, 'hooks': [],
                      'failed': {}}
        self.reader = planview.ViewReader(self.d, now=lambda: self.clock[0])

    @staticmethod
    def type_index(s, g, name, kind):
        for i, n in NAMES.items():
            k = 'unit' if i < 0x19E else 'building' if i < 0x21F else 'tech'
            if n.lower() == str(name).lower() and k == kind:
                return i
        raise ValueError('no %s type named %r' % (kind, name))


class ViewTest(Case):
    def test_view_fields(self):
        self.d._group_store = lambda g: {'guard': [3]}
        v = self.reader.read()
        self.assertEqual((v.t, v.frame, v.paused, v.me, v.age, v.age_index), (60.0, 900, False, 1, 'Classical', 1))
        self.assertEqual((v.treasury['food'], v.per_min, v.pop, v.pop_cap), (100, {'food': 60}, 12, 25))
        self.assertEqual(v.techs, {'science': 1})
        u = {x['id']: x for x in v.units}
        self.assertEqual((u[1]['idle'], u[2]['idle'], u[1]['orders'], u[2]['orders']), (True, False, 0, 2))
        self.assertEqual((u[1]['hurt'], u[2]['hurt']), (False, True))
        self.assertEqual((u[2]['hp'], u[2]['max_hp']), (20, 50))
        self.assertEqual((u[1]['inside'], u[2]['inside']), (False, True))
        self.assertEqual((u[1]['group'], u[3]['group'], u[1]['gathers']), (None, 'guard', None))
        b = v.buildings[0]
        self.assertEqual((b['id'], b['city'], b['built'], b['queued'], b['hp'], b['hurt']),
                         (2000, 0, True, 1, 100, True))
        self.assertEqual(v.cities, [{'index': 0, 'name': 'Alpha', 'tx': 30, 'ty': 30, 'radius': 8}])
        self.assertEqual((v.goods[0]['type'], v.caravan_max), ('Silk', 3))

    def test_what_the_runner_asks_the_reader_for(self):
        real = self.g.job
        with mock.patch.object(self.g, 'job', lambda kind, args, ms: dict(real(kind, args, ms), ms=3.5)):
            self.reader.read()
        self.assertEqual((self.reader.rows, self.reader.job_ms), (ROWS, 3.5))
        self.d.sight = 'engine'                 # no sight is asked
        self.reader.read()
        self.assertEqual(self.reader.job_ms, 0)
        self.cities = []
        self.reader.read()
        self.reader.forget()
        self.assertEqual(self.reader.read().cities, [])

    def test_filtered_enemies_only_seen(self):
        v = self.reader.read()
        self.assertEqual([(e['who'], e['id']) for e in v.enemies], [(2, 7)])     # 8 unseen, 3 is not an enemy
        self.assertEqual((v.enemies[0]['type'], v.enemies[0]['military']), ('Archer', True))
        self.d.sight = 'engine'
        self.assertEqual([e['id'] for e in self.reader.read().enemies], [7, 8])

    def test_events_only_what_the_player_could_know(self):
        self.g.rpc.drains = [{'events': [
            E('trained', 890, 0, id=4, x=1, y=1, type=0x32, b=2000, seen=1),
            E('died', 891, 1, id=8, x=80, y=80, type=0x60, seen=0),           # theirs, not seen
            E('attacked', 892, 0, id=1, x=10, y=10, type=0x32, a=1, b=8, seen=1),      # by one not seen
            E('tech', 893, 1, type=600, b=1),                                  # their research
            E('tech', 894, 0, type=600, b=1)], 'dropped': 0}]
        with mock.patch.object(Daemon, '_tech_base', lambda s, g, t: 'Mathematics'), \
                mock.patch.object(Daemon, '_techs', lambda s, g: __import__('techlines').Techs(
                    [['Written Word', 'Mathematics']])):
            v = self.reader.read()
        self.assertEqual([(e['kind'], e['frame']) for e in v.events],
                         [('trained', 890), ('attacked', 892), ('tech', 894)])
        hit = v.events[1]
        self.assertEqual((hit['a'], hit['b'], hit['by_unseen']), (-1, -1, True))
        self.assertEqual((v.events[0]['name'], v.events[2]['name']), ('Citizen', 'Science 2'))
        self.assertTrue(set(events.FIELDS) <= set(v.events[0]))
        self.assertEqual(self.reader.read().events, [])                        # each once
        self.assertEqual(len(self.d._events_take(self.g)['events']), 5)        # the agent's are all there

    def test_an_event_that_arrives_during_the_read_comes_with_the_next(self):
        status, calls = self.g.rpc.status, []
        key = mock.patch.object(Daemon, '_match_key', lambda s, g: 'm')     # it asks the status itself, under a lock
        key.start()
        self.addCleanup(key.stop)

        def late():
            calls.append(1)
            got = status()                  # sampled before the event below is tapped
            if len(calls) == 2:
                self.d._event_taps[0]([E('died', 901, 0, id=1, x=1, y=1, type=0x32, seen=1)])
            return got
        with mock.patch.object(self.g.rpc, 'status', late):
            self.assertEqual(self.reader.read().events, [])
        self.g.rpc.frame = 902
        self.assertEqual([e['frame'] for e in self.reader.read().events], [901])

    def test_events_wait_for_a_view_that_reads(self):
        self.g.rpc.drains = [{'events': [E('died', 890, 0, id=1, x=1, y=1, type=0x32, seen=1)], 'dropped': 2}]
        self.g.fail = 'sees'
        with self.assertRaises(planview.ViewError):
            self.reader.read()
        self.g.fail = None
        v = self.reader.read()
        self.assertEqual([e['frame'] for e in v.events], [890])
        self.assertTrue(self.reader.lost_events)
        self.reader.read()
        self.assertFalse(self.reader.lost_events)

    def test_old_matchs_events_are_dropped(self):
        self.reader.read()
        self.d._event_taps[0]([E('died', 890, 0, id=1, x=1, y=1, type=0x32, seen=1)])
        self.g.rpc.frame = 15           # a new battle
        self.assertEqual(self.reader.read().events, [])

    def test_slow_reads_cached_five_seconds(self):
        self.reader.read()
        self.cities = []                # a nomad, or the city lost
        self.clock[0] += 4.9
        self.assertEqual(len(self.reader.read().cities), 1)
        self.clock[0] += 0.2
        self.assertEqual(self.reader.read().cities, [])

    def test_dead_unit_between_reads(self):
        self.reads[2] = None
        self.assertEqual([u['id'] for u in self.reader.read().units], [1, 3])
        with mock.patch.object(Daemon, '_unit_orders', side_effect=MemoryError('cannot read 0x1234')):
            with self.assertRaises(planview.ViewError):
                self.reader.read()

    def test_what_each_unit_does(self):
        self.reads[1] = under_way(order(unitorders.BUILD_AT, (1, 2000)))
        u = {x['id']: x for x in self.reader.read().units}
        self.assertEqual((u[1]['job'], u[1]['at'], u[1]['target'], u[1]['builds']), ('build', 2000, (1, 2000), (1, 2000)))
        self.assertEqual((u[2]['job'], u[2]['at'], u[3]['job'], u[3]['builds']), ('inside', 2000, 'move', None))
        self.assertEqual(u[1]['since'], 60.0)
        born = {i: x['born'] for i, x in u.items()}
        self.assertEqual(len(set(born.values())), 3)
        self.g.rpc.frame = 1050
        again = {x['id']: x for x in self.reader.read().units}
        self.assertEqual({i: x['born'] for i, x in again.items()}, born)
        self.assertEqual(again[1]['since'], 60.0)

    def test_a_death_told_between_two_reads_makes_a_new_unit(self):
        first = {x['id']: x['born'] for x in self.reader.read().units}
        self.g.rpc.frame = 930
        self.g.rpc.drains = [{'events': [E('died', 915, 0, id=1, x=1, y=1, type=0x32, seen=1)], 'dropped': 0}]
        now = {x['id']: x['born'] for x in self.reader.read().units}
        self.assertNotEqual(now[1], first[1])
        self.assertEqual(now[3], first[3])

    def test_read_failure_raises_one_error(self):
        def fails(words):
            with self.assertRaises(planview.ViewError) as c:
                self.reader.read()
            self.assertIn(words, str(c.exception))
            self.assertLess(len(str(c.exception)), 250)
        self.g.rpc.playing = False
        fails('no match')
        self.g.rpc.playing = True
        with mock.patch.object(Daemon, '_units_of', side_effect=MemoryError('cannot read 0x1234')):
            fails('0x1234')
        with mock.patch.object(Daemon, 'players', lambda s, g, calls=True: []):
            fails('player')
        self.g.fail = 'sees'
        fails('sight')
        self.g.fail = None

        def ends(s, g, me):
            self.g.rpc.playing = False
            return 3
        with mock.patch.object(Daemon, '_caravan_max', ends):
            self.reader = planview.ViewReader(self.d)
            fails('ended')
        self.d.game = None
        fails('no game')

    def test_close_removes_the_tap(self):
        self.reader.close()
        self.assertEqual(self.d._event_taps, [])


def button(t, code=47, avail=4, pay=True, cost=(20, 0, 0, 0, 0, 0)):
    return {'code': code, 'type': t, 'disabled': 0, 'gx': 0, 'gy': 0,
            'check': {'avail': avail, 'researched': False, 'researching': False, 'pay': pay, 'can_queue': True,
                      'queue_fail': 0, 'cost': list(cost)}}


class AskTest(Case):
    def setUp(self):
        super().setUp()
        self.entries = [button(0x32), button(600, 48, pay=False)]
        self.asked = []
        patches = dict(
            _options_job=lambda s, g, me, groups, mode=0, data=0: (self.asked.append((tuple(groups[0]['ids']), mode))
                                                                   or {'groups': [{'ids': groups[0]['ids'],
                                                                                   'entries': self.entries}]}),
            option_names=lambda s: {47: 'OPTION_TRAIN'},
            _queue_name=lambda s, g, t, kind: NAMES[t], _button_name=lambda s, g, t: NAMES.get(t),
            _type_info=lambda s, g, p: {'xs': 3, 'ys': 3, 'cat': 0},
            _prices=lambda s, g, types: {t: ([0, 60, 0, 0, 0, 0], [0] * 6) for t in types})
        for name, fn in patches.items():
            p = mock.patch.object(Daemon, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.ask = planask.GameAsk(self.d, now=lambda: self.clock[0])

    def test_queueable_lists_blocked_entries(self):
        got = {q['type']: q for q in self.ask.queueable(2000)}
        self.assertEqual(got[0x32], dict(got[0x32], name='Citizen', kind='unit', ok=True, why=None,
                                         cost={'food': 20}))
        self.assertEqual((got[600]['kind'], got[600]['ok'], got[600]['why']), ('tech', False, 'too few resources'))

    def test_upgrade_the_panel_enables(self):
        self.entries = [button(0x60, 50, avail=2)]
        got = self.ask.queueable(2000)[0]
        self.assertEqual((got['ok'], got['kind']), (True, 'upgrade'))

    def test_ask_caches_five_seconds(self):
        first = self.ask.queueable(2000)
        first[0]['name'] = 'changed'
        self.clock[0] += 4.9
        self.assertEqual({q['name'] for q in self.ask.queueable(2000)}, {'Citizen', 'Mathematics'})
        self.assertEqual(len(self.asked), 1)
        self.clock[0] += 0.2
        self.ask.queueable(2000)
        self.assertEqual(len(self.asked), 2)
        self.ask.queueable(2001)
        self.ask.forget([2000])
        self.ask.queueable(2000)
        self.ask.queueable(2001)
        self.assertEqual([a[0][0] for a in self.asked], [2000, 2000, 2001, 2000])

    def test_market_prices_of_one_lot(self):
        self.entries = [{'code': 57, 'type': 0, 'price': 130, 'disabled': 0},
                        {'code': 58, 'type': 0, 'price': 700, 'disabled': 0},
                        {'code': 60, 'type': 1, 'price': 90, 'disabled': 1}]
        self.assertEqual(self.ask.market(2000), {'buy food': {'price': 130, 'ok': True},
                                                 'sell timber': {'price': 90, 'ok': False}})
        self.ask.market(2000)
        self.assertEqual(len(self.asked), 1)
        self.ask.forget([2000])
        self.ask.market(2000)
        self.assertEqual(len(self.asked), 2)

    def test_menu_and_price(self):
        self.entries = [{'code': 0, 'type': 0x1A5, 'disabled': 0}]
        self.assertEqual(self.ask.menu(), [{'name': 'Farm', 'type': 0x1A5, 'ok': False,
                                           'why': 'too few resources', 'cost': {'timber': 60}}])
        self.assertEqual(self.ask.price('Farm', 'build'), {'timber': 60})
        self.assertIsNone(self.ask.price('Nothing', 'build'))

    def test_price_unread_is_an_error(self):
        with mock.patch.object(Daemon, '_prices', lambda s, g, types: {}):
            with self.assertRaises(planview.ViewError):
                self.ask.price('Farm', 'build')

    def test_resolve(self):
        asked = (('citizen', 'train'), ('Farm', 'build'), ('Mathematics', 'research'), ('Farm', 'train'),
                 (None, 'build'))
        self.assertEqual([self.ask.resolve(n, v) for n, v in asked], [0x32, 0x1A5, 600, None, None])

    def test_the_library_line_of_a_technology(self):
        techs = techlines.Techs([['Written Word', 'Mathematics']])
        with mock.patch.object(Daemon, '_tech_base', lambda s, g, t: {600: 'Mathematics', 601: 'Religion'}[t]), \
                mock.patch.object(Daemon, '_techs', lambda s, g: techs):
            self.assertEqual((self.ask.tech_line(600), self.ask.tech_line(601)), (('Science', 2), None))

    def test_what_research_a_type_needs(self):
        words = 'Mathematics (Science 2); you have Science 1'
        techs = techlines.Techs([['Written Word', 'Mathematics']])
        with mock.patch.object(Daemon, 'tech_needs', lambda s, g, t, who: (words, [600]) if t == 0x1A5 else ('', [])), \
                mock.patch.object(Daemon, 'trade_needs', lambda s, g, who: 'who %d' % who), \
                mock.patch.object(Daemon, '_seat', lambda s, g: (1, 0)), \
                mock.patch.object(Daemon, '_leader_techs', lambda s, g, who: (0, {'science': 1})), \
                mock.patch.object(Daemon, '_techs', lambda s, g: techs):
            self.assertEqual(self.ask.needs('Farm', 'build'), (words, [600]))
            self.assertEqual(self.ask.needs('Nothing', 'build'), ('', []))
            self.assertRegex(self.ask.trading(), r'^who \d$')
            self.assertEqual(self.ask.line_level('Science'), ('Mathematics', 'Mathematics (Science 2)'))
            self.assertEqual(self.ask.line_level('Science', ('Mathematics',)), ())
            self.assertIsNone(self.ask.line_level('Farm'))

    def test_the_first_unit_of_a_line(self):
        before = {0x87: 0x86, 0x86: 0x85, 0x85: None}
        with mock.patch.object(Daemon, '_type_from', lambda s, g, t: before[t]), \
                mock.patch.object(Daemon, '_type_graft', lambda s, g, t: None):
            self.assertEqual((self.ask.root(0x87), self.ask.root(0x85)), (0x85, 0x85))

    def test_a_nations_own_unit_is_of_the_line_it_replaces(self):
        before = {0x90: 0x8F, 0x8F: None, 0x85: 0x84, 0x84: None}
        graft = {0x90: 0x85, 0x8F: 0x84}                # its second form replaces the second generic one
        with mock.patch.object(Daemon, '_type_from', lambda s, g, t: before[t]), \
                mock.patch.object(Daemon, '_type_graft', lambda s, g, t: graft.get(t)):
            self.assertEqual((self.ask.root(0x90), self.ask.root(0x8F)), (0x84, 0x84))

    def test_a_units_line_runs_back_to_its_first(self):
        before = {0x90: None, 0x85: 0x84, 0x84: None}
        with mock.patch.object(Daemon, '_type_from', lambda s, g, t: before[t]), \
                mock.patch.object(Daemon, '_type_graft', lambda s, g, t: {0x90: 0x85}.get(t)):
            self.assertEqual(self.ask.line(0x90), [0x90, 0x85, 0x84])

    def test_a_graft_is_another_unit_or_none(self):
        words = {0x1000 + 0x25C: 0x84, 0x2000 + 0x25C: -1, 0x3000 + 0x25C: 0x86}
        game = mock.Mock(pid=1, read=lambda a, n: struct.pack('<i', words[a]))
        with mock.patch.object(Daemon, '_type_ptr', lambda s, g, i: {0x90: 0x1000, 0x91: 0x2000, 0x86: 0x3000}[i]):
            self.assertEqual([self.d._type_graft(game, i) for i in (0x90, 0x91, 0x86)], [0x84, None, None])

    def test_the_building_a_unit_is_trained_at(self):
        words = {0x1000 + 0x40: 0x1AC, 0x2000 + 0x40: -1}
        read = mock.Mock(side_effect=lambda a, n: struct.pack('<i', words[a]))
        with mock.patch.object(Daemon, '_type_ptr', lambda s, g, i: {0x84: 0x1000, 0x91: 0x2000}[i]), \
                mock.patch.object(Daemon, '_type_from', lambda s, g, t: {0x1AD: 0x1AC}.get(t)), \
                mock.patch.object(self.g, 'read', read, create=True):
            self.assertEqual([self.ask.makers(i) for i in (0x84, 0x91)], [(0x1AC, 0x1AD), ()])

    def test_a_type_that_cannot_be_read_is_left_out(self):
        def before(s, g, t):
            if t in (0x1B0, 0x200, 0x86):
                raise MemoryError('the type %d cannot be read' % t)
            return {0x1AD: 0x1AC, 0x85: 0x86}.get(t)

        def where(s, g, t):
            if t == 0x91:
                raise MemoryError('the type %d cannot be read' % t)
            return 0x1AC
        with mock.patch.object(Daemon, '_type_from', before), mock.patch.object(Daemon, '_type_where', where), \
                mock.patch.object(Daemon, '_type_graft', lambda s, g, t: None):
            self.assertEqual([self.ask.makers(i) for i in (0x84, 0x91)], [(0x1AC, 0x1AD), ()])
            self.assertEqual([self.ask.line(i) for i in (0x84, 0x85, 0x86)], [[0x84], [0x85, 0x86], [0x86]])

    def test_a_fragment_resolves_by_the_verb_as_the_order_does(self):
        names = {0x40: 'Siege Tower', 0x1AE: 'Siege Factory'}
        with mock.patch.object(Daemon, 'order_type_index', typeops.TypeOps.order_type_index), \
                mock.patch.object(Daemon, 'type_name', lambda s, g, i, shown=True: names.get(i)):
            self.assertEqual((self.ask.resolve('sie', 'train'), self.ask.resolve('sie', 'build')), (0x40, 0x1AE))
            self.assertEqual(self.ask.price('sie', 'train'), {'timber': 60})

    def test_research_is_read_from_the_game_and_kept_for_the_tick_only(self):
        self.assertEqual(self.ask.research('Mathematics'), 'open')
        self.g.truths = (planask.ordertables.FN['researching'],)
        self.assertEqual(self.ask.research('Mathematics'), 'open')
        self.g.rpc.frame += 15
        self.assertEqual(self.ask.research('Mathematics'), 'under way')
        self.g.rpc.frame += 15
        self.g.truths = (planask.ordertables.FN['has_tech'],)
        self.assertEqual(self.ask.research('Mathematics'), 'done')
        self.g.rpc.frame += 15
        self.g.fail = 'call'
        self.assertIsNone(self.ask.research('Mathematics'))
        self.assertIsNone(self.ask.research('Nothing'))

    def counted(self):
        """The game's status calls from here on, in a list."""
        asked, real = [], self.g.rpc.status
        p = mock.patch.object(self.g.rpc, 'status', lambda: asked.append(1) or real(), create=True)
        p.start()
        self.addCleanup(p.stop)
        return asked

    def test_a_tick_goes_by_the_view_it_was_given(self):
        view, key = self.reader.read(), self.d._match_key(self.g)
        asked = self.counted()
        with self.ask.tick(view, key):
            self.ask.queueable(2000)
            for _ in range(3):
                self.assertEqual((self.ask.resolve('Farm', 'build'), self.ask.research('Mathematics')), (0x1A5, 'open'))
            self.assertEqual(asked, [])
        self.ask.resolve('Farm', 'build')
        self.assertTrue(asked)

    def test_a_tick_that_breaks_off_leaves_the_questions_to_the_game(self):
        view, key = self.reader.read(), self.d._match_key(self.g)
        with self.assertRaises(KeyError), self.ask.tick(view, key):
            raise KeyError('x')
        self.g.rpc.playing = False
        with self.assertRaises(planview.ViewError):
            self.ask.resolve('Farm', 'build')

    def looked_up(self, found):
        """The names order_type_index is asked for from here on; found: name -> index."""
        names = []

        def look(s, g, name, kind):
            names.append(name)
            if name not in found:
                raise ValueError('no type')
            return found[name]
        p = mock.patch.object(Daemon, 'order_type_index', look)
        p.start()
        self.addCleanup(p.stop)
        return names

    def test_a_types_name_is_looked_up_once_a_match(self):
        names = self.looked_up({'Farm': 0x1A5, 'arch': 0x60, 'Mathematics': 600})
        for _ in range(3):
            self.assertEqual([self.ask.resolve(*q) for q in (('Farm', 'build'), ('arch', 'train'),
                                                             ('Mathematics', 'research'))], [0x1A5, 0x60, 600])
            self.ask.forget([2000])
            self.clock[0] += 60
        self.assertEqual(names, ['Farm', 'arch', 'Mathematics'])
        self.g.rpc.frame = 15                   # a new match
        self.ask.resolve('Farm', 'build')
        self.assertEqual(names[3:], ['Farm'])

    def test_what_an_age_or_a_failed_read_can_change_is_looked_up_again(self):
        found = {'Thermodynamics': 600}         # not its own name: the game shows it so in some age
        names = self.looked_up(found)
        self.assertEqual([self.ask.resolve(n, 'research') for n in ('Thermodynamics', 'Farm')], [600, None])
        self.clock[0] += planask.ASK_S + 0.1
        found.update(Thermodynamics=601, Farm=602)
        self.assertEqual([self.ask.resolve(n, 'research') for n in ('Thermodynamics', 'Farm')], [601, 602])
        self.assertEqual(len(names), 4)

    def test_the_memory_is_read_with_a_handle(self):
        def never(addr, n):
            raise AssertionError('read through Frida: 0x%X' % addr)
        read = []
        with mock.patch.object(dumpwriter, 'Reader', lambda pid: mock.Mock(side_effect=lambda a, n: read.append(a) or
                                                                           bytes(n))), \
                mock.patch.object(self.g, 'read', never), \
                mock.patch.object(Daemon, '_citizen_ids', lambda s, g, me: [g.read(64, 4)[0] + 1]):
            self.ask.menu()
        self.assertEqual(read, [64])

    def test_site_outside_circle(self):
        inside = self.ask.site('Farm', 0)
        self.assertEqual(inside, (30, 30))
        x, y = self.ask.site('Barracks', 0, outside=True)
        d = tiles.vector_dist(x - CITY['tx'], y - CITY['ty'])
        sx, sy = playcheck.outside_spot(CITY, x, y, (100, 100))
        self.assertGreater(d, CITY['radius'] + 1)
        self.assertLessEqual(d, tiles.vector_dist(sx - CITY['tx'], sy - CITY['ty']) + 1)

    def test_site_skips_claimed_footprints(self):
        x, y = self.ask.site('Farm', 0, skip=((30, 30),))
        self.assertTrue(abs(x - 30) >= 3 or abs(y - 30) >= 3, (x, y))

    def test_site_none(self):
        self.assertIsNone(self.ask.site('Farm', 5))             # no such city
        self.assertIsNone(self.ask.site('Nothing', 0))

    def test_ask_failures_are_view_errors(self):
        self.g.rpc.playing = False
        for call in (lambda: self.ask.menu(), lambda: self.ask.queueable(2000), lambda: self.ask.resolve('Farm', 'build')):
            with self.assertRaises(planview.ViewError):
                call()


class Memory:
    """Sparse game memory: a read of anything not written, or touching a bad address, fails."""

    def __init__(self):
        self.bytes, self.bad, self.reads = {}, set(), 0

    def put(self, addr, fmt, *values):
        for i, b in enumerate(struct.pack('<' + fmt, *values)):
            self.bytes[addr + i] = b

    def read(self, addr, n):
        self.reads += 1
        span = range(addr, addr + n)
        if self.bad.intersection(span) or any(a not in self.bytes for a in span):
            raise MemoryError('cannot read 0x%X' % addr)
        return bytes(self.bytes[a] for a in span)


class FastReader:
    """dumpwriter.Reader over a Memory."""
    opened = []

    def __init__(self, memory, pid):
        self.memory, self.pid, self.closed = memory, pid, False
        FastReader.opened.append(self)

    def __call__(self, addr, n):
        try:
            return self.memory.read(addr, n)
        except MemoryError:
            return None

    def close(self):
        self.closed = True


OBJS, ARR, VT = 0x2000000, 0x2100000, 0x2200000
UNIT, BUILDING, ENEMY = 0x3000000, 0x3001000, 0x3002000
PTYPES = {0x32: 0x4000000, 0x1AB: 0x4001000, 0x60: 0x4002000}


def game_memory():
    """Two units and a building of yours, one unit of player 2, at war."""
    m = Memory()
    m.put(units.OBJECTS_REF, 'I', OBJS)
    for who in range(3):
        arr = ARR + who * 0x10000
        m.put(OBJS + 0x14 + 0x1C * who, 'I', arr)
        m.put(OBJS + 0x15C + 4 * who, 'i', 3 if who == 0 else 2 if who == 1 else 0)
        m.put(OBJS + 0x184 + 4 * who, 'i', 2001 if who == 0 else 2000)
        for i in range(3):
            m.put(arr + 4 * i, 'I', 0)
        m.put(arr + 4 * 2000, 'I', 0)
    for t, p in PTYPES.items():
        m.put(p + 4, 'i', t)
    m.put(VT + 0x4C, 'I', units.ACTIVE_FN)
    for who, oid, p, t in ((0, 1, UNIT, 0x32), (0, 2, UNIT + 0x200, 0x32), (0, 2000, BUILDING, 0x1AB),
                           (1, 1, ENEMY, 0x60)):
        m.put(ARR + who * 0x10000 + 4 * oid, 'I', p)
        m.put(p, '%dx' % 0xE4)
        m.put(p, 'I', VT)
        m.put(p + 8, 'BB', 5, who)                   # in use, finished
        m.put(p + 0x10, 'II', units.POS_XOR ^ 1920, units.POS_XOR ^ 1920)
        m.put(p + 0x18, 'I', PTYPES[t])
        m.put(p + 0x20, 'ii', 100, 0)
    m.put(BUILDING + 0x80, 'b', 5)                   # gather_max
    for p in (UNIT, UNIT + 0x200, ENEMY):
        m.put(p + 0x82, 'h', -1)
    m.put(BUILDING + 0x72, 'h', 0)
    m.put(BUILDING + 0x82, 'B', 2)
    for a in (0, 1):
        m.put(LEADERS_VA + a * LEADER_BYTES + 0x74 + 4 * (1 - a), 'i', 0)     # war both ways
    return m


class MemoryCase(Case):
    """The daemon's own object reads over fake memory."""

    def setUp(self):
        real = {k: getattr(Daemon, k) for k in ('_units_of', '_own_buildings', '_buildings_of', '_unit_orders',
                                                 '_type_from', '_order_world')}
        super().setUp()
        self.m = game_memory()
        self.g.base, self.g.read, self.g.sym = 0x400000, self.m.read, None
        self.g.ctx = lambda: Ctx(None, None, self.g.read, self.g.base, 0)
        self.d.sight, self.d.sym = 'engine', FakeSym()
        self.named = []
        for name, fn in dict(real, _military_types=lambda s, g: [False] * 16 + [True],
                             _group_store=lambda s, g: {},
                             players=lambda s, g, calls=True: ROWS[:2]).items():
            p = mock.patch.object(Daemon, name, fn)
            p.start()
            self.addCleanup(p.stop)

        def text(ctx, addr, *a):
            self.named.append(addr)
            for t, p in PTYPES.items():
                if p <= addr < p + 0x1000:
                    return NAMES[t]
        p = mock.patch('paths.string_text', text)
        p.start()
        self.addCleanup(p.stop)

    def fails(self, *bad):
        self.m.bad = set(bad)
        with self.assertRaises(planview.ViewError):
            self.reader.read()
        self.m.bad = set()
        self.reader.read()

    def test_reads_the_objects(self):
        v = self.reader.read()
        self.assertEqual([u['id'] for u in v.units], [1, 2])
        self.assertEqual((v.buildings[0]['queued'], v.buildings[0]['city'], v.buildings[0]['built'],
                          v.buildings[0]['room']), (2, 0, True, 5))
        self.assertEqual([u['job'] for u in v.units], ['idle', 'idle'])
        self.assertEqual([(e['who'], e['id']) for e in v.enemies], [(2, 1)])

    def test_the_roster_op(self):
        got = self.d.op_roster()['lines']
        self.assertEqual(got, ['Citizens 2: 2 idle', 'idle Citizens 2: #1 at (10, 10), no free work | '
                                                    '#2 at (10, 10), no free work'])
        self.assertEqual(len(self.d.op_roster(id=2)['lines']), 1)
        self.g.rpc.playing = False
        with self.assertRaises(planview.ViewError):
            self.d.op_roster()

    def test_a_list_that_stays_torn_is_that_units_alone(self):
        node = UNIT + 0x100
        self.m.put(node, 'III', node, node, 0)                              # a node with no order
        for count, head in ((1, node), (0, node), (2, 0)):
            self.m.put(UNIT + 0xD8, 'iI', count, head)
            v = self.reader.read()
            self.assertEqual([(u['id'], u['job'], u['idle']) for u in v.units],
                             [(1, 'other', False), (2, 'idle', True)], (count, head))
            self.assertEqual(len(v.buildings), 1)

    def test_the_roster_op_and_the_view_know_the_same_units(self):
        import roster
        seen = []
        real = roster.lines

        def lines(view, **kw):
            seen.append({u['id']: (u['born'], u['since']) for u in view.units})
            return real(view, **kw)
        first = {u['id']: (u['born'], u['since']) for u in self.reader.read().units}
        self.g.rpc.frame = 1050
        with mock.patch.object(roster, 'lines', lines):
            self.d.op_roster()
        self.assertEqual(seen, [first])
        self.g.rpc.frame = 1200
        self.assertEqual({u['id']: (u['born'], u['since']) for u in self.reader.read().units}, first)

    def test_a_new_battle_during_the_roster_op_leaves_the_watch_alone(self):
        self.d.op_roster()
        stamped = []
        real = Daemon._work_units

        def restarts(s, g, me, found, buildings):
            self.g.rpc.frame = 15
            return real(s, g, me, found, buildings)
        with mock.patch.object(Daemon, '_work_units', restarts), \
                mock.patch.object(Daemon, '_stamp_units', lambda s, *a, **k: stamped.append(1)):
            with self.assertRaises(planview.ViewError) as c:
                self.d.op_roster()
        self.assertIn('ended', str(c.exception))
        self.assertEqual(stamped, [])

    def test_the_roster_op_takes_no_negative_cap(self):
        self.assertEqual(self.d.op_roster(job='idle', city='Alpha', max=-1)['lines'], ['... 2 more units (max raises the limit)'])

    def test_an_unread_roster_is_a_view_error(self):
        self.m.bad = {UNIT + 0xD8}
        with self.assertRaises(planview.ViewError):
            self.d.op_roster()

    def test_unread_queue_city_and_built(self):
        self.fails(BUILDING + 0x82)
        self.fails(BUILDING + 0x72)
        self.fails(VT + 0x4C)
        self.fails(BUILDING + 0x80)

    def test_unread_inside(self):
        self.fails(UNIT + 0x82)

    def test_unread_object_and_list(self):
        self.fails(UNIT)                            # one object of the table
        self.fails(OBJS + 0x15C)                    # the table's count
        self.fails(ENEMY)
        self.fails(PTYPES[0x32] + 4)

    def test_what_a_queue_holds(self):
        ask = planask.GameAsk(self.d, now=lambda: self.clock[0])
        queue = 0x3100000

        def line(*types, length=None, room=10):
            self.m.put(BUILDING + 0x82, 'B', len(types) if length is None else length)
            self.m.put(BUILDING + 0x88, 'iI', room, queue)
            for i, t in enumerate(types):
                self.m.put(queue + 0x14 * i, 'ih7h', 0, t, *[0] * 7)
            return ask.in_queue(2000)
        self.assertIsNone(line(0x32, length=2))                 # its second entry cannot be read
        self.assertEqual(line(0x32, 0x32, 600), [0x32, 0x32, 600])
        self.assertEqual(line(), [])
        self.assertIsNone(line(0x32, length=11))                # more than it has room for
        self.assertIsNone(line(0x32, room=0))
        self.assertEqual(line(0x60), [0x60])                    # asked anew each time
        self.assertIsNone(ask.in_queue(1))                      # a unit
        self.assertIsNone(ask.in_queue(2001))                   # past the table
        self.m.put(BUILDING + 9, 'B', 1)
        self.assertIsNone(ask.in_queue(2000))                   # another player's now

    def test_unread_order_list(self):
        self.fails(UNIT + 0xD8)

    def test_unreadable_order_raises_view_error(self):
        node, at, vtable = UNIT + 0x100, UNIT + 0x180, 0x00B49C1C           # a GatherOrder's
        self.m.put(UNIT + 0xD8, 'iI', 1, node)
        self.m.put(node, 'III', node, node, at)
        self.m.put(at, 'IB', vtable, 0)
        self.m.put(at - 0x2C + 8, 'ii', 2000, 0)
        u = self.reader.read().units[0]
        self.assertEqual((u['job'], u['at'], u['idle'], u['orders']), ('gather', 2000, False, 1))
        for lost in (node + 4, node + 8, at, at - 0x2C + 8):
            self.fails(lost)

    def test_unread_diplomacy(self):
        self.fails(LEADERS_VA + 0x78)

    def test_a_gone_object_is_skipped(self):
        real = Daemon._unit_orders

        def dies(s, g, me, ids):
            self.m.put(UNIT + 0x208, 'BB', 0, 0)        # unit 2's slot is free now
            return real(s, g, me, ids)
        with mock.patch.object(Daemon, '_unit_orders', dies):
            self.assertEqual([u['id'] for u in self.reader.read().units], [1])

    def test_a_building_gone_between_the_table_and_its_queue(self):
        real, self.m.bad = units._objects, set()

        def table(g, who, end_off, first, *a, **kw):
            out = real(g, who, end_off, first, *a, **kw)
            if first == 2000 and who == 0:
                self.m.put(ARR + 4 * 2000, 'I', 0)
            return out
        with mock.patch.object(units, '_objects', table):
            self.assertEqual(self.reader.read().buildings, [])

    def test_building_type_names_are_read_once(self):
        self.reader.read()
        count = len(self.named)
        self.reader.read()
        self.assertEqual(len(self.named), count)

    def test_fast_reader(self):
        slow = self.reader.read()

        def never(addr, n):
            raise AssertionError('read through Frida: 0x%X' % addr)
        FastReader.opened = []
        with mock.patch.object(dumpwriter, 'Reader', lambda pid: FastReader(self.m, pid)):
            self.g.read = never
            reader = planview.ViewReader(self.d, now=lambda: self.clock[0])
            fast = reader.read()
            reader.read()
            self.assertEqual((fast.units, fast.buildings, fast.enemies), (slow.units, slow.buildings, slow.enemies))
            self.assertEqual([(r.pid, r.closed) for r in FastReader.opened], [(9, False)])
            self.m.bad = {BUILDING + 0x82}
            with self.assertRaises(planview.ViewError):
                reader.read()
            self.d.game = None
            with self.assertRaises(planview.ViewError):
                reader.read()
            self.assertTrue(FastReader.opened[0].closed)


def wsite(oid, percent, started=True, t=0x20E):
    return {'id': oid, 'type_index': t, 'percent': percent, 'started': started}


class WonderTest(Case):
    def setUp(self):
        super().setUp()
        NAMES[0x20E] = 'Pyramids'
        self.addCleanup(NAMES.pop, 0x20E)
        rows = [dict(ROWS[0], nation='Romans'), dict(ROWS[1], nation='Greeks'), ROWS[2]]
        p = mock.patch.object(Daemon, 'players', lambda s, g, calls=True: rows)
        p.start()
        self.addCleanup(p.stop)

    def test_wonders_of_all_players_with_the_honest_view(self):
        self.sites = {1: [wsite(2031, 0, False)], 2: [wsite(2040, 55), wsite(7, 12)]}
        self.g.seen = {(1, 7)}
        v = self.reader.read()
        self.assertEqual(v.wonders, [
            {'who': 1, 'name': 'Pyramids', 'type_index': 0x20E, 'id': 2031, 'percent': 0},
            {'who': 2, 'name': 'Pyramids', 'type_index': 0x20E, 'id': None, 'percent': 55},
            {'who': 2, 'name': 'Pyramids', 'type_index': 0x20E, 'id': 7, 'percent': 12}])
        self.assertEqual(v.nations, {1: 'Romans', 2: 'Greeks'})
        self.d.sight = 'engine'
        self.assertEqual([w['id'] for w in self.reader.read().wonders], [2031, 2040, 7])

    def test_unstarted_foundation_of_another_is_absent(self):
        self.sites = {2: [wsite(2040, 0, False)]}
        self.assertEqual(self.reader.read().wonders, [])

    def test_finished_wonders_and_their_winner(self):
        self.done, self.winners = [0x20E], {0x20E: 2}
        self.assertEqual(self.reader.read().built_wonders, {0x20E: 2})
        self.winners = {0x20E: 1}           # taken over: asked again after the slow reads' time
        self.assertEqual(self.reader.read().built_wonders, {0x20E: 2})
        self.clock[0] += 5.1
        self.assertEqual(self.reader.read().built_wonders, {0x20E: 1})

    def test_an_unread_winner(self):
        self.done = [0x20E]                 # has_wonder raises KeyError
        self.assertEqual(self.reader.read().built_wonders, {0x20E: None})


class PercentTest(Case):
    """How far the sites nobody builds are (planpercent.py)."""
    def setUp(self):
        super().setUp()
        self.asked, self.needs, self.work = [], {2031: 200, 2032: 100}, {2031: 90, 2032: 10}
        self.houses = [self.house(2031), self.house(2032), self.house(2000, built=True)]

        def needed(g, who, oid):
            self.asked.append(oid)
            if self.needs[oid] is None:
                raise RuntimeError('the job timed out')
            return self.needs[oid]
        for owner, name, fn in ((sitereads, 'needed', needed),
                                (sitereads, 'percent', lambda g, who, oid, needs: 100 * self.work[oid] // needs),
                                (Daemon, '_own_buildings', lambda s, g, me, strict=False: [dict(b) for b in self.houses])):
            p = mock.patch.object(owner, name, fn)
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def house(oid, built=False):
        return {'id': oid, 'type': 'Farm', 'type_index': 0x1A5, 'x': 28, 'y': 28, 'hp': 100, 'max_hp': 200, 'city': 0,
                'built': built, 'queued': 0}

    def percents(self, at, sites=()):
        self.g.rpc.frame = int(at * 15)
        return [b['percent'] for b in self.reader.read(sites=sites).buildings]

    def test_sites_nobody_builds(self):
        self.assertEqual(self.percents(60), [45, 10, None])
        self.assertEqual(self.asked, [2031, 2032])

    def test_what_a_site_needs_is_asked_every_five_game_seconds(self):
        self.percents(60)
        self.work[2031] = 80                            # hits of an enemy are seen at once
        self.assertEqual(self.percents(64), [40, 10, None])
        self.assertEqual(self.asked, [2031, 2032])
        self.percents(65)
        self.assertEqual(self.asked, [2031, 2032] * 2)

    def test_a_site_somebody_builds_is_asked_only_when_an_order_names_it(self):
        self.reads[1] = under_way(order(unitorders.BUILD_AT, (1, 2031)))
        self.assertEqual(self.percents(60), [None, 10, None])
        self.assertEqual(self.percents(61, [(None, 2031)]), [45, 10, None])
        self.assertEqual(self.percents(62, [(1, 2031)]), [45, 10, None])

    def test_a_failed_read_costs_neither_the_view_nor_the_time_of_the_others(self):
        self.needs[2031] = None
        self.assertEqual(self.percents(60), [None, None, None])
        self.assertEqual(self.asked, [2031])
        self.assertEqual(self.percents(61), [None, 10, None])
        self.assertEqual(self.asked, [2031, 2032])      # the one that failed waits its five seconds too

    def test_a_wonders_percent_is_the_one_already_read(self):
        self.sites = {1: [wsite(2031, 33)]}
        self.assertEqual(self.percents(60), [33, 10, None])
        self.assertEqual(self.asked, [2032])


class AllySiteTest(Case):
    """The sites of others that orders name: read under the order tool's sight test."""
    def setUp(self):
        super().setUp()
        self.theirs, self.finished, self.tiles = [dict(unit(2040, 40, 40), type='Barracks', type_index=0x1AB)], False, []
        test = self

        class Sites(World):
            def built(self, who, oid):
                return test.finished
        for name, fn in dict(_order_world=lambda s, g, me, insight: Sites(me),
                             _buildings_of=lambda s, g, who, strict=False: [dict(b) for b in test.theirs]
                             if who == 3 else []).items():
            p = mock.patch.object(Daemon, name, fn)
            p.start()
            self.addCleanup(p.stop)
        def looked(g, me, objects=(), tiles=(), bounds=None, timing=None):
            seen = {(w, o): (w - 1, o) in g.seen for w, o in objects}       # by the leader index, as Game.seen
            return seen, {}, {t: t in test.tiles for t in tiles}, None
        p = mock.patch.object(planview.sight, 'check_all', looked)
        p.start()
        self.addCleanup(p.stop)

    def read(self):
        return self.reader.read(sites=[(None, 2000), (1, 2000), (3, 2040)]).ally_sites

    def test_seen(self):
        self.g.seen = {(2, 2040)}
        self.assertEqual(self.read(), {(3, 2040): {'type': 'Barracks', 'type_index': 0x1AB, 'x': 40, 'y': 40,
                                                   'built': False}})
        self.finished = None                        # unread: not a fact
        self.assertEqual(self.read(), {})

    def test_unseen_is_unknown_and_gone_needs_its_tile_in_sight(self):
        self.assertEqual(self.read(), {})           # never seen
        self.g.seen = {(2, 2040)}
        self.read()
        self.g.seen = set()
        self.assertEqual(self.read(), {})           # out of sight
        self.theirs = []
        self.assertEqual(self.read(), {})           # nothing tells it is gone
        self.tiles = [(40, 40)]
        self.assertEqual(self.read(), {(3, 2040): None})

    def test_gone_with_matrix_vision(self):
        self.d.sight, self.theirs = 'engine', []
        self.assertEqual(self.read(), {(3, 2040): None})


class UnknownTest(Case):
    def test_an_unknown_caravan_maximum_is_asked_again(self):
        answers = [None, 4, 9]
        with mock.patch.object(Daemon, '_caravan_max', lambda s, g, me: answers.pop(0)):
            self.assertEqual([self.reader.read().caravan_max for _ in range(3)], [None, 4, 4])

    def test_an_unknown_income_is_asked_again_at_the_next_read(self):
        asked = []
        with mock.patch.object(Daemon, '_income_terms', lambda s, g, ask=True: asked.append(ask)):
            self.reader.read()
            self.reader.read()
        self.assertEqual(len(asked), 2)

    def test_menu_without_the_stock_is_an_error(self):
        ask = planask.GameAsk(self.d, now=lambda: self.clock[0])
        entries = [{'code': 0, 'type': 0x1A5, 'disabled': 0}]
        with mock.patch.object(Daemon, '_options_job', lambda s, g, me, groups, mode=0, data=0: {
                'groups': [{'ids': groups[0]['ids'], 'entries': entries}]}), \
                mock.patch.object(Daemon, 'option_names', lambda s: {}), \
                mock.patch.object(Daemon, '_button_name', lambda s, g, t: NAMES.get(t)), \
                mock.patch.object(Daemon, '_prices', lambda s, g, types: {t: ([0] * 6, None) for t in types}):
            with self.assertRaises(planview.ViewError):
                ask.menu()

    def test_events_past_the_current_frame_are_the_last_matchs(self):
        self.g.rpc.drains = [{'events': [E('died', 5000, 0, id=1, x=1, y=1, type=0x32, seen=1),
                                         E('died', 890, 0, id=2, x=1, y=1, type=0x32, seen=1)], 'dropped': 0}]
        self.assertEqual([e['frame'] for e in self.reader.read().events], [890])


if __name__ == '__main__':
    unittest.main()
