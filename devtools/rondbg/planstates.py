"""planstates.py: when an order under way is done, or has failed.

Part of the plan book (plan.py). A Track remembers what one sent order needs to be judged by: the units that carry it
out, the buildings it queued in, how things stood when it went out. judge() compares that with a later View.
"""
import math
from dataclasses import dataclass, field

ARRIVED = 5             # tiles: a unit this near its goal is there
SITE_NEAR = 3           # tiles between the tile ordered and the building that appears
STOP_S = 30.0           # game seconds without coming closer
CLOSER = 0.5            # tiles: less than this is not coming closer
CANCEL_S = 3.0          # an empty queue this long without the result: cancelled


@dataclass
class Track:
    kind: str                                       # build train research move attack garrison
    type: str = ''                                  # lower case
    units: set = field(default_factory=set)         # the units carrying it out
    queued: dict = field(default_factory=dict)      # building -> how many were queued in it
    before: dict = field(default_factory=dict)      # building -> queue length when it went out
    old: set = field(default_factory=set)           # building ids there were before a build
    goal: tuple = None
    target: tuple = None                            # (player, id)
    count: int = 1
    got: int = 0                                    # what the events have shown so far
    had: int = 0                                    # units of the type when it went out
    levels: tuple = (0, 0)                          # tech levels and age when it went out
    site: int = None
    best: float = None
    since: float = None


def _matches(thing, name):
    return str(thing.get('type', '')).lower() == name


def _levels(view):
    return sum(view.techs.values()), view.age_index


def _spot(thing):
    return thing['x'], thing['y']


def _mean(units):
    return (round(sum(u['x'] for u in units) / len(units)), round(sum(u['y'] for u in units) / len(units)))


def begin(args, sent, view):
    """The Track of an order that just went out to `sent`, or None for one the engine's reply already settles."""
    army = bool(args.get('army'))
    verb = str(args.get('order') if army else args.get('verb')).lower()
    target = args.get('target')
    kind = {'move': 'move', 'attack-to': 'move', 'build': 'build', 'train': 'train', 'research': 'research',
            'garrison': 'garrison', 'attack': 'move' if target is None else 'attack'}.get(verb)
    if kind is None:
        return None
    tr = Track(kind, type=str(args.get('type') or '').lower())
    if args.get('x') is not None and args.get('y') is not None:
        tr.goal = (args['x'], args['y'])
    if kind in ('train', 'research'):
        tr.count = int(args.get('count') or 1) if kind == 'train' else 1
        each, rest = divmod(tr.count, max(len(sent), 1))
        tr.queued = {b: each + (i < rest) for i, b in enumerate(sent)}
        tr.before = {b['id']: b.get('queued') or 0 for b in view.buildings if b['id'] in tr.queued}
        tr.had = sum(1 for u in view.units if _matches(u, tr.type))
        tr.levels = _levels(view)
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
    """The stopped-short and cancelled clocks start again from this view."""
    tr.best, tr.since = None, None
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
        name = str(e.get('name', '')).lower()
        trained = trained or (kind == 'trained' and own)
        for tr in tracks:
            if tr.kind == 'train' and kind == 'trained' and own:
                hit = e.get('b') in tr.queued and name == tr.type and tr.got < tr.count
            elif tr.kind == 'research' and kind == 'tech' and own:
                hit = e.get('b') == 1 and name == tr.type and not tr.got
            elif tr.kind == 'attack' and kind in ('died', 'swapped'):
                hit = (e.get('who', -1) + 1, e.get('id')) == tr.target and not tr.got
            else:
                hit = False
            if hit:
                tr.got += 1
                if tr.kind != 'attack':         # one unit or tech is one order's; a target's end is everyone's
                    break
    return trained


def judge(tr, view, by_events=True, fresh=False):
    """('done', ''), ('failed', why) or (None, ''). by_events: training events arrive, so units are counted by
    them. fresh: events were lost and nothing is waited for (a resync)."""
    buildings = {b['id']: b for b in view.buildings}
    if tr.kind == 'build':
        return _judge_build(tr, view)
    if tr.kind == 'train':
        rise = sum(1 for u in view.units if _matches(u, tr.type)) - tr.had
        have = tr.got if by_events and not fresh else max(tr.got, rise)
        if have >= tr.count:
            return 'done', ''
        return _judge_queue(tr, view, buildings, 'the training was cancelled', fresh)
    if tr.kind == 'research':
        if tr.got:
            return 'done', ''
        now, raised = _levels(view), False
        if all(b in buildings and (buildings[b].get('queued') or 0) <= tr.before.get(b, 0) for b in tr.queued):
            raised = now[0] > tr.levels[0] or now[1] > tr.levels[1]
        if raised:
            return 'done', ''
        return _judge_queue(tr, view, buildings, 'the research was cancelled', fresh)
    return _judge_march(tr, view, buildings)


def _judge_build(tr, view):
    sites = [b for b in view.buildings if b['id'] not in tr.old and _matches(b, tr.type) and
             max(abs(b['x'] - tr.goal[0]), abs(b['y'] - tr.goal[1])) <= SITE_NEAR]
    if any(b.get('built') is not False for b in sites):
        return 'done', ''
    if sites:
        tr.site = sites[0]['id']
    elif tr.site is not None:
        return 'failed', 'the building was lost'
    if not any(u['id'] in tr.units for u in view.units):
        return 'failed', 'the builders died'
    return None, ''


def _judge_queue(tr, view, buildings, cancelled, fresh):
    """A train or research not yet done: its buildings lost, or their queues left as if it had never been there."""
    live = [b for b in tr.queued if b in buildings]
    if not live:
        return 'failed', 'the building was lost'
    # training: an empty queue; research: a queue no longer than before it (others may still be in it)
    base = tr.before if tr.kind == 'research' else {}
    if any(buildings[b].get('queued') is None or buildings[b]['queued'] > base.get(b, 0) for b in live):
        tr.since = None
        return None, ''
    if tr.since is None:
        tr.since = view.t
    if fresh or view.t - tr.since >= CANCEL_S:
        return 'failed', cancelled
    return None, ''


def _goal(tr, view):
    """Where the units are headed; a target's last seen tile."""
    if tr.target:
        who, oid = tr.target
        own = view.units + view.buildings if who == view.me else []
        for t in own + [e for e in view.enemies if e['who'] == who]:
            if t['id'] == oid:
                tr.goal = _spot(t)
    return tr.goal


def _judge_march(tr, view, buildings):
    if tr.kind == 'attack' and tr.got:
        return 'done', ''
    if tr.kind == 'garrison' and tr.target[1] not in buildings:
        return 'failed', 'the building was lost'
    alive = [u for u in view.units if u['id'] in tr.units]
    if not alive:
        return 'failed', 'the units died'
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
    dist = sum(math.dist(_spot(u), goal) for u in alive) / len(alive)
    if tr.best is None or dist < tr.best - CLOSER:
        tr.best, tr.since = dist, view.t
    elif view.t - tr.since >= STOP_S:
        return 'failed', 'stopped short at (%d, %d)' % _mean(alive)
    return None, ''
