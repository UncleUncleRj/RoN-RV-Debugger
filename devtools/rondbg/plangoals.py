"""plangoals: the goals of the plan's list: an order that lacks only resources is not left to wait, the engine
collects them, and a `collect` of the agent's is a goal by itself. When an order gets a goal, how much it wants, what
the report says of it, and when there is no way. What is there is the stock as it is now, never a count of what came.

Part of the plan book (plan.py), which gives it its turn after the list's own orders and before the rules. What it does
about a goal: planmeans.py and planhands.py; when nothing can be done: planways.py. Pure. Behaviour:
docs/standing-orders.md, "Collecting for an order: the goal".
"""
import collections
import math
from dataclasses import dataclass, field, replace

import planhands
import planmeans
import planways
from board import gametime
from ordertables import RES_NAMES
from planhands import slow
from planclaims import OPEN
from planwords import COLLECT, GoalMean, ViewError, verb_of
from planwork import GATHERERS, sent_for

LACKED_S = 60.0         # game seconds an order lacks its price before it gets a goal whatever the income says
MARGIN = 10             # percent of what is missing, collected beyond the price, which may rise meanwhile
NO_WAY_S = 30.0         # game seconds nothing can bring a resource before the order fails
PACE_S = 60.0           # the time left goes by what came in over this long
PACE_LEAST_S = 10.0     # and by the game's own figure until this much of it was seen
TOLD_S = 30.0           # a trade is told of for this long
WORDS = {'food': 'farms', 'timber': 'wood', 'metal': 'mines'}      # where the Citizens were moved from


@dataclass
class Goal:
    """What is collected for one order: its price and a margin, which the order waits for too."""
    order: object                                   # plan.Order
    margins: dict                                   # every resource it has lacked -> what is wanted beyond the price
    there: dict = field(default_factory=dict)       # resource -> what of its aim is there
    missing: dict = field(default_factory=dict)     # resource -> what its aim lacks, after the orders before it
    ahead: dict = field(default_factory=dict)       # the same with what those orders lack too: that has to come first
    no_way: dict = field(default_factory=dict)      # resource -> game seconds nothing could bring it

    @property
    def aims(self):
        return {r: n + self.margins.get(r, 0) for r, n in self.order.price.items()}

    def see(self):
        self.missing = _missing(self.aims, self.order.had)
        for r in self.missing:
            self.margins.setdefault(r, 0)
        self.there = {r: min(self.order.had[r], n) for r, n in self.aims.items() if r in self.margins}


def _missing(amounts, had):
    return {r: n - had[r] for r, n in amounts.items() if n > had[r]}


def _margins(amounts):
    return {r: math.ceil(n * MARGIN / 100) for r, n in amounts.items()}


class Pace:
    """What really came in of each resource lately, bought lots with it; what was spent meanwhile does not show."""

    def __init__(self):
        self._gains, self._last = collections.deque(), None         # (game time, {resource: gained})

    def clear(self):
        self._gains.clear()
        self._last = None

    def note(self, view):
        if self._last and view.t > self._last[0]:
            before = self._last[1]
            self._gains.append((view.t, {r: max(view.treasury.get(r, 0) - before.get(r, 0), 0) for r in RES_NAMES}))
        if not self._last or view.t > self._last[0]:
            self._last = view.t, dict(view.treasury)
        while self._gains and view.t - self._gains[0][0] >= PACE_S:
            self._gains.popleft()

    def per_min(self, r, stated):
        """The resource's income a minute; `stated`, the game's figure, while too little was seen."""
        if len(self._gains) < 2 or self._gains[-1][0] - self._gains[0][0] < PACE_LEAST_S:
            return stated
        seconds = self._gains[-1][0] - self._gains[0][0]
        return sum(gained[r] for _t, gained in list(self._gains)[1:]) / seconds * 60


def _placed(book):
    """View.placed of what the rule `work` and the list have sent for or have the money kept for. A building that lacks
    the very resource it would bring is not to be waited for."""
    listed = {(GATHERERS[o.index][1], None) for o in book.orders
              if o.index in GATHERERS and verb_of(o.args) == 'build' and
              (o.pending or o.track and o.track.site is None or
               o.state == 'waiting' and o.claim and GATHERERS[o.index][0] not in o.lacks)}
    return sent_for(book.rule_memo('work')) | listed


class Goals:
    def __init__(self):
        self.off = False                    # a fault ended them for the match (plan.Book)
        self.trades = {}                    # View.trades
        self.sent, self.helped = set(), set()       # units given work in the last tick, sites Citizens were sent to
        self._goals = {}                    # order number -> Goal
        self._hands, self._pace = planhands.Hands(), Pace()
        self._market, self._upgrades, self._trained = {}, {}, {}        # memos of the means
        self._clock = None                  # the last tick that counted
        self._began = False                 # Citizens have been seen at work: before that nothing comes in yet
        self._told = []                     # the report's pieces on what is being done
        self._traded = None                 # (game time, what) of the last lot
        self._incomes = {}

    # -- what the book tells --------------------------------------------------------------------------------------
    def wanted(self, o):
        """{resource: amount} an order waits for: its price, and with a goal the margin too."""
        goal = self._goals.get(o.number)
        if goal is None and verb_of(o.args) == COLLECT:
            goal = self._goals[o.number] = Goal(o, _margins(o.price))
        return goal.aims if goal else o.price

    def leave(self, ids):
        self._hands.leave(ids)

    def rest(self):
        """Nothing is sent now, or something was missed: no clock runs on."""
        self._clock, self.sent, self.helped = None, set(), set()
        self._pace.clear()
        self._hands.rest()

    def heard(self, mean, want, kind):
        """The answer to one of the sends. kind: plan.Book.answered's."""
        if mean in ('work', 'back'):
            return self._hands.heard(mean, want, kind)
        memo = {'trade': self._market, 'upgrades': self._upgrades}.get(mean)
        memo = self._trained.setdefault(str(mean), {}) if memo is None else memo
        memo.setdefault('replies', []).append((want, kind))

    def over(self, mean):
        """Why a send may not leave any more, '' when it may."""
        return '' if mean == 'back' or self._live() else 'no order needs it any more'

    def _live(self):
        return [g for g in self._goals.values() if g.order.state in OPEN and not self.off]

    # -- the tick -------------------------------------------------------------------------------------------------
    def run(self, book, view, ask, have, taken, sends):
        """The view for the rules, with what the goals seek and with what they have sent as if it were done."""
        self.sent, self.helped = set(), set()
        if self.off:
            return view
        seconds, self._clock = 0.0 if self._clock is None else view.t - self._clock, view.t
        self._began = self._began or any(u.get('job') == 'gather' for u in view.units)
        self._hands.listen(view)
        self._see(book.orders, view)
        view = replace(view, placed=self._hands.placed())
        if not self._goals and not self._hands.moved:
            self._pace.clear()
            return view
        self._pace.note(view)
        goals = list(self._goals.values())
        short = {r for o in book.orders if o.state in OPEN for r in o.lacks}
        seen = book.goal_view(view, ask, have, taken, self._goals)
        seen = replace(seen, placed=view.placed | _placed(book))
        turn = planmeans.Turn(book.rules_on, ask, seen, goals, short,
                              lambda mean, want: sends.append(book.goal_send(GoalMean(mean), want, view, have, taken)))
        self._hands.back(turn)
        if goals:
            self._collect(turn)
            self._no_way(book, turn, seconds)
        self.sent, self.helped = turn.gone, turn.helped
        return replace(view, units=turn.view.units, buildings=turn.view.buildings, sought=turn.needs,
                       placed=self._hands.placed())

    def _see(self, orders, view):
        """Begin, renew and end the goals, by what the list has just been given."""
        before, ahead, self._goals = self._goals, collections.Counter(), {}
        for o in orders:
            if o.pending and o.number in before:    # it is on its way out: the answer tells
                goal = self._goals[o.number] = before[o.number]
                goal.missing, goal.ahead, goal.there = {}, {}, {r: goal.aims[r] for r in goal.margins if r in goal.aims}
            if o.state not in OPEN or o.pending or not o.lacks or not o.claim:
                continue
            missing = _missing(o.claim, o.had)
            goal = before.get(o.number)
            if not goal and (o.unpaid >= LACKED_S or
                             any(slow(ahead[r] + n, view.per_min.get(r)) for r, n in missing.items())):
                goal = Goal(o, _margins(missing))
            if goal:
                self._goals[o.number] = goal
                goal.see()
                missing = goal.missing
            ahead.update(missing)
            if goal:
                goal.ahead = {r: ahead[r] for r in missing}

    def _collect(self, turn):
        """The means, each for itself: one that cannot read the game now waits a tick."""
        for mean in (lambda: planmeans.market(turn, self._market), lambda: self._hands.work(turn),
                     lambda: planmeans.train(turn, self._trained),
                     lambda: planmeans.technologies(turn, self._upgrades)):
            try:
                mean()
            except ViewError:
                pass
        self._note(turn)

    def _no_way(self, book, turn, seconds):
        """End the orders whose price lacks a resource that nothing could bring for NO_WAY_S; what only the margin lacks
        is not waited for any more."""
        if not self._began:
            return
        try:
            ways = planways.Ways(turn, self._hands.memo)
            whys = {r: ways.none(r) for r in {r for g in turn.goals for r in g.missing}}
        except ViewError:
            return                          # not known now: this time does not count
        for g in turn.goals:
            g.no_way = {r: g.no_way[r] + seconds if r in g.no_way else 0.0 for r in g.missing if whys[r]}
            lost = [r for r, s in g.no_way.items() if s >= NO_WAY_S]
            needed = [r for r in RES_NAMES if r in g.no_way and g.there[r] < g.order.price.get(r, 0)]
            if any(r in needed for r in lost):
                book.no_way(g.order, '; '.join('no way to get %s: %s' % (r, whys[r]) for r in needed))
            else:
                g.margins.update(dict.fromkeys(lost, 0))

    # -- the report -----------------------------------------------------------------------------------------------
    def _note(self, turn):
        """What the report says is being done."""
        view, self._incomes = turn.view, dict(turn.view.per_min)
        if self.trades.get('traded') == view.t and turn.lot:
            what, r = turn.lot.split()
            self._traded = view.t, 'buying at the Market' if what == 'buy' else 'selling %s at the Market' % r
        going = {b['type'] for b in view.buildings if b['built'] is False and b['id'] not in view.paused_sites} | \
            {n for n, _city in self._hands.placed()}
        self._told = [self._traded[1]] if self._traded and view.t - self._traded[0] <= TOLD_S else []
        self._told += ['%s going up' % name for kind, (r, name) in GATHERERS.items() if name in going and r in turn.needs]

    def pieces(self):
        """The report's line on the goals in pieces, [] with none."""
        live = self._live()
        if not live:
            return []
        moved = collections.Counter(m.was for m in self._hands.moved.values())
        words = ['%d%s from %s' % (n, '' if i else ' Citizens' if n > 1 else ' Citizen', WORDS[r]) for i, (r, n) in
                 enumerate(moved.items())]
        return [self._piece(g) for g in live] + self._told + \
            ([words[0].replace(' from', ' moved from') + ''.join(', ' + w for w in words[1:])] if words else [])

    def _piece(self, g):
        own = verb_of(g.order.args) == COLLECT
        text = '%s%s, %s so far' % (
            ', '.join('%d %s' % (math.ceil(g.aims[r]), r) for r in g.there),
            '' if own else ' for %s (order %d)' % (g.order.text, g.order.number),
            ' and '.join('%d' % n for n in g.there.values()))
        rates = {r: self._pace.per_min(r, self._incomes.get(r)) for r in g.ahead}
        if rates and all(rate and rate > 0 for rate in rates.values()):     # else nothing was seen to bring it yet
            text += ', about %s' % gametime(max(n / rates[r] * 60 for r, n in g.ahead.items()))
        return text + (' (order %d)' % g.order.number if own else '')
