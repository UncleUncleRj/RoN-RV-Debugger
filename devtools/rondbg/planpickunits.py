"""planpickunits: which units an order takes when it names none: `take` {count, job, city, type, near}, and a build
without ids. The plan's list, its rules and the direct orders all choose here.

Pure: no daemon, no game, no clock. A view here is anything with t, me, units, buildings, cities, enemies and
treasury as plan.View holds them; each unit carries what roster.describe gives. Behaviour: docs/standing-orders.md,
"Orders by description".
"""
import math

import roster
from ordertables import RES_NAMES, SPECS
from ordertargets import target_of
from orderworld import nearest_gathering

TAKE_KEYS = ('count', 'job', 'city', 'type', 'near')
WORKING = ('build', 'repair')           # jobs a Citizen is left at unless the order names them
CITIZEN_VERBS = ('build', 'gather', 'repair')
FIGHTING_VERBS = ('attack', 'patrol', 'guard')
BUILDERS = 2                            # Citizens a build takes when no number is asked


def read_take(verb, army, take, ids=None, type=None, idle=False):
    """`take` as an order gave it, checked: {count, job, city, type, near}, those given. ValueError in one line.
    verb: the order's; army: whether it is an army order; ids, type, idle: what else the order names units by."""
    if not isinstance(take, dict):
        raise ValueError('take is an object of %s' % ', '.join(TAKE_KEYS))
    if not army and SPECS.get(verb, {}).get('acts') != 'unit':
        raise ValueError('%s takes no units by description' % verb)
    if ids is not None:
        raise ValueError('name units by ids or by take, not both')
    if type or idle:
        raise ValueError('take says which units: not with type or idle beside it')
    unknown = sorted(set(take) - set(TAKE_KEYS))
    if unknown:
        raise ValueError('take: unknown field %s' % ', '.join(unknown))
    out = {k: v for k, v in take.items() if v is not None}
    if 'count' in out:
        count = str(out['count']).strip()
        if not count.isdigit() or not int(count):
            raise ValueError('take: count is a whole number from 1, not %r' % (out['count'],))
        out['count'] = int(count)
    if 'job' in out:
        out['job'] = roster.job_word(out['job'])
    for key in ('city', 'near', 'type'):
        if key in out and not (isinstance(out[key], str) and out[key].strip()):
            raise ValueError('take: %s is a %s' % (key, 'unit type name' if key == 'type' else 'city name of yours'))
    return out


def _city(view, name):
    want = name.strip().lower()
    city = next((c for c in view.cities if c['name'].lower() == want), None)
    if city is None:
        raise ValueError('no city of yours is named %r: %s' % (
            name, ', '.join(c['name'] for c in view.cities) or 'you have none'))
    return city


def _of_type(units, name):
    """The units of a type: by its name or plural, else by a part of the name."""
    want = name.strip().lower()
    exact = [u for u in units
             if want in (u['type'].lower(), roster.plural(u['type'], 2).lower(), u['type'].lower().rstrip('s'))]
    return exact or [u for u in units if want in u['type'].lower()]


def unknown_type(view, name, resolve):
    """Why `name` is no unit type, naming those you have; None when it is one. resolve(name) -> the type's index or
    None: the game is asked only when no unit of yours is of it."""
    if _of_type(view.units, name):
        return None
    word = name.strip()
    forms = [word] + [word[:-len(end)] for end in ('s', 'es') if word.lower().endswith(end)]
    if any(resolve(form) is not None for form in forms):
        return None
    mine = sorted({u['type'] for u in view.units})
    return 'no unit type %r: you have %s' % (name, ', '.join(mine) or 'no units')


def city_at(view, x, y):
    """The index of the city nearest the tile, None with no city."""
    best = min(view.cities, key=lambda c: math.dist((x, y), (c['tx'], c['ty'])), default=None)
    return best and best['index']


def opening(view):
    """Whether the nation has only its first city, in the first age: every Citizen is needed to gather then."""
    return len(view.cities) < 2 and view.age_index < 1


def crews(memo, view):
    """{Citizen: the index of its city} of the builders who live, from the memo of the rule `builders`."""
    units = {u['id']: u for u in view.units}
    return {i: city for i, (born, city) in memo.get('crew', {}).items()
            if i in units and units[i].get('born') == born}


def _crew(view, near, held):
    """The builders (View.builders) who are free for work at the tile, those of its city first, each time the nearest
    first. Those who help at a site elsewhere come back for one at home."""
    here = city_at(view, *near) if near else None
    where = {b['id']: b for b in view.buildings}

    def away(u):
        site = where.get(u['builds'][1]) if u.get('builds') and u['builds'][0] == view.me else None
        return site is not None and view.builders[u['id']] == here and city_at(view, site['x'], site['y']) != here

    found = [u for u in view.units if u['id'] in view.builders and u['id'] not in held and not u.get('inside') and
             (u['job'] not in WORKING and not u.get('builds') or away(u))]
    return sorted(found, key=lambda u: (view.builders[u['id']] != here,
                                        math.dist((u['x'], u['y']), near) if near else 0, u['id']))


def pick(view, near, count, take, held, short, kind=None, inside=False, site=None, at=None, few=None, upto=None,
         builds=False):
    """(ids, words) of the units taken, in the order they are taken: the nearest idle, the other idle, those who
    gather the resource there is most of and `short` does not name, the other gatherers, then whoever is left.

    near: the tile the order goes to (None: the take's city, else the lowest id). count: how many (None: all that
    fit). take: read_take's. held: unit ids not to be had. short: resources orders are short of. kind: 'citizen' or
    'military' only. inside: take those inside a building, and no others. site: (player, id) whose builders are not
    wanted; at: your building whose workers are not. few: with no count, up to this many, idle ones alone while there
    are any. upto: with no count, up to this many. builds: it is to build or repair, which the builders do when there
    are any (View.builders), then idle Citizens, and nobody who gathers; for other work kind 'citizen' leaves the
    builders out. ValueError for a city there is none of."""
    job = take.get('job')
    builders = getattr(view, 'builders', None) or {}
    if builders and kind == 'citizen' and not set(take) - {'count'}:
        if builds:
            idle = [u for u in view.units if u['id'] not in held and u['id'] not in builders and u.get('idle') and
                    roster.is_citizen(u)]
            idle.sort(key=lambda u: (math.dist((u['x'], u['y']), near) if near else 0, u['id']))
            crew = [u for u in _crew(view, near, held) if not site or u.get('builds') != site]
            chosen = (crew + idle)[:count or upto or few or BUILDERS]
            return [u['id'] for u in chosen], _words(roster.city_map(view), chosen)
        held = held | set(builders)
    home = _city(view, take['city']) if 'city' in take else None
    by = _city(view, take['near']) if 'near' in take else None
    city_map = roster.city_map(view)
    found = [u for u in view.units if u['id'] not in held and bool(u.get('inside')) == inside]
    if 'type' in take:
        found = _of_type(found, take['type'])
    if kind == 'citizen':
        found = [u for u in found if roster.is_citizen(u)]
    elif kind == 'military':
        found = [u for u in found if u['military']]
    if job:
        found = [u for u in found if roster.does(u, job, city_map.own)]
    if job not in WORKING:
        found = [u for u in found if u['job'] not in WORKING and not u.get('builds')]
    found = [u for u in found if (not site or u.get('builds') != site) and (not at or u.get('at') != at) and
             (not home or city_map.city_of(u) == home['index']) and (not by or city_map.near(u) == by['index'])]
    place = by or home
    origin = near or (place and (place['tx'], place['ty']))
    found.sort(key=lambda u: (math.dist((u['x'], u['y']), origin) if origin else 0, u['id']))
    idle = [u for u in found if u.get('idle')]
    gatherers = [u for u in found if not u.get('idle') and (u.get('gathers') or u['job'] == 'gather')]
    free = [r for r in RES_NAMES if r not in short and any(u.get('gathers') == r for u in gatherers)]
    most = max(free, key=lambda r: view.treasury.get(r, 0), default=None)
    first = [u for u in gatherers if most and u.get('gathers') == most]
    ordered = idle + first + [u for u in gatherers if u not in first]
    ordered += [u for u in found if u not in ordered]
    want = upto if count is None else count
    if count is None and few:
        ordered, want = (idle, few) if idle else (ordered, min(few, BUILDERS))      # working ones are not drawn off for more
    chosen = ordered[:want]
    words = _words(city_map, chosen)
    if count and chosen and len(chosen) < count:
        words += '; %d of %d' % (len(chosen), count)
    return [u['id'] for u in chosen], words


def _words(city_map, chosen):
    """'took #23 24 25 from wood in Washington (now 1 of 5)': who was taken, from what, and what is left there."""
    sources = {}                    # (what they did, city index, word) -> ids
    for u in chosen:
        building = city_map.own.get(u.get('at')) if u['job'] == 'gather' else None
        word = roster.GATHER_KINDS.get(building['type_index'], (None,))[0] if building else None
        if word:
            index = city_map.city_of(u)
            key = 'from', index, word
        else:
            key = 'from gathering' if u['job'] == 'gather' else '(%s)' % roster.SAYS[u['job']], None, None
        sources.setdefault(key, []).append(u['id'])
    parts = []
    for (what, index, word), ids in sources.items():
        text = '#' + ' '.join(str(i) for i in sorted(ids))
        if word:
            there = sum(1 for u in city_map.view.units
                        if u['job'] == 'gather' and u.get('at') in city_map.own and city_map.city_of(u) == index and
                        roster.GATHER_KINDS.get(city_map.own[u['at']]['type_index'], ('',))[0] == word)
            city = city_map.city_name(index)
            text += ' from %s%s (now %d of %d)' % (word.lower(), ' in %s' % city if city else '',
                                                   there - len(ids), city_map.room(index, word))
        else:
            text += ' ' + what
        parts.append(text)
    return 'took ' + ', '.join(parts) if parts else ''


# -- an order's own units ------------------------------------------------------------------------------------------------
def _origin(view, args, target):
    """The tile an order goes to, None when it names none the view knows."""
    if args.get('x') is not None and args.get('y') is not None:
        return args['x'], args['y']
    if not target:
        return None
    who, oid = target
    if who == view.me:
        things = view.buildings + view.units
    else:
        things = [e for e in view.enemies if e['who'] == who]
        site = getattr(view, 'ally_sites', {}).get(target)
        things += [dict(site, id=oid)] if site else []
    return next(((t['x'], t['y']) for t in things if t['id'] == oid), None)


def _gathered_at(view, args, target):
    """Your building a gather goes to: the target, or the one at its tile; None when the view shows none."""
    if target:
        return next((b for b in view.buildings if target[0] == view.me and b['id'] == target[1]), None)
    if args.get('x') is None or args.get('y') is None:
        return None
    found = nearest_gathering(view.buildings, args['x'], args['y'], lambda b: b['type_index'] in roster.GATHER_KINDS)
    return next((b for b in view.buildings if b['id'] == found), None)


def choose(view, args, take, held, short, spot=None, crew=BUILDERS):
    """(ids, words) for an order that names no units, or ([], why none fits). args: the order's (op_order's, or
    op_army's with army=True), a build's site already a tile. take: read_take's, None for a build without ids.
    spot: the target's tile when the view does not hold it. crew: the Citizens a build takes that names no number."""
    army = bool(args.get('army'))
    verb = str(args.get('order' if army else 'verb')).lower()
    target = target_of(args, view.me)
    target = None if target[1] is None else target
    named = take or {}
    kind = None
    if not army and verb in CITIZEN_VERBS:
        kind = 'citizen'
    elif 'type' not in named and verb != 'come-out' and (army or verb in FIGHTING_VERBS or 'job' not in named):
        kind = 'military'
    count, few, upto, at = named.get('count'), None, None, None
    if not army and verb == 'gather':
        building = _gathered_at(view, args, target)
        if building:
            at = building['id']
        if not count:               # as many as there is room for, one when that is not known
            room = building.get('room') if building and building['type_index'] in roster.GATHER_KINDS else None
            upto = 1 if room is None else room - sum(u['job'] == 'gather' and u.get('at') == at for u in view.units)
            if upto <= 0:
                return [], 'no room at %s #%d' % (building['type'], at)
    if not army and verb == 'repair':
        upto = 1
    if not army and verb == 'build':
        count = count or int(args.get('count') or 0) or (1 if target else None)
        few = crew
    how = dict(kind=kind, inside=verb == 'come-out', few=few, upto=upto, at=at,
               site=target if verb in ('build', 'repair') else None, builds=verb in ('build', 'repair'))
    near = _origin(view, args, target) or spot
    ids, words = pick(view, near, count, named, held, short, **how)
    if ids:
        return ids, words
    why = 'no unit fits'
    said = ', '.join('%s %s' % (k, named[k]) for k in TAKE_KEYS if k in named and k != 'count')
    if said:
        why += ' (%s)' % said
    indoors = 0 if how['inside'] else len(pick(view, None, None, named, held, short, **dict(how, inside=True))[0])
    if indoors:
        why += '; %d inside a building, which take no order until they come out' % indoors
    return [], why
