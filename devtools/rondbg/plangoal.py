"""plangoal: one goal of the plan's list: how much of each resource it wants and lacks, how long that will take by what
came in lately, and whether it is in its last stretch. Which orders have one: plangoals.py.

Pure. Behaviour: docs/standing-orders.md, "Collecting for an order: the goal".
"""
import collections
import math
from dataclasses import dataclass, field

from ordertables import RES_NAMES

MARGIN = 10             # percent of what is missing, collected beyond the price, which may rise meanwhile
PACE_S = 60.0           # the time left goes by what came in over this long
PACE_LEAST_S = 10.0     # and by the game's own figure until this much of it was seen
LAST_S = 15.0           # with this long to go, or less, all a goal has is kept back; before, growth may spend it
LAST_OVER_S = 30.0      # and again when it has fallen back to more than this
SLACK_S = 30.0          # with this long in hand before its deadline, or less, all it has is kept back too
SLACK_OVER_S = 90.0     # and growth may spend it again with this long in hand
OWN_S = 300.0           # the engine's own limit on the wait for a price is a deadline only in its last seconds


@dataclass
class Goal:
    """What is collected for one order: its price and a margin, which the order waits for too."""
    order: object                                   # plan.Order
    margins: dict                                   # every resource it has lacked -> what is wanted beyond the price
    there: dict = field(default_factory=dict)       # resource -> what of its aim is there
    missing: dict = field(default_factory=dict)     # resource -> what its aim lacks, after the orders before it
    ahead: dict = field(default_factory=dict)       # the same with what those orders lack too: that has to come first
    no_way: dict = field(default_factory=dict)      # resource -> game seconds nothing could bring it
    away: float = None                              # since when its order waits for something else than money
    last: bool = None                               # it is in its last stretch; None: not known yet
    due: bool = False                               # its deadline is near
    late: bool = False                              # at the income seen it does not make its deadline

    @property
    def aims(self):
        return {r: n + self.margins.get(r, 0) for r, n in self.order.price.items()}

    def see(self):
        self.missing = missing_of(self.aims, self.order.had)
        for r in self.missing:
            self.margins.setdefault(r, 0)
        self.there = {r: min(self.order.had[r], n) for r, n in self.aims.items() if r in self.margins}

    def time_left(self, takes, deadline):
        """Whether this is the last stretch, in which it stays while the time goes up and down a little. takes: the
        game seconds each resource it seeks will take, None while an income is not known. deadline: the seconds the
        order has left, or None."""
        seconds = None if takes is None else max(takes.values())
        was, self.due = self.due, self._is_due(takes or {}, deadline)
        if was and not self.due:
            self.last = None                    # judged anew
        if self.due:
            self.last = True
        elif seconds is None:
            self.last = self.last is None or self.last
        elif seconds <= LAST_S:
            self.last = True
        elif self.last is None or seconds > LAST_OVER_S:
            self.last = False

    def _is_due(self, takes, deadline):
        """Whether the order may come too late if growth spends more. What does not come in at all takes for ever, and
        money kept back does not change that. Long before the engine's own limit more Citizens bring it sooner."""
        coming = [s for s in takes.values() if s < math.inf]
        self.late = False
        if deadline is None or not coming:
            return False
        in_hand = deadline - max(coming)
        self.late = in_hand < 0
        if self.order.within is None and deadline > OWN_S:
            return False
        return in_hand <= SLACK_S or self.due and in_hand < SLACK_OVER_S


def missing_of(amounts, had):
    return {r: n - had[r] for r, n in amounts.items() if n > had[r]}


def margins_of(amounts):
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
