"""match.txt (docs/debug-sessions.md, the incident folder): the type of game, every setup option by its name in the
game's language, and each player with who controls it; the daemon's line when the game cannot be read."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import

import matchinfo  # noqa: E402

KIND = {'where': 'single', 'where_label': 'Single player', 'type': 1, 'kind': 'Quick Battle',
        'detail': 'Free for All, Standard rules, Continents, Small', 'options': {}}
OPTIONS = {'Teams & allies': 'Free for All', 'Map': 'Continents', 'Map size': 'Small', 'Players': '3',
           'Difficulty': 'Tough', 'Game rules': 'Standard'}
# Players strip rows (PlayerOps.players, shared_view in multiplayer) with the setup's colour and team added
ROWS = [{'player': 1, 'leader': 0, 'name': 'Agent Smith', 'nation': 'Greeks', 'human': True, 'you': True,
         'defeated': False, 'score': 120},
        {'player': 3, 'leader': 2, 'name': 'Ramses', 'nation': 'Egyptians', 'human': False, 'you': False,
         'defeated': False, 'score': 95},
        {'player': 2, 'leader': 1, 'name': 'Chief', 'nation': 'Aztecs', 'human': False, 'you': False,
         'defeated': True, 'score': 40}]
TEAMS = {0: 0, 1: 8, 2: 1}          # leader -> Player::team (0-3 teams 1-4, 8 none)


def players(who='agent', rows=ROWS):
    return matchinfo.player_rows(rows, TEAMS, player=who, difficulty='Tough')


class Text(unittest.TestCase):
    def test_text_lists_options_and_players(self):
        t = matchinfo.text(KIND, OPTIONS, players(), online=False)
        lines = t.splitlines()
        self.assertEqual(lines[0], 'Match')
        self.assertIn('  Single player, Quick Battle: Free for All, Standard rules, Continents, Small', lines)
        self.assertIn('Setup', lines)
        for k, v in OPTIONS.items():
            self.assertIn('  %s: %s' % (k, v), lines)
        self.assertIn('Players', lines)
        p = lines[lines.index('Players') + 1:]
        self.assertEqual(len(p), 3)
        self.assertEqual(p[0], '  player 1 Agent Smith: Greeks, colour 1, team 1, the agent, still in, score 120')
        self.assertEqual(p[1], '  player 2 Chief: Aztecs, colour 2, no team, computer (Tough), defeated, score 40')
        self.assertEqual(p[2], '  player 3 Ramses: Egyptians, colour 3, team 2, computer (Tough), still in, score 95')

    def test_controller_names(self):
        self.assertEqual([r['controller'] for r in players('agent')],
                         ['the agent', 'computer (Tough)', 'computer (Tough)'])
        self.assertEqual(players('you')[0]['controller'], 'the person')
        rows = [dict(ROWS[0]), dict(ROWS[1], human=True)]
        self.assertEqual([r['controller'] for r in players('you', rows)], ['the person', 'another human'])
        # no difficulty known: still a computer
        self.assertEqual(matchinfo.player_rows(ROWS[1:2], {}, player='agent', difficulty=None)[0]['controller'],
                         'computer')

    def test_online_marks_humans(self):
        rows = [dict(ROWS[0]), dict(ROWS[1], human=True, shared=True)]
        t = matchinfo.text(dict(KIND, where='online', where_label='Online multiplayer', kind='Online game'),
                           OPTIONS, players('agent', rows), online=True)
        self.assertIn('  Online multiplayer, Online game: Free for All, Standard rules, Continents, Small', t)
        self.assertIn('Ramses: Egyptians, colour 3, team 2, another human (online)', t)
        self.assertIn('online: other players are shown as every player sees them', t)
        self.assertNotIn('(online)', matchinfo.text(KIND, OPTIONS, players('agent', rows), online=False))

    def test_read_failure_line(self):
        self.assertEqual(matchinfo.failure('no game is running'), 'match details not read: no game is running\n')

    def test_setup_options_by_name(self):
        keys = ('gamestyles', 'mapstyles', 'mapsizes', 'numberofplayers', 'endingtechs')
        lists = {'gamestyles': ['Free for All', 'Teams'], 'mapstyles': ['Continents', 'Highlands'],
                 'mapsizes': ['Tiny', 'Small'], 'numberofplayers': [str(n) for n in range(8)],
                 'endingtechs': ['Ancient', 'Classical', 'Medieval']}
        got = matchinfo.setup_options([1, 0, 1, 2, 3], keys, lists, stored_plus={'endingtechs': 1})
        self.assertEqual(got, {'Teams & allies': 'Teams', 'Map': 'Continents', 'Map size': 'Small', 'Players': '3',
                               'Ending age': 'Medieval'})
        self.assertEqual(matchinfo.setup_options([9], ('mapstyles',), lists), {'Map': 'not known (9)'})


class FakeGame:
    def __init__(self, mp=False):
        opts = [0] * 30
        opts[3] = 2                                         # three players (counted from 0)
        self.rpc = type('Rpc', (), {'status': staticmethod(
            lambda: {'playing': 1, 'gameType': 1, 'mp': mp, 'opts': opts})})()

    def alive(self):
        return True


class DaemonMatchText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from common import MAP, PDB
        from daemon import Daemon
        from pdbtypes import PdbTypes
        from symbols import Symbols
        cls.d = Daemon(sym=Symbols.load(MAP), types=PdbTypes.load(PDB))

    def setUp(self):
        self.shared, self.calls = [], []
        d = self.d
        d.game, d.player, d.online = FakeGame(), 'agent', False

        def players(g, shared=False, calls=True):
            self.shared.append(shared)
            self.calls.append(calls)
            return [dict(r) for r in ROWS]
        d.players = players
        d._match_teams = lambda g: TEAMS

    def test_match_text_reads_the_game_once(self):
        t = self.d.match_text()
        self.assertTrue(t.startswith('Match\n  Single player, Quick Battle'), t)
        self.assertIn('  Players: 3\n', t)
        self.assertIn('  Teams & allies: ', t)
        self.assertIn('player 1 Agent Smith: Greeks, colour 1, team 1, the agent, still in, score 120', t)
        self.assertEqual(self.shared, [False])
        self.assertEqual(self.calls, [True])

    def test_multiplayer_reads_only_the_shared_view(self):
        self.d.game = FakeGame(mp=True)
        self.d.match_text()
        self.assertEqual(self.shared, [True])               # leaderdata.shared_view: nothing hidden is read
        self.assertEqual(self.calls, [False])               # the multiplayer debug mode: no game call (no income job)

    def test_you_game_names_the_person(self):
        self.d.player = 'you'
        self.assertIn('Greeks, colour 1, team 1, the person,', self.d.match_text())

    def test_failures_give_the_line(self):
        self.d.game = None
        self.assertEqual(self.d.match_text(), 'match details not read: no game is running\n')
        self.d.game = FakeGame()

        def boom(g, shared=False, calls=True):
            raise RuntimeError('boom')
        self.d.players = boom
        self.assertEqual(self.d.match_text(), 'match details not read: RuntimeError: boom\n')


if __name__ == '__main__':
    unittest.main()
