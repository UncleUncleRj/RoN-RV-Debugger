"""plancustom: a rule the agent wrote itself: {rule: "custom", name, every, why, code | routine} (docs/standing-orders.md,
section 7). codeapi.RULE_TS tells the agent what its code gets and returns.

The code runs in the sandbox (sandbox.py), beside the runner: a run may take RUN_S of wall time, and a tick never waits
for it. A tick starts a run on a view of that moment and a later one takes its answer in. A rule that was dropped or
replaced, or whose match ended, is not asked again, and forget() drops the answer of a run that a hold overtook, so
neither sends anything. The code can only read the match; the orders it returns are made ready as the list's are
(plan.Book), but leave alone what every rule leaves alone.

CustomRule is called as every rule is (plan.py), with the lock of the book held. dry_run() needs no lock.
"""
import json
import math
import re
import threading

import buttons
import planpick
import planrule
import roster
import routines
import sandbox
from ordertables import RES_NAMES
from orderwords import WHY
from plan import BUDGET, RuleOff, Said, Want
from planrules import LOT
from planwords import NONE_OFFERS, RETRY, SITE_VERBS, ViewError, describe, ids_of, read_entry, verb_of
from units import FIRST_BUILDING_ID

KIND = 'custom'             # the rule name such an entry has
KEYS = ('rule', 'name', 'every', 'why', 'code', 'routine')
EVERY_S = 10                # game seconds between runs
EVERY_LEAST_S = 5
RUN_S = 2                   # wall seconds a run may take
MEMORY_MB = 64
FAILURES = 3                # failed runs in a row that switch the rule off
ORDERS = 20                 # orders a run may return
MEMO_CHARS = 2000           # of the memo as JSON
WAKE_CHARS = 300
ERROR_CHARS = 300           # of the text on a failed run
TOLD = 3                    # orders that did not go out, named in the report
BLOCKED_S = 120.0           # game seconds a tile where a building was refused is not tried again
RESERVED = (KIND, BUDGET, 'orders')     # names that mean something else to `rules` and `drop`
NO_IDS = ('build', 'train', 'research', 'signal', 'rename')     # verbs that may go without naming who does it

# what a rule may call: the functions that only read the match
READ_ONLY = frozenset(('game.state', 'game.options', 'units.units', 'units.cities', 'units.sites', 'units.tile',
                       'units.seen', 'units.board', 'units.info', 'order.can'))


class RunError(Exception):
    """A run that failed; the text, one line of at most ERROR_CHARS, says why, and where in the agent's code."""

    def __init__(self, text):
        super().__init__(_cut(' '.join(text.split()), ERROR_CHARS))


def _cut(text, most):
    return text if len(text) <= most else text[:most] + '...'


def still_running():
    """The name of a rule whose code did not stop at its limit and still runs, '' when there is none."""
    return next((owner.name for owner in sandbox.abandoned_owners() if isinstance(owner, CustomRule)), '')


# -- the entry ------------------------------------------------------------------------------------------------------------
def read(entry, pack, routine, bridge):
    """The CustomRule of a `rules` entry. pack: the names of the ready-made rules. routine(name) -> a saved routine's
    code. bridge: as CustomRule takes it. ValueError in one line."""
    unknown = sorted(set(entry) - set(KEYS))
    if unknown:
        raise ValueError('unknown setting %s: a rule of your own takes %s' % (', '.join(unknown), ', '.join(KEYS[1:])))
    name = entry.get('name')
    if not isinstance(name, str) or not routines.NAME_RE.fullmatch(name) or name.isdigit():
        raise ValueError('name is a short name for your rule: a-z, 0-9, _ and -, not only digits')
    if name in pack or name in RESERVED:
        raise ValueError('the name %s is taken; give your rule another' % name)
    every, why = entry.get('every', EVERY_S), entry.get('why')
    if isinstance(every, bool) or not isinstance(every, (int, float)) or not EVERY_LEAST_S <= every < math.inf:
        raise ValueError('every is a number of game seconds from %d, not %r' % (EVERY_LEAST_S, every))
    if not isinstance(why, str) or not why.strip():
        raise ValueError('why is needed: what no ready-made rule does for you here')
    code, saved = entry.get('code'), entry.get('routine')
    if (code is None) == (saved is None):
        raise ValueError('give code, or routine (the name of a saved one)')
    if saved is not None:
        code = routine(saved)
    if not isinstance(code, str) or not code.strip():
        raise ValueError('code is the text of a TypeScript function body')
    rule = CustomRule(name, code, every, ' '.join(why.split()), bridge)
    if saved is not None:
        rule.settings['routine'] = saved
    return rule


# -- what the code gets ---------------------------------------------------------------------------------------------------
_UNIT = ('id', 'type', 'x', 'y', 'military', 'hp', 'max_hp', 'idle', 'inside', 'job', 'at', 'gathers', 'group')
_BUILDING = ('id', 'type', 'x', 'y', 'hp', 'max_hp', 'queued', 'room')


def view_json(view):
    """The View as plain data for the code, with nothing in it that the player may not see: an object of another
    player's that the view does not show is not named as a unit's target either."""
    shown = {(e['who'], e['id']) for e in view.enemies}

    def thing(target):
        """A target as an order takes it: 12 for your own, '2:45' for another's."""
        if not target:
            return None
        who, oid = target
        return oid if who == view.me else '%d:%d' % (who, oid) if (who, oid) in shown else None
    cities = {c['index']: c['name'] for c in view.cities}
    units = [dict({k: u.get(k) for k in _UNIT}, goal=list(u['goal']) if u.get('goal') else None,
                  target=thing(u.get('target')), builds=thing(u.get('builds')), busy=bool(u.get('taken')))
             for u in view.units]
    return {
        't': view.t, 'me': view.me, 'age': view.age, 'age_index': view.age_index,
        'treasury': dict(view.treasury), 'per_min': dict(view.per_min),
        'claimed': {r: view.spoken.get(r, 0) for r in RES_NAMES},
        'pop': view.pop, 'pop_cap': view.pop_cap, 'techs': dict(view.techs),
        'units': units,
        'army': [u for u in units if u['military']],
        'idle_citizens': [u for u, own in zip(units, view.units) if own.get('idle') and roster.is_citizen(own)],
        'buildings': [dict({k: b.get(k) for k in _BUILDING}, built=b.get('built') is not False,
                           city=cities.get(b.get('city'))) for b in view.buildings],
        'cities': [{'name': c['name'], 'x': c['tx'], 'y': c['ty'], 'radius': c['radius']} for c in view.cities],
        'goods': [{'type': g['type'], 'x': g['x'], 'y': g['y']} for g in view.goods],
        'caravan_max': view.caravan_max,
        'enemies': [{k: e[k] for k in ('who', 'id', 'type', 'x', 'y', 'military')} for e in view.enemies],
        'wonders': [{k: w[k] for k in ('who', 'name', 'id', 'percent')} for w in view.wonders]}


# -- what the code returns ------------------------------------------------------------------------------------------------
class Answer:
    """A run's return value, checked. orders: arguments as read_entry gives them."""

    def __init__(self, value):
        value = {} if value is None else value
        if not isinstance(value, dict) or set(value) - {'orders', 'wake', 'memo'}:
            raise RunError('return {orders, wake, memo}, each optional, not %s' % _short(value))
        orders = value.get('orders') or []
        if not isinstance(orders, list):
            raise RunError('orders is a list of orders, not %s' % _short(orders))
        if len(orders) > ORDERS:
            raise RunError('%d orders returned: at most %d a run' % (len(orders), ORDERS))
        self.orders = [_order(number, entry) for number, entry in enumerate(orders, 1)]
        wake = value.get('wake') or ''
        if not isinstance(wake, str) or len(wake) > WAKE_CHARS:
            raise RunError('wake is a text of at most %d characters' % WAKE_CHARS)
        self.wake = ' '.join(wake.split())
        self.keeps, self.memo = 'memo' in value, value.get('memo')
        size = len(json.dumps(self.memo, ensure_ascii=False))
        if size > MEMO_CHARS:
            raise RunError('memo is %d characters as JSON: at most %d are kept' % (size, MEMO_CHARS))

    def check_names(self, ask):
        """RunError for an order whose type is none the game knows. One that cannot be asked now passes."""
        for number, args in enumerate(self.orders, 1):
            verb = verb_of(args)
            if args.get('army') or verb not in planpick.KINDS or verb == 'build' and args.get('target') is not None:
                continue
            try:
                known = ask.resolve(args.get('type'), verb) is not None
            except ViewError:
                continue
            if not known:
                raise RunError('order %d: no %s type is called %s' % (number, planpick.KINDS[verb], args.get('type')))


def _short(value):
    return _cut(json.dumps(value, ensure_ascii=False), 60)


def _order(number, entry):
    """One returned order, checked as an entry of the list is, that also names who carries it out: the engine would
    pick for the others without a look at whom the rules must leave alone."""
    def bad(why):
        return RunError('order %d: %s' % (number, why))
    given = entry if isinstance(entry, dict) else {}
    if any(given.get(k) is not None for k in ('after', 'within')):
        raise bad('after and within are for the list; return the order again at a later run')
    if ('x' in given or 'y' in given) and None in (given.get('x'), given.get('y')):
        raise bad('x and y go together, each a number (NaN comes out as null)')
    args, _after, _within, why = read_entry(entry)
    if why:
        raise bad(why)
    if verb_of(args) in SITE_VERBS:
        raise bad('%s is for the list: give it with orders' % verb_of(args))
    ids = args.get('ids')
    if ids is not None:
        words = [str(w) for w in (ids if isinstance(ids, list) else str(ids).replace(',', ' ').split())]
        if not words or not all(w.isdecimal() or re.fullmatch(r'@[\w-]+', w) for w in words):
            raise bad('ids are ids of yours or @GROUP, not %s' % _short(ids))
        args['ids'] = words
    elif args.get('army'):
        if args.get('take') is None:
            take = {'type': args.pop('type', None), 'job': 'idle' if args.pop('idle', None) else None}
            args['take'] = {k: v for k, v in take.items() if v}
    elif args.get('take') is None and verb_of(args) not in NO_IDS:
        raise bad('%s: name who does it, with ids or take' % verb_of(args))
    return args


# -- one run --------------------------------------------------------------------------------------------------------------
class _Run:
    """One run of a rule's code on a thread of its own."""

    def __init__(self, rule, view, memo):
        self.wanted = True              # its answer may still be used
        self.answer = self.error = None
        self._rule, self._args = rule, (view, memo)
        self._thread = threading.Thread(target=self._work, name='plan-rule', daemon=True)
        self._thread.start()

    def _work(self):
        try:
            self.answer = self._rule.run(*self._args)
        except RunError as e:
            self.error = str(e)
        except Exception as e:          # the run's failure, never this thread's
            self.error = '%s: %s' % (type(e).__name__, e)

    @property
    def done(self):
        return not self._thread.is_alive()


class CustomRule:
    """A rule the agent wrote, from its going in to its end. bridge(path, args) -> {'v': value} or {'e': why not}
    carries out the calls its code makes."""

    def __init__(self, name, code, every, why, bridge):
        self.name, self.code, self.every, self.why = name, code, every, why
        self.settings = {'rule': KIND, 'every': every, 'why': why}      # as the full report shows them
        self._bridge = bridge
        self._run = None
        self._next = -math.inf          # game time of the next run
        self._memo = None               # what the code keeps
        self._failed = 0                # runs in a row
        self._woke = ''                 # the wake text the last run gave, without its numbers
        self._word = self._needs = ''   # for the report; what the agent must put right
        self._refused = []              # orders the game refused, by their text
        self._again = False             # the last run left something to put right as the one before it did
        self._blocked = {}              # tile where a building was refused -> game time

    # -- the code -------------------------------------------------------------------------------------------------
    def _read(self, path, args):
        if path not in READ_ONLY:
            return {'e': 'a rule only reads the match, so it may not call %s; return your orders: {orders: [...]}' % path}
        return self._bridge(path, args)

    def run(self, view, memo):
        """The code's Answer for a view_json; RunError. It takes up to RUN_S, longer when the code cannot be stopped."""
        res = sandbox.run(self.code, self._read, timeout_ms=RUN_S * 1000, memory_mb=MEMORY_MB,
                          args={'view': view, 'memo': memo}, owner=self, names=('view', 'memo'))
        if res.timed_out:
            raise RunError('stopped: a run may take %d s' % RUN_S + (
                '; the code did not stop and still runs' if res.error == sandbox.ABANDONED else ''))
        if res.error:
            error = re.sub(r'^<anonymous>:\d+: ', '', res.error)
            raise RunError('%s: %s' % (res.at, error) if res.at else error)
        return Answer(res.value)

    def dry_run(self, view, ask=None):
        """What the code would order for this View, one text an order, with nothing sent or kept. RunError when the run
        fails. ask: a plan.Ask, to check the names in the orders."""
        answer = self.run(view_json(view), None)
        if ask is not None:
            answer.check_names(ask)
        return [describe(args) for args in answer.orders] + (['wake you: %s' % answer.wake] if answer.wake else [])

    # -- the rule -------------------------------------------------------------------------------------------------
    def forget(self):
        """Nothing may come of the run under way, and the next one starts as soon as it is over. Takes no lock."""
        run = self._run
        if run is not None:
            run.wanted = False

    def __call__(self, view, ask, settings, memo):
        self._hear(view, memo.get('replies', ()))
        wants, wake, run = [], '', self._run
        if run is not None and run.done:
            self._run = None
            if run.wanted:
                wants, wake = self._take_in(run, view, ask)
            else:
                self._next = view.t
        if self._run is None and view.t >= self._next:
            self._begin(view)
        stuck = planrule.stuck(memo, view.t, self._wrong())
        return Said(wants, self._word, stuck if self._again else '', wake=wake)

    def _wrong(self):
        """What the agent must put right, '' for nothing."""
        return self._needs or (planrule.refusal(self._refused[0]) if self._refused else '')

    def _begin(self, view):
        """A run on this view, unless something of the last one is still at work: then the rule skips its turn."""
        self._next = view.t + self.every
        if sandbox.abandoned(self):         # each turn it is still there counts, so the rule ends in time
            self._fail('the code of an earlier run did not stop and still runs')
        elif not sandbox.pending(self):
            self._run = _Run(self, view_json(view), self._memo)

    def _fail(self, why):
        self._failed += 1
        self._needs, self._refused, self._again = '', [], False
        if self._failed >= FAILURES:
            raise RuleOff('%d failed runs in a row, the last: %s; send it again, put right, to start it anew' % (
                self._failed, why))
        self._word = 'failed run %d of %d: %s' % (self._failed, FAILURES, why)

    def _take_in(self, run, view, ask):
        """([Want], the text to wake the agent with) of a run that is over."""
        answer, error = run.answer, run.error
        if error is None:
            try:
                answer.check_names(ask)
            except RunError as e:
                error = str(e)
        if error is not None:
            self._fail(error)
            return [], ''
        self._failed, before = 0, self._wrong()
        if answer.keeps:
            self._memo = answer.memo
        said = re.sub(r'\d+(?:[.,]\d+)*', '#', answer.wake)       # "8 of 12" and then "9 of 12" say the same
        wake = '' if said in ('', self._woke) else 'rule %s: %s' % (self.name, answer.wake)
        self._woke = said
        texts = {describe(args) for args in answer.orders}
        self._refused = [text for text in self._refused if text in texts]
        wants = self._wants(answer.orders, view, ask)
        self._again = bool(before and self._wrong())
        return wants, wake

    def _hear(self, view, replies):
        """What became of the last sends."""
        for want, kind in replies:
            if kind == 'ok' and want.text in self._refused:
                self._refused.remove(want.text)
            elif kind not in RETRY and kind not in ('ok', 'held') and want.text not in self._refused:
                self._refused.append(want.text)
            if kind == 'blocked':
                self._blocked[want.args.get('x'), want.args.get('y')] = view.t
        self._blocked = {tile: t for tile, t in self._blocked.items() if view.t - t < BLOCKED_S}

    # -- the orders -----------------------------------------------------------------------------------------------
    def _wants(self, orders, view, ask):
        """[Want] of the orders that can go now. The others are named in the word for the report, and a later run
        returns them again if it still wants them; what only the agent can put right goes into _needs."""
        funds, taken = planrule.free(view), {u['id'] for u in view.units if u.get('taken')}
        tried, wants, notes, self._needs = list(self._blocked), [], [], ''
        room = max(view.pop_cap - view.pop, 0)          # for units, less what this run's orders train
        for args in orders:
            text = describe(args)
            try:
                want, why, needs = self._want(args, text, view, ask, funds, taken, tried, room)
            except planpick.Failed as e:
                want, why, needs = None, str(e), True
            except planpick.There as e:             # nothing to send, and nothing to put right
                want, why, needs = None, str(e), False
            except ViewError as e:
                want, why, needs = None, str(e), False
            if want:
                planrule.spend(funds, want.cost)
                taken.update(i for i in ids_of(want.args) or () if i < FIRST_BUILDING_ID)
                if verb_of(want.args) == 'train':
                    room -= want.args['count'] * len(want.args['ids'])
                elif verb_of(want.args) == 'build':
                    tried.append((want.args.get('x'), want.args.get('y')))
                wants.append(want)
            elif why:
                notes.append('%s: %s' % (text, why))
                self._needs = self._needs or (notes[-1] if needs else '')
        more = len(notes) - TOLD
        self._word = '; '.join(notes[:TOLD]) + ('; %d more' % more if more > 0 else '')
        return wants

    def _want(self, args, text, view, ask, funds, taken, tried, room):
        """(Want, '', False), or (None, why it does not go now, whether that needs the agent)."""
        args = dict(args)
        if args.get('ids') is not None:
            ids = [i for i in _members(args['ids'], view) if i not in taken]
            if not ids:
                return None, 'its units have other orders', False
            args['ids'] = ids
        args, cost, why, into = ask.prepare(args, view, taken, tried)
        if args is None:                        # it is being researched already
            return None, '', False
        if why.startswith(planrule.POP_FULL) or not why and verb_of(args) == 'train' and not room:
            return None, planrule.POP_FULL, not view.pop_raised
        if why:
            return None, why, why in (NONE_OFFERS, 'no free site')
        if verb_of(args) == 'train':
            args, cost = self._fit(args, into, view, ask, room)
            if args is None:
                return None, WHY['full'], False
        elif verb_of(args) == 'use':
            cost = _button_cost(args, ask)
        why = planrule.short_of(funds, cost)
        if why:
            return None, why, False
        for b in ids_of(args) if verb_of(args) in ('train', 'research') else ():
            ask.picked[b] = ask.picked.get(b, 0) + int(args.get('count') or 1)
        return Want(args, cost, text), '', False

    @staticmethod
    def _fit(args, into, view, ask, room):
        """A training cut to what rules may queue and to the room for units (at least 1): (its arguments, the cost), or
        (None, None) when the queues are full. Each building queues the count."""
        queued = {b['id']: b.get('queued') or 0 for b in view.buildings}
        places = {b: planrule.QUEUED - queued.get(b, 0) - ask.picked.get(b, 0) for b in into or ()}
        ids = [b for b, n in places.items() if n > 0][:room]
        if not ids:
            return None, None
        count = min([int(args.get('count') or 1), room // len(ids)] + [places[b] for b in ids])
        cost = {r: v * count * len(ids) for r, v in planpick.price(ask, args, 'train').items()}
        return dict(args, ids=ids, count=count), cost


def _members(words, view):
    """The ids named, each @GROUP as its units now."""
    out = []
    for word in words:
        if word.startswith('@'):
            out += [u['id'] for u in view.units if u.get('group') == word[1:].lower()]
        else:
            out.append(int(word))
    return list(dict.fromkeys(out))


def _button_cost(args, ask):
    """What pressing a button of a building's panel takes from the stock, so that it stays within what the rule may
    spend: a lot at the Market, or something queued there. {} for a button that costs nothing the panel tells."""
    building = ids_of(args)[0]
    if building < FIRST_BUILDING_ID:
        return {}
    name = buttons.norm(args.get('button') or '')
    if name.startswith(('buy ', 'sell ')):
        lot = ask.market(building).get(name)
        if lot and name.startswith('sell '):
            return {name.split(' ', 1)[1]: LOT}
        if lot and lot['price'] is None:
            raise ViewError('the price cannot be read')
        return {'wealth': lot['price']} if lot else {}
    return next((dict(q['cost'] or {}) for q in ask.queueable(building) if q['name'] and buttons.norm(q['name']) in name),
                {})
