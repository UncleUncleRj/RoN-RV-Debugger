"""Play-by-Wire on the Conquer the World map: the campaign op (`campaign VERB ...`), a mixin of Daemon.

The strategic map is single-player state changed in place (no CommandPackage). Every act here is the click the person
would make: hooks/campaign.js runs the click's own gates at the moment of the call, replays the UI state the click
writes, and calls the function the click calls, as a deferred call (hooks/deferred-calls.js), so a window the act opens
(a Yes/No question, the wonder or card choice, the negotiation window) pumps and is answered by the next deferred call
(`modal --press`, or `campaign pick`). The panel's buttons (Next Turn / Start, the card purchase) are pressed by the
engine as `modal --press` presses them. docs/research/wire-ctw.md has the engine facts; addresses below are stock VAs.
"""
import struct
import time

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

# the functions the clicks call (hooks/campaign.js), by the map's names
FUNCS = {
    'drop_piece': '?drop_piece@ConquestPieces@@QAEHHHHH@Z',                        # 0x007AD6C0
    'can_drop_army': '?can_drop_army@ConquestNode@@QAEHHHH@Z',                     # 0x007A6540
    'play_strategic_card': '?play_strategic_card@ConquestGame@@QAEXHHH@Z',         # 0x0078F3C0
    'set_card_targets': '?set_card_targets@ConquestGame@@QAEHHHPAV?$SimpleArray@H@@@Z',   # 0x00791310
    'add_army': '?add_army@ConquestPieces@@QAEXHH@Z',                              # 0x007AE6A0
    'remove_army': '?remove_army@ConquestPieces@@QAEXH@Z',                         # 0x007AE8E0
    'find_links': '?find_available_links@ConquestGame@@QAEHHH@Z',                  # 0x00794D80
    'need_new_armies': '?need_new_armies@ConquestLeader@@QAEHXZ',                  # 0x007A01E0
    'has_army': '?has_army@ConquestNode@@QAEHXZ',                                  # 0x007A6410
    'can_buy_infra': '?can_buy_infra@ConquestLeader@@QAEHH@Z',                     # 0x007A1770
    'get_build_cost': '?get_build_cost@ConquestLeader@@QAEHH@Z',                   # 0x007A1B30
    'buy_build': '?buy_build@ConquestLeader@@QAEHH@Z',                             # 0x007A0260
    'propose_buy_territory': '?propose_buy_territory@ConquestLeader@@QAEHHH@Z',    # 0x007A0800
    'propose_buy_vassal': '?propose_buy_vassal@ConquestLeader@@QAEHH@Z',           # 0x007A03C0
    'propose_peace': '?propose_peace@ConquestLeader@@QAEHH@Z',                     # 0x007A0C20
    'declare_war': '?declare_war@ConquestLeader@@QAEHHH@Z',                        # 0x007A1110
    'negotiate_exec': '?exec@ConquestNegotiateWin@@QAEHHPAVScriptConquestDiploOffer@@@Z',   # 0x00751F00
    'can_buy_nuke': '?can_buy_nuke@ConquestLeader@@QAEHH@Z',                       # 0x007A1550
    'buy_nuke': '?buy_nuke@ConquestLeader@@QAEHH@Z',                               # 0x007A15E0
    'iface_clicked': '?on_button_clicked@ConquestIFace@@UAEXABVString@@@Z',        # 0x00762830
    'diplo_clicked': '?on_button_clicked@ConquestDiploWin@@UAEXABVString@@@Z',     # 0x00748B30
    'pick_clicked': '?on_button_clicked@ConquestPickCardWin@@UAEXABVString@@@Z',   # 0x00758270
    'wonder_clicked': '?on_button_clicked@ConquestWonderWin@@UAEXABVString@@@Z',   # 0x0075B1D0
    'card_spot': '?on_spot_left_click@ConquestCardWin@@UAEHHHPAU?$RectTemplate@F@@@Z',           # 0x00746E70
    'card_spot_double': '?on_spot_left_double_click@ConquestCardWin@@UAEHHHPAU?$RectTemplate@F@@@Z',   # 0x00746DA0
    'right_click': '?on_right_click@ConquestWin@@UAEXHH@Z',                        # 0x00779B20
}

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

# can_drop_army's answers (Atlas conquest.html#moving)
DROP_CODES = {
    1: 'moves there at the end of the turn', 2: 'attack set up', 0: 'moves are switched off now',
    -1: 'An army may only move to an adjacent territory', -2: 'An army may only attack an adjacent territory',
    -3: 'Only one army may attack per turn', -4: 'Only one army may occupy a territory',
    -5: 'An army may only make one move per turn.', -6: 'Fortified territories may not be attacked.',
    -7: 'not at war with the owner: the game asks to declare war', -8: 'a tribute truce: the game offers to break it',
    -9: 'This attack is currently unavailable', -10: 'Territories hit by nuclear missiles on this turn may not be invaded.',
}

MODES = {0: 'playing a card', 1: 'placing new armies', 2: 'building', 3: 'buying a territory', 4: 'buying a vassal',
         5: 'peace or alliance', 6: 'declaring war', 7: 'removing an army', 8: 'negotiating', 9: 'placing a nuke',
         10: 'targeting nukes'}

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

ACT_VERBS = ('move', 'stay', 'end', 'fight', 'place', 'remove', 'click', 'build', 'buy', 'vassal', 'peace', 'ally',
             'war', 'negotiate', 'card', 'buy-card', 'pick', 'cancel')
VERBS = ('show', 'map', 'wait') + ACT_VERBS
# diplomacy verbs: the diplomacy window's button that turns the picking mode on, the mode, the stance they need
DIPLO = {'buy': ('territory', 3), 'vassal': ('vassal', 4), 'peace': ('peace', 5), 'ally': ('peace', 5),
         'war': ('war', 6), 'negotiate': ('negotiate', 8)}
WAIT_MAX_S = 120


# -- reading the map ----------------------------------------------------------------------------------------------------
def _i(b, o):
    return struct.unpack_from('<i', b, o)[0]


def _u(b, o):
    return struct.unpack_from('<I', b, o)[0]


def card_name(type_, game_name=None):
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
    if not win or not _i(g.read(cg + G_COUNTRIES, 4), 0):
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
    win = _u(head, G_WIN)
    if not win or not _i(head, G_COUNTRIES):
        return None
    wh = g.read(win + W_CUR_COUNTRY, 0x20)
    me = _i(head, G_PLAYER)
    try:
        rnd, age = read_number(ctx, ctw.CG + '.' + G_ROUND), read_number(ctx, ctw.CG + '.' + G_AGE)
    except Exception:
        rnd, age = None, None
    modal = struct.unpack('<I', g.read(live(WINDOW_MODAL), 4))[0]
    window = None
    if modal and modal != win:
        cls = dyn_class(ctx, modal) or 'window at 0x%X' % modal
        window = {'class': cls, 'addr': modal, 'hint': WINDOW_HINTS.get(cls, 'modal reads it, modal --press answers it')}
    names = ctw.nation_names()
    # leaders
    lead_n = _i(head, G_LEADER_N)
    lead_p = _u(head, G_LEADERS)
    leaders = []
    raw_l = g.read(lead_p, lead_n * L_BYTES) if lead_p and 0 < lead_n <= 64 else b''
    for i in range(len(raw_l) // L_BYTES):
        o = i * L_BYTES
        tribe = _i(raw_l, o + L_TRIBE)
        leaders.append({'leader': i, 'tribe': tribe,
                        'nation': names[tribe] if 0 <= tribe < len(names) else 'tribe %d' % tribe,
                        'tribute': _i(raw_l, o + L_TRIBUTE), 'vassal_of': _i(raw_l, o + L_VASSAL),
                        'valid': bool(raw_l[o + ctw.L_VALID]),
                        'stance': None})
    if 0 <= me < len(leaders):
        mine = raw_l[me * L_BYTES:(me + 1) * L_BYTES]
        for ld in leaders:
            if ld['leader'] != me and ld['leader'] < 24:
                s = _i(mine, L_STANCES + 4 * ld['leader'])
                ld['stance'] = STANCES[s] if 0 <= s < len(STANCES) else str(s)
    # territories
    node_n = _i(head, G_NODE_N)
    node_p = _u(head, G_NODES)
    nodes = []
    cards_p = _u(head, G_CARD_TYPES)
    cur_age = _i(head, G_CUR_AGE)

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
            tribes = _u(head, G_TRIBES)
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
        owner = _i(raw_n, o + N_OWNER)
        over = owner
        if 0 <= owner < len(leaders) and leaders[owner]['vassal_of'] >= 0:
            over = leaders[owner]['vassal_of']
        try:
            name = string_text(ctx, node_p + o + N_NAME, 40)
        except Exception:
            name = None
        flags, rare, wonder = _i(raw_n, o + N_FLAGS), _i(raw_n, o + N_RARE), _i(raw_n, o + N_WONDER)
        card = _i(raw_n, o + N_CARD_TYPE)
        nodes.append({'node': i, 'name': name or '#%d' % i, 'owner': owner, 'over': over,
                      'level': _i(raw_n, o + N_LEVEL), 'wonder': wonder,
                      'capital': bool(flags & 2), 'depot': bool(flags & 4),
                      'target': _i(raw_n, o + N_TARGET) != 0,
                      'army': None,
                      'rare': rare, 'rare_name': shown(goods_p, rare) if rare >= 0 else None,
                      'rare_avail': available(rare) if rare >= 0 else True,
                      'wonder_name': shown(types_p, wonder) if wonder >= 0 else None,
                      'wonder_avail': available(wonder) if wonder >= 0 else True,
                      'card': card_text(card, _i(raw_n, o + N_CARD_ARG)) if card >= 0 else None,
                      'tribute': _i(raw_n, o + N_TRIBUTE), 'nukes': _i(raw_n, o + N_NUKES),
                      'eliminates': bool(flags & 2) and 0 <= owner < len(leaders) and owner != me
                      and _i(raw_l, owner * L_BYTES + L_BASE_ARMIES) > 0})
    # armies, every nation's (ConquestPieces lists per tribe index, which is the leader index)
    armies, others = [], []
    for t in range(len(leaders)):
        n = _i(head, G_PIECE_N + t * 0x1C)
        lp = _u(head, G_PIECE_LIST + t * 0x1C)
        if not lp or not 0 < n <= 64:
            continue
        for k, p in enumerate(struct.unpack('<%dI' % n, g.read(lp, 4 * n))):
            if not p:
                continue
            raw = g.read(p, 0x24)
            a = {'tribe': t, 'piece': k, 'node': _i(raw, P_NODE), 'moved': _i(raw, P_MOVED) != 0,
                 'move': _i(raw, P_MOVE), 'attack': _i(raw, P_ATTACK), 'visible': _i(raw, P_VISIBLE) != 0,
                 'dragging': _i(raw, P_DRAGGING) != 0}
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
            k, lp = _i(raw_n, o + N_LINK_N), _u(raw_n, o + N_LINKS)
            if lp and 0 < k <= 32:
                raw = g.read(lp, k * LINK_BYTES)
                near[i] = sorted({_i(raw, j * LINK_BYTES) for j in range(k)} - {i})
    read_links(want)
    if neighbors != 'all':
        # the territories next to your armies too: who else stands next to a territory you could attack
        read_links({n for ns in list(near.values()) for n in ns})
    # the attacks the game offers this turn (ConquestGame::find_available_links fills cg+0x8C4: entries {to, from};
    # read as ConquestIFace::on_button_clicked and drop_piece read them, inferred order, Live)
    links = []
    ln, lp = _i(head, G_LINK_N), _u(head, G_LINK_LIST)
    if lp and 0 < ln <= 256:
        for e in struct.unpack('<%dI' % ln, g.read(lp, 4 * ln)):
            if e:
                to, frm = struct.unpack('<ii', g.read(e, 8))
                links.append((frm, to))
    # the hand
    hand = []
    if 0 <= me < len(leaders):
        mine = raw_l[me * L_BYTES:(me + 1) * L_BYTES]
        hn, hp = _i(mine, L_HAND_N), _u(mine, L_HAND)
        bits_p = _u(mine, L_SELECTED_BITS)
        bits = g.read(bits_p, (hn + 7) // 8) if bits_p and hn > 0 else b''
        raw = g.read(hp, hn * 0x10) if hp and 0 < hn <= 64 else b''
        for k in range(len(raw) // 0x10):
            t = _i(raw, k * 0x10 + 4)
            game_name, strat, tact = None, None, None
            if cards_p and 0 <= t < 64:
                d = cards_p + t * CARD_DATA_BYTES
                try:
                    game_name = string_text(ctx, d + CARD_NAME, 40)
                except Exception:
                    game_name = None
                dd = g.read(d + CARD_STRATEGIC, 8)
                strat, tact = _i(dd, 0) != 0, _i(dd, 4) != 0
            hand.append({'index': k, 'type': t, 'name': card_name(t, game_name), 'strategic': strat, 'tactical': tact,
                         'selected': bool(bits and bits[k >> 3] & (1 << (k & 7)))})
    # prices
    prices = {}
    try:
        cp = struct.unpack('<I', g.read(live(CONSTANTS_REF), 4))[0]
        c = g.read(cp + C_BUILD, 0x14)
        bought = _i(raw_l, me * L_BYTES + L_BOUGHT) if 0 <= me < len(leaders) else 0
        prices = {'build_base': _i(c, 0), 'build_step': _i(c, 4),
                  'card': min(_i(c, 8) + _i(c, 0xC) * bought, _i(c, 0x10))}
    except Exception:
        pass
    view = {'cg': cg, 'win': win, 'me': me, 'round': rnd, 'age': ctw.AGES[age] if age is not None and 0 <= age < 8 else age,
            'window': window, 'picking': _i(wh, W_PICKING - W_CUR_COUNTRY),
            'selected_card': _i(wh, W_SELECTED - W_CUR_COUNTRY),
            'arrow': (_i(wh, 0), _i(wh, W_CUR_LINK - W_CUR_COUNTRY)),
            'drag': struct.unpack('<i', g.read(win + W_DRAG, 4))[0],
            'teleport': _i(head, G_TELEPORT) != 0, 'ret': _i(head, G_RET), 'post': _i(head, G_POST),
            'game_end': _i(head, G_GAME_END) != 0, 'attacking_piece': _i(head, G_ATTACK_PIECE),
            'no_negotiation': struct.unpack('<H', g.read(cg + G_NO_NEGOTIATION + 8, 2))[0] != 0,
            'leaders': leaders, 'nodes': nodes, 'armies': armies, 'others': others, 'near': near, 'links': links,
            'hand': hand, 'prices': prices, 'choices': None, 'hide_depots': _i(head, G_HIDE_DEPOTS) != 0}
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
            t = _i(raw, k * 0x10 + 4)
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


def phase(v):
    """'ended', 'window' (a window over the map holds the input), 'place' / 'remove' (the game asks for a territory),
    'busy' (the turn is being played: the other nations move), or 'turn' (yours)."""
    if v['game_end']:
        return 'ended'
    if v['window']:
        return 'window'
    if v['picking'] == 1:
        return 'place'
    if v['picking'] == 7:
        return 'remove'
    if v['ret'] >= 0 or v['post'] != 0:
        return 'busy'
    return 'turn'


# -- names to indices ------------------------------------------------------------------------------------------------
def _match(items, word, key):
    w = str(word).strip().lower()
    for test in (lambda s: s == w, lambda s: s.startswith(w), lambda s: w in s):
        hit = [it for it in items if test((key(it) or '').lower())]
        if len(hit) == 1:
            return hit[0]
        if len(hit) > 1:
            raise ValueError('%r matches %d: %s' % (word, len(hit), ', '.join(key(h) for h in hit[:8])))
    return None


def find_node(v, word):
    """A territory by its number or name (exact, then the start, then a part)."""
    if word is None or str(word).strip() == '':
        raise ValueError('name the territory (its name or number, as campaign map lists them)')
    w = str(word).strip()
    if w.lstrip('-').isdigit():
        i = int(w)
        if 0 <= i < len(v['nodes']):
            return v['nodes'][i]
        raise ValueError('no territory %d (the map has %d)' % (i, len(v['nodes'])))
    hit = _match(v['nodes'], w, lambda n: n['name'])
    if not hit:
        raise ValueError('no territory named %r (campaign map lists them)' % w)
    return hit


def find_army(v, word):
    """One of your armies by its number (as campaign lists them) or the territory it stands on."""
    if word is None or str(word).strip() == '':
        raise ValueError('name the army: its number or the territory it stands on (campaign lists them)')
    w = str(word).strip()
    if w.isdigit():
        hit = [a for a in v['armies'] if a['piece'] == int(w)]
        if hit:
            return hit[0]
        raise ValueError('you have no army %s (%s)' % (w, ', '.join(str(a['piece']) for a in v['armies']) or 'none'))
    node = find_node(v, w)
    hit = [a for a in v['armies'] if a['node'] == node['node']]
    if not hit:
        raise ValueError('none of your armies stands on %s' % node['name'])
    return hit[0]


def find_nation(v, word):
    """Another nation (its leader record) by name, or the nation holding a named territory."""
    if word is None or str(word).strip() == '':
        raise ValueError('name the nation')
    others = [ld for ld in v['leaders'] if ld['leader'] != v['me']]
    hit = _match(others, word, lambda ld: ld['nation'])
    if hit:
        return hit
    try:
        node = find_node(v, word)
    except ValueError:
        raise ValueError('no nation named %r in this campaign' % word) from None
    if node['over'] < 0:
        raise ValueError('%s belongs to no nation (barbarians)' % node['name'])
    if node['over'] == v['me']:
        raise ValueError('%s is yours' % node['name'])
    return v['leaders'][node['over']]


def find_card(v, word):
    if word is None or str(word).strip() == '':
        raise ValueError('name the card: its number in your hand or its name (campaign lists them)')
    w = str(word).strip()
    if w.isdigit():
        hit = [h for h in v['hand'] if h['index'] == int(w)]
        if hit:
            return hit[0]
        raise ValueError('no card %s in your hand (you hold %d)' % (w, len(v['hand'])))
    hit = _match(v['hand'], w, lambda h: h['name'])
    if not hit:
        raise ValueError('no card named %r in your hand' % w)
    return hit


def node_name(v, i):
    return v['nodes'][i]['name'] if 0 <= i < len(v['nodes']) else '-'


def nation_of(v, i):
    return v['leaders'][i]['nation'] if 0 <= i < len(v['leaders']) else 'barbarians'


# -- planning: the checks a player would meet, before the round trip ----------------------------------------------------
def _need_turn(v, what):
    p = v['phase']
    if p == 'ended':
        raise RuntimeError('the campaign has ended')
    if p == 'window':
        raise RuntimeError('%s waits: a window is up over the map (%s): %s' % (what, v['window']['class'],
                                                                              v['window']['hint']))
    if p == 'busy':
        raise RuntimeError('%s waits: the turn is being played (the other nations move): campaign wait' % what)
    if p in ('place', 'remove'):
        raise RuntimeError('%s waits: the game asks you to %s an army first (campaign %s TERRITORY)' % (what, p, p))
    if v['picking'] >= 0:
        raise RuntimeError('%s waits: %s is on (campaign cancel leaves it)' % (what, MODES.get(v['picking'],
                                                                                              'a picking mode')))


def plan(verb, what, to, v):
    """-> {'kind': deferred kind or 'press', 'args': ..., 'label': ...} for an act verb; raises with the one line a
    player would meet instead. what / to: the words after the verb (army, card, choice / territory, nation)."""
    verb = (verb or '').lower()
    if verb not in ACT_VERBS:
        raise ValueError('unknown campaign verb %r: %s' % (verb, ', '.join(VERBS)))
    if verb == 'move':
        _need_turn(v, 'the move')
        if to is None:
            raise ValueError('campaign move ARMY TERRITORY: name where it goes')
        army = find_army(v, what)
        if v['drag'] >= 0 and v['drag'] != army['piece']:
            raise RuntimeError('a Teleport card waits for army %d: move that army' % v['drag'] if v['teleport'] else
                               'army %d is picked up: campaign cancel puts it back' % v['drag'])
        if army['moved'] and not army['dragging']:
            raise RuntimeError('army %d may not move this turn: armies gained during the current turn, or that '
                               'performed an overrun, may not move or support' % army['piece'])
        dest = find_node(v, to)
        return {'kind': 'ctw_move', 'args': {'piece': army['piece'], 'node': dest['node']},
                'label': 'army %d (%s) to %s' % (army['piece'], node_name(v, army['node']), dest['name'])}
    if verb == 'stay':
        _need_turn(v, 'the change')
        army = find_army(v, what)
        if army['move'] < 0 and army['attack'] < 0:
            raise RuntimeError('army %d has no move or attack to take back' % army['piece'])
        return {'kind': 'ctw_move', 'args': {'piece': army['piece'], 'node': army['node']},
                'label': 'army %d stays on %s' % (army['piece'], node_name(v, army['node']))}
    if verb in ('end', 'fight'):
        _need_turn(v, 'the turn' if verb == 'end' else 'the battle')
        attack = v['arrow'][0] >= 0 and v['arrow'][1] >= 0
        if verb == 'end' and attack:
            raise RuntimeError('an attack is chosen, so Next Turn would start the battle: campaign fight starts it, '
                               'campaign stay ARMY takes it back')
        if verb == 'fight' and not attack:
            raise RuntimeError('no attack is chosen: campaign move ARMY ENEMY_TERRITORY sets one up')
        return {'kind': 'press', 'button': 'start_button',
                'label': 'Next Turn (end the turn)' if verb == 'end' else 'Start (the battle)'}
    if verb == 'buy-card':
        _need_turn(v, 'the purchase')
        price = (v['prices'] or {}).get('card')
        me = v['leaders'][v['me']] if 0 <= v['me'] < len(v['leaders']) else {}
        if price is not None and me.get('tribute', 0) < price:
            raise RuntimeError('a card costs %d tribute; you have %d' % (price, me.get('tribute', 0)))
        return {'kind': 'press', 'button': 'random_card', 'label': 'buy a bonus card (%s tribute)' % price}
    if verb in ('place', 'remove'):
        mode = 1 if verb == 'place' else 7
        if v['phase'] == 'window':
            _need_turn(v, 'the %s' % verb)
        if v['picking'] != mode:
            raise RuntimeError('the game is not asking to %s an army now' % verb)
        node = find_node(v, to if to is not None else what)
        return {'kind': 'ctw_click', 'args': {'mode': mode, 'node': node['node']},
                'label': '%s an army on %s' % (verb, node['name'])}
    if verb == 'click':
        if v['phase'] == 'window':
            _need_turn(v, 'the click')
        if v['picking'] < 0:
            raise RuntimeError('no picking mode is on: nothing asks for a territory')
        node = find_node(v, to if to is not None else what)
        return {'kind': 'ctw_click', 'args': {'mode': v['picking'], 'node': node['node']},
                'label': 'territory %s (%s)' % (node['name'], MODES.get(v['picking'], 'mode %d' % v['picking']))}
    if verb == 'build':
        if not (v['picking'] == 2 and v['phase'] == 'turn'):
            _need_turn(v, 'the build')
        node = find_node(v, to if to is not None else what)
        if node['over'] != v['me']:
            raise RuntimeError('You may only upgrade your own territories.')
        p = v['prices'] or {}
        if 'build_base' in p:
            cost = p['build_base'] + p['build_step'] * node['level']
            have = v['leaders'][v['me']]['tribute']
            if have < cost:
                raise RuntimeError("You do not have enough Tribute to upgrade this territory's strength.  You need "
                                   '%d Tribute (you have %d).' % (cost, have))
        return {'kind': 'ctw_click', 'args': {'enter': 'build', 'mode': 2, 'node': node['node']},
                'label': 'build in %s (level %d)' % (node['name'], node['level'])}
    if verb in DIPLO:
        _need_turn(v, 'the offer')
        button, mode = DIPLO[verb]
        if verb == 'buy':
            node = find_node(v, to if to is not None else what)
            if node['over'] == v['me']:
                raise RuntimeError('%s is already yours' % node['name'])
            return {'kind': 'ctw_click', 'args': {'enter': button, 'mode': mode, 'node': node['node']},
                    'label': 'offer to buy %s from the %s' % (node['name'], nation_of(v, node['over']))}
        if verb == 'negotiate' and v['no_negotiation']:
            raise RuntimeError("this campaign has no negotiation (the diplomacy window's Negotiate button is disabled)")
        ld = find_nation(v, to if to is not None else what)
        stance = ld.get('stance')
        if verb == 'peace' and stance != 'war':
            raise RuntimeError('you are not at war with the %s (%s): ally offers an alliance' % (ld['nation'], stance))
        if verb == 'ally' and stance != 'peace':
            raise RuntimeError('an alliance needs peace with the %s first (now %s)' % (ld['nation'], stance))
        if verb == 'war' and stance == 'war':
            raise RuntimeError('you are already at war with the %s' % ld['nation'])
        return {'kind': 'ctw_click', 'args': {'enter': button, 'mode': mode, 'nation': ld['leader']},
                'label': '%s: the %s' % ({'vassal': 'offer to make a vassal of', 'peace': 'offer peace to',
                                          'ally': 'offer an alliance to', 'war': 'declare war on',
                                          'negotiate': 'negotiate with'}[verb], ld['nation'])}
    if verb == 'card':
        if not (v['picking'] == 0 and v['phase'] == 'turn'):
            _need_turn(v, 'the card')
        card = find_card(v, what)
        if card['strategic'] is False:
            raise RuntimeError('%s is not a strategic card: it is played in a battle (the cards window before '
                               'one: campaign pick)' % card['name'])
        node = find_node(v, to)
        return {'kind': 'ctw_card', 'args': {'card': card['index'], 'node': node['node']},
                'label': 'play %s on %s' % (card['name'], node['name'])}
    if verb == 'pick':
        win = v['window']
        if not win or win['class'] not in ('ConquestPickCardWin', 'ConquestWonderWin', 'ConquestCardWin'):
            raise RuntimeError('no choice to make: campaign pick answers the card purchase, the wonder and the '
                               'battle cards windows%s' % (' (up now: %s)' % win['class'] if win else ''))
        choices = v['choices'] or []
        if win['class'] == 'ConquestWonderWin' and not choices:
            # ConquestWonderWin::init fills the list (ConquestGame::find_available_wonders); empty, the game greys OK
            raise ValueError('no wonder to choose: the game found none available here (its OK is greyed out); '
                             'modal --press cancel closes the window and plays no card')
        w = str(what if what is not None else '').strip()
        if w.isdigit():
            n = int(w)
            if win['class'] == 'ConquestWonderWin' and not 0 <= n < len(choices):
                raise ValueError('choose a wonder 0..%d' % (len(choices) - 1))
            hit = next((c for c in choices if c[0] == n), None) if win['class'] == 'ConquestCardWin' else (
                choices[n] if 0 <= n < len(choices) else None)
            if hit is None:
                raise ValueError('no choice %d: %s' % (n, '; '.join('%d %s' % c for c in choices)))
        else:
            hit = _match(choices, w, lambda c: c[1]) if w else None
            if not hit:
                raise ValueError('choose one of: %s' % '; '.join('%d %s' % c for c in choices))
        return {'kind': 'ctw_pick', 'args': {'choice': hit[0]}, 'label': 'choose %s' % hit[1],
                'pause': win['class'] == 'ConquestCardWin'}
    # cancel
    if v['phase'] == 'window':
        _need_turn(v, 'the cancel')
    return {'kind': 'ctw_cancel', 'args': {}, 'label': 'cancel (the right click)'}


# -- the map in text ---------------------------------------------------------------------------------------------------
PHASE_LINES = {
    'ended': 'the campaign has ended',
    'busy': 'the turn is being played: the other nations move (campaign wait)',
    'place': 'the game asks you to place new armies: campaign place TERRITORY (one of your own, without an army)',
    'remove': 'the game asks you to remove an army: campaign remove TERRITORY',
    'turn': 'your turn',
}


def army_line(v, a):
    where = node_name(v, a['node'])
    if a['attack'] >= 0:
        doing = 'attacks %s (%s): campaign fight starts the battle' % (node_name(v, a['attack']),
                                                                      nation_of(v, v['nodes'][a['attack']]['over'])
                                                                      if 0 <= a['attack'] < len(v['nodes']) else '?')
    elif a['move'] >= 0:
        doing = 'moves to %s at the end of the turn' % node_name(v, a['move'])
    elif a['moved']:
        doing = 'may not move this turn'
    else:
        doing = 'ready'
    near = v['near'].get(a['node'])
    out = '  army %d on %s: %s' % (a['piece'], where, doing)
    if near:
        out += '; next to ' + ', '.join(neighbour_text(v, n) for n in near if 0 <= n < len(v['nodes']))
    return out


def adjacent(v, t):
    """The territories linked to t, from the links read (a link goes both ways)."""
    return set(v['near'].get(t, [])) | {n for n, ns in v['near'].items() if t in ns}


def side_of(v, tribe):
    """A nation's side: its overlord when it is a vassal."""
    ld = v['leaders'][tribe] if 0 <= tribe < len(v['leaders']) else None
    return ld['vassal_of'] if ld and ld['vassal_of'] >= 0 else tribe


def support(v, t):
    """-> (your armies next to t, its side's armies on or next to t): the armies that would join a battle for t
    (ConquestNode::num_supporting_armies counts a side's armies in the territories linked to the battlefield). Only
    the armies in the view count, so with Matrix Vision off only those the map shows."""
    adj = adjacent(v, t)
    side = v['nodes'][t]['over']
    mine = sum(1 for a in v['armies'] if a['node'] in adj)
    theirs = sum(1 for a in v['others'] if side >= 0 and side_of(v, a['tribe']) == side
                 and (a['node'] == t or a['node'] in adj))
    return mine, theirs


def rewards(node, depot=True):
    """What a territory holds, in the territory box's order: ['rare resource Oil', 'bonus card Elephants',
    'wonder Colossus', 'tribute 50', 'supply depot', '2 nuclear missiles']. A rare resource or wonder of a later age
    says so (the box leaves it out until then)."""
    later = ' (a later age)'
    out = []
    if node.get('rare', -1) >= 0:
        out.append('rare resource %s%s' % (node.get('rare_name') or 'type %d' % node['rare'],
                                           '' if node.get('rare_avail', True) else later))
    if node.get('card'):
        out.append('bonus card ' + node['card'])
    if node.get('wonder', -1) >= 0 and (node.get('wonder_name') or 'wonder_avail' in node):
        out.append('wonder %s%s' % (node.get('wonder_name') or 'type %d' % node['wonder'],
                                    '' if node.get('wonder_avail', True) else later))
    if node.get('tribute', 0) > 0:
        out.append('tribute %d' % node['tribute'])
    if depot and node.get('depot'):
        out.append('supply depot')
    if node.get('nukes', 0) > 0:
        out.append('%d nuclear missile%s' % (node['nukes'], '' if node['nukes'] == 1 else 's'))
    return out


def neighbour_text(v, n):
    """'Sonora (Aztecs, strength 1; gains: tribute 50, supply depot; 2 of your armies next to it, 1 of theirs on or
    next to it)': what capturing it gains (the territory box's lines) and the armies that would join the battle."""
    node = v['nodes'][n]
    if node['over'] == v['me']:
        return '%s (yours%s)' % (node_name(v, n), ', supply depot' if node.get('depot') else '')
    parts = []
    gains = rewards(node)
    if gains:
        parts.append('gains: ' + ', '.join(gains))
    if node.get('eliminates'):
        parts.append('capturing it eliminates the %s' % nation_of(v, node['owner']))
    mine, theirs = support(v, n)
    fight = (['%d of your armies next to it' % mine] if mine else []) + \
        (['%d of theirs on or next to it' % theirs] if theirs else [])
    if fight:
        parts.append(', '.join(fight))
    return '%s (%s, strength %d%s%s)' % (node_name(v, n), nation_of(v, node['over']), node['level'],
                                        ', capital' if node['capital'] else '', ''.join('; ' + p for p in parts))


def view_lines(v, filtered=False, everything=False):
    if not v:
        return ['no campaign map is up (ctw starts a campaign)']
    me = v['leaders'][v['me']] if 0 <= v['me'] < len(v['leaders']) else {}
    lines = ['Conquer the World, round %s, %s Age: %s' % (
        v['round'], v['age'], ('a window is up: %s (%s)' % (v['window']['class'], v['window']['hint'])
                               if v['phase'] == 'window' else PHASE_LINES[v['phase']]))]
    if v['picking'] >= 0 and v['phase'] not in ('place', 'remove'):
        lines.append('picking mode: %s (campaign click TERRITORY, or campaign cancel)' % MODES.get(v['picking'],
                                                                                              v['picking']))
    if v['teleport']:
        lines.append('a Teleport card waits for its army %d: campaign move %d TERRITORY' % (v['drag'], v['drag']))
    if v['choices']:
        lines.append('choices: ' + '; '.join('%d %s' % c for c in v['choices']) + ' (campaign pick N)')
    p = v['prices'] or {}
    lines.append('you: %s, tribute %s; a bonus card costs %s; building costs %s + %s a level' % (
        me.get('nation'), me.get('tribute'), p.get('card', '?'), p.get('build_base', '?'), p.get('build_step', '?')))
    lines.append('your armies (%d):' % len(v['armies']) if v['armies'] else 'your armies: none')
    lines += [army_line(v, a) for a in v['armies']]
    if v['hand']:
        lines.append('your cards: ' + '; '.join('%d %s%s%s' % (
            h['index'], h['name'], ' (strategic: campaign card %d TERRITORY)' % h['index'] if h['strategic'] else
            ' (battle)' if h['tactical'] else '', ' [chosen for the battle]' if h['selected'] else '')
            for h in v['hand']))
    own = [n for n in v['nodes'] if n['over'] == v['me']]
    lines.append('your territories (%d): %s' % (len(own), ', '.join('%s L%d%s%s%s' % (
        n['name'], n['level'], ' capital' if n['capital'] else '', ' wonder' if n['wonder'] >= 0 else '',
        ' supply depot' if n.get('depot') else '') for n in own)))
    for ld in v['leaders']:
        if ld['leader'] == v['me'] or not any(n['over'] == ld['leader'] for n in v['nodes']):
            continue
        held = [n for n in v['nodes'] if n['over'] == ld['leader']]
        if not everything and ld['stance'] == 'peace' and len(held) <= 1:
            continue
        armies = [a for a in v['others'] if a['tribe'] == ld['leader'] and (a['visible'] or not filtered)]
        lines.append('  %s (%s): %d territor%s%s, %d arm%s%s' % (
            ld['nation'], ld['stance'], len(held), 'y' if len(held) == 1 else 'ies',
            '' if filtered or ld['tribute'] is None else ', tribute %d' % ld['tribute'], len(armies),
            'y' if len(armies) == 1 else 'ies', ', vassal of %s' % nation_of(v, ld['vassal_of'])
            if ld['vassal_of'] >= 0 else ''))
    return lines


def map_lines(v, filtered=False, max_=200):
    lines = ['%d territories (number name: owner, level, army, next to)' % len(v['nodes'])]
    seen_armies = {a['node'] for a in v['armies']} | {a['node'] for a in v['others'] if a['visible'] or not filtered}
    for n in v['nodes'][:max_]:
        owner = 'yours' if n['over'] == v['me'] else nation_of(v, n['over'])
        lines.append('  %d %s: %s, L%d%s%s%s%s%s%s%s' % (
            n['node'], n['name'], owner, n['level'], ' capital' if n['capital'] else '',
            ' wonder' if n['wonder'] >= 0 else '', ' supply depot' if n.get('depot') else '',
            ' army' if n['node'] in seen_armies else '',
            '; holds: ' + ', '.join(rewards(n, depot=False)) if rewards(n, depot=False) else '',
            '; capturing it eliminates the %s' % nation_of(v, n['owner']) if n.get('eliminates') else '',
            '; next to ' + ', '.join(str(k) for k in v['near'].get(n['node'], [])) if v['near'].get(n['node']) else ''))
    if len(v['nodes']) > max_:
        lines.append('  ... %d more (--max)' % (len(v['nodes']) - max_))
    return lines


def filtered_view(v):
    """The view as the player may know it with Matrix Vision off: the other nations' tribute and the armies the
    map does not show (ConquestPiece::visible clear) are dropped, and so is what the territory box leaves out (supply
    depots while the campaign hides them, a rare resource or wonder of a later age); ownership, levels, stances and
    the rest of the box stay (the map shows them)."""
    if not v:
        return v
    out = dict(v)
    hide = v.get('hide_depots')
    out['nodes'] = [dict(n, depot=bool(n.get('depot')) and not hide,
                         rare=n.get('rare', -1) if n.get('rare_avail', True) else -1,
                         wonder=n['wonder'] if n.get('wonder_avail', True) else -1) for n in v['nodes']]
    out['leaders'] = [ld if ld['leader'] == v['me'] else dict(ld, tribute=None) for ld in v['leaders']]
    out['others'] = [a for a in v['others'] if a['visible']]
    return out


def find_control(g, root, name, limit=3000):
    """The visible window named name under root (depth first, as windows.controls walks), as a windows-style record
    with addr, class, name and disabled; None when absent or hidden."""
    import windows
    ctx = g.ctx()
    seen = [0]

    def walk(p, depth):
        if seen[0] >= limit or depth > 10:
            return None
        seen[0] += 1
        try:
            head = g.read(p, 0x150)
        except Exception:
            return None
        flags = _u(head, windows.W_FLAGS)
        if not flags & windows.VISIBLE:
            return None
        if depth and windows._text(ctx, p + windows.W_NAME) == name:
            return {'addr': p, 'class': windows._class(ctx, p), 'name': name,
                    'disabled': bool(flags & windows.DISABLED)}
        n = _i(head, windows.W_CHILDREN + 4)
        data = _u(head, windows.W_CHILDREN + 0x10)
        if data and 0 < n <= 400:
            for c in struct.unpack('<%dI' % n, g.read(data, 4 * n)):
                if c:
                    hit = walk(c, depth + 1)
                    if hit:
                        return hit
        return None
    return walk(root, 0)


def result_lines(verb, label, res, v_after):
    """The reply after an act: what was done, then what the game did (its own line when it refused)."""
    res = res or {}
    if res.get('error'):
        return ['%s: the game refused: %s' % (label, res['error'])], False
    lines = ['%s: done by the engine (no mouse)' % label]
    if verb in ('move', 'stay') and v_after:
        a = next((x for x in v_after['armies'] if x['piece'] == res.get('piece')), None)
        code = res.get('code')
        if a:
            lines.append(army_line(v_after, a).strip())
        if code is not None and code not in (1, 2) and verb == 'move' and a and a['move'] < 0 and a['attack'] < 0:
            lines.append('the game\'s answer: %s' % DROP_CODES.get(code, 'code %s' % code))
            return lines, False
    if res.get('wonder') is not None:
        lines.append('wonder type %d chosen' % res['wonder'])
    if res.get('window') == 'ConquestCardWin':
        lines.append('card %s %s' % (res.get('choice'), 'chosen for the battle' if res.get('chosen') else
                                     'back in the available list' if res.get('moved') else
                                     'did not move (the game refused it, or a window answered: modal)'))
    return lines, True


# -- the op ------------------------------------------------------------------------------------------------------------
class CampaignOps:
    """Daemon mixin: op_campaign."""

    def _ctw_fns(self, g):
        cache = getattr(self, '_ctw_fn_cache', None)
        if cache and cache[0] is g.sym:
            return cache[1]
        fns = {k: g.sym.addr(v) for k, v in FUNCS.items()}
        self._ctw_fn_cache = (g.sym, fns)
        return fns

    def _ctw_view(self, g, neighbors='armies'):
        v = read_view(g, neighbors)
        if v is None:
            raise RuntimeError('no campaign map is up (ctw starts a campaign; after a battle the map comes back by '
                               'itself)')
        return v

    def _ctw_run(self, g, kind, args, label, wait_s=3.0):
        """Queue one deferred call (hooks/deferred-calls.js) and wait until it ran: -> (state, modal class now).
        A call that opened a window stays 'running' inside it: returned at once, the window named."""
        import ctw
        from rules import input_allowed
        st = g.rpc.status()
        ok, why = input_allowed(st.get('mp'), False)
        if not ok:
            raise RuntimeError(why)
        win0 = ctw.modal_window(g)[1]
        d = g.job('defer', dict(args, kind=kind), 5000)
        end, s = time.time() + wait_s, {'state': 'queued'}
        while time.time() < end:
            s = g.job('defer_state', {'id': d['id']}, 5000)
            if s['state'] == 'error':
                raise RuntimeError('%s: %s' % (label, s['error']))
            if s['state'] == 'done':
                break
            if s['state'] == 'running':
                name, addr = ctw.modal_window(g)
                if addr and addr != win0:
                    break
            time.sleep(0.05)
        if s['state'] == 'queued':
            g.job('defer_state', {'id': d['id'], 'cancel': True}, 5000)
            raise RuntimeError('%s: the call did not run in %d s (the game did not run its timer: is it loading or '
                               'stuck?); nothing was done' % (label, wait_s))
        g.info['played'] = True
        return s, ctw.modal_window(g)[0]

    def op_campaign(self, verb='show', what=None, to=None, max=40, timeout=30):
        """The Conquer the World map by the engine (Play-by-Wire): read it, and act as the clicks do (campaign.py)."""
        g = self._game()
        verb = (verb or 'show').lower().replace('_', '-')
        filtered = getattr(self._tl, 'mode', 'run') == 'filtered'
        if verb not in VERBS:
            raise ValueError('unknown campaign verb %r: %s' % (verb, ', '.join(VERBS)))
        if verb in ('show', 'map', 'wait'):
            if verb == 'wait':
                end = time.time() + min(float(timeout or 30), WAIT_MAX_S)
                v = self._ctw_view(g)
                while v['phase'] == 'busy' and time.time() < end:
                    time.sleep(0.5)
                    v = read_view(g)
                    if v is None:
                        return {'phase': None, 'lines': ['the campaign map is gone (a battle started, or the campaign '
                                                         'ended): state and look tell what is up']}
            else:
                v = self._ctw_view(g, 'all' if verb == 'map' else 'armies')
            shown = filtered_view(v) if filtered else v
            lines = map_lines(shown, filtered, int(max or 200)) if verb == 'map' else view_lines(shown, filtered)
            if verb == 'wait' and v['phase'] == 'busy':
                lines.insert(0, 'still the other nations\' turn after %d s' % min(float(timeout or 30), WAIT_MAX_S))
            return {'phase': v['phase'], 'window': (v['window'] or {}).get('class'), 'picking': v['picking'],
                    'lines': lines}
        t0 = time.time()
        v = self._ctw_view(g)
        p = plan(verb, what, to, v)
        if p['kind'] == 'press':
            rec = find_control(g, v['win'], p['button'])
            if not rec:
                raise RuntimeError('%s: the panel shows no %s button now' % (p['label'], p['button']))
            if rec['disabled']:
                raise RuntimeError('%s: the %s button is disabled (dimmed)' % (p['label'], p['button']))
            s, now = self._ctw_run(g, 'press', {'btn': rec['addr'], 'root': v['win']}, p['label'])
            res, ok = {}, True
            lines = ['%s: pressed by the engine (no mouse)' % p['label']]
        else:
            if p.get('pause'):
                time.sleep(0.4)             # ConquestCardWin ignores a click within 350 ms of a double click
            args = dict(p['args'], fn=self._ctw_fns(g), cg=g.sym.addr(CG_REF))
            s, now = self._ctw_run(g, p['kind'], args, p['label'])
            res = s.get('result') or {}
            after = None
            try:
                after = read_view(g)
            except Exception:
                after = None
            lines, ok = result_lines(verb, p['label'], dict(res, piece=p['args'].get('piece')), after)
        waits = s['state'] == 'running'
        if waits:
            lines[0] = '%s: the engine made the click (no mouse)' % p['label']
            hint = WINDOW_HINTS.get(now, 'modal reads it, modal --press answers it')
            lines.append('the game asks: %s is up (%s); the act finishes when it is answered' % (now, hint))
        elif now and now != 'ConquestWin':
            lines.append('window up now: %s (%s)' % (now, WINDOW_HINTS.get(now, 'modal reads it, modal --press '
                                                                             'answers it')))
        result = {'verb': verb, 'label': p['label'], 'waiting': waits, 'modal': now, 'frame': s.get('frame'),
                  'result': res}
        if not ok:
            raise RuntimeError('; '.join(lines))
        self._record('campaign', {'verb': verb, 'what': what, 'to': to}, dict(result, lines=lines[:3]), t0,
                     s.get('frame'))
        return dict(result, lines=lines)
