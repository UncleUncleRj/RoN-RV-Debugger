"""plangoals: the goals of the plan's list: an order that lacks only resources is not left to wait, the engine
collects them, and a `collect` of the agent's is a goal by itself. When an order gets a goal, how much it wants, what
the report says of it, and when there is no way. What is there is the stock as it is now, never a count of what came.

Part of the plan book (plan.py), which gives it its turn after the list's own orders and before the rules. What it does
about a goal: planmeans.py and planhands.py; when nothing can be done: planways.py. Pure. Behaviour:
docs/standing-orders.md, "Collecting for an order: the goal".
"""
import collections
import math
from dataclasses import replace

import planhands
import planmeans
import planways
from board import gametime
from ordertables import RES_NAMES
from planclaims import OPEN
from plangoal import Goal, Pace, margins_of, missing_of
from planhands import slow
from planwords import COLLECT, GoalMean, ViewError, verb_of
from planwork import GATHERERS, sent_for

LACKED_S = 60.0         # game seconds an order lacks its price before it gets a goal whatever the income says
NO_WAY_S = 30.0         # game seconds nothing can bring a resource before the order fails
AWAY_S = 10.0           # an order that waits for something else than money this long has no goal any more
SAVED_S = 60.0          # what a rule saved for counts as saved for this long after: the next thing follows
TOLD_S = 30.0           # a trade is told of for this long
WORDS = {'food': 'farms', 'timber': 'wood', 'metal': 'mines'}      # where the Citizens were moved from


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
        self._saved = {}                    # resource -> game time a rule last lacked it for what it saves for
        self._incomes = {}

    # -- what the book tells --------------------------------------------------------------------------------------
    def wanted(self, o):
        """{resource: amount} an order waits for: its price, and with a goal the margin too."""
        goal = self._goals.get(o.number)
        if goal is None and verb_of(o.args) == COLLECT:
            goal = self._goals[o.number] = Goal(o, margins_of(o.price))
        return goal.aims if goal else o.price

    def loose(self):
        """{resource: amount} kept back for goals with more than LAST_S to go: the rules that make the economy grow may
        spend it all the same. What a `collect` saved up for an order is not of it."""
        out = collections.Counter()
        for g in self._live():
            if g.last is False and g.order.claim:
                saved = g.order.reserve or {}
                out.update({r: max(n - saved.get(r, 0), 0) for r, n in g.order.claim.items()})
        return out

    def forget(self):
        """They cannot even be ended in order: the Citizens moved stay where they are."""
        self._hands = planhands.Hands()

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
            return self._send_home(book, view, ask, have, taken, sends)
        seconds, self._clock = 0.0 if self._clock is None else view.t - self._clock, view.t
        self._began = self._began or any(u.get('job') == 'gather' for u in view.units)
        self._hands.listen(view)
        self._see(book.orders, view)
        view = replace(view, placed=self._hands.placed())
        if not self._goals and not self._hands.moved:
            self._pace.clear()
            return view
        self._pace.note(view)
        self._incomes = dict(view.per_min)
        goals = list(self._goals.values())
        for g in goals:
            if g.ahead:
                g.time_left(self._takes(g), book.time_left(g.order))
        turn = self._turn(book, view, ask, have, taken, sends)
        turn.dry = {r for r in turn.needs if self._dry(r, view)}
        self._hands.back(turn)
        if goals:
            self._collect(turn)
            self._no_way(book, turn, seconds)
        return self._as_sent(view, turn)

    def _dry(self, r, view):
        """Whether nobody gathers it and nothing brings it, but for the Citizens the goals moved to it."""
        there = {u['id'] for u in planmeans.gatherers(view, r)}
        return there <= set(self._hands.moved) and (
            bool(there) or view.per_min.get(r, 1) == 0 and not self._pace.per_min(r, 0))

    def _turn(self, book, view, ask, have, taken, sends):
        seen = book.goal_view(view, ask, have, taken, self._goals)
        seen = replace(seen, placed=view.placed | _placed(book))
        return planmeans.Turn(
            book.rules_on, ask, seen, list(self._goals.values()), book.orders, self._saved_for(book, view),
            lambda mean, want: sends.append(book.goal_send(GoalMean(mean), want, view, have, taken)),
            lambda who, cost: book.goal_keep(who, cost, have))

    def _saved_for(self, book, view):
        """The resources a rule saves up and lacks, or did just now; None before the rules that save have run."""
        self._saved.update({r: view.t for r, n in book.saving().items() if n > view.treasury.get(r, 0)})
        return {r for r, t in self._saved.items() if view.t - t < SAVED_S} if book.savers_ran() else None

    def _send_home(self, book, view, ask, have, taken, sends):
        """After a fault: only the Citizens that were moved go back."""
        self._goals = {}
        self._hands.listen(view)
        if not self._hands.moved:
            return view
        turn = self._turn(book, view, ask, have, taken, sends)
        self._hands.back(turn)
        return self._as_sent(view, turn)

    def _as_sent(self, view, turn):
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
            if o.state not in OPEN or o.pending:
                continue
            goal = before.get(o.number)
            if not o.lacks or not o.claim:
                self._wait_for_it(goal if o.state == 'waiting' else None, view)
                continue
            missing = missing_of(o.claim, o.had)
            if not goal and (o.unpaid >= LACKED_S or
                             any(slow(ahead[r] + n, view.per_min.get(r)) for r, n in missing.items())):
                goal = Goal(o, margins_of(missing))
            if goal:
                self._goals[o.number], goal.away = goal, None
                goal.see()
                missing = goal.missing
            ahead.update(missing)
            if goal:
                goal.ahead = {r: ahead[r] for r in missing}

    def _wait_for_it(self, goal, view):
        """The order of the goal, if it had one, waits for something else than money: that may be over in a moment, so
        the goal stays for a while and seeks nothing."""
        if not goal:
            return
        goal.away = view.t if goal.away is None else goal.away
        if view.t - goal.away < AWAY_S:
            goal.missing, goal.ahead = {}, {}
            self._goals[goal.order.number] = goal

    def _collect(self, turn):
        """The means, each for itself: one that cannot read the game now waits a tick."""
        for mean in (lambda: self._hands.work(turn), lambda: planmeans.market(turn, self._market),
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
        for g in (g for g in turn.goals if g.away is None):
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
        view = turn.view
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
        takes = self._takes(g) if g.ahead else None
        left = max(takes.values()) if takes else math.inf
        if left < math.inf:                # else nothing was seen to bring it yet
            text += ', about %s' % gametime(left)
        return text + (' (order %d)' % g.order.number if own else '')

    def _takes(self, g):
        """{resource: game seconds until what it seeks of it is there, by what came in lately, inf when nothing did};
        None while a rate is not known."""
        rates = {r: self._pace.per_min(r, self._incomes.get(r)) for r in g.ahead}
        if None in rates.values():
            return None
        return {r: n / rates[r] * 60 if rates[r] > 0 else math.inf for r, n in g.ahead.items()}
