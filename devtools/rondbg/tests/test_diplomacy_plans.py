"""Battle diplomacy's plans and reads (diplomacy.py; docs/research/wire-diplomacy.md). Each verb is the game's own
player command, refused in one line before anything is sent when the player could not do it; the leader commands
by Wire (order signal / rename) are planned here too. The read shows what the player's Diplomacy panel shows, and
with Matrix Vision off nothing about a pair the player is not in. Also the outcome lines, the modes, and the CLI
and MCP shapes."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import diplomacy as D  # noqa: E402
import mcp_tools  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import FILTER_BUILT, mode_rule, you_refusal  # noqa: E402
from _diplomacy_fixtures import offer, refused, snap  # noqa: E402


class PlanTest(unittest.TestCase):
    """D.plan for each verb: what it sends, and the refusals before anything is sent."""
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
    """The read: describe, demands, the panel's lists, and the snapshot read from memory."""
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
    """The outcome and refusal lines."""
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


class RulesTest(unittest.TestCase):
    """The diplomacy tool in each mode, and its CLI and MCP shapes."""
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


if __name__ == '__main__':
    unittest.main()
