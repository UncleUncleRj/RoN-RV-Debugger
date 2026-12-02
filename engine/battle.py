"""New Battle from the viewer: the settings of the game's single-player setup screen, as autostart.ini keys.

The option lists are the ones the game writes into autostart.ini's [OPTIONS] section on every start (in the
game's language, a mod's nations included); without that file the stock English lists below stand in. The
defaults are the file's match section. What autostart cannot set: the teams (they follow Teams & Allies), the
computer players' names (the game gives each a leader's name) and the setup screen's check boxes.
Atlas devtools.html#autostart.
"""
import random
import re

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
AGENT_NAME = 'Agent Smith'          # player 1 is the agent's seat (daemon.AGENT_NAME)
SEED_MAX = 0x7FFFFFFF

# the stock game's lists, used only when autostart.ini has no [OPTIONS] section yet
STOCK = {
    'gamestyles': 'Diplomacy,Survival of the Fittest,Assassin!,Barbarians at the Gates!,Teams of 2,Teams of 3,'
                  'Teams of 4,Team Diplomacy,Cooperative Diplomacy,Cooperative Survival,Cooperative Teams,'
                  'Custom Diplomacy,Custom Teams',
    'mapstyles': '#ICON84Random,#ICON85Random Land Map,#ICON86Random Sea Map,#ICON87Secret Random,'
                 '#ICON88Secret Random Land,#ICON89Secret Random Sea,#ICON90Old World,#ICON91Great Sahara,'
                 '#ICON92Amazon Rainforest,#ICON93Himalayas,#ICON94Southwest Mesa,#ICON95African Watering Hole,'
                 '#ICON96Mediterranean,#ICON97Australian Outback,#ICON98Great Lakes,#ICON99Warring States,'
                 '#ICON100New World,#ICON101Colonial Powers',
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
    return [x.strip() for x in v.split(',')] if v else []


def catalog(data=None, nations=None):
    """{'lists': {key: [names]}, 'defaults': {key: name}, 'players': [...], 'nations': [...], 'seed': n}.
    data: autostart.ini's bytes (None reads the file); nations: the game's nation names (ctw.nation_names)."""
    from settings import get_ini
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
        # the game's own list, uncapped (a mod's nations past the stock 24 play in a battle, not in CtW)
        nations = _split(get_ini(data, 'OPTIONS', 'PLAYER#_TRIBE')) if data else []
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
                        'name': AGENT_NAME if n == 0 else None})
    _unique_colours(players)
    return {'lists': lists, 'defaults': defaults, 'players': players, 'nations': nations,
            'rules': [{'key': k, 'label': l, 'group': g} for k, l, g in RULES if k in lists],
            'standard_fixed': sorted(STANDARD_FIXED), 'colours': COLOURS, 'max_players': MAX_PLAYERS,
            'agent_name': AGENT_NAME}


def _canon(v, names):
    """The list's own spelling of v (compared ignoring case and spaces at the ends), or None."""
    if v is None:
        return None
    want = str(v).strip().lower()
    for n in names:
        if n.lower() == want:
            return n
    return None


def _unique_colours(players):
    used = set()
    for p in players:
        if p['who'] in used:
            p['who'] = next(c for c in range(COLOURS) if c not in used)
        used.add(p['who'])


def _name(v):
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


def overrides(setup, cat):
    """(['key=value', ...], summary) for a setup from the viewer: {'options': {key: name}, 'players':
    [{'tribe', 'who', 'handicap', 'name'?}], 'seed': n or None}. Every value is checked against the game's
    own lists; a wrong one raises ValueError naming it."""
    if not isinstance(setup, dict):
        raise ValueError('the setup must be an object')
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
        hc = _canon(p.get('handicap') or handicaps[0], handicaps)
        if hc is None:
            raise ValueError('player %d: no handicap called %r' % (n + 1, p.get('handicap')))
        name = _name(p.get('name')) if n == 0 else None
        sets += ['PLAYER%d_IS_HUMAN=%d' % (n, 1 if n == 0 else 0), 'PLAYER%d_TRIBE=%s' % (n, tribe),
                 'PLAYER%d_WHO=%d' % (n, who), 'PLAYER%d_HANDICAP=%s' % (n, hc)]
        if name:
            sets.append('PLAYER%d_NAME=%s' % (n, name))
        people.append('%s (%s)' % (name or 'computer %d' % (n + 1), tribe))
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
    std = chosen.get('gamerules') == (lists.get('gamerules') or [None])[0]
    text = '%s; %s, %s, %s, %s rules, %s, %s speed, map seed %d' % (
        ' vs '.join(people) if len(people) > 1 else people[0] + ' alone, no opponent',
        chosen.get('gamestyles'), re.sub(r'^#ICON\d+', '', chosen.get('mapstyles') or ''), chosen.get('mapsizes'),
        chosen.get('gamerules'), chosen.get('difficulties'), chosen.get('gamespeeds'), seed)
    return sets, {'text': text, 'solo': len(players) == 1, 'seed': seed, 'standard': std}
