"""planclaims: what the list and the other rules already have on the way, as a rule's view tells it: technologies
claimed, sent or being researched, units being trained, the list's own sites, and whether anything raises the
population limit.
"""
from orderwords import WHY
from planwords import PASSING, ViewError, ids_of, target_of, verb_of

OPEN = ('waiting', 'under way')
SENT_S = 5.0            # game seconds the game may take to show what it took


class Techs:
    """The technologies the rules have claimed or just sent for: rule -> the names it keeps money back for, and name
    -> game time of the send."""

    def __init__(self):
        self.kept, self.sent = {}, {}

    def forget(self, rule):
        self.kept.pop(rule, None)

    def recent(self, t):
        return {name for name, at in self.sent.items() if t - at < SENT_S}


def listed(orders, rules_on, techs, view, ask):
    """The View fields the list and the rules that are on (name -> (the rule, its settings, its memo)) say: claimed (technology
    type indices of the list's research), training (unit type indices its open train orders name), listed_sites (ids),
    pop_raised and planned (building names one of them will put up, of those it can now). techs: Techs."""
    claimed, training, sites, military, planned = set(), set(), set(), False, set()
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
            military = military or _military(ask, o.index)
            if o.index is not None and (o.state == 'under way' or o.pending or o.claim):
                claimed.add(o.index)
    research = rules_on.get('research', (None, None, None))[1]
    if research is not None:
        military = military or any(w.strip().lower() == 'military' or _military(ask, ask.resolve(w, 'research'))
                                   for w in research.get('order') or ('military',))
    return {'claimed': claimed, 'training': training, 'listed_sites': sites,
            'pop_raised': _raised(view, ask, military or 'pop-cap' in rules_on,
                                  claimed.union(*techs.kept.values(), techs.recent(view.t))), 'planned': planned}


def _offered_now(ask, name):
    from planwork import _offered       # here: the rules' files import plan, which imports this one
    try:
        return ask.resolve(name, 'build') is not None and _offered(ask, name)
    except ViewError:
        return False


def _raised(view, ask, sought, claimed):
    """Whether the population limit is being raised: a Military technology is claimed, sent or under way, or one is on
    offer (money and a full queue apart) and a rule or an order of the list is after it (sought)."""
    try:
        for tech in claimed:
            if _military(ask, tech if isinstance(tech, int) else ask.resolve(tech, 'research')):
                return True
        for b in view.buildings:
            if b['type'] != 'Library' or b['built'] is False:
                continue
            for q in ask.queueable(b['id']):
                if q.get('kind') == 'tech' and _military(ask, q['type']) and (
                        q.get('why') == WHY['researching'] or sought and (q.get('ok') or q.get('why') in PASSING)):
                    return True
    except ViewError:
        return sought           # the Library cannot be read: no news is not a stuck limit
    return False


def _military(ask, index):
    try:
        line = None if index is None else ask.tech_line(index)
    except ViewError:
        return False
    return bool(line) and line[0] == 'Military'
