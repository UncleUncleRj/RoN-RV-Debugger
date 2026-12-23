"""planways: whether anything can still bring a resource that a goal of the plan's list (plangoals.py) misses, and in
plain words why nothing can.

What is not known, or may still come (a Citizen on his way, a building going up, research that may open one), counts as
a way: an order fails for this, so a doubt is never enough. Pure. Behaviour: docs/standing-orders.md, "Collecting for an
order: the goal".
"""
import planrules
import playcheck
import roster
from planmeans import STAYS
from planrule import built, dead, free, offered
from planwords import verb_of
from planwork import GATHERERS, KIND_OF, cancelled_tiles

UNIVERSITY = (roster.UNIVERSITY,)
OIL = tuple(t for t, (_word, r) in roster.GATHER_KINDS.items() if r == 'oil')


class Ways:
    def __init__(self, turn, memo):
        """memo: planhands.Hands.memo, for the types the game ignores."""
        self.turn, self.view, self.ask, self.memo = turn, turn.view, turn.ask, memo
        self._funds = free(turn.view)
        self._asking = []                   # the resources being looked at: one that pays for itself is no way
        placed = {name for name, _city in self.view.placed}
        self._coming = {self.ask.resolve(n, 'build') for n in self.view.planned} | \
            {kind for kind, (_r, name) in GATHERERS.items() if name in placed}

    def none(self, r):
        """Why nothing brings the resource, '' while something can or that cannot be told. ViewError: not now."""
        if self._income(r):
            return ''
        self._asking.append(r)
        try:
            whys = []
            for way in (self._work,) if r == 'knowledge' else (self._market, self._work):
                why = way(r)
                if not why:
                    return ''
                whys.append(why)
            return ', '.join(dict.fromkeys(whys))
        finally:
            self._asking.pop()

    def _comes(self, r):
        return r not in self._asking and not self.none(r)

    def _income(self, r):
        """Some comes in, the income is not known, or a unit of yours is about to bring it: one that gathers it, or a
        Merchant on his way, whose resource is not known. What a Market has in its queue brings only what it trades."""
        rate = self.view.per_min.get(r)
        if rate is None or rate > 0 or any(u.get('gathers') == r for u in self.view.units):
            return True
        if any(u['type_index'] in playcheck.MERCHANT and u['job'] == 'move' for u in self.view.units):
            return True
        return (r == 'wealth' or r in planrules.TRADED) and any(b['queued'] for b in built(self.view, *playcheck.MARKET))

    def _to_come(self, *types):
        """Whether a building of these type indices is going up (not one that is paused), will be put up, or may be
        opened by research."""
        lacks = self._asking[-1]        # an order of the list brings it too, unless it lacks that very resource
        ordered = {g.order.index for g in self.turn.goals if lacks not in g.missing and verb_of(g.order.args) == 'build'}
        if (self._coming | ordered) & set(types) or \
                any(b['type_index'] in types and b['built'] is False and b['id'] not in self.view.paused_sites
                    for b in self.view.buildings):
            return True
        return self.view.opening and not any(offered(self.ask, t) for t in types)

    # -- the ways ---------------------------------------------------------------------------------------------------
    def _market(self, r):
        """Buying it; for wealth, selling something."""
        markets = sorted(b['id'] for b in built(self.view, *playcheck.MARKET))
        if not markets:
            return '' if self._to_come(*playcheck.MARKET) else 'no Market'
        if r == 'wealth':
            return '' if any(self._to_sell(q) for q in planrules.TRADED) else 'nothing to sell'
        found = self.ask.market(markets[0]).get('buy ' + r) if r in planrules.TRADED else None
        if not found:
            return 'the Market does not buy %s' % r
        # a price that is too high now falls again, and wealth that only a rule keeps back may be there in time
        there = self.view.treasury.get('wealth', 0) - \
            sum(g.order.price.get('wealth', 0) for g in self.turn.goals)
        if found['price'] is not None and found['price'] > there:
            return '' if self._comes('wealth') else 'no wealth to buy it with'
        return '' if found['ok'] or found['price'] is None else 'the Market does not buy %s now' % r

    def _to_sell(self, r):
        if r in self.turn.needs:
            return False
        rate = self.view.per_min.get(r)
        return rate is None or rate > 0 or self._funds[r] - planrules.LOT >= STAYS

    def _work(self, r):
        """Units that bring it."""
        if r in KIND_OF:
            return self._gather(KIND_OF[r])
        if r == 'wealth':
            if not built(self.view, *playcheck.MARKET):
                return '' if self._to_come(*playcheck.MARKET) else 'no Market'
            return '' if self.view.caravan_max is None or self.view.caravan_max > 0 else 'no Caravan route'
        types, name = (UNIVERSITY, 'University') if r == 'knowledge' else (OIL, 'Oil Well')
        return '' if built(self.view, *types) or self._to_come(*types) else 'no %s' % name

    def _gather(self, kind):
        """The Citizens' work at a farm, camp or mine that stands or can be put up."""
        name = GATHERERS[kind][1]
        if not any(roster.is_citizen(u) for u in self.view.units) and not self.view.cities:
            return 'no Citizens'
        if any(b['room'] != 0 for b in built(self.view, kind)) or self._to_come(kind):
            return ''
        if dead(self.memo, name) or not offered(self.ask, name):
            return 'no %s to be had now' % name
        if any(self.view.t < until for k, until in self.memo['refused'].items() if k == name or isinstance(k, tuple)):
            return ''                       # refused lately: it is tried again
        if not any(self.ask.site(name, c['index'], skip=cancelled_tiles(self.view, kind)) for c in self.view.cities):
            return 'no %s and no site for one' % name
        cost = self.ask.price(name, 'build')
        lack = [r for r, n in (cost or {}).items() if n > self.view.treasury.get(r, 0) and not self._comes(r)]
        return 'no %s and no %s for one' % (name, ' or '.join(lack)) if lack else ''
