"""The In sight filter (sight.py) and the reads it limits: state, units, seen and tile on Play-by-Wire + In sight
show only what the player could see; on Engine they give the whole picture, the lines In sight would hide marked
'[engine] ' (docs/wire-play.md, "Information" -> "Reads, pulled")."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
import mcp_tools  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
import sight  # noqa: E402
from symbols import Symbols  # noqa: E402
import test_tiles  # noqa: E402
import tiles  # noqa: E402
import units  # noqa: E402
from game import AGENT_SRC  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]
S = Symbols.load(MAP)
P = PdbTypes.load(PDB)

ME = {'player': 1, 'leader': 0, 'name': 'Ann', 'nation': 'Romans', 'human': True, 'you': True, 'defeated': False,
      'age': 'Classical', 'age_index': 1, 'score': 50,
      'treasury': {'food': 111, 'timber': 0, 'wealth': 0, 'knowledge': 0, 'metal': 0, 'oil': 0},
      'rate': {'food': 0, 'timber': 0, 'wealth': 0, 'knowledge': 0, 'metal': 0, 'oil': 0},
      'cities': 1, 'military': 2, 'techs': {'military': 0, 'civic': 0, 'commerce': 0, 'science': 0}}
ENEMY = dict(ME, player=2, leader=1, name='Bo', nation='Chinese', human=False, you=False, age='Medieval',
             age_index=2, score=120, treasury=dict(ME['treasury'], food=777), cities=4, military=30,
             techs={'military': 3, 'civic': 2, 'commerce': 1, 'science': 4})
ALLY = dict(ENEMY, player=3, leader=2, name='Cy', nation='Germans', age='Classical', age_index=1, score=90,
            treasury=dict(ME['treasury'], food=555), cities=2, military=9)


def unit(oid, kind='Hoplite', x=10, y=10):
    return {'id': oid, 'type': kind, 'military': True, 'x': x, 'y': y, 'hp': 50, 'max_hp': 50}


UNITS = {1: [unit(0, 'Citizen', 3, 3), unit(1)], 2: [unit(5, x=30, y=20), unit(6, x=60, y=60)],
         3: [unit(7, x=12, y=12), unit(8, x=70, y=70)]}
BUILDINGS = {1: [unit(2000, 'Small City', 4, 4)], 2: [unit(2000, 'Barracks', 31, 21), unit(2001, 'Large City', 80, 80)],
             3: [unit(2000, 'Small City', 13, 13)]}


class FakeRpc:
    def __init__(self):
        self.jobs = []

    def status(self):
        return {'mp': False, 'playing': True, 'frame': 900, 'paused': False}


class FakeGame(test_tiles.FakeGame):
    """The tile test's game, with the sight job answered from visible {(leader, id): (seen, now)}, explored
    {(x, y)} and in_sight {(x, y)} (default: the explored tiles); fail=True makes the sight job fail."""
    def __init__(self, visible=None, explored=(), job_result=None, fail=False, in_sight=None):
        super().__init__(test_tiles.world_memory(), job_result or {'cities': test_tiles.JOB_CITIES})
        self.rpc = FakeRpc()
        self.sym = S
        self.visible = visible or {}
        self.explored = set(explored)
        self.in_sight = set(explored if in_sight is None else in_sight)
        self.fail = fail

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        if kind != 'sees':
            return dict(self.job_result)
        if self.fail:
            raise RuntimeError('deadline of 3000 ms passed with the pump running')
        objs = []
        for who, oid in args['objects']:
            v = self.visible.get((who, oid))
            objs.append(None if v is None else list(v))
        return {'objects': objs, 'tiles': [[tuple(t) in self.explored, tuple(t) in self.in_sight]
                                           for t in args['tiles']]}


def daemon(game, sight_mode='insight', play_mode='wire', players=(ME, ENEMY, ALLY)):
    d = Daemon(sym=S, types=P)
    d.game = game
    d.play_mode, d.sight = play_mode, sight_mode
    rows = [dict(r) for r in players]
    names = {0x19E: 'Small Town', 0x19F: 'Small City', 0x1A5: 'Farm'}
    patches = [mock.patch.object(Daemon, '_me', lambda self, g: 1),
               mock.patch.object(Daemon, 'players', lambda self, g, shared=False: [dict(r) for r in rows]),
               mock.patch.object(Daemon, '_units_of', lambda self, g, who: [dict(u) for u in UNITS.get(who, [])]),
               mock.patch.object(Daemon, '_buildings_of',
                                 lambda self, g, who: [dict(b) for b in BUILDINGS.get(who, [])]),
               mock.patch.object(Daemon, '_ui', lambda self, g: {'mode': 0, 'selected': 0, 'camera': [1, 2]}),
               mock.patch.object(Daemon, 'type_name', lambda self, g, i, shown=True: names.get(i)),
               mock.patch('ctw.summary', lambda g: None),
               # the fake game stands at frame 900, 1:00, when the play check's first block is due; its own reads
               # (tile, call) are not what these tests count (test_playcheck covers it)
               mock.patch.object(Daemon, '_play_check_lines', lambda self: [])]
    for p in patches:
        p.start()
    d._patches = patches
    return d


class SightCase(unittest.TestCase):
    def run_op(self, d, op, args=None):
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        rep = d.handle({'op': op, 'args': dict(args or {})})
        self.assertTrue(rep['ok'], rep.get('error'))
        return rep['data']


class FilterTest(unittest.TestCase):
    def test_filter_players_keeps_own_whole(self):
        rows = sight.filter_players([dict(ME), dict(ENEMY)], 1)
        self.assertEqual(rows[0]['treasury'], ME['treasury'])
        self.assertNotIn('treasury', rows[1])
        self.assertNotIn('techs', rows[1])
        self.assertEqual((rows[1]['age'], rows[1]['score'], rows[1]['name']), ('Medieval', 120, 'Bo'))
        self.assertTrue(rows[1]['shared'])

    def test_filter_objects(self):
        g = FakeGame(visible={(1, 5): (True, None), (1, 6): (False, None), (1, 2001): (True, False)})
        objs = [dict(u, who=1) for u in UNITS[1]] + [dict(u, who=2) for u in UNITS[2]] + \
            [dict(b, who=2) for b in BUILDINGS[2]] + [{'id': 1, 'who': None}]
        got = [(o['who'], o['id']) for o in sight.filter_objects(g, 1, objs)]
        # own objects whole; another's unit when seen now; a building only when in sight now (+0x17C); an object
        # with no owner and anything the job did not answer (2000) is not seen
        self.assertEqual(got, [(1, 0), (1, 1), (2, 5)])
        kind, args = g.jobs[0]
        self.assertEqual(kind, 'sees')
        self.assertEqual(args['me'], 0)
        self.assertEqual(args['objects'], [[1, 5], [1, 6], [1, 2000], [1, 2001]])
        # the only functions the job may call through a vtable: the named is_seen / is_now_seen implementations
        self.assertEqual(args['seen_fns'], [0x005D8160, 0x00607A60, 0x0062E1A0, 0x00642BD0, 0x00661F10, 0x0066E4C0,
                                            0x00677850])
        self.assertEqual(args['now_fns'], [0x0062E130, 0x00642CA0])
        self.assertEqual((S.name_at(sight.WAS_SEEN), S.name_at(sight.TILE_SEEN)),
                         ('WorldData::was_seen', 'WorldData::is_seen'))

    def test_no_symbols_no_calls(self):
        g = FakeGame(visible={(1, 5): (True, None)})
        g.sym = None                                         # no map: the job may call no object function
        self.assertEqual(sight.allowed_functions(None), {'seen': [], 'now': []})
        sight.check(g, 1, [(2, 5)])
        self.assertEqual((g.jobs[-1][1]['seen_fns'], g.jobs[-1][1]['now_fns']), ([], []))

    def test_sees_and_explored(self):
        g = FakeGame(visible={(1, 5): (True, None)}, explored={(3, 4)})
        self.assertEqual(sight.check_all(g, 1, tiles=[(3, 4)], bounds=(16, 16))[2], {(3, 4): True})
        g.in_sight = set()
        self.assertEqual(sight.check_all(g, 1, tiles=[(3, 4)], bounds=(16, 16))[1:3],
                         ({(3, 4): True}, {(3, 4): False}))
        self.assertTrue(sight.sees(g, 1, (2, 5)))
        self.assertFalse(sight.sees(g, 1, (2, 6)))
        self.assertTrue(sight.sees(g, 1, (1, 77)))           # own: no job needed
        self.assertTrue(sight.explored(g, 1, 3, 4))
        self.assertFalse(sight.explored(g, 1, 9, 9))

    def test_unreadable_is_not_seen(self):
        g = FakeGame(visible={(1, 5): (True, None)}, explored={(3, 4)}, fail=True)
        self.assertFalse(sight.sees(g, 1, (2, 5)))
        self.assertFalse(sight.explored(g, 1, 3, 4))
        seen, explored, err = sight.check(g, 1, [(2, 5)], [(3, 4)])
        self.assertEqual((seen, explored), ({(2, 5): False}, {(3, 4): False}))
        self.assertIn('deadline', err)

    def test_mark(self):
        self.assertEqual(sight.mark(['a', 'b', 'c'], ['a', 'c']), ['a', '[engine] b', 'c'])


class StateTest(SightCase):
    def test_state_insight_hides_treasury(self):
        data = self.run_op(daemon(FakeGame()), 'state')
        rows = {p['player']: p for p in data['state']['players']}
        self.assertEqual(rows[1]['treasury'], ME['treasury'])
        for who in (2, 3):
            self.assertNotIn('treasury', rows[who])
            self.assertNotIn('techs', rows[who])
            self.assertNotIn('cities', rows[who])
            self.assertIn('age', rows[who])
            self.assertIn('score', rows[who])
            self.assertIn('name', rows[who])
        text = '\n'.join(data['lines'])
        self.assertNotIn('777', text)
        self.assertNotIn('555', text)
        self.assertIn('food 111', text)
        self.assertIn('Medieval Age, score 120', text)
        self.assertNotIn('[engine]', text)

    def test_state_engine_whole(self):
        data = self.run_op(daemon(FakeGame(), sight_mode='engine'), 'state')
        rows = {p['player']: p for p in data['state']['players']}
        self.assertEqual(rows[2]['treasury']['food'], 777)
        self.assertEqual(rows[2]['techs']['science'], 4)
        for line in data['lines']:
            if '777' in line or '555' in line or 'techs military 3' in line:
                self.assertTrue(line.startswith('[engine] '), line)
        own = [ln for ln in data['lines'] if 'food 111' in ln]
        self.assertEqual(len(own), 1)
        self.assertFalse(own[0].startswith('[engine]'))
        self.assertTrue(any(ln.startswith('[engine] ') and '777' in ln for ln in data['lines']))
        self.assertIn('   Medieval Age, score 120', data['lines'])       # shared: not marked


class UnitsTest(SightCase):
    def test_units_insight_only_seen(self):
        g = FakeGame(visible={(1, 5): (True, None), (1, 6): (False, None)})
        data = self.run_op(daemon(g), 'units', {'enemies': True})
        self.assertEqual([u['id'] for u in data['units'][2]], [5])
        self.assertEqual([u['id'] for u in data['units'][1]], [0, 1])
        text = '\n'.join(data['lines'])
        self.assertNotIn('(60, 60)', text)
        self.assertNotIn('30 military', text)
        self.assertIn('player 2: 1 unit seen now', text)
        self.assertNotIn('[engine]', text)

    def test_units_of_another_player(self):
        g = FakeGame(visible={(1, 5): (False, None), (1, 6): (False, None)})
        data = self.run_op(daemon(g), 'units', {'who': 2})
        self.assertEqual(data['units'][2], [])
        self.assertIn('player 2: none seen now', data['lines'])

    def test_units_engine_marks_only_the_unseen(self):
        g = FakeGame(visible={(1, 5): (True, None), (1, 6): (False, None)})
        data = self.run_op(daemon(g, sight_mode='engine'), 'units', {'enemies': True})
        self.assertEqual([(u['id'], u['seen']) for u in data['units'][2]], [(5, True), (6, False)])
        self.assertIn('player 2: 1 unit seen now, 1 military', data['lines'])          # as In sight shows it
        self.assertIn('  1 Hoplite around tile (30, 20): ids 5', data['lines'])
        hidden = [ln for ln in data['lines'] if '(60, 60)' in ln or '(41, 41)' in ln or 'not seen now' in ln]
        self.assertEqual(len(hidden), 4)                                               # players 2 and 3
        for ln in hidden:
            self.assertTrue(ln.startswith('[engine] '), ln)
        self.assertFalse(data['lines'][0].startswith('[engine]'))     # own
        self.assertEqual([k for k, _a in g.jobs], ['sees'])            # one job

    def test_failed_sight_job_shows_nothing_of_others(self):
        g = FakeGame(visible={(1, 5): (True, None)}, fail=True)
        data = self.run_op(daemon(g), 'units', {'enemies': True})
        self.assertEqual(data['units'][2], [])
        text = '\n'.join(data['lines'])
        self.assertIn('sight could not be read', text)


class AlliesTest(SightCase):
    def test_allies_through_sight_only(self):
        g = FakeGame(visible={(2, 7): (True, None), (2, 8): (False, None), (2, 2000): (True, True)})
        d = daemon(g)
        data = self.run_op(d, 'state')
        ally = next(p for p in data['state']['players'] if p['player'] == 3)
        self.assertNotIn('treasury', ally)
        self.assertNotIn('555', '\n'.join(data['lines']))
        data = d.handle({'op': 'units', 'args': {'who': 3}})['data']
        self.assertEqual([u['id'] for u in data['units'][3]], [7])
        data = d.handle({'op': 'seen', 'args': {'who': 3}})['data']
        self.assertEqual([(o['kind'], o['id']) for o in data['objects'][3]], [('unit', 7), ('building', 2000)])


class SeenTest(SightCase):
    VIS = {(1, 5): (True, None), (1, 6): (False, None), (1, 2000): (True, True), (1, 2001): (True, False),
           (2, 7): (False, None), (2, 8): (False, None), (2, 2000): (False, False)}

    def test_seen_insight(self):
        g = FakeGame(visible=self.VIS)
        data = self.run_op(daemon(g), 'seen')
        objs = data['objects']
        self.assertEqual([(o['kind'], o['id']) for o in objs[2]], [('unit', 5), ('building', 2000)])
        self.assertEqual(objs[3], [])
        self.assertNotIn(1, objs)                                    # not your own
        text = '\n'.join(data['lines'])
        self.assertIn('Barracks', text)
        self.assertNotIn('Large City', text)                         # ever seen, not in sight now
        self.assertNotIn('(60, 60)', text)
        self.assertNotIn('[engine]', text)
        self.assertEqual(len([k for k, _a in g.jobs if k == 'sees']), 1)   # one round trip

    def test_seen_engine_marks_the_hidden(self):
        g = FakeGame(visible=self.VIS)
        data = self.run_op(daemon(g, sight_mode='engine'), 'seen')
        self.assertEqual(len(data['objects'][2]), 4)
        hidden = [ln for ln in data['lines'] if 'Large City' in ln or '(60, 60)' in ln]
        self.assertTrue(hidden)
        for ln in hidden:
            self.assertTrue(ln.startswith('[engine] '), ln)
        shown = [ln for ln in data['lines'] if 'Barracks' in ln]
        self.assertTrue(shown and not shown[0].startswith('[engine]'), shown)
        self.assertEqual({o['id']: o['seen'] for o in data['objects'][2]}, {5: True, 6: False, 2000: True,
                                                                             2001: False})

    def test_seen_of_yourself_refused(self):
        d = daemon(FakeGame())
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        rep = d.handle({'op': 'seen', 'args': {'who': 1}})
        self.assertFalse(rep['ok'])
        self.assertIn('units', rep['error'])


class TileTest(SightCase):
    def test_tile_unexplored_hidden(self):
        g = FakeGame(explored=())
        data = self.run_op(daemon(g), 'tile', {'x': 5, 'y': 6})
        self.assertEqual(data['lines'], ['tile (5, 6): unexplored'])
        self.assertFalse(data['explored'])
        for k in ('terrain', 'territory', 'objects', 'city', 'nearest_city', 'occupied'):
            self.assertNotIn(k, data)

    def test_tile_explored_filters_objects(self):
        g = FakeGame(visible={(1, 3): (False, None)}, explored={(5, 6), (6, 6), (4, 4)})
        data = self.run_op(daemon(g), 'tile', {'x': 5, 'y': 6})
        self.assertTrue(data['explored'])
        got = [(o['kind'], o['id']) for o in data['objects']]
        self.assertEqual(got, [('building', 2000), ('goods', 0)])     # own building, the goods; not unit #3
        text = '\n'.join(data['lines'])
        self.assertNotIn('Hoplite', text)
        self.assertNotIn('next claim', text)                         # the runner-up claim is not on the map
        self.assertIsNone(data['territory'].get('runner_up'))
        self.assertIn('city: Rome', text)                            # its centre (6, 6) is explored
        self.assertNotIn('[engine]', text)
        sees = [a for k, a in g.jobs if k == 'sees']
        self.assertEqual(len(sees), 1)
        self.assertEqual(sees[0]['objects'], [[1, 3]])

    def test_tile_city_centre_unexplored(self):
        g = FakeGame(explored={(5, 6)})
        data = self.run_op(daemon(g), 'tile', {'x': 5, 'y': 6})
        text = '\n'.join(data['lines'])
        self.assertNotIn('Rome', text)
        self.assertIsNone(data['city'])
        self.assertIsNone(data['nearest_city'])

    def test_tile_marks_stay_for_own_building(self):
        g = FakeGame(explored={(6, 6)}, visible={})
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        # tile (6, 6): own building 2000 shows, so its marks stay; the goods' tile (4, 4) is not explored
        data = d.handle({'op': 'tile', 'args': {'x': 6, 'y': 6}})['data']
        self.assertIn('building', data['terrain']['tile_marks'])
        self.assertEqual([o['kind'] for o in data['objects']], ['building'])
        self.assertTrue(data['occupied'])

    def test_insight_view_hides_a_hidden_building(self):
        r = test_tiles.TileReadTest('test_off_map')
        r.setUp()
        info = r.read(6, 6)
        info['objects'][0]['who'] = 1                        # building 2000 is now another player's, not seen
        view = tiles.insight_view(info, 0, lambda o: False, lambda t: True)
        self.assertNotIn('building', view['terrain']['tile_marks'])
        self.assertNotIn('mask', view['terrain'])
        self.assertEqual([o['kind'] for o in view['objects']], ['goods'])
        self.assertTrue(view['occupied'])                    # the goods
        info['objects'] = info['objects'][:1]
        view = tiles.insight_view(info, 0, lambda o: False, lambda t: True)
        self.assertFalse(view['occupied'])
        self.assertIn('free: yes', tiles.lines_for(view))
        self.assertIsNone(tiles.insight_view(info, 0, lambda o: True, lambda t: False))

    def info_55(self):
        r = test_tiles.TileReadTest('test_off_map')
        r.setUp()
        return r.read(5, 6)

    def test_insight_view_is_an_allowlist(self):
        info = self.info_55()
        info['terrain']['tile_marks'] += ['gathered from', 'blocked', 'tree', 'river', 'something new']
        info['terrain']['block_marks'] += ['road', 'goody', 'building', 'coast', 'something new']
        info['future_key'] = 'secret'
        info['territory']['future'] = 1
        info['objects'][1]['future'] = 1
        view = tiles.insight_view(info, 0, lambda o: False, lambda t: True, lambda t: False)
        self.assertNotIn('future_key', view)
        self.assertEqual(set(view['territory']), {'owner', 'runner_up'})
        self.assertNotIn('future', view['objects'][0])
        # not in sight now: only terrain marks; the city is shown (its centre explored), so its radius mark too
        self.assertEqual(view['terrain']['tile_marks'], ['city radius', 'river'])
        self.assertEqual(view['terrain']['block_marks'], ['coast'])
        self.assertFalse(view['in_sight'])
        # in sight now: what changes too (road, tree, goody); 'gathered from', 'blocked', the block's building and
        # anything unnamed never
        view = tiles.insight_view(info, 0, lambda o: False, lambda t: True, lambda t: True)
        self.assertEqual(view['terrain']['tile_marks'], ['road', 'city radius', 'tree', 'river'])
        self.assertEqual(view['terrain']['block_marks'], ['road', 'goody', 'coast'])
        self.assertEqual(set(view['terrain']), {'land_index', 'land', 'water', 'block_land', 'region', 'tile_marks',
                                                'block_marks'})

    def test_insight_view_city_radius_only_with_the_city(self):
        info = self.info_55()
        explored = lambda t: tuple(t) == (5, 6)                 # noqa: E731  the city's centre (6, 6) is not
        view = tiles.insight_view(info, 0, lambda o: False, explored, lambda t: True)
        self.assertIsNone(view['city'])
        self.assertIsNone(view['in_city_radius'])
        self.assertNotIn('city radius', view['terrain']['tile_marks'])
        text = '\n'.join(tiles.lines_for(view))
        self.assertNotIn('radius', text)
        self.assertIn('city: none (none seen)', text)

    def test_tile_engine_marks(self):
        g = FakeGame(visible={(1, 3): (False, None)}, explored={(5, 6), (6, 6)})
        data = self.run_op(daemon(g, sight_mode='engine'), 'tile', {'x': 5, 'y': 6})
        self.assertIn('objects', data)
        hop = [ln for ln in data['lines'] if 'Hoplite' in ln]
        self.assertEqual(len(hop), 1)
        self.assertTrue(hop[0].startswith('[engine] '), hop[0])
        terr = [ln for ln in data['lines'] if 'territory' in ln][0]
        self.assertTrue(terr.startswith('[engine] '), terr)          # names the next claim
        city = [ln for ln in data['lines'] if 'Rome' in ln][0]
        self.assertFalse(city.startswith('[engine]'), city)

    def test_tile_engine_unexplored_all_marked(self):
        data = self.run_op(daemon(FakeGame(explored=()), sight_mode='engine'), 'tile', {'x': 5, 'y': 6})
        self.assertTrue(data['lines'])
        for ln in data['lines']:
            self.assertTrue(ln.startswith('[engine] '), ln)

    def test_tile_build_for_another_player_refused(self):
        d = daemon(FakeGame(explored={(5, 6)}))
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        rep = d.handle({'op': 'tile', 'args': {'x': 5, 'y': 6, 'build': 'farm', 'who': 2}})
        self.assertFalse(rep['ok'])
        self.assertIn('your own', rep['error'])


class ReadersTest(unittest.TestCase):
    def test_player_buildings_from_2000(self):
        import struct
        m = test_tiles.world_memory()
        objs = bytearray(m.read(test_tiles.OBJECTS, 0x220))
        struct.pack_into('<i', objs, 0x184 + 4 * 0, 2001)      # leader 0: building ids 2000 .. 2000
        m.put(test_tiles.OBJECTS, objs)
        m.regions.reverse()                                    # the new table first
        g = FakeGame()
        g.read = m.read
        got = units.player_buildings(g, 0, lambda p: 'Small City')
        self.assertEqual([(b['id'], b['type'], b['x'], b['y']) for b in got], [(2000, 'Small City', 6.5, 6.5)])

    def test_ctw_shared_summary(self):
        import ctw
        me = {'leader': 0, 'nation': 'Romans', 'tribute': 40, 'strength': 9, 'vassal_of': -1, 'names': ['Italy']}
        rival = {'leader': 1, 'nation': 'Huns', 'tribute': 70, 'strength': 30, 'vassal_of': -1, 'stance': 'war',
                 'names': ['Hungary', 'Poland']}
        s = {'round': 3, 'age': 'Classical', 'turns_per_age': 4, 'ending_age': 'Information', 'difficulty': 'Easy',
             'map': None, 'you': me, 'leaders': [me, rival], 'unowned': []}
        shared = ctw.shared_summary(s)
        self.assertEqual(shared['you']['tribute'], 40)
        self.assertIsNone(shared['leaders'][1]['tribute'])
        self.assertEqual(rival['tribute'], 70)                 # the original is left alone
        text = '\n'.join(ctw.summary_lines(shared))
        self.assertNotIn('70', text)
        self.assertIn('Huns (war): 2: Hungary, Poland', text)
        marked = sight.mark(ctw.summary_lines(s), ctw.summary_lines(shared))
        self.assertTrue(any(ln.startswith('[engine] ') and 'tribute 70' in ln for ln in marked))


class SwitchTest(unittest.TestCase):
    def test_filtered_reads_run(self):
        from rules import FILTER_BUILT
        self.assertEqual(FILTER_BUILT, {'state', 'units', 'roster', 'seen', 'tile', 'events', 'can', 'options', 'sites', 'cities',
                                        'diplomacy', 'campaign', 'board', 'playcheck'})   # events .. playcheck: own tests
        d = daemon(FakeGame())
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        rep = d.handle({'op': 'state'})
        self.assertTrue(rep['ok'], rep.get('error'))

    def test_lmh_insight_still_refuses_reads(self):
        d = daemon(FakeGame(), play_mode='lmh')
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        for op in ('state', 'units', 'seen', 'tile'):
            rep = d.handle({'op': op})
            self.assertFalse(rep['ok'], op)
            self.assertIn('refused by Matrix Vision', rep['error'])

    def test_mcp_and_cli(self):
        t = mcp_tools.BY_NAME['seen']
        self.assertEqual(t['op'], 'seen')
        self.assertEqual(set(t['inputSchema']['properties']), {'who', 'max'})
        op, args, _t = to_request(build_parser().parse_args(['seen', '--who', '2']))
        self.assertEqual((op, args), ('seen', {'who': 2, 'max': 20}))
        op, args, _t = to_request(build_parser().parse_args(['--max', '60', 'seen']))
        self.assertEqual(args, {'who': None, 'max': 60})
        self.assertNotIn('seen or not', build_parser()._subparsers._group_actions[0].choices['units'].format_help())
        for name in ('state', 'units', 'tile'):
            self.assertIn('Matrix Vision off', mcp_tools.BY_NAME[name]['description'], name)


BLOCK_BEGIN = '// ---- Sight'
BLOCK_END = '// ---- end of Sight'

# the Sight block of hooks/sight.js with the agent's globals stubbed: objects and their vtables as JS objects,
# NativeFunction calling a JS function per address
HARNESS = r'''
const NULL = null;
let BASE = 0;
function va(x) { return mk(x); }
function toVa(p) { return p.v >= 0x400000 && p.v < 0x1000000 ? p.v : null; }
const mem = {};                       // address -> value (pointers as numbers, bytes as numbers)
function mk(v) {
  return {
    v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, toString() { return '0x' + v.toString(16); },
    readPointer() { if (!(v in mem)) throw new Error('access violation reading 0x' + v.toString(16)); return mk(mem[v]); },
    readU8() { if (!(v in mem)) throw new Error('access violation'); return mem[v]; },
    writeS32(x) { mem[v] = x; }, readS32() { return mem[v]; },
  };
}
const calls = [];
const fns = {
  0x607A60: (self, who, flag) => { calls.push(['unit', self.v, who, flag]); return self.v === 0x5000 ? 0x7701 : 0x7700; },
  0x62E1A0: (self, who, flag) => { calls.push(['bseen', self.v, who, flag]); return 1; },
  0x62E130: (self, who) => { calls.push(['bnow', self.v, who]); return 0; },
  0x6B53F0: (world, fx, fy, who) => { calls.push(['was', world.v, mem[fx.v], mem[fy.v], who]); return mem[fx.v] === 2 ? 0x101 : 0x100; },
  0x6B55C0: (world, fx, fy, who) => { calls.push(['now', world.v, mem[fx.v], mem[fy.v], who]); return 0x201; },
  0x5E1BB9: (self, who, flag) => { calls.push(['other', self.v]); return 1; },
};
function NativeFunction(addr, ret, args, conv) {
  const f = fns[addr.v];
  if (!f) throw new Error('no function at ' + addr);
  return (...a) => f(...a);
}
let allocs = 0x9000;
const Memory = {alloc(n) { const p = allocs; allocs += 0x10; return mk(p); }};
/*BLOCK*/
// objects table at 0xC0AB84: leader 1's list at 0x3000
mem[0xC0AB84 + 0x1C] = 0x3000;
mem[0x3000 + 4 * 5] = 0x5000;                 // unit 5: seen (low byte 1)
mem[0x3000 + 4 * 6] = 0x6000;                 // unit 6: not seen (low byte 0)
mem[0x3000 + 4 * 7] = 0x7000;                 // unit 7: slot not in use
mem[0x3000 + 4 * 2000] = 0x8000;              // building 2000: ever seen, not now
mem[0x3000 + 4 * 9] = 0xA000;                 // unit 9: its vtable slot points outside the exe
mem[0x3000 + 4 * 10] = 0xB000;                // unit 10: its slot holds another function of the exe
for (const [p, vt, used, who] of [[0x5000, 0x50000, 1, 1], [0x6000, 0x50000, 1, 1], [0x7000, 0x50000, 0, 1],
                                  [0x8000, 0x60000, 1, 1], [0xA000, 0x70000, 1, 1], [0xB000, 0x80000, 1, 1]]) {
  mem[p] = vt; mem[p + 8] = used; mem[p + 9] = who;
}
mem[0x50000 + 0x48] = 0x607A60;
mem[0x60000 + 0x48] = 0x62E1A0; mem[0x60000 + 0x17C] = 0x62E130;
mem[0x70000 + 0x48] = 0x123;
mem[0x80000 + 0x48] = 0x5E1BB9;
mem[0xC061D0] = 0x777000;                     // the world
const out = seesQuery({me: 0, objects_va: 0xC0AB84, building_first: 2000, worldc_ref: 0xC061D0, was_seen: 0x6B53F0,
                       tile_seen: 0x6B55C0, seen_fns: [0x607A60, 0x62E1A0], now_fns: [0x62E130],
                       objects: [[1, 5], [1, 6], [1, 7], [1, 2000], [1, 9], [1, 12345], [4, 1], [1, 10]],
                       tiles: [[4, 6], [7, 9], [99, 1]], tiles_x: 16, tiles_y: 16});
console.log(JSON.stringify({out: out, calls: calls}));
'''


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentSightTest(unittest.TestCase):
    def test_sees_job(self):
        src = AGENT_SRC
        begin, end = src.index(BLOCK_BEGIN), src.index(BLOCK_END)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'sight_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # seen units by the low byte (bool), a free slot, a building ever seen but not now, a vtable slot outside
        # the exe and unreadable slots: null (Python counts null as not seen)
        self.assertEqual(r['out']['objects'], [[True, None], [False, None], None, [True, False], None, None, None,
                                               None])
        self.assertNotIn(['other', 0xB000], r['calls'])                   # a function not on the list: not called
        # tiles: [explored, in sight now] by the low byte; in sight asked only when explored; off the map: null
        self.assertEqual(r['out']['tiles'], [[True, True], [False, False], None])
        self.assertEqual([c for c in r['calls'] if c[0] == 'now'], [['now', 0x777000, 2, 3, 0]])
        self.assertIn(['unit', 0x5000, 0, 0], r['calls'])                  # is_seen(me, 0)
        self.assertIn(['bnow', 0x8000, 0], r['calls'])
        self.assertIn(['was', 0x777000, 2, 3, 0], r['calls'])             # fog cells: tile / 2, by pointer


if __name__ == '__main__':
    unittest.main()
