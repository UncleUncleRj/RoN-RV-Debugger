"""Battle diplomacy and the leader commands by Wire (docs/research/wire-diplomacy.md; Atlas re/diplomacy.html #stances,
#deals, #computer, re/sync.html#commands).

The read (`diplomacy`): what the player's own Diplomacy panel shows (IFaceDiplo::update_visibility 0x008004F0): every
player it lists (LEADER_VALID and LEADER_ACTIVE, or the match decided, or LeaderData::defeat_type 6 or 7), your stance
with each one you have met (LeaderData::treaties[x] & 1; the panel greys out the others and those with & 4), their
chat state with you, and the deal on the table with each (the pair of Diplomacy records, leaders[a].dip[b]: who has
agreed, the treaty, the goods each side gives, the joint attacks). With Matrix Vision on it adds the stances
between the other players, marked as engine knowledge; with it off nothing about a pair you are not in.

The verbs (`diplomacy VERB PLAYER ...`): each a player command through the CommandPackage, the same bytes the
interface sends (CommandManager::issue_*, first argument your leader record, whose LeaderData::who is the sender),
on the game thread by the agent's 'diplo' job (hooks/diplomacy.js); never the confirm pop-up
(Options::do_declare_war) or any other window. Refused in one line before anything is sent when the player could not
do it: the checks Options::do_declare_war, IFaceDiplo / IFaceDiploNeg::update_visibility and Leader::action_respond
make, read from outside; the few that need a game function (Game::teams_locked, LeaderData::is_neutral,
LeaderData::afford_dow, Game::war_allowed) run in the job just before the commands.

- war P: issue_declare(P, 0) (Options::exec OPTION_DECLARE's path, no pop-up)
- cancel-alliance P: issue_declare(P, 1)
- propose P [--peace | --alliance] [--give RES=N ...] [--ask RES=N ...] [--attack Q ...]: the terms (issue_treaty,
  issue_tribute, issue_demand_tribute, issue_propose_attack), then issue_accept, which is the window's Propose
  button: one job, one package, one turn. A proposal with gifts only executes at once (Leader::action_respond: a deal
  that asks nothing of the other side).
- accept P / reject P: answer P's proposal (CommandManager::issue_accept, not LeaderOut's, which toggles into a reject
  when we have agreed already; issue_reject)
- withdraw P: issue_clear_all (every term on the table with P gone, both agreements undone, escrow refunded)

The leader commands as order verbs (orderops.py op_order): signal X Y (LeaderOut::issue_ping: its flood check, then
CommandManager::issue_ping) and rename (CommandManager::issue_rename_city on one of your buildings: its city takes
the name; never the rename pop-up).

Players here are numbered from 1, as units and state count them; the records are indexed by the leader (from 0).
"""
import struct

from orders import (CHECK_ACCEPT, COMMAND_MANAGER, COST_FNS, LEADER_BYTES, LEADERS_VA, PACKAGE_MAX, PACKAGE_SIZE,
                    RES_LETTERS, RES_NAMES, STOCK_KEY, STOCK_OFF, TYPES_REF, world_xy)

JOB = 'diplo'
JOB_MS = 5000

# -- LeaderData (rise.pdb) ---------------------------------------------------------------------------------------------
L_FLAGS, L_CHAT, L_DIPLOS, L_TREATIES = 0x0, 0x54, 0x74, 0x94      # leader_flags, chat_status[8], diplos[8], treaties[8]
L_BROKE, L_DEMANDED = 0x2B0, 0x334                                 # broke_alliance[8] (a frame), tribute_demanded[8]
L_DEFEAT = 0x7DC                                                   # defeat_type
HEAD = L_DEMANDED + 0x20                                           # bytes read from a leader's start
DIP_OFF, DIP_BYTES = 0x692C, 0x5C                                  # dip: Diplomacy[8]
D_AGREE, D_TREATY, D_OFFERS, D_ATTACKS = 0x0, 0x8, 0xC, 0x3C       # agree, treaty, offers int[6], attacks int[8]
LEADER_VALID, LEADER_ACTIVE, LEADER_HUMAN = 1, 2, 4                # LeaderFlagIndex
CONTACT, NO_TALK = 1, 4                                            # treaties[x]: met; the panel greys the player out
WAR, PEACE, ALLIANCE = 0, 1, 2                                     # diplos values (Atlas #stances)
STANCES = {WAR: 'war', PEACE: 'peace', ALLIANCE: 'alliance'}
TREATIES = {1: 'peace', 2: 'alliance'}                             # Diplomacy::treaty (-1 none)
# your chat setting toward a player (chat_status, the panel's chat button; Atlas hud.html#chat-states)
CHAT_STATES = {1: 'your chat and signals do not reach them',
               2: 'your chat and signals do not reach them, and theirs are hidden from you'}
KNOWLEDGE = 3                                                      # the window never lists knowledge for tribute

# -- the game -----------------------------------------------------------------------------------------------------------
GAMEC_REF = 0x00C061E8              # GameAccessConst::gamec (a pointer)
G_FLAGS = 0x820                     # byte: 0x04 multiplayer, 0x10 a replay plays, 0x40 the match is decided
G_SCENARIO = (0x821, 0x10, 0x822, 0x02)  # either bit: a scenario or campaign (do_declare_war reads war_blocked then)
G_FRAME = 0x550
G_PLAYERS, PLAYER_BYTES = 0x74, 0x8C    # Player::flags (word) of setup slot i: game + 0x74 + i * 0x8C
P_VALID, P_WON, P_OUT = 0x1, 0x100, 0xD0     # PLAYER_VALID, WON; DROPPED | RESIGNED | DEFEATED
DECIDED = 0x40
CONSTANTS_REF, ALLY_TO_WAR_DELAY = 0x00C061E4, 0xCF8   # GameAccessConst::constantsc; frames after a broken alliance
WAR_BLOCKED = 0x00CC22A0            # ScenarioData::war_blocked[local * 8 + whom] (bytes)
DOW_TYPE = {0: 0x29C, 1: 0x2A4}     # the craft types "Declare War" / "Cancel Alliance" (+ whom): afford_dow's prices
FN = {'teams_locked': 0x00594880,   # Game::teams_locked (thiscall on the game): team style not 0, 8 or 11
      'is_neutral': 0x006EBAE0,     # LeaderData::is_neutral (thiscall on a leader): Team Diplomacy, no team
      'afford_dow': 0x006D5CE0,     # LeaderData::afford_dow(whom, cancel_alliance, int *short): 1 = can pay
      'war_allowed': 0x00594670}    # Game::war_allowed (thiscall on the game): the no-war-until age has passed
CITIES_VA = 0x00C09960              # cities: + 0x10 + 0x1C * who -> CityData * by city index (process_rename_city)
CITY_NAME = 0x90                    # CityData::name (String)
B_CITY = 0x72                       # a building's city index (short; Options::exec's rename case reads it)
OBJ_BUILDING = 0x20                 # object +8 flags: a building (process_rename_city renames only then)

# -- the commands (stock VAs; each checked against its disassembly: the command byte, add_command's length, ret) ------
ISSUE = {
    'treaty': (0x00942100, 0x25, 0x0D),          # (leader, whom, treaty): -1 none, 1 peace, 2 alliance
    'declare': (0x00942200, 0x26, 0x0D),         # (leader, whom, cancel_alliance)
    'clear_tributes': (0x00942300, 0x27, 0x09),  # (leader, whom)
    'clear_all': (0x00942400, 0x28, 0x09),       # (leader, whom)
    'accept': (0x00942500, 0x29, 0x09),          # (leader, whom): propose, or accept theirs
    'reject': (0x00942600, 0x2A, 0x09),          # (leader, whom)
    'tribute': (0x00942700, 0x2B, 0x11),         # (leader, whom, good, amount): a gift term
    'demand_tribute': (0x00942810, 0x2C, 0x11),  # (leader, whom, good, amount): a demand term
    'propose_attack': (0x00942920, 0x2D, 0x11),  # (leader, whom, whose, onoff)
}
PING = (0x006D3240, 0x32, 0x09)     # LeaderOut::issue_ping(x, y) on your leader: flood check (multiplayer only), then
                                    # CommandManager::issue_ping 0x00942AD0
RENAME = (0x009411D0, 0x4B, 0x35)   # CommandManager::issue_rename_city(who, ox, String const &): no leader record
NAME_MAX = 20                       # issue_rename_city copies at most 20 characters
STRING_SYMBOLS = ('string_wctor', 'string_default', 'string_dup')   # gametext.SYMBOLS: an owned String, as chat makes

VERBS = ('show', 'war', 'cancel-alliance', 'propose', 'accept', 'reject', 'withdraw', 'help', 'refuse')
ACTIONS = VERBS[1:-2]
ALLY_VERBS = VERBS[-2:]     # RON Revived's ally requests: answered as its panel does (allyask.py, diplomacyops.py _ally_answer)
ORDER_VERBS = ('signal', 'rename')  # the leader commands that act on the map or a building: order verbs

REFUSED = {
    'not_accepted': 'the game takes no commands now (CommandManager::check_accept_issue said no: a replay, or not '
                    'connected online)',
    'teams_locked': 'teams are locked in this game (Game::teams_locked): stances and deals change only with a neutral '
                    'player or, for goods, an ally',
    'afford': 'too few resources for it (LeaderData::afford_dow)',
    'no_war': 'war is not allowed yet in this game (Game::war_allowed: the no-war-until age has not passed)',
    'no_leader': 'that player is not in the match any more',
    'package_full': "this turn's command package stayed full (0x200 bytes): try again",
    'not_sent': 'the game did not send it',
    'flood': 'the game did not send it (its flood check: no chat or signal within 5 s of the last online; try again '
             'in a few seconds)',
    'size_mismatch': 'the package grew by a size no layout explains, so the command is not called sent',
}


# -- reading ------------------------------------------------------------------------------------------------------------
def _ints(b, off, n):
    """n signed dwords from offset off of bytes b, as a list."""
    return list(struct.unpack_from('<%di' % n, b, off))


def _u32(b, off=0):
    """The unsigned dword at offset off of bytes b."""
    return struct.unpack_from('<I', b, off)[0]


def _s32(b, off=0):
    """The signed dword at offset off of bytes b."""
    return struct.unpack_from('<i', b, off)[0]


def _dip(b, j):
    """Diplomacy record j of a leader's dip array (bytes b): agree, treaty, offers, attacks."""
    o = j * DIP_BYTES
    return {'agree': _s32(b, o + D_AGREE), 'treaty': _s32(b, o + D_TREATY), 'offers': _ints(b, o + D_OFFERS, 6),
            'attacks': _ints(b, o + D_ATTACKS, 8)}


def snapshot(mem, me, slot):
    """Everything the read and the checks need, in pure reads. mem: va(stock_va, n) and at(live_address, n) -> bytes;
    me: your leader (from 0); slot: your setup slot (console.play). -> a dict (tests build the same by hand)."""
    leaders = []
    for i in range(8):
        base = LEADERS_VA + i * LEADER_BYTES
        head = mem.va(base, HEAD)
        dips = mem.va(base + DIP_OFF, 8 * DIP_BYTES)
        leaders.append({'flags': _u32(head, L_FLAGS), 'chat': _ints(head, L_CHAT, 8),
                        'diplos': _ints(head, L_DIPLOS, 8), 'treaties': _ints(head, L_TREATIES, 8),
                        'broke': _ints(head, L_BROKE, 8),
                        'demanded': _ints(head, L_DEMANDED, 8), 'defeat': _s32(mem.va(base + L_DEFEAT, 4)),
                        'dip': [_dip(dips, j) for j in range(8)]})
    stock = None
    try:
        p = _u32(mem.va(LEADERS_VA + me * LEADER_BYTES + STOCK_OFF, 4))
        stock = [v ^ STOCK_KEY for v in _ints(mem.at(p, 24), 0, 6)]
    except Exception:
        stock = None
    game = _u32(mem.va(GAMEC_REF, 4))
    game_flags = mem.at(game + G_FLAGS, 3)
    constants = _u32(mem.va(CONSTANTS_REF, 4))
    return {'me': me, 'slot': slot, 'leaders': leaders, 'stock': stock,
            'flags': game_flags[0], 'scenario': bool(game_flags[1] & G_SCENARIO[1] or game_flags[2] & G_SCENARIO[3]),
            'frame': _s32(mem.at(game + G_FRAME, 4)),
            'player_flags': struct.unpack('<H', mem.at(game + G_PLAYERS + slot * PLAYER_BYTES, 2))[0],
            'delay': _s32(mem.at(constants + ALLY_TO_WAR_DELAY, 4)),
            'war_blocked': list(mem.va(WAR_BLOCKED + me * 8, 8))}


def stance(s, a, b):
    """LeaderData::is_ally / is_peace / is_enemy by reads: alliance when both diplos words are 2, war when either is
    0, else peace."""
    x, y = s['leaders'][a]['diplos'][b], s['leaders'][b]['diplos'][a]
    if x == ALLIANCE and y == ALLIANCE:
        return ALLIANCE
    if x == WAR or y == WAR:
        return WAR
    return PEACE


def valid(s, i):
    """Leader i is a player of this match (LEADER_VALID)."""
    return 0 <= i < 8 and bool(s['leaders'][i]['flags'] & LEADER_VALID)


def alive(s, i):
    """Leader i is valid and still in the match (LEADER_ACTIVE)."""
    return valid(s, i) and bool(s['leaders'][i]['flags'] & LEADER_ACTIVE)


def listed(s, i):
    """The Diplomacy panel lists player i (IFaceDiplo::update_visibility): valid, and active or the match decided or
    defeat_type 6 or 7."""
    return valid(s, i) and (alive(s, i) or bool(s['flags'] & DECIDED) or s['leaders'][i]['defeat'] in (6, 7))


def met(s, i):
    """You have met leader i and the panel does not grey it out (treaties: CONTACT set, NO_TALK clear)."""
    t = s['leaders'][s['me']]['treaties'][i]
    return bool(t & CONTACT) and not t & NO_TALK


def terms(s, a, b):
    """What is on the table between a and b, from a's record: {'treaty', 'give' (a gives), 'get' (b gives), 'attacks'
    (players, from 1)}; offers are mirrored, positive in a's record = a gives."""
    r = s['leaders'][a]['dip'][b]
    return {'treaty': TREATIES.get(r['treaty']),
            'give': {RES_NAMES[g]: v for g, v in enumerate(r['offers']) if v > 0},
            'get': {RES_NAMES[g]: -v for g, v in enumerate(r['offers']) if v < 0},
            'attacks': [p + 1 for p, v in enumerate(r['attacks']) if v]}


def on_table(s, a, b):
    """Any term on the table between leaders a and b."""
    t = terms(s, a, b)
    return bool(t['treaty'] or t['give'] or t['get'] or t['attacks'])


def _goods(d):
    """{resource name: amount} as '100 food, 50 wealth'."""
    return ', '.join('%d %s' % (n, g) for g, n in d.items())


def terms_text(t, mine=True):
    """The terms as the agent reads them, from your side when mine (you give / they give)."""
    parts = []
    if t['treaty']:
        parts.append(t['treaty'])
    if t['give']:
        parts.append(('you give %s' if mine else 'they give %s') % _goods(t['give']))
    if t['get']:
        parts.append(('they give %s' if mine else 'you give %s') % _goods(t['get']))
    if t['attacks']:
        parts.append('a joint attack on %s' % ', '.join('player %d' % p for p in t['attacks']))
    return '; '.join(parts) or 'nothing'


def deal(s, x):
    """The deal with player x (leader) as the panel's negotiation window shows it, or None when the table is empty.
    -> {'state': 'they_propose' | 'you_propose' | 'terms', 'terms', 'demand'}."""
    me = s['me']
    mine, theirs = s['leaders'][me]['dip'][x]['agree'] == 1, s['leaders'][x]['dip'][me]['agree'] == 1
    if not (mine or theirs or on_table(s, me, x)):
        return None
    t = terms(s, me, x)
    state = 'they_propose' if theirs and not mine else 'you_propose' if mine and not theirs else 'terms'
    # a computer's demand: Leader::diplomacy sets tribute_demanded[us] after its demand (action_offer(-n), respond)
    demand = bool(s['leaders'][x]['demanded'][me]) and bool(t['give']) and not (t['get'] or t['treaty'] or
                                                                                  t['attacks'])
    return {'state': state, 'terms': t, 'demand': demand}


def describe(s, names=None, insight=True, engine_mark='[engine] '):
    """The read: one line per player the panel lists, then the deals; on Engine the other pairs' stances, marked."""
    me = s['me']
    names = names or {}

    def who(i):
        n = names.get(i + 1) or {}
        label = 'player %d' % (i + 1)
        extra = ', '.join(v for v in (n.get('name'), n.get('nation')) if v)
        return '%s (%s)' % (label, extra) if extra else label
    lines = ['diplomacy: you are player %d%s' % (me + 1, '' if alive(s, me) else ' (out of the match)')]
    if s['flags'] & DECIDED:
        lines.append('  the match is decided: diplomacy is closed')
    rows, deals = [], []
    for x in range(8):
        if x == me or not (listed(s, x) if insight else valid(s, x)):
            continue
        out = '' if alive(s, x) else ' (out of the match)'
        if not met(s, x):
            rows.append('  %s: not met yet%s' % (who(x), out))
            continue
        st = STANCES[stance(s, me, x)]
        c = s['leaders'][me]['chat'][x]
        chat = CHAT_STATES.get(c if c in (0, 1) else 2)       # the panel draws any other value as state 2
        rows.append('  %s: %s%s%s' % (who(x), st, out, '; %s' % chat if chat else ''))
        d = deal(s, x)
        if d:
            t = terms_text(d['terms'])
            if d['state'] == 'they_propose':
                what = 'demands tribute' if d['demand'] else 'proposes'
                deals.append('  player %d %s: %s -> diplomacy accept %d | reject %d' % (x + 1, what, t, x + 1, x + 1))
            elif d['state'] == 'you_propose':
                deals.append('  your offer to player %d waits for their answer: %s -> diplomacy withdraw %d' % (
                    x + 1, t, x + 1))
            else:
                deals.append('  terms on the table with player %d, nobody has agreed: %s -> diplomacy withdraw %d' % (
                    x + 1, t, x + 1))
    lines += rows or ['  no other players']
    lines += deals or ['  no deal on the table']
    if not insight:
        pairs = []
        for a in range(8):
            for b in range(a + 1, 8):
                if me in (a, b) or not (valid(s, a) and valid(s, b)):
                    continue
                pairs.append('%d-%d %s' % (a + 1, b + 1, STANCES[stance(s, a, b)]))
                if on_table(s, a, b):
                    pairs[-1] += ' (deal on the table: %s)' % terms_text(terms(s, a, b), mine=False).replace(
                        'they give', 'player %d gives' % (b + 1)).replace('you give', 'player %d gives' % (a + 1))
        if pairs:
            lines.append(engine_mark + 'between the other players: ' + ', '.join(pairs))
    return lines


# -- planning -----------------------------------------------------------------------------------------------------------
def _player(s, arg, verb):
    """'3' -> leader 2, after the checks every verb shares; raises ValueError with the refusal."""
    me = s['me']
    if s['flags'] & DECIDED:
        raise ValueError('refused: the match is decided: diplomacy is closed (Options::exec sends nothing then)')
    player_flags = s['player_flags']
    if not player_flags & P_VALID or player_flags & P_WON or player_flags & P_OUT:
        raise ValueError('refused: your player is out of the match (won, resigned, defeated or dropped)')
    if arg is None or str(arg).strip() == '':
        raise ValueError('diplomacy %s: name the player (a number, as state lists them)' % verb)
    try:
        p = int(str(arg).strip())
    except ValueError:
        raise ValueError('diplomacy %s: %r is not a player number' % (verb, arg)) from None
    x = p - 1
    if x == me:
        raise ValueError('refused: player %d is you' % p)
    if not valid(s, x):
        raise ValueError('refused: there is no player %d in this match' % p)
    if not alive(s, x):
        raise ValueError('refused: player %d is out of the match' % p)
    if not met(s, x):
        # the panel greys out a player not met (treaties & 1) or with & 4; whether the commands themselves are refused
        # then is not read (Live), so Wire refuses as the panel does
        raise ValueError('refused: you have not met player %d yet (the Diplomacy panel greys them out until you '
                         'meet)' % p)
    return x


def parse_goods(text, verb, flag):
    """'food=100 wealth:50 200timber' (or a dict) -> {good index: amount}; knowledge and amounts below 1 refused."""
    if not text:
        return {}
    items = text.items() if isinstance(text, dict) else None
    if items is None:
        words = str(text).replace(',', ' ').split()
        items = []
        i = 0
        while i < len(words):
            w = words[i].lower()
            if '=' in w or ':' in w:
                k, v = w.replace(':', '=').split('=', 1)
                items.append((k, v))
            elif w.isdigit() and i + 1 < len(words):
                items.append((words[i + 1].lower(), w))
                i += 1
            else:
                num = ''.join(c for c in w if c.isdigit())
                name = w[len(num):] if w.startswith(num) else ''
                if not num or not name:
                    raise ValueError('diplomacy %s --%s: %r is not RESOURCE=AMOUNT (food=100)' % (verb, flag, words[i]))
                items.append((name, num))
            i += 1
    out = {}
    for k, v in items:
        k = str(k).strip().lower()
        if k in RES_NAMES:
            g = RES_NAMES.index(k)
        elif k in RES_LETTERS:
            g = RES_LETTERS.index(k)
        else:
            raise ValueError('diplomacy %s --%s: no resource %r (%s)' % (verb, flag, k, ', '.join(RES_NAMES)))
        if g == KNOWLEDGE:
            raise ValueError('refused: knowledge cannot be given or asked (the window never lists it)')
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise ValueError('diplomacy %s --%s: %r is not an amount' % (verb, flag, v)) from None
        if n < 1:
            raise ValueError('diplomacy %s --%s: the amount is at least 1' % (verb, flag))
        out[g] = out.get(g, 0) + n
    return out


def _call(name, whom, *args):
    """One planned CommandManager::issue_* call of ISSUE for the job, on your leader record."""
    fn, code, length = ISSUE[name]
    return {'name': name, 'kind': 'leader', 'fn': fn, 'code': code, 'len': length, 'args': [whom] + list(args)}


def _declare_gate(s, x):
    """Options::do_declare_war's own checks that need no game call (0x007216B0): the scenario's war_blocked, and
    peace -> war within ally_to_war_delay frames of a broken alliance (the caller)."""
    if s['scenario'] and s['war_blocked'][x]:
        raise ValueError('refused: this scenario does not allow war or a broken alliance with player %d' % (x + 1))


def plan(verb, s, args, insight=True):
    """-> {'verb', 'whom' (leader), 'calls', 'checks', 'allied'}; raises ValueError with the one-line refusal. args:
    player, peace, alliance, give, ask, attack (players from 1, a list or a string)."""
    v = str(verb or 'show').strip().lower().replace('_', '-')
    if v == 'cancel':
        v = 'cancel-alliance'
    if v not in ACTIONS:
        raise ValueError('diplomacy verb is one of %s' % ', '.join(VERBS))
    x = _player(s, args.get('player'), v)
    me, p = s['me'], x + 1
    st = stance(s, me, x)
    mine, theirs = s['leaders'][me]['dip'][x]['agree'] == 1, s['leaders'][x]['dip'][me]['agree'] == 1
    calls, checks = [], []
    if v == 'war':
        if st == WAR:
            raise ValueError('refused: you are already at war with player %d' % p)
        if st == ALLIANCE:
            raise ValueError('refused: player %d is your ally: diplomacy cancel-alliance %d first (peace), then war'
                             % (p, p))
        _declare_gate(s, x)
        broke = max(s['leaders'][me]['broke'][x], s['leaders'][x]['broke'][me])
        if broke and s['frame'] - broke < s['delay']:
            left = s['delay'] - (s['frame'] - broke)
            raise ValueError('refused: it is too soon after the alliance was broken to declare war (%d more frames, '
                             'about %d s: ally_to_war_delay)' % (left, (left + 14) // 15))
        checks = [{'check': 'teams', 'whom': x}, {'check': 'afford', 'whom': x, 'cancel': 0},
                  {'check': 'war_allowed'}]
        calls = [_call('declare', x, 0)]
    elif v == 'cancel-alliance':
        if st != ALLIANCE:
            raise ValueError('refused: player %d is not your ally (%s)' % (p, STANCES[st]))
        _declare_gate(s, x)
        checks = [{'check': 'teams', 'whom': x}, {'check': 'afford', 'whom': x, 'cancel': 1}]
        calls = [_call('declare', x, 1)]
    elif v == 'propose':
        if mine or theirs or on_table(s, me, x):
            raise ValueError('refused: a deal with player %d is on the table (diplomacy shows it): accept or reject '
                             'theirs, or withdraw it, first' % p)
        treaty = None
        if args.get('peace') and args.get('alliance'):
            raise ValueError('diplomacy propose: peace or alliance, not both')
        if args.get('peace'):
            if st != WAR:
                raise ValueError('refused: you are not at war with player %d (%s): peace ends a war' % (
                    p, STANCES[st]))
            treaty = 1
        if args.get('alliance'):
            if st == ALLIANCE:
                raise ValueError('refused: player %d is your ally already' % p)
            treaty = 2
        give = parse_goods(args.get('give'), v, 'give')
        ask = parse_goods(args.get('ask'), v, 'ask')
        both = sorted(set(give) & set(ask))
        if both:
            raise ValueError('diplomacy propose: %s both given and asked' % RES_NAMES[both[0]])
        stock = s.get('stock')
        for g, n in give.items():
            if stock is not None and n > stock[g]:
                raise ValueError('refused: you have %d %s, too few to give %d (the game drops such an offer whole)' %
                                 (stock[g], RES_NAMES[g], n))
        attacks = []
        raw = args.get('attack')
        for a in (raw if isinstance(raw, (list, tuple)) else str(raw or '').replace(',', ' ').split()):
            try:
                q = int(a) - 1
            except ValueError:
                raise ValueError('diplomacy propose --attack: %r is not a player number' % a) from None
            if q in (me, x) or not alive(s, q):
                raise ValueError('refused: --attack %d: not a third player in the match' % (q + 1))
            if stance(s, me, q) == ALLIANCE or (not insight and stance(s, x, q) == ALLIANCE):
                raise ValueError('refused: --attack %d: nations cannot declare war on their current allies (the game '
                                 'cancels such a deal)' % (q + 1))
            if q not in attacks:
                attacks.append(q)
        if treaty is None and not give and not ask and not attacks:
            raise ValueError('diplomacy propose: give terms: --peace, --alliance, --give RES=N, --ask RES=N or '
                             '--attack PLAYER')
        if treaty:
            calls.append(_call('treaty', x, treaty))
        calls += [_call('tribute', x, g, n) for g, n in sorted(give.items())]
        calls += [_call('demand_tribute', x, g, n) for g, n in sorted(ask.items())]
        calls += [_call('propose_attack', x, q, 1) for q in attacks]
        calls.append(_call('accept', x))
        # IFaceDiploNeg::update_visibility: the offer and demand buttons need teams that may change, mutual allies, or
        # a neutral (the same is inferred for the treaty and attack spots: Live)
        checks = [{'check': 'teams', 'whom': x, 'ally_ok': bool(give or ask) and not (treaty or attacks)}]
    elif v == 'accept':
        if not theirs:
            raise ValueError('refused: player %d has proposed nothing to you (diplomacy shows the table)' % p)
        if mine:
            raise ValueError('refused: you have agreed already: the deal runs when they do')
        stock = s.get('stock')
        t = terms(s, me, x)
        for g, n in t['give'].items():
            i = RES_NAMES.index(g)
            if stock is not None and n > stock[i]:
                raise ValueError('refused: they ask %d %s and you have %d (the game would say you cannot pay)' % (
                    n, g, stock[i]))
        calls = [_call('accept', x)]
    elif v == 'reject':
        if not theirs:
            if mine:
                raise ValueError('refused: that is your own offer: diplomacy withdraw %d' % p)
            raise ValueError('refused: player %d has proposed nothing to you' % p)
        calls = [_call('reject', x)]
    elif v == 'withdraw':
        if not (mine or on_table(s, me, x)):
            raise ValueError('refused: nothing is on the table with player %d' % p)
        calls = [_call('clear_all', x)]
    return {'verb': v, 'whom': x, 'calls': calls, 'checks': checks, 'allied': st == ALLIANCE}


def plan_signal(x, y, tiles):
    """order signal X Y: a map signal at the tile's centre (LeaderOut::issue_ping, as Options::picked_spot sends a
    click). tiles: (width, height) of the map."""
    if x is None or y is None:
        raise ValueError('signal needs a tile: x and y')
    w, h = tiles
    if not (0 <= int(x) < w and 0 <= int(y) < h):
        raise ValueError('signal: tile (%s, %s) is off the map (%d x %d tiles)' % (x, y, w, h))
    wx, wy = world_xy(int(x), int(y))
    fn, code, length = PING
    return {'verb': 'signal', 'calls': [{'name': 'ping', 'kind': 'leaderout', 'fn': fn, 'code': code, 'len': length,
                                         'args': [wx, wy]}], 'checks': [], 'tile': (int(x), int(y))}


def check_name(name):
    """A city name for rename on one line, at most NAME_MAX characters; raises ValueError."""
    text = ' '.join(str(name or '').split())
    if not text:
        raise ValueError('rename: give the new name (name=...)')
    if len(text) > NAME_MAX:
        raise ValueError('rename: at most %d characters (the command carries 20): %r has %d' % (
            NAME_MAX, text, len(text)))
    return text


def plan_rename(me, oid, name):
    """order rename: issue_rename_city(who, ox, name) for your building ox (its city takes the name). me: your leader
    (from 0). process_rename_city does not check the sender, so only your own buildings are ever named here."""
    text = check_name(name)
    fn, code, length = RENAME
    return {'verb': 'rename', 'calls': [{'name': 'rename', 'kind': 'rename', 'fn': fn, 'code': code, 'len': length,
                                         'args': [int(me), int(oid)], 'text': text}], 'checks': [], 'name': text}


def job_args(p, me, mp, strings=None, allied=False):
    """The agent's 'diplo' job: the planned calls and checks and the addresses they need. me: your leader (from 0)."""
    a = {'who': int(me), 'mp': bool(mp), 'calls': p['calls'], 'checks': p['checks'], 'allied': bool(allied),
         'command_manager': COMMAND_MANAGER, 'check_accept': CHECK_ACCEPT, 'size_va': PACKAGE_SIZE,
         'package_max': PACKAGE_MAX, 'leaders_va': LEADERS_VA, 'leader_bytes': LEADER_BYTES, 'gamec_ref': GAMEC_REF,
         'types_ref': TYPES_REF, 'cost_fns': list(COST_FNS), 'stock_off': STOCK_OFF, 'stock_key': STOCK_KEY,
         'dow_types': [DOW_TYPE[0], DOW_TYPE[1]], 'fn': dict(FN)}
    if strings:
        a.update(strings)
    return a


def refusal(code, res=None, whom=None):
    """The one-line refusal for the job's code, with the price or the failed command when known."""
    line = 'refused: ' + REFUSED.get(code, 'the diplomacy job said %s' % code)
    if code == 'afford' and res and res.get('cost'):
        from orders import pay_detail
        line += pay_detail(res.get('cost'), res.get('stock'))
    if res and res.get('failed') and code in ('not_sent', 'size_mismatch', 'flood', 'no_leader'):
        line += ' (at %s%s)' % (res['failed'], '; the commands before it were sent' if res.get('done') else '')
    return line


def sent_line(p, res):
    """What was sent: frame and the commands."""
    names = ', '.join('%s 0x%02X' % (c['name'], c['code']) for c in p['calls'])
    whom = (' to player %d' % (p['whom'] + 1)) if 'whom' in p else ''
    return '%s%s sent at frame %s: %s' % (p['verb'], whom, res.get('frame'), names)


def outcome(verb, before, after, x):
    """After the turn ran, what the engine did, from the records read before and after (docs/research/
    wire-diplomacy.md "Read-back per verb"; static, Live: a propose read back as waiting, a gift as done at once). x:
    the other player's leader."""
    me = after['me']
    p = x + 1
    st0, st1 = stance(before, me, x), stance(after, me, x)
    mine = after['leaders'][me]['dip'][x]['agree'] == 1
    cleared = not on_table(after, me, x) and not mine
    if verb in ('war', 'cancel-alliance'):
        want = WAR if verb == 'war' else PEACE
        if st1 == want:
            return 'the engine: %s with player %d now (was %s)' % (STANCES[st1], p, STANCES[st0])
        return ('the engine: nothing: still %s with player %d (the game refused it: its reason is in the notices)' %
                (STANCES[st1], p))
    if verb == 'propose':
        if mine:
            return ('the engine: proposed; your offer waits for player %d (a computer answers on its next strategy '
                    'pass; events say when)' % p)
        if cleared:
            return 'the engine: done at once (%s)' % ('stance now %s' % STANCES[st1] if st1 != st0 else
                                                      'a gift: nothing was asked in return')
        return ('the engine: nothing: the terms are on the table but you have not agreed (the game would not take it: '
                'too few resources for the war costs? see notices)')
    if verb == 'accept':
        if cleared and st1 != st0:
            return 'the engine: deal done: %s with player %d now' % (STANCES[st1], p)
        if cleared:
            return 'the engine: deal done (or cancelled by the game: see notices)'
        if mine:
            return 'the engine: you agreed; the deal waits for player %d' % p
        return 'the engine: nothing: the deal is still open (see notices for the reason)'
    if verb == 'reject':
        return ('the engine: rejected: the table with player %d is clear' % p if cleared else
                'the engine: nothing: the terms are still on the table')
    if verb == 'withdraw':
        return ('the engine: withdrawn: the table with player %d is clear' % p if cleared else
                'the engine: nothing: the terms are still on the table')
    return 'the engine: sent'
