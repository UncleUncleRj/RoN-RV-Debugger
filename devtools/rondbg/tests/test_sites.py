"""sites: free spots for a building near a city, from the placement ghost's own check (BuildTypeData::blocked_site)
for every tile in the city's radius, ranked; order build --city takes the first (docs/buttons.md, part B)."""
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
import _test_state  # noqa: F401,E402
import tiles  # noqa: E402
from daemon import Daemon  # noqa: E402
from _order_fixtures import FakeGame, ME, daemon  # noqa: E402
from game import AGENT_SRC  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]
TREE, MOUNTAIN = 0x30, 0x2
CITIES = [{'who': ME - 1, 'index': 0, 'o': 2000, 'name': 'Athens', 'tx': 50, 'ty': 50, 'radius': 6},
          {'who': ME - 1, 'index': 1, 'o': 2010, 'name': 'Sparta', 'tx': 80, 'ty': 80, 'radius': 5},
          {'who': 1, 'index': 0, 'o': 2000, 'name': 'Amsterdam', 'tx': 20, 'ty': 20, 'radius': 6}]


def masks_with(trees=(), mountains=()):
    m = {}
    for t in trees:
        m[t] = TREE
    for t in mountains:
        m[t] = MOUNTAIN
    return lambda x, y: m.get((x, y), 0)


class CandidatesTest(unittest.TestCase):
    def test_tiles_inside_the_radius_on_the_map(self):
        c = tiles.site_candidates(50, 50, 3, (100, 100))
        self.assertIn((50, 50), c)
        self.assertIn((53, 50), c)
        self.assertNotIn((53, 53), c)                 # vector_dist(3, 3) = 4 > 3
        self.assertTrue(all(tiles.vector_dist(x - 50, y - 50) <= 3 for x, y in c))
        self.assertEqual(tiles.site_candidates(0, 0, 2, (100, 100))[0], (0, 0))
        self.assertTrue(all(x >= 0 and y >= 0 for x, y in tiles.site_candidates(0, 0, 2, (100, 100))))


class RankTest(unittest.TestCase):
    def test_plain_buildings_nearest_the_centre(self):
        got = tiles.rank_sites([(55, 50), (51, 50), (50, 53)], 'centre', masks_with(), (50, 50))
        self.assertEqual([s['tile'] for s in got], [(51, 50), (50, 53), (55, 50)])

    def test_camps_by_the_trees_near(self):
        trees = [(60 + i, 50 + j) for i in range(3) for j in range(3)]
        got = tiles.rank_sites([(51, 50), (58, 50)], 'forest', masks_with(trees=trees), (50, 50))
        self.assertEqual(got[0]['tile'], (58, 50))
        self.assertGreater(got[0]['near'], 0)
        self.assertEqual(got[1]['near'], 0)

    def test_mines_by_the_mountains_near(self):
        got = tiles.rank_sites([(51, 50), (45, 45)], 'mountain', masks_with(mountains=[(44, 44), (43, 45)]),
                               (50, 50))
        self.assertEqual(got[0]['tile'], (45, 45))

    def test_kind_of_a_building(self):
        self.assertEqual(tiles.site_kind("Woodcutter's Camp"), 'forest')
        self.assertEqual(tiles.site_kind('Lumber Mill'), 'forest')
        self.assertEqual(tiles.site_kind('Mine'), 'mountain')
        self.assertEqual(tiles.site_kind('Smelter'), 'mountain')
        self.assertEqual(tiles.site_kind('Temple'), 'centre')


class FakeSitesGame(FakeGame):
    def __init__(self, free):
        super().__init__()
        self.free = set(free)

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        if kind == 'sites':
            return {'codes': [0 if tuple(t) in self.free else 3 for t in args['tiles']]}
        return super().job(kind, args, deadline_ms)


class InSightMasksTest(unittest.TestCase):
    def test_unexplored_tiles_count_as_nothing_on_in_sight(self):
        d = daemon(FakeGame())
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        for p in (mock.patch.object(tiles, 'mask_box', lambda r, w, *box: (lambda x, y: TREE)),
                  mock.patch.object(Daemon, '_explored_tiles', lambda self, g, box: {(1, 1)})):
            p.start()
            self.addCleanup(p.stop)
        g = d.game
        g.read, g.base = (lambda a, n: b''), 0x400000
        with mock.patch.object(Daemon, '_filtered', lambda self: True):
            masks = d._site_masks(g, {'tiles_x': 10, 'tiles_y': 10}, (0, 0, 3, 3))
            self.assertEqual((masks(1, 1), masks(2, 2)), (TREE, 0))
        with mock.patch.object(Daemon, '_filtered', lambda self: False):
            masks = d._site_masks(g, {'tiles_x': 10, 'tiles_y': 10}, (0, 0, 3, 3))
            self.assertEqual(masks(2, 2), TREE)                # on Engine the whole map


class OpSitesTest(unittest.TestCase):
    def make(self, g, masks=None):
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        for p in (mock.patch.object(Daemon, '_site_world', lambda self, g, me: ({'tiles_x': 100, 'tiles_y': 100},
                                                                                 [dict(c) for c in CITIES])),
                  mock.patch.object(Daemon, '_site_masks', lambda self, g, w, box: masks or masks_with()),
                  mock.patch.object(Daemon, 'build_type_index', lambda self, g, name: 0x1A2),
                  mock.patch.object(Daemon, 'type_name', lambda self, g, i, shown=True: "Woodcutter's Camp")):
            p.start()
            self.addCleanup(p.stop)
        return d

    def test_first_city_by_default_and_ranked(self):
        g = FakeSitesGame([(52, 50), (50, 51), (49, 49)])
        d = self.make(g)
        rep = d.handle({'op': 'sites', 'args': {'type': 'Temple'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        kind, args = [j for j in g.jobs if j[0] == 'sites'][0]
        self.assertEqual((args['build'], args['who']), (0x1A2, ME - 1))
        self.assertIn([50, 50], args['tiles'])
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('Athens', text)
        self.assertIn('3 free', text)
        self.assertEqual(rep['data']['sites'][0]['tile'], [49, 49])     # vector_dist 1, the earlier row

    def test_city_by_name_or_index_and_max(self):
        g = FakeSitesGame([(80, 81), (81, 80), (82, 80)])
        d = self.make(g)
        rep = d.handle({'op': 'sites', 'args': {'type': 'Temple', 'city': 'spar', 'max': 2}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(len(rep['data']['sites']), 2)
        rep = d.handle({'op': 'sites', 'args': {'type': 'Temple', 'city': '1'}})
        self.assertIn('Sparta', '\n'.join(rep['data']['lines']))

    def test_another_players_city_is_not_yours(self):
        d = self.make(FakeSitesGame([]))
        rep = d.handle({'op': 'sites', 'args': {'type': 'Temple', 'city': 'amsterdam'}})
        self.assertFalse(rep['ok'])
        self.assertIn('no city of yours', rep['error'])

    def test_no_room(self):
        d = self.make(FakeSitesGame([]))
        rep = d.handle({'op': 'sites', 'args': {'type': 'Temple'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertIn('no room', '\n'.join(rep['data']['lines']))
        self.assertEqual(rep['data']['sites'], [])

    def test_near_a_tile(self):
        g = FakeSitesGame([(30, 31)])
        d = self.make(g)
        rep = d.handle({'op': 'sites', 'args': {'type': 'Temple', 'x': 30, 'y': 30}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['sites'][0]['tile'], [30, 31])

    def test_order_build_with_a_city_takes_the_first_site(self):
        g = FakeSitesGame([(50, 52), (50, 51)])
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'build', 'ids': '3', 'type': 'Barracks', 'city': 'athens'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        order = [a for k, a in g.jobs if k == 'order'][0]
        self.assertEqual(order['args'][:2], [50 * 192 + 96, 51 * 192 + 96])
        self.assertIn('site (50, 51) from sites', '\n'.join(rep['data']['lines']))

    def test_wiring(self):
        import mcp_tools
        from rondbg import build_parser, to_request
        from rules import mode_rule
        self.assertIn('sites', mcp_tools.BY_NAME)
        self.assertIn('city', mcp_tools.BY_NAME['order']['inputSchema']['properties'])
        self.assertEqual(mode_rule('sites', {}, 'wire', 'insight'), mode_rule('tile', {}, 'wire', 'insight'))
        ns = build_parser().parse_args(['--max', '9', 'sites', 'Temple', '--city', 'Athens', '--spots', '3'])
        self.assertEqual(ns.max, 9)                       # the global --max (output lines) is not taken
        self.assertEqual(to_request(ns)[:2], ('sites', {'type': 'Temple', 'city': 'Athens', 'max': 3}))


HARNESS = r"""
function va(x) { return mk(x); }
const NULL = mk(0);
const mem = {};
function mk(v) {
  return {v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; },
    readPointer() { return mk(mem[v] || 0); },
    readByteArray(n) { return [mem[v] || 0, mem[v + 4] || 0]; },
    writeByteArray(b) { mem[v] = b[0]; mem[v + 4] = b[1]; }};
}
const calls = [];
function NativeFunction(addr, ret, args, conv) {
  return (bt, x, y, who, f, p) => { calls.push([x, y, who]); mem[0xD00 + 0x1FC] = 99; return x === 10 * 192 + 96 ? 0 : 7; };
}
const vi = {on: false};
const keep = [];
/*BLOCK*/
mem[0x500] = 0x600; mem[0x600 + 4 * 0x1A2] = 0x777; mem[0xD00 + 0x1FC] = 5;
const out = sitesQuery({buildtypes_ref: 0x500, build: 0x1A2, who: 0, tiles: [[10, 4], [11, 4], [-1, 2]], tiles_x: 50,
  tiles_y: 50, find_scratch: 0xD00 + 0x1FC, fn: {blocked_site: 0x636A50}});
console.log(JSON.stringify({out: out, calls: calls, scratch: mem[0xD00 + 0x1FC]}));
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentSitesTest(unittest.TestCase):
    def test_sites_job(self):
        src = AGENT_SRC
        begin, end = src.index('// == tile query'), src.index('// ---- Sight')
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'sites_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r['out']['codes'], [0, 7, None])           # off the map: no call, no verdict
        self.assertEqual(r['calls'], [[10 * 192 + 96, 4 * 192 + 96, 0], [11 * 192 + 96, 4 * 192 + 96, 0]])
        self.assertEqual(r['scratch'], 5)                            # the finds' scratch written back


if __name__ == '__main__':
    unittest.main()
