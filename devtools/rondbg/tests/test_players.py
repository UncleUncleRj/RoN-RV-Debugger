"""The players roster (state and the viewer) and start's solo option, against fake game memory."""
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
import leaderdata  # noqa: E402
from leaderdata import (AGE_KEY, LEADER_BLOCK, LEADERS_VA, LEAD_CITIES, LEAD_COUNTS, MIL_FIRST, MIL_TYPES,  # noqa: E402
                        RATE_KEY, TECH_KEY, TREASURY_KEY, UNITTYPES_REF)
from rondbg import build_parser, to_request  # noqa: E402
from symbols import Symbols  # noqa: E402
from viewer import ViewerServer  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)


class Memory:
    """Sparse memory: reads inside one region succeed, others raise MemoryError like Game.read."""
    def __init__(self):
        self.regions = []

    def put(self, addr, data):
        self.regions.append((addr, bytes(data)))

    def read(self, addr, n):
        for a, d in self.regions:
            if a <= addr and addr + n <= a + len(d):
                return d[addr - a:addr - a + n]
        raise MemoryError('unreadable 0x%X' % addr)


def match_memory(team_game=None):
    """Leader 0: a human Chinese player (tribe 2) in the Medieval Age with 3 cities, 9 military units
    (7 + 2; the 5 of the civilian type 0 do not count), Library lines 1, 2, 3, 0 and score 1234. Leader 1 has no
    player; with team_game True or False it is a player allied both ways with leader 0, score 3001, whose encoded
    block cannot be read, and the game's team-game bit is set or clear."""
    m = Memory()
    head = bytearray(LEAD_CITIES + 4)
    struct.pack_into('<I', head, 0, 0x5)                 # exists, human
    struct.pack_into('<I', head, 0xC, 2)                 # tribe
    struct.pack_into('<i', head, LEAD_CITIES, 3)
    struct.pack_into('<i', head, leaderdata.LEAD_SCORE, 1234)  # LeaderData::score, plain
    if team_game is not None:
        struct.pack_into('<i', head, leaderdata.LEAD_DIPLOS + 4 * 1, leaderdata.ALLIANCE)
        other = bytearray(LEAD_CITIES + 4)
        struct.pack_into('<I', other, 0, 0x1)
        struct.pack_into('<i', other, leaderdata.LEAD_SCORE, 3001)
        struct.pack_into('<i', other, leaderdata.LEAD_DIPLOS, leaderdata.ALLIANCE)
        m.put(LEADERS_VA + leaderdata.LEADER_BYTES, other)
        m.put(leaderdata.GAMEC_REF, struct.pack('<I', 0x600000))
        m.put(0x600000 + leaderdata.GAME_STYLE, b'\x00')
        m.put(0x600000 + leaderdata.GAME_TEAM_GAME, bytes([0x80 if team_game else 0]))
    m.put(LEADERS_VA, head)
    m.put(LEADERS_VA + LEADER_BLOCK, struct.pack('<I', 0x100000))
    counts = [0] * MIL_TYPES
    counts[0], counts[1], counts[2] = 5, 7, 2
    m.put(LEADERS_VA + LEAD_COUNTS, struct.pack('<%dH' % MIL_TYPES, *counts))
    blk = bytearray(0xF8)
    struct.pack_into('<I', blk, 0, 500 ^ TREASURY_KEY)
    struct.pack_into('<I', blk, 4, (-3 & 0xFFFFFFFF) ^ TREASURY_KEY)
    for r in range(2, 6):
        struct.pack_into('<I', blk, 4 * r, 0 ^ TREASURY_KEY)
    struct.pack_into('<I', blk, 0x64, (40 * 16) ^ RATE_KEY)
    for r in range(1, 6):
        struct.pack_into('<I', blk, 0x64 + 4 * r, 0 ^ RATE_KEY)
    struct.pack_into('<I', blk, 0x18, 0x5A5A1234)        # LeaderDataEncrypt::leftover, not the score
    struct.pack_into('<I', blk, 0xDC, 2 ^ AGE_KEY)
    for i, v in enumerate((1, 2, 3, 0)):
        struct.pack_into('<I', blk, 0xE8 + 4 * i, v ^ TECH_KEY)
    m.put(0x100000, blk)
    pops = bytearray(leaderdata.LEAD_POP + 4 - leaderdata.LEAD_POP_CAP)           # LeaderData::pop_cap 50, the population 48
    struct.pack_into('<i', pops, 0, 50)
    struct.pack_into('<i', pops, leaderdata.LEAD_POP - leaderdata.LEAD_POP_CAP, 48)
    m.put(LEADERS_VA + leaderdata.LEAD_POP_CAP, pops)
    m.put(LEADERS_VA + leaderdata.LEADER_BYTES, bytes(LEAD_CITIES + 4))   # leader 1: flags 0
    # the unit-type list: entry 50 + i is type i of the military walk; type 0 is civilian (category 5)
    m.put(UNITTYPES_REF, struct.pack('<I', 0x200000))
    m.put(0x200000 + 0x10, struct.pack('<I', 0x300000))
    m.put(0x300000 + 4 * MIL_FIRST, struct.pack('<%dI' % MIL_TYPES, *[0x500000 + 0x20 * i for i in range(MIL_TYPES)]))
    for i in range(MIL_TYPES):
        m.put(0x500000 + 0x20 * i + 0x14, struct.pack('<i', 5 if i == 0 else 1))
    return m


class FakeGame:
    def __init__(self, mem):
        self.read = mem.read
        self.base = 0x400000
        self.pid = 7
        self.run = 'run-1'

    def ctx(self):
        return None         # the setup's player slots are then unreadable: names stay None


class PlayersTest(unittest.TestCase):
    def test_players_from_memory(self):
        d = Daemon(sym=S, types=P)
        with mock.patch.object(Daemon, '_nation_names', staticmethod(lambda: ['Random', 'Aztecs', 'Chinese'])):
            out = d.players(FakeGame(match_memory()))
        self.assertEqual(len(out), 1)
        p = out[0]
        self.assertEqual((p['player'], p['nation'], p['human'], p['defeated'], p['age']),
                         (1, 'Chinese', True, False, 'Medieval'))
        self.assertEqual((p['cities'], p['military']), (3, 9))
        self.assertEqual((p['pop'], p['pop_cap']), (48, 50))
        self.assertEqual(p['techs'], {'military': 1, 'civic': 2, 'commerce': 3, 'science': 0})
        self.assertEqual((p['treasury']['food'], p['treasury']['timber'], p['rate']['food']), (500, -3, 40))
        self.assertIsNone(p['name'])
        self.assertEqual((p['score'], p['team_score']), (1234, None))   # the leader record's score; no team game

    def test_team_score_in_a_team_game(self):
        """get_team_score: the average of the player's and its allies' scores in a team game, an ally whose
        encoded block cannot be read counting too; outside a team game no team score."""
        d = Daemon(sym=S, types=P)
        with mock.patch.object(Daemon, '_nation_names', staticmethod(lambda: ['Random', 'Aztecs', 'Chinese'])):
            team = d.players(FakeGame(match_memory(team_game=True)))
            alone = d.players(FakeGame(match_memory(team_game=False)))
        self.assertEqual((team[0]['score'], team[0]['team_score']), (1234, (1234 + 3001) // 2))
        self.assertEqual((alone[0]['score'], alone[0]['team_score']), (1234, None))
        self.assertEqual(leaderdata.score_text(team[0]), 'score 1234 (team 2117)')
        self.assertEqual(leaderdata.score_text(alone[0]), 'score 1234')

    def test_you_is_the_leader_of_your_setup_slot(self):
        """Colours not in seat order (live, a Random Quick Match): console.play 0 is setup slot 0, whose
        Player::who is 3, so you are leader 3, player 4, not player 1."""
        m = match_memory()
        head = m.read(LEADERS_VA, LEAD_CITIES + 4)
        m.put(LEADERS_VA + 3 * leaderdata.LEADER_BYTES, head)                     # leader 3: a copy of leader 0
        m.put(LEADERS_VA + 3 * leaderdata.LEADER_BYTES + LEADER_BLOCK, struct.pack('<I', 0x100000))
        m.put(LEADERS_VA + 3 * leaderdata.LEADER_BYTES + LEAD_COUNTS, m.read(LEADERS_VA + LEAD_COUNTS, 2 * MIL_TYPES))
        slots = bytearray(8 * leaderdata.PLAYER_BYTES)
        for n, who in enumerate((3, 6, 2, 5, 0, 1, 4, 7)):
            slots[n * leaderdata.PLAYER_BYTES + leaderdata.PLAYER_WHO] = who
        m.put(0x700000, slots)
        numbers = {'MiscAccess::console.play': 0}

        class At:
            addr = 0x700000
        d = Daemon(sym=S, types=P)
        with mock.patch('paths.read_number', lambda ctx, path: numbers[path]), \
                mock.patch('paths.evaluate', lambda ctx, path: At), \
                mock.patch.object(Daemon, '_nation_names', staticmethod(lambda: ['Random', 'Aztecs', 'Chinese'])):
            g = FakeGame(m)
            self.assertEqual(d._seat(g), (0, 3))
            self.assertEqual(d._me(g), 4)
            rows = d.players(g)
            self.assertEqual([(r['player'], r['you']) for r in rows], [(1, False), (4, True)])
            numbers['MiscAccess::console.play'] = 2                         # slot 2 names leader 2
            self.assertEqual(d._me(g), 3)
            numbers['MiscAccess::console.play'] = 9
            with self.assertRaises(RuntimeError):
                d._me(g)
            self.assertFalse(any(r['you'] for r in d.players(g)))             # unreadable: nobody is you

    def test_slot_team_and_colour_follow_the_setup_rows(self):
        """The strip's seat is the lobby row, not the colour: row 0 (the agent) plays colour 3 on Team 2, row 1
        plays colour 0 with no team; each colour comes from the team_colors record of its who byte."""
        m = match_memory()
        head = m.read(LEADERS_VA, LEAD_CITIES + 4)
        m.put(LEADERS_VA + 3 * leaderdata.LEADER_BYTES, head)
        m.put(LEADERS_VA + 3 * leaderdata.LEADER_BYTES + LEADER_BLOCK, struct.pack('<I', 0x100000))
        m.put(LEADERS_VA + 3 * leaderdata.LEADER_BYTES + LEAD_COUNTS, m.read(LEADERS_VA + LEAD_COUNTS, 2 * MIL_TYPES))
        slots = bytearray(8 * leaderdata.PLAYER_BYTES)
        for n, (who, team) in enumerate(((3, 1), (0, 8))):
            o = n * leaderdata.PLAYER_BYTES
            struct.pack_into('<H', slots, o + leaderdata.PLAYER_FLAGS, 1)
            slots[o + leaderdata.PLAYER_WHO], slots[o + leaderdata.PLAYER_TEAM] = who, team
        slots[2 * leaderdata.PLAYER_BYTES + leaderdata.PLAYER_WHO] = 0                  # row 2: not live (flags 0)
        m.put(0x700000, slots)
        table = bytearray(8 * leaderdata.TEAM_COLOR_BYTES)
        for who, rgb in ((0, (255, 0, 0)), (3, (0, 208, 0)), (6, (255, 255, 255))):
            o = who * leaderdata.TEAM_COLOR_BYTES + leaderdata.TEAM_COLOR_IFACE
            table[o:o + 3] = bytes(rgb)
        m.put(leaderdata.TEAM_COLORS_VA, table)
        m.put(LEADERS_VA + 3 * leaderdata.LEADER_BYTES + leaderdata.LEAD_TEAM_COLOR, bytes([3]))   # leader 3 wears colour 3
        # leader 0's team_color byte is unreadable here: its colour falls back to its who, record 0

        class At:
            addr = 0x700000
        d = Daemon(sym=S, types=P)
        with mock.patch('paths.read_number', lambda ctx, path: 0), \
                mock.patch('paths.evaluate', lambda ctx, path: At), \
                mock.patch('paths.string_text', lambda ctx, addr, n: None), \
                mock.patch.object(Daemon, '_nation_names', staticmethod(lambda: ['Random', 'Aztecs', 'Chinese'])):
            rows = d.players(FakeGame(m))
            shared = d.players(FakeGame(m), shared=True)
        self.assertEqual([(r['player'], r['slot'], r['team'], r['colour'], r['tribe'], r['you']) for r in rows],
                         [(1, 2, 0, '#ff0000', 2, False), (4, 1, 2, '#00d000', 2, True)])
        self.assertEqual([(r['slot'], r['team'], r['colour'], r['tribe']) for r in shared if r.get('shared')],
                         [(2, 0, '#ff0000', 2)])                         # public: slot, team, colour, flag
        # a scenario's own colour: LeaderData::team_color 6 wins over the who byte
        m.regions.insert(0, (LEADERS_VA + 3 * leaderdata.LEADER_BYTES + leaderdata.LEAD_TEAM_COLOR, bytes([6])))
        with mock.patch('paths.read_number', lambda ctx, path: 0), \
                mock.patch('paths.evaluate', lambda ctx, path: At), \
                mock.patch('paths.string_text', lambda ctx, addr, n: None), \
                mock.patch.object(Daemon, '_nation_names', staticmethod(lambda: ['Random', 'Aztecs', 'Chinese'])):
            self.assertEqual([r['colour'] for r in Daemon(sym=S, types=P).players(FakeGame(m))], ['#ff0000', '#ffffff'])

    def test_unreadable_setup_rows_leave_slot_and_team_unknown(self):
        d = Daemon(sym=S, types=P)
        with mock.patch.object(Daemon, '_nation_names', staticmethod(lambda: ['Random', 'Aztecs', 'Chinese'])):
            p = d.players(FakeGame(match_memory()))[0]
        self.assertEqual((p['slot'], p['team'], p['colour']), (None, None, None))


class TeamScoresTest(unittest.TestCase):
    """leaderdata.team_scores against LeaderData::get_team_score: who counts as a team-mate during a match."""
    @staticmethod
    def diplos(**allied):
        d = [1] * 8
        for k in allied:
            d[int(k[1:])] = leaderdata.ALLIANCE
        return d

    def test_not_a_team_game_is_the_own_score(self):
        leaders = {0: (1, 100, self.diplos(p1=1)), 1: (1, 300, self.diplos(p0=1))}
        self.assertEqual(leaderdata.team_scores(leaders, False), {0: 100, 1: 300})

    def test_alliance_both_ways_counts_one_way_does_not(self):
        leaders = {0: (1, 100, self.diplos(p1=1, p2=1)), 1: (1, 300, self.diplos(p0=1)), 2: (1, 50, self.diplos())}
        self.assertEqual(leaderdata.team_scores(leaders, True), {0: 200, 1: 200, 2: 50})

    def test_a_leader_out_of_play_does_not_count(self):
        leaders = {0: (1, 100, self.diplos(p1=1)), 1: (0, 300, self.diplos(p0=1))}
        self.assertEqual(leaderdata.team_scores(leaders, True)[0], 100)

    def test_no_team_slot_in_team_diplomacy_is_on_nobodys_team(self):
        leaders = {0: (1, 100, self.diplos(p1=1)), 1: (1, 300, self.diplos(p0=1))}
        self.assertEqual(leaderdata.team_scores(leaders, True, no_team={1}), {0: 100, 1: 300})

    def test_the_average_rounds_toward_zero(self):
        leaders = {0: (1, -5, self.diplos(p1=1)), 1: (1, 2, self.diplos(p0=1))}
        self.assertEqual(leaderdata.team_scores(leaders, True), {0: -1, 1: -1})


class SoloTest(unittest.TestCase):
    def start(self, args, keep=None):
        d = Daemon(sym=S, types=P)
        if keep is not None:
            keep.append(d)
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
        return d.handle({'op': 'start', 'args': args}), seen

    def test_solo_sets_one_player(self):
        keep = []
        rep, seen = self.start({'solo': True}, keep)
        self.assertTrue(rep['ok'], rep)
        self.assertTrue(seen['autostart_on'])
        self.assertEqual(seen['overrides'], {'numberofplayers': '0', 'PLAYER0_NAME': 'Agent Smith'})
        self.assertTrue(keep[0].last_start['autostart'])      # restart replays it as a match, not the menus
        self.assertTrue(keep[0].last_start['solo'])

    def test_solo_refuses_another_player_count(self):
        rep, seen = self.start({'solo': True, 'set': ['numberofplayers=2']})
        self.assertFalse(rep['ok'])
        self.assertIn('numberofplayers=0', rep['error'])
        self.assertEqual(seen, {})

    def test_agent_name_default_and_override(self):
        _rep, seen = self.start({'autostart': True})
        self.assertEqual(seen['overrides'], {'PLAYER0_NAME': 'Agent Smith'})
        _rep, seen = self.start({'autostart': True, 'set': ['player0_name=Neo']})
        self.assertEqual(seen['overrides'], {'player0_name': 'Neo'})
        _rep, seen = self.start({})                     # menus, no match: nothing written
        self.assertEqual(seen['overrides'], {})

    def test_cli(self):
        op, args, _t = to_request(build_parser().parse_args(['start', '--solo']))
        self.assertEqual((op, args['solo']), ('start', True))


class SnapshotTest(unittest.TestCase):
    def test_snapshot_carries_players_only_in_a_solo_match(self):
        class G:
            rpc = True
            mp = False

            def alive(self):
                return True

            def status(self):
                return {'playing': True, 'mp': self.mp, 'frame': 30}

        class D:
            hub = inbox = busy = last_start = None
            streams = 0
            game = G()

            def capture_status(self):
                return None

            def players(self, g, shared=False):
                return [{'player': 1, 'shared': shared}]
        v = ViewerServer.__new__(ViewerServer)
        v.daemon, v.port = D(), 1
        self.assertEqual(v.snapshot()['players'], [{'player': 1, 'shared': False}])
        self.assertFalse(v.snapshot()['online'])
        D.last_start = {'autostart': True}
        self.assertTrue(v.snapshot()['can_restart'])
        D.online = True                                     # online mode: the shared view, no restart
        snap = v.snapshot()
        self.assertTrue(snap['online'])
        self.assertEqual(snap['players'], [{'player': 1, 'shared': True}])
        self.assertFalse(snap['can_restart'])
        D.online = False
        D.game.mp = True
        self.assertEqual(v.snapshot()['players'], [{'player': 1, 'shared': True}])   # multiplayer: shared only


class SharedViewTest(unittest.TestCase):
    """In multiplayer the strip shows what the game shows every player (name, nation, age in the Diplomacy
    window, score in the score list); resources, army and research only for our own seat."""

    def test_others_keep_only_shared_fields(self):
        me = {'player': 1, 'leader': 0, 'name': 'Agent Smith', 'nation': 'Germans', 'human': True, 'you': True,
              'defeated': False, 'age': 'Modern', 'age_index': 6, 'score': 900, 'treasury': {'food': 5},
              'rate': {'food': 1}, 'cities': 2, 'military': 40, 'techs': {'military': 3}}
        them = dict(me, player=2, leader=1, name='Spoodermen', nation='Americans', you=False, score=15000)
        rows = leaderdata.shared_view([me, them])
        self.assertEqual(rows[0], me)                                   # our own seat: everything
        self.assertEqual(set(rows[1]), {'player', 'leader', 'slot', 'team', 'colour', 'tribe', 'name', 'nation',
                                        'human', 'you', 'defeated', 'age', 'age_index', 'score', 'team_score',
                                    'shared'})
        self.assertTrue(rows[1]['shared'])
        self.assertEqual(rows[1]['score'], 15000)
        self.assertNotIn('shared', rows[0])


if __name__ == '__main__':
    unittest.main()
