"""planmeans: what the goals of the plan's list (plangoals.py) do to get a resource, the Citizens apart
(planhands.py): lots at the Market, Caravans and Scholars, and the technologies that raise a yield.

Pure, as the rules, whose own parts these are: a means is means(turn, memo) and sends through its Turn. Behaviour:
docs/standing-orders.md, "Collecting for an order: the goal".
"""
from dataclasses import replace

import planpause
import planrules
import playcheck
import roster
from ordertables import RES_NAMES
from planclaims import OPEN
from planrule import Wait, built, free
from planrules_tech import buy_offers, tech_replies
from planshared import offers
from planwords import ids_of, verb_of
from planwork import GATHERERS, KIND_OF
from units import FIRST_BUILDING_ID

STAYS = 100             # what a sale leaves of a resource, after all that is kept back
HELPERS = {'food': 'Granary', 'timber': 'Lumber Mill', 'metal': 'Smelter'}      # whose technologies raise the yield
TRAINERS = {'wealth': 'caravans', 'knowledge': 'scholars'}                      # the rule whose units bring it


class Turn:
    """One tick of the goals: the match as it stands with what they have sent in it, and what is left to spend."""

    def __init__(self, rules_on, ask, view, goals, orders, saved, send, keep):
        """rules_on: name -> settings. view: plan.Book.goal_view's. goals: the plangoals.Goal's, in the order of the
        list. orders: the list. saved: the resources a rule saves up for, None while that is not known. send(mean, want)
        books and sends one order; keep(who, cost) keeps money back from the rules."""
        self.ask, self.view, self._rules, self._send, self._keep = ask, view, rules_on, send, keep
        self.goals, self._orders = goals, [o for o in orders if o.state in OPEN]
        # what is no surplus: what an order lacks or a rule saves for; all of it while that is not known
        self.scarce = set(RES_NAMES) if saved is None else saved.union(*(o.lacks for o in self._orders))
        self.needs = _needs(goals)              # what they seek: resource -> how much is still to come
        self.wanted = {r for g in goals for r in g.margins}     # and all they have sought since they began
        self.saved, self.lacked = saved or set(), {r for o in self._orders for r in o.lacks}
        self.dry = set()                        # of what they seek, what only Citizens they moved bring, or nobody
        self.gone = set()                       # units given work in this tick
        self.helped = set()                     # and the sites already there that some were sent to
        self.lot = ''                           # the Market's button pressed in it

    def settings(self, rule):
        """What the agent set the rule to while it is on: a means keeps to it."""
        return self._rules.get(rule, {})

    def claims(self, r, own):
        """{resource: amount} kept back for the orders that come after the first whose goal lacks r, for goals that
        growth may spend from, and for those that come too late without a building; own: and for all that lack it."""
        out, lacking = {}, [g.order.number for g in self.goals if g.missing.get(r)]
        first = next(i for i, o in enumerate(self._orders) if o.number == lacking[0])
        loose = {g.order.number for g in self.goals if g.last is False or g.late}
        for i, o in enumerate(self._orders):
            if o.claim and (o.number in loose or (own if o.number in lacking else i > first)):
                for q, n in o.claim.items():
                    out[q] = out.get(q, 0) + n
        return out

    def keep(self, who, cost):
        self._keep(who, cost)
        self.view = replace(self.view, spoken={r: self.view.spoken.get(r, 0) + cost.get(r, 0) for r in RES_NAMES})

    def send(self, mean, wants):
        for want in wants:
            self._send(mean, want)
            self.gone.update(i for i in ids_of(want.args) or () if i < FIRST_BUILDING_ID)
            self.helped |= {planpause.joins(want.args, self.view.me)} - {None}
        self.view = _as_sent(self.view, wants)


def _needs(goals):
    """{resource: amount the goals still lack}, in the order of the list."""
    out = {}
    for g in goals:
        for r, n in g.missing.items():
            out[r] = out.get(r, 0) + n
    return out


def _as_sent(view, wants):
    """The view with the orders at work already and paid for, so that nobody who reads it next does the same again."""
    kinds = {b['id']: b['type_index'] for b in view.buildings}
    units, queued, spoken = {}, {}, dict(view.spoken)
    for want in wants:
        args, verb = want.args, verb_of(want.args)
        for r, n in want.cost.items():
            spoken[r] = spoken.get(r, 0) + n
        if verb == 'gather':
            change = {'job': 'gather', 'at': args['target'], 'gathers': GATHERERS[kinds[args['target']]][0]}
        elif verb == 'build':
            site = args.get('target')
            change = {'job': 'build', 'at': site, 'gathers': None, 'builds': (view.me, site) if site else None}
        else:
            if verb in ('train', 'research'):
                queued[args['ids'][0]] = queued.get(args['ids'][0], 0) + 1
            continue
        units.update((i, dict(change, idle=False, taken=True)) for i in args['ids'])
    return replace(view, spoken=spoken, units=[dict(u, **units.get(u['id'], {})) for u in view.units],
                   buildings=[dict(b, queued=b['queued'] + queued[b['id']]) if b['id'] in queued else b
                              for b in view.buildings])


# -- the Market -----------------------------------------------------------------------------------------------------------
def market(turn, memo):
    """One lot: buys what is missing with wealth nobody has spoken for, else sells what is over to have the wealth."""
    view = turn.view
    planrules.trade_replies(view, memo)
    memo.pop('replies', None)
    markets = sorted(b['id'] for b in built(view, *playcheck.MARKET))
    if not markets:
        return
    prices, spare = turn.ask.market(markets[0]), free(view)
    deals, whys = planrules.buys(prices, [r for r in turn.needs if r in planrules.TRADED], spare, view.trades)
    if not deals and ('wealth' in turn.needs or any(isinstance(why, Wait) for why in whys)):
        deals, _whys = planrules.sells(prices, surplus(turn, spare))
    wants = planrules.one_lot(view, memo, view.trades, markets[0], deals)
    turn.lot = wants[0].args['button'] if wants else ''
    turn.send('trade', wants)


def surplus(turn, spare):
    """The resources a lot of which can go, the one there is most of first. What the rule `trade` would buy back is not
    over, nor what a rule saves for."""
    back = turn.settings('trade').get('buy_below', {})
    over = {r: spare[r] - planrules.LOT - max(STAYS, back.get(r, 0)) for r in planrules.TRADED
            if r not in turn.needs and r not in turn.scarce}
    return sorted((r for r, n in over.items() if n >= 0), key=lambda r: -over[r])


# -- units and technologies -----------------------------------------------------------------------------------------------
def train(turn, memos):
    """Caravans for wealth and Scholars for knowledge, as those rules train them. memos: rule -> its memo here."""
    for r, rule in TRAINERS.items():
        if r in turn.needs:
            memo = memos.setdefault(rule, {})
            said = planrules.RULES[rule](turn.view, turn.ask, turn.settings(rule), memo)
            memo.pop('replies', None)
            turn.send(rule, said.wants)


def technologies(turn, memo):
    """What the building that raises a missing resource's yield still offers, for nothing that a goal seeks."""
    view = turn.view
    tech_replies(view, memo)
    memo.pop('replies', None)
    names = {HELPERS[r] for r in turn.needs if r in HELPERS}
    helpers = [b for b in view.buildings if b['type'] in names and b['built'] is not False]
    if not helpers:
        return
    skip = {s.strip().lower() for s in turn.settings('upgrades').get('skip', ())}
    found = [(e, b) for e, b in offers(replace(view, buildings=helpers), turn.ask)
             if e['kind'] == 'tech' and e['name'].lower() not in skip and not set(e['cost'] or ()) & set(turn.needs)]
    turn.send('upgrades', buy_offers(view, memo, found)[0])


def gatherers(view, r):
    """Your Citizens who gather the resource at a building the goals can send them to and back from."""
    return [u for u in view.units if r in KIND_OF and u.get('gathers') == r and u['job'] == 'gather' and
            not u.get('inside') and roster.is_citizen(u) and u['id'] not in view.builders]
