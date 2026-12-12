"""Battle diplomacy in the agent (docs/research/wire-diplomacy.md): the diplo and stance events, the 'diplo' job
(the verbs and the leader commands signal and rename) and the respond hook under node."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import diplomacy as D  # noqa: E402
import events  # noqa: E402
from game import AGENT_SRC  # noqa: E402
from _diplomacy_fixtures import snap  # noqa: E402


ENGINE = Path(__file__).resolve().parents[1]


class EventsTest(unittest.TestCase):
    """The diplo and stance events as lines, and the agent's hook config for them."""
    ME = 0

    def raw(self, kind, who, **kw):
        return events.entry(kind, 300, who, seen=kw.pop('seen', 1), me=self.ME, **kw)

    def test_proposal_and_answers(self):
        prop = self.raw('diplo', 2, id=1 << 3, x=1 << 0, y=1 << 2, type=2, a=1, b=0)
        lines = events.format([prop], 1, 'insight', None)
        self.assertEqual(len(lines), 1)
        self.assertIn('diplomacy  player 3 proposes: alliance; they give food; they ask wealth; a joint attack on '
                      'player 4 (amounts: diplomacy; answer: diplomacy accept 3 | reject 3)', lines[0])
        demand = self.raw('diplo', 1, y=1 << 2, a=1, b=0, type=-1)
        self.assertIn('player 2 demands tribute: they ask wealth', events.format([demand], 1, 'insight', None)[0])
        for code, words in ((2, 'accepts your offer'), (4, 'rejects your offer'), (6, 'withdraws its offer'),
                            (3, 'gives you: they give timber')):
            e = self.raw('diplo', 1, x=2, a=code, b=0, type=-1)
            self.assertIn(words, events.format([e], 1, 'insight', None)[0])

    def test_other_pairs_engine_only(self):
        other = self.raw('diplo', 2, a=1, b=3, type=1, seen=0)
        self.assertEqual(events.format([other], 1, 'insight', None), [])
        lines = events.format([other], 1, 'engine', None)
        self.assertTrue(lines[0].startswith('[engine] '), lines)
        self.assertIn('player 3 to player 4 proposes: peace', lines[0])

    def test_stance(self):
        e = self.raw('stance', 1, a=1, b=0)
        self.assertIn('stance  player 2 now war with you (was peace)', events.format([e], 1, 'insight', None)[0])
        other_me = events.entry('stance', 300, 1, a=1, b=0, seen=1, me=5)     # asked for another player
        self.assertEqual(events.format([other_me], 1, 'insight', None), [])

    def test_hook_config(self):
        cfg = events.hook_config(0, False, {})
        self.assertEqual(cfg['fns']['respond'], 0x006D03C0)
        self.assertEqual((cfg['dip_off'], cfg['dip_bytes'], cfg['diplos_off']), (0x692C, 0x5C, 0x74))
        self.assertEqual(events.KIND['diplo'], 12)
        src = AGENT_SRC
        self.assertIn('diplo: 12, stance: 13', src)                   # the agent's EVK and KIND agree


# -- the agent's diplo job under node -----------------------------------------------------------------------------------

HARNESS = r'''
const IMG = 0x400000;
function va(x) { return mk(x); }
function toVa(p) { return p.v >= 0x400000 && p.v < 0x1000000 ? p.v : null; }
function frame() { return 88; }
const mem = {};
const writes = [];
function rdN(v, n) { let x = 0; for (let i = n - 1; i >= 0; i--) { if (!((v + i) in mem)) throw new Error('access violation 0x' + (v + i).toString(16)); x = x * 256 + mem[v + i]; } return x; }
function wrN(v, n, x) { writes.push(v); x = x >>> 0; for (let i = 0; i < n; i++) { mem[v + i] = x & 0xFF; x = Math.floor(x / 256); } }
function mk(v) {
  return {
    v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, toString() { return '0x' + v.toString(16); },
    readPointer() { return mk(rdN(v, 4)); }, readU8() { return rdN(v, 1); },
    readS16() { const x = rdN(v, 2); return x >= 0x8000 ? x - 0x10000 : x; },
    readS32() { const x = rdN(v, 4); return x >= 0x80000000 ? x - 0x100000000 : x; },
    writeS32(x) { wrN(v, 4, x); },
  };
}
function put32(a, x) { for (let i = 0; i < 4; i++) { mem[a + i] = (x >>> (8 * i)) & 0xFF; } }
function put16(a, x) { mem[a] = x & 0xFF; mem[a + 1] = (x >> 8) & 0xFF; }
const calls = [];
let accept = 1, size = 0, locked = 0, neutral = 0, afford = 1, war = 1, flood = 0, pad = 0;
function grow(n) { size += n; put16(0xE8FF98, size); }
const L = 0xE3A390, LB = 0x6EEC;
const fns = {
  0x940A70: (cm) => { calls.push(['check_accept']); return accept; },
  0x942200: (cm, l, whom, arg) => { calls.push(['declare', cm.v, l.v, whom, arg]); grow(0xD + pad); },
  0x942100: (cm, l, whom, t) => { calls.push(['treaty', l.v, whom, t]); grow(0xD); },
  0x942700: (cm, l, whom, g, n) => { calls.push(['tribute', l.v, whom, g, n]); grow(0x11); },
  0x942500: (cm, l, whom) => { calls.push(['accept', l.v, whom]); grow(accept === 2 ? 0 : 9); },
  0x6D3240: (l, x, y) => { calls.push(['ping', l.v, x, y]); if (!flood) grow(9); },
  0x9411D0: (cm, who, ox, s) => { calls.push(['rename', who, ox, s.v]); grow(0x35); },
  0x594880: (g) => { calls.push(['teams_locked', g.v]); return locked; },
  0x6EBAE0: (l) => { calls.push(['is_neutral', l.v]); return neutral === l.v ? 1 : 0; },
  0x6D5CE0: (l, whom, cancel, out) => { calls.push(['afford_dow', l.v, whom, cancel]); return afford; },
  0x594670: (g) => { calls.push(['war_allowed', g.v]); return war; },
  0x664090: (t, r, who, a, b, c, d, e) => { calls.push(['cost', t.v, r]); return r === 2 ? 80 : 0; },
  0xA1EDD0: (s, w) => { calls.push(['wctor']); return s; },
  0xA1D3B0: (s) => { calls.push(['dctor']); return s; },
  0xA1E5E0: (b, s, i, n) => { calls.push(['dup']); },
};
function NativeFunction(addr, ret, args, conv) {
  const f = fns[addr.v];
  if (!f) throw new Error('no function at ' + addr);
  return (...a) => f(...a);
}
let allocs = 0x90000;
const Memory = {alloc(n) { const p = allocs; allocs += n + 0x10; for (let i = 0; i < n; i++) mem[p + i] = 0; return mk(p); },
                allocUtf16String(t) { return Memory.alloc(2 * t.length + 2); }};
const F = {dtor: (s) => { calls.push(['dtor', s.v]); }};
const keep = [];
/*ORDERS*/
/*BLOCK*/
for (let i = 0; i < 8; i++) put32(L + i * LB, i < 3 ? 3 : 0);       // leaders 0..2 valid
put32(L + 0x6EB8, 0x8000);
for (let r = 0; r < 6; r++) put32(0x8000 + 4 * r, [0, 0, 20, 0, 0, 0][r] ^ 0x8221);
put32(0xE85DDC, 0x7000); put32(0x7000 + 4 * (0x29C + 1), 0x7800); put32(0x7800, 0x71000);
put32(0x71000 + 0x78, 0x664090);
put32(0xC061E8, 0x6000);
put16(0xE8FF98, 0);
const A = {who: 0, mp: false, allied: false, command_manager: 0xE8FF60, check_accept: 0x940A70, size_va: 0xE8FF98,
           package_max: 0x200, leaders_va: L, leader_bytes: LB, gamec_ref: 0xC061E8, types_ref: 0xE85DDC,
           cost_fns: [0x664090], stock_off: 0x6EB8, stock_key: 0x8221, dow_types: [0x29C, 0x2A4],
           fn: {teams_locked: 0x594880, is_neutral: 0x6EBAE0, afford_dow: 0x6D5CE0, war_allowed: 0x594670},
           string_wctor: 0xA1EDD0, string_default: 0xA1D3B0, string_dup: 0xA1E5E0};
const job = JSON.parse(process.argv[2]);
const out = {};
function run(name, extra) { size = 0; put16(0xE8FF98, 0); out[name] = diploRun(Object.assign({}, A, job.war, extra || {})); out[name + 'Calls'] = calls.splice(0); }
run('war');
locked = 1; run('locked');
neutral = L + LB; run('neutralWhom');
neutral = 0; locked = 0; afford = 0; run('poor');
afford = 1; war = 0; run('noWar');
war = 1; accept = 0; run('notAccepted');
accept = 1; size = 0x1F8; put16(0xE8FF98, size); out.full = diploRun(Object.assign({}, A, job.war)); calls.splice(0);
run('deadWhom', {calls: [Object.assign({}, job.war.calls[0], {args: [5, 0]})]});
run('propose', job.propose);
accept = 2; run('proposeCut', job.propose); accept = 1;
run('ping', job.ping);
flood = 1; run('flood', job.ping); flood = 0;
run('rename', job.rename);
pad = 2; run('mp', {mp: true}); pad = 3; run('mpOdd', {mp: true}); pad = 0;
out.strayWrites = writes.filter((a) => !(a >= 0x90000 && a < 0xA0000)).length;
console.log(JSON.stringify(out));
'''


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentDiploTest(unittest.TestCase):
    """The agent's Diplomacy block (with the Orders block it uses) run under node on fake memory."""
    def test_diplo_job(self):
        src = AGENT_SRC
        orders_block = src[src.index('// ---- Orders'):src.index('// ---- end of Orders')]
        block = src[src.index('// ---- Diplomacy'):src.index('// ---- end of Diplomacy')]
        war = D.plan('war', snap(stances={(0, 1): 1}), {'player': 2})
        s = snap(stances={(0, 1): 1}, stock=(0, 0, 500, 0, 0, 0))
        prop = D.plan('propose', s, {'player': 2, 'alliance': True, 'give': 'wealth=10'})
        job = {'war': {'calls': war['calls'], 'checks': war['checks']},
               'propose': {'calls': prop['calls'], 'checks': prop['checks']},
               'ping': {'calls': D.plan_signal(2, 3, (50, 50))['calls'], 'checks': []},
               'rename': {'calls': D.plan_rename(0, 2003, 'Troy')['calls'], 'checks': []}}
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'diplo_harness.js'
            script.write_text(HARNESS.replace('/*ORDERS*/', orders_block).replace('/*BLOCK*/', block), encoding='utf-8')
            out = subprocess.run(['node', str(script), json.dumps(job)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        L = 0xE3A390
        self.assertTrue(r['war']['ok'], r['war'])
        self.assertEqual(r['war']['grew'], [0xD])
        # check_accept, the checks in order, then issue_declare(this = command_manager, your leader record, whom, 0)
        names = [c[0] for c in r['warCalls']]
        self.assertEqual(names, ['check_accept', 'teams_locked', 'afford_dow', 'war_allowed', 'declare'])
        self.assertEqual(r['warCalls'][-1], ['declare', 0xE8FF60, L, 1, 0])
        self.assertIn(['afford_dow', L, 1, 0], r['warCalls'])
        self.assertEqual(r['locked']['refused'], 'teams_locked')
        self.assertNotIn('declare', [c[0] for c in r['lockedCalls']])
        self.assertTrue(r['neutralWhom']['ok'])                     # a neutral whom: teams may change
        self.assertEqual(r['poor']['refused'], 'afford')
        self.assertEqual(r['poor']['cost'], [0, 0, 80, 0, 0, 0])   # the "Declare War" type 0x29C + whom's price
        self.assertEqual(r['poor']['stock'], [0, 0, 20, 0, 0, 0])
        self.assertEqual(r['noWar']['refused'], 'no_war')
        self.assertEqual(r['notAccepted']['refused'], 'not_accepted')
        self.assertEqual(r['full']['refused'], 'package_full')
        self.assertEqual(r['deadWhom']['refused'], 'no_leader')    # never the issue function's error dialog
        self.assertEqual(r['deadWhomCalls'], [['check_accept']])
        # a deal: its terms, then accept, in order, one job
        self.assertTrue(r['propose']['ok'], r['propose'])
        self.assertEqual([c[0] for c in r['proposeCalls'] if c[0] in ('treaty', 'tribute', 'accept')],
                         ['treaty', 'tribute', 'accept'])
        self.assertEqual(r['proposeCut']['refused'], 'not_sent')
        self.assertEqual((r['proposeCut']['failed'], r['proposeCut']['done']), ('accept', 2))
        self.assertEqual(r['pingCalls'][-1], ['ping', L, 2 * 192 + 96, 3 * 192 + 96])
        self.assertTrue(r['ping']['ok'])
        self.assertEqual(r['flood']['refused'], 'flood')
        self.assertTrue(r['rename']['ok'], r['rename'])
        rn = [c for c in r['renameCalls'] if c[0] == 'rename'][0]
        self.assertEqual(rn[1:3], [0, 2003])
        self.assertEqual(sum(1 for c in r['renameCalls'] if c[0] == 'dtor'), 2)    # both Strings closed
        self.assertTrue(r['mp']['ok'])                              # online: up to 2 padding bytes
        self.assertEqual(r['mpOdd']['refused'], 'size_mismatch')
        self.assertEqual(r['strayWrites'], 0)


# -- the respond hook and the stance poll under node --------------------------------------------------------------------

EVENT_HARNESS = r'''
const IMG = 0x400000;
let FRAME = 500;
function frame() { return FRAME; }
function playing() { return 1; }
function va(x) { return mk(x); }
function toVa(p) { return p.v; }
const mem = {};
function need(v) { return v in mem ? mem[v] : 0; }
function mk(v) {
  return {v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, readU8() { return need(v) & 0xFF; },
          readS32() { return need(v) | 0; }, readU32() { return need(v) >>> 0; }, readPointer() { return mk(need(v)); }};
}
function NativeFunction() { throw new Error('no game call expected'); }
const Interceptor = {attach() { return {detach() {}}; }};
const keep = [];
/*BLOCK*/
const L = 0xE3A390, LB = 0x6EEC, DIP = 0x692C, DB = 0x5C;
for (let w = 0; w < 4; w++) mem[L + w * LB] = 3;
function diplos(a, b, v) { mem[L + a * LB + 0x74 + 4 * b] = v; mem[L + b * LB + 0x74 + 4 * a] = v; }
function rec(a, b) { return L + a * LB + DIP + b * DB; }
function clear(a, b) { const r = rec(a, b); mem[r] = 0; mem[r + 8] = -1; for (let i = 0; i < 0x5C; i += 4) if (i > 8) mem[r + i] = 0; }
for (let a = 0; a < 4; a++) for (let b = 0; b < 4; b++) clear(a, b);
diplos(0, 1, 1); diplos(0, 2, 0); diplos(0, 3, 0);
ev.on = true;
ev.cfg = {me: 0, keep_all: false, leaders_va: L, leader_bytes: LB, dip_off: DIP, dip_bytes: DB, diplos_off: 0x74,
          dip_treaty: 8, dip_offers: 0xC, dip_attacks: 0x3C};
ev.cap = 32; ev.ring = new Int32Array(32 * EVF); ev.head = 0; ev.n = 0; ev.dropped = 0; ev.dip = null;
const H = evHooks.respond;
function respond(who, whom, r, during) {
  const ctx = {context: {ecx: mk(L + who * LB)}};
  mem[L + who * LB + 8] = who;
  H.onEnter.call(ctx, [{toInt32() { return whom; }}, {toInt32() { return r; }}]);
  if (during) during();
  H.onLeave.call(ctx);
}
// player 3 (leader 2) proposes alliance, gives 100 food, asks 50 wealth, a joint attack on leader 3: the terms are
// set first (action_treaty, action_offer, action_attack), then action_respond(1) sets its agree
{ const r = rec(2, 0); mem[r + 8] = 2; mem[r + 0xC] = 100; mem[r + 0xC + 8] = -50; mem[r + 0x3C + 12] = 1; }
respond(2, 0, 1, () => { mem[rec(2, 0)] = 1; });
// player 2 (leader 1) accepts your offer: you had agreed; the deal ran and both records were cleared
mem[rec(0, 1)] = 1; mem[rec(1, 0) + 8] = 1;
respond(1, 0, 1, () => { clear(0, 1); clear(1, 0); });
// player 4 rejects your offer, then withdraws its own
mem[rec(0, 3)] = 1;
respond(3, 0, 2, () => { clear(0, 3); clear(3, 0); });
respond(3, 0, 0);
// a pair you are not in, and your own answer: not kept on In sight
respond(2, 1, 1);
respond(0, 2, 1);
// the stance poll: the first learns, a change is an event
evPollDiplo();
diplos(0, 1, 0);
FRAME = 515;
evPollDiplo();
console.log(JSON.stringify(evEntries()));
'''


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentDiploEventsTest(unittest.TestCase):
    """The agent's Sight and Events blocks under node: the respond hook's event and the stance poll."""
    def test_respond_hook_and_stance_poll(self):
        src = AGENT_SRC
        block = ''.join(src[src.index(a):src.index(b)] for a, b in (('// ---- Sight', '// ---- end of Sight'),
                                                                     ('// ---- Events', '// ---- end of Events')))
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'diplo_events.js'
            script.write_text(EVENT_HARNESS.replace('/*BLOCK*/', block), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = json.loads(out.stdout)
        got = [(events.KIND_NAMES[r[0]], r[2], r[3], r[4], r[5], r[6], r[7], r[8]) for r in rows]
        # kind, who, id (attack mask), x (gives), y (asks), type (treaty), a (outcome), b (whom / new stance)
        self.assertEqual(got, [('diplo', 2, 1 << 3, 1, 1 << 2, 2, 1, 0),
                               ('diplo', 1, 0, 0, 0, 1, 2, 0),
                               ('diplo', 3, 0, 0, 0, -1, 4, 0),
                               ('diplo', 3, 0, 0, 0, -1, 6, 0),
                               ('stance', 1, -1, -1, -1, -1, 1, 0)])
        lines = events.format(rows, 1, 'insight', None)
        self.assertIn('player 3 proposes: alliance; they give food; they ask wealth; a joint attack on player 4',
                      lines[0])
        self.assertIn('player 2 accepts your offer: peace', lines[1])
        self.assertIn('stance  player 2 now war with you (was peace)', lines[-1])


if __name__ == '__main__':
    unittest.main()
