"""The agent's Orders block run under node: its markers and the harness that stubs the game around it (shared by
test_order_op.py and test_wire_units.py)."""
from pathlib import Path


ENGINE = Path(__file__).resolve().parents[1]


# The lines that open and close the Orders block in the agent's source (hooks/orders.js to hooks/buttons.js).
BLOCK_BEGIN = '// ---- Orders'


BLOCK_END = '// ---- end of Orders'


# Node script: Frida's pointers and Memory over a fake memory, the game's functions as stubs, the block's code in
# place of /*BLOCK*/, then the jobs whose results it prints as JSON.
HARNESS = r'''
const NULL = null;
const IMG = 0x400000;
function va(x) { return mk(x); }
function toVa(p) { return p.v >= 0x400000 && p.v < 0x1000000 ? p.v : null; }
function frame() { return 77; }
const mem = {};                       // address -> byte
const writes = [];
function rdN(v, n) { let x = 0; for (let i = n - 1; i >= 0; i--) { if (!((v + i) in mem)) throw new Error('access violation 0x' + (v + i).toString(16)); x = x * 256 + mem[v + i]; } return x; }
function wrN(v, n, x) { writes.push(v); x = x >>> 0; for (let i = 0; i < n; i++) { mem[v + i] = x & 0xFF; x = Math.floor(x / 256); } }
function mk(v) {
  return {
    v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, toString() { return '0x' + v.toString(16); },
    readPointer() { return mk(rdN(v, 4)); }, readU8() { return rdN(v, 1); },
    readS8() { const x = rdN(v, 1); return x >= 0x80 ? x - 0x100 : x; },
    readS16() { const x = rdN(v, 2); return x >= 0x8000 ? x - 0x10000 : x; },
    readS32() { const x = rdN(v, 4); return x >= 0x80000000 ? x - 0x100000000 : x; },
    writeS32(x) { wrN(v, 4, x); }, writeU8(x) { wrN(v, 1, x); }, writeS16(x) { wrN(v, 2, x); },
    writePointer(p) { wrN(v, 4, p.v); },
  };
}
function put32(a, x) { for (let i = 0; i < 4; i++) { mem[a + i] = (x >>> (8 * i)) & 0xFF; } }
function put16(a, x) { mem[a] = x & 0xFF; mem[a + 1] = (x >> 8) & 0xFF; }
const calls = [];
let accept = 1, size = 0;
function grow(n) { size += n; put16(0xE8FF98, size); }
const fns = {
  0x940A70: (cm) => { calls.push(['accept', cm.v]); return accept; },
  0x941720: (cm, g, ...rest) => {
    const n = g.add(0xC).readS32(), who = g.add(0x4A).readU8(), ids = [];
    for (let i = 0; i < n; i++) ids.push(g.add(0x8CC + 2 * i).readS16());
    calls.push(['move', cm.v, n, who, ids, g.readPointer().v].concat(rest));
    grow(3 + 2 * n + 0x16); },
  0x941BE0: (cm, g, t, num) => { calls.push(['queue_up', g.add(0xC).readS32(), t, num]); grow(3 + 2 * g.add(0xC).readS32() + 9); },
  0x942C40: (cm, o, slot) => { calls.push(['unqueue', o.v, slot]); grow(0xF); },
  0x942A80: (cm, leader, good, flags) => { calls.push(['sell', leader.v, good, flags]); grow(0xD); },
  0x941B80: (cm, g, t, id, who, x, y) => { calls.push(['spell', t, id, who]); grow(3 + 2 * g.add(0xC).readS32() + 0x15); },
  0x7095E0: (g, t, id, who, x, y) => { calls.push(['validate', g.add(0xC).readS32(), t, id, who]); return t === 0x282 ? 1 : 0; },
  0x941A20: (cm, g, ox, q) => { calls.push(['gather', ox, q]); grow(3 + 2 + 9); },
  0x9418D0: (cm, g) => { grow(3 + 2 * g.add(0xC).readS32()); },                 // halt: the group kept, command dropped
  0x941ED0: (cm, g) => { grow(3 + 2 * g.add(0xC).readS32() + 0xD + 3); },       // guard: 3 padding bytes after
  0x941800: (cm, g) => { grow(3 + 0xA); },                                       // patrol: a repeated group
  // CommandManager::issue_attack as its machine code writes the command (0x009415E0): [ebp-0x14] = 4, then
  // ox -> -0x13, whom -> -0xF, arg 4 -> -0xB, arg 5 -> -7: 0x11 bytes
  0x9415E0: (cm, g, ox, whom, a4, a5) => {
    const b = [4];
    for (const v of [ox, whom, a4, a5]) for (let i = 0; i < 4; i++) b.push((v >>> (8 * i)) & 0xFF);
    calls.push(['attack', b.map((x) => (x < 16 ? '0' : '') + x.toString(16)).join('')]);
    grow(3 + 2 * g.add(0xC).readS32() + 0x11); },
  0x610AB0: (self) => { calls.push(['captain', self.v]); return self.v === 0x5300 ? 1 : -1; },
  0x667570: (t, who, a, b, c) => { calls.push(['pay', t.v, who, a, b, c]); return t.v === 0x7900 ? 0 : 1; },
  0x6DB510: (l, t, a, b, c) => { calls.push(['researching', l.v, t, a, b, c]); return 0; },
  0x6E0C80: (l, t) => { calls.push(['has_tech', l.v, t]); return t === 0x231 ? 1 : 0; },   // 0x231 researched
  0x6E33A0: (l, t, a) => { calls.push(['avail', l.v, t, a]); return 4; },
  0x62DA00: (b, t) => { calls.push(['can_queue', b.v, t]); return b.v === 0x6000 ? 1 : 0; },
  0x630450: (b, a, c) => { calls.push(['gatherers', b.v, a, c]); return 5; },
  0x472BC0: (t) => { calls.push(['is_city', t.v]); return 1; },
  0x6E0D30: (l) => { calls.push(['at_city_limit', l.v]); return atLimit; },
  0x664090: (t, r, who, a, b, c, d, e) => {
    calls.push(['cost', t.v, r, who, a, b, c, d, e]); return r === 0 ? 135 : 0; },
};
let atLimit = 1;
function NativeFunction(addr, ret, args, conv) {
  const f = fns[addr.v];
  if (!f) throw new Error('no function at ' + addr);
  return (...a) => f(...a);
}
let allocs = 0x90000;
const Memory = {alloc(n) { const p = allocs; allocs += n + 0x10; for (let i = 0; i < n; i++) mem[p + i] = 0xCC; return mk(p); }};
const keep = [];
/*BLOCK*/
// leader 0's objects at 0x3000, unit_mark 10
put32(0xC0AB84, 0x3000); put32(0xC0ACCC, 10);
for (let i = 0; i < 2100 * 4; i++) mem[0x3000 + i] = 0;
const objs = {1: 0x5100, 2: 0x5200, 3: 0x5300, 4: 0x5400, 5: 0x5500, 6: 0x5600, 12: 0x5C00, 2000: 0x6000, 2001: 0x6100,
              2002: 0x6200};
for (const [id, p] of Object.entries(objs)) {
  put32(0x3000 + 4 * id, p);
  for (let i = 0; i < 0x100; i++) mem[p + i] = 0;
  put32(p, 0x50000); mem[p + 8] = 1; mem[p + 9] = 0; put16(p + 0x8E, 0x8000);       // alive, leader 0, a captain
}
mem[0x5600 + 9] = 1;                  // unit 6: another leader's object in this slot
mem[0x5400 + 8] = 0;                  // unit 4: dead
put16(0x5300 + 0x8E, 1);              // unit 3: a soldier; get_captain answers captain 1
put16(0x5500 + 0x8E, 1);              // unit 5: a soldier whose captain cannot be found (-1)
mem[0x6100 + 0x80] = 5;               // building 2001: room for 5 gatherers
for (let i = 0; i < 0x200; i++) mem[0x50000 + i] = 0;
put32(0x50000 + 0xE4, 0x610AB0); put32(0x50000 + 0x3C, 0x41C000);
put32(0xE85DDC, 0x7000); put32(0x7000 + 4 * 0x40, 0x7800); put32(0x7000 + 4 * 0x41, 0x7900);
put32(0x7000 + 4 * 0x230, 0x7800); put32(0x7000 + 4 * 0x231, 0x7800);      // two techs
for (let i = 0; i < 0x100; i++) mem[0x71000 + i] = 0;
put32(0x7800, 0x71000); put32(0x7900, 0x71000); put32(0x71000 + 0x84, 0x667570);
put32(0x71000 + 0x78, 0x664090);
// type 0x42: a city type (vtable +0x64 = BuildTypeData::is_city)
put32(0x7000 + 4 * 0x42, 0x7A00); put32(0x7A00, 0x72000);
for (let i = 0; i < 0x100; i++) mem[0x72000 + i] = 0;
put32(0x72000 + 0x64, 0x472BC0); put32(0x72000 + 0x84, 0x667570);
for (let i = 0; i < 0x80; i++) mem[0xE3A390 + i] = 0;
// leader 0's stock (+0x6EB8 -> words xor 0x8221): 120 food, 300 timber
put32(0xE3A390 + 0x6EB8, 0x8000);
for (let r = 0; r < 6; r++) put32(0x8000 + 4 * r, [120, 300, 0, 0, 0, 0][r] ^ 0x8221);
put16(0xE8FF98, 0);
const A = {who: 0, objects_va: 0xC0AB84, unit_mark_va: 0xC0ACCC, building_first: 2000, leaders_va: 0xE3A390,
           leader_bytes: 0x6EEC, types_ref: 0xE85DDC, size_va: 0xE8FF98, package_max: 0x200,
           command_manager: 0xE8FF60, check_accept: 0x940A70, group_vtable: 0xB47C34, group_bytes: 0x9D4,
           captain_fns: [0x610AB0], pay_fns: [0x667570], self_fns: [0x41C000], cost_fns: [0x664090],
           city_fns: [0x472BC0], city_exempt: 0x213, stock_off: 0x6EB8, stock_key: 0x8221,
           fn: {researching: 0x6DB510, has_tech: 0x6E0C80, type_avail: 0x6E33A0, can_queue: 0x62DA00,
                num_gatherers: 0x630450, at_city_limit: 0x6E0D30}};
const out = {};
out.move = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [1, 2, 4, 6, 12, 2], fn_va: 0x941720,
  args: [2016, 2400, 2, 0, 0, 1, -1, -1, 0], len: 0x16, budget: 40, checks: []}));
out.moveCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.soldier = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [3, 5, 1], fn_va: 0x941720,
  args: [1, 2, 2, 0, 0, 1, -1, -1, 0], len: 0x16, budget: 40, checks: []}));
out.soldierCalls = calls.splice(0);
accept = 0;
out.notAccepted = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [1], fn_va: 0x941720,
  args: [1, 2, 2, 0, 0, 1, -1, -1, 0], len: 0x16, budget: 40, checks: []}));
accept = 1; calls.splice(0);
size = 0x1F0; put16(0xE8FF98, size);
out.full = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [1], fn_va: 0x941720,
  args: [1, 2, 2, 0, 0, 1, -1, -1, 0], len: 0x16, budget: 40, checks: []}));
size = 0; put16(0xE8FF98, 0);
out.train = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2000, 2002], fn_va: 0x941BE0,
  args: [0x40, 2], len: 9, budget: 20, checks: [{check: 'pay', type: 0x40}, {check: 'can_queue', type: 0x40}]}));
out.trainCalls = calls.splice(0);
out.poor = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2000], fn_va: 0x941BE0,
  args: [0x41, 1], len: 9, budget: 20, checks: [{check: 'pay', type: 0x41}]}));
out.poorCalls = calls.splice(0);
// research: a tech the leader has is refused before anything else is asked (can_make would say queue_fail 1)
const researchChecks = (t) => [{check: 'researched', type: t}, {check: 'avail', type: t},
  {check: 'researching', type: t}, {check: 'pay', type: t}, {check: 'can_queue', type: t}];
out.researched = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2000], fn_va: 0x941BE0,
  args: [0x231, 1], len: 9, budget: 20, checks: researchChecks(0x231)}));
out.researchedCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.research = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2000], fn_va: 0x941BE0,
  args: [0x230, 1], len: 9, budget: 20, checks: researchChecks(0x230)}));
out.researchCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
const cityJob = {kind: 'building', group: true, ids: [2000], fn_va: 0x941BE0, args: [0x42, 1], len: 9, budget: 20,
  checks: [{check: 'city', type: 0x42}]};
out.city = orderRun(Object.assign({}, A, cityJob));
out.cityCalls = calls.splice(0);
out.cityExempt = orderRun(Object.assign({}, A, cityJob, {city_exempt: 0x42}));
atLimit = 0;
out.cityRoom = orderRun(Object.assign({}, A, cityJob));
out.notCity = orderRun(Object.assign({}, A, cityJob, {args: [0x40, 1], checks: [{check: 'city', type: 0x40}]}));
calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.cannot = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2002], fn_va: 0x941BE0,
  args: [0x40, 1], len: 9, budget: 20, checks: [{check: 'can_queue', type: 0x40}]}));
calls.splice(0);
// each building's reason: 2001 a construction site (vtable +0x4C = WallData::is_active, flags +8 bit 4 clear), 2002
// finished (bit 4 set) with queue_fail 2; the vtable is copied so the other objects keep theirs
for (let i = 0; i < 0x200; i++) mem[0x51000 + i] = mem[0x50000 + i];
put32(0x51000 + 0x4C, 0x472350);
put32(0x6100, 0x51000); put32(0x6200, 0x51000);
mem[0x6100 + 8] = 1; mem[0x6200 + 8] = 1 | 4;
put32(0xCAB3A4, 2);
out.why = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2001, 2002], fn_va: 0x941BE0,
  args: [0x40, 1], len: 9, budget: 20, checks: [{check: 'can_queue', type: 0x40}], active_fns: [0x472350],
  queue_fail_va: 0xCAB3A4}));
out.whyPoor = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2001], fn_va: 0x941BE0,
  args: [0x41, 1], len: 9, budget: 20, checks: [{check: 'pay', type: 0x41}, {check: 'can_queue', type: 0x41}],
  active_fns: [0x472350], queue_fail_va: 0xCAB3A4}));
// an undone build's cancel: only a building still unfinished
for (const [key, id] of [['cancelSite', 2001], ['cancelDone', 2002]]) {
  size = 0; put16(0xE8FF98, 0);
  out[key] = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [id], fn_va: 0x941A20, args: [0, 0], len: 9,
    budget: 20, checks: [{check: 'unfinished', id: id}], active_fns: [0x472350]}));
}
size = 0; put16(0xE8FF98, 0);
put32(0x6100, 0x50000); put32(0x6200, 0x50000);
calls.splice(0);
out.gatherFull = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [1], fn_va: 0x941A20,
  args: [2001, 2], len: 9, budget: 20, checks: [{check: 'full', target: 2001}]}));
out.gatherCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.unqueue = orderRun(Object.assign({}, A, {kind: 'building', group: false, ids: [], object: 2000, fn_va: 0x942C40,
  args: [1], len: 0xF, budget: 0x11, checks: []}));
out.unqueueCalls = calls.splice(0);
out.unqueueForeign = orderRun(Object.assign({}, A, {kind: 'building', group: false, ids: [], object: 2005,
  fn_va: 0x942C40, args: [1], len: 0xF, budget: 0x11, checks: []}));
size = 0; put16(0xE8FF98, 0);
const two = {kind: 'unit', group: true, ids: [1, 2], checks: []};
out.halt = orderRun(Object.assign({}, A, two, {fn_va: 0x9418D0, args: [], len: 1, budget: 12}));
out.guardSolo = orderRun(Object.assign({}, A, two, {fn_va: 0x941ED0, args: [1, 0, 2], len: 0xD, budget: 30}));
size = 0; put16(0xE8FF98, 0);
out.guardMp = orderRun(Object.assign({}, A, two, {mp: true, fn_va: 0x941ED0, args: [1, 0, 2], len: 0xD,
  budget: 30}));
out.patrolRepeat = orderRun(Object.assign({}, A, two, {fn_va: 0x941800, args: [1, 2, 2], len: 0xA, budget: 20}));
calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.attack = orderRun(Object.assign({}, A, two, {fn_va: 0x9415E0, args: JSON.parse(process.argv[2]), len: 0x11,
  budget: 40}));
out.attackCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
// a Market trade (order use): the command's first argument is your LeaderData, no group (docs/research/buttons.md)
out.sell = orderRun(Object.assign({}, A, {kind: 'leader', group: false, ids: [], object: null, fn_va: 0x942A80,
  args: [1, 0], len: 0xD, budget: 0xF, checks: []}));
out.sellCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
// a cast: GroupOut::validate_spell on our group first (as Options::target_spell), 0 = valid
const castJob = {kind: 'unit', group: true, ids: [1], fn_va: 0x941B80, validate_va: 0x7095E0, len: 0x15, budget: 40,
  checks: []};
out.cast = orderRun(Object.assign({}, A, castJob, {args: [0x281, -1, -1, 0, 0]}));
out.badCast = orderRun(Object.assign({}, A, castJob, {args: [0x282, 5, 1, 0, 0]}));
out.castCalls = calls.splice(0);
// nothing outside our own group buffer and the stubs' package size was written
out.strayWrites = writes.filter((a) => !(a >= 0x90000 && a < 0xA0000) && !(a >= 0xE8FF98 && a < 0xE8FF9A)).length;
console.log(JSON.stringify(out));
'''
