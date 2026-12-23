"""planrules: the pack's economy rules (citizens scholars caravans merchants trade; `work`: planwork.py) and the pack's
list.

Pure: each reads a plan.View, asks a plan.Ask and answers a plan.Said. planrule.py holds what rules share; the Book
(plan.py) holds what they may not take or spend. Behaviour: docs/standing-orders.md, section 6.
"""
import collections
import math

import playcheck
import roster
from plan import Said, Want
from planrule import (POP_FULL, QUEUED, RETRY_S, Rule, Wait, absent, amounts, built, free, number, said, stuck, train,
                      train_replies, unmoved, worse)
from planshared import threatened
from planwork import GATHERERS, share, work

CITY_CENTERS = (0x19E, 0x19F, 0x1A0)        # Small, Large and Major City
UNIVERSITY = roster.UNIVERSITY
CARAVANS = ('Caravan', 'Armed Caravan')
MERCHANTS = ('Merchant', 'Armed Merchant', 'Fur Trapper')

STAFF = 4               # Citizens a city with places for them has at least
IDLE_MOST = 3           # Citizens idle with nothing found for them: no more are trained until there is
LOT = 100               # what one press of a Market's button sells or buys
BUY_CAP = 2             # no more buying once a lot costs over this many times what it first cost
TRADE_EVERY_S = 10.0    # game seconds between trades, so the price does not crash
TRADED = ('food', 'timber', 'metal', 'oil')


def _of(view, table):
    """Your units of the types in a playcheck table."""
    return [u for u in view.units if u['type_index'] in table or u['type'] in table.values()]


# -- citizens, scholars, caravans -----------------------------------------------------------------------------------------
def citizens(view, ask, cfg, memo):
    """Trains Citizens up to `to`, builders on top; waits while 3 are idle.
    A city that has lost its Citizens gets new ones first, over `to` as well."""
    idle = sum(roster.is_citizen(u) and u['idle'] and not u.get('taken') and not u.get('inside') and
               u['id'] not in view.builders for u in view.units)
    alive = sum(roster.is_citizen(u) for u in view.units)
    train_replies(view, memo, lambda name: alive)
    empty = _deserted(view)
    centers = sorted(built(view, *CITY_CENTERS), key=lambda b: (-empty.get(b['city'], 0) + b['queued'], b['queued'], b['id']))
    calm = [b for b in centers if not threatened(view, b['x'], b['y'])]
    centers = calm or centers                   # one just trained beside an enemy is a Citizen lost
    to = cfg['to'] + view.crew_per * len(view.cities)
    queued = sum(b['queued'] for b in built(view, *CITY_CENTERS))
    missing = max(to - alive, sum(empty.values())) - queued
    wants, why, funds = [], '', free(view)
    if not centers:
        missing = to - alive
        why = 'no finished City Center' if missing > 0 else ''
        why = absent(view, ask, memo, why, *CITY_CENTERS, research=False) if why else why
    elif missing > 0 and view.pop >= view.pop_cap:
        why = POP_FULL
    elif idle >= IDLE_MOST:
        why = Wait('idle Citizens need places first')
    else:
        room = min(missing, view.pop_cap - view.pop)
        for b in centers:
            if len(wants) >= room or b['queued'] >= QUEUED:
                continue
            want, no = train(view, ask, memo, funds, b['id'], ('Citizen',))
            why = worse(why, no)
            if want:
                wants.append(want)
    word = '%d of %d' % (alive, max(to, alive + missing)) if missing > 0 else ''
    return said(view, memo, wants, word, why)


def _deserted(view):
    """{city index: how many Citizens it lacks} of the cities with free places to gather at, or damage, and fewer than
    STAFF Citizens near: what an attack leaves behind."""
    city_map, there, places = roster.city_map(view), collections.Counter(), collections.Counter()
    for u in view.units:
        if roster.is_citizen(u):
            there[city_map.near(u)] += 1
    for b in view.buildings:
        if b['built'] is False:
            continue
        if b['type_index'] in GATHERERS:
            places[b['city']] += b['room'] or 0
        places[b['city']] += bool(b.get('hurt'))
    return {c['index']: lacks for c in view.cities if not threatened(view, c['tx'], c['ty'])
            for lacks in [min(places[c['index']], STAFF) - there[c['index']]] if lacks > 0}


def scholars(view, ask, cfg, memo):
    """Fills each University up to `per`."""
    inside = {}
    for u in view.units:
        if u['type'] == 'Scholar' and u['at'] is not None:
            inside[u['at']] = inside.get(u['at'], 0) + 1
    train_replies(view, memo, lambda name: inside)
    unis = built(view, UNIVERSITY)
    wants, why, funds = [], '' if unis else 'no finished University', free(view)
    if why:
        why = absent(view, ask, memo, why, 'University')
    places = {b['id']: min(cfg['per'], b['room'] or cfg['per']) for b in unis}
    held = {b['id']: inside.get(b['id'], 0) + b['queued'] for b in unis}
    room = view.pop_cap - view.pop
    lacking = [b for b in unis if held[b['id']] < places[b['id']]]
    for b in sorted(lacking, key=lambda b: (held[b['id']], b['id'])):
        if b['queued'] >= QUEUED:
            continue
        if len(wants) >= room:
            why = worse(why, POP_FULL)
            break
        want, no = train(view, ask, memo, funds, b['id'], ('Scholar',))
        why = worse(why, no)
        if want:
            wants.append(want)
    word = '%d of %d' % (sum(inside.values()), sum(places.values())) if lacking else ''
    return said(view, memo, wants, word, why)


def caravans(view, ask, cfg, memo):
    """Keeps Caravans at the HUD's maximum.
    What a Market has queued counts as one: it may be."""
    out = len(_of(view, playcheck.CARAVAN))
    train_replies(view, memo, lambda name: out)
    markets = sorted(built(view, *playcheck.MARKET), key=lambda b: (b['queued'], b['id']))
    cap = view.caravan_max
    filled = out + sum(b['queued'] for b in markets)
    wants, why, funds = [], '', free(view)
    stalled = unmoved(memo, view.t, (tuple(sorted(b['queued'] for b in markets)), out))
    if cap is None:
        why = 'the caravan maximum cannot be read'
    elif out < cap <= filled:
        why = 'the Market queue is busy' if stalled else ''
    elif filled < cap and not markets:
        why = absent(view, ask, memo, 'no finished Market', 'Market')
    elif filled < cap and view.pop >= view.pop_cap:
        why = POP_FULL
    elif filled < cap and markets[0]['queued'] >= QUEUED:
        why = 'the Market queue is full' if stalled else ''
    elif filled < cap:
        want, why = train(view, ask, memo, funds, markets[0]['id'], CARAVANS)
        wants = [want] if want else []
    return said(view, memo, wants, '%d of %d' % (out, cap) if cap and out < cap else '', why)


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
    """One Merchant for each rare resource you know of in your territory."""
    mine = _of(view, playcheck.MERCHANT)
    train_replies(view, memo, lambda name: mine)
    open_goods = [g for g in view.goods if not _served(g, mine)]
    markets = sorted(built(view, *playcheck.MARKET), key=lambda b: b['id'])
    wants, why, funds = [], '', free(view)
    wanted = open_goods and len(mine) < len(view.goods)
    stalled = unmoved(memo, view.t, (tuple(b['queued'] for b in markets), len(mine)))
    if wanted and not markets:
        why = absent(view, ask, memo, 'no finished Market', 'Market')
    elif wanted and view.pop >= view.pop_cap:
        why = POP_FULL
    elif wanted:
        # a new gather point would move the aim of what a Market has queued, and any of that may be a Merchant
        empty = [b for b in markets if not b['queued']]
        aims = memo.setdefault('aims', {})          # Market -> the resource its queued Merchant was aimed at
        taken = {aims.get(b['id']) for b in markets if b['queued']}
        goods = [g for g in open_goods if (g['x'], g['y']) not in taken]
        if not empty or len(mine) + sum(b['queued'] for b in markets) >= len(view.goods):
            why = 'the Market queue is busy' if stalled else ''
        elif goods:
            market, good = min(((b, g) for b in empty for g in goods),
                               key=lambda p: (math.dist((p[0]['x'], p[0]['y']), (p[1]['x'], p[1]['y'])), p[0]['id']))
            want, why = train(view, ask, memo, funds, market['id'], MERCHANTS)
            if want:
                aims[market['id']] = good['x'], good['y']
                wants = [_send_to(market['id'], good), want]
    return said(view, memo, wants, '%d of %d' % (len(mine), len(view.goods)) if wanted else '', why)


# -- trade ----------------------------------------------------------------------------------------------------------------
def trade_replies(view, memo):
    """memo['refused']: button -> game time of the refusal."""
    refused = memo.setdefault('refused', {})
    for want, kind in memo.get('replies', ()):
        if kind == 'ok':
            refused.pop(want.args['button'], None)
        elif kind != 'held':
            refused[want.args['button']] = view.t


def buying(ask_price, funds, first):
    """(cost, '') of one lot bought, or (None, why not). ask_price: what Ask.market says of the button; first: what
    the lot cost when first looked at."""
    price = ask_price['price']
    if price is None:
        return None, 'the price of buying %s cannot be read'
    if price > BUY_CAP * first:
        return None, 'buying %s costs over twice its first price'
    if price > funds['wealth']:
        return None, Wait('short of wealth')
    if not ask_price['ok']:
        return None, 'the Market does not buy %s now'
    return {'wealth': price}, ''


def buys(prices, short, spare, trades):
    """([(button, cost)], why not the rest) of one lot of each of `short` that `spare` pays for. prices: Ask.market's;
    trades: View.trades, which keeps what each lot cost when first looked at."""
    deals, whys, firsts = [], [], trades.setdefault('first', {})
    for r in short:
        found = prices.get('buy ' + r)
        if not found:
            whys.append('the Market does not buy %s now' % r)
            continue
        if found['price'] is not None:
            firsts.setdefault(r, found['price'])
        cost, why = buying(found, spare, firsts.get(r))
        if cost:
            deals.append(('buy ' + r, cost))
        else:
            whys.append(why % r if '%s' in why else why)
    return deals, whys


def sells(prices, surplus):
    """The same of one lot of each of `surplus` sold."""
    deals, whys = [], []
    for r in surplus:
        if prices.get('sell ' + r, {}).get('ok'):
            deals.append(('sell ' + r, {r: LOT}))
        else:
            whys.append('the Market does not sell %s now' % r)
    return deals, whys


def one_lot(view, memo, trades, market, deals):
    """[Want] for the first of the deals the game did not refuse lately; [] while the last lot, whoever traded it, is
    less than TRADE_EVERY_S old."""
    if view.t - trades.get('traded', -math.inf) < TRADE_EVERY_S:
        return []
    for button, cost in deals:
        if view.t - memo['refused'].get(button, -math.inf) < RETRY_S:    # well before it reads as stuck
            continue
        trades['traded'] = view.t
        return [Want({'verb': 'use', 'ids': [market], 'button': button}, cost, button)]
    return []


def trade(view, ask, cfg, memo):
    """{resource: amount} each: at the Market buys what is below `buy_below`, else sells what is over `sell_above`.
    One lot at a time, the largest surplus first. What orders, claims and the budget speak for is not there to sell or
    to pay with, nor is what a goal of the list seeks there to sell."""
    trade_replies(view, memo)
    trades = memo.setdefault('trades', view.trades)
    spare = {r: v - view.saving.get(r, 0) for r, v in free(view).items()}
    short = sorted((view.treasury.get(r, 0) - low, r) for r, low in cfg['buy_below'].items()
                   if view.treasury.get(r, 0) < low)
    surplus = sorted(((spare[r] - high, r) for r, high in cfg['sell_above'].items()
                      if spare[r] - LOT >= high and r not in view.sought), reverse=True)
    markets = sorted(b['id'] for b in built(view, *playcheck.MARKET))
    deals, whys = [], []
    if (short or surplus) and not markets:
        whys = [absent(view, ask, memo, 'no finished Market', 'Market')]
    elif short or surplus:
        prices = ask.market(markets[0])
        shut = '' if prices else ask.trading()
        bought, no_buy = buys(prices, [r for _, r in short], spare, trades)
        sold, no_sale = sells(prices, [r for _, r in surplus])
        deals, whys = bought + sold, [Wait(shut)] if shut else no_buy + no_sale
    why = ''
    for one in () if deals else whys:
        why = worse(why, one)
    if deals and all(button in memo['refused'] for button, _ in deals):
        why = 'the game refuses to %s' % deals[0][0]        # it stays so through the next tries
    wants = one_lot(view, memo, trades, markets[0], deals) if deals else []
    if isinstance(why, Wait):
        return said(view, memo, wants, '', why)
    return Said(wants, stuck=stuck(memo, view.t, why))


def _trade_bounds(settings):
    for r, high in settings['sell_above'].items():
        if high < settings['buy_below'].get(r, 0):
            raise ValueError('%s: sell_above must not be below buy_below' % r)


RULES = {
    'citizens': Rule(citizens, {'to': 30}, kinds={'to': number}),
    'work': Rule(work, {'share': {'food': 3, 'timber': 3, 'metal': 2}, 'farms': 5, 'camps': 2},
                 saves=True, kinds={'share': share, 'farms': number, 'camps': number}),
    'scholars': Rule(scholars, {'per': 7}, kinds={'per': number}),
    'caravans': Rule(caravans),
    'merchants': Rule(merchants),
    'trade': Rule(trade, {'sell_above': None, 'buy_below': None}, required=('sell_above', 'buy_below'),
                  kinds={'sell_above': amounts(TRADED), 'buy_below': amounts(TRADED)}, whole=_trade_bounds),
}


def all_rules():
    """Every rule of the pack: name -> Rule."""
    import plancrews     # here: the other files of the pack may take what they share from this one
    import planrules_army
    import planrules_build
    import planrules_city
    import planrules_fight
    import planrules_recover
    import planrules_tech
    return {**RULES, **plancrews.RULES, **planrules_build.RULES, **planrules_recover.RULES, **planrules_city.RULES,
            **planrules_tech.RULES, **planrules_army.RULES, **planrules_fight.RULES}


def check(name, settings):
    """The rule's settings with the defaults filled in; ValueError for a rule or setting there is none of."""
    rules = all_rules()
    if name not in rules:
        raise ValueError('there is no such rule')
    return rules[name].check(settings)
