"""The leader records and setup rows as the engine keeps them, and the pure arithmetic over them.

The offsets, keys and addresses of LeaderData, its encoded block, GameInfo's player rows and the team colours, as
the Engine Atlas documents them (players.html "The leader record" and "The encoded block", victory.html#score for
the team score), and functions that read no game memory: the team score, the population-cap line, the income per
minute, the setup row of a leader and the multiplayer view of the player rows. The op mixins (playerops, orderops,
typeops, unitops, sessioninfoops, waitops) and sight.py use them; the tests check them without a game.
"""
import struct

# Engine Atlas facts used here (players.html "The leader record" and "The encoded block", hotkeys.html)
LEADERS_VA, LEADER_BYTES, LEADER_BLOCK = 0x00E3A390, 0x6EEC, 0x6EB8
TREASURY_KEY, RATE_KEY, AGE_KEY = 0x8221, 0x872, 0x62766
RES = ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')
AGES = ('Ancient', 'Classical', 'Medieval', 'Gunpowder', 'Enlightenment', 'Industrial', 'Modern', 'Information')
TECH_LINES, TECH_OFF, TECH_KEY = ('military', 'civic', 'commerce', 'science'), 0xE8, 0x63187   # block +0xE8..
# LeaderData (rise.pdb): +0x0 flags (1 exists, 4 human, 0x40 defeated), +0xC tribe, +0x3F8 city_num (what the
# script function num_cities returns, 0x009E92F0). Military units as ScenarioFuncSet::num_military_units
# (0x009E9EF0) counts them: the words at leader+0x5762 + 2i for 0x160 unit types, the i-th type being entry
# 50 + i of the unit-type list ([[0x00C061FC] + 0x10]), skipping types whose category (TypeData::cat, +0x14) is 5.
LEAD_FLAGS, LEAD_TRIBE, LEAD_CITIES, LEAD_COUNTS = 0x0, 0xC, 0x3F8, 0x5762
LEAD_POP_CAP, LEAD_POP = 0x7E4, 0x940    # LeaderData::pop_cap, the population (plain ints; check_population)
# LeaderData::score (+0x18, a plain int Leader::compute_score sums every tenth frame; ScenarioFuncSet::score reads it)
# and diplos[8] (+0x74: 2 = alliance). Game::is_team_game is game+0x820 bit 7; GameInfo style byte game+0x24 (7 =
# Team Diplomacy, where LeaderData::is_team puts a no-team slot on nobody's team). Atlas victory.html#score.
LEAD_SCORE, LEAD_DIPLOS, ALLIANCE = 0x18, 0x74, 2
GAME_TEAM_GAME, GAME_STYLE, STYLE_TEAM_DIPLOMACY, NO_TEAM = 0x820, 0x24, 7, 8


def team_scores(leaders, team_game, no_team=()):
    """LeaderData::get_team_score (0x006D6520) for each leader. leaders: {who: (flags, score, diplos[8])}. Outside a
    team game a player's own score; in one the average, rounded toward zero, of the scores of the player and every
    leader in play (flags & 1) on its team. During a match LeaderData::is_team answers with is_ally: alliance both
    ways. no_team: in Team Diplomacy the leaders whose slot has no team, who are on nobody's team."""
    out = {}
    for who, (_, own, diplos) in leaders.items():
        if not team_game:
            out[who] = own
            continue
        total, n = 0, 0
        for other, (flags, score, theirs) in leaders.items():
            mate = other == who or (flags & 1 and who not in no_team and other not in no_team
                                    and diplos[other] == ALLIANCE and theirs[who] == ALLIANCE)
            if mate:
                total, n = total + score, n + 1
        q = abs(total) // max(n, 1)
        out[who] = -q if total < 0 else q
    return out


# the game's population limit: GameInfo::pop_limit (game+0x31) indexes pop_limits (its data pointer at 0x00E80030,
# 0x58-byte entries, the number at +0x3C), as Build::do_queue and Leader::end_process read it
POP_LIMIT_INDEX, POP_LIMITS_DATA, POP_LIMIT_BYTES, POP_LIMIT_VALUE = 0x31, 0x00E80030, 0x58, 0x3C


def cap_line(pop, cap, game_max=None):
    """The train reply's line at the population cap, or None below it."""
    if not cap or pop is None or pop < cap:
        return None
    if game_max is not None and cap >= game_max:
        return ("  at the population cap (%d of %d), the game's population limit: nothing more trains; "
                'the order stays queued' % (pop, cap))
    return ('  at the population cap (%d of %d): nothing trains until it rises (Military research at the Library); '
            'the order stays queued' % (pop, cap))


UNITTYPES_REF, MIL_FIRST, MIL_TYPES, CAT_CIVIL = 0x00C061FC, 50, 0x160, 5
GAME_PLAYERS, PLAYER_BYTES, PLAYER_FLAGS, PLAYER_WHO, PLAYER_NAME = 'game.info.player', 0x8C, 0x30, 0x33, 0x40
PLAYER_TEAM, TEAMS = 0x34, 4        # Player::team: TeamIndex TEAM_1..TEAM_4 = 0..3, NO_TEAM 8 (Atlas diplomacy.html#teams)
# team_colors (TeamColors, 0x00E39CE0): TeamColor records of 0x64 bytes, one per colour (Atlas rendering.html); a
# leader's colour is LeaderData::team_color (+0x6928), which Setup::build_game sets to the leader index, Player::who
# (Leader::init(who, tribe, who) at 0x005ACEF7), and a scenario may set otherwise. The setup screen draws a row's
# swatch from record [who] with TeamColor::get_iface (0x005C545C), whose plain value is the Color iface (+0x40:
# red, green, blue bytes). TeamColors::init fills the table, alternatecolors.xml included.
TEAM_COLORS_VA, TEAM_COLOR_BYTES, TEAM_COLOR_IFACE, LEAD_TEAM_COLOR = 0x00E39CE0, 0x64, 0x40, 0x6928


# What the game shows every player about the others: name and nation, human, agent or computer, defeated, the age (the
# Diplomacy window, IFaceDiplo::draw_player_area -> draw_player_age, no multiplayer test) and the score and team score
# (the score list, StatWin::setup_normal_entries). Resources, cities, army and research only for our own seat.
SHARED_FIELDS = ('player', 'leader', 'slot', 'team', 'colour', 'tribe', 'name', 'nation', 'human', 'you', 'defeated',
                 'age', 'age_index', 'score', 'team_score')


def score_text(p):
    """'score N', with the team score in a team game: 'score N (team M)'."""
    t = p.get('team_score')
    return 'score %s' % p.get('score') + (' (team %s)' % t if t is not None else '')


# income per minute (docs/research/buttons.md, "Income per minute": Options::describe's resource tooltip)
INCOME_OFF, INCOME_KEY = 0x94, 0x90236          # LeaderData::income_get: the stock block +0x94 + 4r, xor 0x90236
GATHER_RATE_OFF = 0x27C                          # Constants +0x27C GATHER_RATE (frames): the gather period
CONSTANTS_REF, GAMEC_REF = 0x00C061E4, 0x00C061E8   # GameAccessConst::constantsc, gamec (pointers)
GAME_SPEED_OFF = 0x2F                            # Game +0x2F: the game speed byte the tooltip reads for knowledge
GATHER_HANDICAP, TURBO_RESOURCES = 0x006D66A0, 0x0043ECB0   # LeaderData::get_gather_handicap, Game::is_turbo_resources


def income_per_minute(word, gather_rate, handicap, turbo, speed, r):
    """The tooltip's "+N every S seconds" as a per-minute number, in the game's own integer arithmetic: N =
    (word + 8) >> 4 (rounded sixteenths); S = GATHER_RATE / 15 * 100 / (handicap + 100), 2/3 of that under turbo
    resources, and for knowledge (r = 3) times 4/3 at game speed 5..6 or 2 at 7 and above. None when S is 0."""
    def idiv(a, b):
        q = abs(a) // abs(b)
        return q if (a >= 0) == (b > 0) else -q
    if handicap + 100 == 0:
        return None
    period = idiv(idiv(gather_rate, 15) * 100, handicap + 100)
    if turbo:
        period = idiv(period * 2, 3)
    if r == 3 and 1 < speed and 4 < speed:
        period = idiv(period * 4, 3) if speed < 7 else period * 2
    if period <= 0:
        return None
    n = idiv(word + 8, 16)                      # the tooltip's (x + 8) / 16, truncated as C does
    return round(n * 60 / period)


def treasury_line(p):
    """'food 100 (+180/min)  timber 50': the stock, and the income per minute where it is not 0."""
    per = p.get('per_min') or {}
    return '  '.join('%s %d%s' % (k, v, ' (+%d/min)' % per[k] if per.get(k) else '')
                     for k, v in p['treasury'].items())


def setup_row(slots, who):
    """The setup row (GameInfo::player index from 0: the player's slot in the lobby) that plays leader who: the
    first live row whose who byte names it, as LeaderData::get_name finds it (two rows sharing a nation: the
    first). None when no row does or the rows are unreadable."""
    if not slots:
        return None
    for n in range(min(8, len(slots) // PLAYER_BYTES)):
        o = n * PLAYER_BYTES
        flags = struct.unpack_from('<H', slots, o + PLAYER_FLAGS)[0]
        if flags & 1 and not flags & 0x50 and slots[o + PLAYER_WHO] == who:
            return n
    return None


def shared_view(rows):
    """players() rows as a multiplayer game shares them: our own seat whole, the others' public fields only."""
    return [r if r.get('you') else dict({k: r.get(k) for k in SHARED_FIELDS}, shared=True) for r in rows]
