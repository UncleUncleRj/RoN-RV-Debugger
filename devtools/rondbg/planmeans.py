"""planmeans: what the goals of the plan's list (plangoals.py) do to get a resource, the Citizens apart
(planhands.py): lots at the Market, Caravans and Scholars, and the technologies that raise a yield.

Pure, as the rules, whose own parts these are: a means is means(turn, memo) and sends through its Turn. Behaviour:
docs/standing-orders.md, "Collecting for an order: the goal".
"""
from dataclasses import replace

import planrules
import playcheck
import roster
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

    def __init__(self, rules_on, ask, view, goals, short, send):
        """rules_on: name -> settings. view: plan.Book.goal_view's. goals: the plangoals.Goal's, in the order of the
        list. short: the resources any order of the list lacks. send(mean, want) books and sends one order."""
        self.ask, self.view, self._rules, self._send = ask, view, rules_on, send
        self.goals, self.short = goals, short
        self.needs = _needs(goals)              # what they seek: resource -> how much is still to come
        self.wanted = {r for g in goals for r in g.margins}     # and all they have sought since they began
        self.gone = set()                       # units given work in this tick
        self.lot = ''                           # the Market's button pressed in it

    def settings(self, rule):
        """What the agent set the rule to while it is on: a means keeps to it."""
        return self._rules.get(rule, {})

    def missing(self, r):
        """How much of the resource the prices themselves still lack."""
        return sum(g.missing.get(r, 0) for g in self.goals)

    def own_claims(self, r):
        """{resource: amount} kept back for the orders that lack r."""
        out = {}
        for g in self.goals:
            for q, n in g.cost.items() if g.missing.get(r) else ():
                out[q] = out.get(q, 0) + n
        return out

    def send(self, mean, wants):
        for want in wants:
            self._send(mean, want)
            self.gone.update(i for i in ids_of(want.args) or () if i < FIRST_BUILDING_ID)
        self.view = _as_sent(self.view, wants)


def _needs(goals):
    """{resource: amount the goals still want}: those a price lacks first, each in the order of the list."""
    out = {}
    for amounts in [g.missing for g in goals] + [g.wanting for g in goals]:
        for r in amounts:
            out.setdefault(r, 0)
    for g in goals:
        for r, n in g.wanting.items():
            out[r] += n
    return {r: n for r, n in out.items() if n > 0}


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
    if not deals and (turn.missing('wealth') or any(isinstance(why, Wait) for why in whys)):
        deals, _whys = planrules.sells(prices, surplus(turn, spare))
    wants = planrules.one_lot(view, memo, view.trades, markets[0], deals)
    turn.lot = wants[0].args['button'] if wants else ''
    turn.send('trade', wants)


def surplus(turn, spare):
    """The resources a lot of which can go, the one there is most of first. What the rule `trade` would buy back is not
    over."""
    back = turn.settings('trade').get('buy_below', {})
    over = {r: spare[r] - planrules.LOT - max(STAYS, back.get(r, 0)) for r in planrules.TRADED if r not in turn.needs}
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
            not u.get('inside') and roster.is_citizen(u)]
