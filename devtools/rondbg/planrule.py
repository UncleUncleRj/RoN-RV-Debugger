"""planrule: what every rule of the pack is made of: the Rule type and its settings' check, and what rules share:
what may be spent, the answers to the last sends, types the game ignores, the order for one more unit, and when a
rule is stuck.

A rule is fn(view, ask, settings, memo) -> plan.Said, the settings filled (docs/standing-orders.md, section 6).
"""
import math
from dataclasses import dataclass, field

import planpick
from ordertables import RES_NAMES
from plan import Said, Want

STUCK_S = 30.0          # game seconds a rule wants to act and cannot before it says so
RETRY_S = 10.0          # game seconds before a refused order is sent again
QUEUED = 2              # units waiting in one building at most
# game seconds a queue may stand unchanged: longer than any training. unitrules.xml gives a Caravan or Merchant
# JOB_TIME 156 and a tenth more for each one made before; the unit of that number is not known, and even read as
# seconds with nine made before it is 296
STALL_S = 300.0


@dataclass
class Rule:
    fn: object
    settings: dict = field(default_factory=dict)    # name -> default
    required: tuple = ()
    saves: bool = False                             # keeps back what it cannot pay yet
    kinds: dict = field(default_factory=dict)       # setting -> check(name, value) -> value
    whole: object = None                            # check(settings) of the settings together

    @property
    def name(self):
        return self.fn.__name__.replace('_', '-')

    def check(self, settings):
        """The settings with the defaults filled in. ValueError in one line."""
        unknown = sorted(set(settings) - set(self.settings))
        if unknown:
            raise ValueError('unknown setting %s: %s takes %s' % (', '.join(unknown), self.name,
                                                                  ', '.join(self.settings) or 'none'))
        missing = [k for k in self.required if settings.get(k) is None]
        if missing:
            raise ValueError('%s needs %s' % (self.name, ', '.join(missing)))
        out = dict(self.settings)
        for k, value in settings.items():
            out[k] = self.kinds[k](k, value) if k in self.kinds else value
        if self.whole:
            self.whole(out)
        return out

    def __call__(self, view, ask, settings, memo):
        return self.fn(view, ask, {**self.settings, **settings}, memo)


def number(name, value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError('%s is a whole number from 0, not %r' % (name, value))
    return value


def amounts(resources):
    """A check for a {resource: number} setting of these resources."""
    def check(name, value):
        if not isinstance(value, dict) or set(value) - set(resources) or any(
                isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < math.inf
                for v in value.values()):
            raise ValueError('%s is {resource: number} of %s' % (name, ', '.join(resources)))
        return dict(value)
    return check


# -- what may be spent ----------------------------------------------------------------------------------------------------
def free(view):
    """{resource: what this rule may spend}: the stock less what orders, earlier rules and the budget speak for."""
    return {r: view.treasury.get(r, 0) - view.spoken.get(r, 0) for r in RES_NAMES}


def short_of(funds, cost):
    """'short of food' for what funds cannot cover (no amounts: the text must not move), '' when they cover it."""
    lack = [r for r in RES_NAMES if cost.get(r, 0) > max(funds.get(r, 0), 0)]
    return 'short of ' + ', '.join(lack) if lack else ''


def spend(funds, cost):
    for r, v in cost.items():
        funds[r] = funds.get(r, 0) - v


def stuck(memo, t, why):
    """why, once the rule has been unable to act for STUCK_S game seconds; '' before. An empty why starts over."""
    if not why:
        memo.pop('stuck_since', None)
        return ''
    return why if t - memo.setdefault('stuck_since', t) >= STUCK_S else ''


def unmoved(memo, t, state):
    """Whether `state` (what a queue holds, the units that came of it) has been the same for longer than STALL_S:
    until then something may simply be training. Call it each run, so that a change is seen."""
    if memo.get('state') != state:
        memo['state'], memo['moved'] = state, t
    return t - memo['moved'] > STALL_S


# -- the answers, and types the game ignores ------------------------------------------------------------------------------
def refusal(name):
    return 'the game refuses %s' % name


def nothing(memo, name, have, at):
    """The game did nothing with a send for type `name` made at game time `at`. Twice in a row, RETRY_S apart or
    more, is taken as ignored(): one time has passing causes (another unit left the queue, a late turn)."""
    first = memo.setdefault('nothings', {}).setdefault(name, at)
    if at - first >= RETRY_S:
        ignored(memo, name, have)


def worked(memo, name):
    memo.get('nothings', {}).pop(name, None)


def ignored(memo, name, have):
    """The game ignores type `name`: it is left out for the match, unless you have one, which shows that your
    nation can make it."""
    if not have:
        memo.setdefault('dead', set()).add(name)


def dead(memo, name):
    return name in memo.get('dead', ())


def dead_word(memo):
    return '; '.join('%s: the game ignores it, left out for this match' % n for n in sorted(memo.get('dead', ())))


# -- a rule's buildings and answer ----------------------------------------------------------------------------------------
def built(view, *types):
    """Your finished buildings of these types."""
    return [b for b in view.buildings if b['type_index'] in types and b['built'] is not False]


def said(view, memo, wants, word, why):
    """A Said: stuck when nothing is wanted and why says so, or when what is wanted was refused and no 'ok' has
    come since. A type left out for the match is the whole word."""
    refusing = memo.get('refusing')
    if refusing:
        refusing.difference_update(memo.get('dead', ()))        # a dropped type is not asked for any more
    if wants:
        why = refusal(min(refusing)) if refusing else ''
    elif not why and refusing:
        refusing.clear()                # nothing left to ask for
    return Said(wants, dead_word(memo) or word, stuck(memo, view.t, why))


# -- one more unit --------------------------------------------------------------------------------------------------------
def train_replies(view, memo, has):
    """Work the answers to the last train sends into memo. has(name): whether you have a unit of the type. Every
    answer but 'ok' and 'held' (never sent: it says nothing about the game) is a refusal: that building is not asked
    again for RETRY_S, and memo['refusing'] holds the name until an 'ok'."""
    refusing = memo.setdefault('refusing', set())
    for want, kind in memo.get('replies', ()):
        if want.args.get('verb') != 'train':
            continue
        name, building = want.args['type'], want.args['ids'][0]
        if kind == 'ok':
            refusing.discard(name)
            worked(memo, name)
        elif kind != 'held':
            at = memo.get('sent', {}).get((building, name), view.t)
            memo.setdefault('refused', {})[building, name] = at
            refusing.add(name)
            if kind == 'nothing':
                nothing(memo, name, has(name), at)


def train(view, ask, memo, funds, building, names):
    """(Want for one more unit queued in `building`, '') or (None, why not). names: what the unit may be called
    there, the first the usual one."""
    for name in names:
        entry = planpick.queue_entries({'verb': 'train', 'type': name}, [building], None, ask)[building]
        if entry:
            break
    else:
        return None, '' if dead(memo, names[0]) else 'no building offers %s now' % names[0]
    if dead(memo, name):
        return None, ''
    if view.t - memo.get('refused', {}).get((building, name), -math.inf) < RETRY_S:
        return None, refusal(name)
    if not entry['ok'] and entry['why'] != planpick.WHY['pay']:
        return None, '%s: %s' % (name, entry['why'])
    cost = ask.price(name, 'train')
    if cost is None:
        return None, 'the price of %s cannot be read' % name
    why = short_of(funds, cost)
    if why:
        return None, why
    spend(funds, cost)
    memo.setdefault('sent', {})[building, name] = view.t
    return Want({'verb': 'train', 'ids': [building], 'type': name, 'count': 1}, cost, name), ''
