import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import battle  # noqa: E402
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from symbols import Symbols  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)

INI = (b'[CONTROL]\r\nUSEAUTOSTART=0\r\nUSESECTION=DEFAULT\r\n[DEFAULT]\r\nmapsizes=Tiny\r\nnumberofplayers=2\r\n'
       b'gamerules=Custom\r\nPLAYER1_TRIBE=romans\r\nPLAYER1_WHO=0\r\nPLAYER2_HANDICAP=Skill +3\r\n'
       b'[OPTIONS]\r\nmapsizes=Tiny,Arena,Small (2/3-player)\r\ngamerules=Standard,Custom,Scenario\r\n'
       b'gamespeeds=Very Slow,Slow,Normal,Fast,Hyper Fast\r\n'
       b'PLAYER#_TRIBE=Aztecs,Maya,Romans,Romania,Random,\r\nPLAYER#_HANDICAP=Standard,Skill +1,Skill +3\r\n')


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.cat = battle.catalog(INI)

    def test_lists_from_the_file(self):
        c = self.cat
        self.assertEqual(c['lists']['mapsizes'], ['Tiny', 'Arena', 'Small (2/3-player)'])
        self.assertNotIn('Scenario', c['lists']['gamerules'])          # not offered in a single-player setup
        self.assertNotIn('Hyper Fast', c['lists']['gamespeeds'])       # replays only
        self.assertEqual(c['nations'], ['Random', 'Aztecs', 'Maya', 'Romania', 'Romans'])   # a mod's 25th included
        self.assertIn('victories', c['lists'])                         # missing in the file: the stock list

    def test_defaults_from_the_file(self):
        c = self.cat
        self.assertEqual(c['defaults']['mapsizes'], 'Tiny')
        self.assertEqual(c['defaults']['gamerules'], 'Custom')
        self.assertEqual(len(c['players']), 3)
        self.assertEqual(c['players'][0]['name'], battle.AGENT_NAME)
        self.assertEqual(c['players'][1]['tribe'], 'Romans')           # the list's own spelling
        self.assertEqual(c['players'][2]['handicap'], 'Skill +3')
        self.assertEqual(len({p['who'] for p in c['players']}), 3)     # one colour each (player 2 asked for 0)

    def test_without_a_file(self):
        c = battle.catalog(b'', nations=['Greeks', 'Romans'])
        self.assertEqual(c['defaults']['gamerules'], 'Standard')
        self.assertEqual(c['nations'], ['Random', 'Greeks', 'Romans'])
        self.assertEqual(len(c['players']), 2)


class OverridesTest(unittest.TestCase):
    def setUp(self):
        self.cat = battle.catalog(INI)

    def test_keys(self):
        sets, s = battle.overrides({'options': {'mapsizes': 'arena'}, 'seed': '42', 'players': [
            {'tribe': 'romans', 'who': 3, 'handicap': 'Skill +1', 'name': '  Rj   Simas '},
            {'tribe': 'Random', 'who': 0, 'name': 'ignored'}]}, self.cat)
        self.assertIn('mapsizes=Arena', sets)
        self.assertIn('numberofplayers=1', sets)
        self.assertIn('SEED=42', sets)
        for kv in ('PLAYER0_IS_HUMAN=1', 'PLAYER0_TRIBE=Romans', 'PLAYER0_WHO=3', 'PLAYER0_HANDICAP=Skill +1',
                   'PLAYER0_NAME=Rj Simas', 'PLAYER1_IS_HUMAN=0', 'PLAYER1_WHO=0'):
            self.assertIn(kv, sets)
        self.assertFalse(any(kv.startswith('PLAYER1_NAME') for kv in sets))   # the game names its computers
        self.assertFalse(s['solo'])
        self.assertIn('Rj Simas (Romans)', s['text'])

    def test_solo_and_random_seed(self):
        sets, s = battle.overrides({'players': [{}]}, self.cat)
        self.assertTrue(s['solo'])
        self.assertIn('numberofplayers=0', sets)
        self.assertTrue(1 <= s['seed'] <= battle.SEED_MAX)
        self.assertIn('PLAYER0_NAME=' + battle.AGENT_NAME, sets)

    def test_refusals(self):
        for setup, word in (({'options': {'mapsizes': 'Giant'}, 'players': [{}]}, 'Map size'),
                            ({'options': {'maxobservers': '2'}, 'players': [{}]}, 'unknown setup option'),
                            ({'players': []}, '1 to 8 players'),
                            ({'players': [{}] * 9}, '1 to 8 players'),
                            ({'players': [{'who': 1}, {'who': 1}]}, 'same colour'),
                            ({'players': [{'who': 8}]}, 'colour must be 1 to 8'),
                            ({'players': [{'tribe': 'Atlanteans'}]}, 'no nation'),
                            ({'players': [{'handicap': 'Skill +99'}]}, 'no handicap'),
                            ({'players': [{'name': 'x' * 31}]}, 'longer than'),
                            ({'players': [{'name': 'Ægir ok'}, {'who': 1}], 'seed': '-1'}, 'map seed'),
                            ({'players': [{'name': '名前'}]}, 'Western European'),
                            ({'players': [{'name': 'a[b]'}]}, 'cannot hold'),
                            ('nope', 'must be an object')):
            with self.assertRaises(ValueError, msg=word) as cm:
                battle.overrides(setup, self.cat)
            self.assertIn(word, str(cm.exception))

    def test_standard_fixed_matches_the_engine_loop(self):
        # Game::init_rules_and_teams resets option bytes 9..26 but 15 (cannon times) under Standard rules
        from startops import AUTOSTART_KEYS
        want = {k for i, k in enumerate(AUTOSTART_KEYS) if 9 <= i < len(AUTOSTART_KEYS) and i != 15}
        self.assertEqual(set(battle.STANDARD_FIXED), want)


class FakeRpc:
    def __init__(self, st):
        self.st = st

    def status(self):
        return dict(self.st)


class FakeGame:
    def __init__(self, **st):
        self.rpc = FakeRpc(dict({'playing': True, 'paused': False, 'mp': False, 'frame': 30, 'speed': 2}, **st))
        self.pid, self.run, self.owned = 1, None, True

    def alive(self):
        return True

    def needs_stop(self):
        return True


class ControlTest(unittest.TestCase):
    def daemon(self, **st):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(**st)
        return d

    def test_refused_in_multiplayer_and_online(self):
        d = self.daemon(mp=True)
        with self.assertRaises(RuntimeError) as cm:
            d.viewer_control('toggle')
        self.assertIn('multiplayer', str(cm.exception))
        d = self.daemon()
        d.online = True
        with self.assertRaises(RuntimeError) as cm:
            d.viewer_control('faster')
        self.assertIn('online', str(cm.exception))

    def test_refused_outside_a_match(self):
        with self.assertRaises(RuntimeError) as cm:
            self.daemon(playing=False).viewer_control('pause')
        self.assertIn('no match', str(cm.exception))
        with self.assertRaises(ValueError):
            self.daemon().viewer_control('rewind')

    def test_pause_is_told_and_exempt_from_lmh(self):
        d = self.daemon()
        d.play_mode = 'lmh'                              # limits the agent, not the user's own buttons
        calls = []

        def op_pause():
            calls.append('pause')
            d.game.rpc.st['paused'] = True
            return {'lines': ['paused']}
        d.op_pause = op_pause
        r = d.viewer_control('toggle')
        self.assertEqual((r['done'], r['paused'], r['speed']), ('pause', True, 2))
        self.assertEqual(calls, ['pause'])
        msgs = d.handle({'op': 'inbox'})['data']['lines']
        self.assertTrue(any(m.startswith('THE USER PAUSED THE MATCH') and 'long time with no word' in m
                            for m in msgs), msgs)

    def test_speed_presses_the_game_key(self):
        d = self.daemon()
        got = []

        def op_key(**k):
            got.append(k)
            d.game.rpc.st['speed'] = 3
            return {'lines': ['key done']}
        d.op_key = op_key
        self.assertEqual(d.viewer_control('faster')['speed'], 3)
        self.assertEqual(got, [{'command': 'FASTER'}])
        # the agent is told, with the user's rule: keep the speed they set
        msgs = d.handle({'op': 'inbox'})['data']['lines']
        self.assertEqual(len(msgs), 1)
        self.assertTrue(msgs[0].startswith('THE USER CHANGED THE GAME SPEED'), msgs)
        self.assertIn('to Fast', msgs[0])
        self.assertIn('do not change it', msgs[0])

    def test_battle_button(self):
        d = Daemon(sym=S, types=P)
        with self.assertRaises(ValueError):
            d.viewer_button('battle', setup={'players': []})    # checked before any work starts
        self.assertIsNone(d.busy)
        d.online = True
        with self.assertRaises(RuntimeError) as cm:
            d.viewer_button('battle', setup={'players': [{}]})
        self.assertIn('online mode', str(cm.exception))


class StartGame:
    """A game that starts at once and records what it was given (no rpc: the unpause wait reports a failure)."""
    run, pid, rpc = None, 1, None
    seen = []

    def start(self, **kw):
        StartGame.seen.append(kw)
        return {'pid': 1, 'attempts': []}

    def needs_stop(self):
        return False

    def alive(self):
        return False


class AgentOptionsTest(unittest.TestCase):
    TWO = [{}, {'who': 1}]

    def daemon(self):
        d = Daemon(sym=S, types=P)
        d.new_game = StartGame
        StartGame.seen = []
        return d

    def test_agent_options_default(self):
        _sets, s = battle.overrides({'players': self.TWO}, battle.catalog(INI))
        self.assertEqual(s['agent'], {'play': 'hybrid', 'sight': 'engine'})
        d = self.daemon()
        d.play_mode, d.sight = 'lmh', 'insight'
        rep = d.handle({'op': 'battle', 'args': {'setup': {'players': self.TWO}}})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual((d.play_mode, d.sight), ('hybrid', 'engine'))
        self.assertEqual(d.last_start['agent'], {'play': 'hybrid', 'sight': 'engine'})

    def test_agent_options_refused(self):
        cat = battle.catalog(INI)
        for agent, word in (({'play': 'mouse'}, 'Play'), ({'sight': 'blind'}, 'Sight'), ({'x': 1}, 'unknown'),
                            ('wire', 'object')):
            with self.assertRaises(ValueError, msg=word) as cm:
                battle.overrides({'players': self.TWO, 'agent': agent}, cat)
            self.assertIn(word, str(cm.exception))

    def test_agent_options_applied(self):
        d = self.daemon()
        setup = {'players': self.TWO, 'agent': {'play': 'lmh', 'sight': 'insight'}}
        rep = d.handle({'op': 'battle', 'args': {'setup': setup}})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual((d.play_mode, d.sight), ('lmh', 'insight'))
        self.assertTrue(any('Play-by-LMH, Matrix Vision off' in ln for ln in rep['data']['lines']), rep['data']['lines'])
        # a start that names its modes starts that way: no "switched" message as if the person moved a switch
        self.assertEqual(d.handle({'op': 'inbox'})['data']['messages'], [])
        self.assertEqual(d.last_start['agent'], {'play': 'lmh', 'sight': 'insight'})
        self.assertEqual(d.last_start['setup'], setup)

    def test_restart_keeps_the_switches_not_the_agent_options(self):
        d = self.daemon()
        setup = {'players': self.TWO, 'agent': {'play': 'lmh', 'sight': 'insight'}}
        self.assertTrue(d.handle({'op': 'battle', 'args': {'setup': setup}})['ok'])
        d.set_play_mode('wire')                  # the person flips the switches during the match
        d.set_sight('engine')
        d.handle({'op': 'inbox'})
        rep = d.handle({'op': 'restart'})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual((d.play_mode, d.sight), ('wire', 'engine'))      # as they were at Restart
        self.assertEqual(d.last_start['setup'], setup)
        self.assertEqual(StartGame.seen[0]['overrides'], StartGame.seen[1]['overrides'])

    def test_plain_start_takes_agent_modes(self):
        d = self.daemon()
        rep = d.handle({'op': 'start', 'args': {'autostart': True, 'agent': {'play': 'lmh'}}})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual((d.play_mode, d.sight), ('lmh', 'engine'))
        rep = d.handle({'op': 'start', 'args': {'online': True, 'agent': {'play': 'wire'}}})
        self.assertFalse(rep['ok'])
        self.assertIn('Agent options', rep['error'])
        self.assertNotIn('--agent', rep['error'])           # a window setting, not a flag


def _age_values(cat, opts):
    """(starting age, ending age) by place in the lists: Ancient 0 .. Information 7, All Technologies 8, Random
    Age! 9; endings Classical 1 .. Information 7, Early Info Age counted as Information."""
    start = cat['lists']['startingtechs'].index(opts['startingtechs'])
    end = min(cat['lists']['endingtechs'].index(opts['endingtechs']) + 1, 7)
    return start, end


class QuickMatchTest(unittest.TestCase):
    def setUp(self):
        self.cat = battle.catalog(b'')              # the stock lists

    def test_quick_match_1000_rolls_valid(self):
        import random
        cat, lists = self.cat, self.cat['lists']
        counts, sizes, team_counts, peace_until = set(), set(), set(), set()
        for seed in range(1000):
            setup = battle.quick_match(cat, random.Random(seed))
            sets, s = battle.overrides(setup, cat)       # accepted as a New battle setup
            opts, players = setup['options'], setup['players']
            n = len(players)
            counts.add(n)
            self.assertTrue(2 <= n <= 8, n)
            self.assertEqual(s['agent'], {'play': 'hybrid', 'sight': 'engine'})
            style = lists['gamestyles'].index(opts['gamestyles'])
            self.assertEqual(battle.TEAM_KIND[style], 'pick', opts['gamestyles'])
            teams = [p['team'] for p in players]
            self.assertTrue(all(t in ('1', '2', '3', '4') for t in teams), teams)
            self.assertGreaterEqual(len(set(teams)), 2, teams)
            if n >= 3:                                       # never every player alone: someone has allies
                self.assertGreaterEqual(max(teams.count(t) for t in teams), 2, teams)
            team_counts.add(len(set(teams)))
            # nobody may fight to the end: never rolled (places in the game's lists)
            rules = lists['gamerules'].index(opts['gamerules'])
            rush = lists['rushrules'].index(opts['rushrules'])
            self.assertNotEqual(opts['gamerules'], 'Peaceful Tech Race')
            self.assertNotEqual(opts['rushrules'], 'Non Violent')
            _start, end_age = _age_values(cat, opts)
            if 1 <= rush <= 7:                               # Peace until <age rush>
                self.assertLess(rush, end_age, (opts['rushrules'], opts['endingtechs']))
            if rules == 2:                                   # No Rush: peace until the Gunpowder Age (3)
                self.assertGreater(end_age, 3, opts['endingtechs'])
            peace_until.add(rush)
            self.assertEqual(['PLAYER%d_TEAM=%s' % (i, t) for i, t in enumerate(teams)],
                             [kv for kv in sets if '_TEAM=' in kv])
            start, end = _age_values(cat, opts)
            self.assertGreater(end, start, (opts['startingtechs'], opts['endingtechs']))
            for k, bad in battle.NOT_OFFERED.items():
                self.assertNotIn(opts.get(k), bad)
            self.assertNotIn(opts['timelimits'], lists['timelimits'][:2])
            self.assertEqual(opts['gamespeeds'], 'Normal')                 # always Normal speed (user 2026-12-10)
            self.assertEqual(lists['victories'].index(opts['victories']), battle.QUICK_VICTORY)
            self.assertEqual(opts['victories'], 'Conquest')      # elimination only (user 2026-12-10)
            size = lists['mapsizes'].index(opts['mapsizes'])
            sizes.add(size)
            limit = battle.size_limits(lists['mapsizes'])[size]
            self.assertTrue(limit is None or n <= limit, (opts['mapsizes'], n))
            self.assertEqual(set(opts), set(k for k in battle.RULE_KEYS if k in lists))
            self.assertEqual(len({p['tribe'] for p in players} & {'Random'}), 0)
            self.assertEqual(len({p['who'] for p in players}), n)
            self.assertTrue(0 <= setup['seed'] <= battle.SEED_MAX)
        self.assertEqual(counts, set(range(2, 9)))               # every player count comes up
        self.assertEqual(sizes, set(range(len(lists['mapsizes']))))
        self.assertEqual(team_counts, {2, 3, 4})
        self.assertTrue(set(range(1, 7)) <= peace_until)          # the peace rules still come up, where allowed

    def test_size_limits_from_the_names(self):
        self.assertEqual(battle.size_limits(battle._split(battle.STOCK['mapsizes'])), [3, 3, 3, 4, 6, 8, None])
        # no size marked (a language without the player counts): below Small at most 4 players
        self.assertEqual(battle.size_limits(['Tiny', 'Arena', 'Small', 'Standard', 'Big']),
                         [4, 4, None, None, None])

    def test_quick_match_seed_repeats(self):
        import random
        a = battle.quick_match(self.cat, random.Random(77))
        b = battle.quick_match(self.cat, random.Random(77))
        self.assertEqual(a, b)
        self.assertEqual(battle.overrides(a, self.cat)[0], battle.overrides(b, self.cat)[0])
        self.assertNotEqual(a, battle.quick_match(self.cat, random.Random(78)))

    def test_quick_text(self):
        self.assertEqual(battle.teams_text(['1', '1', '2']), '2 v 1, you with 1 ally')
        self.assertEqual(battle.teams_text(['3', '1', '2', '1']), '2 v 1 v 1, you alone')
        self.assertEqual(battle.teams_text(['2', '2', '2', '4']), '3 v 1, you with 2 allies')


if __name__ == '__main__':
    unittest.main()
