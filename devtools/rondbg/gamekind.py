"""What kind of game runs: single player or online, and which kind of match (Quick Battle, Conquer the World, a
scenario...), with a battle's game style, rules and map.

game_type (rise_z.map ?game_type@@3W4GameIndex@@A, enum GameIndex in rise.pdb) is the mode Main::run_game_loop
switches on and keeps while the game of that mode runs (0x00595F40: case 1 runs Game::run_solo, case 9 the
Conquer the World campaign, cases 3 to 5 Game::run_gamespy, the online lobby). A battle's setup is the option
bytes GameInfo::data (Game::info +0x18, one byte per setup option in autostart.ini's key order, Atlas
devtools.html#autostart): byte 0 team_style, 1 map_style, 2 map_size, 6 game_rules. Each byte indexes the list
the game writes into autostart.ini's [OPTIONS] (in the game's language); battle.STOCK stands in without it.
"""
import re

import battle

# GameIndex -> what the window calls it; None: not a game (menus, tools)
GAME_TYPES = {
    1: 'Quick Battle', 2: 'Multiplayer', 3: 'Online game', 4: 'Online quick match', 5: 'Online game',
    6: 'Scenario', 7: 'Scenario', 8: 'Scenario', 9: 'Conquer the World', 10: 'Tutorial', 11: 'Skill test',
    13: 'Replay', 14: 'Unit balance test', 15: 'Scenario editor', 16: 'Unit editor', 17: 'Saved game',
}
ONLINE_TYPES = frozenset((3, 4, 5))
# the setup bytes the window names, in GameInfo::data order (index, autostart key)
OPTION_BYTES = (('team_style', 0, 'gamestyles'), ('map_style', 1, 'mapstyles'), ('map_size', 2, 'mapsizes'),
                ('game_rules', 6, 'gamerules'))
BATTLE_TYPES = frozenset((1, 2, 3, 4, 5, 17))       # the ones played from the battle setup (options apply)
_ICON = re.compile(r'^#ICON\d+')

_lists = {'key': None, 'lists': {}}


def option_lists(data, keys=None):
    """autostart.ini's bytes -> {key: [names]} in the game's own order (the index the setup byte holds). keys:
    the autostart keys to list (default: the four the window names, OPTION_BYTES)."""
    from settings import get_ini
    out = {}
    for key in keys or [k for _f, _i, k in OPTION_BYTES]:
        got = battle._split(get_ini(data, 'OPTIONS', key)) if data else []
        out[key] = [_ICON.sub('', n) for n in (got or battle._split(battle.STOCK.get(key, '')))]
    return out


def cached_lists():
    """option_lists of autostart.ini in the game's settings folder, read again only when the file changes."""
    from common import USER_DIR
    p = USER_DIR / 'autostart.ini'
    try:
        st = p.stat()
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key != _lists['key'] or not _lists['lists']:
        try:
            data = p.read_bytes() if key else b''
        except OSError:
            data = b''
        _lists['lists'] = option_lists(data)
        _lists['key'] = key
    return _lists['lists']


def describe(st, online=False, lists=None, quick=None):
    """st: the game's status (rpc status: gameType, opts, mp, playing); online: the engine started the
    game with Steam and the lobby (start --online); quick: the Random Quick Match the engine rolled for this
    start ({'roll', 'players', 'teams'}, battle.quick_summary), named in place of the team style and rules.
    -> {'where': 'single'|'lan'|'online', 'where_label', 'type', 'kind', 'detail', 'options': {...}} or None."""
    if not st:
        return None
    game_type = st.get('gameType')
    mp = bool(st.get('mp'))
    if online or game_type in ONLINE_TYPES:
        where, where_label = 'online', 'Online multiplayer'
    elif mp or game_type == 2:
        where, where_label = 'lan', 'Multiplayer'
    else:
        where, where_label = 'single', 'Single player'
    kind = GAME_TYPES.get(game_type) if isinstance(game_type, int) else None
    if kind and where == 'online' and game_type not in ONLINE_TYPES:
        kind = None                                 # the lobby's own match: named by its options below
    if where == 'online' and not kind:
        kind = 'Online game'
    options, detail = {}, None
    opts = st.get('opts')
    if (game_type in BATTLE_TYPES or where != 'single') and isinstance(opts, list) and st.get('playing'):
        lists = lists if lists is not None else cached_lists()
        for field, i, key in OPTION_BYTES:
            if i < len(opts):
                names = lists.get(key) or []
                n = opts[i]
                options[field] = names[n] if isinstance(n, int) and 0 <= n < len(names) else None
        parts = [options.get('team_style'),
                 (options['game_rules'] + ' rules') if options.get('game_rules') else None,
                 options.get('map_style'), options.get('map_size')]
        if quick and game_type == 1 and where == 'single':
            kind = 'Random Quick Match'
            parts = [options.get('map_style'), options.get('map_size'), '%d players' % quick['players'],
                     'teams ' + quick['teams']]
        detail = ', '.join(p for p in parts if p) or None
    if game_type == 9 and not st.get('playing'):
        detail = 'the campaign map'
    return {'where': where, 'where_label': where_label, 'type': game_type, 'kind': kind, 'detail': detail,
            'options': options}


def text(d):
    """describe()'s answer as one line, for the CLI and the agent."""
    if not d:
        return 'no game'
    s = d['where_label']
    if d.get('kind'):
        s += ', ' + d['kind']
    if d.get('detail'):
        s += ': ' + d['detail']
    return s
