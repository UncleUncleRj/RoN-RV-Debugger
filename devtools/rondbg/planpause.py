"""planpause: stopping the work on a building of yours: `pause-build` leaves the site, `cancel-build` removes it.

Part of the plan book (plan.py). Pure: it reads a plan.View. Both verbs are the list's alone; what goes out for them is
a halt of the builders and a disband of the site. Behaviour: docs/standing-orders.md, "Pausing and cancelling a
building".
"""
import planpick
import plansites
import planstates
import playcheck
from planwords import CANCEL, PAUSE, SITE_VERBS, target_of, verb_of

STOPS_S = 9.0           # game seconds a pause waits for its builders, halted again meanwhile (planstray.py)


def _key(b):
    return b.get('type_index'), b['type'], b['x'], b['y']


class Pauses:
    """The sites paused in this match. The game gives a gone building's number to another, so each is held by its type
    and tile too."""

    def __init__(self):
        self._marks = {}                # id -> _key

    @property
    def ids(self):
        return set(self._marks)

    def add(self, site):
        self._marks[site['id']] = _key(site)

    def end(self, oid):
        self._marks.pop(oid, None)

    def see(self, view):
        """Forget those that are finished or gone."""
        there = {b['id']: _key(b) for b in view.buildings if b.get('built') is False}
        self._marks = {i: key for i, key in self._marks.items() if there.get(i) == key}


class Kept(str):
    """The owner of a send that keeps Citizens off a paused site."""

    def __new__(cls, site):
        kept = super().__new__(cls, 'pause of #%d' % site)
        kept.site = site
        return kept


class Cancels:
    """The sites cancelled in this match, which the rules do not put up again: from the moment the cancel goes out,
    until the agent orders one of the type there or, for one rule, sends that rule anew."""

    def __init__(self):
        self.sites = []                 # {id, type, type_index, x, y, city (its home), near (the nearest),
                                        # freed (names of rules)}

    def add(self, oid, view):
        b = next(b for b in view.buildings if b['id'] == oid)
        self.sites.append(dict({k: b.get(k) for k in ('id', 'type', 'type_index', 'x', 'y')},
                               city=plansites.home(view, b), near=plansites.nearest(view, b['x'], b['y']),
                               freed=set()))

    def undo(self, oid):
        """The last cancel of that id came to nothing."""
        last = next((s for s in reversed(self.sites) if s['id'] == oid), None)
        self.sites = [s for s in self.sites if s is not last]

    def free(self, rule):
        """The agent sent the rule anew: it may put up what it lacks."""
        for site in self.sites:
            site['freed'].add(rule)

    def ordered(self, index, name, x, y, view, city=None):
        """The agent has the type (its index or None, its name) built at the tile, in the city (its index) if named."""
        cities = plansites.reach(view, x, y) | ({city} - {None})
        self.sites = [s for s in self.sites if not (_same_type(s, index, name) and (
            _one_a_nation(s) or cities & {s['city'], s['near']}))]


def _same_type(site, index, name):
    return index is not None and index == site['type_index'] or \
        str(name).strip().lower() in {n.lower() for n in plansites.line(site['type'])}


def _one_a_nation(site):
    return plansites.line(site['type'])[0] in plansites.ONE_A_NATION


def cancelled(view, rule):
    """The sites of a rule's view that this rule does not put up again."""
    return [s for s in view.cancelled if rule not in s['freed']]


def barred(args, view, index, city):
    """Why a rule of the agent's own may not send this build or repair, '' when it may. view: as the rule gets it;
    index: the type's; city: the index of the city it names, None without one."""
    site = joins(args, view.me)
    if site is not None and site in view.paused_sites:
        return '#%d is paused' % site
    if args.get('army') or verb_of(args) != 'build' or args.get('type') is None:
        return ''
    x, y = args.get('x'), args.get('y')
    cities = {city} if x is None else plansites.reach(view, x, y)
    for s in view.cancelled:
        if _same_type(s, index, args['type']) and ((x, y) == (s['x'], s['y']) if _gathers(s) else
                                                   _one_a_nation(s) or s['city'] in cities):
            return 'you cancelled %s #%d there' % (s['type'], s['id'])
    return ''


def passed_over(view, index):
    """The tiles where the agent cancelled a gathering building of the type: Citizens still need places, so of those
    only the tile is passed over."""
    return [(s['x'], s['y']) for s in view.cancelled if _gathers(s) and s['type_index'] == index]


def _gathers(site):
    return site['type_index'] in playcheck.GATHER


def stops(o):
    """Whether the order is one of the two verbs."""
    return verb_of(o.args) in SITE_VERBS


def _site_id(o):
    return target_of(o.args, None)[1]


def stopping(orders):
    """The ids of the sites whose pause or cancel is on its way or not done yet."""
    return {_site_id(o) for o in orders if stops(o) and (o.pending or o.state == 'under way')}


def refusal(args, view):
    """Why the site the order names cannot be stopped, '' when it can."""
    (who, oid), _known, site = plansites.named_site(args, view)
    if who != view.me:
        return '#%d is not yours' % oid
    if site is None:
        return 'no building of yours is #%d' % oid
    return '' if site.get('built') is False else '%s #%d is already finished' % (site['type'], oid)


def prepare(o, view, orders):
    """The arguments of what goes out for the order now, None when nobody builds the site to be paused.
    planpick.Failed: it cannot be stopped."""
    why = refusal(o.args, view)
    if why:
        raise planpick.Failed(why)
    site = plansites.named_site(o.args, view)[2]
    if not plansites.first_seen(o, site):
        raise planpick.Failed('#%d is gone' % site['id'])
    if verb_of(o.args) == CANCEL:
        return {'verb': 'disband', 'ids': [site['id']], 'unfinished': True}
    there = {u['id'] for u in view.units}
    ids = {u['id'] for u in view.units if u.get('builds') == (view.me, site['id'])}
    # those sent there in this tick, before the halt
    ids |= {i for other in orders if other.pending and _builds(other, site['id'], view.me) for i in other.named & there}
    return {'verb': 'halt', 'ids': sorted(ids)} if ids else None


def _builds(o, oid, me):
    """Whether an open order of the list builds your site oid, or is to."""
    if o.track:
        return o.track.kind == 'build' and o.track.owner is None and o.track.site == oid
    return joins(o.args, me) == oid


def joins(args, me):
    """The id of your site that an order sends Citizens to, None for any other order. A repair of a site builds it."""
    if args.get('army') or verb_of(args) not in ('build', 'repair') or args.get('target') is None:
        return None
    who, oid = target_of(args, me)
    return oid if who == me else None


def ended_by(o, orders, me):
    """The orders that end with this pause or cancel, which the game has just taken: those building the site, and
    those before it in number that would send Citizens there next. One that waits for another order stays."""
    done = {x.number for x in orders if x.state == 'done'}
    return [x for x in orders if x is not o and not x.pending and _builds(x, _site_id(o), me) and
            (x.state == 'under way' or x.state == 'waiting' and x.number < o.number and
             (x.after is None or x.after in done))]


def taken(o, view):
    """The game took what went out for the order: (its site, its Track, how the orders that built the site end). The
    order's text then names the site and how far it was."""
    site = plansites.named_site(o.args, view)[2]
    pause, percent = verb_of(o.args) == PAUSE, plansites.percent_of(view, site)
    at = '' if percent is None else ' at %d%%' % percent
    o.text = '%s %s #%d%s' % (verb_of(o.args), site['type'], site['id'], at)
    if not pause:
        o.text += ', ' + plansites.paid_back(percent)
    track = planstates.Track(verb_of(o.args), name=site['type'], index=site.get('type_index'), site=site['id'],
                             joined=True, goal=(site['x'], site['y']), since=view.t)
    return site, track, ('paused' if pause else 'cancelled') + at


def judge(o, view):
    """('done', ''), ('failed', why) or (None, '')."""
    tr = o.track
    site = next((b for b in view.buildings if b['id'] == tr.site and
                 (b.get('type_index'), b['type'], b['x'], b['y']) == (tr.index, tr.name, *tr.goal)), None)
    if tr.since is None:                # a clock started again
        tr.since = view.t
    if tr.kind == CANCEL:
        if site is None:
            return 'done', ''
        if site.get('built') is not False:
            return 'failed', '%s #%d was finished first' % (tr.name, tr.site)
        return ('failed', 'the game did not remove it') if view.t - tr.since >= planstates.STOP_S else (None, '')
    if site and site.get('built') is not False:
        o.text = '%s %s #%d: finished before the pause took hold' % (tr.kind, tr.name, tr.site)
        return 'done', ''
    builders = sum(u.get('builds') == (view.me, tr.site) for u in view.units)
    if not site or not builders:
        return 'done', ''
    if view.t - tr.since < STOPS_S:
        return None, ''
    # the game may send one back before a view shows him idle: planstray.py goes on halting, and the pause stands
    o.text += '; the game sends Citizens back there, and they are halted each time'
    return 'done', ''


def unfinished(view, paused, sent=()):
    """The report's words for each site nobody builds, the paused ones first: 'Granary #2031 45%, paused'. One that is
    paused is named though the game has just sent somebody there. sent: the ids of sites Citizens were sent to since
    the view was read."""
    built = {u['builds'][1] for u in view.units if u.get('builds') and u['builds'][0] == view.me}
    left = [b for b in view.buildings if b.get('built') is False and
            (b['id'] in paused or b['id'] not in built and b['id'] not in sent)]
    out = []
    for b in sorted(left, key=lambda b: (b['id'] not in paused, b['id'])):
        percent = plansites.percent_of(view, b)
        out.append('%s #%d%s, %s' % (b['type'], b['id'], '' if percent is None else ' %d%%' % percent,
                                     'paused' if b['id'] in paused else 'nobody builds it'))
    return out
