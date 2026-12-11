"""Battle diplomacy and the leader commands by Wire (diplomacy.py, PlayOps.op_diplomacy and order signal / rename, the
agent's 'diplo' job, the diplo and stance events; docs/research/wire-diplomacy.md). Each verb is the game's own player
command, refused in one line before anything is sent when the player could not do it; the read shows what the
player's Diplomacy panel shows, and with Matrix Vision off nothing about a pair the player is not in."""
import json
import shutil
import struct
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
import mcp_tools  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import FILTER_BUILT, mode_rule, you_refusal  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]


def snap(me=0, n=4, stances=None, met=None, flags=0, player_flags=1, stock=(500, 500, 500, 500, 500, 500),
         scenario=False, war_blocked=None, frame=10000, delay=2700):
    """A snapshot as diplomacy.snapshot reads it: n valid, active leaders; stances {(a, b): 0|1|2} both ways (default
    war between everyone, as a match starts); met: the leaders you have met (default all)."""
    leaders = []
    for i in range(8):
        leaders.append({'flags': 3 if i < n else 0, 'chat': [0] * 8, 'diplos': [0] * 8, 'treaties': [0] * 8,
                        'broke': [0] * 8, 'demanded': [0] * 8, 'defeat': 0,
                        'dip': [{'agree': 0, 'treaty': -1, 'offers': [0] * 6, 'attacks': [0] * 8} for _ in range(8)]})
    for (a, b), v in (stances or {}).items():
        leaders[a]['diplos'][b] = v
        leaders[b]['diplos'][a] = v
    for x in (range(n) if met is None else met):
        leaders[me]['treaties'][x] = 1
    return {'me': me, 'slot': me, 'leaders': leaders, 'stock': list(stock) if stock else None, 'flags': flags,
            'scenario': scenario, 'frame': frame, 'player_flags': player_flags, 'delay': delay,
            'war_blocked': list(war_blocked or [0] * 8)}


def offer(s, a, b, good, n):
    """action_offer's mirrored add: + in a's record, - in b's."""
    s['leaders'][a]['dip'][b]['offers'][good] += n
    s['leaders'][b]['dip'][a]['offers'][good] -= n


def refused(test, verb, s, **args):
    with test.assertRaises(ValueError) as cm:
        D.plan(verb, s, args)
    return str(cm.exception)


class PlanTest(unittest.TestCase):
    def test_war(self):
        s = snap(stances={(0, 1): 1})
        p = D.plan('war', s, {'player': 2})
        self.assertEqual(p['whom'], 1)
        self.assertEqual([(c['name'], c['fn'], c['code'], c['len'], c['args']) for c in p['calls']],
                         [('declare', 0x00942200, 0x26, 0xD, [1, 0])])
        self.assertEqual([c['check'] for c in p['checks']], ['teams', 'afford', 'war_allowed'])
        self.assertEqual(p['checks'][1], {'check': 'afford', 'whom': 1, 'cancel': 0})

    def test_war_refusals(self):
        self.assertIn('already at war', refused(self, 'war', snap(), player=2))
        ally = snap(stances={(0, 1): 2})
        self.assertIn('cancel-alliance 2', refused(self, 'war', ally, player=2))
        s = snap(stances={(0, 1): 1}, frame=1000, delay=2700)
        s['leaders'][1]['broke'][0] = 900
        self.assertIn('too soon after the alliance was broken', refused(self, 'war', s, player=2))
        s['frame'] = 900 + 2700
        D.plan('war', s, {'player': 2})                               # the delay has passed
        blocked = snap(stances={(0, 1): 1}, scenario=True, war_blocked=[0, 1, 0, 0, 0, 0, 0, 0])
        self.assertIn('scenario', refused(self, 'war', blocked, player=2))
        blocked['scenario'] = False                                    # war_blocked is read only in a scenario
        D.plan('war', blocked, {'player': 2})

    def test_cancel_alliance(self):
        p = D.plan('cancel-alliance', snap(stances={(0, 2): 2}), {'player': 3})
        self.assertEqual(p['calls'][0]['args'], [2, 1])
        self.assertEqual([c['check'] for c in p['checks']], ['teams', 'afford'])
        self.assertTrue(p['allied'])
        self.assertIn('not your ally', refused(self, 'cancel-alliance', snap(stances={(0, 2): 1}), player=3))

    def test_every_verb_gate(self):
        self.assertIn('is you', refused(self, 'war', snap(), player=1))
        self.assertIn('no player 7', refused(self, 'war', snap(), player=7))
        self.assertIn('not met', refused(self, 'war', snap(met=[0, 1]), player=3))
        s = snap()
        s['leaders'][2]['flags'] = 1                                   # valid, no longer active
        self.assertIn('out of the match', refused(self, 'war', s, player=3))
        self.assertIn('decided', refused(self, 'war', snap(flags=0x40), player=2))
        self.assertIn('your player is out', refused(self, 'war', snap(player_flags=0x41), player=2))
        self.assertIn('your player is out', refused(self, 'war', snap(player_flags=0x101), player=2))
        self.assertIn('name the player', refused(self, 'war', snap()))
        self.assertIn('diplomacy verb', refused(self, 'bribe', snap(), player=2))
        s = snap()
        s['leaders'][0]['treaties'][1] = 5                             # met, but greyed out (& 4)
        self.assertIn('not met', refused(self, 'war', s, player=2))

    def test_propose_order_and_checks(self):
        s = snap(stances={(0, 1): 1})
        p = D.plan('propose', s, {'player': 2, 'alliance': True, 'give': 'food=100 timber:50', 'ask': '200 wealth',
                                  'attack': '3'})
        self.assertEqual([(c['name'], c['args']) for c in p['calls']],
                         [('treaty', [1, 2]), ('tribute', [1, 0, 100]), ('tribute', [1, 1, 50]),
                          ('demand_tribute', [1, 2, 200]), ('propose_attack', [1, 2, 1]), ('accept', [1])])
        self.assertEqual(p['checks'], [{'check': 'teams', 'whom': 1, 'ally_ok': False}])
        # gifts and demands alone may go to an ally even when teams are locked (the window's rule)
        g = D.plan('propose', snap(stances={(0, 1): 2}), {'player': 2, 'give': 'f=10'})
        self.assertEqual(g['checks'][0]['ally_ok'], True)
        self.assertEqual([c['name'] for c in g['calls']], ['tribute', 'accept'])
        self.assertLessEqual(sum(c['len'] + 2 for c in p['calls']), 0x200)
        peace = D.plan('propose', snap(), {'player': 2, 'peace': True})
        self.assertEqual(peace['calls'][0]['args'], [1, 1])

    def test_propose_refusals(self):
        self.assertIn('give terms', refused(self, 'propose', snap(), player=2))
        self.assertIn('not at war', refused(self, 'propose', snap(stances={(0, 1): 1}), player=2, peace=True))
        self.assertIn('ally already', refused(self, 'propose', snap(stances={(0, 1): 2}), player=2, alliance=True))
        self.assertIn('not both', refused(self, 'propose', snap(), player=2, peace=True, alliance=True))
        self.assertIn('knowledge', refused(self, 'propose', snap(), player=2, give='knowledge=10'))
        self.assertIn('you have 500 food', refused(self, 'propose', snap(), player=2, give='food=600'))
        self.assertIn('no resource', refused(self, 'propose', snap(), player=2, give='gold=5'))
        self.assertIn('at least 1', refused(self, 'propose', snap(), player=2, ask='food=0'))
        self.assertIn('both given and asked', refused(self, 'propose', snap(), player=2, give='food=5', ask='food=5'))
        self.assertIn('third player', refused(self, 'propose', snap(), player=2, attack='2'))
        self.assertIn('third player', refused(self, 'propose', snap(), player=2, attack='1'))
        allies = snap(stances={(0, 2): 2})
        self.assertIn('current allies', refused(self, 'propose', allies, player=2, attack='3'))
        # their alliance with the target is not yours to know with Matrix Vision off: the game would cancel the deal
        theirs = snap(stances={(1, 2): 2})
        D.plan('propose', theirs, {'player': 2, 'attack': '3'}, insight=True)
        with self.assertRaises(ValueError):
            D.plan('propose', theirs, {'player': 2, 'attack': '3'}, insight=False)
        pending = snap()
        offer(pending, 1, 0, 0, 100)
        self.assertIn('on the table', refused(self, 'propose', pending, player=2, peace=True))

    def test_answers(self):
        s = snap(stances={(0, 1): 1})
        self.assertIn('proposed nothing', refused(self, 'accept', s, player=2))
        self.assertIn('proposed nothing', refused(self, 'reject', s, player=2))
        self.assertIn('nothing is on the table', refused(self, 'withdraw', s, player=2))
        s['leaders'][1]['dip'][0]['treaty'] = s['leaders'][0]['dip'][1]['treaty'] = 2
        s['leaders'][1]['dip'][0]['agree'] = 1
        self.assertEqual(D.plan('accept', s, {'player': 2})['calls'][0]['fn'], 0x00942500)   # CommandManager's
        self.assertEqual(D.plan('reject', s, {'player': 2})['calls'][0]['fn'], 0x00942600)
        self.assertEqual(D.plan('withdraw', s, {'player': 2})['calls'][0]['name'], 'clear_all')
        s['leaders'][0]['dip'][1]['agree'] = 1
        self.assertIn('agreed already', refused(self, 'accept', s, player=2))
        mine = snap()
        mine['leaders'][0]['dip'][1]['agree'] = 1
        self.assertIn('your own offer', refused(self, 'reject', mine, player=2))
        demand = snap(stock=(50, 0, 0, 0, 0, 0))
        offer(demand, 0, 1, 0, 100)                                    # they ask 100 food of you
        demand['leaders'][1]['dip'][0]['agree'] = 1
        self.assertIn('you have 50', refused(self, 'accept', demand, player=2))

    def test_parse_goods(self):
        self.assertEqual(D.parse_goods('food=100 t:5 20wealth 7 oil', 'propose', 'give'), {0: 100, 1: 5, 2: 20, 5: 7})
        self.assertEqual(D.parse_goods({'metal': 3}, 'propose', 'give'), {4: 3})
        self.assertEqual(D.parse_goods('food=1, food=2', 'propose', 'give'), {0: 3})

    def test_signal_and_rename(self):
        p = D.plan_signal(3, 4, (100, 80))
        self.assertEqual(p['calls'][0]['kind'], 'leaderout')
        self.assertEqual(p['calls'][0]['fn'], 0x006D3240)
        self.assertEqual(p['calls'][0]['args'], [3 * 192 + 96, 4 * 192 + 96])
        with self.assertRaises(ValueError):
            D.plan_signal(100, 4, (100, 80))
        with self.assertRaises(ValueError):
            D.plan_signal(None, 4, (100, 80))
        r = D.plan_rename(2, 2005, '  New   Sparta ')
        self.assertEqual(r['calls'][0]['args'], [2, 2005])
        self.assertEqual(r['calls'][0]['text'], 'New Sparta')
        self.assertEqual((r['calls'][0]['fn'], r['calls'][0]['len']), (0x009411D0, 0x35))
        with self.assertRaises(ValueError):
            D.plan_rename(0, 2000, 'x' * 21)
        with self.assertRaises(ValueError):
            D.plan_rename(0, 2000, '   ')


class ReadTest(unittest.TestCase):
    def test_describe_insight_and_engine(self):
        s = snap(n=4, stances={(0, 1): 2, (0, 2): 1, (1, 3): 2}, met=[0, 1, 2])
        offer(s, 2, 0, 2, 75)                                          # player 3 offers 75 wealth ...
        s['leaders'][2]['dip'][0]['treaty'] = s['leaders'][0]['dip'][2]['treaty'] = 1
        s['leaders'][2]['dip'][0]['agree'] = 1                         # ... and proposes it with peace
        names = {2: {'name': 'Ann', 'nation': 'Greeks'}}
        lines = D.describe(s, names, insight=True)
        text = '\n'.join(lines)
        self.assertIn('player 2 (Ann, Greeks): alliance', text)
        self.assertIn('player 3: peace', text)
        self.assertIn('player 4: not met yet', text)
        self.assertIn('player 3 proposes: peace; they give 75 wealth -> diplomacy accept 3 | reject 3', text)
        self.assertNotIn('2-4', text)                                  # another pair: not on the panel
        eng = '\n'.join(D.describe(s, names, insight=False, engine_mark='[engine] '))
        self.assertIn('[engine] between the other players: ', eng)
        self.assertIn('2-4 alliance', eng)

    def test_demand_and_own_offer(self):
        s = snap()
        offer(s, 0, 1, 2, 300)
        s['leaders'][1]['dip'][0]['agree'] = 1
        s['leaders'][1]['demanded'][0] = 1
        self.assertIn('player 2 demands tribute: you give 300 wealth', '\n'.join(D.describe(s)))
        o = snap()
        o['leaders'][0]['dip'][2]['treaty'] = o['leaders'][2]['dip'][0]['treaty'] = 2
        o['leaders'][0]['dip'][2]['agree'] = 1
        self.assertIn('your offer to player 3 waits for their answer: alliance -> diplomacy withdraw 3',
                      '\n'.join(D.describe(o)))

    def test_panel_lists(self):
        s = snap(n=3)
        s['leaders'][2]['flags'] = 1                                   # defeated: the panel drops them ...
        self.assertNotIn('player 3', '\n'.join(D.describe(s)))
        s['leaders'][2]['defeat'] = 6                                  # ... unless defeat_type 6 or 7
        self.assertIn('player 3', '\n'.join(D.describe(s)))

    def test_snapshot_reads(self):
        mem = {}
        base = D.LEADERS_VA

        def put(a, fmt, *v):
            for i, byte in enumerate(struct.pack(fmt, *v)):
                mem[a + i] = byte
        for i in range(8):
            lb = base + i * D.LEADER_BYTES
            put(lb, '<I', 3 if i < 2 else 0)
            for j in range(0x400):
                mem.setdefault(lb + 4 + j, 0)
            for j in range(8 * D.DIP_BYTES):
                mem.setdefault(lb + D.DIP_OFF + j, 0)
            put(lb + D.L_DEFEAT, '<i', 0)
        put(base + D.L_DIPLOS + 4, '<i', 2)
        put(base + D.L_TREATIES + 4, '<i', 1)
        put(base + D.DIP_OFF + D.DIP_BYTES + D.D_TREATY, '<i', 2)
        put(base + D.DIP_OFF + D.DIP_BYTES + D.D_OFFERS + 8, '<i', -40)
        put(base + 0x6EB8, '<I', 0x5000)
        put(0x5000, '<6I', *[v ^ 0x8221 for v in (1, 2, 3, 4, 5, 6)])
        put(D.GAMEC_REF, '<I', 0x6000)
        for j in range(0x900):
            mem.setdefault(0x6000 + j, 0)
        put(0x6000 + D.G_FLAGS, '<BBB', 0, 0x10, 0)
        put(0x6000 + D.G_FRAME, '<i', 4321)
        put(0x6000 + D.G_PLAYERS + 1 * D.PLAYER_BYTES, '<H', 0x101)
        put(D.CONSTANTS_REF, '<I', 0x7000)
        put(0x7000 + D.ALLY_TO_WAR_DELAY, '<i', 2700)
        put(D.WAR_BLOCKED, '<8B', 0, 1, 0, 0, 0, 0, 0, 0)

        class Mem:
            def va(self, v, n):
                return bytes(mem[v + i] for i in range(n))
            at = va
        s = D.snapshot(Mem(), 0, 1)
        self.assertEqual(s['leaders'][0]['diplos'][1], 2)
        self.assertEqual(s['leaders'][0]['dip'][1]['treaty'], 2)
        self.assertEqual(s['leaders'][0]['dip'][1]['offers'][2], -40)
        self.assertEqual(s['stock'], [1, 2, 3, 4, 5, 6])
        self.assertEqual((s['frame'], s['delay'], s['player_flags'], s['scenario']), (4321, 2700, 0x101, True))
        self.assertEqual(s['war_blocked'][1], 1)
        self.assertEqual(D.terms(s, 0, 1)['get'], {'wealth': 40})


class OutcomeTest(unittest.TestCase):
    def test_lines(self):
        before = snap(stances={(0, 1): 1})
        after = snap(stances={(0, 1): 0})
        self.assertIn('war with player 2 now (was peace)', D.outcome('war', before, after, 1))
        self.assertIn('nothing: still peace', D.outcome('war', before, before, 1))
        prop = snap()
        prop['leaders'][0]['dip'][1]['agree'] = 1
        self.assertIn('waits for player 2', D.outcome('propose', before, prop, 1))
        self.assertIn('a gift', D.outcome('propose', before, before, 1).replace('peace', ''))
        stuck = snap()
        stuck['leaders'][0]['dip'][1]['treaty'] = 2
        self.assertIn('you have not agreed', D.outcome('propose', before, stuck, 1))
        ally = snap(stances={(0, 1): 2})
        self.assertIn('deal done: alliance', D.outcome('accept', before, ally, 1))
        self.assertIn('rejected', D.outcome('reject', before, before, 1))
        self.assertIn('still on the table', D.outcome('withdraw', before, stuck, 1))

    def test_refusal_lines(self):
        self.assertIn('teams are locked', D.refusal('teams_locked'))
        self.assertIn('costs 80g, you have 20g (short 60g)',
                      D.refusal('afford', {'cost': [0, 0, 80, 0, 0, 0], 'stock': [0, 0, 20, 0, 0, 0]}))
        self.assertIn('(at accept; the commands before it were sent)',
                      D.refusal('not_sent', {'failed': 'accept', 'done': 2}))
        self.assertIn('flood check', D.refusal('flood'))


class EventsTest(unittest.TestCase):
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
        src = (ENGINE / 'agent.js').read_text(encoding='utf-8')
        self.assertIn('diplo: 12, stance: 13', src)                   # the agent's EVK and KIND agree


class RulesTest(unittest.TestCase):
    def test_modes(self):
        # the read is a read; a verb is an order
        self.assertEqual(mode_rule('diplomacy', {}, 'wire', 'insight'), 'filtered')
        self.assertEqual(mode_rule('diplomacy', {'verb': 'show'}, 'lmh', 'insight'), 'refused')
        self.assertEqual(mode_rule('diplomacy', {'verb': 'show'}, 'lmh', 'engine'), 'run')
        self.assertEqual(mode_rule('diplomacy', {'verb': 'war'}, 'wire', 'insight'), 'run')
        self.assertEqual(mode_rule('diplomacy', {'verb': 'war'}, 'hybrid', 'engine'), 'run')
        self.assertEqual(mode_rule('diplomacy', {'verb': 'propose'}, 'lmh', 'engine'), 'refused')
        self.assertIn('diplomacy', FILTER_BUILT)
        self.assertIsNone(you_refusal('diplomacy', {}))
        self.assertIsNotNone(you_refusal('diplomacy', {'verb': 'accept'}))

    def test_cli_and_mcp(self):
        p = build_parser()
        self.assertEqual(to_request(p.parse_args(['diplomacy']))[:2], ('diplomacy', {'verb': 'show'}))
        op, args, _t = to_request(p.parse_args(['diplomacy', 'propose', '3', '--alliance', '--give', 'food=100',
                                                'wealth=5', '--attack', '4']))
        self.assertEqual((op, args), ('diplomacy', {'verb': 'propose', 'player': 3, 'alliance': True,
                                                    'give': 'food=100 wealth=5', 'attack': '4'}))
        self.assertEqual(to_request(p.parse_args(['order', 'signal', '5', '6']))[1],
                         {'verb': 'signal', 'x': 5, 'y': 6})
        self.assertEqual(to_request(p.parse_args(['order', 'rename', '--ids', '2001', '--name', 'Troy']))[1],
                         {'verb': 'rename', 'ids': '2001', 'name': 'Troy'})
        tool = next(t for t in mcp_tools.TOOLS if t['name'] == 'diplomacy')
        self.assertEqual(tool['inputSchema']['properties']['verb']['enum'], list(D.VERBS))
        order = next(t for t in mcp_tools.TOOLS if t['name'] == 'order')
        self.assertIn('signal', order['inputSchema']['properties']['verb']['enum'])
        self.assertIn('name', order['inputSchema']['properties'])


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
    def test_diplo_job(self):
        src = (ENGINE / 'agent.js').read_text(encoding='utf-8')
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


class FakeRpc:
    def __init__(self, mp=False):
        self.mp = mp

    def status(self):
        return {'mp': self.mp, 'playing': True, 'frame': 40}


class FakeGame:
    """The 'diplo' job: what it answers, in turn; the snapshot op_diplomacy reads before and after is patched in."""
    def __init__(self, answers):
        self.answers = list(answers)
        self.jobs = []
        self.info = {}
        self.rpc = FakeRpc()

    def job(self, kind, args, ms):
        self.jobs.append((kind, args))
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


class OpTest(unittest.TestCase):
    def setUp(self):
        import daemon
        import types
        from unittest import mock
        self.d = daemon.Daemon(sym=object(), types=object())
        self.records = []
        self.d._record = lambda op, args, result, t0, frame=None: self.records.append((op, args))
        self.d._settle = lambda g: None
        self.d.sight = 'insight'
        self.patch = mock.patch('play.time', types.SimpleNamespace(time=lambda: 1000.0, sleep=lambda s: None))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def run_op(self, g, snaps, **kw):
        self.d._game = lambda: g
        seq = list(snaps)
        self.d._diplo_snapshot = lambda g: seq.pop(0) if len(seq) > 1 else seq[0]
        return self.d.op_diplomacy(**kw)

    def test_war_sent_and_read_back(self):
        g = FakeGame([{'ok': True, 'frame': 41, 'grew': [0xD], 'done': 1}])
        out = self.run_op(g, [snap(stances={(0, 1): 1}), snap(stances={(0, 1): 0})], verb='war', player=2)
        self.assertEqual(g.jobs[0][0], 'diplo')
        a = g.jobs[0][1]
        self.assertEqual((a['who'], a['calls'][0]['name'], a['calls'][0]['args']), (0, 'declare', [1, 0]))
        self.assertEqual(out['lines'][0], 'war to player 2 sent at frame 41: declare 0x26')
        self.assertIn('war with player 2 now (was peace)', out['lines'][1])
        self.assertEqual(self.records, [('diplomacy', {'verb': 'war', 'player': 2})])
        self.assertTrue(g.info['played'])

    def test_refusal_from_the_job(self):
        g = FakeGame([{'ok': False, 'refused': 'afford', 'cost': [0, 0, 80, 0, 0, 0], 'stock': [0, 0, 5, 0, 0, 0]}])
        with self.assertRaises(RuntimeError) as cm:
            self.run_op(g, [snap(stances={(0, 1): 1})], verb='war', player=2)
        self.assertIn('costs 80g, you have 5g', str(cm.exception))
        self.assertEqual(self.records, [])

    def test_package_full_is_retried(self):
        g = FakeGame([{'ok': False, 'refused': 'package_full'}, {'ok': True, 'frame': 42}])
        self.run_op(g, [snap(stances={(0, 1): 1})], verb='war', player=2)
        self.assertEqual(len(g.jobs), 2)

    def test_show_needs_no_job(self):
        g = FakeGame([{}])
        self.d.players = lambda g, shared=False, calls=True: [{'player': 2, 'name': 'Bo'}]
        out = self.run_op(g, [snap()])
        self.assertEqual(g.jobs, [])
        self.assertIn('player 2 (Bo): war', '\n'.join(out['lines']))

    # -- RON Revived's ally requests: help / refuse (allyask.py, PlayOps._ally_answer) ------------------------------
    ATTACK = 'ally request: player 0 asks player 2 to join an attack (army of 7 at cell 6,72)'
    FOOD = 'ally request: player 0 asks player 2 for 150 of resource 0 (wants type 0x220, has 257 of 404)'
    DEFEND = 'ally request: player 1 asks player 2 to defend a city (14 enemy units near)'

    def ally_book(self, *lines):
        import allyask
        import types
        b = allyask.Book()
        for f, ln in enumerate(lines):
            b.feed(ln, frame=100 + f, me=3)
        self.d.ally_asks = b
        self.chats = []
        self.d.op_chat = lambda text, to='all': self.chats.append((text, to)) or {'lines': ['said in the chat']}
        self.d._frame_now = lambda: 150
        self.d.actions = types.SimpleNamespace(record=lambda *a, **k: None)
        return b

    def test_help_an_attack_says_the_taunt_and_where_to_march(self):
        b = self.ally_book(self.ATTACK)
        out = self.run_op(FakeGame([{}]), [snap(me=2)], verb='help', player=1, why='my army is idle')
        self.assertEqual(self.chats, [('78', 'allies')])
        text = '\n'.join(out['lines'])
        self.assertIn("help: taunt 78 said to the allies (accepts player 1's attack request)", text)
        self.assertIn('now march: army move 26 290', text)
        # no panel in this game: answered by order, so the mod shows the request until it runs out
        self.assertIn("RON Revived's panel was not answered (the panel was not found in the game)", text)
        self.assertFalse(out['on_panel'])
        self.assertIsNone(b.request(1))
        self.assertEqual(b.on_panel(150), 1)
        self.assertIn('ally army waits for yours at tile (26, 290)', b.lines(150)[0])
        self.assertEqual(self.records[-1], ('diplomacy', {'verb': 'help', 'player': 1, 'kind': 'attack',
                                                          'why': 'my army is idle'}))

    def test_refuse_a_defence_says_no(self):
        b = self.ally_book(self.DEFEND)
        self.run_op(FakeGame([{}]), [snap(me=2)], verb='refuse', player=2, why='my own city is under attack')
        self.assertEqual(self.chats, [('2', 'allies')])
        self.assertEqual(b.lines(150), [])

    def test_help_with_resources_gives_the_amount(self):
        self.ally_book(self.FOOD)
        g = FakeGame([{'ok': True, 'frame': 41}])
        out = self.run_op(g, [snap(me=2, stances={(2, 0): 2})], verb='help', player=1, why='food to spare')
        self.assertEqual(self.chats, [])
        self.assertEqual(g.jobs[0][0], 'diplo')
        self.assertEqual(out['lines'][0], 'help: player 1 asked for 150 food; sent as a gift:')
        self.assertEqual([r[1].get('give') for r in self.records if r[0] == 'diplomacy'], ['food=150', None])

    def test_refuse_resources_sends_nothing(self):
        b = self.ally_book(self.FOOD)
        g = FakeGame([{}])
        out = self.run_op(g, [snap(me=2)], verb='refuse', player=1, why='saving for the next age')
        self.assertEqual((g.jobs, self.chats), ([], []))
        self.assertIn('nothing is sent', out['lines'][0])
        self.assertIsNone(b.request(1))

    def test_no_request_and_a_later_taunt_are_refused(self):
        self.ally_book(self.ATTACK, self.ATTACK.replace('player 0 asks', 'player 3 asks'))
        with self.assertRaises(ValueError) as cm:
            self.run_op(FakeGame([{}]), [snap(me=2)], verb='help', player=2)
        self.assertIn('player 2 has no RON Revived ally request open', str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            self.run_op(FakeGame([{}]), [snap(me=2)], verb='help', player=4, why='x')
        self.assertIn("oldest open attack request: player 1's", str(cm.exception))
        self.assertEqual(self.chats, [])

    def test_help_needs_a_reason(self):
        self.ally_book(self.FOOD)
        for why in (None, '', '   '):
            with self.assertRaises(ValueError) as cm:
                self.run_op(FakeGame([{}]), [snap(me=2)], verb='help', player=1, why=why)
            self.assertIn('give your reason', str(cm.exception))
        self.assertEqual(self.chats, [])

    def panel_game(self, b, taken=True):
        """The mod's panel on screen for the oldest request; press() records the click and the log answers."""
        import allypanel
        import allyask
        from unittest import mock
        shown = {'addr': 0x1234, 'shown': True, 'screen': (730, 190, 1190, 368), 'accept': (796, 323),
                 'decline': (940, 323)}
        self.d._ally_watch = mock.Mock(now=lambda g, cls_of=None: dict(shown))
        self.d._seat = lambda g: (0, 2)
        self.pressed = []

        def press(g, watch, button, confirm=None, **kw):
            self.pressed.append(button)
            return {'button': button, 'point': shown[button], 'closed': bool(taken and confirm())}
        for p in (mock.patch.object(allypanel, 'press', press),
                  mock.patch.object(allyask, 'answered_in_log', lambda *a: True)):
            p.start()
            self.addCleanup(p.stop)

    def test_help_presses_accept_on_the_panel(self):
        b = self.ally_book(self.FOOD)
        self.panel_game(b)
        g = FakeGame([{}])
        out = self.run_op(g, [snap(me=2)], verb='help', player=1, why='a stronger ally')
        self.assertEqual(self.pressed, ['accept'])
        self.assertTrue(out['on_panel'])
        self.assertEqual(out['lines'][0], "help: pressed Accept on RON Revived's ally request panel at (796, 323); "
                                          'the mod took it')
        self.assertIn('the mod sends player 1 the 150 food itself', out['lines'][1])
        self.assertEqual((g.jobs, self.chats), ([], []))           # no gift by order: the mod sends it
        self.assertIsNone(b.request(1))
        self.assertIsNone(b.on_panel(150))                          # answered on the panel: off it
        self.assertEqual(self.records[-1], ('diplomacy', {'verb': 'help', 'player': 1, 'kind': 'resources',
                                                          'why': 'a stronger ally'}))

    def test_refuse_presses_decline_and_a_later_request_waits(self):
        b = self.ally_book(self.ATTACK, self.DEFEND)
        self.panel_game(b)
        with self.assertRaises(ValueError) as cm:                   # the panel shows player 1's first
            self.run_op(FakeGame([{}]), [snap(me=2)], verb='refuse', player=2, why='x')
        self.assertIn("panel shows the oldest open request first: player 1's", str(cm.exception))
        out = self.run_op(FakeGame([{}]), [snap(me=2)], verb='refuse', player=1, why='too far away')
        self.assertEqual(self.pressed, ['decline'])
        self.assertIn('the mod says taunt 2 to the allies', out['lines'][1])
        self.assertEqual(self.chats, [])

    def test_a_press_the_mod_did_not_take_sends_nothing_else(self):
        b = self.ally_book(self.FOOD)
        self.panel_game(b, taken=False)
        g = FakeGame([{}])
        with self.assertRaises(RuntimeError) as cm:
            self.run_op(g, [snap(me=2)], verb='help', player=1, why='x')
        self.assertIn('the mod did not take it', str(cm.exception))
        self.assertEqual((g.jobs, self.chats), ([], []))
        self.assertIsNotNone(b.request(1))                          # still open: try again

    def test_the_log_line_wakes_the_agent(self):
        self.ally_book()
        self.d._roster = {'me': 2, 'names': {0: 'Suleiman the Magnificent'}}
        self.d._plugin_line('ron_camera.log', '2026-12-10 00:07:02  ' + self.ATTACK, 6000)
        self.d._plugin_line('loader.log', self.FOOD, 6001)          # another log: not read
        self.assertEqual(self.d.inbox.unread(), [])                 # the tail only queues it (no game reads there)
        self.d._ally_tick()                                         # the tick posts it with its facts
        msgs = self.d.inbox.unread()
        self.assertEqual([m['kind'] for m in msgs], ['ally'])
        self.assertTrue(msgs[0]['text'].startswith('ALLY REQUEST from player 1 (Suleiman the Magnificent): it asks '
                                                   'you to join an attack'), msgs[0]['text'])
        self.d.player = 'you'                                          # the person plays: not the agent's
        self.d._plugin_line('ron_camera.log', self.FOOD, 6002)
        self.d._ally_tick()
        self.assertEqual(len(self.d.inbox.unread()), 1)
        self.assertEqual(self.d.ally_lines(6002), [])

    def test_cli_verbs(self):
        self.assertEqual(to_request(build_parser().parse_args(['diplomacy', 'help', '1']))[1],
                         {'verb': 'help', 'player': 1})
        self.assertIn('refuse', mcp_tools.TOOLS[[t['name'] for t in mcp_tools.TOOLS].index('diplomacy')]
                      ['inputSchema']['properties']['verb']['enum'])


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
    def test_respond_hook_and_stance_poll(self):
        src = (ENGINE / 'agent.js').read_text(encoding='utf-8')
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
