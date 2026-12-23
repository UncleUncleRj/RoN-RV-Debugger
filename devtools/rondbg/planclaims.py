"""planclaims: what the list and the other rules already have on the way, as a rule's view tells it: technologies
claimed, sent or being researched, units being trained, the list's own sites, and whether anything raises the
population limit.
"""
from planwords import ViewError, ids_of, target_of, verb_of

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


def listed(orders, rules_on, view, ask):
    """The View fields the list and the rules that are on (name -> (the rule, its settings)) say: claimed (technology
    type indices of the list's research), training (unit type indices its open train orders name), listed_sites (ids),
    pop_raised and planned (building names one of them will put up)."""
    claimed, training, sites, military, planned = set(), set(), set(), False, set()
    for rule, settings in rules_on.values():
        puts_up = getattr(rule, 'puts_up', None)
        if puts_up:
            planned |= set(puts_up(settings))
    for o in orders:
        if o.state not in OPEN:
            continue
        verb = None if o.args.get('army') else verb_of(o.args)
        if o.track and o.track.site is not None:
            sites.add(o.track.site)
        if verb == 'build' and o.args.get('type') is not None:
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
    research = rules_on.get('research', (None, None))[1]
    if research is not None:
        military = military or any(w.strip().lower() == 'military' or _military(ask, ask.resolve(w, 'research'))
                                   for w in research.get('order') or ('military',))
    return {'claimed': claimed, 'training': training, 'listed_sites': sites,
            'pop_raised': military or 'pop-cap' in rules_on, 'planned': planned}


def _military(ask, index):
    try:
        line = None if index is None else ask.tech_line(index)
    except ViewError:
        return False
    return bool(line) and line[0] == 'Military'
