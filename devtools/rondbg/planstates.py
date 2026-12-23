"""planstates.py: when an order under way is done, or has failed.

Part of the plan book (plan.py). A Track remembers what one sent order needs to be judged by: the units that carry it
out, the buildings it queued in, how things stood when it went out. judge() compares that with a later View.
"""
import math
from dataclasses import dataclass, field

from planwords import target_of

ARRIVED = 5             # tiles: a unit this near its goal is there
SITE_NEAR = 3           # tiles between the tile ordered and the building that appears
STOP_S = 30.0           # game seconds without coming closer
CLOSER = 0.5            # tiles: less than this is not coming closer
CANCEL_S = 3.0          # no sign of it in the queue or the research for this long: cancelled
LOST = 'the building was lost'
CANCELLED = 'the research was cancelled'


@dataclass
class Track:
    kind: str                                       # build train research move attack garrison
    type: str = ''                                  # lower case
    name: str = ''                                  # as the order wrote it
    index: int = None                               # the type's index; None: compare by name
    got_by: dict = field(default_factory=dict)      # building -> units of this order it has trained
    units: set = field(default_factory=set)         # the units carrying it out
    queued: dict = field(default_factory=dict)      # building -> how many were queued in it
    old: set = field(default_factory=set)           # building ids there were before a build, or a research taken over
    goal: tuple = None
    target: tuple = None                            # (player, id)
    count: int = 1
    got: int = 0                                    # what the events have shown so far
    have: int = 0                                   # units that have come, by events or by their number
    had: int = 0                                    # units of the type when it went out
    site: int = None
    joined: bool = False        # sent to a site that was already there
    owner: int = None           # whose site, when not yours
    best: float = None
    since: float = None         # a march: since when it has not come closer; a queue: since when it shows no sign
    quiet: float = None         # since when nobody has been carrying it out (_given_up)


def _matches(thing, tr, key='type_index', name_key='type'):
    """Whether a unit, building or event is of the track's type."""
    if tr.index is not None:
        return thing.get(key) == tr.index
    return str(thing.get(name_key, '')).lower() == tr.type


def _spot(thing):
    return thing['x'], thing['y']


def _mean(units):
    return (round(sum(u['x'] for u in units) / len(units)), round(sum(u['y'] for u in units) / len(units)))


def race_lost(view, index, name, placed=False):
    """Why a wonder of type index cannot be had: someone has finished it; '' when nobody has. placed: the order had
    a site of yours, whose price the game gave back."""
    if index not in view.built_wonders:
        return ''
    who = view.built_wonders[index]
    back = '; its price came back' if placed else ''
    if who is None:                 # it may be you
        return '%s was finished first%s' % (name, back)
    if who == view.me:
        return 'you finished %s elsewhere%s' % (name, back) if placed else 'you already have %s' % name
    nation = view.nations.get(who)
    return '%s finished %s first%s' % ('the %s' % nation if nation else 'another nation', name, back)


def is_site(tr, b):
    """Whether building b can be the track's site: of its type, and by the tile ordered."""
    return _matches(b, tr) and (tr.goal is None or max(abs(b['x'] - tr.goal[0]),
                                                       abs(b['y'] - tr.goal[1])) <= SITE_NEAR)


def find_site(tr, view, used):
    """Give a build that has no building yet the one that has appeared at its tile."""
    if tr.site is not None or tr.goal is None:
        return
    found = [b for b in view.buildings if b['id'] not in tr.old and b['id'] not in used and is_site(tr, b)]
    if found:
        tr.site = min(found, key=lambda b: math.dist(_spot(b), tr.goal))['id']


def begin(args, sent, view, index=None, into=None, site_name=''):
    """The Track of an order that just went out to `sent`, or None for one the engine's reply already settles.
    index: the type's index. into: the buildings that queue it (each queues the whole count). site_name: the type
    of the site a build with a target joins."""
    army = bool(args.get('army'))
    verb = str(args.get('order') if army else args.get('verb')).lower()
    target = args.get('target')
    kind = {'move': 'move', 'attack-to': 'move', 'build': 'build', 'train': 'train', 'research': 'research',
            'garrison': 'garrison', 'attack': 'move' if target is None else 'attack'}.get(verb)
    if kind is None:
        return None
    if kind == 'build' and target is not None:
        who, oid = target_of(args, view.me)
        own = who == view.me
        site = next((b for b in view.buildings if b['id'] == oid), None) if own else view.ally_sites.get((who, oid))
        tr = Track(kind, type=site_name.lower(), name=site_name, index=index, units=set(sent), site=oid, joined=True,
                   owner=None if own else who)
        if site:
            tr.goal = _spot(site)
        return tr
    name = str(args.get('type') or '')
    tr = Track(kind, type=name.lower(), name=name, index=index)
    if args.get('x') is not None and args.get('y') is not None:
        tr.goal = (args['x'], args['y'])
    if kind == 'research':
        tr.queued = {b: 1 for b in sent}
        if not sent:            # another queue has it: its buildings are among these
            tr.old = {b['id'] for b in view.buildings}
        tr.since = view.t
        return tr
    if kind == 'train':
        each = int(args.get('count') or 1)
        into = [b for b in into or () if b in sent] or sent
        tr.queued = {b: each for b in into}
        tr.count = each * max(len(into), 1)
        tr.had = sum(1 for u in view.units if _matches(u, tr))
        return tr
    tr.units = set(sent)
    if kind == 'build':
        tr.old = {b['id'] for b in view.buildings}
        return tr
    if kind in ('attack', 'garrison'):
        parts = str(target).split(':')
        tr.target = (int(parts[0]) if len(parts) == 2 else view.me, int(parts[-1]))
    restart(tr, view)
    return tr


def restart(tr, view):
    """The clocks (stopped short, cancelled, nothing built) start again from this view."""
    tr.best, tr.since, tr.quiet = None, None, None
    if tr.kind in ('move', 'attack', 'garrison'):
        goal = _goal(tr, view)
        alive = [u for u in view.units if u['id'] in tr.units]
        if goal and alive:
            tr.best = sum(math.dist(_spot(u), goal) for u in alive) / len(alive)
            tr.since = view.t


def feed(tracks, view):
    """Give each new event to the one track it finishes a step of; tracks in the order they were sent.
    True when the view carried a training event of yours."""
    trained = False
    for e in view.events:
        kind, own = e.get('kind'), e.get('who') == view.me - 1
        trained = trained or (kind == 'trained' and own)
        for tr in tracks:
            if tr.kind == 'train' and kind == 'trained' and own:
                b = e.get('b')
                if b in tr.queued and _matches(e, tr, 'type', 'name') and tr.got_by.get(b, 0) < tr.queued[b]:
                    tr.got_by[b] = tr.got_by.get(b, 0) + 1
                    tr.got += 1
                    break                       # one unit is one order's
            elif tr.kind == 'research' and kind == 'tech' and own:
                if e.get('b') == 1 and not tr.got and _matches(e, tr, 'type', 'name'):
                    tr.got = 1
                    break
            elif tr.kind == 'attack' and kind in ('died', 'swapped'):
                if (e.get('who', -1) + 1, e.get('id')) == tr.target:
                    tr.got = 1                  # a target's end is everyone's
    return trained


def judge(tr, view, ask=None, by_events=True, fresh=False, used=()):
    """('done', ''), ('failed', why) or (None, ''). ask: for the technology's own state. by_events: training events
    arrive, so units are counted by them. fresh: events were lost and nothing is waited for (a resync). used: the
    buildings that already are another build's."""
    buildings = {b['id']: b for b in view.buildings}
    if tr.kind == 'build':
        return _judge_build(tr, view, buildings, used)
    if tr.kind == 'train':
        rise = sum(1 for u in view.units if _matches(u, tr)) - tr.had
        if fresh:                   # whose events never came: the events still to come count on from there
            tr.got = max(tr.got, rise)
        tr.have = tr.got if by_events else max(tr.got, rise)
        if tr.have >= tr.count:
            return 'done', ''
        return _judge_training(tr, view, buildings, fresh)
    if tr.kind == 'research':
        return _judge_research(tr, view, buildings, ask, fresh)
    return _judge_march(tr, view, buildings)


def _given_up(tr, view, doing):
    """Whether nobody has been carrying the order out for STOP_S; doing: whether somebody is now."""
    if doing:
        tr.quiet = None
    elif tr.quiet is None:
        tr.quiet = view.t
    return not doing and view.t - tr.quiet >= STOP_S


def _judge_ally(tr, view):
    """An ally's site. What is not known of it is no fact: the order then ends once no Citizen builds it."""
    key = tr.owner, tr.site
    known, site = key in view.ally_sites, view.ally_sites.get(key)
    if known:
        if site is not None and tr.index is None and not tr.name:       # first seen after the send
            tr.index, tr.name, tr.type = site.get('type_index'), site['type'], site['type'].lower()
        if site is None or not _matches(site, tr):
            return 'failed', race_lost(view, tr.index, tr.name) or LOST
        if site['built']:
            return 'done', ''
    elif view.built_wonders.get(tr.index) == tr.owner:              # an unread winner is no fact
        return 'done', ''
    elif view.built_wonders.get(tr.index) is not None:
        return 'failed', race_lost(view, tr.index, tr.name)
    building = any(u.get('builds') == key for u in view.units)
    if not building and not any(u['id'] in tr.units for u in view.units):
        return 'failed', 'the builders died'
    if _given_up(tr, view, known or building):
        return 'failed', 'no Citizen builds #%d any more, and it is not seen' % tr.site
    return None, ''


def _judge_build(tr, view, buildings, used):
    if tr.owner is not None:
        return _judge_ally(tr, view)
    find_site(tr, view, used)
    if tr.site in buildings:
        if buildings[tr.site].get('built') is not False:
            return 'done', ''
    else:
        lost = race_lost(view, tr.index, tr.name, tr.site is not None)
        if lost or tr.site is not None:
            return 'failed', lost or LOST
    builders = [u for u in view.units if u['id'] in tr.units]
    # whoever else builds the same site carries the order on: another order's Citizens, or anyone's
    others = tr.site is not None and any(u.get('builds') == (view.me, tr.site) for u in view.units)
    if not builders and not others:
        return 'failed', 'the builders died'
    if _given_up(tr, view, others or not all(u.get('idle') for u in builders)):
        return 'failed', 'nothing was built at (%d, %d)' % tr.goal if tr.site is None else 'left unfinished'
    return None, ''


def _judge_training(tr, view, buildings, fresh):
    """A train not yet done: its buildings lost, or their queues emptied."""
    live = [b for b in tr.queued if b in buildings]
    if not live:
        return 'failed', LOST
    if any(buildings[b].get('queued') is None or buildings[b]['queued'] > 0 for b in live):
        tr.since = None
        return None, ''
    if tr.since is None:
        tr.since = view.t
    if fresh or view.t - tr.since >= CANCEL_S:
        return 'failed', 'the training was cancelled'
    return None, ''


def _judge_research(tr, view, buildings, ask, fresh):
    """By the technology itself: a queue's length says nothing about which of its items left."""
    if tr.got:
        return 'done', ''
    state = ask.research(tr.name) if ask else None
    if state == 'done':
        return 'done', ''
    # none queued by this order: it goes by another queue's research, and no building is its own
    if tr.queued and not any(b in buildings for b in tr.queued):
        return 'failed', LOST
    if state == 'under way':
        tr.since = view.t
    elif state == 'open':
        if tr.since is None:
            tr.since = view.t
        if fresh or view.t - tr.since >= CANCEL_S:
            return 'failed', CANCELLED
    return None, ''


def _target(tr, view):
    """What the order is aimed at, while the view shows it."""
    who, oid = tr.target
    own = view.units + view.buildings if who == view.me else []
    return next((t for t in own + [e for e in view.enemies if e['who'] == who] if t['id'] == oid), None)


def _goal(tr, view):
    """Where the units are headed; a target's last seen tile."""
    seen = _target(tr, view) if tr.target else None
    if seen:
        tr.goal = _spot(seen)
    return tr.goal


def _judge_march(tr, view, buildings):
    if tr.kind == 'attack' and tr.got:
        return 'done', ''
    if tr.kind == 'garrison' and tr.target[1] not in buildings:
        return 'failed', LOST
    alive = [u for u in view.units if u['id'] in tr.units]
    if not alive:
        return 'failed', 'the units died'
    if tr.kind == 'attack':             # a target that went inside, sailed off or died unseen has no end to wait for
        lost = _target(tr, view) is None and all(u.get('idle') for u in alive)
        if _given_up(tr, view, not lost):
            return 'failed', 'the target is out of sight'
        if lost:
            return None, ''
    goal = _goal(tr, view)
    if goal is None:
        return None, ''
    if tr.kind == 'garrison':
        alive = [u for u in alive if not u.get('inside')]
        if not alive:
            return 'done', ''
    elif sum(math.dist(_spot(u), goal) <= ARRIVED for u in alive) * 2 > len(alive):
        if tr.kind == 'move':
            return 'done', ''
        tr.since = view.t               # at the target and fighting it
        return None, ''
    if any(u.get('job') == 'attack' and u.get('target') for u in alive):
        tr.since = view.t               # fighting: from a distance, or on the way
    dist = sum(math.dist(_spot(u), goal) for u in alive) / len(alive)
    if tr.best is None or dist < tr.best - CLOSER:
        tr.best, tr.since = dist, view.t
    elif view.t - tr.since >= STOP_S:
        return 'failed', 'stopped short at (%d, %d)' % _mean(alive)
    return None, ''
