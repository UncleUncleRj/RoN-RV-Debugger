"""A team per player in a New battle: battle.py's checks and keys, the daemon's split of PLAYERn_TEAM off the
autostart keys and its restart pins, and hooks/battle-teams.js's hook run under node against a fake Game."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import battle  # noqa: E402
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from symbols import Symbols  # noqa: E402
from game import AGENT_SRC  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)
STYLES = battle.STOCK['gamestyles'].split(',')


def setup(style, *teams, **kw):
    return dict({'options': {'gamestyles': style}, 'seed': 7,
                 'players': [dict({'who': n}, **({'team': t} if t is not None else {})) for n, t in enumerate(teams)]},
                **kw)


def team_keys(sets):
    return [kv for kv in sets if '_TEAM=' in kv]


class StyleTest(unittest.TestCase):
    def setUp(self):
        self.cat = battle.catalog(b'', nations=['Greeks', 'Romans'])

    def test_every_stock_style_has_a_kind(self):
        self.assertEqual(len(battle.TEAM_KIND), len(STYLES))
        ts = self.cat['team_styles']
        self.assertEqual({s for s in STYLES if ts[s]['kind'] == 'none'},
                         {'Diplomacy', 'Survival of the Fittest', 'Assassin!', 'Cooperative Diplomacy',
                          'Cooperative Survival'})
        self.assertEqual(ts['Barbarians at the Gates!'], {'kind': 'fixed', 'fixed': {'agent': '1', 'computers': '2'}})
        self.assertEqual(ts['Teams of 2']['choices'], ['Random', '1', '2', '3', '4'])
        for s in ('Team Diplomacy', 'Custom Diplomacy', 'Custom Teams'):
            self.assertEqual(ts[s]['choices'][-1], 'None', s)
        self.assertNotIn('None', ts['Cooperative Teams']['choices'])
        self.assertTrue(all(p['team'] == 'Random' for p in self.cat['players']))

    def test_unknown_style_counts_as_no_teams(self):
        self.assertEqual(battle.team_style({'gamestyles': ['A']}, 'B'), {'kind': 'none'})
        self.assertEqual(battle.team_style({'gamestyles': STYLES + ['Extra']}, 'Extra'), {'kind': 'none'})


class OverridesTest(unittest.TestCase):
    def setUp(self):
        self.cat = battle.catalog(b'', nations=['Greeks', 'Romans'])

    def test_picked_teams_become_keys(self):
        sets, s = battle.overrides(setup('Teams of 2', '1', 2, None, 'random'), self.cat)
        self.assertEqual(team_keys(sets), ['PLAYER0_TEAM=1', 'PLAYER1_TEAM=2', 'PLAYER2_TEAM=Random',
                                           'PLAYER3_TEAM=Random'])
        self.assertEqual(s['teams'], ['1', '2', 'Random', 'Random'])
        self.assertIn('team 1', s['text'])
        self.assertIn('random team', s['text'])

    def test_none_only_where_offered(self):
        sets, _ = battle.overrides(setup('Custom Teams', '1', 'none', '1'), self.cat)
        self.assertIn('PLAYER1_TEAM=None', sets)
        with self.assertRaises(ValueError) as cm:
            battle.overrides(setup('Teams of 3', '1', 'None'), self.cat)
        self.assertIn('the team must be Random, 1, 2, 3 or 4', str(cm.exception))
        with self.assertRaises(ValueError):
            battle.overrides(setup('Teams of 2', '5', '1'), self.cat)

    def test_one_side_refused(self):
        for teams in (('2', '2', '2'), ('1', '1')):
            with self.assertRaises(ValueError) as cm:
                battle.overrides(setup('Custom Diplomacy', *teams), self.cat)
            self.assertIn('no enemy', str(cm.exception))
        battle.overrides(setup('Custom Diplomacy', '2', 'None'), self.cat)        # a lone player is a side
        battle.overrides(setup('Custom Diplomacy', 'None', 'None'), self.cat)     # everyone alone
        battle.overrides(setup('Teams of 2', '1', '1', 'Random'), self.cat)       # the game deals Random

    def test_no_keys_for_styles_without_picks(self):
        for style in ('Survival of the Fittest', 'Diplomacy', 'Barbarians at the Gates!', 'Cooperative Survival'):
            sets, s = battle.overrides(setup(style, '1', '1'), self.cat)         # teams sent anyway: ignored
            self.assertEqual(team_keys(sets), [], style)
            self.assertIsNone(s['teams'])
        _, s = battle.overrides(setup('Barbarians at the Gates!', None, None, None), self.cat)
        self.assertIn('Agent Smith (Random, team 1)', s['text'])
        self.assertIn('computer 3 (Random, team 2)', s['text'])

    def test_solo_has_no_teams(self):
        sets, s = battle.overrides(setup('Teams of 2', '1'), self.cat)
        self.assertEqual(team_keys(sets), [])

    def test_team_overrides_and_pins(self):
        teams, rest = battle.team_overrides({'player0_team': '1', 'PLAYER1_TEAM': 'random', 'PLAYER2_TEAM': 'None',
                                             'PLAYER3_TEAM': '4', 'PLAYER0_TRIBE': 'Greeks'})
        self.assertEqual(teams, {0: 0, 1: 5, 2: 8, 3: 3})
        self.assertEqual(rest, {'PLAYER0_TRIBE': 'Greeks'})
        for bad in ({'PLAYER0_TEAM': '0'}, {'PLAYER0_TEAM': 'blue'}):
            with self.assertRaises(ValueError):
                battle.team_overrides(bad)
        self.assertEqual(battle.team_overrides({'PLAYER8_TEAM': '1'})[0], {})    # not a slot: an ordinary key
        self.assertEqual(battle.team_pins([0, 3, 8, 5]), {'PLAYER0_TEAM': '1', 'PLAYER1_TEAM': '4',
                                                          'PLAYER2_TEAM': 'None'})


class DaemonTest(unittest.TestCase):
    def start(self, args):
        d = Daemon(sym=S, types=P)
        seen = {}

        class G:
            run = None
            pid = 1

            def start(self, **kw):
                seen.update(kw)
                return {'pid': 1, 'attempts': []}

            def needs_stop(self):
                return False
        d.new_game = G
        return d, d.handle({'op': 'start', 'args': args}), seen

    def test_team_keys_go_to_the_agent_not_the_file(self):
        d, rep, seen = self.start({'autostart': True, 'set': ['PLAYER0_TEAM=2', 'PLAYER1_TEAM=Random',
                                                              'PLAYER1_TRIBE=Greeks']})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual(seen['teams'], {0: 1, 1: 5})
        self.assertFalse(any('TEAM' in k.upper() for k in seen['overrides']), seen['overrides'])
        self.assertIn('PLAYER0_TEAM=2', d.last_start['set'])                # restart replays them
        self.assertTrue(any('player 1 team 2, player 2 random' in ln for ln in rep['data']['lines']))

    def test_teams_need_autostart(self):
        _d, rep, _seen = self.start({'set': ['PLAYER0_TEAM=1']})
        self.assertFalse(rep['ok'])
        self.assertIn('autostart', rep['error'])

    def test_no_teams_by_default(self):
        _d, rep, seen = self.start({'autostart': True})
        self.assertEqual(seen['teams'], {})


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentHookTest(unittest.TestCase):
    def test_hook_writes_once_and_reports(self):
        src = AGENT_SRC
        begin, end = src.index(BLOCK_BEGIN), src.index(BLOCK_END)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'teams_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r['armed'], {'armed': 3})
        self.assertEqual(r['target'], 0x00589BB0)
        self.assertEqual(r['bytes'], [0, 5, 8, 8, 8, 8, 8, 8])                # slot 2 left at none, 3+ unused
        self.assertEqual(r['second'], 3)                                      # a later match is left alone
        self.assertEqual(r['logs'][0], 'teams written at the match start: player 1 team 1, player 2 random, '
                                       'player 3 none')
        # the game dealt slot 2 (Random) to team 2 before onLeave
        self.assertEqual(r['logs'][1], 'teams as the match starts: player 1 team 1, player 2 team 2, '
                                       'player 3 none; num_teams 2, num_sides 3')
        self.assertEqual(len(r['logs']), 2)


BLOCK_BEGIN = '// ---- Battle teams'
BLOCK_END = '// ---- end of Battle teams'

# the Battle teams block of hooks/battle-teams.js with the agent's globals stubbed: a Game as a byte array,
# Interceptor.attach recording the callbacks
HARNESS = r'''
const keep = [];
const logs = [];
function send(m) { if (m.type === 'log') logs.push(m.text); }
function frame() { return 0; }
function va(x) { return x; }
function ptrAt(buf, off) {
  const dv = new DataView(buf.buffer);
  return {
    add(n) { return ptrAt(buf, off + n); },
    readU8() { return buf[off]; }, writeU8(v) { buf[off] = v; },
    readS8() { return dv.getInt8(off); }, readS32() { return dv.getInt32(off, true); },
  };
}
let attached = null;
const Interceptor = {attach(target, cb) { attached = {target: target, cb: cb}; return {}; }};
/*BLOCK*/
const mem = new Uint8Array(0x800);
for (let n = 0; n < 8; n++) mem[0x78 + n * 0x8c] = 8;           // GameInfo::init: every team NO_TEAM
for (let n = 0; n < 3; n++) mem[0x74 + n * 0x8c] = 1;           // three players in the game
const game = ptrAt(mem, 0);
const out = {armed: teamsArm({initRules: 0x00589BB0, teams: [[0, 0], [1, 5], [2, 8], [9, 1]]})};
out.target = attached.target;
const call = {context: {ecx: game}};
attached.cb.onEnter.call(call);
out.bytes = [...Array(8).keys()].map((n) => mem[0x78 + n * 0x8c]);
mem[0x78 + 0x8c] = 1;                                           // Game::init_teams deals the Random one
new DataView(mem.buffer).setInt32(0x6a4, 2, true);
new DataView(mem.buffer).setInt32(0x6a8, 3, true);
attached.cb.onLeave.call(call);
mem[0x78] = 3;                                                  // a second match's own setup
const again = {context: {ecx: game}};
attached.cb.onEnter.call(again);
attached.cb.onLeave.call(again);
out.second = mem[0x78];
out.logs = logs;
console.log(JSON.stringify(out));
'''


if __name__ == '__main__':
    unittest.main()
