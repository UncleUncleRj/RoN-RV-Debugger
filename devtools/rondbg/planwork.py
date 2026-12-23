"""planwork: the pack's `work` rule: every idle Citizen to a free place at a farm, camp or mine, those left over to the
sites of the next ones, as many as they need, and whoever is left then to help at any other site.

Pure, as planrules.py. Behaviour: docs/standing-orders.md, section 6.
"""
import math

import planpause
import planpick
import planpickunits
import roster
from cityplan import CITY_TYPE
from plan import Want
from planrule import (RETRY_S, Absent, Wait, absent, amounts, coming, dead, free, nothing, offered, refusal, said,
                      short_of, shown, spend, worked, worked_on, worse)
from planclaims import SENT_S, pay_s
from plansites import CREW, ramped
from planwatch import NEAR as ENEMY_NEAR      # tiles: as close as counts for a city

# the gathering buildings `work` fills and builds: type -> (the resource, the name the order takes)
GATHERERS = {0x1A1: ('food', 'Farm'), 0x1A2: ('timber', "Woodcutter's Camp"), 0x1A3: ('metal', 'Mine')}
KIND_OF = {r: kind for kind, (r, _name) in GATHERERS.items()}
KIND_BY = {name: kind for kind, (_r, name) in GATHERERS.items()}
CAPPED = {0x1A1: 'farms', 0x1A2: 'camps'}   # the settings that limit them in a city; a mountain takes one Mine
BLOCKED_S = 60.0        # game seconds a tile found blocked is passed over
NEW_MOST = 4            # new buildings a tick
SAVE_S = 90.0           # game seconds of income a building may cost for its price to be kept back
TILE_S = 10.0           # game seconds the tile of one that is saved for is kept in mind
HELP_AFTER_S = 4.0      # game seconds a Citizen is left to the other rules before it helps at a site
HELP_MOST = 5           # Citizens on one site with those who help: each one more adds less
IDLE_SAID = 3           # this many Citizens with nothing at all to do are for the agent to see to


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
                memo.setdefault('crews', {})[tile] = len(args.get('ids') or ())
                if city is not None:
                    sites[name, city, tile] = view.t, tile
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
    return taken | {key[:2] for key in memo.get('sites', ())}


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
        self.crew = {}                  # site -> the Citizens who build it
        for u in view.units:
            if u.get('builds') and u['builds'][0] == view.me:
                self.crew[u['builds'][1]] = self.crew.get(u['builds'][1], 0) + 1
        # who builds a farm, camp or mine gathers there next
        self.workers = {r: sum(self.on.get(b['id'], 0) + (b['built'] is False and self.crew.get(b['id'], 0))
                               for b in self.buildings if GATHERERS[b['type_index']][0] == r)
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

    def site(self, at):
        """The site nearest the tile that somebody builds and that has room for one more; None. A site of the list's is
        the order's, whose crew the agent chose."""
        found = [b for b in self.buildings if b['built'] is False and
                 0 < self.crew.get(b['id'], 0) < CREW[b['type_index']] and b['id'] not in self.refused and
                 b['id'] not in self.view.paused_sites and b['id'] not in self.view.listed_sites and
                 not self.danger(b['x'], b['y'])]
        return min(found, key=lambda b: (math.dist(at, (b['x'], b['y'])), b['id']), default=None)

    def join(self, b):
        self.crew[b['id']] = self.crew.get(b['id'], 0) + 1
        self.workers[GATHERERS[b['type_index']][0]] += 1


def _unattended(view, jobs, kinds=tuple(GATHERERS), besides=()):
    """A gathering building (of these types, not one of `besides`) under construction that no unit of yours builds."""
    busy = worked_on(view)
    left_out = busy | jobs.refused | view.paused_sites | set(besides)
    return next((b for b in jobs.buildings if b['built'] is False and b['type_index'] in kinds and
                 b['id'] not in left_out and
                 not jobs.danger(b['x'], b['y'])), None)


def cancelled_tiles(view, kind):
    """The tiles where the agent cancelled a gathering building of this type: it is not put up again there."""
    return tuple((s['x'], s['y']) for s in planpause.cancelled(view, 'work') if s['type_index'] == kind)


def _next_gatherer(view, ask, cfg, memo, jobs, funds, home, up=()):
    """((type name, city index, tile, cost), '', None) of the next gathering building, or (None, why there is none, the
    same four of each that lacks only money). up: (type name, city index, tile) of those put up this
    tick."""
    cities = sorted((c['index'] for c in view.cities), key=lambda i: (i != home, i))
    why, on, poor = '', worked_on(view), []
    going = memo['sites'] or up or any(b['built'] is False and b['id'] in on for b in view.buildings)
    sent = [(key[0], key[1], tile) for key, (_at, tile) in memo['sites'].items()] + list(up)
    for kind in jobs.wanted(cfg['share']):
        name = GATHERERS[kind][1]
        if dead(memo, name):
            continue
        if name in jobs.refused:
            why = worse(why, refusal(name))
            continue
        for city in cities:
            here = [b for b in jobs.buildings if b['type_index'] == kind and b['city'] == city]
            if (name, city) in view.placed:
                continue
            if any(key[:2] == (name, city) and view.t - since > SENT_S for key, (since, _t) in memo['sites'].items()):
                continue                    # one sent for does not show: no more until it does or is given up
            coming = sum(s[:2] == (name, city) for s in sent)
            if kind in CAPPED and len(here) + coming >= cfg[CAPPED[kind]]:
                continue
            if not offered(ask, name):
                no = absent(view, ask, memo, 'the game does not offer %s now' % name, name)
                why = worse(why, Wait(no) if going else no)         # with a building going up, work goes on
                break
            cost = ask.price(name, 'build')
            if cost is None:
                why = worse(why, 'the price of %s cannot be read' % name)
                break
            # Citizens still need places, so of a site the agent cancelled only the tile is passed over
            cost = ramped(cost, sum(n[0] == name for n in up))
            short = short_of(funds, cost)
            skip = tuple(k for k in jobs.refused if isinstance(k, tuple)) + cancelled_tiles(view, kind) + \
                tuple(s[2] for s in sent)
            at, tile = memo.setdefault('saved', {}).pop((name, city), (-math.inf, None))
            if not short or view.t - at >= TILE_S or tile in skip:
                at, tile = view.t, ask.site(name, city, skip=skip)
            if short:                       # kept in mind only while it is saved for
                memo['saved'][name, city] = at, tile
            if tile and jobs.danger(*tile):
                why = worse(why, 'an enemy is near')
            elif tile and short:
                why = worse(why, short)
                poor.append((name, city, tile, cost))
                break
            elif tile:
                return (name, city, tile, cost), '', None
    # while one is going up, places are coming
    if not why and not sent and not any(b['built'] is False and b['id'] in on for b in jobs.buildings):
        why = 'no free place and no site for another'
    return None, why, poor


def _to_build(view, ask, cfg, memo, jobs, funds, left):
    """The Citizens `left` with no place to gather at, each to a site nobody builds, else to one with room for one more,
    else to a new one while the money lasts: (wants, why no more, those to keep money back for)."""
    joins, new = {}, {}         # site id -> its new Citizens; (name, city, tile) -> (its Citizens, cost)
    # a camp or mine sent for that does not show yet: its other places are for the next Citizens
    unseen = sum(max(CREW[KIND_BY[key[0]]] - memo.get('crews', {}).get(tile, 1), 0)
                 for key, (_at, tile) in memo['sites'].items())
    for u, home in left:
        site = _unattended(view, jobs, besides=joins) or jobs.site((u['x'], u['y']))
        roomy = next((n for n in new if len(new[n][0]) < CREW[KIND_BY[n[0]]]), None)
        if site:
            jobs.join(site)
            joins.setdefault(site['id'], []).append(u['id'])
            continue
        if roomy:
            new[roomy][0].append(u['id'])
            jobs.workers[GATHERERS[KIND_BY[roomy[0]]][0]] += 1
            continue
        if unseen:
            unseen -= 1
            continue
        if len(new) >= NEW_MOST:
            break
        found, why, poor = _next_gatherer(view, ask, cfg, memo, jobs, funds, home, tuple(new))
        if not found:
            idle = len(left) - sum(map(len, joins.values())) - sum(len(ids) for ids, _cost in new.values())
            return _build_wants(joins, new), why, _to_save_for(view, funds, poor, idle)
        name, city, tile, cost = found
        spend(funds, cost)
        memo.setdefault('aimed', {})[tile] = city, view.t
        jobs.workers[GATHERERS[KIND_BY[name]][0]] += 1
        new[name, city, tile] = [u['id']], cost
    return _build_wants(joins, new), '', []


def _to_save_for(view, funds, poor, idle):
    """Those of poor that give the idle Citizens a place, the ones first that bring a place soonest."""
    soon = [(pay_s(view, funds, p[3]), p) for p in poor]
    out = []
    for _wait, p in sorted(((w / min(idle, CREW[KIND_BY[p[0]]]), p) for w, p in soon if w <= SAVE_S), key=lambda s: s[0]):
        if idle > 0:
            out.append(p)
            idle -= CREW[KIND_BY[p[0]]]
    return out


def _build_wants(joins, new):
    return [Want({'verb': 'build', 'ids': ids, 'target': site}, {},
                 '%s to #%d' % ('a Citizen' if len(ids) == 1 else '%d Citizens' % len(ids), site))
            for site, ids in joins.items()] + \
        [Want({'verb': 'build', 'ids': ids, 'type': name, 'x': tile[0], 'y': tile[1]}, cost, name)
         for (name, _city, tile), (ids, cost) in new.items()]


def _help(view, jobs, idle):
    """The wants that send the Citizens `idle` to the nearest site of yours that takes one more: any building but a
    gathering one, whose crew stays there, and a Wonder, for which the agent weighs what it can spare."""
    joins, crew = {}, dict(jobs.crew)
    left_out = view.paused_sites | jobs.refused | {w['id'] for w in view.wonders if w['who'] == view.me}
    sites = [b for b in view.buildings if b['built'] is False and b['type_index'] not in GATHERERS and
             b['id'] not in left_out and not jobs.danger(b['x'], b['y'])]
    for u in idle:
        site = min((b for b in sites if crew.get(b['id'], 0) < HELP_MOST),
                   key=lambda b: (math.dist((u['x'], u['y']), (b['x'], b['y'])), b['id']), default=None)
        if site is None:
            break
        crew[site['id']] = crew.get(site['id'], 0) + 1
        joins.setdefault(site['id'], []).append(u['id'])
    return _build_wants(joins, {})


def _no_work(view, ask, memo, why):
    """Why several Citizens stand idle: for the agent to see to, unless the next city is on its way."""
    if memo['sites'] or coming(view, CITY_TYPE) or any(ask.resolve(n, 'build') == CITY_TYPE for n in view.planned):
        return Wait(why)
    more = 'you may found one more city' if offered(ask, CITY_TYPE) else str(why)
    return Absent('idle Citizens, no place left in your cities' + (': ' + more if more else ''))


def work(view, ask, cfg, memo):
    """Sends every idle Citizen to a free place at a farm, camp or mine, by share; none free: builds more of them.
    As many at once as there are Citizens and money for, in a city's circle; a price it is short of is kept back. A
    working Citizen is left alone."""
    _work_replies(view, memo)
    for want, kind in memo.get('replies', ()):
        if kind == 'ok':                    # they may still show as idle, and must not be sent twice
            memo['resting'].update((i, view.t + SENT_S) for i in want.args.get('ids') or ())
    jobs, funds = _Jobs(view, memo['refused']), free(view)
    city_map = roster.city_map(view)
    held = {u['id'] for u in view.units if u.get('taken') or not u['idle'] or u['id'] in view.builders}
    units = {u['id']: u for u in view.units}
    waiting = memo.setdefault('waiting', {})            # Citizen -> since when no place was found for it
    paused = {i for i in units if i not in held and view.t < memo['resting'].get(i, 0)}
    held |= paused
    wants, left, why = [], [], ''
    for _ in range(len(units) - len(held)):
        ids, _words = planpickunits.pick(view, None, 1, {}, held, set(), kind='citizen')
        if not ids:
            break
        held.add(ids[0])
        u = units[ids[0]]
        at, home = (u['x'], u['y']), city_map.near(u)
        place = next(filter(None, (jobs.place(k, at, home) for k in jobs.wanted(cfg['share'], view.sought))),
                     None)       # a goal of the list comes before the shares
        if not place:
            left.append((u, home))
            continue
        jobs.take(place)
        wants.append(Want({'verb': 'gather', 'ids': ids, 'target': place['id']}, {},
                          'gather at %s #%d' % (place['type'], place['id'])))
    building, why, poor = _to_build(view, ask, cfg, memo, jobs, funds, left)
    if paused and not why and memo['refusing']:
        why = refusal(min(memo['refusing']))
    sent = {i for want in building for i in want.args['ids']}
    idle = [u for u, _home in left if u['id'] not in sent]
    for i in set(waiting) - {u['id'] for u in idle}:
        del waiting[i]
    # who gets a place within seconds stays for it
    soon = sum(CREW[KIND_BY[p[0]]] for p in poor if pay_s(view, funds, p[3]) <= HELP_AFTER_S)
    ready = [u for u in idle[soon:] if view.t - waiting.setdefault(u['id'], view.t) >= HELP_AFTER_S]
    helping = _help(view, jobs, ready)
    if len(ready) - sum(len(w.args['ids']) for w in helping) >= IDLE_SAID and not poor:
        why = _no_work(view, ask, memo, why)
    answer = said(view, memo, wants + building, '', why, saves=True)
    for name, _city, tile, cost in poor:        # kept back: the Book sends nothing it cannot pay
        answer.wants.append(Want({'verb': 'build', 'ids': [left[-1][0]['id']], 'type': name, 'x': tile[0], 'y': tile[1]},
                                 cost, name))
    answer.wants.extend(helping)
    return answer


def share(name, value):
    value = amounts(('food', 'timber', 'metal'))(name, value)
    if not any(value.values()):
        raise ValueError('%s needs a number above 0' % name)
    return value
