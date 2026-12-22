"""plan.py: the book of standing orders: the order list, the rules switched on, their claims and what to send now.

Pure: no daemon, no game, no threads (the caller holds a lock). The caller reads the match into a View, calls
tick(), sends each Send through the normal order path and gives the reply to answered(). Orders that passed the list
by (a direct order) are told with direct(). Behaviour: docs/standing-orders.md, sections 5 and 6; when an order is
done or failed: planstates.py; entries and replies: planwords.py.

The caller answers every Send, a failed dispatch included, and holds its lock from tick to the last answered of
that tick or not at all (direct() may come in between).

A rule is called as rule(view, ask, settings, memo) -> Said. memo is its own dict for the match; memo['replies']
holds (want, kind) for what was answered since its last call, kind 'ok' or what classify() says. Units a rule must
leave alone carry 'taken' in its view.
"""
import math
from dataclasses import dataclass, field, replace

import planstates
from ordertables import RES_NAMES
from orderwords import WHY
from planwords import (NONE_OFFERS, PASSING, RETRY, WITHIN_S, building_gone, classify, describe, ids_of,
                       read_entry, verb_of)

DIRECT_S = 30.0                 # rules leave a directly ordered unit alone this long
SPOTS = 3                       # building spots tried
KINDS = {'build': 'building', 'train': 'unit', 'research': 'technology'}     # what each verb's name names
BUDGET = 'budget'               # the rule that only holds money back from the others

class ViewError(RuntimeError):
    """The match could not be read; the text says why in a few words. An Ask raises it for an answer it cannot read:
    what was asking changes nothing and tries again at the next tick."""


@dataclass
class View:                     # one read of the match: what it holds is read, or there is no View
    t: float
    frame: int
    paused: bool
    me: int                     # your player, from 1
    age: str
    age_index: int
    treasury: dict              # food timber wealth knowledge metal oil
    per_min: dict               # {} while unknown
    pop: int
    pop_cap: int
    techs: dict                 # line name -> level
    units: list                 # {id, type, type_index, x, y, military, hurt, idle, orders}; also inside
                                # (garrisoned), gathers (a resource) and group (the named group it is in)
    buildings: list             # {id, type, type_index, x, y, city, built, queued, hp}
    cities: list                # {index, name, tx, ty, radius}
    goods: list
    caravan_max: int | None     # None while unknown
    enemies: list               # what the player may see: {who, id, type, x, y, military}
    events: list                # new since the last view: events.FIELDS plus 'name' (of the type; for 'tech'
                                # the technology's as a report says it)


@dataclass
class Want:                     # one order a rule or the list would send
    args: dict                  # op_order's arguments, or op_army's with army=True
    cost: dict                  # resource -> amount, {} when free
    text: str


@dataclass
class Said:                     # what a rule answers each tick
    wants: list = field(default_factory=list)
    word: str = ''              # its state for the report
    stuck: str = ''             # why it cannot act
    saves: bool = False         # what it cannot pay yet is kept back for it
    wake: str = ''              # why the agent should be woken


@dataclass
class Send:
    owner: object               # an order's number or a rule's name
    want: Want
    undo: bool = False


@dataclass
class Order:
    number: int
    args: dict
    text: str
    after: int = None
    within: float = WITHIN_S
    state: str = 'waiting'      # waiting, under way, done, failed, dropped
    why: str = ''
    waited: float = 0.0         # game seconds spent waiting to start
    clock: float = None         # the last tick that counted into waited
    pending: bool = False       # sent, not yet answered
    index: int = None           # the type's index, None when the game could not tell
    into: list = None           # the buildings that will queue it
    spot: tuple = None          # the tile it was sent to build at
    sent: int = 0               # its place among the sends: of two orders the later one has the units
    named: set = field(default_factory=set)         # the ids it was last sent for, empty when not plain ids
    lost: set = field(default_factory=set)          # units taken from it while it was on its way
    lost_by: object = None      # the later order that took them, None for a direct order
    undo_on_reply: bool = False
    nothing: int = 0
    tried: list = field(default_factory=list)       # building spots found blocked
    claim: dict = None                              # the money kept back for it at the last tick
    track: object = None
    chosen: bool = False        # no ids were named: the engine picked the building it is under way in
    at: str = ''                # that building, as the report names it; '' for a research taken over
    got: int = 0                # units that came before a chosen building was lost
    note: str = ''              # what was lost: a chosen building, or the research it went by


class Ask:
    """What the book and the rules may ask of the game beyond the View."""

    def queueable(self, building_id):
        """[{name, type, kind, ok, why, cost}] for one of your buildings. kind: 'unit', 'tech' or 'upgrade' (the
        research of a line's next unit: its type is that unit's, and training it is not what it does)."""
        raise NotImplementedError

    def menu(self):
        """[{name, type, ok, why, cost}]: what Citizens can build."""
        raise NotImplementedError

    def site(self, name, city_index, outside=False, skip=()):
        """A tile (x, y) for the building, or None."""
        raise NotImplementedError

    def price(self, name, verb):
        """{resource: amount} of the next one; None when the name is no one type for the verb."""
        raise NotImplementedError

    def research(self, name):
        """The technology's own state: 'done', 'under way' (in a queue of yours), 'open', or None when unread."""
        raise NotImplementedError

    def resolve(self, name, verb):
        """The type index the order tool takes the name for in an order of this verb (build: a building, train: a unit,
        research: a technology), or None."""
        raise NotImplementedError


class _TickAsk:
    """An Ask for one tick: each building is asked once what it offers, and sites also skip the tiles builds have
    claimed but the game does not show yet."""

    def __init__(self, ask, claimed):
        self._ask, self._claimed, self._offers = ask, claimed, {}

    def __getattr__(self, name):
        return getattr(self._ask, name)

    def site(self, name, city_index, outside=False, skip=()):
        return self._ask.site(name, city_index, outside, skip=tuple(skip) + tuple(self._claimed()))

    def queueable(self, building_id):
        if building_id not in self._offers:
            try:
                self._offers[building_id] = self._ask.queueable(building_id)
            except ViewError as e:
                self._offers[building_id] = e
        if isinstance(self._offers[building_id], ViewError):
            raise self._offers[building_id]
        return self._offers[building_id]


class _Failed(Exception):
    """An order that cannot start, ever."""


def _short(cost, have):
    """'short 6 timber' for what `have` cannot cover, '' when it covers it."""
    lack = ['%d %s' % (math.ceil(v - max(have.get(r, 0), 0)), r) for r, v in cost.items() if v > max(have.get(r, 0), 0)]
    return 'short ' + ', '.join(lack) if lack else ''


def _spend(have, cost):
    for r, v in cost.items():
        have[r] = have.get(r, 0) - v


def _builders(view, tile, taken):
    """Citizens for a build nobody was named for: 1 to 2 idle ones, else those gathering what is most plentiful."""
    free = [u for u in view.units if u['type'] == 'Citizen' and u['id'] not in taken]
    pool = [u for u in free if u.get('idle')]
    if not pool:
        most = max(RES_NAMES, key=lambda r: view.treasury.get(r, 0))
        pool = [u for u in free if u.get('gathers') == most] or free
    pool = sorted(pool, key=lambda u: math.dist((u['x'], u['y']), tile))
    return [u['id'] for u in pool[:2]]


def _price(ask, args, verb):
    price = ask.price(args.get('type'), verb)
    if price is None:               # no cost is known: it must not go out as if it were free
        raise _Failed('no one %s type is called %s' % (KINDS[verb], args.get('type')))
    return price


def _researched(args, index):
    """What two research orders for one technology share."""
    return str(args.get('type')).strip().lower() if index is None else index


def _looking(o, reason=''):
    """Why an order that has lost something waits."""
    if not o.note:
        return reason
    return o.note + ', looking for another' + ('' if reason in ('', NONE_OFFERS) else '; ' + reason)


def _city(view, city):
    for c in view.cities:
        if str(city).lower() in (str(c['index']), str(c['name']).lower()):
            return c['index']
    raise _Failed('no city of yours is called %s' % city)


class Book:
    def __init__(self, rules):
        self._rules = rules
        self.orders = []
        self.rules_on = {}              # name -> settings, in the order sent
        self.claims = []                # (who it is kept for, cost)
        self.said = {}                  # name -> its last Said
        self.held = False
        self.held_by_person = False
        self._number = 0
        self._sends = 0                 # sends of list orders so far
        self._memo = {}
        self._kept_claims = {}          # rule -> what it kept back at its last run
        self._picked = {}               # building id -> orders queued in it this tick
        self._researching = set()       # technologies sent for this tick
        self._direct = {}               # unit id -> game time it was last ordered directly
        self._undo = []                 # tracks of dropped orders still to take back: (number, Track)
        self._wakes = []
        self._by_events = False         # training events have been seen to arrive
        self._ask = None                # the last tick's
        self._used_sites = set()        # buildings that are some build's
        self._rule_spots = {}           # tile a rule sent a build to -> game time

    def _rule(self, name):
        """The rule's function, or None when there is no such rule."""
        return self._rules.get(name)

    def _find(self, number):
        return next((o for o in self.orders if o.number == number), None)

    def take_wakes(self):
        wakes, self._wakes = self._wakes, []
        return wakes

    # -- what the agent changes -----------------------------------------------------------------------------------
    def change(self, rules=None, orders=None, drop=None, undo=False, first=None, hold=None, by_person=False):
        """Apply a `plan` call's changes; one line for each entry refused, the good ones go in."""
        refused = []
        if hold is not None:
            if hold:
                self.held, self.held_by_person = True, self.held_by_person or by_person
            elif self.held_by_person and not by_person:
                refused.append('hold: the person holds the orders; only the person can release them')
            else:
                self.held = self.held_by_person = False
        for what in drop or ():
            refused += self._drop(what, undo)
        for entry in rules or ():
            refused += self._add_rule(entry)
        for i, entry in enumerate(orders or (), 1):
            why = self._add_order(entry)
            if why:
                refused.append('order entry %d not added: %s' % (i, why))
        moved = []
        for number in first or ():
            o = self._find(number)
            if o is None:
                refused.append('first: there is no order %s' % number)
            elif o not in moved:
                moved.append(o)
        self.orders = moved + [o for o in self.orders if o not in moved]
        return refused

    def _add_rule(self, entry):
        settings = dict(entry) if isinstance(entry, dict) else {}
        name = settings.pop('rule', None)
        if name == BUDGET:
            keep = settings.get('keep', {})
            if set(settings) - {'keep'} or not isinstance(keep, dict) or set(keep) - set(RES_NAMES) or \
                    not all(isinstance(v, (int, float)) for v in keep.values()):
                return ['rule budget: keep is {resource: amount} of %s' % ', '.join(RES_NAMES)]
        elif self._rule(name) is None:
            return ['rule %s: there is no such rule' % name]
        self.rules_on[name] = settings
        return []

    def _add_order(self, entry):
        """None when the entry went in, else why not."""
        args, after, within, why = read_entry(entry)
        if why:
            return why
        if after == 'last':
            if not self._number:
                return 'after "last": there is no order before this one'
            after = self._number
        elif after is not None and self._find(after) is None:
            return 'after: there is no order %s' % after
        self._number += 1
        self.orders.append(Order(self._number, args, describe(args), after, within))
        return None

    def _drop(self, what, undo):
        if what == 'orders':
            for o in self.orders:
                self._drop_order(o, undo)
            return []
        if isinstance(what, str) and not what.isdigit():
            if what not in self.rules_on:
                return ['drop: rule %s is not on' % what]
            del self.rules_on[what]
            self.said.pop(what, None)
            self._memo.pop(what, None)
            self._kept_claims.pop(what, None)
            return []
        o = self._find(int(what))
        if o is None or o.state not in ('waiting', 'under way'):
            return ['drop: there is no open order %s' % what]
        self._drop_order(o, undo)
        return []

    def _drop_order(self, o, undo):
        if o.state not in ('waiting', 'under way'):
            return
        if undo and o.track:
            self._undo.append((o.number, o.track))
        o.undo_on_reply = undo and o.pending
        o.state, o.why, o.track = 'dropped', '', None

    # -- units taken ----------------------------------------------------------------------------------------------
    def direct(self, ids, t, number=None):
        """Units ordered past the list at game time t (number: by that later order of the list)."""
        if number is None:
            self._direct.update((i, t) for i in ids)
        self._take(set(ids), number)

    def _take(self, ids, number, sent=None):
        """Take units from the other orders. sent: the taker's place among the sends; an order sent after it keeps
        them. None: a direct order, which came after everything sent."""
        for o in self.orders:
            if sent is not None and o.sent > sent:
                continue
            if o.pending and o.number != number:
                o.lost |= ids
                if not o.named or o.named & ids:
                    o.lost_by = number
            if o.state == 'under way' and o.number != number and o.track and o.track.units & ids:
                o.track.units -= ids
                if not o.track.units:
                    self._replaced(o, number)

    def _taken(self, t):
        """Units a rule may not take."""
        taken = {i for i, at in self._direct.items() if t - at < DIRECT_S}
        for o in self.orders:
            if o.state == 'under way' and o.track:
                taken |= o.track.units
        return taken

    # -- the tick -------------------------------------------------------------------------------------------------
    @staticmethod
    def _end(o, state, why=''):
        o.state, o.why, o.track, o.pending = state, why, None, False

    def _replaced(self, o, number):
        self._end(o, 'failed', 'replaced by %s' % (number or 'a direct order'))

    def _spots(self):
        """Tiles claimed by builds: the list's on their way or under way, and the rules'."""
        spots = [o.spot for o in self.orders if o.pending and o.spot]
        spots += [o.track.goal for o in self.orders if o.track and o.track.kind == 'build']
        return spots + list(self._rule_spots)

    def _judge_one(self, o, view, ask, fresh=False):
        tr = o.track
        try:
            state, why = planstates.judge(tr, view, ask, self._by_events, fresh, self._used_sites)
        except ViewError:
            return None, ''                 # it stays as it is until the game can be asked
        if tr.site is not None:
            self._used_sites.add(tr.site)
        if state == 'failed' and o.chosen:
            # a research taken over has no building of its own: it stopped with one if one of yours is gone,
            # else it was cancelled, which stands
            stopped = why == planstates.CANCELLED and not tr.queued and tr.old - {b['id'] for b in view.buildings}
            if why == planstates.LOST or stopped:
                self._look_again(o, '%s was lost' % o.at if why == planstates.LOST else 'the research stopped', tr.have)
                o.waited = 0.0              # it was under way: `within` starts anew
                return None, ''
        if state:
            self._end(o, state, why)
        return state, why

    @staticmethod
    def _look_again(o, lost, have=0):
        """An order whose building the engine picked goes back to waiting, for what has not come yet. lost: what it
        lost; have: the units that came."""
        o.got += have
        o.note = lost
        o.state, o.why, o.track, o.chosen, o.at = 'waiting', _looking(o), None, False, ''
        o.clock, o.nothing = None, 0

    def _under_way(self):
        return sorted((o for o in self.orders if o.state == 'under way' and o.track), key=lambda o: o.number)

    def _judge(self, view, ask):
        running = self._under_way()
        self._by_events = planstates.feed([o.track for o in running], view) or self._by_events
        for o in running:
            self._judge_one(o, view, ask)

    def tick(self, view, ask):
        """[Send] for this view. The list comes first, from the top; then the rules, as the agent sent them."""
        self._ask = ask
        self._judge(view, ask)
        self._rule_spots = {k: at for k, at in self._rule_spots.items() if view.t - at < planstates.STOP_S}
        ask = _TickAsk(ask, self._spots)
        self.claims = []
        self._picked, self._researching = {}, set()
        if self.held:
            for o in self.orders:
                o.clock = None
            return []
        have = {r: view.treasury.get(r, 0) for r in RES_NAMES}
        sends = self._take_back(view)
        taken = self._taken(view.t)
        for o in list(self.orders):
            if o.state == 'waiting' and not o.pending:
                self._start(o, view, ask, have, taken, sends)
        self._run_rules(view, ask, have, taken, sends)
        return sends

    def _take_back(self, view):
        """The sends that undo dropped orders: halt the units, take what was queued out for the refund."""
        sends = []
        buildings = {b['id']: b for b in view.buildings}
        for number, tr in self._undo:
            text = 'undo of order %d' % number
            if tr.units:
                sends.append(Send(number, Want({'verb': 'halt', 'ids': sorted(tr.units)}, {}, text), True))
            left = tr.got
            for b, n in tr.queued.items():
                out = min(left, n)          # what already came out is not in the queue any more
                left -= out
                queued = (buildings.get(b) or {}).get('queued') or 0
                for k in range(min(n - out, queued)):
                    args = {'verb': 'unqueue', 'ids': [b], 'slot': queued - 1 - k}
                    sends.append(Send(number, Want(args, {}, text), True))
        self._undo = []
        return sends

    def _start(self, o, view, ask, have, taken, sends):
        if o.after is not None:
            first = self._find(o.after)
            if first.state in ('failed', 'dropped'):
                return self._end(o, 'failed', 'order %d %s' % (first.number, first.state))
            if first.state != 'done':
                o.why, o.clock = 'after order %d' % first.number, None
                return
        if o.clock is not None:
            o.waited += view.t - o.clock
        o.clock = view.t
        try:
            args, cost, reason = self._prepare(o, view, ask, taken)
        except _Failed as e:
            return self._end(o, 'failed', str(e))
        except ViewError:
            if o.claim:                     # what was kept for it stays kept
                self.claims.append(('%s (order %d)' % (o.text, o.number), o.claim))
                _spend(have, o.claim)
            return
        o.claim = None
        if args is None:            # another queue of yours is researching it: that is this order under way
            o.chosen = True
            return self._under(o, o.args, [], view)
        money = '' if reason else _short(cost, have)
        reason = reason or money
        if reason and o.waited >= o.within:
            return self._end(o, 'failed', 'not started in %g s: %s' % (o.within, reason))
        if reason:
            o.why = _looking(o, reason)
            if money:
                o.claim = cost
                self.claims.append(('%s (order %d)' % (o.text, o.number), cost))
                _spend(have, cost)
            return
        _spend(have, cost)
        o.pending, o.why, o.lost, o.lost_by = True, _looking(o), set(), None
        self._sends += 1
        o.sent, o.named = self._sends, set(ids_of(args) or ())
        o.spot = (args['x'], args['y']) if verb_of(args) == 'build' and args.get('x') is not None else None
        taken.update(ids_of(args) or ())
        verb = '' if args.get('army') else verb_of(args)
        if verb in ('train', 'research'):
            o.chosen = not o.args.get('ids')
            if o.chosen:
                o.at = next('%s #%d' % (b['type'], b['id']) for b in view.buildings if b['id'] == args['ids'][0])
            count = int(args.get('count') or 1) if verb == 'train' else 1
            for b in o.into if verb == 'train' else o.named:
                self._picked[b] = self._picked.get(b, 0) + count
            if verb == 'research':
                self._researching.add(_researched(args, o.index))
        sends.append(Send(o.number, Want(args, cost, o.text)))

    def _prepare(self, o, view, ask, taken):
        """(args to send, their cost, why it cannot go yet apart from money). args None: nothing is to be sent, the
        order is under way as it is."""
        args, verb, cost = dict(o.args), verb_of(o.args), {}
        if not args.get('army') and verb in ('train', 'research') and not args.get('ids'):
            return self._find_building(o, args, view, ask)
        ids = ids_of(args)
        if ids:
            there = {x['id'] for x in view.units} | {x['id'] for x in view.buildings}
            live = [i for i in ids if i in there]
            if not live:
                raise _Failed('%s is gone' % ' '.join('#%d' % i for i in ids))
            args['ids'] = ids = live
        queues = {}
        if not args.get('army') and verb in ('build', 'train', 'research'):
            o.index = ask.resolve(args.get('type'), verb)
            count = 1
            if verb in ('train', 'research') and ids:
                queues = self._queue_entries(args, ids, o.index, ask)
            if verb == 'train':
                unbuilt = {b['id'] for b in view.buildings if b.get('built') is False}
                o.into = [b for b, q in queues.items()     # offering it now, or only short of money
                          if b not in unbuilt and q and (q['ok'] or q['why'] == WHY['pay'])]
                count = int(args.get('count') or 1) * max(len(o.into), 1)     # each building queues the count
            price = _price(ask, args, verb)
            cost = {r: v * count for r, v in price.items()}
        if verb == 'build':
            if args.get('x') is None and args.get('city') is not None:
                spot = ask.site(args.get('type'), _city(view, args.pop('city')), False, skip=tuple(o.tried))
                if spot is None and o.tried:
                    raise _Failed('site blocked (%d spots tried)' % len(o.tried))
                if spot is None:
                    return args, cost, 'no free site'
                args['x'], args['y'] = spot
            args.pop('city', None)
            if not args.get('ids') and args.get('x') is not None:
                args['ids'] = _builders(view, (args['x'], args['y']), taken)
                if not args['ids']:
                    return args, cost, 'no Citizen free'
        elif verb == 'train' and view.pop >= view.pop_cap:
            return args, cost, 'population limit (%d of %d)' % (view.pop, view.pop_cap)
        if verb in ('train', 'research') and ids:
            whys = {b: q['why'] if q and not q['ok'] else None for b, q in queues.items()}
            return args, cost, self._cannot_queue(args, ids, view, whys)
        return args, cost, ''

    def _find_building(self, o, args, view, ask):
        """_prepare for a train or research that names no ids: the finished building that offers the thing and has the
        shortest queue, the lowest id on a tie."""
        verb = verb_of(args)
        o.index = ask.resolve(args.get('type'), verb)
        price = _price(ask, args, verb)
        count = 1
        if verb == 'research':
            state = ask.research(args.get('type'))
            if state == 'under way' or (state == 'done' and o.note):
                return None, {}, ''
            if state == 'done':
                raise _Failed('%s: %s' % (args.get('type'), WHY['researched']))
        else:
            count = int(args.get('count') or 1) - o.got
            if o.got:
                args['count'] = count
        cost = {r: v * count for r, v in price.items()}
        if verb == 'research' and _researched(args, o.index) in self._researching:
            return args, cost, WHY['researching']
        if verb == 'train' and view.pop >= view.pop_cap:
            return args, cost, 'population limit (%d of %d)' % (view.pop, view.pop_cap)
        queued = {b['id']: b.get('queued') or 0 for b in view.buildings if b.get('built') is not False}
        entries = self._offers(args, view, queued, o.index, ask)
        offering = [b for b, q in entries.items() if q and (q['ok'] or q['why'] in PASSING) and
                    (verb == 'train' or q.get('kind') != 'unit')]
        if not offering:
            return args, cost, NONE_OFFERS
        room = [b for b in offering if entries[b]['why'] != WHY['full']]
        if not room:
            return args, cost, WHY['full']
        building = min(room, key=lambda b: (queued[b] + self._picked.get(b, 0), b))
        args['ids'], o.into = [building], [building]
        return args, cost, ''

    def _offers(self, args, view, ids, index, ask):
        """_queue_entries of the finished buildings `ids`, asking one of each type first and its fellows only when
        that one lists the thing at all. A building that cannot be read is left out; ViewError when none can."""
        kinds, entries, unread = {}, {}, None
        for b in sorted((b for b in view.buildings if b['id'] in ids), key=lambda b: b['id']):
            kinds.setdefault(b['type'], []).append(b['id'])
        for fellows in kinds.values():
            listed = None                   # not known until one of the type is read
            for b in fellows:
                if listed is False:
                    break
                try:
                    found = self._queue_entries(args, [b], index, ask)
                except ViewError as e:
                    unread = e
                    continue
                entries.update(found)
                if listed is None:
                    listed = found[b] is not None
        if unread and not entries:
            raise unread
        return entries

    @staticmethod
    def _queue_entries(args, ids, index, ask):
        """{building: what queueable says of the type there, None when it does not offer it}."""
        name = str(args.get('type')).lower()
        train = verb_of(args) == 'train'

        def entry(building):
            found = [q for q in ask.queueable(building)
                     if (q.get('type') == index if index is not None else q['name'].lower() == name)]
            if not train:           # a unit of the name is not its research
                return next((q for q in found if q.get('kind') != 'unit'), next(iter(found), None))
            # an upgrade to the unit is not the unit: a building offering only that does not have it yet
            unit = next((q for q in found if q.get('kind') != 'upgrade'), None)
            return unit or (dict(found[0], ok=False, why=WHY['avail']) if found else None)
        return {b: entry(b) for b in ids}

    @staticmethod
    def _cannot_queue(args, ids, view, whys):
        """Why none of the buildings can queue it now, when the reason is not money."""
        named = [b for b in view.buildings if b['id'] in ids]
        if named and all(b.get('built') is False for b in named):
            return WHY['building']
        for final in (WHY['avail'], WHY['researched']):
            if all(w == final for w in whys.values()):
                raise _Failed('%s: %s' % (args.get('type'), final))
        return WHY['full'] if all(w == WHY['full'] for w in whys.values()) else ''

    def _run_rules(self, view, ask, have, taken, sends):
        keep = self.rules_on.get(BUDGET, {}).get('keep', {})
        units = {u['id'] for u in view.units}
        for name, settings in list(self.rules_on.items()):
            if name == BUDGET:
                continue
            memo = self._memo.setdefault(name, {})
            seen = replace(view, units=[dict(u, taken=True) if u['id'] in taken else u for u in view.units])
            try:
                said = self._rule(name)(seen, ask, settings, memo)
            except ViewError:               # skipped this tick: it stays on, with its replies and what it kept back
                for claim in self._kept_claims.get(name, ()):
                    self.claims.append(claim)
                    _spend(have, claim[1])
                continue
            except Exception as e:          # one broken rule must not stop the others
                del self.rules_on[name]
                self.said.pop(name, None)
                self._memo.pop(name, None)
                self._kept_claims.pop(name, None)
                self._wakes.append('rule %s switched off: %s: %s' % (name, type(e).__name__, e))
                continue
            memo.pop('replies', None)
            kept = self._kept_claims[name] = []
            self.said[name] = said
            if said.wake:
                self._wakes.append(said.wake)
            for want in said.wants:
                ids = ids_of(want.args)
                if ids and taken.intersection(ids):
                    ids = [i for i in ids if i not in taken]
                    if not ids:
                        continue
                    want = replace(want, args=dict(want.args, ids=ids))
                tile = None
                if verb_of(want.args) == 'build' and want.args.get('x') is not None:
                    tile = (want.args['x'], want.args['y'])
                    if tile in self._spots():
                        continue
                if _short(want.cost, {r: have[r] - keep.get(r, 0) for r in have}):
                    if said.saves:
                        kept.append(('%s (rule %s)' % (want.text, name), want.cost))
                        self.claims.append(kept[-1])
                        _spend(have, want.cost)
                    continue
                _spend(have, want.cost)
                taken.update(units.intersection(ids or ()))
                if tile:
                    self._rule_spots[tile] = view.t
                sends.append(Send(name, want))

    # -- what came back -------------------------------------------------------------------------------------------
    def answered(self, send, reply, view):
        """The dispatch reply to a Send: {'ok', 'data': {'lines', 'sent'}} or {'ok': False, 'error'}."""
        if send.undo:
            return
        data = reply.get('data') or {}
        if reply.get('ok'):
            text = next((line for line in data.get('lines', ()) if line.startswith('the engine:') and
                         classify(line) == 'nothing'), '')
            kind = 'nothing' if text else 'ok'
        else:
            text = str(reply.get('error', '')).removeprefix('refused: ')
            kind = classify(text)
        args = send.want.args
        if isinstance(send.owner, str):
            if kind != 'ok' and verb_of(args) == 'build':
                self._rule_spots.pop((args.get('x'), args.get('y')), None)
            if send.owner in self.rules_on:
                self._memo.setdefault(send.owner, {}).setdefault('replies', []).append((send.want, kind))
            return
        o = self._find(send.owner)
        if o is None:
            return
        o.pending = False
        if o.state == 'dropped' and o.undo_on_reply and kind == 'ok':
            track = planstates.begin(args, self._sent(data, args), view, o.index, o.into)
            if track:
                track.units -= o.lost
                self._undo.append((o.number, track))
        if o.state != 'waiting':
            return                          # dropped while it was on its way
        if kind == 'ok':
            self._under(o, args, self._sent(data, args), view)
        elif kind == 'final' and o.chosen and verb_of(args) in ('train', 'research') and building_gone(text):
            self._look_again(o, '%s was lost' % o.at)
        elif kind == 'final':
            self._end(o, 'failed', text)
        elif kind == 'blocked' and (o.args.get('city') is None or o.args.get('x') is not None):
            self._end(o, 'failed', text)
        else:
            self._again(o, kind, text, args)

    @staticmethod
    def _sent(data, args):
        return list(data.get('sent') or ids_of(args) or ())

    def _under(self, o, args, sent, view):
        self._take(set(sent), o.number, o.sent)
        o.state, o.why = 'under way', ''
        if o.note:
            o.why = '%s, now %s' % (o.note, 'at ' + o.at if o.at else 'in another queue')
        o.track = planstates.begin(args, sent, view, o.index, o.into)
        if o.track is None:
            return self._end(o, 'done')
        if o.track.units:
            o.track.units -= o.lost
            if not o.track.units:
                self._replaced(o, o.lost_by)

    def _again(self, o, kind, text, args):
        """A reply that makes the order wait and go out again, unless it has had its tries or its time."""
        if kind == 'nothing':
            o.nothing += 1
            if o.nothing > 1:
                return self._end(o, 'failed', 'the game did nothing, reason not known')
            text = 'the game did nothing'
        elif kind == 'blocked':
            o.tried.append((args['x'], args['y']))
            if len(o.tried) >= SPOTS:
                return self._end(o, 'failed', 'site blocked (%d spots tried)' % len(o.tried))
        o.why = _looking(o, text)
        if o.waited >= o.within:
            self._end(o, 'failed', 'not started in %g s: %s' % (o.within, text))

    def resync(self, view, ask=None):
        """Check every open order against a fresh read, with no trust in what events or clocks said: what changed.
        ask: for the technologies' state; the last tick's when not given."""
        changed, ask = [], ask or self._ask
        there = {x['id'] for x in view.units} | {x['id'] for x in view.buildings}
        for o in self.orders:
            o.clock, o.pending = None, False
            state, why = None, ''
            if o.state == 'under way' and o.track:
                planstates.restart(o.track, view)
                state, why = self._judge_one(o, view, ask, fresh=True)
            elif o.state == 'waiting':
                ids = ids_of(o.args)
                if ids and not there.intersection(ids):
                    state, why = 'failed', '%s is gone' % ' '.join('#%d' % i for i in ids)
                    self._end(o, state, why)
            if state:
                changed.append('order %d was already done' % o.number if state == 'done' else
                               'order %d failed: %s' % (o.number, why))
        return changed
