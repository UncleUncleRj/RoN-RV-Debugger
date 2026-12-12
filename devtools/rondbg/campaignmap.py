"""The campaign map in memory: its layout (addresses, offsets, window hints) and reading it into a view.

Part of the campaign op (campaign.py). The symbol names come from rise_z.map (each with its stock VA), the offsets
mostly from rise.pdb's ConquestGame, ConquestWin, ConquestLeader, ConquestNode and ConquestPiece layouts.
read_view() reads the map by pure reads into one dict, the view: the phase (phase()), your armies and cards, every
territory, nation and attack the game offers, the prices and the window over the map with its choices. map_up()
answers only whether the map holds the input. The tests build a fake map from these offsets.
"""
import struct

from common import IMAGE_BASE

# GameAccess::conquest_game (a reference: the global holds the ConquestGame pointer), GameAccess::constants, the global
# Types list (its type pointers at +0x14) and the windows' globals, by the map's names
CG_REF = '?conquest_game@GameAccess@@2AAVConquestGame@@A'           # 0x00C0617C
CONSTANTS_REF = '?constants@GameAccess@@2AAVConstants@@A'           # 0x00C061F0
TYPES = '?types@@3VTypes@@A'                                         # 0x00E85DC8: +0x14 the TypeData* list
GOODTYPES = '?goodtypes@@3V?$PtrArray@VGoodType@@@@A'                # 0x00C096E4: +0x10 the GoodType* list
WINDOW_MODAL = '?modal@Window@@2PAV1@A'                              # 0x00E334D8
MODAL_STACK = '?modal_stack@Window@@2PAPAV1@A'                       # 0x00E3339C: Window*[4], pushed by set_modal
MODAL_COUNT = '?modal_count@Window@@2HA'                             # 0x00E33504

# rise.pdb layouts (docs/research/wire-ctw.md; checked with pdb_types.py)
G_PLAYER, G_GAME_END, G_RET, G_POST, G_ATTACK_PIECE = 0x4, 0x40, 0xBC, 0xC0, 0xDC
G_TELEPORT, G_LEADERS, G_LEADER_N, G_NODE_N, G_NODES = 0x15C, 0x198, 0x18C, 0x1D8, 0x1E4
G_PIECE_N, G_PIECE_LIST, G_NO_NEGOTIATION, G_CARD_TYPES = 0x324, 0x330, 0x7A8, 0xA50
G_LINK_N, G_LINK_LIST, G_COUNTRIES, G_WIN = 0x8C8, 0x8D4, 0x840, 0x1328
G_ROUND, G_AGE = 'cur_round', 'cur_age'
W_CUR_COUNTRY, W_CUR_LINK, W_PICKING, W_SELECTED, W_DRAG = 0xE30, 0xE34, 0xE48, 0xE4C, 0x60EC
W_DIPLO, W_NEGOTIATE, W_WONDER, W_INVADE, W_CARDS, W_PICK = 0x19D8, 0x1E84, 0x2E5C, 0x332C, 0x4678, 0x4B44
L_BYTES, L_TRIBE, L_TRIBUTE, L_BOUGHT, L_VASSAL, L_STANCES = 0x484, 0x4, 0x20, 0x34, 0x44, 0x60
L_HAND_N, L_HAND, L_SELECTED_BITS = 0x3DC, 0x3E8, 0x42C
N_BYTES, N_OWNER, N_LEVEL, N_WONDER, N_FLAGS, N_NAME, N_LINK_N, N_LINKS, N_TARGET = (
    0xAC, 0x0, 0x4, 0x14, 0x30, 0x68, 0x94, 0xA0, 0xA8)
LINK_BYTES = 0xA4                      # ConquestLink: +0 the node it leads to (ConquestNode::has_link_to 0x007A6350)
P_MOVED, P_VISIBLE, P_MOVE, P_ATTACK, P_NODE, P_DRAGGING = 0x10, 0xC, 0x18, 0x1C, 0x20, 0x8
CARD_DATA_BYTES, CARD_NAME, CARD_STRATEGIC, CARD_TACTICAL = 0x58, 0x14, 0x3C, 0x40
# Constants: the card price ctw_card_cost + ctw_card_cost_inc x bought, at most ctw_card_cost_max
# (ConquestLeader::can_buy_bonus_card 0x007A1740); the build cost +0xA20 + +0xA24 x level (can_buy_infra 0x007A1770)
C_BUILD, C_BUILD_STEP, C_CARD, C_CARD_STEP, C_CARD_MAX = 0xA20, 0xA24, 0xA28, 0xA2C, 0xA30
TYPE_SHOWN = 0x74                      # TypeData::display_name (ConquestWonderWin::on_redraw: [types+0x14][t] + 0x74)
# what the territory box (ConquestIFace::draw_nation_text 0x00767240) shows of a territory: rare_resource +0x20, the
# bonus_card's type +0x5C and argument +0x64 (ConquestBonusCard +0x4, +0xC), wonder +0x14, tribute +0x2C, the supply
# depot flag unless ConquestGame::hide_supply_depots +0x11C, nukes +0x38, and "Conquer to eliminate" for another
# nation's capital while its leader's base_armies +0x33C is above 0. A rare resource or wonder shows only when
# ConquestGame::type_avail 0x00791EF0 passes: the type's age tech +0x30 is -1 or cur_age +0x2C > it - 0x220.
N_RARE, N_TRIBUTE, N_NUKES, N_CARD_TYPE, N_CARD_ARG = 0x20, 0x2C, 0x38, 0x5C, 0x64
G_CUR_AGE, G_HIDE_DEPOTS, G_TRIBES, TRIBE_BYTES, TRIBE_NAME = 0x2C, 0x11C, 0x770, 0x5F0, 0x18
L_BASE_ARMIES, TYPE_AGE_TECH, AGE_TECH_BASE = 0x33C, 0x30, 0x220
CARD_PRODUCTION, CARD_RACIAL, CARD_RESOURCE = 4, 0, 14  # get_name 0x00788D20 adds a good, a nation, a number
STANCES = ('war', 'peace', 'ally', 'vassal')

# ConquestBonusCardType (rise.pdb), for a card whose game name needs substitutions
CARD_TYPES = ('Racial Power', 'Build Wonder', 'Sabotage', 'Tech', 'Production', 'Troops', 'Subvert',
              'Research Discount', 'Market Prices', 'Field Medicine', 'Attrition', 'Negate Opponent Power',
              'Negate Rares', 'Use Opponent Power', 'Resource', 'Teleport', 'Brigands', 'Spy Network', 'Elephants',
              'Parmenio', 'Antipater', 'Ptolemy', 'Memnon', 'Spitamenes', 'Porus', 'Informers', 'Blockade',
              'Dissidents', 'Spies', 'Continental System', 'Steal Tribute', 'Warpath', 'Missionaries', 'Citizens',
              'Fouche', 'Talleyrand', 'Schwarzenberg', 'Paoli')

# the windows the campaign opens, and how to answer each (docs/research/wire-ctw.md section 10)
WINDOW_HINTS = {
    'BasePop': 'a question: modal reads it, modal --press Yes / No / Ok answers it',
    'ConquestPickCardWin': 'choose the card to buy: campaign pick 0, 1 or 2 (modal --press cancel buys none)',
    'ConquestWonderWin': 'choose the wonder: campaign pick N (modal --press cancel plays no card)',
    'ConquestCardWin': 'cards for this battle: campaign pick CARD moves a tactical card in or out; modal --press ok '
                       'starts the battle, cancel goes back to the map',
    'ConquestNewsWin': 'the news: modal --press close',
    'ConquestRewardWin': 'a reward: modal --press close',
    'ConquestVictoryWin': 'modal --press quit',
    'ConquestSpecialCardWin': 'modal --press quit',
    'ConquestInvadeWin': 'you are invaded: modal --press start fights; bribe offers tribute (when the button is lit)',
    'ConquestNegotiateWin': 'negotiation: modal lists its buttons (accept, propose, counter, close declines)',
    'ConquestNegResults': 'modal --press close',
    'ConquestStartWin': 'the battle is about to start: modal --press close starts it',
    'ConquestFinalWin': 'the campaign is over: modal --press close (examine the map) or menu',
    'ConquestDirectionWin': 'modal --press okay',
    'ConquestInfoWin': 'modal --press close',
    'ConquestRulesWin': 'modal --press close',
}


# -- reading the map ---------------------------------------------------------------------------------------------------
def int32_at(b, o):
    """The signed 32-bit int at offset o of bytes b."""
    return struct.unpack_from('<i', b, o)[0]


def uint32_at(b, o):
    """The unsigned 32-bit int (a pointer) at offset o of bytes b."""
    return struct.unpack_from('<I', b, o)[0]


def card_name(type_, game_name=None):
    """A card's name: the game's own name unless it has substitutions ($...) to fill, else its ConquestBonusCardType
    name."""
    if game_name and '$' not in game_name:
        return game_name
    return CARD_TYPES[type_] if 0 <= type_ < len(CARD_TYPES) else 'card type %d' % type_


def map_up(g):
    """True when the campaign map is on the window stack (it, or a window over it, holds the input) and no battle
    plays: the place where the Play switch counts besides a match (SwitchOps.mode_of, switchops.py)."""
    ctx = g.ctx()

    def live(name):
        return g.sym.addr(name) - IMAGE_BASE + ctx.base
    cg = struct.unpack('<I', g.read(live(CG_REF), 4))[0]
    if not cg:
        return False
    win, = struct.unpack('<I', g.read(cg + G_WIN, 4))
    if not win or not int32_at(g.read(cg + G_COUNTRIES, 4), 0):
        return False
    modal = struct.unpack('<I', g.read(live(WINDOW_MODAL), 4))[0]
    if modal == win:
        return True
    n = max(0, min(4, struct.unpack('<i', g.read(live(MODAL_COUNT), 4))[0]))
    stack = struct.unpack('<%dI' % n, g.read(live(MODAL_STACK), 4 * n)) if n else ()
    return win in stack


def read_view(g, neighbors='armies'):
    """The campaign map in game terms, or None when it is not up: the phase (your turn, the other nations' turns, a
    window to answer, armies to place), your armies and cards, every territory and nation. neighbors: 'armies' reads
    the links of the territories your armies stand on, 'all' every territory's."""
    import ctw
    from paths import dyn_class, evaluate, read_number, string_text
    ctx = g.ctx()

    def live(name):
        return g.sym.addr(name) - IMAGE_BASE + ctx.base
    cg = struct.unpack('<I', g.read(live(CG_REF), 4))[0]
    if not cg:
        return None
    head = g.read(cg, G_WIN + 4)
    win = uint32_at(head, G_WIN)
    if not win or not int32_at(head, G_COUNTRIES):
        return None
    wh = g.read(win + W_CUR_COUNTRY, 0x20)
    me = int32_at(head, G_PLAYER)
    try:
        rnd, age = read_number(ctx, ctw.CG + '.' + G_ROUND), read_number(ctx, ctw.CG + '.' + G_AGE)
    except Exception:
        rnd, age = None, None
    modal = struct.unpack('<I', g.read(live(WINDOW_MODAL), 4))[0]
    window = None
    if modal and modal != win:
        cls = dyn_class(ctx, modal) or 'window at 0x%X' % modal
        window = {'class': cls, 'addr': modal,
                  'hint': WINDOW_HINTS.get(cls, 'modal reads it, modal --press answers it')}
    names = ctw.nation_names()
    # leaders
    lead_n = int32_at(head, G_LEADER_N)
    lead_p = uint32_at(head, G_LEADERS)
    leaders = []
    raw_l = g.read(lead_p, lead_n * L_BYTES) if lead_p and 0 < lead_n <= 64 else b''
    for i in range(len(raw_l) // L_BYTES):
        o = i * L_BYTES
        tribe = int32_at(raw_l, o + L_TRIBE)
        leaders.append({'leader': i, 'tribe': tribe,
                        'nation': names[tribe] if 0 <= tribe < len(names) else 'tribe %d' % tribe,
                        'tribute': int32_at(raw_l, o + L_TRIBUTE), 'vassal_of': int32_at(raw_l, o + L_VASSAL),
                        'valid': bool(raw_l[o + ctw.L_VALID]),
                        'stance': None})
    if 0 <= me < len(leaders):
        mine = raw_l[me * L_BYTES:(me + 1) * L_BYTES]
        for ld in leaders:
            if ld['leader'] != me and ld['leader'] < 24:
                s = int32_at(mine, L_STANCES + 4 * ld['leader'])
                ld['stance'] = STANCES[s] if 0 <= s < len(STANCES) else str(s)
    # territories
    node_n = int32_at(head, G_NODE_N)
    node_p = uint32_at(head, G_NODES)
    nodes = []
    cards_p = uint32_at(head, G_CARD_TYPES)
    cur_age = int32_at(head, G_CUR_AGE)

    def list_at(name, off):
        try:
            return struct.unpack('<I', g.read(live(name) + off, 4))[0]
        except Exception:
            return 0
    types_p, goods_p = list_at(TYPES, 0x14), list_at(GOODTYPES, 0x10)

    def type_ptr(list_p, t):
        try:
            return struct.unpack('<I', g.read(list_p + 4 * t, 4))[0] if list_p and 0 <= t < 4096 else 0
        except Exception:
            return 0

    def shown(list_p, t):
        tp = type_ptr(list_p, t)
        try:
            return string_text(ctx, tp + TYPE_SHOWN, 40) if tp else None
        except Exception:
            return None

    def available(t):
        """ConquestGame::type_avail: the type's age tech is -1 or the campaign is past it."""
        tp = type_ptr(types_p, t)
        if not tp:
            return True
        try:
            req = struct.unpack('<i', g.read(tp + TYPE_AGE_TECH, 4))[0]
        except Exception:
            return True
        return req == -1 or cur_age > req - AGE_TECH_BASE

    def card_text(t, arg):
        """The territory's bonus card as the box names it (ConquestBonusCard::get_name)."""
        try:
            game_name = string_text(ctx, cards_p + t * CARD_DATA_BYTES + CARD_NAME, 40) if cards_p and t < 64 else None
        except Exception:
            game_name = None
        detail = None
        if t == CARD_PRODUCTION:
            detail = shown(goods_p, arg)
        elif t == CARD_RESOURCE:
            detail = str(arg)
        elif t == CARD_RACIAL:
            tribes = uint32_at(head, G_TRIBES)
            try:
                detail = string_text(ctx, tribes + arg * TRIBE_BYTES + TRIBE_NAME, 40) if tribes and 0 <= arg < 64 \
                    else None
            except Exception:
                detail = None
        name = card_name(t, game_name)
        return '%s (%s)' % (name, detail) if detail else name
    raw_n = g.read(node_p, node_n * N_BYTES) if node_p and 0 < node_n <= 512 else b''
    for i in range(len(raw_n) // N_BYTES):
        o = i * N_BYTES
        owner = int32_at(raw_n, o + N_OWNER)
        over = owner
        if 0 <= owner < len(leaders) and leaders[owner]['vassal_of'] >= 0:
            over = leaders[owner]['vassal_of']
        try:
            name = string_text(ctx, node_p + o + N_NAME, 40)
        except Exception:
            name = None
        flags, rare, wonder = int32_at(raw_n, o + N_FLAGS), int32_at(raw_n, o + N_RARE), int32_at(raw_n, o + N_WONDER)
        card = int32_at(raw_n, o + N_CARD_TYPE)
        nodes.append({'node': i, 'name': name or '#%d' % i, 'owner': owner, 'over': over,
                      'level': int32_at(raw_n, o + N_LEVEL), 'wonder': wonder,
                      'capital': bool(flags & 2), 'depot': bool(flags & 4),
                      'target': int32_at(raw_n, o + N_TARGET) != 0,
                      'army': None,
                      'rare': rare, 'rare_name': shown(goods_p, rare) if rare >= 0 else None,
                      'rare_avail': available(rare) if rare >= 0 else True,
                      'wonder_name': shown(types_p, wonder) if wonder >= 0 else None,
                      'wonder_avail': available(wonder) if wonder >= 0 else True,
                      'card': card_text(card, int32_at(raw_n, o + N_CARD_ARG)) if card >= 0 else None,
                      'tribute': int32_at(raw_n, o + N_TRIBUTE), 'nukes': int32_at(raw_n, o + N_NUKES),
                      'eliminates': bool(flags & 2) and 0 <= owner < len(leaders) and owner != me
                      and int32_at(raw_l, owner * L_BYTES + L_BASE_ARMIES) > 0})
    # armies, every nation's (ConquestPieces lists per tribe index, which is the leader index)
    armies, others = [], []
    for t in range(len(leaders)):
        n = int32_at(head, G_PIECE_N + t * 0x1C)
        lp = uint32_at(head, G_PIECE_LIST + t * 0x1C)
        if not lp or not 0 < n <= 64:
            continue
        for k, p in enumerate(struct.unpack('<%dI' % n, g.read(lp, 4 * n))):
            if not p:
                continue
            raw = g.read(p, 0x24)
            a = {'tribe': t, 'piece': k, 'node': int32_at(raw, P_NODE), 'moved': int32_at(raw, P_MOVED) != 0,
                 'move': int32_at(raw, P_MOVE), 'attack': int32_at(raw, P_ATTACK),
                 'visible': int32_at(raw, P_VISIBLE) != 0, 'dragging': int32_at(raw, P_DRAGGING) != 0}
            (armies if t == me else others).append(a)
            if 0 <= a['node'] < len(nodes):
                nodes[a['node']]['army'] = t
    # the links of the territories asked for
    want = set(range(len(nodes))) if neighbors == 'all' else {a['node'] for a in armies}
    near = {}

    def read_links(ids):
        for i in sorted(ids):
            if not 0 <= i < len(nodes) or i in near:
                continue
            o = i * N_BYTES
            k, lp = int32_at(raw_n, o + N_LINK_N), uint32_at(raw_n, o + N_LINKS)
            if lp and 0 < k <= 32:
                raw = g.read(lp, k * LINK_BYTES)
                near[i] = sorted({int32_at(raw, j * LINK_BYTES) for j in range(k)} - {i})
    read_links(want)
    if neighbors != 'all':
        # the territories next to your armies too: who else stands next to a territory you could attack
        read_links({n for ns in list(near.values()) for n in ns})
    # the attacks the game offers this turn (ConquestGame::find_available_links fills cg+0x8C4: entries {to, from};
    # read as ConquestIFace::on_button_clicked and drop_piece read them; the order is inferred, not confirmed by a run)
    links = []
    ln, lp = int32_at(head, G_LINK_N), uint32_at(head, G_LINK_LIST)
    if lp and 0 < ln <= 256:
        for e in struct.unpack('<%dI' % ln, g.read(lp, 4 * ln)):
            if e:
                to, frm = struct.unpack('<ii', g.read(e, 8))
                links.append((frm, to))
    # the hand
    hand = []
    if 0 <= me < len(leaders):
        mine = raw_l[me * L_BYTES:(me + 1) * L_BYTES]
        hn, hp = int32_at(mine, L_HAND_N), uint32_at(mine, L_HAND)
        bits_p = uint32_at(mine, L_SELECTED_BITS)
        bits = g.read(bits_p, (hn + 7) // 8) if bits_p and hn > 0 else b''
        raw = g.read(hp, hn * 0x10) if hp and 0 < hn <= 64 else b''
        for k in range(len(raw) // 0x10):
            t = int32_at(raw, k * 0x10 + 4)
            game_name, strat, tact = None, None, None
            if cards_p and 0 <= t < 64:
                d = cards_p + t * CARD_DATA_BYTES
                try:
                    game_name = string_text(ctx, d + CARD_NAME, 40)
                except Exception:
                    game_name = None
                dd = g.read(d + CARD_STRATEGIC, 8)
                strat, tact = int32_at(dd, 0) != 0, int32_at(dd, 4) != 0
            hand.append({'index': k, 'type': t, 'name': card_name(t, game_name), 'strategic': strat, 'tactical': tact,
                         'selected': bool(bits and bits[k >> 3] & (1 << (k & 7)))})
    # prices
    prices = {}
    try:
        cp = struct.unpack('<I', g.read(live(CONSTANTS_REF), 4))[0]
        c = g.read(cp + C_BUILD, 0x14)
        bought = int32_at(raw_l, me * L_BYTES + L_BOUGHT) if 0 <= me < len(leaders) else 0
        prices = {'build_base': int32_at(c, 0), 'build_step': int32_at(c, 4),
                  'card': min(int32_at(c, 8) + int32_at(c, 0xC) * bought, int32_at(c, 0x10))}
    except Exception:
        pass
    view = {'cg': cg, 'win': win, 'me': me, 'round': rnd,
            'age': ctw.AGES[age] if age is not None and 0 <= age < 8 else age,
            'window': window, 'picking': int32_at(wh, W_PICKING - W_CUR_COUNTRY),
            'selected_card': int32_at(wh, W_SELECTED - W_CUR_COUNTRY),
            'arrow': (int32_at(wh, 0), int32_at(wh, W_CUR_LINK - W_CUR_COUNTRY)),
            'drag': struct.unpack('<i', g.read(win + W_DRAG, 4))[0],
            'teleport': int32_at(head, G_TELEPORT) != 0, 'ret': int32_at(head, G_RET), 'post': int32_at(head, G_POST),
            'game_end': int32_at(head, G_GAME_END) != 0, 'attacking_piece': int32_at(head, G_ATTACK_PIECE),
            'no_negotiation': struct.unpack('<H', g.read(cg + G_NO_NEGOTIATION + 8, 2))[0] != 0,
            'leaders': leaders, 'nodes': nodes, 'armies': armies, 'others': others, 'near': near, 'links': links,
            'hand': hand, 'prices': prices, 'choices': None, 'hide_depots': int32_at(head, G_HIDE_DEPOTS) != 0}
    view['phase'] = phase(view)
    if window:
        view['choices'] = _choices(g, ctx, view, window)
    return view


def _choices(g, ctx, view, window):
    """The choice a window offers that only a pointer makes (campaign pick): [(number, text)]."""
    from paths import string_text
    w, cls = window['addr'], window['class']
    out = []
    if cls == 'ConquestPickCardWin':
        raw = g.read(w + 0x4AC, 0x30)
        for k in range(3):
            t = int32_at(raw, k * 0x10 + 4)
            out.append((k, card_name(t)))
    elif cls == 'ConquestWonderWin':
        n = max(0, min(64, struct.unpack('<i', g.read(w + 0x4B4, 4))[0]))
        dp = struct.unpack('<I', g.read(w + 0x4C0, 4))[0]
        types = struct.unpack('<I', g.read(g.sym.addr(TYPES) - IMAGE_BASE + ctx.base + 0x14, 4))[0]
        for k, t in enumerate(struct.unpack('<%di' % n, g.read(dp, 4 * n)) if dp and n else ()):
            try:
                tp = struct.unpack('<I', g.read(types + 4 * t, 4))[0]
                name = string_text(ctx, tp + TYPE_SHOWN, 40) if tp else None
            except Exception:
                name = None
            out.append((k, name or 'wonder type %d' % t))
    elif cls == 'ConquestCardWin':
        for cnt, data, where in ((0x484, 0x490, 'available'), (0x4A0, 0x4AC, 'chosen')):
            n = max(0, min(64, struct.unpack('<i', g.read(w + cnt, 4))[0]))
            dp = struct.unpack('<I', g.read(w + data, 4))[0]
            for k in (struct.unpack('<%di' % n, g.read(dp, 4 * n)) if dp and n else ()):
                card = next((h for h in view['hand'] if h['index'] == k), None)
                out.append((k, '%s (%s)' % (card['name'] if card else 'card %d' % k, where)))
    return out or None


def phase(view):
    """'ended', 'window' (a window over the map holds the input), 'place' / 'remove' (the game asks for a territory),
    'busy' (the turn is being played: the other nations move), or 'turn' (yours)."""
    if view['game_end']:
        return 'ended'
    if view['window']:
        return 'window'
    if view['picking'] == 1:
        return 'place'
    if view['picking'] == 7:
        return 'remove'
    if view['ret'] >= 0 or view['post'] != 0:
        return 'busy'
    return 'turn'
