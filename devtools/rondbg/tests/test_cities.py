"""cities: what each of your cities has and what it can still have, from the game's own build menu (a Citizen's
options, pages build / military / wonders) and each building's city (BuildData::city +0x72); the nearest free spot
for each missing building (docs/buttons.md, part G)."""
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
import cityplan  # noqa: E402
from daemon import Daemon  # noqa: E402
from _order_fixtures import FakeGame, ME, daemon  # noqa: E402
from game import AGENT_SRC  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]
NAMES = {0x19E: 'Small City', 0x1A0: 'Barracks', 0x1A1: 'Farm', 0x1A2: "Woodcutter's Camp", 0x1A6: 'Granary',
         0x1A9: 'Temple', 0x1AA: 'Market', 0x1B0: 'Oil Well', 0x20E: 'Colosseum', 0x213: 'Forbidden City'}
CITIES = [{'who': ME - 1, 'index': 0, 'o': 2000, 'name': 'Athens', 'tx': 50, 'ty': 50, 'radius': 20},
          {'who': ME - 1, 'index': 1, 'o': 2010, 'name': 'Sparta', 'tx': 90, 'ty': 90, 'radius': 12}]
BUILDINGS = [{'id': 2000, 'type': 'Large City', 'type_index': 0x19F, 'city': 0},
             {'id': 2001, 'type': 'Farm', 'type_index': 0x1A1, 'city': 0},
             {'id': 2002, 'type': 'Farm', 'type_index': 0x1A1, 'city': 0},
             {'id': 2003, 'type': 'Granary', 'type_index': 0x1A6, 'city': 0},
             {'id': 2010, 'type': 'Small City', 'type_index': 0x19E, 'city': 1},
             {'id': 2011, 'type': 'Barracks', 'type_index': 0x1A0, 'city': 1}]


def entry(page, t, disabled=0):
    return {'code': page, 'type': t, 'disabled': disabled, 'gx': 0, 'gy': 0}


MENU = {0: [entry(0, 0x19E), entry(0, 0x1A1), entry(0, 0x1A2), entry(0, 0x1A6), entry(0, 0x1A9),
            entry(0, 0x1AA, disabled=1), entry(0, 0x1B0, disabled=1)],
        1: [entry(1, 0x1A0)],
        2: [entry(2, 0x20E), entry(2, 0x213, disabled=1)]}


class PlanTest(unittest.TestCase):
    def test_missing_is_offered_types_the_city_has_none_of(self):
        offered = cityplan.offered(MENU, NAMES.get)
        plan = cityplan.city_plan(CITIES[0], BUILDINGS, offered)
        self.assertEqual(plan['has'], {'Large City': 1, 'Farm': 2, 'Granary': 1})
        self.assertEqual([m['name'] for m in plan['missing']], ["Woodcutter's Camp", 'Temple', 'Barracks'])
        self.assertEqual(plan['not_yet'], ['Market', 'Oil Well'])
        plan = cityplan.city_plan(CITIES[1], BUILDINGS, offered)
        self.assertEqual([m['name'] for m in plan['missing']], ['Farm', "Woodcutter's Camp", 'Granary', 'Temple'])

    def test_new_cities_and_wonders_are_not_missing(self):
        offered = cityplan.offered(MENU, NAMES.get)
        plan = cityplan.city_plan(CITIES[1], BUILDINGS, offered)
        names = [m['name'] for m in plan['missing']] + plan['not_yet']
        self.assertNotIn('Small City', names)               # founding a city is not the city's own building
        self.assertNotIn('Colosseum', names)
        self.assertEqual(cityplan.wonders(offered), (['Colosseum'], ['Forbidden City']))


class FakeCityGame(FakeGame):
    def __init__(self, free=None):
        super().__init__()
        self.free = free or {}

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        if kind == 'options':
            return {'groups': [{'ids': args['groups'][0]['ids'], 'dropped': [], 'entries': MENU[args['mode_data']]}],
                    'restored': True}
        if kind == 'sites' and args.get('first_only'):
            return {'first': {str(b): self.free.get(b) for b in args['builds']}}
        if kind == 'sites':                     # a whole verdict list: the ranked path (camps, mines)
            spot = self.free.get(args['build'])
            return {'codes': [0 if spot and list(t) == spot else 3 for t in args['tiles']]}
        return super().job(kind, args, deadline_ms)


class OpCitiesTest(unittest.TestCase):
    def make(self, g, citizens=(3,)):
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        for p in (mock.patch.object(Daemon, '_site_world', lambda self, g, me: ({'tiles_x': 200, 'tiles_y': 200},
                                                                                 [dict(c) for c in CITIES])),
                  mock.patch.object(Daemon, '_city_buildings', lambda self, g, me: [dict(b) for b in BUILDINGS]),
                  mock.patch.object(Daemon, '_citizen_ids', lambda self, g, me: list(citizens)),
                  mock.patch.object(Daemon, '_button_name', lambda self, g, t: NAMES.get(t)),
                  mock.patch.object(Daemon, 'option_names', lambda self: {}),
                  mock.patch.object(Daemon, '_site_masks', lambda self, g, w, box: (lambda x, y: 0)),
                  mock.patch.object(Daemon, 'type_name', lambda self, g, i, shown=True: NAMES.get(i))):
            p.start()
            self.addCleanup(p.stop)
        return d

    def test_each_city_with_what_it_lacks_and_a_spot(self):
        g = FakeCityGame(free={0x1A2: [44, 41], 0x1A9: [52, 50]})
        d = self.make(g)
        rep = d.handle({'op': 'cities', 'args': {}})
        self.assertTrue(rep['ok'], rep.get('error'))
        pages = sorted(a['mode_data'] for k, a in g.jobs if k == 'options')
        self.assertEqual(pages, [0, 1, 2])
        sites = [a for k, a in g.jobs if k == 'sites']
        # per city one first-spot job for the plain buildings; the camp is ranked as sites ranks it (trees near)
        self.assertEqual(sorted(len(a['builds']) for a in sites if a.get('first_only')), [2, 3])
        self.assertEqual([a['build'] for a in sites if not a.get('first_only')], [0x1A2, 0x1A2])
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('Athens (city 0) at (50, 50)', text)
        self.assertIn('has: 2 Farm, Granary, Large City', text)
        self.assertIn("Woodcutter's Camp at (44, 41)", text)
        self.assertIn('Barracks: no room', text)
        self.assertIn('not yet: Market, Oil Well', text)
        self.assertIn('Wonders you can build: Colosseum', text)
        athens = rep['data']['cities'][0]
        self.assertEqual(athens['missing'][0], {'name': "Woodcutter's Camp", 'type': 0x1A2, 'spot': [44, 41]})

    def test_no_citizen(self):
        d = self.make(FakeCityGame(), citizens=())
        rep = d.handle({'op': 'cities', 'args': {}})
        self.assertFalse(rep['ok'])
        self.assertIn('no Citizen', rep['error'])

    def test_wiring(self):
        import mcp_tools
        from rondbg import build_parser, to_request
        from rules import mode_rule
        self.assertIn('cities', mcp_tools.BY_NAME)
        self.assertEqual(mode_rule('cities', {}, 'wire', 'insight'), mode_rule('tile', {}, 'wire', 'insight'))
        self.assertEqual(to_request(build_parser().parse_args(['cities']))[:2], ('cities', {}))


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
  // building 0x1A1 stands only at tile 12; 0x1A2 nowhere
  return (bt, x, y, who, f, p) => { calls.push([bt.v, x]); return bt.v === 0x701 && x === 12 * 192 + 96 ? 0 : 3; };
}
const vi = {on: false};
const keep = [];
/*BLOCK*/
mem[0x500] = 0x600; mem[0x600 + 4 * 0x1A1] = 0x701; mem[0x600 + 4 * 0x1A2] = 0x702;
const out = sitesQuery({buildtypes_ref: 0x500, builds: [0x1A1, 0x1A2], first_only: true, who: 0,
  tiles: [[10, 4], [12, 4], [13, 4]], tiles_x: 50, tiles_y: 50, find_scratch: 0xD00, fn: {blocked_site: 0x636A50}});
console.log(JSON.stringify({out: out, calls: calls}));
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentFirstSiteTest(unittest.TestCase):
    def test_first_free_tile_per_type(self):
        src = AGENT_SRC
        begin, end = src.index('// == tile query'), src.index('// ---- Sight')
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'first_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r['out']['first'], {str(0x1A1): [12, 4], str(0x1A2): None})
        # the first free tile ends the search for its type: tile 13 never asked for 0x1A1
        self.assertEqual([c for c in r['calls'] if c[0] == 0x701], [[0x701, 10 * 192 + 96], [0x701, 12 * 192 + 96]])


if __name__ == '__main__':
    unittest.main()
