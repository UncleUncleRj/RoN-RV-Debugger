"""roster: what every own unit does and where: its job from its orders, the units grouped, and the lines of text.

Pure: no daemon, no game, no clock. A view here is anything with t, me, units, buildings, cities, goods and enemies
as plan.View holds them; each unit carries what describe() gives, since (unitwatch.py), and cat where it is known.
Behaviour: docs/standing-orders.md, "Who does what: the roster".
"""
import math

import tiles
from board import AIR, SCOUTS, SHIPS
from playcheck import CITIZEN, is_merchant, served, worked_by
from unitorders import (AIR_ATTACK_GROUND, AIR_PATROL, ATTACK, ATTACK_GROUND, ATTACK_TO, AWAIT_BOARD, BOARD_SHIP,
                        BUILD_AT, CAST_SPELL, CHANGE_FORM, EXPLORE_TO, FLEE_TO, FOLLOW, GARRISON, GATHER,
                        GROUP_ATTACK, GROUP_ATTACK_TO, GROUP_MOVE, GROUP_PATROL, GUARD, MOVE_TO, NONE, PATROL, REPAIR,
                        SPECIAL_ANIM, STRAFE, THINK, TRADE_ROUTE)

# job -> the OrderIndex values that are it
JOBS = {'gather': (GATHER,), 'build': (BUILD_AT,), 'repair': (REPAIR,),
        'move': (MOVE_TO, EXPLORE_TO, FLEE_TO, BOARD_SHIP, FOLLOW, GROUP_MOVE, GARRISON),
        'attack': (ATTACK_TO, ATTACK, STRAFE, GROUP_ATTACK, GROUP_ATTACK_TO, ATTACK_GROUND, AIR_ATTACK_GROUND),
        'guard': (PATROL, GUARD, AIR_PATROL, GROUP_PATROL),
        'other': (NONE, AWAIT_BOARD, CAST_SPELL, TRADE_ROUTE, CHANGE_FORM, SPECIAL_ANIM, THINK), 'idle': (),
        'inside': ()}
JOB_OF = {index: job for job, indexes in JOBS.items() for index in indexes}
# the header's words, in the order it counts them
SAYS = {'gather': 'gathering', 'build': 'building', 'repair': 'repairing', 'move': 'moving', 'attack': 'attacking',
        'guard': 'guarding', 'inside': 'inside', 'other': 'busy otherwise', 'idle': 'idle'}

UNIVERSITY, PLATFORM = 0x1A4, 0x1A6
SCHOLARS = (0x34, 0x35)
# a building type that takes gatherers -> (the roster's word, the resource: BuildTypeData::get_good)
GATHER_KINDS = {0x1A1: ('Farms', 'food'), 0x1A2: ('Wood', 'timber'), 0x1A3: ('Mine', 'metal'),
                UNIVERSITY: ('University', 'knowledge'), 0x1A5: ('Oil', 'oil'), PLATFORM: ('Oil', 'oil')}
IDLE = ('Citizens', 'Merchants', 'Scouts', 'military', 'ships', 'aircraft', 'others')     # a line each, in this order
IDLE_GROUPED = ('military', 'ships', 'aircraft')        # told by type and place; of the others each unit
BUILDERS = 'builders'       # what the names of the builders' groups start with
NEAR_GOAL = 5               # tiles: units whose goals are this close move together
WORLD_PER_TILE = 192


# -- one unit -------------------------------------------------------------------------------------------------------------
def current(chain):
    """The order a unit is carrying out, as UnitData::get_action finds it: the ways to it (move orders nobody gave)
    and a change of form stand in front of it. With nothing behind them, the last one."""
    for order in chain[:-1]:
        if not (order['walk'] or order['index'] == CHANGE_FORM):
            return order
    return chain[-1] if chain else None


def _tile(point):
    return point[0] // WORLD_PER_TILE, point[1] // WORLD_PER_TILE


def describe(type_index, read, me, own):
    """What a unit of this type does, from unitorders' reading of it. own: {id: building} of your buildings.
    idle, inside, orders (their number), job, at (your building it is at, or None), target ((player, id)), goal
    (a tile), gathers (a resource) and builds (the site its orders build or repair, else None)."""
    chain, container = read['chain'], read['inside']
    order = current(chain)
    inside = container >= 0
    mine = lambda t: t[1] if t and t[0] == me and t[1] in own else None      # noqa: E731
    at = goal = target = None
    if order:
        job = JOB_OF.get(order['index'], 'other')
        target = order['target']
        goal = next((_tile(o['point']) for o in chain if o['point']), None)
        if job in ('gather', 'build', 'repair', 'guard') or order['index'] == GARRISON:
            at = mine(target)
    else:
        job = 'idle' if read['on_map'] else 'other'
    if inside:
        home = mine((read['inside_who'], container))
        kind = own[home]['type_index'] if home is not None else None
        if kind == UNIVERSITY and type_index in SCHOLARS or kind == PLATFORM and type_index in CITIZEN:
            job, at, target = 'gather', home, (me, home)
        elif job == 'gather' and (home is None or home == at or at is None and kind in GATHER_KINDS):
            at = home if at is None else at         # at work in there; elsewhere it hides, its work still to go on
        else:
            job, at, goal = 'inside', home, None
            target = (read['inside_who'], container) if read['inside_who'] else None
    gathers = GATHER_KINDS.get(own[at]['type_index'], (None, None))[1] if job == 'gather' and at is not None else None
    builds = next((o['target'] for o in chain if o['index'] in (BUILD_AT, REPAIR)), None)
    return {'idle': read['on_map'] and not chain, 'inside': inside, 'orders': read['count'], 'job': job, 'at': at,
            'target': target, 'goal': goal, 'gathers': gathers, 'builds': builds}


# -- the groups -----------------------------------------------------------------------------------------------------------
def plural(name, n):
    if n == 1 or name.endswith(('s', 'men', 'ry')):
        return name
    return name + ('es' if name.endswith('x') else 's')


def _far(a, b):
    return tiles.vector_dist(int(a[0]) - int(b[0]), int(a[1]) - int(b[1]))


class _Map:
    """The view's buildings, cities and enemies by id, and which city a unit belongs to."""

    def __init__(self, view):
        self.view = view
        self.own = {b['id']: b for b in view.buildings}
        self.units = {u['id']: u for u in view.units}
        self.cities = {c['index']: c for c in view.cities}
        self.others = {(e['who'], e['id']): e for e in view.enemies}
        self.workers = {}
        for u in view.units:
            if u['job'] == 'gather' and u['at'] is not None:
                self.workers[u['at']] = self.workers.get(u['at'], 0) + 1

    def near(self, unit):
        """The index of the city nearest the unit, None with no city."""
        at = unit['x'], unit['y']
        best = min(self.view.cities, key=lambda c: _far(at, (c['tx'], c['ty'])), default=None)
        return best['index'] if best else None

    def city_of(self, unit):
        """The city its line stands under: of the building it works at or builds, else the nearest."""
        site = unit['at']
        if unit['job'] in ('gather', 'build', 'repair') and site in self.own:
            index = self.own[site]['city']
            return index if index in self.cities else None
        return self.near(unit)

    def city_name(self, index):
        return self.cities[index]['name'] if index in self.cities else None

    def thing(self, target):
        """'Temple #2040' for (player, id); '#id' when its type is not known."""
        if not target:
            return None
        who, oid = target
        found = self.own.get(oid) or self.units.get(oid) if who == self.view.me else self.others.get((who, oid))
        return '%s #%d' % (found['type'], oid) if found else '#%d' % oid

    def task(self, u):
        """What the unit does, without the building it gathers at."""
        job, target, goal = u['job'], self.thing(u['target']), u['goal']
        if job == 'idle':
            good = worked_by(u, self.view.goods)
            return 'on %s' % good['type'] if good else 'builders ready' if ready(u) else 'standing'
        if job == 'inside':
            return 'inside %s' % target if target else 'inside'
        if job == 'move':
            if u['at'] is not None:
                return 'moving into %s' % target
            return 'moving to (%d, %d)' % goal if goal else 'moving'
        if job == 'attack':
            if target:
                return 'attacking %s' % target
            return 'attacking toward (%d, %d)' % goal if goal else 'attacking'
        if job in ('build', 'repair'):
            return '%s %s' % (SAYS[job], target or 'a site')
        if job == 'guard':
            return 'guarding %s' % target if target else 'guarding'
        if job == 'gather':
            word = 'gathering %s' % u['gathers'] if u['gathers'] else 'gathering'
            return '%s at %s' % (word, target) if u['at'] is not None else word
        return SAYS[job]

    def nearest_free(self, unit):
        """'Farm #2011 in Washington': your building with room for one more Citizen, those of the city whose circle
        the unit is in first (else of the nearest city), then by distance. 'no free work' when there is none."""
        at = unit['x'], unit['y']
        inside = [c for c in self.view.cities if _far(at, (c['tx'], c['ty'])) <= c['radius']]
        home = inside[0]['index'] if inside else self.near(unit)
        free = [b for b in self.view.buildings
                if b['type_index'] in GATHER_KINDS and b['type_index'] != UNIVERSITY and b['built'] is not False and
                self.workers.get(b['id'], 0) < (b.get('room') or 0)]
        if not free:
            return 'no free work'
        best = min(free, key=lambda b: (b['city'] != home, math.dist(at, (b['x'], b['y']))))
        city = self.city_name(best['city'])
        return 'nearest free work: %s #%d%s' % (best['type'], best['id'], ' in %s' % city if city else '')

    def room(self, city, word):
        return sum(b.get('room') or 0 for b in self.view.buildings
                   if GATHER_KINDS.get(b['type_index'], ('',))[0] == word and b['built'] is not False and
                   (b['city'] if b['city'] in self.cities else None) == city)


def is_citizen(u):
    return u.get('type_index') in CITIZEN or u.get('type') in CITIZEN.values()


def ready(u):
    """Whether it is a builder (the rule `builders`, by its group) with nothing to build now: not an idle Citizen to
    find work for."""
    return u['job'] == 'idle' and (u.get('group') or '').startswith(BUILDERS)


def idle_class(u, goods):
    """Which of IDLE an idle unit is told under. None for one that is not idle: a builder with nothing to build and a
    Merchant set up on a rare resource have no order either."""
    if u['job'] != 'idle' or ready(u) or worked_by(u, goods):
        return None
    if is_citizen(u):
        return 'Citizens'
    if is_merchant(u):
        return 'Merchants'
    if u['type'] in SCOUTS:
        return 'Scouts'
    if u.get('cat') == AIR:
        return 'aircraft'
    if u.get('cat') in SHIPS:
        return 'ships'
    return 'military' if u['military'] else 'others'


def _section(u, idle):
    """'idle' (idle: its idle_class), 'army', 'work' (a Citizen, and anyone who gathers) or 'others'."""
    if idle:
        return 'idle'
    if u['military']:
        return 'army'
    return 'work' if u['job'] == 'gather' or is_citizen(u) else 'others'


def _work_key(m, u):
    """(where in its city's line, what is one entry)."""
    job = u['job']
    if job == 'gather':
        kind = m.own[u['at']]['type_index'] if u['at'] is not None else None
        if kind in GATHER_KINDS:
            word = GATHER_KINDS[kind][0]
            return (0, next(k for k, (w, _r) in GATHER_KINDS.items() if w == word)), word
        return (1, 0), None
    if job in ('build', 'repair'):
        return (2 if job == 'build' else 3, u['target'] or (0, 0)), m.task(u)
    return (4, 0), m.task(u)


def groups(view):
    """The units as the roster groups them: {section (work, idle, army, others), city (its name or None), job, type,
    at, ids, hurt, word (a gathering building's, else None), idle (its idle_class), text (without the ids)}, in the
    order of the lines."""
    m = _Map(view)
    found = {}                  # (section, sort key, what one group is) -> group
    order = {c['index']: n for n, c in enumerate(view.cities)}
    for u in view.units:
        idle = idle_class(u, view.goods)
        section = _section(u, idle)
        if section == 'work':
            city = m.city_of(u)
            sort, what = _work_key(m, u)
            key = (section, order.get(city, len(order)), sort, what)
        elif section == 'idle':
            city = m.near(u)
            key = (section, idle, u['type'], city) if idle in IDLE_GROUPED else (section, u['id'])
        else:
            city = None if u['job'] == 'inside' else m.near(u)
            kind = (u['type'], city, m.task(u) if u['job'] not in ('move', 'attack') or u['target'] else u['job'])
            key = next((k for k, g in found.items() if k[0] == section and k[1] == kind and
                        (g['goal'] is None) == (u['goal'] is None) and
                        (u['goal'] is None or _far(g['goal'], u['goal']) <= NEAR_GOAL)), None)
            key = key or (section, kind, u['id'])
        g = found.get(key)
        if g is None:
            g = found[key] = {'section': section, 'city': m.city_name(city), 'city_index': city,
                              'job': 'other' if u['job'] == 'idle' and worked_by(u, view.goods) else u['job'],
                              'idle': idle, 'type': u['type'], 'at': u['at'], 'ids': [], 'hurt': 0,
                              'goal': u['goal'], 'first': u, 'word': None}
        g['ids'].append(u['id'])
        g['hurt'] += bool(u.get('hurt'))
    out = [found[k] for k in sorted(found, key=lambda k: k[1:3] if k[0] == 'work' else ())]
    types = {}
    for g in out:
        types.setdefault(g['idle'], set()).add(g['type'])
    for g in out:
        _describe_group(m, g, g['idle'] == 'others' or len(types[g['idle']]) > 1)
    return out


def _describe_group(m, g, named):
    """named: whether an idle unit's type is said, which the head of its line does not tell."""
    u, n = g.pop('first'), len(g['ids'])
    city = g.pop('city_index')
    if g['section'] == 'work' and u['job'] == 'inside':
        g['text'] = '%d %s' % (n, m.task(u))
    elif g['section'] == 'work':
        kind = m.own[u['at']]['type_index'] if u['job'] == 'gather' and u['at'] is not None else None
        if kind in GATHER_KINDS:
            g['word'] = GATHER_KINDS[kind][0]
            g['text'] = '%s %d of %d' % (g['word'], n, m.room(city if city in m.cities else None, g['word']))
        else:
            g['text'] = 'gathering' if u['job'] == 'gather' else m.task(u)
    elif g['section'] == 'idle' and g['idle'] not in IDLE_GROUPED:
        where = '#%d at (%d, %d)' % (u['id'], u['x'], u['y'])
        if g['idle'] == 'Citizens':
            g['text'] = '%s, %s' % (where, m.nearest_free(u))
        else:
            g['text'] = '%s %s' % (u['type'], where) if named else where
    else:
        text = '%d %s' % (n, plural(u['type'], n))
        if g['city']:
            text += ' near %s' % g['city']
        if g['hurt']:
            text += ', %d hurt' % g['hurt']
        if g['section'] != 'idle':
            text += (' ' if u['job'] == 'inside' else ', ') + m.task(u)
        g['text'] = text


def city_map(view):
    """The view's buildings, cities and enemies by id, for who belongs to which city and what a city holds."""
    return _Map(view)


# -- the lines ------------------------------------------------------------------------------------------------------------
def _ids(ids, most):
    shown = ids if most is None else ids[:most]
    return ' '.join('#%d' % i if n == 0 else str(i) for n, i in enumerate(shown)) + (' ...' if len(shown) < len(ids)
                                                                                    else '')


def _entry(g, ids, most):
    """The group's text in a line. ids False: only idle units keep theirs, the rest are counted."""
    if g['section'] == 'idle' and g['idle'] not in IDLE_GROUPED:
        return g['text']
    if ids or g['job'] == 'idle':
        return '%s (%s)' % (g['text'], _ids(g['ids'], most))
    counted = g['word'] or g['section'] != 'work' or g['job'] == 'inside'
    return g['text'] if counted else '%s (%d)' % (g['text'], len(g['ids']))


def _idle_parts(view, found, most=None):
    """The idle lines of parts(), one for each class of IDLE that has any."""
    out = []
    for name in IDLE:
        mine = [g for g in found if g['idle'] == name]
        if not mine:
            continue
        texts = [_entry(g, True, most) for g in mine]
        if name == 'Merchants':
            merchants = [u for u in view.units if is_merchant(u)]
            free = ['%s (%d, %d)' % (g['type'], g['x'], g['y']) for g in view.goods if not served(g, merchants)]
            texts[-1] += '; free: ' + ', '.join(free) if free else ''
        out.append(('idle %s %d: ' % (name, sum(len(g['ids']) for g in mine)), [(text, True) for text in texts]))
    return out


def parts(view, ids=True, most=None):
    """The roster's lines still in pieces: [(head, [(text, idle)])], a line being head + its texts joined by ' | '.
    most: how many ids a group shows. idle: the piece is about units that do nothing."""
    out = []
    found = groups(view)
    citizens = [u for u in view.units if is_citizen(u) and not u['military']]
    if citizens:
        jobs = ['ready' if ready(u) else u['job'] for u in citizens]
        counts = ', '.join('%d %s' % (n, says) for job, says in [*SAYS.items(), ('ready', 'ready to build')]
                           for n in [jobs.count(job)] if n)
        out.append(('', [('Citizens %d: %s' % (len(citizens), counts), False)]))
    work = {}
    for g in found:
        if g['section'] == 'work':
            work.setdefault(g['city'], []).append((_entry(g, ids, most), False))
    out += [('%s: ' % (city or 'no city'), entries) for city, entries in work.items()]
    out += _idle_parts(view, found, most)
    army = sum(bool(u['military']) for u in view.units)
    others = sum(len(g['ids']) for g in found if g['section'] == 'others')
    for section, n in (('army', army), ('others', others)):
        if n:
            entries = [(_entry(g, ids, most), False) for g in found if g['section'] == section]
            out.append(('%s %d: ' % (section, n), entries or [('all idle', False)]))
    return out


def job_word(job):
    """A job as the roster shows it, a resource or a gathering building's word, lower case. ValueError for none."""
    word = str(job).strip().lower()
    known = list(JOBS) + [r for _, r in GATHER_KINDS.values()] + [w.lower() for w, _ in GATHER_KINDS.values()]
    if word not in known:
        raise ValueError('no job %r: %s' % (job, ', '.join(dict.fromkeys(known))))
    return word


def does(u, word, own):
    """Whether the unit is at that job_word. own: {id: building} of your buildings."""
    building = own.get(u['at'])
    kind = GATHER_KINDS.get(building['type_index']) if building else None
    return word in (u['job'], u['gathers'] or '') or bool(kind) and word == kind[0].lower()


def _written(line_parts):
    return [head + ' | '.join(text for text, _idle in pieces) for head, pieces in line_parts]


def lines(view, ids=True, city=None, job=None, id=None, most=None):
    """The roster's lines: the groups; with a city, a job or a unit's id a line for each unit, with the job idle alone
    the idle lines of the groups. job: a job, a resource or a gathering building's word (wood, mine). ids False: idle
    units keep their ids, the rest are counted. most: the lines for single units, the rest of them counted. ValueError
    for a city, a job or an id there is none of."""
    if city is None and job is None and id is None:
        return _written(parts(view, ids))
    if city is None and id is None and job_word(job) == 'idle':
        return _written(_idle_parts(view, groups(view))) or ['no units']
    m = _Map(view)
    units = view.units
    if id is not None:
        units = [u for u in units if u['id'] == int(id)]
        if not units:
            raise ValueError('#%d is not a unit of yours' % int(id))
    if job is not None:
        word = job_word(job)
        units = [u for u in units if (idle_class(u, view.goods) if word == 'idle' else does(u, word, m.own))]
    if city is not None:
        want = str(city).strip().lower()
        index = next((c['index'] for c in view.cities if c['name'].lower() == want), None)
        if index is None:
            raise ValueError('no city of yours is named %r' % city)
        units = [u for u in units if m.city_of(u) == index]
    out = []
    for u in units[:most]:
        near = m.city_name(m.city_of(u))
        text = '#%d %s at (%d, %d)' % (u['id'], u['type'], u['x'], u['y'])
        text += '%s: %s' % (' near %s' % near if near else '', m.task(u))
        if idle_class(u, view.goods) == 'Citizens':
            text += ', %s' % m.nearest_free(u)
        if u.get('since') is not None:
            text += ', for %d s' % (view.t - u['since'])
        out.append(text + (', hurt' if u.get('hurt') else ''))
    if len(units) > len(out):
        out.append('... %d more units (max raises the limit)' % (len(units) - len(out)))
    return out or ['no units']
