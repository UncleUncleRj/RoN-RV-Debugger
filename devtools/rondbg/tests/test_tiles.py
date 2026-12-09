"""The tile query (tiles.py, the daemon's tile op) against fake game memory: terrain, territory, city, objects
on a tile, and the placement verdict the agent's job returns."""
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
import mcp_tools  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import mode_rule  # noqa: E402
from symbols import Symbols  # noqa: E402
import tiles  # noqa: E402

WORLD, WDATA, TMASK = 0x100000, 0x110000, 0x120000
OBJECTS, P0_OBJS, P1_OBJS, GOODS = 0x130000, 0x140000, 0x148000, 0x150000
UNIT, BUILDING, GOOD, CITY = 0x160000, 0x161000, 0x162000, 0x163000
UTYPE, BTYPE, GTYPE, TEXTS = 0x170000, 0x171000, 0x172000, 0x180000


class Memory:
    def __init__(self):
        self.regions = []

    def put(self, addr, data):
        self.regions.append((addr, bytes(data)))

    def read(self, addr, n):
        for a, d in self.regions:
            if a <= addr and addr + n <= a + len(d):
                return d[addr - a:addr - a + n]
        raise MemoryError('unreadable 0x%X' % addr)


def engine_string(text, buf):
    """An engine String whose flags +0xA bit 0 make +0 the text itself (paths.string_text)."""
    b = bytearray(0x14)
    struct.pack_into('<IHHHB', b, 0, buf, len(text), 0, len(text), 1)
    return bytes(b), text.encode('utf-16-le')


def sub_object(who, x_tiles, y_tiles, ptype, down=-1, down_who=-1, used=1):
    b = bytearray(0x50)
    b[tiles.O_FLAGS], b[tiles.O_WHO] = used, who & 0xFF
    struct.pack_into('<I', b, tiles.O_X, int(x_tiles * 192 + 96) ^ tiles.POS_XOR)
    struct.pack_into('<I', b, tiles.O_Y, int(y_tiles * 192 + 96) ^ tiles.POS_XOR)
    struct.pack_into('<I', b, tiles.O_TYPE, ptype)
    struct.pack_into('<hh', b, tiles.O_DOWN, down, down_who)
    return bytes(b)


def object_type(index, xs, ys, name, text_at, m):
    t = bytearray(0x240)
    struct.pack_into('<i', t, tiles.T_INDEX, index)
    struct.pack_into('<ii', t, tiles.T_XSIZE, xs, ys)
    s, txt = engine_string(name, text_at)
    t[0x74:0x74 + 0x14] = s
    m.put(text_at, txt)
    return bytes(t)


def world_memory():
    """A 16 x 16 tile map (4 x 4 blocks). Block (1, 1) is player 1's (leader 0) with player 2 as the next
    claim; its list holds unit #3 of player 2 on tile (5, 6), then building #2000 of player 1 (3 x 3 around
    (6, 6)), then goods #0 on tile (4, 4). Tile (5, 6) is a road inside a city radius; block (0, 0) is coast
    with water on tile (0, 0). Leader 0 has one city, Rome, at (6, 6)."""
    m = Memory()
    m.put(tiles.WORLD_REF, struct.pack('<I', WORLD))
    head = bytearray(0x13C)
    struct.pack_into('<ii', head, tiles.W_XS, 4, 4)
    struct.pack_into('<ii', head, tiles.W_TXS, 16, 16)
    struct.pack_into('<II', head, tiles.W_WDATA, WDATA, TMASK)
    m.put(WORLD, head)
    wd = bytearray(16 * tiles.WD)
    for i in range(16):
        struct.pack_into('<hh', wd, i * tiles.WD + 8, -1, -1)
        wd[i * tiles.WD + 0xF] = 0xFF
        wd[i * tiles.WD + 0x10] = 0xFF
    struct.pack_into('<H', wd, 0, 0x4)                       # block (0, 0): coast
    b11 = (1 * 4 + 1) * tiles.WD
    struct.pack_into('<hh', wd, b11 + 8, 3, 1)               # first object: unit 3 of leader 1
    wd[b11 + 0xF], wd[b11 + 0x10] = 0, 1
    m.put(WDATA, wd)
    mask = bytearray(16 * 16 * 2)
    struct.pack_into('<H', mask, 0, 0x20)                    # (0, 0) water
    struct.pack_into('<H', mask, (6 * 16 + 5) * 2, 0x100 | 0x10)
    struct.pack_into('<H', mask, (6 * 16 + 6) * 2, 0x100 | 0x3)
    m.put(TMASK, mask)
    objs = bytearray(0x220)
    struct.pack_into('<I', objs, 0x14 + 0x1C * 0, P0_OBJS)
    struct.pack_into('<I', objs, 0x14 + 0x1C * 1, P1_OBJS)
    struct.pack_into('<i', objs, 0x154, 1)                   # good_mark
    m.put(tiles.OBJECTS_REF, struct.pack('<I', OBJECTS))
    m.put(OBJECTS, objs)
    p0 = bytearray(4 * 2001)
    struct.pack_into('<I', p0, 4 * 2000, BUILDING)
    m.put(P0_OBJS, p0)
    p1 = bytearray(4 * 4)
    struct.pack_into('<I', p1, 4 * 3, UNIT)
    m.put(P1_OBJS, p1)
    m.put(tiles.GOODS_VA + 0x10, struct.pack('<I', GOODS))
    m.put(GOODS, struct.pack('<I', GOOD))
    m.put(UNIT, sub_object(1, 5, 6, UTYPE, down=2000, down_who=0))
    m.put(BUILDING, sub_object(0, 6, 6, BTYPE, down=-2, down_who=0))
    m.put(GOOD, sub_object(0, 4, 4, GTYPE))
    m.put(UTYPE, object_type(60, 1, 1, 'Hoplite', TEXTS, m))
    m.put(BTYPE, object_type(0x19F, 3, 3, 'Small City', TEXTS + 0x100, m))
    m.put(GTYPE, object_type(5, 1, 1, 'Gold Mine', TEXTS + 0x200, m))
    city = bytearray(0xB8)
    struct.pack_into('<Hh', city, tiles.C_FLAGS, 1, 0)
    struct.pack_into('<h', city, tiles.C_O, 2000)
    struct.pack_into('<ii', city, tiles.C_X, 6 * 192 + 96, 6 * 192 + 96)
    s, txt = engine_string('Rome', TEXTS + 0x300)
    city[tiles.C_NAME:tiles.C_NAME + 0x14] = s
    m.put(TEXTS + 0x300, txt)
    m.put(CITY, city)
    return m


JOB_CITIES = [{'who': 0, 'index': 0, 'ptr': '0x%x' % CITY, 'radius': 8}]


class Ctx:
    def __init__(self, mem):
        self.read = mem.read


class FakeRpc:
    def status(self):
        return {'mp': False, 'playing': True, 'frame': 100}


class FakeGame:
    def __init__(self, mem, job_result):
        self.read = mem.read
        self.base = 0x400000
        self.pid = 9
        self.run = 'run-t'
        self.rpc = FakeRpc()
        self.mem = mem
        self.jobs = []
        self.job_result = job_result

    def alive(self):
        return True

    def ctx(self):
        return Ctx(self.mem)

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        return dict(self.job_result)


def text_of(mem):
    from paths import string_text
    return lambda a: string_text(Ctx(mem), a)


def type_name_of(mem):
    from paths import string_text
    return lambda p: string_text(Ctx(mem), p + 0x74) or '?'


class TileReadTest(unittest.TestCase):
    def setUp(self):
        self.m = world_memory()
        self.r = tiles.Reader(self.m.read)

    def read(self, tx, ty):
        return tiles.read_tile(self.r, tx, ty, type_name_of(self.m), text_of(self.m), JOB_CITIES)

    def test_terrain_territory_city_and_objects(self):
        info = self.read(5, 6)
        self.assertEqual(info['terrain']['land'], 'Land')
        self.assertFalse(info['terrain']['water'])
        self.assertIn('road', info['terrain']['tile_marks'])
        self.assertIn('city radius', info['terrain']['tile_marks'])
        self.assertEqual(info['territory'], {'owner': 0, 'runner_up': 1})
        self.assertEqual((info['city']['name'], info['city']['radius'], info['city']['dist']), ('Rome', 8, 1))
        got = [(o['kind'], o['type'], o['id'], o['who'], o.get('same_block_only')) for o in info['objects']]
        self.assertEqual(got, [('unit', 'Hoplite', 3, 1, None), ('building', 'Small City', 2000, 0, None),
                               ('goods', 'Gold Mine', 0, None, True)])
        self.assertEqual(info['objects'][1]['footprint'], [5, 5, 3, 3])
        self.assertTrue(info['occupied'])

    def test_water_and_nobody(self):
        info = self.read(0, 0)
        self.assertTrue(info['terrain']['water'])
        self.assertEqual(info['terrain']['land'], 'Ocean')
        self.assertEqual(info['territory']['owner'], -1)
        self.assertIsNone(info['city'])
        self.assertEqual(info['objects'], [])
        self.assertFalse(info['occupied'])
        self.assertEqual(info['nearest_city']['name'], 'Rome')

    def test_outside_the_building(self):
        info = self.read(9, 9)
        self.assertEqual(info['objects'], [])
        self.assertIsNone(info['city'])

    def test_off_map(self):
        with self.assertRaises(ValueError):
            self.read(16, 0)

    def test_land_class_like_get_land(self):
        self.assertEqual(tiles.land_class(0x4, 0, 0x20), 2)        # coast block, water tile: Ocean
        self.assertEqual(tiles.land_class(0x4, 3, 0x00), 0)        # coast block, dry tile: Land
        self.assertEqual(tiles.land_class(0x20, 0, 0), 4)          # forest
        self.assertEqual(tiles.land_class(0, 0, 0x2), 5)           # mountain tile
        self.assertEqual(tiles.land_class(0x800, 0, 0), 7)         # oil
        self.assertEqual(tiles.land_class(0x8, 0, 0), 6)           # rocks
        self.assertEqual(tiles.land_class(0, 1, 0), 1)             # the block's own land

    def test_vector_dist(self):
        self.assertEqual(tiles.vector_dist(0, 0), 0)
        self.assertEqual(tiles.vector_dist(3, 4), 5)               # 9 // 8 + 4
        self.assertEqual(tiles.vector_dist(-4, 3), 5)

    def test_blocked_names(self):
        self.assertEqual(tiles.blocked_name(0), 'BLOCKED_NONE')
        self.assertEqual(tiles.blocked_name(31), 'BLOCKED_OUTSIDE_RADIUS')
        self.assertEqual(tiles.blocked_name(46), 'BLOCKED_CANT_TRANSPORT')
        self.assertEqual(len(tiles.BLOCKED), 47)


class TileOpTest(unittest.TestCase):
    def daemon(self, job_result):
        d = Daemon(sym=Symbols.load(MAP), types=PdbTypes.load(PDB))
        d.game = FakeGame(world_memory(), job_result)
        names = {0x19E: 'Small Town', 0x19F: 'Small City', 0x1A5: 'Farm', 0x1A6: 'Fishery'}
        patches = [mock.patch.object(Daemon, '_me', lambda self, g: 1),
                   mock.patch.object(Daemon, 'players', lambda self, g, shared=False: [
                       {'player': 1, 'name': 'Ann'}, {'player': 2, 'name': 'Bo'}]),
                   mock.patch.object(Daemon, 'type_name', lambda self, g, i, shown=True: names.get(i))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return d

    def test_tile_with_placement(self):
        d = self.daemon({'cities': JOB_CITIES, 'blocked': 31})
        rep = d.handle({'op': 'tile', 'args': {'x': 5, 'y': 6, 'build': 'farm'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        kind, args = d.game.jobs[0]
        self.assertEqual(kind, 'tile')
        self.assertEqual((args['tx'], args['ty'], args['build'], args['who']), (5, 6, 0x1A5, 0))
        self.assertEqual(args['find_scratch'], 0x00C0AD6C)
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('territory: player 1 (Ann); next claim player 2 (Bo)', text)
        self.assertIn('city: Rome', text)
        self.assertIn('unit Hoplite #3 of player 2 (Bo)', text)
        self.assertIn('place Farm for player 1 (Ann): no, BLOCKED_OUTSIDE_RADIUS', text)
        self.assertEqual(rep['data']['placement']['reason'], 'BLOCKED_OUTSIDE_RADIUS')

    def test_tile_from_pixels(self):
        d = self.daemon({'cities': [], 'px': 10, 'py': 20, 'wx': 5 * 192 + 7, 'wy': 6 * 192, 'game_cursor': [1, 2]})
        rep = d.handle({'op': 'tile', 'args': {'px': 10, 'py': 20}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['tile'], [5, 6])
        self.assertEqual(d.game.jobs[0][1]['px'], 10)
        self.assertNotIn('build', d.game.jobs[0][1])
        self.assertIn('under pixel (10, 20)', rep['data']['lines'][0])

    def test_tile_default_is_the_virtual_cursor(self):
        d = self.daemon({'cities': [], 'px': 3, 'py': 4, 'wx': 0, 'wy': 0})
        rep = d.handle({'op': 'tile', 'args': {}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertTrue(d.game.jobs[0][1]['cursor'])
        self.assertIn('virtual cursor (3, 4)', rep['data']['lines'][0])

    def test_no_virtual_cursor_uses_the_game_cursor(self):
        d = self.daemon({'cities': [], 'from_game_cursor': True, 'game_cursor': [5, 6],
                         'wx': 5 * 192 + 96, 'wy': 6 * 192 + 96})
        rep = d.handle({'op': 'tile', 'args': {}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['tile'], [5, 6])
        self.assertIn("game's own cursor", rep['data']['lines'][0])

    def test_ambiguous_and_unknown_building(self):
        d = self.daemon({'cities': []})
        rep = d.handle({'op': 'tile', 'args': {'x': 1, 'y': 1, 'build': 'small'}})
        self.assertFalse(rep['ok'])
        self.assertIn('2 building types', rep['error'])
        rep = d.handle({'op': 'tile', 'args': {'x': 1, 'y': 1, 'build': 'castle'}})
        self.assertIn('no building type', rep['error'])
        rep = d.handle({'op': 'tile', 'args': {'x': 1, 'y': 1, 'build': '5'}})
        self.assertIn('not a building type', rep['error'])
        self.assertEqual(d.game.jobs, [])

    def test_half_a_position(self):
        rep = self.daemon({'cities': []}).handle({'op': 'tile', 'args': {'x': 1}})
        self.assertFalse(rep['ok'])

    def test_lmh_insight_refuses_tile_in_a_match(self):
        self.assertEqual(mode_rule('tile', {}, 'lmh', 'insight'), 'refused')
        self.assertEqual(mode_rule('tile', {}, 'lmh', 'engine'), 'run')
        d = self.daemon({'cities': []})
        d.play_mode, d.sight = 'lmh', 'insight'
        rep = d.handle({'op': 'tile', 'args': {'x': 1, 'y': 1}})
        self.assertFalse(rep['ok'])
        self.assertIn('refused by Sees Through Shroud', rep['error'])
        self.assertEqual(d.game.jobs, [])


class TileWiringTest(unittest.TestCase):
    def test_cli(self):
        op, args, _t = to_request(build_parser().parse_args(['tile', '5', '6', '--build', 'Farm', '--who', '2']))
        self.assertEqual((op, args), ('tile', {'x': 5, 'y': 6, 'build': 'Farm', 'who': 2}))
        op, args, _t = to_request(build_parser().parse_args(['tile', '--px', '100', '--py', '200']))
        self.assertEqual(args, {'px': 100, 'py': 200})
        op, args, _t = to_request(build_parser().parse_args(['tile']))
        self.assertEqual(args, {})

    def test_mcp_tool(self):
        t = mcp_tools.BY_NAME['tile']
        self.assertEqual(t['op'], 'tile')
        self.assertEqual(set(t['inputSchema']['properties']), {'x', 'y', 'px', 'py', 'build', 'who'})


if __name__ == '__main__':
    unittest.main()
