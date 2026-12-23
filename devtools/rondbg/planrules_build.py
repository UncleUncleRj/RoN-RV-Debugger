"""planrules_build: the pack's building rules (buildings towers repair). Behaviour: docs/standing-orders.md, section 6.

Both `buildings` and `towers` put up what a city lacks: one building at a time a city, more while Citizens are idle. A
tile the game refuses is left out and another tried; after plan.SPOTS of them that type is given up in that city.
"""
import math
from dataclasses import replace

import planpause
import planpickunits
import playcheck
import roster
from plan import SPOTS, Want
from planrule import (RETRY_S, SITE_NEAR, Rule, Wait, absent, coming, dead, free, heard, number, offered, said, short_of,
                      shown, spend, waits, worked_on, worse)
from planrules import CITY_CENTERS
from planshared import SENT_S, near_enemy, threatened
from plansites import LINES, ONE_A_NATION, home as _home, line as _line

# what a city wants one of, in the order it gets them; a line name stands for the whole line
DEFAULT = ('Market', 'Temple', 'Library', 'University', 'Granary', 'Lumber Mill', 'Smelter', 'Barracks', 'Stable',
           'Siege Factory', 'Senate')
NAMES = tuple(dict.fromkeys(DEFAULT + tuple(n for line in LINES for n in line) +
                            ('Farm', "Woodcutter's Camp", 'Mine', 'Oil Well', 'Refinery', 'Airbase', 'Missile Silo')))
OUTSIDE = tuple(playcheck.PRODUCTION.values())                  # unit production: just outside the city's circle
HELPS = {helper: name for name, helper in playcheck.GATHER.values()}    # 'Granary' -> 'Farm'
GATHERERS = tuple(playcheck.GATHER)                             # their sites are the rule `work`'s
BUILDERS = 2
SITES_MOST = 3          # buildings going up in a city at once, while there are idle Citizens for them
REPAIRERS = 2           # Citizens on repairs at most while there are no builders; a City Center's apart
CENTER_REPAIRERS = 4    # Citizens who repair a City Center; repair() tells the agent the number
WORN = 0.75             # below this share of its health a building is worth a Citizen who gathers
CALLED_FROM = 30        # tiles from which one who gathers is called to repair


def _is(ask, b, names):
    """Whether a building is of one of the types."""
    return b['type'] in names or b['type_index'] in {ask.resolve(n, 'build') for n in names} - {None}


def _cancelled(view, ask, rule, line, city):
    """Whether the agent cancelled one of the line there (one a nation: anywhere), so that the rule puts none up."""
    return any(_is(ask, site, line) and (line[0] in ONE_A_NATION or site['city'] == city)
               for site in planpause.cancelled(view, rule))


def _sites(view, memo):
    """Works the answers to the last builds and what has shown since into memo. memo['aimed']: tile -> (type, city)
    of what was sent; memo['sites']: planrule.shown; memo['tiles']: (type, city) -> the tiles refused;
    memo['placed']: (type, tile) of the builds the game took."""
    aimed, sites = memo.setdefault('aimed', {}), memo.setdefault('sites', {})
    tiles, placed = memo.setdefault('tiles', {}), memo.setdefault('placed', set())
    for want, kind in memo.get('replies', ()):
        if want.args.get('verb') != 'build':
            continue
        if want.args.get('target') is not None:                 # a Citizen to a site left alone
            heard(memo, view.t, ('join', want.args['target']), want.text, kind)
            continue
        tile = want.args['x'], want.args['y']
        key = aimed.pop(tile, None)
        if key is None:
            continue
        heard(memo, view.t, key, '%s in %s' % (key[0], _city_name(view, key[1])), kind, key[0],
              have=any(b['type'] == key[0] for b in view.buildings))
        if kind != 'held':                                      # refusals in a row of this type here
            tries = memo.setdefault('tries', {})
            tries[key] = 0 if kind == 'ok' else tries.get(key, 0) + 1
        if kind == 'ok':
            sites[key] = view.t, tile
            placed.add((key[0], tile))
        elif kind in ('blocked', 'final'):
            tiles.setdefault(key, []).append(tile)
    shown(view, memo)


def _placed(memo, b):
    return any(name == b['type'] and max(abs(b['x'] - x), abs(b['y'] - y)) <= SITE_NEAR
               for name, (x, y) in memo['placed'])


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


def _at_once(view, held):
    """How many buildings may go up in a city now: one, and one more for each pair of builders, or with the rule
    `builders` off of idle Citizens, who are free."""
    free_ones = sum(bool(u['idle']) and u['id'] not in held and roster.is_citizen(u) and not u.get('inside') and
                    (not view.builders or u['id'] in view.builders) for u in view.units)
    return min(1 + free_ones // BUILDERS, SITES_MOST)


def _nobody(view, later):
    """Why no Citizen builds: the builders come by themselves; without them, `later` (a Wait or a str) as it is."""
    return Wait('the builders are busy') if view.builders else later('no Citizen free')


def _in_turn(memo, city, wanted):
    """wanted in the order to try it in the city. After a refusal the next building gets its turn first; then the one
    refused longest ago is tried again, before anything new, for a refusal not tried again would stand for good. Turns
    of the two kinds alternate, so neither holds the other up. memo['turns']: city -> (key last sent, a retry)."""
    last, retried = memo.get('turns', {}).get(city, (None, True))

    def place(entry):
        for name in entry[0]:
            at = memo.get('refused', {}).get((name, city))
            if at is not None:
                return (0 if not retried and last != (name, city) else 2), at
        return 1, 0

    return sorted(wanted, key=place)


def _put_up(view, ask, memo, cities, wanted, asked, rule):
    """Sends for what the cities lack. wanted: [(line, how many a city)] in the order they are wanted; asked: the
    agent named them, so one the game does not offer is worth saying; rule: the name of the one that runs."""
    _sites(view, memo)
    mine = [c for c in view.cities if cities == 'all' or c['name'].lower() in {str(n).lower() for n in cities}]
    unknown = [] if cities == 'all' else [n for n in cities
                                          if str(n).lower() not in {c['name'].lower() for c in view.cities}]
    funds, live, wants, why, word = free(view), set(), [], '', ''
    occupied = set()                # cities where a refused build cannot be retried yet: building, money, hands
    on = worked_on(view)
    later = Wait if memo['sites'] or coming(view) else str          # a build under way: the rest follows it
    # the types whose sites this rule waits for: what it wants and the ordinary ones, not a Wonder or a Fort
    ordinary = {n for line, _per in wanted for n in line} | set(DEFAULT) | set(_line('Tower'))
    if unknown:
        word = why = 'no city of yours is named %s' % ', '.join(unknown)
    held = {u['id'] for u in view.units if u.get('taken') or near_enemy(view, u['x'], u['y'])}
    for city in mine:
        index = city['index']
        here = [b for b in view.buildings if _home(view, b) == index]
        sites = [b for b in here if b['built'] is False and b['id'] not in view.paused_sites and
                 b['type_index'] not in GATHERERS and
                 (_is(ask, b, ordinary) or _placed(memo, b))]
        # a site nobody builds is helped, not waited for; one of an order of the list is that order's
        left = [b for b in sites if b['id'] not in on and b['id'] not in view.listed_sites and
                not near_enemy(view, b['x'], b['y'])]
        going = sum(b['id'] in on for b in sites)
        busy = bool(left) or going >= _at_once(view, held)
        if busy or going or any(k[1] == index for k in memo['sites']):
            occupied.add(index)
        # after a refusal here, not the next thing at once either
        busy = busy or any(k[0] != 'join' and k[1] == index and view.t - at < RETRY_S
                           for k, at in memo.get('refused', {}).items())
        sent, awaited = False, set()            # awaited: the resources that a building before it in the order costs
        if left:
            site = min(left, key=lambda b: b['id'])
            key = 'join', site['id']
            live.add(key)
            if not waits(memo, view.t, key):
                ids, _words = planpickunits.pick(view, (site['x'], site['y']), 1, {}, held, set(view.sought), kind='citizen',
                                                 builds=True)
                if ids:
                    held.update(ids)
                    wants.append(Want({'verb': 'build', 'ids': ids, 'target': site['id']}, {},
                                      'a Citizen to %s #%d' % (site['type'], site['id'])))
                    sent = True
                else:
                    why = worse(why, _nobody(view, later))
        for line, per in _in_turn(memo, index, wanted):
            where = view.buildings if line[0] in ONE_A_NATION else here
            have = sum(_is(ask, b, line) for b in where)
            sent_for = [k for k in memo['sites'] if k[0] in line and (line[0] in ONE_A_NATION or k[1] == index)]
            if have + len(sent_for) >= per or _cancelled(view, ask, rule, line, index):
                continue
            if line[0] in HELPS and not any(b['type'] == HELPS[line[0]] for b in here):
                continue
            name = next((n for n in line if ask.resolve(n, 'build') is not None and offered(ask, n)), None)
            if name is None:
                if asked:
                    why = worse(why, absent(view, ask, memo, 'the game does not offer %s now' % line[0], *line))
                continue
            key = name, index
            if dead(memo, name):
                continue
            live.add(key)
            tried = memo['tiles'].get(key, [])
            if len(tried) >= SPOTS:
                continue
            if busy or sent or sent_for or waits(memo, view.t, key):
                continue
            cost = ask.price(name, 'build')
            if cost is None:
                why = worse(why, 'the price of %s cannot be read' % name)
                break
            if awaited & {r for r, v in cost.items() if v}:
                continue
            if short_of(funds, cost):
                why = worse(why, short_of(funds, cost))
                occupied.add(index)
                if any(v > max(funds.get(r, 0), 0) and not view.spoken.get(r) for r, v in cost.items()):
                    break                                   # the later ones wait their turn
                # kept back for something else, it may be long in coming: what costs nothing of the same goes ahead
                awaited |= {r for r, v in cost.items() if v}
                continue
            tile = _spot(view, ask, name, index, tried)
            if tile is None:
                why = worse(why, 'no site for %s in %s' % (name, city['name']))
                continue
            ids, _words = planpickunits.pick(view, tile, None, {}, held, set(view.sought), kind='citizen', few=BUILDERS,
                                             builds=True)
            if not ids:
                why = worse(why, _nobody(view, later))
                occupied.add(index)
                break
            held.update(ids)
            spend(funds, cost)
            memo['aimed'][tile] = key
            memo.setdefault('turns', {})[index] = key, key in memo.get('refused', {})
            wants.append(Want({'verb': 'build', 'ids': ids, 'type': name, 'x': tile[0], 'y': tile[1]}, cost, name))
            sent = True
    # one refusal that cannot be tried again yet is not one the agent must see to
    quiet = {what for what, key in memo.get('refusing', {}).items()
             if key[1] in occupied and memo.get('tries', {}).get(key) == 1}
    return said(view, memo, wants, word, why, live=live.__contains__, quiet=quiet)


def buildings(view, ask, cfg, memo):
    """One of each in every city, in the order of `types`; what has nothing to serve is left out."""
    types = [_line(_known(n)) for n in cfg['types'] or DEFAULT]
    return _put_up(view, ask, memo, cfg['cities'], [(line, 1) for line in types], cfg['types'] is not None,
                   'buildings')


def towers(view, ask, cfg, memo):
    """`per` towers for each city."""
    return _put_up(view, ask, memo, 'all', [(_line('Tower'), cfg['per'])], False, 'towers')


def _repairing(view, going):
    """{building: how many repair it}, those just sent (going: Citizen -> (the building, when)) counted."""
    own = {b['id'] for b in view.buildings if b['built'] is not False}
    at = {u['id']: u['builds'][1] for u in view.units
          if u.get('builds') and u['builds'][0] == view.me and u['builds'][1] in own}
    at = {**{u: b for u, (b, _when) in going.items()}, **at}
    return {b: sum(x == b for x in at.values()) for b in at.values()}


def _hands(view, b, held, count):
    """Up to `count` Citizens to repair b: builders and idle ones; for a City Center, and with the rule `builders` off for
    whatever has lost much, those who gather near it too: a city that falls has no more farms."""
    ids, _words = planpickunits.pick(view, (b['x'], b['y']), count, {}, held | {
        u['id'] for u in view.units if not u['idle'] and u['id'] not in view.builders}, set(view.sought),
        kind='citizen', builds=True)
    center = b['type_index'] in CITY_CENTERS
    if len(ids) < count and (center or not view.builders and not ids and b['hp'] < WORN * b['max_hp']):
        more, _words = planpickunits.pick(replace(view, builders={}), (b['x'], b['y']), None, {}, held | set(ids) | {
            u['id'] for u in view.units if math.dist((u['x'], u['y']), (b['x'], b['y'])) > CALLED_FROM},
            set(view.sought), kind='citizen', upto=count - len(ids) if center else 1)
        ids += more
    return ids


def repair(view, ask, cfg, memo):
    """Repairs damaged buildings once no enemy soldier is near, City Centers first.
    Up to 4 Citizens repair a City Center: builders, idle Citizens, and those who gather near it too."""
    going = memo.setdefault('going', {})            # Citizen -> (the building it was sent to repair, when)
    for want, kind in memo.get('replies', ()):
        heard(memo, view.t, want.args['target'], 'a repair of %s' % want.text, kind)
        if kind == 'ok':
            going.update((u, (want.args['target'], view.t)) for u in want.args['ids'])
    for u in [u for u, (_b, at) in going.items() if view.t - at >= SENT_S]:
        del going[u]
    damaged = sorted((b for b in view.buildings if b['built'] is not False and b['hurt'] and
                      not threatened(view, b['x'], b['y'])),
                     key=lambda b: (b['type_index'] not in CITY_CENTERS, b['hp'] / b['max_hp'], b['id']))
    on = _repairing(view, going)
    # with no builders few are called away; with them, as many as are free
    room = REPAIRERS - sum(on.values()) if not view.builders else len(view.builders)
    held = {u['id'] for u in view.units if u.get('taken') or u['id'] in going or threatened(view, u['x'], u['y'])}
    wants = []
    for b in damaged:
        center = b['type_index'] in CITY_CENTERS
        count = (CENTER_REPAIRERS if center else 1) - on.get(b['id'], 0)
        if count <= 0 or not center and room <= 0 or waits(memo, view.t, b['id']):
            continue
        ids = _hands(view, b, held, count)
        if ids:
            held.update(ids)
            room -= len(ids)
            wants.append(Want({'verb': 'repair', 'ids': ids, 'target': b['id']}, {}, '%s #%d' % (b['type'], b['id'])))
    word = '%d damaged' % len(damaged) if damaged else ''
    return said(view, memo, wants, word, '', live={b['id'] for b in damaged}.__contains__)


def _known(name):
    """A building name as this module writes it, None for an unknown one."""
    return next((n for n in NAMES if n.lower() == str(name).strip().lower()), None)


def _can_put_up(names, memo, view, ask, rule):
    """Those of the names that are coming: a site of it stands that is not paused, or the game offers it now and it is
    neither left out nor, in every city, given up or cancelled."""
    going = {b['type'] for b in view.buildings if b['built'] is False and b['id'] not in view.paused_sites}
    tiles = memo.get('tiles', {})

    def given_up(name):
        return view.cities and all(len(tiles.get((name, c['index']), ())) >= SPOTS or
                                   _cancelled(view, ask, rule, _line(name), c['index']) for c in view.cities)

    return {n for n in names if n in going or not dead(memo, n) and not given_up(n) and
            ask.resolve(n, 'build') is not None and offered(ask, n)}


def _puts_up(settings, memo, view, ask):
    def everywhere(line):       # each city has its one, a paused site too, or had it cancelled: no more is put up
        have = {_home(view, b) for b in view.buildings if _is(ask, b, line) and
                (b['built'] is not False or b['id'] in view.paused_sites)}
        have |= {c['index'] for c in view.cities if _cancelled(view, ask, 'buildings', line, c['index'])}
        return view.cities and (have >= {c['index'] for c in view.cities} or line[0] in ONE_A_NATION and have)

    lines = (_line(_known(t)) for t in settings.get('types') or DEFAULT)
    return _can_put_up([n for line in lines if not everywhere(line) for n in line], memo, view, ask, 'buildings')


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
    'buildings': Rule(buildings, {'types': None, 'cities': 'all'}, kinds={'types': _types, 'cities': _cities},
                      puts_up=_puts_up),
    'towers': Rule(towers, {'per': 1}, kinds={'per': _per}, puts_up=lambda settings, memo, view, ask: _can_put_up(
        _line('Tower'), memo, view, ask, 'towers')),
    'repair': Rule(repair),
}
