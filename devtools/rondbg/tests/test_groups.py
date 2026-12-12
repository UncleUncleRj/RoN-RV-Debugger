"""The wishlist's call-savers for units (docs/buttons.md, parts C and D): idle Citizens, the working count of each
gathering building, army filtered by type or idle, and group names (@NAME wherever ids are taken)."""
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
import units  # noqa: E402
from daemon import Daemon  # noqa: E402
from _order_fixtures import ENEMY, OWN, FakeGame, FakeWorld, ME, daemon, obj  # noqa: E402
from game import AGENT_SRC  # noqa: E402

UNITS = [{'id': 1, 'type': 'Hoplite', 'type_index': 0x40, 'military': True, 'x': 10, 'y': 10, 'hp': 50, 'max_hp': 50},
         {'id': 2, 'type': 'Hoplite', 'type_index': 0x40, 'military': True, 'x': 11, 'y': 10, 'hp': 50, 'max_hp': 50},
         {'id': 4, 'type': 'Scout', 'type_index': 0x45, 'military': True, 'x': 30, 'y': 30, 'hp': 50, 'max_hp': 50},
         {'id': 3, 'type': 'Citizen', 'type_index': 0x32, 'military': False, 'x': 12, 'y': 12, 'hp': 20, 'max_hp': 20},
         {'id': 5, 'type': 'Citizen', 'type_index': 0x33, 'military': False, 'x': 14, 'y': 12, 'hp': 20,
          'max_hp': 20}]
IDLE = {1: False, 2: True, 4: True, 3: True, 5: False}
BUILDINGS = [{'id': 2000, 'type': 'Small City', 'type_index': 0x19E, 'x': 10, 'y': 10, 'hp': 1, 'max_hp': 1,
              'queued': 0, 'city': 0},
             {'id': 2001, 'type': 'Farm', 'type_index': 0x1A1, 'x': 20, 'y': 20, 'hp': 1, 'max_hp': 1, 'queued': 0,
              'city': 0}]


class GroupsGame(FakeGame):
    def job(self, kind, args, deadline_ms):
        if kind == 'working':
            self.jobs.append((kind, args))
            return {'working': {'2001': [2, 5]}}
        return super().job(kind, args, deadline_ms)


class Case(unittest.TestCase):
    def make(self, g=None):
        g = g or GroupsGame()
        w = FakeWorld(OWN + [obj(ME, 4, name='Scout'), obj(ME, 5, military=False, name='Citizen')] + ENEMY)
        d = daemon(g, w=w)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        for p in (mock.patch.object(Daemon, '_units_of', lambda self, g, who: [dict(u) for u in UNITS]
                                    if who == ME else []),
                  mock.patch.object(Daemon, '_idle_flags', lambda self, g, me, ids: {i: IDLE.get(i) for i in ids}),
                  mock.patch.object(Daemon, '_own_buildings', lambda self, g, me: [dict(b) for b in BUILDINGS]),
                  mock.patch.object(Daemon, 'players', lambda self, g, shared=False: []),
                  mock.patch.object(Daemon, '_site_world', lambda self, g, me: ({'tiles_x': 100, 'tiles_y': 100}, [
                      {'who': ME - 1, 'index': 0, 'o': 2000, 'name': 'Athens', 'tx': 10, 'ty': 10, 'radius': 9}]))):
            p.start()
            self.addCleanup(p.stop)
        return d, g

    def orders(self, g):
        return [a for k, a in g.jobs if k == 'order']


class GroupTest(Case):
    def test_save_list_and_drop(self):
        d, g = self.make()
        rep = d.handle({'op': 'group', 'args': {'name': 'front', 'ids': '1 2 99'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('group front: 2 units (1 2)', text)
        self.assertIn('99', text)                                    # not yours or not there: left out, named
        rep = d.handle({'op': 'group', 'args': {}})
        self.assertIn('front: 2 (2 Hoplite) around (10,10); ids 1 2', '\n'.join(rep['data']['lines']))
        rep = d.handle({'op': 'group', 'args': {'name': 'front', 'drop': True}})
        self.assertTrue(rep['ok'])
        rep = d.handle({'op': 'group', 'args': {}})
        self.assertIn('no groups', '\n'.join(rep['data']['lines']))

    def test_at_name_in_order_and_army(self):
        d, g = self.make()
        d.handle({'op': 'group', 'args': {'name': 'front', 'ids': '1 2'}})
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '@front', 'x': 50, 'y': 50}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.orders(g)[-1]['ids'], [1, 2])
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 40, 'y': 40, 'ids': '@front'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.orders(g)[-1]['ids'], [1, 2])

    def test_unknown_group(self):
        d, g = self.make()
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '@nope', 'x': 50, 'y': 50}})
        self.assertFalse(rep['ok'])
        self.assertIn('no group named nope', rep['error'])

    def test_groups_belong_to_one_match(self):
        d, g = self.make()
        d.handle({'op': 'group', 'args': {'name': 'front', 'ids': '1 2'}})
        g.run = 'another run'
        rep = d.handle({'op': 'group', 'args': {}})
        self.assertIn('no groups', '\n'.join(rep['data']['lines']))


class ArmyFilterTest(Case):
    def test_by_type(self):
        d, g = self.make()
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 40, 'y': 40, 'type': 'hop'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.orders(g)[-1]['ids'], [1, 2])          # not the Scout

    def test_idle_only(self):
        d, g = self.make()
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 40, 'y': 40, 'idle': True}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(self.orders(g)[-1]['ids'], [2, 4])

    def test_another_players_id_is_refused_not_mixed_up(self):
        d, g = self.make()
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 40, 'y': 40, 'ids': '2:2', 'idle': True}})
        self.assertFalse(rep['ok'])
        self.assertIn('not your unit', rep['error'])
        self.assertEqual(self.orders(g), [])                # your own #2 was not ordered instead

    def test_nothing_matches(self):
        d, g = self.make()
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 40, 'y': 40, 'type': 'knight'}})
        self.assertFalse(rep['ok'])
        self.assertIn('no units of yours match', rep['error'])


class IdleAndWorkingTest(Case):
    def test_units_idle_lists_idle_citizens_and_the_button(self):
        d, g = self.make()
        rep = d.handle({'op': 'units', 'args': {'idle': True}})
        self.assertTrue(rep['ok'], rep.get('error'))
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('1 idle Citizen', text)
        self.assertIn('ids 3', text)
        self.assertIn('order use 2000 "send idle Citizens to work"', text)

    def test_working_counts_on_gathering_buildings(self):
        d, g = self.make()
        rep = d.handle({'op': 'units', 'args': {}})
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('#2001 at (20, 20), working 2/5', text)
        self.assertEqual([a['ids'] for k, a in g.jobs if k == 'working'], [[2000, 2001]])

    def test_building_lines_working(self):
        lines = units.building_lines([dict(BUILDINGS[1], working=(5, 5))])
        self.assertIn('working 5/5 (full)', lines[0])


class WiringTest(unittest.TestCase):
    def test_tools(self):
        import mcp_tools
        from rondbg import build_parser, to_request
        from rules import mode_rule
        self.assertIn('group', mcp_tools.BY_NAME)
        props = mcp_tools.BY_NAME['army']['inputSchema']['properties']
        self.assertIn('type', props)
        self.assertIn('idle', props)
        self.assertIn('idle', mcp_tools.BY_NAME['units']['inputSchema']['properties'])
        self.assertEqual(mode_rule('group', {}, 'wire', 'insight'), 'run')
        ns = build_parser().parse_args(['group', 'front', '--ids', '1', '2'])
        self.assertEqual(to_request(ns)[:2], ('group', {'name': 'front', 'ids': '1 2'}))
        ns = build_parser().parse_args(['army', 'move', '4', '5', '--type', 'hop', '--idle'])
        self.assertEqual(to_request(ns)[1]['type'], 'hop')
        self.assertTrue(to_request(ns)[1]['idle'])
        ns = build_parser().parse_args(['units', '--idle'])
        self.assertTrue(to_request(ns)[1]['idle'])


ENGINE = Path(__file__).resolve().parents[1]
HARNESS = r"""
function va(x) { return mk(x); }
function toVa(p) { return p.v >= 0x400000 && p.v < 0x1000000 ? p.v : null; }
const mem = {};
function rdN(v, n) { let x = 0; for (let i = n - 1; i >= 0; i--) x = x * 256 + (mem[v + i] || 0); return x; }
function mk(v) {
  return {v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, readPointer() { return mk(rdN(v, 4)); },
    readU8() { return rdN(v, 1); }, readS8() { const x = rdN(v, 1); return x >= 0x80 ? x - 0x100 : x; }};
}
function put32(a, x) { for (let i = 0; i < 4; i++) mem[a + i] = (x >>> (8 * i)) & 0xFF; }
const calls = [];
function NativeFunction(addr, ret, args, conv) { return (b, a1, a2) => { calls.push([b.v, a1, a2]); return 3; }; }
const keep = [];
const Memory = {alloc() { return mk(0x90000); }};
/*BLOCK*/
put32(0xC0AB84, 0x3000);
for (const [id, p, room] of [[2000, 0x6000, 0], [2001, 0x6100, 5]]) {
  put32(0x3000 + 4 * id, p); mem[p + 8] = 1; mem[p + 9] = 0; put32(p, 0x50000); mem[p + 0x80] = room;
}
put32(0x50000 + 0x3C, 0x41C000);
const out = workingQuery({who: 0, ids: [2000, 2001, 2002], objects_va: 0xC0AB84, self_fns: [0x41C000],
  fn: {num_gatherers: 0x630450}});
console.log(JSON.stringify({out: out, calls: calls}));
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentWorkingTest(unittest.TestCase):
    def test_working_job(self):
        src = AGENT_SRC
        begin, end = src.index('// ---- Orders'), src.index('// ---- end of Orders')
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'working_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # only the building with room (gather_max 5) is asked, num_gatherers(0, 0); a missing id is skipped
        self.assertEqual(r['out']['working'], {'2001': [3, 5]})
        self.assertEqual(r['calls'], [[0x6100, 0, 0]])


if __name__ == '__main__':
    unittest.main()
