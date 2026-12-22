"""planview: one read of the match for the plan (View) and the questions it asks the game (GameAsk)."""
import struct
import unittest
from unittest import mock

from _game_fixtures import FakeSym  # noqa: E402  (sets the path and the tests' own state)
from daemon import Daemon  # noqa: E402
import events  # noqa: E402
import planview  # noqa: E402
import playcheck  # noqa: E402
import tiles  # noqa: E402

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


class World:
    def __init__(self, me):
        self.me = me

    def is_enemy(self, who):
        return who == 2

    def state(self, name, oid):
        return 2000 if oid == 2 else -1


class Case(unittest.TestCase):
    def setUp(self):
        self.g = Game()
        self.d = Daemon(sym=FakeSym(), types=object())
        self.d.game, self.d.sight, self.d.play_mode = self.g, 'insight', 'wire'
        self.d.recorder = None
        self.clock = [100.0]
        self.cities = [CITY]
        self.own = OWN
        patches = dict(
            _me=lambda s, g: ME, players=lambda s, g, calls=True: ROWS,
            _units_of=lambda s, g, who: [dict(u) for u in (self.own if who == ME else THEIRS.get(who, []))],
            _buildings_of=lambda s, g, who: [],
            _own_buildings=lambda s, g, me: [{'id': 2000, 'type': 'Barracks', 'type_index': 0x1AB, 'x': 28, 'y': 28,
                                              'hp': 100, 'max_hp': 200, 'city': 0, 'built': True, 'queued': 1}],
            _idle_flags=lambda s, g, me, ids: {i: i == 1 for i in ids},
            _order_reads=lambda s, g, me, jobs: [{'id': i, 'orders': 0 if i == 1 else 2} for i in jobs[0]['sent']],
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
        self.assertEqual((u[1]['inside'], u[2]['inside']), (False, True))
        self.assertEqual((u[1]['group'], u[3]['group'], u[1]['gathers']), (None, 'guard', None))
        b = v.buildings[0]
        self.assertEqual((b['id'], b['city'], b['built'], b['queued'], b['hp'], b['hurt']),
                         (2000, 0, True, 1, 100, True))
        self.assertEqual(v.cities, [{'index': 0, 'name': 'Alpha', 'tx': 30, 'ty': 30, 'radius': 8}])
        self.assertEqual((v.goods[0]['type'], v.caravan_max), ('Silk', 3))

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
        with mock.patch.object(Daemon, '_idle_flags', lambda s, g, me, ids: {i: None if i == 2 else False
                                                                           for i in ids}):
            self.assertEqual([u['id'] for u in self.reader.read().units], [1, 3])
        with mock.patch.object(Daemon, '_idle_flags', lambda s, g, me, ids: {i: None for i in ids}):
            with self.assertRaises(planview.ViewError):
                self.reader.read()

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
            _type_info=lambda s, g, p: {'xs': 3, 'ys': 3},
            _prices=lambda s, g, types: {t: ([0, 60, 0, 0, 0, 0], [0] * 6) for t in types})
        for name, fn in patches.items():
            p = mock.patch.object(Daemon, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.ask = planview.GameAsk(self.d, now=lambda: self.clock[0])

    def test_queueable_lists_blocked_entries(self):
        got = {q['type']: q for q in self.ask.queueable(2000)}
        self.assertEqual(got[0x32], dict(got[0x32], name='Citizen', kind='unit', ok=True, why=None,
                                         cost={'food': 20}))
        self.assertEqual((got[600]['kind'], got[600]['ok'], got[600]['why']), ('tech', False, 'too few resources'))

    def test_upgrade_the_panel_enables(self):
        self.entries = [button(0x60, 50, avail=2)]
        got = self.ask.queueable(2000)[0]
        self.assertEqual((got['ok'], got['upgrade']), (True, True))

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

    def test_menu_and_price(self):
        self.entries = [{'code': 0, 'type': 0x1A5, 'disabled': 0}]
        self.assertEqual(self.ask.menu(), [{'name': 'Farm', 'type': 0x1A5, 'ok': False,
                                           'why': 'too few resources', 'cost': {'timber': 60}}])
        self.assertEqual(self.ask.price('Farm'), {'timber': 60})
        self.assertEqual(self.ask.price('Nothing'), {})

    def test_price_unread_is_an_error(self):
        with mock.patch.object(Daemon, '_prices', lambda s, g, types: {}):
            with self.assertRaises(planview.ViewError):
                self.ask.price('Farm')

    def test_resolve(self):
        self.assertEqual([self.ask.resolve(n) for n in ('citizen', 'Farm', 'Mathematics', 'Nothing', None)],
                         [0x32, 0x1A5, 600, None, None])

    def test_research_is_read_from_the_game_and_kept_for_the_tick_only(self):
        self.assertEqual(self.ask.research('Mathematics'), 'open')
        self.g.truths = (planview.ordertables.FN['researching'],)
        self.assertEqual(self.ask.research('Mathematics'), 'open')
        self.g.rpc.frame += 15
        self.assertEqual(self.ask.research('Mathematics'), 'under way')
        self.g.rpc.frame += 15
        self.g.truths = (planview.ordertables.FN['has_tech'],)
        self.assertEqual(self.ask.research('Mathematics'), 'done')
        self.g.rpc.frame += 15
        self.g.fail = 'call'
        self.assertIsNone(self.ask.research('Mathematics'))
        self.assertIsNone(self.ask.research('Nothing'))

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
        for call in (lambda: self.ask.menu(), lambda: self.ask.queueable(2000), lambda: self.ask.resolve('Farm')):
            with self.assertRaises(planview.ViewError):
                call()


if __name__ == '__main__':
    unittest.main()
