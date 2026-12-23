"""planwork: the pack's `work` rule: idle Citizens to free places at farms, camps and mines, and the next one built.

Pure, as planrules.py. Behaviour: docs/standing-orders.md, section 6.
"""
import math

import planpause
import planpick
import planpickunits
import roster
from plan import Want
from planrule import (RETRY_S, Wait, absent, amounts, dead, free, nothing, offered, refusal, said, short_of, shown, spend,
                      worked, worked_on, worse)
from planwatch import NEAR as ENEMY_NEAR      # tiles: as close as counts for a city

# the gathering buildings `work` fills and builds: type -> (the resource, the name the order takes)
GATHERERS = {0x1A1: ('food', 'Farm'), 0x1A2: ('timber', "Woodcutter's Camp"), 0x1A3: ('metal', 'Mine')}
KIND_OF = {r: kind for kind, (r, _name) in GATHERERS.items()}
CAPPED = {0x1A1: 'farms', 0x1A2: 'camps'}   # the settings that limit them in a city; a mountain takes one Mine
BLOCKED_S = 60.0        # game seconds a tile found blocked is passed over


# -- work -----------------------------------------------------------------------------------------------------------------
def _work_replies(view, memo):
    """Work the answers to the last sends into memo: memo['refused'] (what is passed over -> until when: a building,
    a tile, a type), memo['resting'] (Citizen -> until when), memo['refusing'] (what was refused and no gather or
    build has gone well since) and the buildings sent for (planrule.shown)."""
    sites, aimed = memo.setdefault('sites', {}), memo.setdefault('aimed', {})
    refused, refusing = memo.setdefault('refused', {}), memo.setdefault('refusing', {})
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
            refusing[what] = True
            until = at + RETRY_S
            resting.update((i, until) for i in args.get('ids') or ())
            for key in (args.get('target'), name):
                if key is not None:
                    refused[key] = until
            if tile:
                refused[tile] = at + BLOCKED_S if kind == 'blocked' else until
            if kind == 'nothing' and name:
                nothing(memo, name, have(name), at)
    shown(view, memo)


def sent_for(memo):
    """{(type name, city index)} of the gathering buildings the game took from this memo's sends and may not show yet."""
    taken = {(want.args['type'], memo['aimed'][want.args['x'], want.args['y']][0])
             for want, kind in memo.get('replies', ()) if kind == 'ok' and want.args.get('type') and
             (want.args.get('x'), want.args.get('y')) in memo.get('aimed', {})}
    return taken | set(memo.get('sites', ()))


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

    def wanted(self, share, sought=()):
        """The gathering types: those of the resources `sought`, in that order, then the one whose resource is furthest
        below its share."""
        order = list(share)
        types = [t for t, (r, _name) in GATHERERS.items() if share.get(r)]
        types.sort(key=lambda t: (self.workers[GATHERERS[t][0]] / share[GATHERERS[t][0]], order.index(GATHERERS[t][0])))
        first = [KIND_OF[r] for r in sought if r in KIND_OF]
        return first + [t for t in types if t not in first]

    def danger(self, x, y):
        """Whether an enemy soldier you can see is close to the tile. Not planshared.near_enemy: fields go on beside
        an enemy's Citizens and buildings."""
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


def _unattended(view, jobs, kinds=tuple(GATHERERS)):
    """A gathering building (of these types) under construction that no unit of yours builds."""
    busy = worked_on(view)
    left_out = busy | jobs.refused | view.paused_sites
    return next((b for b in jobs.buildings if b['built'] is False and b['type_index'] in kinds and
                 b['id'] not in left_out and
                 not jobs.danger(b['x'], b['y'])), None)


def cancelled_tiles(view, kind):
    """The tiles where the agent cancelled a gathering building of this type: it is not put up again there."""
    return tuple((s['x'], s['y']) for s in planpause.cancelled(view, 'work') if s['type_index'] == kind)


def _next_gatherer(view, ask, cfg, memo, jobs, funds, home):
    """((type name, city index, tile, cost), '') of the next gathering building, or (None, why there is none)."""
    cities = sorted((c['index'] for c in view.cities), key=lambda i: (i != home, i))
    why, on = '', worked_on(view)
    going = memo['sites'] or any(b['built'] is False and b['id'] in on for b in view.buildings)
    for kind in jobs.wanted(cfg['share']):
        name = GATHERERS[kind][1]
        if dead(memo, name):
            continue
        if name in jobs.refused:
            why = worse(why, refusal(name))
            continue
        for city in cities:
            here = [b for b in jobs.buildings if b['type_index'] == kind and b['city'] == city]
            if any(b['built'] is False and b['id'] not in view.paused_sites for b in here) or \
                    (name, city) in memo['sites'] or (name, city) in view.placed:
                continue
            if kind in CAPPED and len(here) >= cfg[CAPPED[kind]]:
                continue
            if not offered(ask, name):
                no = absent(view, ask, memo, 'the game does not offer %s now' % name, name)
                why = worse(why, Wait(no) if going else no)         # with a building going up, work goes on
                break
            cost = ask.price(name, 'build')
            if cost is None:
                why = worse(why, 'the price of %s cannot be read' % name)
                break
            if short_of(funds, cost):
                why = worse(why, short_of(funds, cost))
                break
            # Citizens still need places, so of a site the agent cancelled only the tile is passed over
            gone = cancelled_tiles(view, kind)
            tile = ask.site(name, city, skip=tuple(k for k in jobs.refused if isinstance(k, tuple)) + gone)
            if tile and jobs.danger(*tile):
                why = worse(why, 'an enemy is near')
            elif tile:
                return (name, city, tile, cost), ''
    # while one is going up, places are coming
    if not why and not memo['sites'] and not any(b['built'] is False and b['id'] in on for b in jobs.buildings):
        why = 'no free place and no site for another'
    return None, why


def work(view, ask, cfg, memo):
    """Sends idle Citizens to free places at farms, camps and mines, by share; none free: builds one more.
    That one goes up in a city's circle, one a tick. A working Citizen is left alone."""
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
        place = next(filter(None, (jobs.place(k, at, home) for k in jobs.wanted(cfg['share'], view.sought))),
                     None)       # a goal of the list comes before the shares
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
