"""plan.py: the book of standing orders: the order list, the rules switched on, their claims and what to send now.

Pure: no daemon, no game, no threads (the caller holds a lock). The caller reads the match into a View, calls
tick(), sends each Send through the normal order path and gives the reply to answered(). Orders that passed the list
by (a direct order) are told with direct(). Behaviour: docs/standing-orders.md, sections 5 and 6; when an order is
done or failed: planstates.py; entries and replies: planwords.py.

A rule is called as rule(view, ask, settings, memo) -> Said. memo is its own dict for the match; memo['replies']
holds (want, kind) for what was answered since its last call, kind 'ok' or what classify() says. Units a rule must
leave alone carry 'taken' in its view.
"""
import math
from dataclasses import dataclass, field, replace

import planstates
from ordertables import RES_NAMES
from orderwords import WHY
from planwords import RETRY, WITHIN_S, classify, describe, ids_of, read_entry, verb_of

DIRECT_S = 30.0                 # rules leave a directly ordered unit alone this long
SPOTS = 3                       # building spots tried
BUDGET = 'budget'               # the rule that only holds money back from the others

@dataclass
class View:                     # one read of the match
    t: float
    frame: int
    paused: bool
    me: int                     # your player, from 1
    age: str
    age_index: int
    treasury: dict              # food timber wealth knowledge metal oil
    per_min: dict
    pop: int
    pop_cap: int
    techs: dict                 # line name -> level
    units: list                 # {id, type, type_index, x, y, military, hurt, idle, orders}
    buildings: list             # {id, type, type_index, x, y, city, built, queued, hp}
    cities: list                # {index, name, tx, ty, radius}
    goods: list
    caravan_max: int | None
    enemies: list               # what the player may see: {who, id, type, x, y, military}
    events: list                # new since the last view: events.FIELDS plus 'name'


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
    refused: str = ''           # the last reply that made it wait
    nothing: int = 0
    tried: list = field(default_factory=list)       # building spots found blocked
    track: object = None


class Ask:
    """What the book and the rules may ask of the game beyond the View."""

    def queueable(self, building_id):
        """[{name, type, kind, ok, why, cost}] for one of your buildings."""
        raise NotImplementedError

    def menu(self):
        """[{name, type, ok, why, cost}]: what Citizens can build."""
        raise NotImplementedError

    def site(self, name, city_index, outside=False, skip=()):
        """A tile (x, y) for the building, or None."""
        raise NotImplementedError

    def price(self, name):
        """{resource: amount} of the next one."""
        raise NotImplementedError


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
        self._memo = {}
        self._direct = {}               # unit id -> game time it was last ordered directly
        self._undo = []                 # tracks of dropped orders still to take back: (number, Track)
        self._wakes = []
        self._by_events = False         # training events have been seen to arrive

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
        o.state, o.why, o.track = 'dropped', '', None

    # -- units taken ----------------------------------------------------------------------------------------------
    def direct(self, ids, t, number=None):
        """Units ordered past the list at game time t (number: by that later order of the list)."""
        if number is None:
            self._direct.update((i, t) for i in ids)
        self._take(set(ids), number)

    def _take(self, ids, number):
        for o in self.orders:
            if o.state == 'under way' and o.number != number and o.track and o.track.units & ids:
                o.track.units -= ids
                if not o.track.units:
                    self._end(o, 'failed', 'replaced by %s' % (number or 'a direct order'))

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

    def _under_way(self):
        return sorted((o for o in self.orders if o.state == 'under way' and o.track), key=lambda o: o.number)

    def _judge(self, view):
        running = self._under_way()
        self._by_events = planstates.feed([o.track for o in running], view) or self._by_events
        for o in running:
            state, why = planstates.judge(o.track, view, self._by_events)
            if state:
                self._end(o, state, why)

    def tick(self, view, ask):
        """[Send] for this view. The list comes first, from the top; then the rules, as the agent sent them."""
        self._judge(view)
        self.claims = []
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
        money = '' if reason else _short(cost, have)
        reason = reason or money
        if o.waited >= o.within and (reason or o.refused):
            return self._end(o, 'failed', 'not started in %g s: %s' % (o.within, reason or o.refused))
        if reason:
            o.why = reason
            if money:
                self.claims.append(('%s (order %d)' % (o.text, o.number), cost))
                _spend(have, cost)
            return
        _spend(have, cost)
        o.pending, o.why = True, ''
        taken.update(ids_of(args) or ())
        sends.append(Send(o.number, Want(args, cost, o.text)))

    def _prepare(self, o, view, ask, taken):
        """(args to send, their cost, why it cannot go yet apart from money)."""
        args, verb, cost = dict(o.args), verb_of(o.args), {}
        ids = ids_of(args)
        if ids:
            there = {x['id'] for x in view.units} | {x['id'] for x in view.buildings}
            live = [i for i in ids if i in there]
            if not live:
                raise _Failed('%s is gone' % ' '.join('#%d' % i for i in ids))
            args['ids'] = ids = live
        if not args.get('army') and verb in ('build', 'train', 'research'):
            count = int(args.get('count') or 1) if verb == 'train' else 1
            cost = {r: v * count for r, v in ask.price(args.get('type')).items()}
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
            return args, cost, self._cannot_queue(args, ids, view, ask)
        return args, cost, ''

    @staticmethod
    def _cannot_queue(args, ids, view, ask):
        """Why none of the buildings can queue it now, when the reason is not money."""
        named = [b for b in view.buildings if b['id'] in ids]
        if named and all(b.get('built') is False for b in named):
            return WHY['building']
        name = str(args.get('type')).lower()
        whys = [next((q['why'] for q in ask.queueable(b) if q['name'].lower() == name and not q['ok']), None)
                for b in ids]
        for final in (WHY['avail'], WHY['researched']):
            if all(w == final for w in whys):
                raise _Failed('%s: %s' % (args.get('type'), final))
        return WHY['full'] if all(w == WHY['full'] for w in whys) else ''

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
            except Exception as e:          # one broken rule must not stop the others
                del self.rules_on[name]
                self.said.pop(name, None)
                self._memo.pop(name, None)
                self._wakes.append('rule %s switched off: %s: %s' % (name, type(e).__name__, e))
                continue
            memo.pop('replies', None)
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
                if _short(want.cost, {r: have[r] - keep.get(r, 0) for r in have}):
                    if said.saves:
                        self.claims.append(('%s (rule %s)' % (want.text, name), want.cost))
                        _spend(have, want.cost)
                    continue
                _spend(have, want.cost)
                taken.update(units.intersection(ids or ()))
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
        if isinstance(send.owner, str):
            if send.owner in self.rules_on:
                self._memo.setdefault(send.owner, {}).setdefault('replies', []).append((send.want, kind))
            return
        o = self._find(send.owner)
        if o is None or o.state != 'waiting':
            return                          # dropped while it was on its way
        o.pending = False
        args = send.want.args
        if kind == 'ok':
            sent = list(data.get('sent') or ids_of(args) or ())
            self._take(set(sent), o.number)
            o.state, o.why = 'under way', ''
            o.track = planstates.begin(args, sent, view)
            if o.track is None:
                self._end(o, 'done')
        elif kind == 'nothing':
            o.nothing += 1
            if o.nothing > 1:
                self._end(o, 'failed', 'the game did nothing, reason not known')
            else:
                o.why = o.refused = 'the game did nothing'
        elif kind == 'blocked' and o.args.get('city') is not None and o.args.get('x') is None:
            o.tried.append((args['x'], args['y']))
            o.why = o.refused = text
            if len(o.tried) >= SPOTS:
                self._end(o, 'failed', 'site blocked (%d spots tried)' % len(o.tried))
        elif kind in RETRY:
            o.why = o.refused = text
        else:
            self._end(o, 'failed', text)

    def resync(self, view):
        """Check every open order against a fresh read, with no trust in what events or clocks said: what changed."""
        changed = []
        there = {x['id'] for x in view.units} | {x['id'] for x in view.buildings}
        for o in self.orders:
            o.clock, o.pending = None, False
            state, why = None, ''
            if o.state == 'under way' and o.track:
                state, why = planstates.judge(o.track, view, self._by_events, fresh=True)
                planstates.restart(o.track, view)
            elif o.state == 'waiting':
                ids = ids_of(o.args)
                if ids and not there.intersection(ids):
                    state, why = 'failed', '%s is gone' % ' '.join('#%d' % i for i in ids)
            if state:
                self._end(o, state, why)
                changed.append('order %d was already done' % o.number if state == 'done' else
                               'order %d failed: %s' % (o.number, why))
        return changed
