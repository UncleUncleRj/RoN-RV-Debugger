"""Canned game data in the engine's shapes: nations, the battle options and their lists, players, the
after-battle report."""
from fake.machine import RUNS

FPS = 15


# ---- canned data ----------------------------------------------------------------------------------
NATIONS = ['Random', 'Americans', 'Aztecs', 'Bantu', 'British', 'Chinese', 'Dutch', 'Egyptians', 'French',
           'Germans', 'Greeks', 'Incas', 'Indians', 'Iroquois', 'Japanese', 'Koreans', 'Lakota', 'Maya',
           'Mongols', 'Nubians', 'Persians', 'Romans', 'Russians', 'Spanish', 'Turks']
RULES = (
    ('gamestyles', 'Teams & allies', 'game'), ('mapstyles', 'Map', 'game'), ('mapsizes', 'Map size', 'game'),
    ('gamerules', 'Game rules', 'game'), ('difficulties', 'Difficulty', 'game'),
    ('gamespeeds', 'Game speed', 'game'), ('startingresources', 'Starting resources', 'rules'),
    ('startingtowns', 'Starting town', 'rules'), ('startingtechs', 'Starting age', 'rules'),
    ('endingtechs', 'Ending age', 'rules'), ('rushrules', 'Peace rules', 'rules'),
    ('poplimits', 'Population limit', 'rules'), ('techcosts', 'Technology costs', 'rules'),
    ('revealmaps', 'Map reveal', 'rules'), ('cannontimes', 'Cannon times', 'rules'),
    ('eliminations', 'Elimination', 'victory'), ('victories', 'Victory', 'victory'),
    ('wonderwins', 'Wonder victory', 'victory'), ('scores', 'Score victory', 'victory'),
    ('popwins', 'Territory victory', 'victory'), ('timelimits', 'Time limit', 'victory'),
    ('chairs', 'Musical chairs', 'victory'), ('econwins', 'Economic victory', 'victory'),
    ('defenderresources', "Defender's resources", 'uneven'), ('defendertechs', "Defender's age", 'uneven'),
)
LISTS = {
    'gamestyles': 'Diplomacy,Survival of the Fittest,Assassin!,Barbarians at the Gates!,Teams of 2,Teams of 3,'
                  'Teams of 4,Team Diplomacy,Custom Diplomacy,Custom Teams',
    'mapstyles': '#ICON84Random,#ICON85Random Land Map,#ICON86Random Sea Map,#ICON90Old World,'
                 '#ICON91Great Sahara,#ICON93Himalayas,#ICON96Mediterranean,#ICON98Great Lakes,'
                 '#ICON100New World',
    'mapsizes': 'Tiny,Arena,Small (2/3-player),Standard (4-player),Large (5/6-player),Huge (7/8-player)',
    'gamespeeds': 'Very Slow,Slow,Normal,Fast',
    'gamerules': 'Standard,Custom,No Rush,Sudden Death,Deathmatch,Nomad,Fast Game',
    'difficulties': 'Easiest,Easy,Moderate,Tough,Tougher,Toughest',
    'startingtowns': 'Nomad,City Center Only,Small Town,Large Town',
    'startingresources': 'Low,Standard,x2,x3,x5,Infinite,Random',
    'defenderresources': 'Same Resources,Double Resources,Triple Resources',
    'techcosts': 'Cheap,Normal,Expensive',
    'revealmaps': 'No Ally LOS,Normal,Explored,All Visible',
    'poplimits': '50,100,150,200,300',
    'rushrules': 'Standard,Peace until Classical Age,Peace for first 10 minutes,Non Violent',
    'cannontimes': 'None,1 Cannon Time,2 Cannon Times',
    'startingtechs': 'Ancient Age,Classical Age,Medieval Age,Gunpowder Age,Information Age',
    'defendertechs': 'Same Age,+1 Age,+2 Age',
    'endingtechs': 'Classical Age,Medieval Age,Gunpowder Age,Information Age',
    'eliminations': 'Conquest,Capital,Sudden Death',
    'victories': 'Standard,Conquest,Score,Time Limit,Wonder,Territory',
    'wonderwins': '4 Wonder Points,8 Wonder Points,No Wonder Victory',
    'scores': '1000,5000,10000',
    'popwins': '50% of World Territory,70% of World Territory,No Territory Victory',
    'timelimits': '30 Minutes,60 Minutes,2 Hours',
    'chairs': '5  Minutes,10 Minutes',
    'econwins': '+300 Average Income,+600 Average Income',
    'PLAYER#_HANDICAP': 'Standard,Skill +1,Skill +2,Skill +3',
}
STANDARD_FIXED = ['startingresources', 'defenderresources', 'techcosts', 'revealmaps', 'poplimits', 'rushrules',
                  'startingtechs', 'defendertechs', 'endingtechs', 'eliminations', 'victories', 'wonderwins',
                  'scores', 'popwins', 'timelimits', 'chairs', 'econwins']


# battle.TEAM_KIND, by the place in the gamestyles list
TEAM_KIND = ('none', 'none', 'none', 'fixed', 'pick', 'pick', 'pick', 'pick+none', 'none', 'none', 'pick',
             'pick+none', 'pick+none')


def team_style(lists, style):
    names = lists['gamestyles']
    kind = TEAM_KIND[names.index(style)] if style in names and names.index(style) < len(TEAM_KIND) else 'none'
    if kind == 'fixed':
        return {'kind': 'fixed', 'fixed': {'agent': '1', 'computers': '2'}}
    if kind.startswith('pick'):
        return {'kind': 'pick', 'choices': ['Random', '1', '2', '3', '4'] + (['None'] if kind == 'pick+none' else [])}
    return {'kind': 'none'}


def battle_options():
    lists = {k: v.split(',') for k, v in LISTS.items()}
    defaults = {k: v[0] for k, v in lists.items() if k != 'PLAYER#_HANDICAP'}
    defaults.update({'gamestyles': 'Survival of the Fittest', 'mapstyles': '#ICON85Random Land Map',
                     'mapsizes': 'Small (2/3-player)', 'gamespeeds': 'Normal', 'difficulties': 'Moderate',
                     'startingtowns': 'Small Town', 'startingresources': 'Standard', 'techcosts': 'Normal',
                     'revealmaps': 'Normal', 'poplimits': '200'})
    return {'lists': lists, 'defaults': defaults,
            'players': [{'tribe': 'Americans', 'who': 0, 'handicap': 'Standard', 'team': 'Random',
                         'name': 'Agent Smith'},
                        {'tribe': 'Random', 'who': 1, 'handicap': 'Standard', 'team': 'Random', 'name': None}],
            'nations': NATIONS, 'rules': [{'key': k, 'label': l, 'group': g} for k, l, g in RULES],
            'standard_fixed': STANDARD_FIXED, 'colours': 8, 'max_players': 8, 'agent_name': 'Agent Smith',
            'team_styles': {s: team_style(lists, s) for s in lists['gamestyles']}}


# the engine's tribe indexes (rules.xml order) of the nations the fake players use
TRIBES = {'Americans': 1, 'French': 13, 'Egyptians': 11, 'Mongols': 21, 'British': 5, 'Germans': 14}
COLOURS = ['#ff0000', '#0000ff', '#ff00ff', '#00ff00', '#ffff00', '#00ffff', '#ffffff', '#ff6900']


def full_player(n, name, nation, you=False, human=False, age='Classical', age_index=1, score=1240, mult=1.0,
                defeated=False, techs=(2, 1, 2, 1), slot=None, team=None):
    """n: the game's player number (the colour); slot: the lobby row (default n); team: 1-4, 0 none (default)."""
    t = {'food': 1234, 'timber': 456, 'wealth': 789, 'knowledge': 120, 'metal': 64, 'oil': 0}
    r = {'food': 24, 'timber': 18, 'wealth': 6, 'knowledge': 3, 'metal': -2, 'oil': 0}
    return {'player': n, 'leader': n - 1, 'slot': slot or n, 'team': team if team is not None else 0,
            'colour': COLOURS[(n - 1) % 8], 'tribe': TRIBES.get(nation),
            'name': name, 'nation': nation, 'you': you, 'human': human, 'age': age,
            'age_index': age_index, 'score': score, 'defeated': defeated, 'shared': False,
            'treasury': {k: int(v * mult) for k, v in t.items()}, 'rate': {k: int(v * mult) for k, v in r.items()},
            'cities': 2 if not defeated else 0, 'military': int(9 * mult),
            'techs': dict(zip(('military', 'civic', 'commerce', 'science'), techs))}


def after_report():
    """An after-battle report (devtools/rondbg/aftermatch.py Collector.report): 4 players in 2 teams, Musical Chairs
    every 5 minutes; Bismarck out at the 5:00 check, the agent at 15:00."""
    def climb(base, rate, wobble, until=13500):
        pts, v = [], base
        for i, f in enumerate(range(0, until + 1, 150)):
            v += rate + (wobble if i % 7 in (2, 3) else -wobble // 2)
            pts.append([f, max(0, int(v))])
        return pts
    rows = [
        ('Agent Smith', 'Indians', 1, 1, True, climb(80, 14, 9), 13500, 'Medieval', 1, 14),
        ('Qin Shi Huang', 'Chinese', 2, 1, False, climb(90, 17, 12), None, 'Gunpowder', 3, 22),
        ('Napoleon', 'French', 3, 2, False, climb(70, 19, 6), None, 'Gunpowder', 2, 31),
        ('Bismarck', 'Germans', 4, 2, False, climb(60, 6, 4, 4500), 4500, 'Classical', 0, 0)]
    players = []
    for name, nation, n, team, you, pts, out, age, cities, army in rows:
        players.append({'player': n, 'name': name, 'nation': nation, 'team': team, 'colour': COLOURS[(n - 1) % 8],
                        'age': age, 'cities': cities, 'military': army, 'pop': army + 20, 'human': False, 'you': you,
                        'team_score': None, 'score': pts[-1][1], 'peak': max(v for _, v in pts), 'out': out,
                        'scores': pts})
    moments = [(0, 'contact', 'First sight of Napoleon (French)'), (2310, 'age', 'You reached the Classical Age'),
               (3600, 'attack', 'First attack on you: Napoleon\'s Hoplites near Delhi'),
               (4500, 'out', 'Bismarck (Germans) is out: the lowest score at the 5:00 chair'),
               (6120, 'city', 'You founded Agra'), (8610, 'age', 'Napoleon reached the Gunpowder Age'),
               (9000, 'out', 'Bismarck has no score left to check'),
               (11400, 'loss', 'You lost a Barracks at Agra'), (13500, 'out', 'You are out: the lowest score at the '
                                                                          '15:00 chair')]
    return {'run': RUNS + '\\2026-12-10-004', 'match': 1, 'player': 'agent', 'automation': True, 'start': 0,
            'end': 13500, 'length': '15:00', 'how': 'defeated', 'result': 'defeat',
            'reason': 'Eliminated by Musical Chairs at the 15:00 chair: every 5 minutes the player with the lowest '
                      'score is out. Your score was 2,154, the next lowest 2,610 (Qin Shi Huang).',
            'setup': 'Random Quick Match: 4 players, 2 v 2, you with 1 ally; Random Land Map, Small; Musical Chairs '
                     '(5 Minutes), Sudden Death; Normal speed',
            'rules': [{'key': 'mapstyles', 'label': 'Map', 'value': 'Random Land Map'},
                      {'key': 'mapsizes', 'label': 'Map size', 'value': 'Small (2/3-player)'},
                      {'key': 'victories', 'label': 'Victory', 'value': 'Musical Chairs'},
                      {'key': 'chairs', 'label': 'Musical Chairs', 'value': '5  Minutes'},
                      {'key': 'eliminations', 'label': 'Elimination', 'value': 'Sudden Death'},
                      {'key': 'gamespeeds', 'label': 'Game speed', 'value': 'Normal'}],
            'chairs': 5, 'players': players, 'moments': [{'frame': f, 'kind': k, 'text': t} for f, k, t in moments],
            'counts': {'trained': 31, 'built': 12, 'researched': 9, 'units_lost': 17, 'buildings_lost': 1,
                       'killed': 11, 'destroyed': 0, 'cities_taken': 0, 'cities_lost': 0, 'attacks': 4,
                       'captured': 0},
            'notices': [{'frame': 13500, 'text': 'Agent Smith defeated.'}], 'problems': {'total': 2, 'severe': 0},
            'file': 'aftermatch.txt'}
