"""New Battle from the viewer: the settings of the game's single-player setup screen, as autostart.ini keys.

The option lists are the ones the game writes into autostart.ini's [OPTIONS] section on every start (in the
game's language, a mod's nations included); without that file the stock English lists below stand in. The
defaults are the file's match section. What autostart cannot set: the computer players' names (the game gives
each a leader's name) and the setup screen's check boxes. Atlas devtools.html#autostart.

Teams: autostart has no team key and leaves every player at "no team" (GameInfo::init writes team 8; the
autostart path skips the setup screen, whose Teams & Allies change deals the teams), so a team style started
from autostart.ini alone plays everyone alone. A battle therefore carries a team per player as PLAYERn_TEAM
(1-4, Random or None); the daemon keeps those keys out of autostart.ini and has the game's own team bytes
written at the start of the match (hooks/battle-teams.js, on Game::init_rules_and_teams, before
Game::init_teams reads them). init_teams keeps teams 1-4 in every style, deals out Random as the setup screen
would (by Teams of 2/3/4's team size, else about half the players a team), and leaves None alone; only
Barbarians at the Gates! overwrites them (the human team 1, the computers team 2). See TEAM_KIND below.
"""
import random
import re

from rules import PLAY_MODES, SIGHT_MODES

# the rules in the setup screen's order of importance: (autostart key, label, group)
RULES = (
    ('gamestyles', 'Teams & allies', 'game'), ('mapstyles', 'Map', 'game'), ('mapsizes', 'Map size', 'game'),
    ('gamerules', 'Game rules', 'game'), ('difficulties', 'Difficulty', 'game'), ('gamespeeds', 'Game speed', 'game'),
    ('startingresources', 'Starting resources', 'rules'), ('startingtowns', 'Starting town', 'rules'),
    ('startingtechs', 'Starting age', 'rules'), ('endingtechs', 'Ending age', 'rules'),
    ('rushrules', 'Peace rules', 'rules'), ('poplimits', 'Population limit', 'rules'),
    ('techcosts', 'Technology costs', 'rules'), ('revealmaps', 'Map reveal', 'rules'),
    ('cannontimes', 'Cannon times', 'rules'),
    ('eliminations', 'Elimination', 'victory'), ('victories', 'Victory', 'victory'),
    ('wonderwins', 'Wonder victory', 'victory'), ('scores', 'Score victory', 'victory'),
    ('popwins', 'Territory victory', 'victory'), ('timelimits', 'Time limit', 'victory'),
    ('chairs', 'Musical chairs', 'victory'), ('econwins', 'Economic victory', 'victory'),
    ('defenderresources', "Defender's resources", 'uneven'), ('defendertechs', "Defender's age", 'uneven'),
)
RULE_KEYS = tuple(k for k, _l, _g in RULES)
# With Game Rules at its first entry (Standard), the match start puts every rule from starting resources on back
# to its default, all but cannon times (Game::init_rules_and_teams, 0x00589C25..0x00589C5B): the setup shows them
# fixed. (Map reveal is also kept when game+0x821 bit 1 is set; not in a plain single-player match.)
STANDARD_FIXED = frozenset(('startingresources', 'defenderresources', 'techcosts', 'revealmaps', 'poplimits',
                            'rushrules', 'startingtechs', 'defendertechs', 'endingtechs', 'eliminations',
                            'victories', 'wonderwins', 'scores', 'popwins', 'timelimits', 'chairs', 'econwins'))
MAX_PLAYERS = 8
COLOURS = 8                         # PLAYERn_WHO: the player's colour slot (rise.pdb Player::who, +0x33), 0..7
NAME_MAX = 30
AGENT_NAME = 'Agent Smith'          # player 1's name in a match the agent starts (player 1 is the agent's seat)
SEED_MAX = 0x7FFFFFFF
AGENT_DEFAULT = {'play': 'hybrid', 'sight': 'engine'}  # the Agent options: Hybrid, Matrix Vision on

# Teams & Allies, by its place in the game's list (rise.pdb GameStyleIndex; the list is in that order in every
# language): 'none' = every player alone (the setup screen sets no teams), 'fixed' = the game deals them
# (Barbarians: Game::init_teams puts the human on team 1 and the computers on team 2), 'pick' = a team per
# player. Team Diplomacy and the two Custom styles also allow None: a player on no team (in Team Diplomacy a
# neutral one, LeaderData::is_neutral).
TEAM_KIND = ('none', 'none', 'none', 'fixed', 'pick', 'pick', 'pick', 'pick+none', 'none', 'none', 'pick',
             'pick+none', 'pick+none')
TEAMS = 4                                       # TEAM_1..TEAM_4
RANDOM_TEAM, NO_TEAM = 'Random', 'None'
TEAM_BYTE = {'1': 0, '2': 1, '3': 2, '4': 3, 'random': 5, 'none': 8}   # rise.pdb TeamIndex: 5 RANDOM_TEAM, 8 NO_TEAM
TEAM_KEY = re.compile(r'^PLAYER([0-7])_TEAM$', re.I)

# the stock game's lists, used only when autostart.ini has no [OPTIONS] section yet
STOCK = {
    'gamestyles': 'Diplomacy,Survival of the Fittest,Assassin!,Barbarians at the Gates!,Teams of 2,Teams of 3,'
                  'Teams of 4,Team Diplomacy,Cooperative Diplomacy,Cooperative Survival,Cooperative Teams,'
                  'Custom Diplomacy,Custom Teams',
    'mapstyles': '#ICON84Random,#ICON85Random Land Map,#ICON86Random Sea Map,#ICON87Secret Random,'
                 '#ICON88Secret Random Land,#ICON89Secret Random Sea,#ICON90Old World,#ICON91Great Sahara,'
                 '#ICON92Amazon Rainforest,#ICON93Himalayas,#ICON94Southwest Mesa,#ICON95African Watering Hole,'
                 '#ICON96Mediterranean,#ICON97Australian Outback,#ICON98Great Lakes,#ICON99Warring States,'
                 '#ICON100New World,#ICON101Colonial Powers,#ICON102East Indies,#ICON103East Meets West,'
                 '#ICON104Atlantic Sea Power,#ICON105Nile Delta,#ICON106British Isles',
    'mapsizes': 'Tiny,Arena,Small (2/3-player),Standard (4-player),Large (5/6-player),Huge (7/8-player),Big Huge',
    'gamespeeds': 'Very Slow,Slow,Normal,Fast',
    'gamerules': 'Standard,Custom,No Rush,Sudden Death,Deathmatch,Nomad,Peaceful Tech Race,Assassin!,'
                 'Barbarians at the Gates!,Fast Game,Info Age Deathmatch',
    'difficulties': 'Easiest,Easy,Moderate,Tough,Tougher,Toughest',
    'startingtowns': 'Nomad,City Center Only,Small Town,Large Town',
    'startingresources': 'Low,Standard,x2,x3,x5,x10,x20,Deathmatch,Infinite,Variable Low,Variable Medium,'
                         'Variable High,Random',
    'defenderresources': 'Same Resources,Double Resources,Triple Resources,Quadruple Resources,'
                         'Quintuple Resources',
    'techcosts': 'Cheap and Fast,Cheap,Normal and Fast,Normal,Normal and Slow,Expensive,Expensive and Slow,'
                 'Very Expensive,Very Expensive and Slow',
    'revealmaps': 'No Ally LOS,Normal,Explored,All Visible',
    'poplimits': '50,75,100,125,150,200,300,400,500',
    'rushrules': 'Standard,Peace until Classical Age,Peace until Medieval Age,Peace until Gunpowder Age,'
                 'Peace until Enlightenment Age,Peace until Industrial Age,Peace until Modern Age,'
                 'Peace until Information Age,Non Violent,Peace for first 2 minutes,Peace for first 5 minutes,'
                 'Peace for first 10 minutes,Peace for first 15 minutes,Peace for first 20 minutes,'
                 'Peace for first 30 minutes',
    'cannontimes': 'None,1 Cannon Time,2 Cannon Times,4 Cannon Times,8 Cannon Times',
    'startingtechs': 'Ancient Age,Classical Age,Medieval Age,Gunpowder Age,Enlightenment Age,Industrial Age,'
                     'Modern Age,Information Age,All Technologies,Random Age!',
    'defendertechs': 'Same Age,+1 Age,+2 Age,+3 Age,+4 Age',
    'endingtechs': 'Classical Age,Medieval Age,Gunpowder Age,Enlightenment Age,Industrial Age,Modern Age,'
                   'Information Age,Early Info Age',
    'eliminations': 'Conquest,Capital,Sudden Death Capital,Sudden Death',
    'victories': 'Standard,Sudden Death,Conquest,Score,Time Limit,Musical Chairs,Wonder,Territory,Economic,'
                 'Tech Race',
    'wonderwins': '1 Wonder Point,2 Wonder Points,3 Wonder Points,4 Wonder Points,6 Wonder Points,'
                  '8 Wonder Points,10 Wonder Points,12 Wonder Points,14 Wonder Points,16 Wonder Points,'
                  '20 Wonder Points,24 Wonder Points,No Wonder Victory',
    'scores': '1000,2000,3000,4000,5000,6000,7000,8000,9000,10000,15000,20000',
    'popwins': '30% of World Territory,35% of World Territory,40% of World Territory,45% of World Territory,'
               '50% of World Territory,55% of World Territory,60% of World Territory,65% of World Territory,'
               '70% of World Territory,75% of World Territory,80% of World Territory,90% of World Territory,'
               'No Territory Victory',
    'timelimits': '15 Minutes,30 Minutes,45 Minutes,60 Minutes,90 Minutes,2 Hours,3 Hours,4 Hours',
    'chairs': '2  Minutes,5  Minutes,8  Minutes,10 Minutes,15 Minutes,20 Minutes,25 Minutes,30 Minutes',
    'econwins': '+100 Average Income,+200 Average Income,+300 Average Income,+400 Average Income,'
                '+500 Average Income,+600 Average Income,+700 Average Income,+800 Average Income,'
                '+900 Average Income',
    'PLAYER#_HANDICAP': 'Standard,' + ','.join('Skill +%d' % n for n in range(1, 21)),
}
# a fresh setup when the file names nothing (stock names; skipped when the game's language has other ones)
STOCK_DEFAULTS = {'gamestyles': 'Survival of the Fittest', 'mapstyles': '#ICON85Random Land Map',
                  'mapsizes': 'Small (2/3-player)', 'gamespeeds': 'Normal', 'gamerules': 'Standard',
                  'difficulties': 'Moderate', 'startingtowns': 'Small Town', 'startingresources': 'Standard',
                  'techcosts': 'Normal', 'revealmaps': 'Normal', 'poplimits': '200', 'startingtechs': 'Ancient Age',
                  'endingtechs': 'Information Age', 'eliminations': 'Capital', 'victories': 'Standard'}
# entries a single-player setup does not offer: a saved game, a scenario, the replays' Hyper Fast
NOT_OFFERED = {'gamestyles': ('Saved Game',), 'gamerules': ('Scenario',), 'victories': ('Scenario Victory',),
               'timelimits': ('Custom Scenario',), 'gamespeeds': ('Hyper Fast',)}


def _split(v):
    """'a, b,c' -> ['a', 'b', 'c'] (an ini list); '' or None -> []."""
    return [x.strip() for x in v.split(',')] if v else []


def _folder_nations():
    """The game folder's nations: from its data files, else the list its last run wrote (nationlist), or None."""
    try:
        import nationlist
        from common import GAME
        return nationlist.nations(GAME)
    except Exception:
        return None


def catalog(data=None, nations=None):
    """{'lists': {key: [names]}, 'defaults': {key: name}, 'players': [...], 'nations': [...], 'seed': n}.
    data: autostart.ini's bytes (None reads the file); nations: the game's nation names (ctw.nation_names)."""
    from settings import get_ini
    read_file = data is None
    if data is None:
        try:
            from common import USER_DIR
            data = (USER_DIR / 'autostart.ini').read_bytes()
        except OSError:
            data = b''
    lists = {}
    for k in RULE_KEYS + ('PLAYER#_HANDICAP',):
        got = _split(get_ini(data, 'OPTIONS', k)) if data else []
        names = [n for n in (got or _split(STOCK.get(k, ''))) if n and n not in NOT_OFFERED.get(k, ())]
        if names:
            lists[k] = names
    if nations is None:
        # the game's own list, uncapped (a mod's nations past the stock 24 play in a battle): from the game
        # folder's data files or its last run (nationlist), else the file's
        nations = (_folder_nations() if read_file else None) or \
            (_split(get_ini(data, 'OPTIONS', 'PLAYER#_TRIBE')) if data else [])
        if len([n for n in nations if n and n.lower() != 'random']) < 2:
            import ctw
            nations = list(ctw.TRIBES)
    nations = ['Random'] + sorted(n for n in nations if n and n.lower() != 'random')
    section = (get_ini(data, 'CONTROL', 'USESECTION') if data else None) or 'DEFAULT'

    def val(key):
        return get_ini(data, section, key) if data else None

    defaults = {}
    for k, names in lists.items():
        if k.startswith('PLAYER#'):
            continue
        v = val(k)
        pick = _canon(v, names) or _canon(STOCK_DEFAULTS.get(k), names) or names[min(1, len(names) - 1)
                                                                                 if k == 'gamerules' else 0]
        defaults[k] = pick
    try:
        count = int(val('numberofplayers') or 1) + 1
    except ValueError:
        count = 2
    count = max(1, min(MAX_PLAYERS, count))
    handicaps = lists.get('PLAYER#_HANDICAP') or ['Standard']
    players = []
    for n in range(count):
        who = val('PLAYER%d_WHO' % n)
        try:
            who = int(who) if who is not None else n
        except ValueError:
            who = n
        players.append({'tribe': _canon(val('PLAYER%d_TRIBE' % n), nations) or 'Random',
                        'who': who if 0 <= who < COLOURS else n,
                        'handicap': _canon(val('PLAYER%d_HANDICAP' % n), handicaps) or handicaps[0],
                        'team': RANDOM_TEAM, 'name': AGENT_NAME if n == 0 else None})
    _unique_colours(players)
    return {'lists': lists, 'defaults': defaults, 'players': players, 'nations': nations,
            'rules': [{'key': k, 'label': l, 'group': g} for k, l, g in RULES if k in lists],
            'standard_fixed': sorted(STANDARD_FIXED), 'colours': COLOURS, 'max_players': MAX_PLAYERS,
            'agent_name': AGENT_NAME, 'team_styles': {s: team_style(lists, s) for s in lists.get('gamestyles', [])}}


def team_style(lists, style):
    """What Teams & Allies `style` (a name from lists['gamestyles']) does with teams: {'kind': 'none' | 'fixed'
    | 'pick', 'choices': [...] for 'pick' (Random, 1-4, and None where a player may stand alone), 'fixed':
    {'agent': '1', 'computers': '2'} for Barbarians}. A name past the known styles counts as 'none'."""
    names = lists.get('gamestyles') or []
    at = names.index(style) if style in names else -1
    kind = TEAM_KIND[at] if 0 <= at < len(TEAM_KIND) else 'none'
    if kind == 'fixed':
        return {'kind': 'fixed', 'fixed': {'agent': '1', 'computers': '2'}}
    if kind.startswith('pick'):
        return {'kind': 'pick', 'choices': [RANDOM_TEAM] + [str(t) for t in range(1, TEAMS + 1)] +
                ([NO_TEAM] if kind == 'pick+none' else [])}
    return {'kind': 'none'}


def team_overrides(overrides):
    """Split PLAYERn_TEAM keys (n 0-7; 1-4, Random or None) off an autostart override dict: returns
    ({slot: team byte (0-3, 5 random, 8 none)}, the other overrides). The game has no such key: the daemon
    writes these bytes at the start of the match (hooks/battle-teams.js). A wrong value raises ValueError."""
    teams, rest = {}, {}
    for k, v in (overrides or {}).items():
        m = TEAM_KEY.match(str(k).strip())
        if not m:
            rest[k] = v
            continue
        b = TEAM_BYTE.get(str(v).strip().lower())
        if b is None:
            raise ValueError('%s must be 1 to %d, Random or None, not %r' % (k, TEAMS, v))
        teams[int(m.group(1))] = b
    return teams, rest


def team_pins(team_bytes):
    """PLAYERn_TEAM overrides for the teams a running match holds (Player::team per slot: 0-3, 8 none), so a
    restart deals the same teams; a byte that is neither is left out."""
    return {'PLAYER%d_TEAM' % n: (str(b + 1) if 0 <= b < TEAMS else NO_TEAM)
            for n, b in enumerate(team_bytes) if 0 <= b < TEAMS or b == 8}


def _canon(v, names):
    """The list's own spelling of v (compared ignoring case and spaces at the ends), or None."""
    if v is None:
        return None
    want = str(v).strip().lower()
    for n in names:
        if n.lower() == want:
            return n
    return None


_ICON = re.compile(r'^#ICON\d+', re.I)
MAP_KEYS = ('mapstyles', 'mapsizes')     # the start values checked against the game's lists (check_map_options)


def _plain(name):
    """A list entry as the setup screen shows it: '#ICON98Great Lakes' -> 'Great Lakes'."""
    return _ICON.sub('', name).strip()


def map_option(key, value, names):
    """The game's own entry for a map style or map size value, or ValueError naming the close entries. Taken: the
    full entry ('#ICON98Great Lakes', case ignored), the plain name ('Great Lakes'), and for a map size the name
    before its player count ('Standard' -> 'Standard (4-player)'). A full entry whose icon number is not the
    game's ('#ICON91Great Lakes') is refused: the game takes only its own spelling and plays a wrong value on
    another map, with no error."""
    v = str(value).strip()
    full = _canon(v, names)
    if full:
        return full
    want = v.lower()
    if not _ICON.match(v):
        hits = [n for n in names if _plain(n).lower() == want]
        if not hits and key == 'mapsizes':
            hits = [n for n in names if re.sub(r'\s*\(.*\)\s*$', '', n).strip().lower() == want]
        if len(hits) == 1:
            return hits[0]
    import difflib
    plains = {_plain(n).lower(): n for n in names}
    near = difflib.get_close_matches(_plain(v).lower(), list(plains), n=4, cutoff=0.6)
    label = 'map style' if key == 'mapstyles' else 'map size'
    hint = ('; close: ' + ', '.join(plains[x] for x in near)) if near else ''
    raise ValueError('%s %r is not one of the game\'s %ss (%d: %s)%s' %
                     (key, v, label, len(names), ', '.join(_plain(n) for n in names), hint))


def check_map_options(overrides, lists=None):
    """overrides (autostart key -> value) with each map style and map size value checked and put in the game's own
    spelling (map_option); lists: the game's option lists (catalog()['lists'], read from autostart.ini's [OPTIONS]
    when None). A key with no list (the game wrote none and STOCK has none) is passed through."""
    keys = [k for k in overrides if k.strip().lower() in MAP_KEYS]
    if not keys:
        return overrides
    if lists is None:
        lists = (catalog() or {}).get('lists') or {}
    out = dict(overrides)
    for k in keys:
        names = lists.get(k.strip().lower())
        if names:
            out[k] = map_option(k.strip().lower(), overrides[k], names)
    return out


def _unique_colours(players):
    """Give each player whose colour an earlier player has the lowest free colour."""
    used = set()
    for p in players:
        if p['who'] in used:
            p['who'] = next(c for c in range(COLOURS) if c not in used)
        used.add(p['who'])


def _name(v):
    """The agent's player name, checked for the settings file (spaces folded; empty: AGENT_NAME)."""
    s = ' '.join(str(v or '').split())
    if not s:
        return AGENT_NAME
    if len(s) > NAME_MAX:
        raise ValueError('the agent\'s name is longer than %d characters' % NAME_MAX)
    try:
        s.encode('latin-1')
    except UnicodeEncodeError:
        raise ValueError('the agent\'s name may use only Western European letters (the settings file is ANSI)')
    if re.search(r'[\x00-\x1f\x7f\[\]]', s):
        raise ValueError('the agent\'s name has a character the settings file cannot hold')
    return s


def _teams(players, style):
    """Each player's team ('Random', '1'..'4' or 'None') for a style where players pick one; a player without
    one gets Random, as the setup screen deals. Refuses a value the style does not offer, and a setup with
    every team chosen (none Random) that leaves only one side: that match would have no enemy."""
    choices = style['choices']
    out = []
    for n, p in enumerate(players):
        v = p.get('team') if isinstance(p, dict) else None
        v = RANDOM_TEAM if v in (None, '') else str(v).strip()
        got = _canon(v, choices)
        if got is None:
            raise ValueError('player %d: the team must be %s, not %r' % (n + 1, ', '.join(choices[:-1]) + ' or ' +
                                                                       choices[-1], p.get('team')))
        out.append(got)
    if RANDOM_TEAM not in out:
        sides = len({t for t in out if t != NO_TEAM}) + out.count(NO_TEAM)
        if sides < 2:
            raise ValueError('every player is on team %s: the match would have no enemy. Put a player on '
                             'another team, or on Random' % out[0])
    return out


def agent_options(setup):
    """The battle's Agent options, {'play': 'wire' | 'hybrid' | 'lmh', 'sight': 'insight' | 'engine'} (sight: the
    Matrix Vision toggle, 'engine' on), from setup['agent'] (missing or empty: Hybrid with the toggle on, the
    single-player default). A wrong value raises ValueError."""
    a = setup.get('agent') if isinstance(setup, dict) else None
    if a in (None, ''):
        a = {}
    if not isinstance(a, dict):
        raise ValueError('the agent options must be an object {"play": ..., "sight": ...}')
    unknown = sorted(set(a) - set(AGENT_DEFAULT))
    if unknown:
        raise ValueError('unknown agent option: %s' % ', '.join(map(str, unknown)))
    out = {}
    for key, label, modes in (('play', 'Play', PLAY_MODES), ('sight', 'Sight', SIGHT_MODES)):
        v = a.get(key)
        v = AGENT_DEFAULT[key] if v in (None, '') else str(v).strip().lower()
        if v not in modes:
            raise ValueError('the agent\'s %s must be %s, not %r' % (label, ' or '.join(modes), a.get(key)))
        out[key] = v
    return out


def agent_text(agent):
    """'Hybrid, Matrix Vision on' for agent options."""
    return '%s, %s' % (PLAY_MODES[agent['play']], SIGHT_MODES[agent['sight']])


def overrides(setup, cat):
    """(['key=value', ...], summary) for a setup from the viewer: {'options': {key: name}, 'players':
    [{'tribe', 'who', 'handicap', 'team'?, 'name'?}], 'seed': n or None, 'agent': {'play', 'sight'}?}. Every
    value is checked against the game's own lists; a wrong one raises ValueError naming it. A team is used only
    where Teams & Allies lets players pick one (team_style); it becomes PLAYERn_TEAM (see the module's
    docstring). The Agent options are not autostart keys: summary['agent'] carries them to the daemon."""
    if not isinstance(setup, dict):
        raise ValueError('the setup must be an object')
    agent = agent_options(setup)
    lists = cat['lists']
    opts = setup.get('options') or {}
    if not isinstance(opts, dict):
        raise ValueError('options must be an object')
    unknown = sorted(set(opts) - set(RULE_KEYS))
    if unknown:
        raise ValueError('unknown setup option: %s' % ', '.join(unknown))
    chosen = dict(cat['defaults'])
    for k, v in opts.items():
        names = lists.get(k)
        got = _canon(v, names or [])
        if got is None:
            raise ValueError('%s cannot be %r' % (dict((r[0], r[1]) for r in RULES)[k], v))
        chosen[k] = got
    players = setup.get('players')
    if not isinstance(players, list) or not 1 <= len(players) <= MAX_PLAYERS:
        raise ValueError('a battle has 1 to %d players' % MAX_PLAYERS)
    handicaps = lists.get('PLAYER#_HANDICAP') or ['Standard']
    sets = ['%s=%s' % (k, chosen[k]) for k in RULE_KEYS if k in chosen]
    sets.append('numberofplayers=%d' % (len(players) - 1))
    style = team_style(lists, chosen.get('gamestyles'))
    teams = _teams(players, style) if style['kind'] == 'pick' and len(players) > 1 else None
    seen = set()
    people = []
    for n, p in enumerate(players):
        if not isinstance(p, dict):
            raise ValueError('player %d must be an object' % (n + 1))
        tribe = _canon(p.get('tribe') or 'Random', cat['nations'])
        if tribe is None:
            raise ValueError('player %d: no nation called %r' % (n + 1, p.get('tribe')))
        try:
            who = int(p.get('who', n))
        except (TypeError, ValueError):
            raise ValueError('player %d: the colour must be a number' % (n + 1))
        if not 0 <= who < COLOURS:
            raise ValueError('player %d: the colour must be 1 to %d' % (n + 1, COLOURS))
        if who in seen:
            raise ValueError('player %d has the same colour as another player' % (n + 1))
        seen.add(who)
        handicap = _canon(p.get('handicap') or handicaps[0], handicaps)
        if handicap is None:
            raise ValueError('player %d: no handicap called %r' % (n + 1, p.get('handicap')))
        name = _name(p.get('name')) if n == 0 else None
        sets += ['PLAYER%d_IS_HUMAN=%d' % (n, 1 if n == 0 else 0), 'PLAYER%d_TRIBE=%s' % (n, tribe),
                 'PLAYER%d_WHO=%d' % (n, who), 'PLAYER%d_HANDICAP=%s' % (n, handicap)]
        if name:
            sets.append('PLAYER%d_NAME=%s' % (n, name))
        side = ''
        if teams:
            sets.append('PLAYER%d_TEAM=%s' % (n, teams[n]))
            side = ', ' + {RANDOM_TEAM: 'random team', NO_TEAM: 'no team'}.get(teams[n], 'team ' + teams[n])
        elif style['kind'] == 'fixed' and len(players) > 1:
            side = ', team ' + style['fixed']['agent' if n == 0 else 'computers']
        people.append('%s (%s%s)' % (name or 'computer %d' % (n + 1), tribe, side))
    seed = setup.get('seed')
    if seed in (None, ''):
        seed = random.randint(1, SEED_MAX)          # a new map each time, as the setup screen gives
    else:
        try:
            seed = int(str(seed).strip())
        except ValueError:
            raise ValueError('the map seed must be a whole number')
        if not 0 <= seed <= SEED_MAX:
            raise ValueError('the map seed must be 0 to %d' % SEED_MAX)
    sets.append('SEED=%d' % seed)
    standard = chosen.get('gamerules') == (lists.get('gamerules') or [None])[0]
    text = '%s; %s, %s, %s, %s rules, %s, %s speed, map seed %d; the agent on %s' % (
        ' vs '.join(people) if len(people) > 1 else people[0] + ' alone, no opponent',
        chosen.get('gamestyles'), re.sub(r'^#ICON\d+', '', chosen.get('mapstyles') or ''), chosen.get('mapsizes'),
        chosen.get('gamerules'), chosen.get('difficulties'), chosen.get('gamespeeds'), seed, agent_text(agent))
    return sets, {'text': text, 'solo': len(players) == 1, 'seed': seed, 'standard': standard, 'teams': teams,
                  'agent': agent}


# -- Random Quick Match: a whole setup rolled from the game's own lists ------------------------------------
# The victory is always Conquest (QUICK_VICTORY): the match ends only when one alliance is left.
# GameDaemon::process_victory checks wonders and territory only under victories 0, 1, 6 and 7, the score under 3,
# the time limit under 4, Musical Chairs under 5 and income under 8, and Leader::gain_tech the tech race under 9, so
# none of those goals ends a Conquest match: no Musical Chairs at 2:00, no instant territory win at 2:59. The goal
# lists are still rolled and written, and decide nothing.
# Left out of a roll, as making the match pointless or one that cannot end: battle.NOT_OFFERED, an ending age at or
# below the starting age, the QUICK_SHORT_TIMES shortest time limits (they decide nothing under Conquest; still left
# out, so each roll number keeps giving the same setup), a map size too small for the players, and any match where
# nobody may fight to the end, which under Conquest would never end: the Non Violent peace rule, a "Peace until X
# Age" with X at or after the ending age, the Peaceful Tech Race game rules, and No Rush when the match ends by the
# Gunpowder Age.
# The game's code reads the game rules, peace rules and victory by their place in the list (Game::is_no_rush:
# game+0x32 not 0; the rules byte game+0x2A; the victory byte game+0x38), so these are places, not names, and hold
# in every language.
QUICK_VICTORY = 2                   # victories: "Conquest" (VICTORY_CONQUEST: only the last alliance standing)
QUICK_SHORT_TIMES = 2
RULES_NO_RUSH = 2                   # gamerules: "No Rush" (help.xml: no attacks until someone reaches Gunpowder)
RULES_PEACEFUL = 6                  # gamerules: "Peaceful Tech Race" (help.xml: players may not fight)
NO_RUSH_UNTIL = 3                   # the Gunpowder Age
PEACE_UNTIL = range(1, 8)           # rushrules 1-7: "Peace until Classical Age" (1) .. "Information Age" (7)
NON_VIOLENT = 8                     # rushrules: "Non Violent"
QUICK_SPEED = 2                     # gamespeeds: "Normal" (Very Slow, Slow, Normal, Fast)
INFO_AGE = 7                        # startingtechs: Ancient 0 .. Information 7, All Technologies 8, Random Age! 9
_SIZE_MARK = re.compile(r'\((\d+(?:\s*/\s*\d+)*)\D*\)')     # "Small (2/3-player)", "Huge (7/8-player)"


def size_limits(names):
    """The most players each map size is meant for (None: no limit), from the game's own names: a size marked
    "(2/3-player)" fits 3; an unmarked size before a marked one fits what the next marked one fits (the list
    runs from small to large: Tiny and Arena come before Small); an unmarked size after the last mark (Big
    Huge) has no limit. With no size marked at all (a language whose names carry no counts), the sizes before
    the one called Small (else the third) fit at most 4 players."""
    marks = []
    for n in names:
        m = _SIZE_MARK.search(n)
        marks.append(max(int(x) for x in re.split(r'\s*/\s*', m.group(1))) if m else None)
    if not any(marks):
        small = next((i for i, n in enumerate(names) if n.strip().lower().startswith('small')), 2)
        return [4 if i < small else None for i in range(len(names))]
    out, nxt = [None] * len(names), None
    for i in range(len(names) - 1, -1, -1):
        nxt = marks[i] if marks[i] is not None else nxt
        out[i] = nxt
    return out


def _age_end(i):
    """An ending age's value by its place in endingtechs: Classical 1 .. Information 7; Early Info Age (8th)
    and anything after it counted as Information, so it never passes a start in the Information Age."""
    return min(i + 1, INFO_AGE)


def _place(lists, key, opts):
    """The rolled value's place in the catalog's list (the game's own index for places before any left-out
    entry: NOT_OFFERED drops only entries past the ones quick_match reads by place)."""
    return (lists.get(key) or []).index(opts[key]) if key in opts else -1


def quick_match(cat, rng):
    """A Random Quick Match: a setup overrides() accepts, rolled with rng (random.Random: the same seed rolls
    the same setup). 2 to 8 players (the agent and 1 to 7 computers) on random nations and colours, a team
    style where each player picks a team, every player on team 1-4 with at least two teams and, from 3 players
    on, fewer teams than players (never everyone alone); map, size and
    every other rule random from the catalog's lists, leaving out what makes the match pointless (see above).
    The game speed is always Normal (QUICK_SPEED) and the victory always Conquest (QUICK_VICTORY). Handicaps stay
    at the list's first entry (Standard); the agent plays on Hybrid, Matrix Vision on."""
    lists = cat['lists']
    n = rng.randint(2, MAX_PLAYERS)
    styles = lists.get('gamestyles') or []
    picks = [s for i, s in enumerate(styles) if i < len(TEAM_KIND) and TEAM_KIND[i] == 'pick']
    if not picks:
        raise ValueError('the game\'s Teams & Allies list has no style with teams to pick')
    opts = {}
    for key in RULE_KEYS:
        names = [x for x in lists.get(key) or [] if x not in NOT_OFFERED.get(key, ())]
        if not names:
            continue
        if key == 'gamestyles':
            opts[key] = rng.choice(picks)
        elif key == 'gamerules':
            opts[key] = rng.choice([x for i, x in enumerate(names) if i != RULES_PEACEFUL] or names[:1])
        elif key == 'mapsizes':
            limits = size_limits(names)
            opts[key] = rng.choice([x for x, lim in zip(names, limits) if lim is None or n <= lim] or names[-1:])
        elif key == 'startingtechs':
            ends = len(lists.get('endingtechs') or [])
            top = max((_age_end(j) for j in range(ends)), default=INFO_AGE + 1)
            opts[key] = rng.choice([x for i, x in enumerate(names) if i < top] or names[:1])
        elif key == 'endingtechs':
            start = (lists.get('startingtechs') or []).index(opts['startingtechs']) if 'startingtechs' in opts else -1
            if _place(lists, 'gamerules', opts) == RULES_NO_RUSH:
                start = max(start, NO_RUSH_UNTIL)       # No Rush: the match must go on past the Gunpowder Age
            opts[key] = rng.choice([x for j, x in enumerate(names) if _age_end(j) > start] or names[-1:])
        elif key == 'rushrules':
            end = _age_end(_place(lists, 'endingtechs', opts)) if 'endingtechs' in opts else INFO_AGE
            opts[key] = rng.choice([x for i, x in enumerate(names) if i != NON_VIOLENT and
                                    not (i in PEACE_UNTIL and i >= end)] or names[:1])
        elif key == 'timelimits':
            opts[key] = rng.choice(names[QUICK_SHORT_TIMES:] or names[-1:])
        elif key == 'gamespeeds':
            rng.choice(names)                  # rolled and dropped: the rules after it keep their draws from the seed
            opts[key] = names[QUICK_SPEED] if len(names) > QUICK_SPEED else names[-1]
        elif key == 'victories':
            rng.choice(names)                  # rolled and dropped: the rules after it keep their draws from the seed
            opts[key] = names[QUICK_VICTORY] if len(names) > QUICK_VICTORY else names[0]
        else:
            opts[key] = rng.choice(names)
    nations = [x for x in cat['nations'] if x.lower() != 'random'] or ['Random']
    colours = rng.sample(range(COLOURS), n)
    k = 2 if n == 2 else rng.randint(2, min(TEAMS, n - 1))    # fewer teams than players: someone has allies
    labels = rng.sample(range(1, TEAMS + 1), k)
    order = list(range(n))
    rng.shuffle(order)
    teams = [None] * n
    for i, who in enumerate(order):
        teams[who] = labels[i] if i < k else rng.choice(labels)      # every team has a player
    handicap = (lists.get('PLAYER#_HANDICAP') or ['Standard'])[0]
    players = [{'tribe': rng.choice(nations), 'who': colours[i], 'handicap': handicap, 'team': str(teams[i]),
                'name': AGENT_NAME if i == 0 else None} for i in range(n)]
    return {'options': opts, 'players': players, 'seed': rng.randint(1, SEED_MAX),
            'agent': dict(AGENT_DEFAULT)}


def teams_text(teams):
    """'2 v 1, you with 1 ally' for each player's team (the agent's first), team sizes largest first."""
    sizes = sorted((teams.count(t) for t in set(teams)), reverse=True)
    allies = teams.count(teams[0]) - 1
    return '%s, %s' % (' v '.join(map(str, sizes)), 'you alone' if not allies else
                       'you with %d all%s' % (allies, 'y' if allies == 1 else 'ies'))


def new_roll():
    """A new Random Quick Match roll (the seed quick_match's random.Random is made from)."""
    return random.randint(1, SEED_MAX)


def parse_roll(seed):
    """A roll given as a number or text, checked; None or '' rolls a new one."""
    if seed in (None, ''):
        return new_roll()
    try:
        roll = int(str(seed).strip())
    except ValueError:
        raise ValueError('the roll must be a whole number, not %r' % seed)
    if not 0 <= roll <= SEED_MAX:
        raise ValueError('the roll must be 0 to %d' % SEED_MAX)
    return roll


def quick_summary(roll, setup):
    """What the toolbar and the start reply name of a roll: {'roll', 'players', 'teams'}."""
    return {'roll': roll, 'players': len(setup['players']),
            'teams': teams_text([p['team'] for p in setup['players']])}
