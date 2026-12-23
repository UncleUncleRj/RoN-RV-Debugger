"""plan.py: the book of standing orders: the order list, the rules switched on, their claims and what to send now.

Pure: no daemon, no game, no threads (the caller holds a lock). The caller reads the match into a View, calls
tick(), sends each Send through the normal order path and gives the reply to answered(). Orders that passed the list
by (a direct order) are told with direct(). Behaviour: docs/standing-orders.md, sections 5 and 6; when an order is
done or failed: planstates.py; entries and replies: planwords.py; which building: planpick.py;
which units, by description: planpickunits.py; which are still the same ones: planborn.py;
building sites: plansites.py; pausing and cancelling one: planpause.py; keeping it paused: planstray.py; collecting for
an order that lacks resources: plangoals.py; what a `collect` saved up for the order after it: planreserve.py.

The caller answers every Send, a failed dispatch included, and holds its lock from tick to the last answered of
that tick or not at all: direct() and change() may come in between, and ready() then says what of a Send may still
leave. hold() needs no lock.

A rule is called as rule(view, ask, settings, memo) -> Said. memo is its own dict for the match; memo['replies']
holds (want, kind) for what was answered since its last call, kind 'ok', what classify() says, or 'held' when it was
never sent. Units a rule must leave alone carry 'taken' in its view; view.spoken is what it may not spend, and
view.saving what rules after it keep back. A rule may be a planrule.Rule, which refuses unknown settings. A rule the
agent wrote (plancustom.CustomRule) comes to change() ready made, in the place of its entry, and lives as long as it is
on; it ends itself with RuleOff.
"""
import collections
import contextlib
import math
from dataclasses import dataclass, field, replace

import cityplan
import playcheck
import planborn

import planclaims
import planfight
import plangoal
import planpause
import planneeds
import planpick
import planpickunits
import planreserve
import plansites
import planstates
from ordertables import RES_NAMES
from orderwords import WHY
from planwords import (COLLECT, NONE_OFFERS, PAUSE, PAY_WITHIN_S, SITE_VERBS, WITHIN_S, GoalMean, ViewError,
                       building_gone, classify, describe, ids_of, read_entry, several, target_of, verb_of)
from units import FIRST_BUILDING_ID

DIRECT_S = 30.0                 # rules leave a directly ordered unit alone this long
SPOTS = 3                       # building spots tried
BUDGET = 'budget'               # the rule that only holds money back from the others
# rules that give Citizens work: they may spend what is still saved up for a goal of the list (plangoals.Goals.loose) or
# for a technology of the rule SAVER (Book._far_off), until its last seconds
GROWTH = ('citizens', 'work', 'cities', 'buildings')
SAVER = 'research'
OWN_RULES = 5                   # rules the agent wrote, at most
CREWS, GUARD = 'builders', 'defend'     # the rules whose units the others leave alone


class RuleOff(Exception):
    """A rule raises it to be switched off; the text says why, and wakes the agent."""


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
    units: list                 # {id, type, type_index, x, y, military, hp, max_hp, hurt, idle, orders (their
                                # number), inside, group (the named group it is in)} and what it does (roster.describe): job, at (your
                                # building or None), target ((player, id)), goal (a tile), gathers (a resource),
                                # builds (the site its orders build or repair); since (game seconds) and born (the
                                # engine's own number of the unit: a reused id has another)
    buildings: list             # {id, type, type_index, x, y, city, built, queued, room (for gatherers), hp, percent
                                # (how far a site is; None while unread, and while it is built: planpercent.py)}
    cities: list                # {index, name, tx, ty, radius}
    goods: list
    caravan_max: int | None     # None while unknown
    enemies: list               # what the player may see: {who, id, type, x, y, military}
    events: list                # new since the last view: events.FIELDS plus 'name' (of the type; for 'tech'
                                # the technology's as a report says it)
    # what the game's Wonders page tells every player: each started wonder site (yours from the start)
    wonders: list = field(default_factory=list)     # {who, name (the wonder's), type_index, id, percent}; id is None
                                                    # for another player's site you do not see
    built_wonders: dict = field(default_factory=dict)   # wonder type -> who finished it, None when unread
    nations: dict = field(default_factory=dict)     # player -> nation
    # the sites of others that orders name (Book.sites): (player, id) -> {type, type_index, x, y, built}, None when
    # seen to be gone; absent: not known
    ally_sites: dict = field(default_factory=dict)
    # for a rule's view: what it may not spend (orders, earlier rules and the budget speak for it), and what rules
    # after it keep back
    spoken: dict = field(default_factory=dict)
    saving: dict = field(default_factory=dict)
    claimed: set = field(default_factory=set)       # technologies (names, type indices) others have on the way
    training: set = field(default_factory=set)      # unit type indices the list's open train orders name
    listed_sites: set = field(default_factory=set)  # ids of the sites orders of the list are on
    pop_raised: bool = False                        # a rule or an order of the list raises the population limit
    planned: set = field(default_factory=set)       # building names a rule or an order of the list will put up
    paused_sites: set = field(default_factory=set)  # ids of your sites paused or being stopped: nobody is sent there
    cancelled: list = field(default_factory=list)   # planpause.Cancels.sites: what rules do not put up again
    opening: bool = False                           # research goes on, so what is not offered yet may follow
    # what the goals of the list (plangoals.py) tell the rules
    sought: dict = field(default_factory=dict)      # resource -> how much of it is still to come
    placed: set = field(default_factory=set)        # (type name, city index) of gathering buildings others sent for
    trades: dict = field(default_factory=dict)      # shared by all who trade: 'traded', the game time of the last lot,
                                                    # and 'first', what a lot of each resource cost at first
    # what the rule `builders` (plancrews.py) tells the list and the other rules
    builders: dict = field(default_factory=dict)    # the Citizens who only build and repair -> the index of their city
    crew_per: int = 0                               # how many of them each city is to have, 0 with the rule off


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
    owner: object               # an order's number, a rule's name, a GoalMean or a planpause.Kept
    want: Want
    undo: bool = False


@dataclass
class Order:
    number: int
    args: dict
    text: str
    after: int = None
    within: float = None        # game seconds it may wait to start, None when the agent gave none (_expire)
    state: str = 'waiting'      # waiting, under way, done, failed, dropped
    why: str = ''
    waited: float = 0.0         # game seconds spent waiting to start
    unpaid: float = 0.0         # and of those the ones it lacked only money
    clock: float = None         # the last tick that counted into waited
    pending: bool = False       # sent, not yet answered
    index: int = None           # the type's index, None when the game could not tell
    into: list = None           # the buildings that will queue it
    spot: tuple = None          # the tile it was sent to build at
    site_name: str = ''         # the type of the site it joins, as first seen
    site_at: tuple = None       # and that site's tile
    born: dict = field(default_factory=dict)        # its units' id -> born, as first seen
    took: str = ''              # who the engine picked for the last send
    refused: set = field(default_factory=set)       # picked ids the game refused: not picked again
    lacks: set = field(default_factory=set)         # resources it waits for
    sent: int = 0               # its place among the sends: of two orders the later one has the units
    named: set = field(default_factory=set)         # the ids it was last sent for, empty when not plain ids
    lost: set = field(default_factory=set)          # units taken from it while it was on its way
    lost_by: object = None      # the later order that took them, None for a direct order
    undo_on_reply: bool = False
    nothing: int = 0
    tried: list = field(default_factory=list)       # building spots found blocked
    claim: dict = None                              # the money kept back for it at the last tick
    price: dict = field(default_factory=dict)       # what it costs; with a goal the claim is more (plangoals.py)
    had: dict = field(default_factory=dict)         # what the orders before it left it of the stock when it claimed
    reserve: dict = None        # what a `collect` before it has saved up for it (planreserve.py)
    track: object = None
    chosen: bool = False        # no ids were named: the engine picked the building it is under way in
    at: str = ''                # that building, as the report names it; '' for a research taken over
    got: int = 0                # units that came before a chosen building was lost
    opening: bool = False       # the research it waits for is on its way (planneeds.py)
    note: str = ''              # what was lost: a chosen building, or the research it went by


class Ask:
    """What the book and the rules may ask of the game beyond the View."""

    def tick(self, view, key):
        """A context in which every question is of this View of the match `key`: one just read."""
        return contextlib.nullcontext()

    def queueable(self, building_id):
        """[{name, type, kind, button, ok, why, cost}] for one of your buildings. kind: 'unit', 'tech' or 'upgrade'
        (the research of a line's next unit: its type is that unit's, and training it is not what it does). button:
        what `use` calls it, which is not always made of the name."""
        raise NotImplementedError

    def in_queue(self, building_id):
        """The type indices in the queue of one of your buildings as it is now, the front first; None when that
        cannot be told."""
        return None

    def menu(self):
        """[{name, type, ok, why, cost}]: what Citizens can build."""
        raise NotImplementedError

    def site(self, name, city_index, outside=False, skip=()):
        """A tile (x, y) for the building in one of your cities, or None. For a city itself: the best near that one, or
        with city_index None near any of yours."""
        raise NotImplementedError

    def price(self, name, verb):
        """{resource: amount} of the next one; None when the name is no one type for the verb."""
        raise NotImplementedError

    def market(self, building_id):
        """{button name ('buy food', 'sell timber'): {'price': the wealth for one lot, None when unread, 'ok':
        whether it can be pressed}} of one of your Markets."""
        raise NotImplementedError

    def research(self, name):
        """The technology's own state: 'done', 'under way' (in a queue of yours), 'open', or None when unread."""
        raise NotImplementedError

    def needs(self, name, verb):
        """(words, [type indices]) of the technologies you lack for the type: ('Barter (Commerce 1); you have Commerce
        0', [...]); ('', []) when none is missing or it cannot be told."""
        return '', []

    def under_way(self, type_index):
        """Whether the technology is in a queue of yours."""
        return False

    def trading(self):
        """What you lack to buy and sell at a Market, '' when nothing or when it cannot be told."""
        return ''

    def line_level(self, words, taken=()):
        """(name, words for it) of the level a Library line's name means now ('Commerce': the first you have not and
        that is not in `taken`, names; 'Commerce 2'); () when no such level is left; None when it names no line."""
        return None

    def tech_line(self, type_index):
        """(line, level) of a Library technology, line one of 'Science', 'Commerce', 'Civic', 'Military', 'Age' and
        level from 1; None for any other technology."""
        raise NotImplementedError

    def line(self, type_index):
        """A unit type and those it comes from, itself first: the one before it in its line, or, for a nation's own
        unit, the generic one it replaces, and so on back."""
        raise NotImplementedError

    def root(self, type_index):
        """The first type of a unit's line: what its upgrades share."""
        return self.line(type_index)[-1]

    def makers(self, type_index):
        """The building types a unit is trained at, a whole line (Stable, Auto Plant); none when that is not known."""
        return ()

    def resolve(self, name, verb):
        """The type index the order tool takes the name for in an order of this verb (build: a building, train: a unit,
        research: a technology), or None."""
        raise NotImplementedError


class _TickAsk:
    """An Ask for one tick: each building is asked once what it offers, and sites also skip the tiles builds have
    claimed but the game does not show yet. A rule that writes its orders as the list does asks prepare()."""

    def __init__(self, ask, book):
        self._ask, self._book, self._offers = ask, book, {}

    def __getattr__(self, name):
        return getattr(self._ask, name)

    def site(self, name, city_index, outside=False, skip=()):
        return self._ask.site(name, city_index, outside, skip=tuple(skip) + tuple(self._book._spots()))

    @property
    def picked(self):
        """Building id -> units and research sent to its queue in this tick."""
        return self._book._picked

    def prepare(self, args, view, taken, tried=()):
        """An order as read_entry gives it, made ready as the list's are, but for nobody in `taken`: (args to send, their
        cost, why it cannot go yet apart from money, the buildings that will queue it). args None: nothing is to be
        sent. planpick.Failed: it cannot go at all. tried: tiles where a building was refused. What the agent paused
        or cancelled (as the view has it) is left alone."""
        index = city = None
        if not args.get('army') and verb_of(args) == 'build' and args.get('type') is not None:
            index = self.resolve(args['type'], 'build')
            if args.get('x') is None and args.get('city') is not None:
                city = _city(view, args['city'])
        why = planpause.barred(args, view, index, city)
        if why:
            return args, {}, why, None
        o = Order(0, args, describe(args), tried=[*tried, *planpause.passed_over(view, index)])
        planpick.own_unit(o, view, self)
        plansites.own_building(o, self)
        return (*self._book._prepare(o, view, self, taken), o.into)

    def queueable(self, building_id):
        if building_id not in self._offers:
            try:
                self._offers[building_id] = self._ask.queueable(building_id)
            except ViewError as e:
                self._offers[building_id] = e
        if isinstance(self._offers[building_id], ViewError):
            raise self._offers[building_id]
        return self._offers[building_id]


def _short(cost, have):
    """'short 6 timber' for what `have` cannot cover, '' when it covers it."""
    lack = ['%d %s' % (math.ceil(v - max(have.get(r, 0), 0)), r) for r, v in cost.items() if v > max(have.get(r, 0), 0)]
    return 'short ' + ', '.join(lack) if lack else ''


def _spend(have, cost):
    for r, v in cost.items():
        have[r] = have.get(r, 0) - v


def _looking(o, reason=''):
    """Why an order that has lost something waits."""
    if not o.note:
        return reason
    return o.note + ', looking for another' + ('' if reason in ('', NONE_OFFERS) else '; ' + reason)


def _city(view, city):
    for c in view.cities:
        if str(city).lower() in (str(c['index']), str(c['name']).lower()):
            return c['index']
    raise planpick.Failed('no city of yours is called %s' % city)


class Book:
    def __init__(self, rules):
        from plangoals import Goals     # here: their means are the rules', which import this module
        self._rules = rules
        self.goals = Goals()
        self._own = {}                  # name -> a rule the agent wrote
        self.orders = []
        self._nearly = ''               # the technology that was in the last seconds of its saving (_far_off)
        self.rules_on = {}              # name -> settings, in the order sent
        self.claims = []                # (who it is kept for, cost)
        self.said = {}                  # name -> its last Said
        self.held_by_agent = False
        self.held_by_person = False
        self._number = 0
        self._sends = 0                 # sends of list orders so far
        self._memo = {}
        self._kept_claims = {}          # rule -> what it kept back at its last run
        self._techs = planclaims.Techs()
        self._picked = {}               # building id -> orders queued in it this tick
        self._built = {}                # type name -> buildings of it sent for this tick
        self._researching = set()       # technologies sent for this tick
        self._direct = {}               # unit id -> game time it was last ordered directly
        self._passed = set()            # units ordered directly since the last tick
        self._undo = []                 # tracks of dropped orders still to take back: (number, Track)
        self._wakes = []
        self._notes = []                # lines for the next report about what was undone
        self._by_events = False         # training events have been seen to arrive
        self._ask = None                # the last tick's
        self._used_sites = set()        # buildings that are some build's
        self._rule_spots = {}           # tile a rule sent a build to -> game time
        self._treasury = {}             # the last tick's
        self._view = None               # and its view
        self._pauses, self._cancels = planpause.Pauses(), planpause.Cancels()
        from planstray import Strays    # here: it uses the rule `work`, whose module imports this one
        self._strays = Strays()

    @property
    def held(self):
        return self.held_by_agent or self.held_by_person

    def hold(self, by_person=False):
        """Nothing is sent from now on: tick() and ready() look at it. The one change that needs no lock: it is a
        flag of its own for each side, so it counts at once while a tick asks a slow game."""
        if by_person:
            self.held_by_person = True
        else:
            self.held_by_agent = True
        self.forget_runs()

    def forget_runs(self):
        """Nothing is sent now, so the match moves on without what the agent's rules are working out: it is not used.
        Takes no lock."""
        for rule in list(self._own.values()):
            rule.forget()

    def _rule(self, name):
        """The rule's function, or None when there is no such rule."""
        return self._own.get(name) or self._rules.get(name)

    def _find(self, number):
        return next((o for o in self.orders if o.number == number), None)

    def sites(self):
        """(player, id) of the sites that open orders name as PLAYER:ID, for the next View to read, and (None, id) of
        those of yours that are paused or one is to pause or cancel."""
        named = ((target_of(o.args, None), planpause.stops(o)) for o in self.orders
                 if o.state in ('waiting', 'under way') and o.args.get('target') is not None and
                 (verb_of(o.args) == 'build' or planpause.stops(o)))
        sites = [site for site, stopped in named if stopped or site[0] is not None]
        return list(dict.fromkeys(sites + [(None, oid) for oid in sorted(self.paused_sites)]))

    @property
    def paused_sites(self):
        """The ids of your sites that are paused."""
        return self._pauses.ids

    def take_notes(self):
        notes, self._notes = self._notes, []
        return notes

    def take_wakes(self):
        wakes, self._wakes = self._wakes, []
        return wakes

    # -- what the agent changes -----------------------------------------------------------------------------------
    def change(self, rules=None, orders=None, drop=None, undo=False, first=None, hold=None, by_person=False):
        """Apply a `plan` call's changes; one line for each entry refused, the good ones go in."""
        refused = []
        if hold is not None:
            if hold:
                self.hold(by_person)
            elif self.held_by_person and not by_person:
                refused.append('hold: the person holds the orders; only the person can release them')
            else:
                self.held_by_agent = False
                if by_person:
                    self.held_by_person = False
        for what in drop or ():
            refused += self._drop(what, undo)
        for entry in rules or ():
            refused += self._add_rule(entry)
        for i, entry in enumerate(orders or (), 1):
            why = self._add_orders(entry)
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

    def _add_own(self, rule):
        if rule.name not in self._own and len(self._own) >= OWN_RULES:
            return ['rule %s: at most %d rules of your own at a time; drop one first' % (rule.name, OWN_RULES)]
        self._clear_rule(rule.name)
        self._own[rule.name], self.rules_on[rule.name] = rule, rule.settings
        self._cancels.free(rule.name)
        return []

    def is_on(self, rule):
        """Whether this rule of the agent's is on, and not another by its name."""
        return self._own.get(rule.name) is rule

    def as_seen(self, view):
        """The view as a rule of the agent's would get it in a tick now, after all the other rules: units that are
        spoken for are marked, and so is the money. What that tick itself would send is not in it."""
        taken, keep = self._taken(view.t), self.rules_on.get(BUDGET, {}).get('keep', {})
        claims = [o.claim or o.reserve for o in self.orders if o.state in planclaims.OPEN and (o.claim or o.reserve)]
        claims += [cost for kept in self._kept_claims.values() for _who, cost in kept]
        return replace(view, units=[dict(u, taken=True) if u['id'] in taken else u for u in view.units],
                       spoken={r: keep.get(r, 0) + sum(cost.get(r, 0) for cost in claims) for r in RES_NAMES})

    def _clear_rule(self, name):
        """Nothing is left of what the rule said and knew."""
        for kept in (self._own, self.said, self._memo, self._kept_claims):
            kept.pop(name, None)
        self._techs.forget(name)

    def _add_rule(self, entry):
        if callable(entry):
            return self._add_own(entry)
        settings = dict(entry) if isinstance(entry, dict) else {}
        name = settings.pop('rule', None)
        if name == BUDGET:
            keep = settings.get('keep', {})
            if set(settings) - {'keep'} or not isinstance(keep, dict) or set(keep) - set(RES_NAMES) or \
                    not all(isinstance(v, (int, float)) for v in keep.values()):
                return ['rule budget: keep is {resource: amount} of %s' % ', '.join(RES_NAMES)]
        elif not isinstance(name, str) or self._rule(name) is None:
            return ['rule %s: there is no such rule' % name]
        else:
            check = getattr(self._rule(name), 'check', None)   # a planrule.Rule knows its settings
            try:
                if check:
                    check(settings)
            except ValueError as e:
                return ['rule %s: %s' % (name, e)]
        self.rules_on[name] = settings
        self._cancels.free(name)
        return []

    def _add_orders(self, entry):
        """_add_order; a build of several buildings goes in as that many orders, all after the same one."""
        many = several(entry)
        if not many:
            return self._add_order(entry)
        if isinstance(many, str):
            return many
        one = {k: v for k, v in entry.items() if k != 'count'}
        if one.get('after') == 'last' and self._number:
            one['after'] = self._number
        return next(filter(None, (self._add_order(one) for _ in range(many))), None)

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
        if after is None and verb_of(args) in SITE_VERBS and self._view:
            why = planpause.refusal(args, self._view)
            if why:
                return '%s: %s' % (verb_of(args), why)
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
            self._clear_rule(what)
            return []
        o = self._find(int(what)) if str(what).isdigit() else None
        if o is None or o.state not in ('waiting', 'under way'):
            return ['drop: there is no open order %s' % what]
        self._drop_order(o, undo)
        return []

    def _drop_order(self, o, undo):
        if o.state not in ('waiting', 'under way'):
            return
        if undo and o.track:
            self._undo.append((o, o.track))
        o.undo_on_reply = undo and o.pending
        o.state, o.why, o.track = 'dropped', '', None

    # -- units taken ----------------------------------------------------------------------------------------------
    def direct(self, ids, t, number=None, site=None, build=None):
        """Units ordered past the list at game time t (number: by that later order of the list). site: your building
        they were sent to build or repair; build: (type index, its name, x, y) of a new one."""
        if site is not None:
            self._resumed(site)
        if build and self._view:
            self._cancels.ordered(*build, self._view)
        self._strays.ordered(ids, t)
        if number is None:
            self._direct.update((i, t) for i in ids)
            self._passed.update(ids)
        self._take(set(ids), number)

    def _take(self, ids, number, sent=None):
        """Take units from the other orders. sent: the taker's place among the sends; an order sent after it keeps
        them. None: a direct order, which came after everything sent."""
        self.goals.leave(ids)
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
        for o, track in self._undo:             # one that still waits must not halt what was ordered since
            if sent is None or o.sent <= sent:
                track.units -= ids

    def _taken(self, t):
        """Units a rule or a take may not have, those named by an order that can start now and those who defend a city
        among them."""
        taken = {i for i, at in self._direct.items() if t - at < DIRECT_S} | self._guards()
        for o in self.orders:
            if o.pending:
                taken |= o.named
            elif o.state == 'waiting' and (o.after is None or self._find(o.after).state == 'done'):
                taken |= {i for i in ids_of(o.args) or () if i < FIRST_BUILDING_ID}     # units, not buildings
            if o.state == 'under way' and o.track:
                taken |= o.track.units
        return taken

    def _guards(self):
        """The units that defend a city now (the rule GUARD): the list's orders wait for them."""
        return planfight.guards(self.rule_memo(GUARD)) if GUARD in self.rules_on else set()

    def _under_orders(self):
        """{unit: (what an order of the list under way has it do, the tile it goes to)}, 'march' for an attack-move."""
        return {i: ('march' if o.track.kind == 'move' and verb_of(o.args) != 'move' else o.track.kind, o.track.goal)
                for o in self._under_way() for i in o.track.units}

    def _lacking(self, treasury):
        """Resources that an order which waits for money, or a rule's claim, still misses."""
        short = {r for o in self.orders if o.state in planclaims.OPEN for r in o.lacks}
        claims = [c for kept in self._kept_claims.values() for c in kept]
        return short | {r for _who, cost in claims for r, v in cost.items() if v > treasury.get(r, 0)}

    def holds(self, t):
        """(unit ids, resources) that a take from outside the list leaves alone at game time t."""
        return self._taken(t), self._lacking(self._treasury)

    # -- sites stopped --------------------------------------------------------------------------------------------
    def _resumed(self, site, number=None):
        """Citizens were sent to your building `site`, by the list's order `number` or directly: it is paused no more."""
        self._pauses.end(site)
        b = next((b for b in self._view.buildings if b['id'] == site), None) if self._view else None
        if b and b.get('built') is False:       # not a repair of one that stands
            self._cancels.ordered(b.get('type_index'), b['type'], b['x'], b['y'], self._view)
        for o in self.orders:
            if verb_of(o.args) == PAUSE and target_of(o.args, None)[1] == site and (
                    o.state == 'under way' or o.pending and number is None):
                self._drop_as(o, 'replaced by %s' % (number or 'a direct order'))

    def _stopped(self, o, sent, view):
        """The game took a pause or a cancel: the orders that were building the site end with it."""
        site, track, how = planpause.taken(o, view)
        for other in planpause.ended_by(o, self.orders, view.me):
            self._drop_as(other, how)
        self._take(sent, o.number, o.sent)
        if verb_of(o.args) == PAUSE:
            self._pauses.add(site)
            self._strays.paused(site['id'], view.t)
        o.state, o.why, o.track = 'under way', '', track

    @staticmethod
    def _drop_as(o, why):
        o.state, o.why, o.track, o.pending = 'dropped', why, None, False

    # -- the tick -------------------------------------------------------------------------------------------------
    def _end(self, o, state, why=''):
        """An order under way that ends still tells who the engine picked for it."""
        if o.state == 'under way' and o.took:
            if state == 'done':
                self._notes.append('order %d %s' % (o.number, o.took))
            else:
                why = '%s; %s' % (why, o.took)
        o.state, o.why, o.track, o.pending = state, why, None, False

    def _replaced(self, o, number):
        self._end(o, 'failed', 'replaced by %s' % (number or 'a direct order'))

    def _spots(self):
        """Tiles claimed by builds: the list's on their way or under way, and the rules'."""
        spots = [o.spot for o in self.orders if o.pending and o.spot]
        spots += [o.track.goal for o in self.orders if o.track and o.track.kind == 'build' and o.track.goal]
        return spots + list(self._rule_spots)

    def _judge_one(self, o, view, ask, fresh=False):
        tr = o.track
        if planpause.stops(o):
            return self._judge_stop(o, view)
        try:
            state, why = planstates.judge(tr, view, ask, self._by_events, fresh, self._used_sites)
        except ViewError:
            return None, ''                 # it stays as it is until the game can be asked
        if tr.site is not None and not tr.joined:
            self._used_sites.add(tr.site)
        if state == 'failed' and o.chosen:
            # a research taken over has no building of its own: it stopped with one if one of yours is gone,
            # else it was cancelled, which stands
            stopped = why == planstates.CANCELLED and not tr.queued and tr.old - {b['id'] for b in view.buildings}
            if why == planstates.LOST or stopped:
                self._look_again(o, '%s was lost' % o.at if why == planstates.LOST else 'the research stopped', tr.have)
                o.waited = o.unpaid = 0.0   # it was under way: `within` starts anew
                return None, ''
        if state:
            self._end(o, state, why)
        return state, why

    def _judge_stop(self, o, view):
        state, why = planpause.judge(o, view)
        if state == 'failed':               # only a cancel can
            self._cancels.undo(o.track.site)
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

    def tick(self, view, ask, barred=False, gap=False):
        """[Send] for this view. The list comes first, from the top; then the rules, as the agent sent them. barred:
        nothing may be sent now, as on hold: what is under way is judged, and the time does not count. gap: something
        was missed since the last view, so no clock may run on from it; resync() follows."""
        self._ask = ask
        self._passed = set()
        planborn.keep(self.orders, view)        # before anything is judged by the units
        if gap:
            for o in self._under_way():
                planstates.restart(o.track, view)
        self._judge(view, ask)
        self._rule_spots = {k: at for k, at in self._rule_spots.items() if view.t - at < planstates.STOP_S}
        ask = _TickAsk(ask, self)
        self.claims = []
        self._picked, self._researching, self._built = {}, set(), {}
        if CREWS in self.rules_on:
            per = {**self._rule(CREWS).settings, **self.rules_on[CREWS]}['per']
            view = replace(view, builders=planpickunits.crews(self.rule_memo(CREWS), view),
                           crew_per=0 if planpickunits.opening(view) else per)
        self._treasury, self._view = view.treasury, view
        plansites.see(self.orders, view)
        self._pauses.see(view)
        if self.held or barred:
            self.goals.rest()
            self.forget_runs()
            for o in self.orders:
                o.clock = None
            return []
        have = {r: view.treasury.get(r, 0) for r in RES_NAMES}
        sends = self._take_back(view, ask)
        self._run_rules(view, ask, have, self._taken(view.t), sends, first=True)
        taken = self._taken(view.t) | {i for s in sends if isinstance(s.owner, str) for i in ids_of(s.want.args) or ()
                                       if i < FIRST_BUILDING_ID}
        planreserve.hold(self.orders, have)
        for o in list(self.orders):
            if verb_of(o.args) == COLLECT:
                self._save_up(o, view, have)
            elif o.state == 'waiting' and not o.pending:
                purse = planreserve.purse(o, have)
                before = dict(purse)
                self._start(o, view, ask, purse, taken, sends)
                self.claims += planreserve.settle(o, self.orders, have, before, purse)
        view = self._keep_paused(view, taken, sends)
        self._run_rules(self._collect(view, ask, have, taken, sends), ask, have, taken, sends)
        return sends

    # -- the goals of the list ------------------------------------------------------------------------------------
    def _collect(self, view, ask, have, taken, sends):
        """The goals' turn, on sites nobody stopped: the view as the rules get it after it."""
        view = replace(view, trades=self.goals.trades, cancelled=self._cancels.sites,
                       paused_sites=self.paused_sites | planpause.stopping(self.orders))
        try:
            return self.goals.run(self, view, ask, have, taken, sends)
        except ViewError:
            return view                     # the game could not be asked: they wait a tick
        except Exception as e:              # the list and the rules go on without them
            if self.goals.off:
                self.goals.forget()
                return view
            self.goals.off = True
            self._wakes.append('collecting for orders switched off: %s: %s' % (type(e).__name__, e))
            return view

    def goal_view(self, view, ask, have, taken, goals):
        """The view as the goals' means get it: units that are spoken for are marked, and as `spoken` all money that is,
        by the rules and the budget too. goals: the numbers of the orders that have one, which wait
        themselves and so are not `planned`; with none the game is not asked."""
        seen = replace(view, units=[dict(u, taken=True) if u['id'] in taken else u for u in view.units])
        if not goals:
            return seen
        keep = self.rules_on.get(BUDGET, {}).get('keep', {})
        saving = self.saving()
        listed = self._listed([o for o in self.orders if o.number not in goals], view, ask)
        techs = {o.index for o in self.orders if o.number in goals and verb_of(o.args) == 'research'}
        listed['claimed'] = listed['claimed'].union(techs, *self._techs.kept.values())
        return replace(seen, saving=saving, spoken={r: view.treasury.get(r, 0) - have[r] + keep.get(r, 0) +
                                                    saving.get(r, 0) for r in have}, **listed)

    def saving(self):
        """{resource: amount} that the rules keep back for what they save up for, as they last said."""
        out = {}
        for _who, cost in (claim for claims in self._kept_claims.values() for claim in claims):
            _spend(out, {r: -n for r, n in cost.items()})
        return out

    def savers_ran(self):
        """Whether every rule on that saves has said for what."""
        return all(name in self.said for name in self.rules_on if getattr(self._rule(name), 'saves', False))

    def rule_memo(self, name):
        """What a rule keeps for itself, to read."""
        return self._memo.get(name, {})

    def goal_send(self, mean, want, view, have, taken):
        """The Send of an order that collects for the goals, booked as sent."""
        _spend(have, want.cost)
        taken.update(i for i in ids_of(want.args) or () if i < FIRST_BUILDING_ID)
        if verb_of(want.args) == 'build' and want.args.get('x') is not None:
            self._rule_spots[want.args['x'], want.args['y']] = view.t
        if verb_of(want.args) == 'research':
            self._techs.sent[want.args['type']] = view.t
        return Send(mean, want)

    def goal_keep(self, who, cost, have):
        """Keep back from the rules what the goals are about to put up."""
        self.claims.append((who, cost))
        _spend(have, cost)

    def no_way(self, o, why):
        """Nothing can bring what the order lacks."""
        self._end(o, 'failed', why)

    def _listed(self, orders, view, ask):
        """What planclaims.listed says of these orders and the rules, with the technologies just sent for."""
        on = {n: (self._rule(n), s, self._memo.get(n, {})) for n, s in self.rules_on.items() if n != BUDGET}
        listed = planclaims.listed(orders, on, self._techs, view, ask)
        listed['claimed'] |= self._techs.recent(view.t)
        return listed

    def _keep_paused(self, view, taken, sends):
        """Send away whom the game itself sent to a paused site: the view as the rules get it."""
        busy = {i for send in sends for i in ids_of(send.want.args) or ()}
        away, view = self._strays.away(view, self.paused_sites, busy, self.rules_on.get('work', {}))
        for kept, want in away:
            taken.update(want.args['ids'])
            sends.append(Send(kept, want))
        return view

    def _take_back(self, view, ask):
        """The sends that undo dropped orders: halt the units, take what was queued out for the refund."""
        sends, queues = [], {}
        buildings = {b['id']: b for b in view.buildings}
        for o, tr in self._undo:
            number, text = o.number, 'undo of order %d' % o.number
            units = planborn.still(o, tr.units, view)
            if units:
                sends.append(Send(number, Want({'verb': 'halt', 'ids': sorted(units)}, {}, text), True))
            if tr.kind == 'build' and not tr.joined:        # joined Citizens: the site is not this order's
                cancel = plansites.cancel_site(number, tr, view, buildings, self._used_sites)
                if cancel:
                    sends.append(Send(number, Want(cancel[0], {}, cancel[1]), True))
                    self._cancels.add(tr.site, view)
            for b in tr.queued:
                if b in buildings:
                    slots, why = self._its_slots(tr, b, queues, ask)
                    sends += [Send(number, Want({'verb': 'unqueue', 'ids': [b], 'slot': slot}, {}, text), True)
                              for slot in slots]
                    if why:
                        self._notes.append('%s: %s; nothing was taken out of %s #%d' % (text, why, buildings[b]['type'], b))
        self._undo = []
        return sends

    @staticmethod
    def _its_slots(tr, building, queues, ask):
        """(the slots of the building's queue to take out for the track, in the order to send them, why none can be
        told). Only its own type, for other orders and the rules use the same queue, and the newest of it, for the
        front one is half done. A queue that holds fewer than the order still has there is left alone: what is left may
        be another order's. queues: building -> its queue with what is taken out already gone from it."""
        came = max(tr.got_by.get(building, 0), 0 if len(tr.queued) > 1 else tr.have)     # have: unheard ones counted
        left = tr.queued[building] - came
        if left <= 0:
            return [], ''
        if building not in queues:
            try:
                queues[building] = ask.in_queue(building)
            except ViewError:
                queues[building] = None
        queue = queues[building]
        if queue is None:
            return [], 'its queue could not be read'
        if tr.index is None:
            return [], 'which entry %s is could not be told' % tr.name
        mine = [slot for slot, kind in enumerate(queue) if kind == tr.index]
        if len(mine) < left:
            return [], '%d of %d %s are in the queue' % (len(mine), left, tr.name)
        slots = mine[:-left - 1:-1]
        for slot in slots:
            del queue[slot]
        return slots, ''

    def _start(self, o, view, ask, have, taken, sends):
        # a site that is finished is told as that (plansites.join), not as a race lost
        if view.built_wonders and verb_of(o.args) == 'build' and not plansites.finished(o.args, view):
            index, name = o.index, o.site_name              # of the site it joins
            if o.args.get('type') is not None:
                try:
                    index, name = ask.resolve(o.args['type'], 'build'), o.args['type']
                except ViewError:
                    index = None
            lost = planstates.race_lost(view, index, name)
            if lost:
                return self._end(o, 'failed', lost)
        if self._comes_after(o):
            return
        if o.clock is not None:
            o.waited += view.t - o.clock
            o.unpaid += view.t - o.clock if o.lacks or o.opening else 0.0       # what it lacked at that tick
        o.clock = view.t
        try:
            planneeds.name_level(o, self.orders, ask)
            planpick.own_unit(o, view, ask)
            plansites.own_building(o, ask)
            reason, o.opening = planneeds.lacking(o, self.orders, self._techs.wanted(view.t), ask)
            if not reason and self._guards().intersection(ids_of(o.args) or ()):
                reason = 'its units defend a city'
            args, cost, reason = (o.args, {}, reason) if reason else self._prepare(o, view, ask, taken)
        except planpick.Failed as e:
            return self._end(o, 'failed', str(e))
        except planpick.There as e:
            return self._end(o, 'done', str(e))
        except ViewError:
            if o.claim:                     # what was kept for it stays kept
                self.claims.append(('%s (order %d)' % (o.text, o.number), o.claim))
                _spend(have, o.claim)
            return
        o.claim, o.lacks = None, set()
        if args is None:            # another queue of yours is researching it, or nobody builds what is to be paused:
                                    # that is this order under way
            o.chosen = True
            return self._under(o, o.args, [], view)
        o.price = cost
        wanted = self.goals.wanted(o)
        money = '' if reason else _short(wanted, have)
        if money and not _short(cost, have) and self._time_up(o, True):
            money = ''                  # its price is there: it does not fail for the margin
        reason = reason or money
        if money:
            o.lacks = {r for r, v in wanted.items() if v > max(have.get(r, 0), 0)}
        if reason:
            self._expire(o, _short(cost, have) if money else reason)
            if o.state != 'waiting':
                return
            o.why = _looking(o, reason)
            if money:
                self._claim(o, wanted, have)
            return
        _spend(have, cost)
        o.pending, o.why, o.lost, o.lost_by = True, _looking(o), set(), None
        self._sends += 1
        o.sent, o.named = self._sends, set(ids_of(args) or ())
        planborn.sent(o, o.named, view)
        o.spot = (args['x'], args['y']) if verb_of(args) == 'build' and args.get('x') is not None else None
        taken.update(ids_of(args) or ())
        verb = '' if args.get('army') else verb_of(args)
        if verb == 'build' and args.get('type') is not None:
            self._built[args['type']] = self._built.get(args['type'], 0) + 1
        if verb in ('train', 'research'):
            o.chosen = not o.args.get('ids')
            if o.chosen:
                o.at = next('%s #%d' % (b['type'], b['id']) for b in view.buildings if b['id'] == args['ids'][0])
            count = int(args.get('count') or 1) if verb == 'train' else 1
            for b in o.into if verb == 'train' else o.named:
                self._picked[b] = self._picked.get(b, 0) + count
            if verb == 'research':
                self._researching.add(planpick.researched(args, o.index))
        if args.get('unfinished'):
            self._cancels.add(args['ids'][0], view)
        sends.append(Send(o.number, Want(args, cost, o.text)))

    def _claim(self, o, amounts, have):
        o.claim, o.had = amounts, {r: max(n, 0) for r, n in have.items()}
        self.claims.append(('%s (order %d)' % (o.text, o.number), amounts))
        _spend(have, amounts)

    def _comes_after(self, o):
        """Whether it still waits for the order it comes after, or ended with that one."""
        first = None if o.after is None else self._find(o.after)
        if first is None or first.state == 'done':
            return False
        if first.state in ('failed', 'dropped'):
            self._end(o, 'failed', 'order %d %s' % (first.number, first.state))
        else:
            o.why, o.clock = 'after order %d' % first.number, None
        return True

    def _save_up(self, o, view, have):
        """The turn of a `collect`: it is under way until the stock as it is now, less what the orders before it keep
        back, holds its amounts and their margin; what is there is kept back. The goals (plangoals.py) see to it that
        it comes."""
        if o.state not in planclaims.OPEN or self._comes_after(o):
            return
        o.waited += 0.0 if o.clock is None else view.t - o.clock
        o.clock, o.state, o.why = view.t, 'under way', ''
        o.price, o.claim, o.lacks = o.args['amounts'], None, set()
        wanted, short = self.goals.wanted(o), _short(o.price, have)
        late = o.within is not None and o.waited >= o.within
        if late and short:
            return self._end(o, 'failed', 'not collected in %g s: %s' % (o.within, short))
        if late or not _short(wanted, have):
            self._end(o, 'done')
            return planreserve.give(o, {r: min(n, have[r]) for r, n in wanted.items()}, self.orders, have)
        o.lacks = {r for r, n in wanted.items() if n > max(have[r], 0)}
        self._claim(o, wanted, have)

    def _prepare(self, o, view, ask, taken):
        """(args to send, their cost, why it cannot go yet apart from money). args None: nothing is to be sent, the
        order is under way as it is."""
        if planpause.stops(o):
            return planpause.prepare(o, view, self.orders), {}, ''
        args, verb, cost = dict(o.args), verb_of(o.args), {}
        take, o.took = args.pop('take', None), ''
        if not args.get('army') and verb in ('train', 'research') and not args.get('ids'):
            return planpick.find_building(o, args, view, ask, self._picked, self._researching)
        ids = ids_of(args)
        if ids:
            there = {x['id'] for x in view.units} | {x['id'] for x in view.buildings}
            live = [i for i in planborn.still(o, ids, view) if i in there]
            if not live:
                raise planpick.Failed('%s is gone' % ' '.join('#%d' % i for i in ids))
            args['ids'] = ids = live
        if verb == 'build' and args.get('target') is not None:
            spot = plansites.join(o, args, view)
            if ids:
                return args, {}, ''
            return args, {}, self._choose(o, args, take, view, ask, taken, spot)
        queues = {}
        if not args.get('army') and verb in ('build', 'train', 'research'):
            o.index = ask.resolve(args.get('type'), verb)
            count = 1
            if verb in ('train', 'research') and ids:
                queues = planpick.queue_entries(args, ids, o.index, ask)
            if verb == 'train':
                unbuilt = {b['id'] for b in view.buildings if b.get('built') is False}
                o.into = [b for b, q in queues.items()     # offering it now, or only short of money
                          if b not in unbuilt and q and (q['ok'] or q['why'] == WHY['pay'])]
                count = int(args.get('count') or 1) * max(len(o.into), 1)     # each building queues the count
            price = planpick.price(ask, args, verb)
            cost = {r: v * count for r, v in price.items()}
        if verb == 'build':
            cost = plansites.ramped(cost, self._built.get(args.get('type'), 0))
            if args.get('x') is None and (args.get('city') is not None or o.index == cityplan.CITY_TYPE):
                outside = o.index in playcheck.PRODUCTION       # where the play check wants them (C1)
                city = args.pop('city', None)
                city = None if city is None else _city(view, city)
                spot = ask.site(args.get('type'), city, outside, skip=tuple(o.tried))
                going = plansites.standing(view, o.index, city) if spot is None else ''
                if going:
                    return args, cost, going
                if spot is None and o.tried:
                    raise planpick.Failed('site blocked (%d spots tried)' % len(o.tried))
                if spot is None:
                    return args, cost, "no free site outside the city's circle" if outside else 'no free site'
                args['x'], args['y'] = spot
            args.pop('city', None)
        elif verb == 'train' and view.pop >= view.pop_cap:
            return args, cost, 'population limit (%d of %d)' % (view.pop, view.pop_cap)
        if take is not None or verb == 'build' and not ids and args.get('x') is not None:
            return args, cost, self._choose(o, args, take, view, ask, taken)
        if verb in ('train', 'research') and ids:
            whys = {b: q['why'] if q and not q['ok'] else None for b, q in queues.items()}
            return args, cost, planpick.cannot_queue(args, ids, view, whys)
        return args, cost, ''

    def _choose(self, o, args, take, view, ask, taken, spot=None):
        """Name in args the units for an order that names none; why it cannot go yet, '' when it can."""
        try:
            if take and 'type' in take:
                why = planpickunits.unknown_type(view, take['type'], lambda name: ask.resolve(name, 'train'))
                if why:
                    raise planpick.Failed(why)
            ids, words = planpickunits.choose(view, args, take, taken | o.refused, self._lacking(view.treasury), spot,
                                              plansites.CREW.get(o.index, planpickunits.BUILDERS))
        except ValueError as e:
            raise planpick.Failed(str(e))
        args['ids'] = ids
        if ids:
            o.took = words
            return ''
        return words if take is not None else 'the builders are busy' if view.builders else 'no Citizen free'

    def _run_rules(self, view, ask, have, taken, sends, first=False):
        """The rules' turn. first: those that go before the list, else the others."""
        keep = self.rules_on.get(BUDGET, {}).get('keep', {})
        units = {u['id'] for u in view.units}
        later = dict(self._kept_claims)         # what rules that have not run this tick kept back
        later_techs, now = dict(self._techs.kept), set()
        listed = self._listed(self.orders, view, ask)
        loose = collections.Counter(self.goals.loose())
        under_orders = self._under_orders()
        for name, settings in list(self.rules_on.items()):
            rule = self._rule(name)
            if name == BUDGET or getattr(rule, 'first', False) != first:
                continue
            steers = getattr(rule, 'steers', False)
            held = self._not_to_move(view.t, sends) if steers or getattr(rule, 'takes', False) else taken
            memo = self._memo.setdefault(name, {})
            later.pop(name, None)
            later_techs.pop(name, None)
            saving = {}
            for _who, cost in (claim for claims in later.values() for claim in claims):
                saving.update((r, saving.get(r, 0) + v) for r, v in cost.items())
            more = loose if name in GROWTH else {}
            seen = replace(view, units=[dict(u, taken=u['id'] in held, ordered=under_orders.get(u['id']))
                                        if u['id'] in held or u['id'] in under_orders else u for u in view.units],
                           spoken={r: view.treasury.get(r, 0) - have[r] - more.get(r, 0) + keep.get(r, 0) for r in have},
                           cancelled=planpause.cancelled(view, name), saving=saving,
                           **dict(listed, claimed=listed['claimed'].union(now, *later_techs.values())))
            try:
                said = rule(seen, ask, settings, memo)
            except ViewError as e:          # skipped this tick: it stays on, with its replies and what it kept back
                if view.t - memo.setdefault('unread', view.t) >= planclaims.STUCK_S:
                    self.said[name] = replace(self.said.get(name, Said()), word='does nothing: %s' % e)
                for claim in self._kept_claims.get(name, ()):
                    self.claims.append(claim)
                    _spend(have, claim[1])
                continue
            except Exception as e:          # one broken rule must not stop the others
                del self.rules_on[name]
                self._clear_rule(name)
                why = str(e) if isinstance(e, RuleOff) else '%s: %s' % (type(e).__name__, e)
                self._wakes.append('rule %s switched off: %s' % (name, why))
                continue
            if name == CREWS:                   # those just found are builders for the rules after it
                view = replace(view, builders=planpickunits.crews(memo, view))
            memo.pop('replies', None)
            memo.pop('unread', None)            # game time of the first of the ticks skipped in a row
            kept = self._kept_claims[name] = []
            techs = self._techs.kept[name] = set()
            self.said[name] = said
            if said.wake:
                self._wakes.append(said.wake)
            for want in said.wants:
                ids = None if want.args.get('op') == 'group' else ids_of(want.args)     # a name is no order
                if planpause.joins(want.args, view.me) in view.paused_sites:
                    continue
                if ids and held.intersection(ids):
                    ids = [i for i in ids if i not in held]
                    if not ids:
                        continue
                    want = replace(want, args=dict(want.args, ids=ids))
                tile = None
                if verb_of(want.args) == 'build' and want.args.get('x') is not None:
                    tile = (want.args['x'], want.args['y'])
                    if tile in self._spots():
                        continue
                tech = want.args['type'] if verb_of(want.args) == 'research' else None
                if _short(want.cost, {r: have[r] + more.get(r, 0) - keep.get(r, 0) for r in have}):
                    if said.saves:
                        if tech:
                            techs.add(tech)
                            now.add(tech)
                        if name == SAVER and self._far_off(view, want, have):
                            loose.update(want.cost)
                        kept.append(('%s (rule %s)' % (want.text, name), want.cost))
                        self.claims.append(kept[-1])
                        _spend(have, want.cost)
                    continue
                _spend(have, want.cost)
                if not steers:
                    taken.update(units.intersection(ids or ()))
                if tile:
                    self._rule_spots[tile] = view.t
                if tech:
                    now.add(tech)
                    self._techs.sent[tech] = view.t
                sends.append(Send(name, want))

    def _not_to_move(self, t, sends):
        """The units that a rule which may take or steer an order's leaves alone: those the agent ordered itself just
        now, and those with an order on its way."""
        held = {i for i, at in self._direct.items() if t - at < DIRECT_S}
        held |= {i for o in self.orders if o.pending for i in o.named}
        return held | {i for s in sends for i in ids_of(s.want.args) or () if s.want.args.get('op') != 'group'}

    def _far_off(self, view, want, have):
        """Whether what a rule saves up for is more than its last seconds of income away; once in them it stays there
        while the time goes up and down a little."""
        seconds = planclaims.pay_s(view, have, want.cost)
        far = seconds > (plangoal.LAST_OVER_S if self._nearly == want.text else plangoal.LAST_S)
        self._nearly = '' if far else want.text
        return far

    # -- the way out ----------------------------------------------------------------------------------------------
    def ready(self, send):
        """(the Send as it may leave now, '') or (None, why it may not any more). Since its tick the agent may have
        dropped or held it, or ordered its units directly: that order came later, so those units are left alone."""
        left, args = [], send.want.args
        ids = ids_of(args) or ()
        passed = self._passed.intersection(i for i in ids if i < FIRST_BUILDING_ID)
        if passed:
            left = [i for i in ids if i not in passed]
        if self.held:
            why = 'on hold'
        elif send.undo:
            why = 'its units were ordered directly' if passed and not left else ''
        elif isinstance(send.owner, str):
            why = self._over(send.owner) or \
                ('its units were ordered directly' if passed and not left else '')
        else:
            o = self._find(send.owner)
            if o is None or o.state != 'waiting':
                return None, 'the order was dropped'
            picked = bool(o.took) or planpause.stops(o)     # who builds a site is looked up again too
            why = 'its units were ordered directly' if passed and (picked or not left) else ''
            if why and not picked:
                self._replaced(o, None)
        if why:
            return None, why
        return replace(send, want=replace(send.want, args=dict(args, ids=left))) if passed else send, ''

    def _over(self, owner):
        """Why nothing goes out any more for a rule, a goal or a paused site, '' when it does."""
        if isinstance(owner, GoalMean):
            return self.goals.over(owner)
        if isinstance(owner, planpause.Kept):
            return '' if owner.site in self.paused_sites else 'the building is paused no more'
        return '' if owner in self.rules_on else 'the rule was dropped'

    # -- what came back -------------------------------------------------------------------------------------------
    def answered(self, send, reply, view):
        """The dispatch reply to a Send: {'ok', 'data': {'lines', 'sent'}} or {'ok': False, 'error'}; {'ok': False,
        'held': why} for one that was not sent: its order goes on waiting and is not blamed for it."""
        data, held = reply.get('data') or {}, reply.get('held')
        if send.want.args.get('unfinished') and not self._removed(reply):
            self._cancels.undo(send.want.args['ids'][0])
        if send.undo and held:
            self._notes.append('%s was not sent: %s' % (send.want.text, held))
            return
        if send.undo:
            if verb_of(send.want.args) == 'disband':
                refusal = str(reply.get('error', '')).removeprefix('refused: ')
                if reply.get('ok') and any('nothing changed' in line for line in data.get('lines', ())):
                    refusal = 'the game did nothing'
                self._notes.append(send.want.text if reply.get('ok') and not refusal else
                                   '%s was not cancelled: %s' % (send.want.text.split(' cancelled')[0], refusal))
            return
        if held:
            text, kind = held, 'held'
        elif reply.get('ok'):
            text = next((line for line in data.get('lines', ()) if line.startswith('the engine:') and
                         classify(line) == 'nothing'), '')
            kind = 'nothing' if text else 'ok'
        else:
            text = str(reply.get('error', '')).removeprefix('refused: ')
            kind = classify(text)
        args = send.want.args
        if kind == 'ok':
            self._strays.ordered(self._sent(data, args), view.t)
        if isinstance(send.owner, planpause.Kept):
            return self._strays.heard(send, kind, view.t)
        if isinstance(send.owner, str):
            if args.get('verb') == 'auto-explore' and ' already on' in text:
                kind = 'ok'                 # what was asked for is so
            if kind != 'ok' and verb_of(args) == 'build':
                self._rule_spots.pop((args.get('x'), args.get('y')), None)
            if isinstance(send.owner, GoalMean):
                return self.goals.heard(send.owner, send.want, kind)
            if kind == 'ok':
                self.goals.leave(ids_of(args) or ())
                if getattr(self._rule(send.owner), 'takes', False) and args.get('op') != 'group':
                    self._take(set(ids_of(args) or ()), 'the rule %s' % send.owner)
            if send.owner in self.rules_on:
                self._memo.setdefault(send.owner, {}).setdefault('replies', []).append((send.want, kind))
            return
        o = self._find(send.owner)
        if o is None:
            return
        o.pending = False
        if o.state == 'dropped' and o.undo_on_reply and kind == 'ok':
            track = planstates.begin(args, self._sent(data, args), view, o.index, o.into, o.site_name)
            if track:
                track.units -= o.lost
                self._undo.append((o, track))
        if o.state != 'waiting':
            return                          # dropped while it was on its way
        if kind == 'ok':
            self._under(o, args, self._sent(data, args), view)
        elif held:
            o.why = _looking(o, text)
        elif kind == 'final' and (o.took or planpause.stops(o)) and building_gone(text):
            o.refused |= set(ids_of(args) or ())     # one of those picked is gone: others are picked
            self._again(o, kind, text, args)
        elif kind == 'final' and o.chosen and verb_of(args) in ('train', 'research') and building_gone(text):
            clock = o.clock
            self._look_again(o, '%s was lost' % o.at)
            o.clock = clock         # nothing came of the send: `within` goes on counting
            self._expire(o, text)
        elif kind == 'final':
            self._end(o, 'failed', text)
        elif kind == 'blocked' and (o.args.get('x') is not None or
                                    o.args.get('city') is None and o.index != cityplan.CITY_TYPE):
            self._end(o, 'failed', text)
        else:
            if kind == 'pay':
                o.lacks = set(send.want.cost)
            self._again(o, kind, text, args)

    @staticmethod
    def _removed(reply):
        """Whether the game took a cancel."""
        lines = (reply.get('data') or {}).get('lines', ())
        return bool(reply.get('ok')) and not any('nothing changed' in line or line.startswith('the engine:') and
                                                 classify(line) == 'nothing' for line in lines)

    def unanswered(self, send, reply, why):
        """answered() itself failed: the send is closed without it. An order the game may have taken ends here, for
        it must not go out a second time."""
        what = '%s, but its answer could not be worked in (%s)' % (
            'it was not sent' if reply.get('held') else 'it was sent' if reply.get('ok') else 'it was refused', why)
        if send.undo:
            self._notes.append('%s: %s' % (send.want.text, what))
        elif isinstance(send.owner, str):
            kind = 'held' if reply.get('held') else 'ok' if reply.get('ok') else 'final'
            if isinstance(send.owner, GoalMean):
                self.goals.heard(send.owner, send.want, kind)
            elif send.owner in self.rules_on:
                self._memo.setdefault(send.owner, {}).setdefault('replies', []).append((send.want, kind))
        else:
            o = self._find(send.owner)
            if o is not None:
                o.pending = False
                if o.state in ('waiting', 'under way') and not reply.get('held'):
                    self._end(o, 'failed', what)

    @staticmethod
    def _sent(data, args):
        return list(data.get('sent') or ids_of(args) or ())

    def _under(self, o, args, sent, view):
        if planpause.stops(o):
            return self._stopped(o, set(sent), view)
        site = planpause.joins(args, view.me)
        if site is not None:
            self._resumed(site, o.number)
        elif verb_of(args) == 'build' and args.get('target') is None and args.get('x') is not None:
            named = o.args.get('x') is None and o.args.get('city') is not None
            city = _city(view, o.args['city']) if named else None
            self._cancels.ordered(o.index, args.get('type'), args['x'], args['y'], view, city)
        self._take(set(sent), o.number, o.sent)
        note = '%s, now %s' % (o.note, 'at ' + o.at if o.at else 'in another queue') if o.note else ''
        o.state, o.why = 'under way', '; '.join(filter(None, (note, o.took)))
        o.track = planstates.begin(args, sent, view, o.index, o.into, o.site_name)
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
        self._expire(o, text)

    def _expire(self, o, text):
        """An order that has waited too long fails. One that gives no `within` has PAY_WITHIN_S for what it lacks only
        money or research on its way for, and WITHIN_S for all else."""
        most = self._time_up(o, bool(o.lacks) or o.opening)
        if most:
            self._end(o, 'failed', 'not started in %g s: %s' % (most, text))

    @staticmethod
    def _limit(o, unpaid):
        """(the game seconds that count, how many the order has to start). unpaid: it lacks only money."""
        if o.within is not None:
            return o.waited, o.within
        return (o.unpaid, PAY_WITHIN_S) if unpaid else (o.waited - o.unpaid, WITHIN_S)

    def _time_up(self, o, unpaid):
        """The game seconds the order had to start once they are over, else None."""
        waited, most = self._limit(o, unpaid)
        return most if waited >= most else None

    def time_left(self, o):
        """The game seconds an order that lacks only money has left, None for a `collect` without `within`."""
        if o.within is None and verb_of(o.args) == COLLECT:
            return None
        waited, most = self._limit(o, True)
        return most - waited

    def resync(self, view, ask=None):
        """Check every open order against a fresh read, with no trust in what events or clocks said: what changed.
        ask: for the technologies' state; the last tick's when not given."""
        changed, ask = [], ask or self._ask
        self.goals.rest()
        there = {x['id'] for x in view.units} | {x['id'] for x in view.buildings}
        planborn.keep(self.orders, view)
        for o in self.orders:
            o.clock, o.pending = None, False
            state, why = None, ''
            if o.state == 'under way' and o.track:
                planstates.restart(o.track, view)
                state, why = self._judge_one(o, view, ask, fresh=True)
            elif o.state == 'waiting':
                ids = ids_of(o.args)
                if ids and not there.intersection(planborn.still(o, ids, view)):
                    state, why = 'failed', '%s is gone' % ' '.join('#%d' % i for i in ids)
                    self._end(o, state, why)
            if state:
                changed.append('order %d was already done' % o.number if state == 'done' else
                               'order %d failed: %s' % (o.number, why))
        return changed
