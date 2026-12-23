"""planclaims: what the list and the other rules already have on the way, as a rule's view tells it: technologies
claimed, sent or being researched, units being trained, the list's own sites, and whether anything raises the
population limit.
"""
import math

from orderwords import WHY
from planwords import PASSING, ViewError, ids_of, target_of, verb_of

OPEN = ('waiting', 'under way')
SENT_S = 5.0            # game seconds the game may take to show what it took
STUCK_S = 30.0          # game seconds a rule wants to act and cannot before it says so
LIBRARY = 'Library'


class Techs:
    """The technologies the rules have claimed or just sent for: rule -> the names it keeps money back for, and name
    -> game time of the send."""

    def __init__(self):
        self.kept, self.sent = {}, {}

    def forget(self, rule):
        self.kept.pop(rule, None)

    def wanted(self, t):
        """The names the rules keep money back for or just sent for."""
        return self.recent(t).union(*self.kept.values())

    def recent(self, t):
        return {name for name, at in self.sent.items() if t - at < SENT_S}


def pay_s(view, funds, cost):
    """The game seconds of income until funds cover cost; inf when they never do."""
    lacks = {r: v - max(funds.get(r, 0), 0) for r, v in cost.items() if v > max(funds.get(r, 0), 0)}
    return max((n / view.per_min[r] * 60 if view.per_min.get(r, 0) > 0 else math.inf for r, n in lacks.items()),
               default=0.0)


def listed(orders, rules_on, techs, view, ask):
    """The View fields the list and the rules that are on (name -> (the rule, its settings, its memo)) say: claimed (technology
    type indices of the list's research), training (unit type indices its open train orders name), listed_sites (ids),
    pop_raised, planned (building names one of them will put up, of those it can now) and opening (research may yet
    open what is not offered). techs: Techs."""
    claimed, training, sites, military, planned = set(), set(), set(), False, set()
    ordered = False             # an order of the list researches
    for rule, settings, memo in rules_on.values():
        puts_up = getattr(rule, 'puts_up', None)
        if puts_up:
            try:
                planned |= puts_up(settings, memo, view, ask)
            except ViewError:
                pass
    for o in orders:
        if o.state not in OPEN:
            continue
        verb = None if o.args.get('army') else verb_of(o.args)
        if o.track and o.track.site is not None:
            sites.add(o.track.site)
        if verb == 'build' and o.args.get('type') is not None:
            if _offered_now(ask, o.args['type']):
                planned.add(o.args['type'])
        if verb == 'build' and o.args.get('target') is not None:
            who, oid = target_of(o.args, None)
            if who in (None, view.me):
                sites.add(oid)
        elif verb == 'train' and o.index is not None:
            training.add(o.index)
        elif verb == 'research':
            ordered = True
            military = military or _military(ask, o.index)
            if o.index is not None and (o.state == 'under way' or o.pending or o.claim):
                claimed.add(o.index)
    research, ages = None, False
    if 'research' in rules_on:
        _rule, research, memo = rules_on['research']
        if view.t - memo.get('stuck_since', view.t) >= STUCK_S:
            research = None                     # it goes nowhere
    if research is not None:
        ages = research.get('ages', True)
        military = military or any(w.strip().lower() == 'military' or _military(ask, ask.resolve(w, 'research'))
                                   for w in research.get('order') or ('military',))
    every = claimed | techs.wanted(view.t)
    return {'claimed': claimed, 'training': training, 'listed_sites': sites, 'planned': planned,
            'pop_raised': _raised(view, ask, military or 'pop-cap' in rules_on, every, ages),
            'opening': ordered or bool(every) or research is not None and _opening(view, ask, planned)}


def _offered_now(ask, name):
    from planrule import offered        # here: planrule imports plan, which imports this one
    try:
        return ask.resolve(name, 'build') is not None and offered(ask, name)
    except ViewError:
        return False


def _offers(view, ask):
    """What the finished Libraries offer of technologies; None when there is no finished one."""
    libraries = [b for b in view.buildings if b['type'] == LIBRARY and b['built'] is not False]
    if not libraries:
        return None
    return [q for b in libraries for q in ask.queueable(b['id']) if q.get('kind') == 'tech']


def _to_be_had(q):
    """Whether a button's technology is under way or can be bought, money and a full queue apart."""
    return q.get('why') == WHY['researching'] or q.get('ok') or q.get('why') in PASSING


def _opening(view, ask, planned):
    """Whether research still goes somewhere: something is offered or under way, or the Library is yet to come."""
    try:
        offered = _offers(view, ask)
    except ViewError:
        return True             # the Library cannot be read: no news is not a dead end
    if offered is None:
        return LIBRARY in planned or any(b['type'] == LIBRARY and b['id'] not in view.paused_sites
                                         for b in view.buildings)
    return any(_to_be_had(q) for q in offered)


def _raised(view, ask, sought, claimed, ages):
    """Whether the population limit is being raised: a Military technology is claimed, sent or under way; or one is on
    offer and a rule or an order of the list is after it (sought); or it is locked behind an age that is under way or
    that `research` is after (ages)."""
    try:
        lines = {_line(ask, tech if isinstance(tech, int) else ask.resolve(tech, 'research')) for tech in claimed}
        if 'Military' in lines:
            return True
        locked, age = False, 'Age' in lines
        for q in _offers(view, ask) or ():
            line = _line(ask, q['type'])
            if line == 'Military':
                if q.get('why') == WHY['researching'] or sought and _to_be_had(q):
                    return True
                locked = locked or q.get('why') == WHY['avail']
            elif line == 'Age':
                age = age or q.get('why') == WHY['researching'] or ages and _to_be_had(q)
    except ViewError:
        return sought           # the Library cannot be read: no news is not a stuck limit
    return sought and locked and bool(age)


def _line(ask, index):
    """The Library line of a technology ('Military', 'Age' ...), None for any other or when unread."""
    try:
        line = None if index is None else ask.tech_line(index)
    except ViewError:
        return None
    return line and line[0]


def _military(ask, index):
    return _line(ask, index) == 'Military'
