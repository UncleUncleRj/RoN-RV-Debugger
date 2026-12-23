"""planrules_build: the pack's building rules (buildings towers repair). Behaviour: docs/standing-orders.md, section 6.

Both `buildings` and `towers` put up what a city lacks, one building at a time a city. A tile the game refuses is left
out and another tried; after plan.SPOTS of them that type is given up in that city.
"""
import math

import planpickunits
import playcheck
from plan import SPOTS, Want
from planrule import RETRY_S, Rule, dead, free, ignored, number, short_of, spend
from planrules import _offered
from planshared import SENT_S, hear, near_enemy, paused, said, waits

# what a city wants one of, in the order it gets them; a line name stands for the whole line
DEFAULT = ('Market', 'Temple', 'Library', 'University', 'Granary', 'Lumber Mill', 'Smelter', 'Barracks', 'Stable',
           'Siege Factory', 'Senate')
LINES = (('Stable', 'Auto Plant'), ('Siege Factory', 'Factory'), ('Dock', 'Anchorage', 'Shipyard'),
         ('Tower', 'Keep', 'Stockade', 'Bunker'), ('Fort', 'Castle', 'Fortress', 'Redoubt'))
NAMES = tuple(dict.fromkeys(DEFAULT + tuple(n for line in LINES for n in line) +
                            ('Farm', "Woodcutter's Camp", 'Mine', 'Oil Well', 'Refinery', 'Airbase', 'Missile Silo')))
ONE_A_NATION = ('Senate',)
OUTSIDE = tuple(playcheck.PRODUCTION.values())                  # unit production: just outside the city's circle
HELPS = {helper: name for name, helper in playcheck.GATHER.values()}    # 'Granary' -> 'Farm'
GATHERERS = tuple(playcheck.GATHER)                             # their sites are the rule `work`'s
BUILDERS = 2
SITE_S = 30.0           # game seconds a building sent for may take to show
SITE_NEAR = 4           # tiles: a building this near the tile sent is the one
UNSHOWN = 2             # sent for and never seen this often: the game ignores the type
REPAIRERS = 2           # Citizens on repairs at most


def _line(name):
    return next((line for line in LINES if name in line), (name,))


def _home(view, b):
    """The city a building counts for: its own, else (outside every circle) the nearest."""
    if any(c['index'] == b['city'] for c in view.cities):
        return b['city']
    best = min(view.cities, key=lambda c: math.dist((b['x'], b['y']), (c['tx'], c['ty'])), default=None)
    return best and best['index']


def _is(ask, b, names):
    """Whether a building is of one of the types."""
    return b['type'] in names or b['type_index'] in {ask.resolve(n, 'build') for n in names} - {None}


def _sites(view, memo):
    """Works the answers to the last builds and what has shown since into memo. memo['aimed']: tile -> (type, city)
    of what was sent; memo['sites']: (type, city) -> (game time, tile) of those taken and not shown yet;
    memo['tiles']: (type, city) -> the tiles refused."""
    aimed, sites = memo.setdefault('aimed', {}), memo.setdefault('sites', {})
    tiles = memo.setdefault('tiles', {})
    for want, kind in memo.get('replies', ()):
        if want.args.get('verb') != 'build':
            continue
        tile = want.args['x'], want.args['y']
        key = aimed.pop(tile, None)
        if key is None:
            continue
        hear(memo, view.t, want, kind, key, 'the game refuses %s in %s' % (key[0], _city_name(view, key[1])), key[0],
             have=any(b['type'] == key[0] for b in view.buildings))
        if kind == 'ok':
            sites[key] = view.t, tile
        elif kind in ('blocked', 'final'):
            tiles.setdefault(key, []).append(tile)
    unshown = memo.setdefault('unshown', {})
    for key, (at, tile) in list(sites.items()):
        if any(b['type'] == key[0] and max(abs(b['x'] - tile[0]), abs(b['y'] - tile[1])) <= SITE_NEAR
               for b in view.buildings):
            unshown.pop(key[0], None)
        elif view.t - at < SITE_S:
            continue
        else:
            unshown[key[0]] = unshown.get(key[0], 0) + 1    # its Citizen may have died on the way: once is not proof
            if unshown[key[0]] >= UNSHOWN:
                ignored(memo, key[0], any(b['type'] == key[0] for b in view.buildings))
        del sites[key]


def _city_name(view, index):
    return next((c['name'] for c in view.cities if c['index'] == index), 'city %s' % index)


def _spot(view, ask, name, city, skip):
    """A tile for the building away from any enemy in sight, or None."""
    outside = name in OUTSIDE
    skip = list(skip)
    for _ in range(SPOTS):
        tile = ask.site(name, city, outside, skip=tuple(skip))
        if tile is None or not near_enemy(view, *tile):
            return tile
        skip.append(tile)
    return None


def _put_up(view, ask, memo, cities, wanted, asked):
    """Sends for what the cities lack. wanted: [(line, how many a city)] in the order they are wanted; asked: the
    agent named them, so one the game does not offer is worth saying."""
    _sites(view, memo)
    mine = [c for c in view.cities if cities == 'all' or c['name'].lower() in {str(n).lower() for n in cities}]
    unknown = [] if cities == 'all' else [n for n in cities
                                          if str(n).lower() not in {c['name'].lower() for c in view.cities}]
    funds, live, wants, why, word = free(view), set(), [], '', ''
    if unknown:
        word = why = 'no city of yours is named %s' % ', '.join(unknown)
    held = {u['id'] for u in view.units if u.get('taken') or near_enemy(view, u['x'], u['y'])}
    for city in mine:
        index = city['index']
        here = [b for b in view.buildings if _home(view, b) == index]
        busy = any(b['built'] is False and b['type_index'] not in GATHERERS for b in here)
        # after a refusal here, not the next thing at once either
        busy = busy or any(k[1] == index and view.t - at < RETRY_S for k, (at, _w) in memo.get('standing', {}).items())
        sent = False
        for line, per in wanted:
            where = view.buildings if line[0] in ONE_A_NATION else here
            have = sum(_is(ask, b, line) for b in where)
            coming = [k for k in memo['sites'] if k[0] in line and (line[0] in ONE_A_NATION or k[1] == index)]
            if have + len(coming) >= per:
                continue
            if line[0] in HELPS and not any(b['type'] == HELPS[line[0]] for b in here):
                continue
            name = next((n for n in line if ask.resolve(n, 'build') is not None and _offered(ask, n)), None)
            if name is None:
                if asked:
                    why = why or 'the game does not offer %s now' % line[0]
                continue
            key = name, index
            if dead(memo, name):
                continue
            live.add(key)
            tried = memo['tiles'].get(key, [])
            if len(tried) >= SPOTS:
                continue
            if busy or sent or coming or waits(memo, view.t, key):
                continue
            cost = ask.price(name, 'build')
            if cost is None:
                why = why or 'the price of %s cannot be read' % name
                break
            if short_of(funds, cost):
                why = why or short_of(funds, cost)          # the later ones wait their turn
                break
            tile = _spot(view, ask, name, index, tried)
            if tile is None:
                why = why or 'no site for %s in %s' % (name, city['name'])
                continue
            ids, _words = planpickunits.pick(view, tile, None, {}, held, set(), kind='citizen', few=BUILDERS)
            if not ids:
                why = why or 'no Citizen free'
                break
            held.update(ids)
            spend(funds, cost)
            memo['aimed'][tile] = key
            wants.append(Want({'verb': 'build', 'ids': ids, 'type': name, 'x': tile[0], 'y': tile[1]}, cost, name))
            sent = True
    return said(view, memo, wants, word, why, live)


def buildings(view, ask, cfg, memo):
    """One of each in every city, in the order of `types`; what has nothing to serve is left out."""
    types = [_line(_known(n)) for n in cfg['types'] or DEFAULT]
    return _put_up(view, ask, memo, cfg['cities'], [(line, 1) for line in types], cfg['types'] is not None)


def towers(view, ask, cfg, memo):
    """`per` towers for each city."""
    return _put_up(view, ask, memo, 'all', [(_line('Tower'), cfg['per'])], False)


def repair(view, ask, cfg, memo):
    """Idle Citizens, at most REPAIRERS in all, repair damaged buildings with no enemy near."""
    going = memo.setdefault('going', {})            # unit -> game time it was sent
    for want, kind in memo.get('replies', ()):
        hear(memo, view.t, want, kind, want.args['target'], 'the game refuses a repair of %s' % want.text)
        if kind == 'ok':
            going.update((u, view.t) for u in want.args['ids'])
    damaged = sorted((b for b in view.buildings if b['built'] is not False and b['hurt'] and
                      not near_enemy(view, b['x'], b['y'])), key=lambda b: (b['hp'] / b['max_hp'], b['id']))
    own = {b['id'] for b in view.buildings if b['built'] is not False}
    at_it = {u['id'] for u in view.units if u['job'] == 'repair' or
             (u.get('builds') and u['builds'][0] == view.me and u['builds'][1] in own)}
    for u, at in list(going.items()):
        if view.t - at >= SENT_S:
            del going[u]
    at_it |= set(going)
    held = {u['id'] for u in view.units if u.get('taken') or not u['idle'] or u['id'] in going or
            near_enemy(view, u['x'], u['y'])}
    wants = []
    if not paused(memo, view.t):
        for b in damaged[:max(REPAIRERS - len(at_it), 0)]:
            ids, _words = planpickunits.pick(view, (b['x'], b['y']), 1, {}, held, set(), kind='citizen')
            if not ids:
                break
            held.update(ids)
            wants.append(Want({'verb': 'repair', 'ids': ids, 'target': b['id']}, {}, '%s #%d' % (b['type'], b['id'])))
    word = '%d damaged' % len(damaged) if damaged else ''
    return said(view, memo, wants, word, '', {b['id'] for b in damaged})


def _known(name):
    """A building name as this module writes it, None for an unknown one."""
    return next((n for n in NAMES if n.lower() == str(name).strip().lower()), None)


def _types(setting, value):
    if value is not None and (not isinstance(value, list) or not value or
                              not all(isinstance(v, str) and _known(v) for v in value)):
        raise ValueError('%s is a list of building names, such as %s' % (setting, ', '.join(DEFAULT[:4])))
    return value


def _cities(setting, value):
    if value != 'all' and (not isinstance(value, list) or not value or
                           not all(isinstance(v, str) and v.strip() for v in value)):
        raise ValueError("%s is 'all' or a list of your city names" % setting)
    return value


def _per(setting, value):
    if not number(setting, value):
        raise ValueError('%s is a whole number from 1, not 0' % setting)
    return value


RULES = {
    'buildings': Rule(buildings, {'types': None, 'cities': 'all'}, kinds={'types': _types, 'cities': _cities}),
    'towers': Rule(towers, {'per': 1}, kinds={'per': _per}),
    'repair': Rule(repair),
}
