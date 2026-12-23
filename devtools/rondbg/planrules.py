"""planrules: the pack's economy rules (citizens work scholars caravans merchants trade) and the pack's list.

Pure: each reads a plan.View, asks a plan.Ask and answers a plan.Said. planrule.py holds what rules share; the Book
(plan.py) holds what they may not take or spend. Behaviour: docs/standing-orders.md, section 6.
"""
import math

import planpick
import planpickunits
import playcheck
import roster
from plan import Said, Want
from planrule import (QUEUED, RETRY_S, Rule, amounts, dead, dead_word, free, ignored, number, short_of, spend, stuck,
                      train, train_replies)

CITY_CENTERS = (0x19E, 0x19F, 0x1A0)        # Small, Large and Major City
UNIVERSITY = roster.UNIVERSITY
# the gathering buildings `work` fills and builds: type -> (the resource, the name the order takes)
GATHERERS = {0x1A1: ('food', 'Farm'), 0x1A2: ('timber', "Woodcutter's Camp"), 0x1A3: ('metal', 'Mine')}
CAPPED = {0x1A1: 'farms', 0x1A2: 'camps'}   # the settings that limit them in a city; a mountain takes one Mine
SITE_S = 30.0           # game seconds a building sent for may take to show
SITE_NEAR = 4           # tiles: a building this near the tile sent is the one
UNSHOWN = 2             # sent for and never seen this often in a row: the game ignores the type

CARAVANS = ('Caravan', 'Armed Caravan')
MERCHANTS = ('Merchant', 'Armed Merchant', 'Fur Trapper')

LOT = 100               # what one press of a Market's button sells or buys
BUY_WEALTH = 150        # wealth that must be free for one buy: the price moves and the View does not hold it
TRADE_EVERY_S = 10.0    # game seconds between trades, so the price does not crash
REFUSED_S = 30.0        # and before a refused one is tried again
TRADED = ('food', 'timber', 'metal', 'oil')


def _built(view, *types):
    """Your finished buildings of these types."""
    return [b for b in view.buildings if b['type_index'] in types and b['built'] is not False]


def _of(view, table):
    """Your units of the types in a playcheck table."""
    return [u for u in view.units if u['type_index'] in table or u['type'] in table.values()]


def _said(view, memo, wants, word, why):
    """A Said: stuck only when nothing is wanted; a type left out for the match is the whole word."""
    return Said(wants, dead_word(memo) or word, stuck(memo, view.t, '' if wants else why))


# -- citizens, scholars, caravans -----------------------------------------------------------------------------------------
def citizens(view, ask, cfg, memo):
    """Trains Citizens at the City Centers up to `to`, spread over them."""
    alive = sum(roster.is_citizen(u) for u in view.units)
    train_replies(view, memo, lambda name: alive)
    centers = sorted(_built(view, *CITY_CENTERS), key=lambda b: (b['queued'], b['id']))
    missing = cfg['to'] - alive - sum(b['queued'] for b in centers)
    wants, why, funds = [], '', free(view)
    if not centers:
        missing = cfg['to'] - alive
        why = 'no finished City Center' if missing > 0 else ''
    elif missing > 0 and view.pop >= view.pop_cap:
        why = 'population limit'
    else:
        room = min(missing, view.pop_cap - view.pop)
        for b in centers:
            if len(wants) >= room or b['queued'] >= QUEUED:
                continue
            want, no = train(view, ask, memo, funds, b['id'], ('Citizen',))
            why = why or no
            if want:
                wants.append(want)
    return _said(view, memo, wants, '%d of %d' % (alive, cfg['to']) if missing > 0 else '', why)


def scholars(view, ask, cfg, memo):
    """Fills each University up to `per`, the queued ones counted."""
    inside = {}
    for u in view.units:
        if u['type'] == 'Scholar' and u['at'] is not None:
            inside[u['at']] = inside.get(u['at'], 0) + 1
    train_replies(view, memo, lambda name: inside)
    unis = _built(view, UNIVERSITY)
    wants, why, funds = [], '' if unis else 'no finished University', free(view)
    places = {b['id']: min(cfg['per'], b['room'] or cfg['per']) for b in unis}
    held = {b['id']: inside.get(b['id'], 0) + b['queued'] for b in unis}
    room = view.pop_cap - view.pop
    lacking = [b for b in unis if held[b['id']] < places[b['id']]]
    for b in sorted(lacking, key=lambda b: (held[b['id']], b['id'])):
        if b['queued'] >= QUEUED:
            continue
        if len(wants) >= room:
            why = why or 'population limit'
            break
        want, no = train(view, ask, memo, funds, b['id'], ('Scholar',))
        why = why or no
        if want:
            wants.append(want)
    word = '%d of %d' % (sum(inside.values()), sum(places.values())) if lacking else ''
    return _said(view, memo, wants, word, why)


def caravans(view, ask, cfg, memo):
    """Keeps Caravans at the HUD's maximum. What a Market has queued counts as one: it may be."""
    out = len(_of(view, playcheck.CARAVAN))
    train_replies(view, memo, lambda name: out)
    markets = sorted(_built(view, *playcheck.MARKET), key=lambda b: (b['queued'], b['id']))
    cap = view.caravan_max
    coming = out + sum(b['queued'] for b in markets)
    wants, why, funds = [], '', free(view)
    if cap is None:
        why = 'the caravan maximum cannot be read'
    elif coming < cap and not markets:
        why = 'no finished Market'
    elif coming < cap and view.pop >= view.pop_cap:
        why = 'population limit'
    elif coming < cap and markets[0]['queued'] < QUEUED:
        want, why = train(view, ask, memo, funds, markets[0]['id'], CARAVANS)
        wants = [want] if want else []
    return _said(view, memo, wants, '%d of %d' % (out, cap) if cap and out < cap else '', why)


# -- merchants ------------------------------------------------------------------------------------------------------------
def _served(good, merchants):
    """Whether a Merchant stands on the resource or walks to it."""
    spots = [(u['x'], u['y']) for u in merchants] + [u['goal'] for u in merchants if u.get('goal')]
    return any(max(abs(x - good['x']), abs(y - good['y'])) <= playcheck.MERCHANT_NEAR for x, y in spots)


def _send_to(market, good):
    """The order that makes the Market's next Merchant claim the resource: its gather point, set on it. That the game
    then does so is not proven; without it the `merchants` rule goes."""
    return Want({'verb': 'rally', 'ids': [market], 'x': int(good['x']), 'y': int(good['y'])}, {},
                'gather point on %s' % good['type'])


def merchants(view, ask, cfg, memo):
    """One Merchant for each rare resource in your territory that you know of, one at a time."""
    mine = _of(view, playcheck.MERCHANT)
    train_replies(view, memo, lambda name: mine)
    open_goods = [g for g in view.goods if not _served(g, mine)]
    markets = sorted(_built(view, *playcheck.MARKET), key=lambda b: b['id'])
    wants, why, funds = [], '', free(view)
    wanted = open_goods and len(mine) < len(view.goods)
    if wanted and not markets:
        why = 'no finished Market'
    elif wanted and view.pop >= view.pop_cap:
        why = 'population limit'
    elif wanted:
        # one at a time: what is queued is not told apart, and a new gather point would move its aim
        if not any(b['queued'] for b in markets):
            market, good = min(((b, g) for b in markets for g in open_goods),
                               key=lambda p: (math.dist((p[0]['x'], p[0]['y']), (p[1]['x'], p[1]['y'])), p[0]['id']))
            want, why = train(view, ask, memo, funds, market['id'], MERCHANTS)
            wants = [_send_to(market['id'], good), want] if want else []
    return _said(view, memo, wants, '%d of %d' % (len(mine), len(view.goods)) if wanted else '', why)


# -- trade ----------------------------------------------------------------------------------------------------------------
def _trade_replies(view, memo):
    """memo['refused']: button -> game time of the refusal."""
    refused = memo.setdefault('refused', {})
    for want, kind in memo.get('replies', ()):
        if kind == 'ok':
            refused.pop(want.args['button'], None)
        elif kind != 'held':
            refused[want.args['button']] = view.t


def trade(view, ask, cfg, memo):
    """One lot at a time at the Market: buys what stands below `buy_below`, else sells the largest surplus over
    `sell_above`. What orders, claims and the budget speak for is not there to sell or to pay with."""
    _trade_replies(view, memo)
    refused = memo['refused']
    spare = {r: v - view.saving.get(r, 0) for r, v in free(view).items()}
    short = sorted((view.treasury.get(r, 0) - low, r) for r, low in cfg['buy_below'].items()
                   if view.treasury.get(r, 0) < low)
    surplus = sorted(((spare[r] - high, r) for r, high in cfg['sell_above'].items() if spare[r] - LOT >= high),
                     reverse=True)
    deals = [('buy ' + r, {'wealth': BUY_WEALTH}) for _, r in short if spare['wealth'] >= BUY_WEALTH]
    deals += [('sell ' + r, {r: LOT}) for _, r in surplus]
    markets = sorted(b['id'] for b in _built(view, *playcheck.MARKET))
    why = ''
    if (short or surplus) and not markets:
        deals, why = [], 'no finished Market'
    elif short and not deals:
        why = 'short of wealth'
    elif deals and all(button in refused for button, _ in deals):
        why = 'the game refuses to %s' % deals[0][0]        # it stays so through the next tries
    wants = []
    if view.t - memo.get('traded', -math.inf) >= TRADE_EVERY_S:
        for button, cost in deals:
            if view.t - refused.get(button, -math.inf) < REFUSED_S:
                continue
            memo['traded'] = view.t
            wants = [Want({'verb': 'use', 'ids': markets[:1], 'button': button}, cost, button)]
            break
    return Said(wants, stuck=stuck(memo, view.t, why))


def _trade_bounds(settings):
    for r, high in settings['sell_above'].items():
        if high < settings['buy_below'].get(r, 0):
            raise ValueError('%s: sell_above must not be below buy_below' % r)


# -- work -----------------------------------------------------------------------------------------------------------------
def _site_replies(view, memo):
    """Work the answers to the last sends into memo: what was refused (memo['refused']: building or tile -> game
    time) and what became of the buildings sent for. memo['sites'] holds (type, city) -> (game time, tile) of those
    the game took and does not show yet; one that never shows was ignored."""
    sites, aimed = memo.setdefault('sites', {}), memo.setdefault('aimed', {})
    have = lambda name: any(b['type'] == name for b in view.buildings)      # noqa: E731
    refused = memo.setdefault('refused', {})
    for want, kind in memo.get('replies', ()):
        if kind not in ('ok', 'held'):
            refused[want.args.get('target') or (want.args['x'], want.args['y'])] = view.t
        if want.args.get('verb') != 'build' or want.args.get('type') is None:
            continue
        tile = want.args['x'], want.args['y']
        city = aimed.pop(tile, None)
        if kind == 'ok' and city is not None:
            sites[want.args['type'], city] = view.t, tile
        elif kind == 'nothing':
            ignored(memo, want.args['type'], have(want.args['type']))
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
        """refused: buildings and tiles the game refused lately (_site_replies)."""
        self.view = view
        self.refused = {k for k, at in refused.items() if view.t - at < RETRY_S}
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

    def place(self, kind, at, home):
        """The free place of this type nearest the tile, the home city's first; None."""
        found = [b for b in self.buildings if b['type_index'] == kind and b['built'] is not False and
                 b['id'] not in self.refused and self.on.get(b['id'], 0) < (b['room'] or 0)]
        return min(found, key=lambda b: (b['city'] != home, math.dist(at, (b['x'], b['y'])), b['id']), default=None)

    def take(self, b):
        self.on[b['id']] = self.on.get(b['id'], 0) + 1
        self.workers[GATHERERS[b['type_index']][0]] += 1


def _unattended(view, jobs):
    """A gathering building under construction that no unit of yours builds."""
    busy = {u['builds'][1] for u in view.units if u.get('builds') and u['builds'][0] == view.me}
    return next((b for b in jobs.buildings if b['built'] is False and b['id'] not in busy | jobs.refused), None)


def _next_gatherer(view, ask, cfg, memo, jobs, funds, home):
    """((type name, city index, tile, cost), '') of the next gathering building, or (None, why there is none)."""
    cities = sorted((c['index'] for c in view.cities), key=lambda i: (i != home, i))
    why = ''
    for kind in jobs.wanted(cfg['share']):
        name = GATHERERS[kind][1]
        if dead(memo, name):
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
            if tile:
                return (name, city, tile, cost), ''
    return None, why or 'no free place and no site for another'


def work(view, ask, cfg, memo):
    """Sends each idle Citizen to a free place at a farm, camp or mine, by share; with none free anywhere, builds
    the next one in a city's circle, one a tick. A working Citizen is left alone."""
    _site_replies(view, memo)
    jobs, funds = _Jobs(view, memo['refused']), free(view)
    city_map = roster.city_map(view)
    held = {u['id'] for u in view.units if u.get('taken') or not u['idle']}
    units = {u['id']: u for u in view.units}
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
            memo.setdefault('aimed', {})[tile] = city
            wants.append(Want({'verb': 'build', 'ids': ids, 'type': name, 'x': tile[0], 'y': tile[1]}, cost, name))
    return _said(view, memo, wants, '', why)


RULES = {
    'citizens': Rule(citizens, {'to': 30}, kinds={'to': number}),
    'work': Rule(work, {'share': {'food': 3, 'timber': 3, 'metal': 2}, 'farms': 5, 'camps': 2},
                 kinds={'share': amounts(('food', 'timber', 'metal')), 'farms': number, 'camps': number}),
    'scholars': Rule(scholars, {'per': 7}, kinds={'per': number}),
    'caravans': Rule(caravans),
    'merchants': Rule(merchants),
    'trade': Rule(trade, {'sell_above': None, 'buy_below': None}, required=('sell_above', 'buy_below'),
                  kinds={'sell_above': amounts(TRADED), 'buy_below': amounts(TRADED)}, whole=_trade_bounds),
}


def all_rules():
    """Every rule of the pack: name -> Rule."""
    import planrules_army     # here: the other files of the pack may take what they share from this one
    import planrules_build
    import planrules_tech
    return {**RULES, **planrules_build.RULES, **planrules_tech.RULES, **planrules_army.RULES}


def check(name, settings):
    """The rule's settings with the defaults filled in; ValueError for a rule or setting there is none of."""
    rules = all_rules()
    if name not in rules:
        raise ValueError('there is no such rule')
    return rules[name].check(settings)
