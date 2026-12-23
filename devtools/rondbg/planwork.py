"""planwork: the pack's `work` rule: idle Citizens to free places at farms, camps and mines, and the next one built.

Pure, as planrules.py. Behaviour: docs/standing-orders.md, section 6.
"""
import math

import planpick
import planpickunits
import roster
from plan import Want
from planrule import RETRY_S, amounts, dead, free, ignored, nothing, refusal, said, short_of, spend, worked
from planwatch import NEAR as ENEMY_NEAR      # tiles: as close as counts for a city

# the gathering buildings `work` fills and builds: type -> (the resource, the name the order takes)
GATHERERS = {0x1A1: ('food', 'Farm'), 0x1A2: ('timber', "Woodcutter's Camp"), 0x1A3: ('metal', 'Mine')}
CAPPED = {0x1A1: 'farms', 0x1A2: 'camps'}   # the settings that limit them in a city; a mountain takes one Mine
SITE_S = 30.0           # game seconds a building sent for may take to show
SITE_NEAR = 4           # tiles: a building this near the tile sent is the one
BLOCKED_S = 60.0        # game seconds a tile found blocked is passed over
UNSHOWN = 2             # sent for and never seen this often in a row: the game ignores the type


# -- work -----------------------------------------------------------------------------------------------------------------
def _work_replies(view, memo):
    """Work the answers to the last sends into memo: memo['refused'] (what is passed over -> until when: a building,
    a tile, a type), memo['resting'] (Citizen -> until when), memo['refusing'] (what was refused and no gather or
    build has gone well since) and the buildings sent for. memo['sites'] holds (type, city) -> (game time, tile) of those the game took and does not show yet; one that
    never shows was ignored."""
    sites, aimed = memo.setdefault('sites', {}), memo.setdefault('aimed', {})
    refused, refusing = memo.setdefault('refused', {}), memo.setdefault('refusing', set())
    resting = memo.setdefault('resting', {})
    have = lambda name: any(b['type'] == name for b in view.buildings)      # noqa: E731
    for want, kind in memo.get('replies', ()):
        args = want.args
        if args.get('verb') not in ('gather', 'build'):
            continue
        name = args.get('type')
        tile = None if args.get('x') is None else (args['x'], args['y'])
        city, at = aimed.pop(tile, (None, view.t))
        what = name or 'to %s' % args['verb']
        if kind == 'ok':
            refusing.clear()                # work goes on
            if name:
                worked(memo, name)
                if city is not None:
                    sites[name, city] = view.t, tile
        elif kind != 'held':
            refusing.add(what)
            until = at + RETRY_S
            resting.update((i, until) for i in args.get('ids') or ())
            for key in (args.get('target'), name):
                if key is not None:
                    refused[key] = until
            if tile:
                refused[tile] = at + BLOCKED_S if kind == 'blocked' else until
            if kind == 'nothing' and name:
                nothing(memo, name, have(name), at)
    unshown = memo.setdefault('unshown', {})
    for (name, city), (at, tile) in list(sites.items()):
        if any(b['type'] == name and max(abs(b['x'] - tile[0]), abs(b['y'] - tile[1])) <= SITE_NEAR
               for b in view.buildings):
            unshown.pop(name, None)
        elif view.t - at < SITE_S:
            continue
        else:
            unshown[name] = unshown.get(name, 0) + 1       # its Citizen may have died on the way: once is not proof
            if unshown[name] >= UNSHOWN:
                ignored(memo, name, have(name))
        del sites[name, city]


def _offered(ask, name):
    """Whether the Citizens' build menu lets you put one up now, money apart."""
    index = ask.resolve(name, 'build')
    return any((m['type'] == index or m['name'].lower() == name.lower()) and m['why'] != planpick.WHY['other']
               for m in ask.menu())


class _Jobs:
    """The places at your gathering buildings and who is on them, kept up to date as Citizens are sent."""

    def __init__(self, view, refused):
        """refused: what is passed over -> until when (_work_replies)."""
        self.view = view
        self.refused = {k for k, until in refused.items() if view.t < until}
        self.enemies = [(e['x'], e['y']) for e in view.enemies if e['military']]
        self.buildings = [b for b in view.buildings if b['type_index'] in GATHERERS]
        self.on = {}
        for u in view.units:
            if u['job'] == 'gather' and u['at'] is not None:
                self.on[u['at']] = self.on.get(u['at'], 0) + 1
        self.workers = {r: sum(self.on.get(b['id'], 0) for b in self.buildings if GATHERERS[b['type_index']][0] == r)
                        for r, _name in GATHERERS.values()}

    def wanted(self, share):
        """The gathering types, the one whose resource is furthest below its share first."""
        order = list(share)
        types = [t for t, (r, _name) in GATHERERS.items() if share.get(r)]
        return sorted(types, key=lambda t: (self.workers[GATHERERS[t][0]] / share[GATHERERS[t][0]],
                                            order.index(GATHERERS[t][0])))

    def danger(self, x, y):
        """Whether an enemy soldier you can see is close to the tile."""
        return any(math.dist((x, y), e) <= ENEMY_NEAR for e in self.enemies)

    def place(self, kind, at, home):
        """The free place of this type nearest the tile, the home city's first; None."""
        found = [b for b in self.buildings if b['type_index'] == kind and b['built'] is not False and
                 b['id'] not in self.refused and self.on.get(b['id'], 0) < (b['room'] or 0) and
                 not self.danger(b['x'], b['y'])]
        return min(found, key=lambda b: (b['city'] != home, math.dist(at, (b['x'], b['y'])), b['id']), default=None)

    def take(self, b):
        self.on[b['id']] = self.on.get(b['id'], 0) + 1
        self.workers[GATHERERS[b['type_index']][0]] += 1


def _unattended(view, jobs):
    """A gathering building under construction that no unit of yours builds."""
    busy = {u['builds'][1] for u in view.units if u.get('builds') and u['builds'][0] == view.me}
    return next((b for b in jobs.buildings if b['built'] is False and b['id'] not in busy | jobs.refused and
                 not jobs.danger(b['x'], b['y'])), None)


def _next_gatherer(view, ask, cfg, memo, jobs, funds, home):
    """((type name, city index, tile, cost), '') of the next gathering building, or (None, why there is none)."""
    cities = sorted((c['index'] for c in view.cities), key=lambda i: (i != home, i))
    why = ''
    for kind in jobs.wanted(cfg['share']):
        name = GATHERERS[kind][1]
        if dead(memo, name):
            continue
        if name in jobs.refused:
            why = why or refusal(name)
            continue
        for city in cities:
            here = [b for b in jobs.buildings if b['type_index'] == kind and b['city'] == city]
            if any(b['built'] is False for b in here) or (name, city) in memo['sites']:
                continue
            if kind in CAPPED and len(here) >= cfg[CAPPED[kind]]:
                continue
            if not _offered(ask, name):
                why = why or 'the game does not offer %s now' % name
                break
            cost = ask.price(name, 'build')
            if cost is None:
                why = why or 'the price of %s cannot be read' % name
                break
            if short_of(funds, cost):
                why = why or short_of(funds, cost)
                break
            tile = ask.site(name, city, skip=tuple(k for k in jobs.refused if isinstance(k, tuple)))
            if tile and jobs.danger(*tile):
                why = why or 'an enemy is near'
            elif tile:
                return (name, city, tile, cost), ''
    if not why and not memo['sites'] and all(b['built'] is not False for b in jobs.buildings):
        why = 'no free place and no site for another'       # while one is going up, places are coming
    return None, why


def work(view, ask, cfg, memo):
    """Sends each idle Citizen to a free place at a farm, camp or mine, by share; with none free anywhere, builds
    the next one in a city's circle, one a tick. A working Citizen is left alone."""
    _work_replies(view, memo)
    jobs, funds = _Jobs(view, memo['refused']), free(view)
    city_map = roster.city_map(view)
    held = {u['id'] for u in view.units if u.get('taken') or not u['idle']}
    units = {u['id']: u for u in view.units}
    paused = {i for i in units if i not in held and view.t < memo['resting'].get(i, 0)}
    held |= paused
    wants, why, building = [], '', False
    for _ in range(len(units) - len(held)):
        ids, _words = planpickunits.pick(view, None, 1, {}, held, set(), kind='citizen')
        if not ids:
            break
        held.add(ids[0])
        u = units[ids[0]]
        at, home = (u['x'], u['y']), city_map.near(u)
        place = next(filter(None, (jobs.place(k, at, home) for k in jobs.wanted(cfg['share']))), None)
        if place:
            jobs.take(place)
            wants.append(Want({'verb': 'gather', 'ids': ids, 'target': place['id']}, {},
                              'gather at %s #%d' % (place['type'], place['id'])))
            continue
        if building:
            continue
        building = True             # one new building or joiner a tick
        site = _unattended(view, jobs)
        if site:
            wants.append(Want({'verb': 'build', 'ids': ids, 'target': site['id']}, {},
                              'a Citizen to #%d' % site['id']))
            continue
        found, why = _next_gatherer(view, ask, cfg, memo, jobs, funds, home)
        if found:
            name, city, tile, cost = found
            spend(funds, cost)
            memo.setdefault('aimed', {})[tile] = city, view.t
            wants.append(Want({'verb': 'build', 'ids': ids, 'type': name, 'x': tile[0], 'y': tile[1]}, cost, name))
    if paused and not why and memo['refusing']:
        why = refusal(min(memo['refusing']))
    return said(view, memo, wants, '', why)


def share(name, value):
    value = amounts(('food', 'timber', 'metal'))(name, value)
    if not any(value.values()):
        raise ValueError('%s needs a number above 0' % name)
    return value
