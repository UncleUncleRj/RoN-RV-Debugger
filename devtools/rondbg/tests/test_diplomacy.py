"""Battle diplomacy at the daemon (DiplomacyOps.op_diplomacy; docs/research/wire-diplomacy.md): a verb sent and read
back, a refusal from the job, and RON Revived's ally requests answered (help / refuse, on the mod's panel or by
order), with their CLI and MCP verbs. The plans and reads are tested in test_diplomacy_plans.py, the agent's side
in test_diplomacy_agent.py."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import mcp_tools  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from _diplomacy_fixtures import snap  # noqa: E402


class FakeRpc:
    """The game's rpc status: in a match, online when mp."""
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
    """op_diplomacy on a FakeGame with the snapshots patched in, and the ally requests' help and refuse."""
    def setUp(self):
        import daemon
        import types
        from unittest import mock
        self.d = daemon.Daemon(sym=object(), types=object())
        self.records = []
        self.d._record = lambda op, args, result, t0, frame=None: self.records.append((op, args))
        self.d._settle = lambda g: None
        self.d.sight = 'insight'
        self.patch = mock.patch('diplomacyops.time', types.SimpleNamespace(time=lambda: 1000.0, sleep=lambda s: None))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def run_op(self, g, snaps, **kw):
        """op_diplomacy on game g; each snapshot read takes the next of snaps, the last one repeats."""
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

    # -- RON Revived's ally requests: help / refuse (allyask.py, DiplomacyOps._ally_answer) -------------------------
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


if __name__ == '__main__':
    unittest.main()
