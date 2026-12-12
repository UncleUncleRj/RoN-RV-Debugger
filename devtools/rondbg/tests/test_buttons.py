"""Buttons by name (docs/buttons.md, part A): `options` lists an object's buttons as the game makes them
(SelectGroup::make_options on a group of your objects, docs/research/buttons.md); buttons.py names, matches and words
them."""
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
import buttons  # noqa: E402
import mcp_tools  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import FILTER_BUILT, mode_rule  # noqa: E402
from test_can import Case, FakeGame, ME, NAMES  # noqa: E402
from game import AGENT_SRC  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]

OPT = {0: 'OPTION_BUILD', 4: 'OPTION_SPELL', 9: 'OPTION_MOVE_TO', 15: 'OPTION_DISBAND', 47: 'OPTION_TRAIN',
       48: 'OPTION_RESEARCH', 50: 'OPTION_UPGRADE', 56: 'OPTION_CITY_ALL_GATHER', 57: 'OPTION_BUY',
       60: 'OPTION_SELL', 193: 'OPTION_ASSIMILATE'}
NAMES2 = NAMES | {0x42: 'Phalanx', 0x1A1: 'Farm', 0x281: 'Forced March', 0x134: 'Fighter Bomber'}


def tn(t):
    return NAMES2.get(t)


def E(code, t=-1, disabled=0, **kw):
    return dict({'code': code, 'type': t, 'disabled': disabled, 'gx': 0, 'gy': 0}, **kw)


def ok_check(**kw):
    return dict({'avail': 4, 'researching': False, 'pay': True, 'can_queue': True, 'queue_fail': 0,
                 'cost': [60, 40, 0, 0, 0, 0]}, **kw)


class LabelTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(buttons.label(50, OPT), 'upgrade')
        self.assertEqual(buttons.label(47, OPT), 'train')
        self.assertEqual(buttons.label(56, OPT), 'send idle Citizens to work')
        self.assertEqual(buttons.label(193, OPT), 'assimilate')
        self.assertEqual(buttons.label(999, OPT), 'option 999')

    def test_ability_labels_by_kind(self):
        self.assertEqual(buttons.label(4, OPT, E(4, 0x281, craft=True)), 'ability')
        self.assertEqual(buttons.label(4, OPT, E(4, 0x134, craft=False, domain=2)), 'build aircraft')
        self.assertEqual(buttons.label(4, OPT, E(4, 0x42, craft=False, domain=0)), 'morph into')


class NameTest(unittest.TestCase):
    def test_names_carry_the_type(self):
        named = buttons.name_entries([E(50, 0x42), E(60, 1), E(57, 0), E(56), E(4, 0x281, craft=True)], OPT, tn)
        self.assertEqual([e['name'] for e in named],
                         ['upgrade to Phalanx', 'sell timber', 'buy food', 'send idle Citizens to work',
                          'ability Forced March'])

    def test_a_research_button_for_a_unit_type_is_an_upgrade(self):
        # seen live: a Barracks' line upgrades are OPTION_RESEARCH with the next unit as the type ("Pikemen")
        named = buttons.name_entries([E(48, 0x42), E(50, 0x42), E(48, 0x231)], OPT, tn)
        self.assertEqual([e['name'] for e in named], ['upgrade to Phalanx', 'upgrade to Phalanx 2', 'research Writing'])
        e, _ = buttons.match('upgrade phalanx', named[:1])
        self.assertIsNotNone(e)

    def test_clashes_are_numbered(self):
        named = buttons.name_entries([E(60, 1), E(60, 1)], OPT, tn)
        self.assertEqual([e['name'] for e in named], ['sell timber', 'sell timber 2'])

    def test_unknown_type_falls_back_to_its_number(self):
        named = buttons.name_entries([E(47, 0x199)], OPT, tn)
        self.assertEqual(named[0]['name'], 'train type 409')


class MatchTest(unittest.TestCase):
    def setUp(self):
        self.named = buttons.name_entries([E(50, 0x42), E(47, 0x40), E(60, 1), E(60, 0), E(57, 0)], OPT, tn)

    def test_exact_and_case_and_spacing(self):
        e, cands = buttons.match('  Upgrade   PHALANX ', self.named)
        self.assertEqual((e['code'], e['type']), (50, 0x42))

    def test_word_prefixes(self):
        e, _ = buttons.match('upg pha', self.named)
        self.assertEqual(e['type'], 0x42)

    def test_ambiguous_names_the_candidates(self):
        e, cands = buttons.match('sell', self.named)
        self.assertIsNone(e)
        self.assertEqual(sorted(cands), ['sell food', 'sell timber'])

    def test_none_names_the_closest(self):
        e, cands = buttons.match('upgrade Hoplite', self.named)
        self.assertIsNone(e)
        self.assertIn('upgrade to Phalanx', cands)


class LineTest(unittest.TestCase):
    def one(self, e):
        return buttons.line(buttons.name_entries([e], OPT, tn)[0])

    def test_queue_yes_with_cost(self):
        self.assertEqual(self.one(E(50, 0x42, check=ok_check())), 'upgrade to Phalanx: yes, 60f 40t')

    def test_queue_why_not(self):
        self.assertEqual(self.one(E(50, 0x42, check=ok_check(pay=False, can_queue=False, queue_fail=5))),
                         'upgrade to Phalanx: no, too few resources (60f 40t)')
        self.assertEqual(self.one(E(48, 0x231, check=ok_check(avail=2))),
                         'research Writing: no, not available to you yet')

    def test_a_construction_site_queues_nothing(self):
        # BuildData::can_make says no first for a building that is not active (still being built)
        self.assertEqual(self.one(E(50, 0x42, check=ok_check(active=False, can_queue=False, queue_fail=1))),
                         'upgrade to Phalanx: no, the building is still being built')

    def test_an_upgrade_to_research_is_available(self):
        # type_avail 2 (AVAIL_TO_RESEARCH) is what the panel enables an upgrade on (BuildOut::make_options: can_make
        # == 2); 4 would mean the unit is already yours
        self.assertEqual(self.one(E(48, 0x42, check=ok_check(avail=2))), 'upgrade to Phalanx: yes, 60f 40t')
        self.assertEqual(self.one(E(48, 0x42, check=ok_check(avail=1))),
                         'upgrade to Phalanx: no, not available to you yet')

    def test_a_dimmed_queue_button_is_not_called_yes(self):
        self.assertEqual(self.one(E(48, 0x42, disabled=1, check=ok_check(avail=2))),
                         'upgrade to Phalanx: no, dimmed in the panel')

    def test_dimmed_without_a_reason(self):
        self.assertEqual(self.one(E(193, disabled=1)), 'assimilate: no, dimmed in the panel; not by wire yet')

    def test_verb_buttons_point_to_the_verb(self):
        self.assertEqual(self.one(E(9)), 'move to: use order move')

    def test_market_lines(self):
        self.assertEqual(self.one(E(60, 1, price=87)), 'sell timber: yes, 100 timber for 87 wealth')
        self.assertEqual(self.one(E(57, 0, disabled=1, price=120)),
                         'buy food: no, too little wealth (100 food costs 120 wealth)')
        self.assertEqual(self.one(E(60, 1, disabled=1, price=87)), 'sell timber: no, fewer than 100 timber')

    def test_ability_lines(self):
        self.assertEqual(self.one(E(4, 0x281, craft=True, caster=12, valid=12, target=0)),
                         'ability Forced March: yes, cast at once')
        self.assertEqual(self.one(E(4, 0x281, craft=True, caster=12, valid=-1, target=8)),
                         'ability Forced March: no, cannot be cast now (craft points or conditions); aims at a tile')
        self.assertEqual(self.one(E(4, 0x281, craft=True, caster=-1, valid=-1, target=2)),
                         'ability Forced March: no, none of these units casts it; aims at a unit')

    def test_carrier_entry_never_needs_a_caster(self):
        # a code-4 entry whose type is not a craft (Atlas abilities.html#not-crafts): no caster fields, no crash
        self.assertEqual(self.one(E(4, 0x134, craft=False, domain=2)), 'build aircraft Fighter Bomber: '
                                                                       'not by wire yet')

    def test_build_menu_openers_point_to_the_page(self):
        named = buttons.name_entries([E(0), E(1), E(2)], OPT, tn)
        self.assertEqual([e['name'] for e in named], ['build menu', 'military build menu', 'wonder build menu'])
        self.assertEqual(buttons.line(named[1]), 'military build menu: see options ID --page military')

    def test_page_navigation_is_left_out(self):
        names = OPT | {65: 'OPTION_NEXT', 66: 'OPTION_BACK', 68: 'OPTION_CANCEL'}
        named = buttons.name_entries([E(47, 0x40), E(65), E(66), E(68)], names, tn)
        self.assertEqual([e['name'] for e in named], ['train Hoplite'])

    def test_endless_line(self):
        self.assertEqual(buttons.endless_line(True), 'endless queue: on (order use ID endless --off stops it)')
        self.assertEqual(buttons.endless_line(False), 'endless queue: off (order use ID endless --on starts it)')


def job_reply(kind, args):
    if kind != 'options':
        return {'objects': [], 'tiles': []}
    groups = []
    for grp in args['groups']:
        if grp['ids'] == [2001]:
            groups.append({'ids': [2001], 'dropped': [], 'endless': False, 'queue_max': 5, 'entries': [
                E(47, 0x40, check=ok_check()), E(50, 0x42, check=ok_check(pay=False, can_queue=False,
                                                                               queue_fail=5))]})
        elif grp['ids'] == [1]:
            groups.append({'ids': [1], 'dropped': [], 'entries': [E(9), E(4, 0x281, craft=True, caster=1, valid=1,
                                                                        target=0)]})
        else:
            groups.append({'ids': grp['ids'], 'dropped': [[i, 'gone'] for i in grp['ids']], 'entries': []})
    return {'groups': groups, 'restored': True}


class OptionsOpTest(Case):
    def game(self):
        g = FakeGame()
        g.job = lambda kind, args, ms: (g.jobs.append((kind, args)), job_reply(kind, args))[1]
        return g

    def setUp(self):
        for p in (mock.patch('daemon.Daemon.option_names', lambda self: OPT),
                  mock.patch('daemon.Daemon._button_name', lambda self, g, t: tn(t))):
            p.start()
            self.addCleanup(p.stop)

    def test_options_for_a_building(self):
        g = self.game()
        d = self.make(g)
        rep = d.handle({'op': 'options', 'args': {'ids': '2001'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        kind, args = g.jobs[-1]
        self.assertEqual(kind, 'options')
        self.assertEqual((args['who'], args['mode'], args['mode_data']), (ME - 1, 0, 0))
        self.assertEqual(args['groups'], [{'ids': [2001], 'buildings': True}])
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('Barracks #2001', text)
        self.assertIn('train Hoplite: yes, 60f 40t', text)
        self.assertIn('upgrade to Phalanx: no, too few resources', text)
        self.assertIn('endless queue: off', text)
        self.assertIn('press one with: order use 2001 "<name>"', text)

    def test_several_buildings_are_asked_one_by_one(self):
        g = self.game()
        d = self.make(g)
        d.handle({'op': 'options', 'args': {'ids': '2001 2002'}})
        self.assertEqual(g.jobs[-1][1]['groups'], [{'ids': [2001], 'buildings': True},
                                                    {'ids': [2002], 'buildings': True}])

    def test_units_are_one_group(self):
        g = self.game()
        d = self.make(g)
        rep = d.handle({'op': 'options', 'args': {'ids': '1'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(g.jobs[-1][1]['groups'], [{'ids': [1], 'buildings': False}])
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('ability Forced March: yes, cast at once', text)
        self.assertIn('move to: use order move', text)

    def test_build_page_for_citizens(self):
        g = self.game()
        d = self.make(g)
        d.handle({'op': 'options', 'args': {'ids': '1', 'page': 'military'}})
        self.assertEqual((g.jobs[-1][1]['mode'], g.jobs[-1][1]['mode_data']), (1, 1))

    def test_mixed_and_foreign_ids_are_refused(self):
        d = self.make(self.game())
        rep = d.handle({'op': 'options', 'args': {'ids': '1 2001'}})
        self.assertFalse(rep['ok'])
        self.assertIn('units or buildings, not both', rep['error'])
        rep = d.handle({'op': 'options', 'args': {'ids': '2:2000'}})
        self.assertFalse(rep['ok'])
        self.assertIn('nothing there that you can see', rep['error'])

    def test_a_restore_failure_is_reported(self):
        g = self.game()
        g.job = lambda kind, args, ms: dict(job_reply(kind, args), restored=False)
        d = self.make(g)
        rep = d.handle({'op': 'options', 'args': {'ids': '2001'}})
        self.assertIn('WARNING', '\n'.join(rep['data']['lines']))

    def test_wiring(self):
        self.assertIn('options', [t['name'] for t in mcp_tools.TOOLS])
        self.assertIn('options', FILTER_BUILT)
        for play in ('wire', 'lmh'):
            for sight in ('insight', 'engine'):
                self.assertEqual(mode_rule('options', {}, play, sight), mode_rule('can', {}, play, sight))
        ns = build_parser().parse_args(['options', '--ids', '2001', '--page', 'build'])
        self.assertEqual(to_request(ns)[:2], ('options', {'ids': '2001', 'page': 'build'}))


# -- the agent's options job under node (hooks/orders.js and buttons.js, the Orders block) ---------------------------

BLOCK_BEGIN = '// ---- Orders'
BLOCK_END = '// ---- end of Orders'

HARNESS = r"""
function va(x) { return mk(x); }
function toVa(p) { return p.v >= 0x400000 && p.v < 0x1000000 ? p.v : null; }
function frame() { return 5; }
const mem = {};
function rdN(v, n) { let x = 0; for (let i = n - 1; i >= 0; i--) { if (!((v + i) in mem)) throw new Error('access violation 0x' + (v + i).toString(16)); x = x * 256 + mem[v + i]; } return x; }
function wrN(v, n, x) { for (let i = 0; i < n; i++) mem[v + i] = Number((BigInt.asUintN(32, BigInt(x)) >> BigInt(8 * i)) & 0xFFn); }
function mk(v) {
  return {
    v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, toString() { return '0x' + v.toString(16); },
    readPointer() { return mk(rdN(v, 4)); }, readU8() { return rdN(v, 1); }, readU16() { return rdN(v, 2); },
    readS8() { const x = rdN(v, 1); return x >= 0x80 ? x - 0x100 : x; },
    readS16() { const x = rdN(v, 2); return x >= 0x8000 ? x - 0x10000 : x; },
    readS32() { const x = rdN(v, 4); return x >= 0x80000000 ? x - 0x100000000 : x; },
    writeS32(x) { wrN(v, 4, x); }, writeU8(x) { wrN(v, 1, x); }, writeS16(x) { wrN(v, 2, x); },
    writePointer(p) { wrN(v, 4, p.v); },
    readByteArray(n) { const b = new Uint8Array(n); for (let i = 0; i < n; i++) b[i] = rdN(v + i, 1); return b.buffer; },
    writeByteArray(buf) { const b = new Uint8Array(buf); for (let i = 0; i < b.length; i++) mem[v + i] = b[i]; },
  };
}
function put32(a, x) { wrN(a, 4, x); }
function zero(a, n) { for (let i = 0; i < n; i++) mem[a + i] = 0; }
const calls = [];
const LIST = 0x40000, SEL = 0x20000, OPTS = 0x30000;
let seen = null;
function addOpt(i, code, type, dis) { const o = LIST + i * 0x14; put32(o, code); put32(o + 4, type); put32(o + 8, 0); put32(o + 0xC, dis); mem[o + 0x10] = i; mem[o + 0x11] = 0; }
const fns = {
  0x716320: (sel) => {       // SelectGroup::make_options: what the panel would get for this group
    seen = {num: sel.add(0xC).readS32(), buildings: sel.add(0x49).readU8(), who: sel.add(0x4A).readU8(),
      id0: sel.add(0x8CC).readS16(), mode: rdN(OPTS + 0x74, 4), data: rdN(OPTS + 0x78, 4), rebuild: rdN(OPTS + 0x90, 4),
      spot: rdN(OPTS + 0x24, 4)};
    if (globalThis.THROW) throw new Error('boom');
    if (seen.buildings) { addOpt(0, 47, 0x40, 0); addOpt(1, 50, 0x42, 0); addOpt(2, 60, 1, 0); addOpt(3, 57, 0, 1); put32(OPTS + 0x20, 4); }
    else { addOpt(0, 9, -1, 0); addOpt(1, 4, 0x281, 0); addOpt(2, 4, 0x134, 0); put32(OPTS + 0x20, 3); }
  },
  0x70CA10: (sel, t) => { calls.push(['caster', t]); return sel.add(0x8CC).readS16(); },
  0x70C770: (sel, t) => { calls.push(['valid', t]); return -1; },
  0x6DC2A0: (l, good, pb, ps) => { calls.push(['prices', good]); pb.writeS32(120); ps.writeS32(87); },
  0x6E33A0: (l, t, f) => 4,
  0x6DB510: (l, t, a, c, d) => 0,
  0x667570: (tp, who, a, c, d) => 1,
  0x62DA00: (b, t) => { put32(0xCAB3A4, 0); return 1; },
  0x664090: (tp, r, who, a, c, d, e, f) => r === 0 ? 60 : 0,
};
function NativeFunction(addr, ret, args, conv) {
  const f = fns[addr.v];
  if (!f) throw new Error('no function at ' + addr);
  return (...a) => f(...a);
}
const Memory = {alloc(n) { const p = mk(0x90000); zero(0x90000, n); return p; }};
const keep = [];
/*BLOCK*/
// the person's state: console play 0, a selection of their own (3 units), the panel in the build menu (mode 1)
put32(0xC06210, 0x10000); zero(0x10000, 0x300); put32(0x10000 + 0x2A0, 0);
put32(0xC06204, OPTS); put32(0xE8D444, SEL); for (let i = 0; i < 0x9F0; i++) mem[SEL + i] = (i * 7) & 0xFF;
for (let i = 0; i < 0xE8; i++) mem[OPTS + i] = (i * 3) & 0xFF; put32(OPTS + 0x10, LIST);
for (let i = 0; i < 0x7D0; i++) mem[LIST + i] = (i * 5) & 0xFF;
put32(OPTS + 0x74, 1); put32(OPTS + 0x24, 1);
const before = [Array.from(new Uint8Array(mk(SEL).readByteArray(0x9F0))), Array.from(new Uint8Array(mk(OPTS).readByteArray(0xE8))),
  Array.from(new Uint8Array(mk(LIST).readByteArray(0x7D0)))];
// objects: building 2001 (leader 0) with a queue, unit 1
put32(0xC0AB84, 0x3000); zero(0x3000, 2100 * 4); put32(0xC0ACCC, 10);
put32(0x3000 + 4 * 2001, 0x6000); zero(0x6000, 0x100); put32(0x6000, 0x50000); mem[0x6008] = 1; mem[0x6009] = 0;
mem[0x6000 + 0x82] = 1; put32(0x6000 + 0x88, 5); mem[0x6060] = 0x40;
put32(0x3000 + 4 * 1, 0x6200); zero(0x6200, 0x100); put32(0x6200, 0x51000); mem[0x6208] = 1; mem[0x6209] = 0;
mem[0x6200 + 0x8E] = 0xFF; mem[0x6200 + 0x8F] = 0xFF;    // o_up < 0: a captain of its own
zero(0x50000, 0x200); put32(0x50000 + 0x3C, 0x41C000); zero(0x51000, 0x200);
put32(0xE85DDC, 0x7000); zero(0x7000, 0x1000);
for (const [t, tp] of [[0x40, 0x8800], [0x42, 0x8900], [0x134, 0x8A00]]) { put32(0x7000 + 4 * t, tp); zero(tp, 0x300); put32(tp, 0x71000); }
mem[0x8A00 + 0x218] = 2;
zero(0x71000, 0x100); put32(0x71000 + 0x84, 0x667570); put32(0x71000 + 0x78, 0x664090);
put32(0xC0AB10, 0x9000); zero(0x9000, 0x1000); put32(0x9000 + 4 * 0x281, 0x9800); zero(0x9800, 0x200); put32(0x9800 + 0x1C8, 0x8 | 0x1);
put32(0xCAB3A4, 0);
const A = {who: 0, mode: 0, mode_data: 0, console_ref: 0xC06210, sel_ref: 0xE8D444, sel_bytes: 0x9F0,
  options_ref: 0xC06204, options_bytes: 0xE8, option_bytes: 0x14, option_room: 100, make_fn: 0x716320,
  objects_va: 0xC0AB84, unit_mark_va: 0xC0ACCC, building_first: 2000, captain_fns: [], leaders_va: 0xE3A390,
  leader_bytes: 0x6EEC, types_ref: 0xE85DDC, queue_fail_va: 0xCAB3A4, pay_fns: [0x667570], self_fns: [0x41C000],
  cost_fns: [0x664090], tech_first: 0x21F, queue_codes: [47, 48, 50, 162, 166], spell_code: 4,
  market_codes: [57, 58, 59, 60, 61, 62], buy_last: 59, craft_first: 0x275, craft_last: 0x2AB, spelltypes_ref: 0xC0AB10,
  fn: {researching: 0x6DB510, type_avail: 0x6E33A0, can_queue: 0x62DA00, spellcaster: 0x70CA10,
    valid_spellcaster: 0x70C770, market_prices: 0x6DC2A0}};
const r1 = optionsQuery(Object.assign({}, A, {groups: [{ids: [2001], buildings: true}]}));
const seen1 = seen;
const r2 = optionsQuery(Object.assign({}, A, {groups: [{ids: [1], buildings: false}], mode: 1, mode_data: 2}));
const seen2 = seen;
globalThis.THROW = true;
let threw = false;
try { optionsQuery(Object.assign({}, A, {groups: [{ids: [2001], buildings: true}]})); } catch (e) { threw = true; }
const after = [Array.from(new Uint8Array(mk(SEL).readByteArray(0x9F0))), Array.from(new Uint8Array(mk(OPTS).readByteArray(0xE8))),
  Array.from(new Uint8Array(mk(LIST).readByteArray(0x7D0)))];
console.log(JSON.stringify({r1: r1, r2: r2, seen1: seen1, seen2: seen2, calls: calls, threw: threw,
  same: before.map((b, i) => JSON.stringify(b) === JSON.stringify(after[i]))}));
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentOptionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        src = AGENT_SRC
        begin, end = src.index(BLOCK_BEGIN), src.index(BLOCK_END)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'options_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        if out.returncode != 0:
            raise AssertionError(out.stderr)
        cls.r = json.loads(out.stdout)

    def test_the_game_sees_our_group_on_the_page_asked(self):
        s1, s2 = self.r['seen1'], self.r['seen2']
        self.assertEqual((s1['num'], s1['buildings'], s1['who'], s1['id0']), (1, 1, 0, 2001))
        self.assertEqual((s1['mode'], s1['data'], s1['rebuild'], s1['spot']), (0, 0, 1, 0))
        self.assertEqual((s2['num'], s2['buildings'], s2['id0'], s2['mode'], s2['data']), (1, 0, 1, 1, 2))

    def test_the_persons_selection_and_panel_come_back_byte_for_byte(self):
        self.assertEqual(self.r['same'], [True, True, True])
        self.assertTrue(self.r['r1']['restored'])
        self.assertTrue(self.r['threw'])                     # a failing fill still restores (finally)

    def test_building_entries_with_checks_prices_and_endless(self):
        g = self.r['r1']['groups'][0]
        self.assertEqual((g['ids'], g['queued'], g['queue_max'], g['endless']), ([2001], 1, 5, True))
        codes = [(e['code'], e['type']) for e in g['entries']]
        self.assertEqual(codes, [(47, 0x40), (50, 0x42), (60, 1), (57, 0)])
        up = g['entries'][1]
        self.assertEqual((up['check']['avail'], up['check']['pay'], up['check']['can_queue'], up['check']['cost'][0]),
                         (4, True, True, 60))
        self.assertEqual((g['entries'][2]['price'], g['entries'][3]['price'], g['entries'][3]['disabled']),
                         (87, 120, 1))

    def test_unit_entries_and_the_carrier_guard(self):
        es = self.r['r2']['groups'][0]['entries']
        craft, carrier = es[1], es[2]
        self.assertEqual((craft['craft'], craft['caster'], craft['valid'], craft['target']), (True, 1, -1, 8))
        self.assertEqual((carrier['craft'], carrier['domain']), (False, 2))
        self.assertNotIn(['caster', 0x134], self.r['calls'])  # a non-craft code-4 type never reaches get_spellcaster


if __name__ == '__main__':
    unittest.main()
