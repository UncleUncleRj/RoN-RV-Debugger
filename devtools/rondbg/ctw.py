"""Conquer the World: start a new campaign, and read the campaign's state.

A new campaign: the game starts with the menu loop's next game set to Conquer the World, so it opens on the
campaign setup screen; the nation list and the nation's introduction are answered in the game (rpc early's
nextGame, rpc ctwskip); two clicks remain, on the setup screen, made with the same virtual input as play and
checked against the game's modal window (Window::modal and the class of its vtable) and the setup window's
fields. Click points are client pixels of the 1920x1080 window rondbg makes by default (another --size moves
them).
"""
import struct
import time
from pathlib import Path

CTW_SIZE = '1920x1080'
GAME_TYPE_CTW = 9                   # GameIndex: Main::run_game_loop case 9 -> Game::run_solo(0,1,0)
MENU_SETTLE_S = 1.5                 # the main menu ignores a click made as it opens (observed)
SCREEN_SETTLE_S = 0.5               # the setup screen; a missed click is repeated (op_ctw)
# The game's own windows, by the class of the modal window's vtable:
#   (TopMenu, the main menu, only when the next-game start fails) -> ConquestSetupWin (the campaign list)
#   -> ConquestWin (the strategic map); the nation list and ConquestIntroWin are answered in the game
MAIN_MENU_CTW = (955, 529)          # "Conquer the World Campaigns" on the main menu (fallback)
WORLD_TILE = (1125, 650)            # "The Entire World" (map_index 4, every nation available)
WORLD_INDEX = 4
NEW_CAMPAIGN = (956, 820)
# The stock nations by tribe index, the order of the PLAYER#_TRIBE list the game writes into autostart.ini;
# used only when that file has no list (nation_names)
TRIBES = ('Aztecs', 'Maya', 'Inca', 'Bantu', 'Nubians', 'Greeks', 'Romans', 'Egyptians', 'Turks', 'Spanish',
          'French', 'British', 'Germans', 'Russians', 'Chinese', 'Japanese', 'Koreans', 'Mongols', 'Iroquois',
          'Lakota', 'Americans', 'Indians', 'Dutch', 'Persians')
MAX_TRIBES = 24                     # ConquestSetupWin::on_button_clicked turns a tribe above 0x17 into Random
# rise.pdb: ConquestSetupWin +0x9B8 difficulty, +0x9BC tribe, +0x9C0 map_index
SETUP_TRIBE, SETUP_MAP = 0x9BC, 0x9C0
DIFFICULTIES = ('Easiest', 'Easy', 'Moderate', 'Tough', 'Hard', 'Toughest')
AGES = ('Ancient', 'Classical', 'Medieval', 'Gunpowder', 'Enlightenment', 'Industrial', 'Modern', 'Information')
# rise.pdb: ConquestGame (GameAccess::conquest_game), ConquestLeader (0x484 bytes), ConquestNode (0xAC bytes)
CG = 'GameAccess::conquest_game'
LEADER_BYTES, NODE_BYTES = 0x484, 0xAC
L_TRIBE, L_NODES, L_TRIBUTE, L_STRENGTH, L_VASSAL, L_ACTIVE, L_VALID = 0x4, 0x14, 0x20, 0x28, 0x44, 0x34A, 0x349
L_STANCES = 0x60                    # int[24]: 0 war, 1 peace, 2 ally, 3 vassal (conquestrules.xml stances)
STANCES = ('war', 'peace', 'ally', 'vassal')
N_OWNER, N_LEVEL, N_NAME = 0x0, 0x4, 0x68


def nation_names():
    """The nations by tribe index, as the game names them: the PLAYER#_TRIBE list it writes into
    autostart.ini on every start (so a mod's nations and another language come with it), without its
    Random entry: the game folder's list from its data files or its last run (nationlist), else the file's; the
    stock list when none has one."""
    try:
        import nationlist
        from common import GAME
        kept = nationlist.nations(GAME)
    except Exception:
        kept = None
    if kept:
        return kept[:MAX_TRIBES]
    try:
        from common import USER_DIR
        from settings import get_ini
        v = get_ini((USER_DIR / 'autostart.ini').read_bytes(), 'OPTIONS', 'PLAYER#_TRIBE')
    except Exception:
        v = None
    names = [x.strip() for x in v.split(',')] if v else []
    while names and (not names[-1] or names[-1].lower() == 'random'):
        names.pop()
    return names[:MAX_TRIBES] if len(names) >= 2 else list(TRIBES)


def clear_start_marker(game_dir):
    """The plugin loader's safe-start marker, <game>\\plugins\\.start-marker: the loader deletes it once the main
    menu draws or a battle runs. A Conquer the World start does neither (the menu loop's next game skips the main
    menu, and the strategic map is no battle), so the marker would stay and the next start load no plugins.
    Called once the start has reached a game screen: a marker reading "loaded" (every plugin loaded) is deleted,
    as the loader would at the main menu; any other is the loader's to read. True when one was deleted; never
    raises."""
    marker = Path(game_dir) / 'plugins' / '.start-marker'
    try:
        if marker.read_bytes().strip() != b'loaded':
            return False
        marker.unlink()
        return True
    except OSError:
        return False


def nation_tribe(nation):
    """(tribe index, name) for a nation name; Random -> (-1, 'Random'). Raises naming the ones that work."""
    want = (nation or 'Americans').strip().lower()
    if want == 'random':
        return -1, 'Random'
    names = nation_names()
    for i, n in enumerate(names):
        if n.lower() == want:
            return i, n
    raise ValueError('a new CtW campaign can start as Random or %s, not %r' % (', '.join(sorted(names)), nation))


def modal_window(g):
    """(name, address) of the game's modal window: its class from the vtable, else the global it is."""
    from paths import dyn_class, in_exe, root_value, va_of
    ctx = g.ctx()
    v = root_value(ctx, 'Window::modal')
    p = struct.unpack('<I', ctx.read(v.addr, 4))[0]
    if not p:
        return None, 0
    name = dyn_class(ctx, p)
    if not name and in_exe(ctx, p):
        name = ctx.sym.name_at(va_of(ctx, p))
    return name or 'window at 0x%X' % p, p


def wait_modal(g, names, timeout, alive=None):
    """Wait until the modal window is one of names; -> (name, address). Raises with what is open instead."""
    end = time.time() + timeout
    last = (None, 0)
    while time.time() < end:
        if alive and not alive():
            raise RuntimeError('the game closed while waiting for %s' % ' or '.join(names))
        try:
            last = modal_window(g)
        except Exception:
            last = (None, 0)
        if last[0] in names:
            return last
        time.sleep(0.25)
    raise RuntimeError('waited %d s for the game to show %s, but it shows %s ("look" to see it)' % (
        timeout, ' or '.join(names), last[0] or 'no modal window'))


def read_i32(g, addr):
    """The signed dword at a live address of the game."""
    return struct.unpack('<i', g.read(addr, 4))[0]


def summary(g):
    """The campaign in game terms, or None when no campaign is loaded: round and age, the player's nation,
    tribute and territories, and every nation still in it with its territories and stance to the player."""
    from paths import evaluate, read_number, string_text
    ctx = g.ctx()
    try:
        if not read_number(ctx, CG + '.initialized'):
            return None
        win = struct.unpack('<I', g.read(evaluate(ctx, CG + '.conquest_win').addr, 4))[0]
    except Exception:
        return None
    if not win:
        return None
    num = lambda f: read_number(ctx, CG + '.' + f)      # noqa: E731
    me = num('player_tribe')
    age = num('cur_age')
    leader_count = num('conquest_leaders.length')
    leader_list = struct.unpack('<I', g.read(evaluate(ctx, CG + '.conquest_leaders.list').addr, 4))[0]
    node_count = num('conquest_nodes.length')
    node_list = struct.unpack('<I', g.read(evaluate(ctx, CG + '.conquest_nodes.list').addr, 4))[0]
    nodes = []
    if node_list and 0 < node_count <= 512:
        raw = g.read(node_list, node_count * NODE_BYTES)
        for i in range(node_count):
            o = i * NODE_BYTES
            owner, level = struct.unpack_from('<ii', raw, o + N_OWNER)
            try:
                name = string_text(ctx, node_list + o + N_NAME, 40)
            except Exception:
                name = None
            nodes.append({'node': i, 'name': name or '#%d' % i, 'owner': owner, 'level': level})
    leaders = []
    stances_me = None
    names = nation_names()
    if leader_list and 0 < leader_count <= 64:
        raw = g.read(leader_list, leader_count * LEADER_BYTES)
        for i in range(leader_count):
            o = i * LEADER_BYTES
            tribe, held = struct.unpack_from('<ii', raw, o + L_TRIBE)[0], struct.unpack_from('<i', raw, o + L_NODES)[0]
            tribute, strength = struct.unpack_from('<i', raw, o + L_TRIBUTE)[0], struct.unpack_from('<i', raw, o + L_STRENGTH)[0]
            vassal = struct.unpack_from('<i', raw, o + L_VASSAL)[0]
            if i == me:
                stances_me = struct.unpack_from('<24i', raw, o + L_STANCES)
            leaders.append({'leader': i, 'nation': names[tribe] if 0 <= tribe < len(names) else 'tribe %d' % tribe,
                            'territories': held, 'tribute': tribute, 'strength': strength, 'vassal_of': vassal,
                            'valid': bool(raw[o + L_VALID]), 'active': bool(raw[o + L_ACTIVE])})
    for ld in leaders:
        if stances_me and ld['leader'] != me and 0 <= ld['leader'] < 24:
            s = stances_me[ld['leader']]
            ld['stance'] = STANCES[s] if 0 <= s < len(STANCES) else str(s)
        ld['names'] = [n['name'] for n in nodes if n['owner'] == ld['leader']]
    mine = next((ld for ld in leaders if ld['leader'] == me), None)
    return {'round': num('cur_round'), 'age': AGES[age] if 0 <= age < len(AGES) else age,
            'turns_per_age': num('scen_per_age'), 'ending_age': AGES[num('ending_age')] if 0 <= num('ending_age') < 8 else None,
            'difficulty': DIFFICULTIES[num('difficulty')] if 0 <= num('difficulty') < len(DIFFICULTIES) else None,
            'map': string_text(ctx, evaluate(ctx, CG + '.map_name').addr, 60) or None,
            'player_tribe': me, 'you': mine, 'leaders': leaders, 'nodes': nodes,
            'unowned': [n['name'] for n in nodes if n['owner'] < 0]}


def shared_summary(s):
    """summary() as the player may know it on In sight: the map's owners, ages and stances stay (the campaign map
    shows them); the other nations' tribute and strength go (not shown to the player, so not let through)."""
    if not s:
        return s
    out = dict(s)
    leaders = []
    for ld in s.get('leaders') or []:
        if ld is s.get('you'):
            leaders.append(dict(ld))
            out['you'] = leaders[-1]
        else:
            leaders.append(dict(ld, tribute=None, strength=None))
    out['leaders'] = leaders
    return out


def summary_lines(s):
    """summary() as the lines the agent reads: the campaign, you, the nations that matter, the rest counted."""
    if not s:
        return []
    me = s['you'] or {}
    lines = ['Conquer the World%s: round %s, %s Age (%s turns an age, ends in the %s Age), %s' % (
        ' (%s)' % s['map'] if s.get('map') else '', s['round'], s['age'], s['turns_per_age'], s['ending_age'],
        s['difficulty'] or '?'),
        'you: %s, tribute %s, %d territor%s: %s' % (me.get('nation'), me.get('tribute'), len(me.get('names') or []),
                                                  'y' if len(me.get('names') or []) == 1 else 'ies',
                                                  ', '.join(me.get('names') or []) or 'none')]
    rivals = [ld for ld in s['leaders'] if ld is not s['you'] and ld['names']]
    rivals.sort(key=lambda ld: -len(ld['names']))
    # few lines for an agent to read each turn: a nation is listed when it matters (more than its homeland,
    # not at peace, or someone's vassal); the rest are counted
    plain = [ld for ld in rivals if len(ld['names']) <= 1 and ld.get('stance') == 'peace' and ld['vassal_of'] < 0]
    for ld in (ld for ld in rivals if ld not in plain):
        lines.append('  %s (%s): %d%s%s: %s' % (
            ld['nation'], ld.get('stance', '?'), len(ld['names']),
            '' if ld.get('tribute') is None else ', tribute %d' % ld['tribute'],
            ', vassal of %s' % s['leaders'][ld['vassal_of']]['nation'] if 0 <= ld['vassal_of'] < len(s['leaders']) else '',
            ', '.join(ld['names'][:8]) + (' ...' if len(ld['names']) > 8 else '')))
    if plain:
        lines.append('  %d more at peace with their homeland only: %s' % (len(plain), ', '.join(
            '%s (%s)' % (ld['nation'], ld['names'][0]) for ld in plain)))
    lines.append('  unowned: %d (barbarians)' % len(s['unowned']))
    return lines
