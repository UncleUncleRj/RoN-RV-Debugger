"""Two reads for Wire play: your own buildings in `units` (ids, tiles, queue), and `can` (what each of your buildings
can queue now, with cost and the reason when not), from the same engine checks the order job makes
(docs/wire-play.md, "Information" -> "Reads, pulled"; docs/research/orders.md)."""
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
import orders  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import FILTER_BUILT, mode_rule  # noqa: E402
from symbols import Symbols  # noqa: E402
import units  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]
S = Symbols.load(MAP)
P = PdbTypes.load(PDB)
ME = 1
NAMES = {0x32: 'Citizen', 0x40: 'Hoplite', 0x41: 'Slinger', 0x220: 'Classical Age', 0x230: 'Bronze Working',
         0x231: 'Writing'}


def b(oid, name, x, y, queued=0):
    return {'id': oid, 'type': name, 'military': False, 'x': x, 'y': y, 'hp': 100, 'max_hp': 100, 'queued': queued}


OWN_B = [b(2000, 'Small City', 10, 10, queued=2), b(2001, 'Barracks', 14, 12), b(2002, 'Library', 12, 15)]
OWN_U = [{'id': 1, 'type': 'Hoplite', 'military': True, 'x': 11, 'y': 11, 'hp': 50, 'max_hp': 50}]
ENEMY_B = [b(2000, 'Small City', 70, 70)]
COST = [50, 0, 0, 0, 0, 0]


def item(t, avail=4, pay=True, cq=True, qf=0, researching=False, cost=COST):
    return {'type': t, 'avail': avail, 'pay': pay, 'can_queue': cq, 'queue_fail': qf, 'researching': researching,
            'cost': list(cost)}


JOB = {'buildings': [
    {'id': 2000, 'queued': 2, 'queue_max': 5, 'items': [
        item(0x32), item(0x220, pay=False, cq=False, qf=5, cost=[400, 400, 0, 0, 0, 0])]},
    {'id': 2001, 'queued': 0, 'queue_max': 5, 'items': [
        item(0x40), item(0x41, avail=2, cq=False, qf=1), item(0x40, cq=False, qf=2)]},
    {'id': 2002, 'queued': 0, 'queue_max': 5, 'items': [
        item(0x230, researching=True, cq=False, qf=1), item(0x231)]}]}


class FakeRpc:
    def status(self):
        return {'mp': False, 'playing': True, 'frame': 900, 'paused': False}


class FakeGame:
    def __init__(self):
        self.rpc = FakeRpc()
        self.jobs = []
        self.altered = []
        self.info = {}
        self.pid = 3
        self.run = None
        self.owned = True
        self.sym = S

    def alive(self):
        return True

    def needs_stop(self):
        return True

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        if kind == 'can':
            want = set(args['ids'])
            return {'buildings': [dict(x) for x in JOB['buildings'] if x['id'] in want]}
        return {'objects': [], 'tiles': []}


def kind_of(i):
    return 'unit' if orders.UNIT_FIRST <= i <= orders.UNIT_LAST else 'tech'


def daemon(game, sight='insight', play='wire'):
    d = Daemon(sym=S, types=P)
    d.game = game
    d.play_mode, d.sight = play, sight
    blds = {ME: OWN_B, 2: ENEMY_B}

    def type_index(self, g, name, kind):
        for i, n in NAMES.items():
            if n.lower() == str(name).lower() and kind_of(i) == kind:
                return i
        raise ValueError('no %s type named %r' % (kind, name))
    patches = [mock.patch.object(Daemon, '_me', lambda self, g: ME),
               mock.patch.object(Daemon, '_units_of', lambda self, g, who: [dict(u) for u in OWN_U] if who == ME
                                 else []),
               mock.patch.object(Daemon, '_buildings_of', lambda self, g, who: [dict(x) for x in blds.get(who, [])]),
               mock.patch.object(Daemon, '_own_buildings', lambda self, g, me: [dict(x) for x in OWN_B]),
               mock.patch.object(Daemon, 'type_name', lambda self, g, i, shown=True: NAMES.get(i)),
               mock.patch.object(Daemon, 'order_type_index', type_index),
               mock.patch.object(Daemon, '_type_count', lambda self, g: 0x300),
               mock.patch.object(Daemon, 'players', lambda self, g, shared=False: [])]
    for p in patches:
        p.start()
    d._patches = patches
    return d


class Case(unittest.TestCase):
    def make(self, *a, **kw):
        d = daemon(*a, **kw)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        return d


class UnitsBuildingsTest(Case):
    def test_units_lists_own_buildings(self):
        for sight in ('insight', 'engine'):
            d = self.make(FakeGame(), sight=sight)
            rep = d.handle({'op': 'units'})
            self.assertTrue(rep['ok'], rep.get('error'))
            text = '\n'.join(rep['data']['lines'])
            self.assertIn('3 buildings', text)
            self.assertIn('#2000 at (10, 10), queue 2', text)
            self.assertIn('#2001 at (14, 12)', text)
            self.assertIn('Library: #2002 at (12, 15)', text)
            self.assertEqual([x['id'] for x in rep['data']['buildings']], [2000, 2001, 2002])

    def test_building_lines_queue_only_when_known(self):
        lines = units.building_lines([dict(ENEMY_B[0])] + [{k: v for k, v in OWN_B[1].items() if k != 'queued'}])
        self.assertNotIn('queue', '\n'.join(lines))

    def test_player_buildings_reads_queue_for_own_only(self):
        # units.player_buildings(queue=True) adds BuildData::queued (+0x82); without it no queue key
        mem = {}
        objs, arr, p = 0x10000, 0x20000, 0x30000
        mem[0x00C0618C] = objs.to_bytes(4, 'little')
        mem[objs + 0x184] = (2001).to_bytes(4, 'little')          # buildings 2000 .. [objects + 0x184 + 4 who] - 1
        mem[objs + 0x14] = arr.to_bytes(4, 'little')
        mem[arr + 4 * 2000] = p.to_bytes(4, 'little')
        rec = bytearray(0x28)
        rec[8], rec[9] = 1, 0
        rec[0x18:0x1C] = (0x40000).to_bytes(4, 'little')
        rec[0x10:0x14] = (10 * 192 ^ 0x63637).to_bytes(4, 'little')
        rec[0x14:0x18] = (12 * 192 ^ 0x63637).to_bytes(4, 'little')
        rec[0x20:0x24] = (100).to_bytes(4, 'little')
        mem[p] = bytes(rec)
        mem[p + 0x82] = bytes([3])
        mem[0x40004] = (0x19F).to_bytes(4, 'little')

        class G:
            base = 0x400000

            def read(self, addr, n):
                return mem[addr][:n]
        got = units.player_buildings(G(), 0, lambda t: 'Small City', queue=True)
        self.assertEqual((got[0]['id'], got[0]['queued']), (2000, 3))
        self.assertNotIn('queued', units.player_buildings(G(), 0, lambda t: 'Small City')[0])


class CanTest(Case):
    def test_can_lists_available_and_why_not(self):
        g = FakeGame()
        d = self.make(g)
        rep = d.handle({'op': 'can', 'args': {'ids': '2000 2001 2002'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        kind, args = g.jobs[-1]
        self.assertEqual(kind, 'can')
        self.assertEqual((args['who'], args['ids']), (0, [2000, 2001, 2002]))
        self.assertIn(0x32, args['types'])
        self.assertIn(0x230, args['types'])
        self.assertNotIn(0x1A0, args['types'])                    # buildings are built, not queued
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('Citizen: yes, 50f', text)
        self.assertIn('Classical Age: no, too few resources (400f 400t)', text)
        self.assertIn('Hoplite: yes', text)
        self.assertIn('Slinger: no, not available to you yet', text)
        self.assertIn('no, the building\'s queue is full', text)
        self.assertIn('Bronze Working: no, already researched or being researched', text)
        self.assertIn('Writing: yes', text)
        self.assertIn('queue 2/5', text)
        cz = rep['data']['buildings'][0]['items'][0]
        self.assertEqual((cz['name'], cz['kind'], cz['ok'], cz['why'], cz['cost']),
                         ('Citizen', 'unit', True, None, {'food': 50}))

    def test_can_names_are_what_order_accepts(self):
        d = self.make(FakeGame())
        rep = d.handle({'op': 'can', 'args': {'ids': '2000'}})
        for it in rep['data']['buildings'][0]['items']:
            self.assertEqual(d.order_type_index(d.game, it['name'], it['kind']), it['type'])

    def test_can_refuses_foreign_and_missing_alike(self):
        g = FakeGame()
        d = self.make(g)
        msgs = []
        for ids in ('2:2000', '2009'):
            rep = d.handle({'op': 'can', 'args': {'ids': ids}})
            self.assertFalse(rep['ok'])
            msgs.append(rep['error'].replace(ids if ':' in ids else '1:' + ids, 'T'))
        self.assertEqual(msgs[0], msgs[1])
        self.assertEqual(msgs[0], orders.HIDDEN % 'T')
        self.assertEqual([k for k, _a in g.jobs if k == 'can'], [])
        rep = d.handle({'op': 'can', 'args': {'ids': '1'}})                 # a unit, not a building
        self.assertFalse(rep['ok'])

    def test_mode_row(self):
        self.assertEqual(tuple(mode_rule('can', {}, p, s) for p, s in (('wire', 'insight'), ('wire', 'engine'),
                                                                       ('lmh', 'insight'), ('lmh', 'engine'))),
                         ('filtered', 'run', 'refused', 'run'))
        self.assertIn('can', FILTER_BUILT)                     # own side only: it runs on In sight
        d = self.make(FakeGame(), play='lmh', sight='insight')
        rep = d.handle({'op': 'can', 'args': {'ids': '2000'}})
        self.assertFalse(rep['ok'])
        self.assertIn('refused by Sight', rep['error'])

    def test_mcp_and_cli(self):
        t = mcp_tools.BY_NAME['can']
        self.assertEqual((t['op'], t['inputSchema']['required']), ('can', ['ids']))
        self.assertIn('buildings', mcp_tools.BY_NAME['units']['description'])
        for words in (['2000', '2001'], ['2000,2001']):
            op, args, _t = to_request(build_parser().parse_args(['can', '--ids'] + words))
            self.assertEqual((op, args), ('can', {'ids': '2000 2001'}))


# -- the agent's can job under node (the Orders section's helpers) ----------------------------------------------------

BLOCK_BEGIN = '// ---- Orders'
BLOCK_END = '// ---- end of Orders'

HARNESS = r'''
const NULL = null;
function va(x) { return mk(x); }
function toVa(p) { return p.v >= 0x400000 && p.v < 0x1000000 ? p.v : null; }
function frame() { return 5; }
const mem = {};
function rdN(v, n) { let x = 0; for (let i = n - 1; i >= 0; i--) { if (!((v + i) in mem)) throw new Error('access violation 0x' + (v + i).toString(16)); x = x * 256 + mem[v + i]; } return x; }
const writes = [];
function mk(v) {
  return {
    v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, toString() { return '0x' + v.toString(16); },
    readPointer() { return mk(rdN(v, 4)); }, readU8() { return rdN(v, 1); },
    readS8() { const x = rdN(v, 1); return x >= 0x80 ? x - 0x100 : x; },
    readS16() { const x = rdN(v, 2); return x >= 0x8000 ? x - 0x10000 : x; },
    readS32() { const x = rdN(v, 4); return x >= 0x80000000 ? x - 0x100000000 : x; },
    writeS32(x) { writes.push(v); }, writeU8(x) { writes.push(v); }, writeS16(x) { writes.push(v); },
    writePointer(p) { writes.push(v); },
  };
}
function put32(a, x) { for (let i = 0; i < 4; i++) mem[a + i] = (x >>> (8 * i)) & 0xFF; }
function zero(a, n) { for (let i = 0; i < n; i++) mem[a + i] = 0; }
const calls = [];
// the building makes 0x32 and 0x220; 0x220 is a tech too poor to pay; queue_fail set by can_queue
const fns = {
  0x62DB10: (b, t, f) => { calls.push(['can_make', b.v, t, f]); return (t === 0x32 || t === 0x220) ? 1 : 0; },
  0x6E33A0: (l, t, f) => { calls.push(['avail', l.v, t, f]); return 4; },
  0x6DB510: (l, t, a, c, d) => { calls.push(['researching', t, a, c, d]); return 0; },
  0x667570: (tp, who, a, c, d) => { calls.push(['pay', tp.v, who, a, c, d]); return tp.v === 0x8900 ? 0 : 1; },
  0x62DA00: (b, t) => { calls.push(['can_queue', b.v, t]); put32(0xCAB3A4, t === 0x220 ? 5 : 0); return t === 0x32 ? 1 : 0; },
  0x664090: (tp, r, who, a, c, d, e, f) => { calls.push(['cost', tp.v, r, who, a, c, d, e, f]); return r === 0 ? (tp.v === 0x8900 ? 400 : 50) : 0; },
};
function NativeFunction(addr, ret, args, conv) {
  const f = fns[addr.v];
  if (!f) throw new Error('no function at ' + addr);
  return (...a) => f(...a);
}
const Memory = {alloc(n) { return mk(0x90000); }};
const keep = [];
/*BLOCK*/
put32(0xC0AB84, 0x3000); zero(0x3000, 2100 * 4); put32(0xC0ACCC, 10);
put32(0x3000 + 4 * 2000, 0x6000); zero(0x6000, 0x100); put32(0x6000, 0x50000); mem[0x6008] = 1; mem[0x6009] = 0;
mem[0x6000 + 0x82] = 2; put32(0x6000 + 0x88, 5);
put32(0x3000 + 4 * 2001, 0x6100); zero(0x6100, 0x100); put32(0x6100, 0x50000); mem[0x6108] = 1; mem[0x6109] = 1;
zero(0x50000, 0x200); put32(0x50000 + 0x3C, 0x41C000); put32(0x50000 + 0x198, 0x62DB10);
put32(0xE85DDC, 0x7000); zero(0x7000, 0x1000);
put32(0x7000 + 4 * 0x32, 0x8800); put32(0x7000 + 4 * 0x220, 0x8900); put32(0x7000 + 4 * 0x40, 0x8A00);
for (const t of [0x8800, 0x8900, 0x8A00]) { zero(t, 0x100); put32(t, 0x71000); }
zero(0x71000, 0x100); put32(0x71000 + 0x84, 0x667570); put32(0x71000 + 0x78, 0x664090);
put32(0xCAB3A4, 0);
const out = canQuery({who: 0, ids: [2000, 2001, 1999], types: [0x32, 0x40, 0x220, 0x221], tech_first: 0x21F,
  objects_va: 0xC0AB84, building_first: 2000, leaders_va: 0xE3A390, leader_bytes: 0x6EEC, types_ref: 0xE85DDC,
  queue_fail_va: 0xCAB3A4, pay_fns: [0x667570], self_fns: [0x41C000], make_fns: [0x62DB10], cost_fns: [0x664090],
  fn: {researching: 0x6DB510, type_avail: 0x6E33A0, can_queue: 0x62DA00}});
console.log(JSON.stringify({out: out, calls: calls, writes: writes.length}));
'''


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentCanTest(unittest.TestCase):
    def test_can_job(self):
        src = (ENGINE / 'agent.js').read_text(encoding='utf-8')
        begin, end = src.index(BLOCK_BEGIN), src.index(BLOCK_END)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'can_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        bs = r['out']['buildings']
        # 2000: the two types it makes (BuildData::can_make(t, 1), the menus' test), with the checks and costs;
        # 2001 belongs to another leader, 1999 is not a building: no answer, nothing called on them
        self.assertEqual([x['id'] for x in bs], [2000, 2001, 1999])
        self.assertEqual((bs[0]['queued'], bs[0]['queue_max']), (2, 5))
        items = {i['type']: i for i in bs[0]['items']}
        self.assertEqual(sorted(items), [0x32, 0x220])
        cz, age = items[0x32], items[0x220]
        self.assertEqual((cz['avail'], cz['pay'], cz['can_queue'], cz['queue_fail'], cz['cost']),
                         (4, True, True, 0, [50, 0, 0, 0, 0, 0]))
        self.assertEqual((age['pay'], age['can_queue'], age['queue_fail'], age['researching'], age['cost'][0]),
                         (False, False, 5, False, 400))
        self.assertIsNone(cz['researching'])                      # units are not researched
        self.assertEqual(bs[1].get('error'), 'missing')
        self.assertEqual(bs[2].get('error'), 'missing')
        self.assertNotIn(['can_make', 0x6100, 0x32, 1], r['calls'])
        self.assertIn(['cost', 0x8800, 0, 0, -1, -1, 0, 1, -1], r['calls'])    # get_cost(r, who, -1, -1, 0, 1, -1)
        self.assertIn(['pay', 0x8800, 0, -1, -1, 1], r['calls'])
        self.assertIn(['researching', 0x220, -1, 0, 0], r['calls'])
        self.assertEqual(r['writes'], 0)                         # nothing written


if __name__ == '__main__':
    unittest.main()
