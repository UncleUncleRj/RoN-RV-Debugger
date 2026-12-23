"""planrule: what every rule of the pack is made of: the Rule type and its settings' check, and what rules share:
what may be spent, the answers to the last sends, types the game ignores, sites sent for, the order for one more
unit, and when a rule is stuck.

A rule is fn(view, ask, settings, memo) -> plan.Said, the settings filled (docs/standing-orders.md, section 6).
"""
import math
from dataclasses import dataclass, field

import planpick
import playcheck
from ordertables import RES_NAMES
from plan import Said, Want
from planclaims import SENT_S, STUCK_S

RETRY_S = 10.0          # game seconds before a refused order is sent again
QUEUED = 2              # units waiting in one building at most
# game seconds a queue may stand unchanged: longer than any training. unitrules.xml gives a Caravan or Merchant
# JOB_TIME 156 and a tenth more for each one made before; the unit of that number is not known, and even read as
# seconds with nine made before it is 296
STALL_S = 300.0
SHOWN_NEAR = 2          # tiles a new building may stand from where it was sent: less than to its neighbour
SITE_S = 30.0           # game seconds a building sent for may take to show
SITE_NEAR = 4           # tiles: a building this near the tile sent is the one
UNSHOWN = 2             # sent for and never seen this often in a row: the game ignores the type
POP_FULL = 'population limit'
LOCKED = ', waits for research'
LONG_WAIT_S = 600.0     # game seconds a rule waits for what research may bring, then it is the agent's to look at


class Absent(str):
    """What will not come by itself: the agent must see to it whatever else the rule gets done (said)."""


class Wait(str):
    """Why nothing goes out that passes by itself: a word of the report, never a stuck text (said)."""


@dataclass
class Rule:
    fn: object
    settings: dict = field(default_factory=dict)    # name -> default
    required: tuple = ()
    saves: bool = False                             # keeps back what it cannot pay yet
    kinds: dict = field(default_factory=dict)       # setting -> check(name, value) -> value
    whole: object = None                            # check(settings) of the settings together
    puts_up: object = None                          # puts_up(settings, memo, view, ask): the names it can put up
    first: bool = False                             # runs before the order list, so units and money are there for it
    takes: bool = False                             # may take units from the list's orders
    steers: bool = False                            # may give an order's units a target on their way: they stay its own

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
    return Wait('short of ' + ', '.join(lack)) if lack else ''


def spend(funds, cost):
    for r, v in cost.items():
        funds[r] = funds.get(r, 0) - v


def worse(why, more):
    """The reason to keep of two: the first that the agent must see to, else the first."""
    if not why or isinstance(why, Wait) and more and not isinstance(more, Wait):
        return more
    return why


def patient(memo, t, what):
    """Whether a rule still waits for `what`, called in each run that misses it: true until it reads as stuck
    LONG_WAIT_S game seconds after it was first missed. A gap between runs, such as a hold, counts STUCK_S at most."""
    awaited = memo.setdefault('awaited', {})        # what -> (game seconds it was missed, game time of the last run)
    seconds, last = awaited.get(what, (0.0, t))
    seconds += min(t - last, STUCK_S)
    awaited[what] = seconds, t
    return seconds < LONG_WAIT_S - STUCK_S          # stuck() takes the rest


def stuck(memo, t, why):
    """why, once the rule has been unable to act for STUCK_S game seconds; '' before. An empty why starts over. Each
    run of a rule ends here, so what it did not miss this time is no longer waited for (patient)."""
    awaited = memo.get('awaited', {})
    for what in [w for w, (_seconds, last) in awaited.items() if last != t]:
        del awaited[what]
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


# -- sends and their answers ----------------------------------------------------------------------------------------------
# memo['refused']: what was tried -> game time it was refused; memo['refusing']: what 'the game refuses ...' ends with
# -> what was tried, until an 'ok' for the same takes it back, so sending again does not start the stuck time over
def heard(memo, t, key, what, kind, name=None, have=False, at=None):
    """One answer to a send of `key`. name: the type that is left out once the game has done nothing about it twice
    (nothing), unless you have one (have). at: when it was sent. 'held' says nothing: it was never sent."""
    if kind == 'held':
        return
    refused, refusing = memo.setdefault('refused', {}), memo.setdefault('refusing', {})
    if kind == 'ok':
        refused.pop(key, None)
        refusing.pop(what, None)
        memo.setdefault('sent', {})[key] = t
        if name is not None:
            worked(memo, name)
        return
    at = t if at is None else at
    refused[key], refusing[what] = at, key
    if kind == 'nothing' and name is not None:
        nothing(memo, name, have, at)


def refused_lately(memo, t, key):
    """True for RETRY_S after `key` was refused."""
    at = memo.get('refused', {}).get(key)
    return at is not None and t - at < RETRY_S


def waits(memo, t, key):
    """True while `key` was refused lately, or taken so lately that the game may not show it yet."""
    return refused_lately(memo, t, key) or t - memo.get('sent', {}).get(key, -SENT_S) < SENT_S


def paused(memo, t):
    """True for RETRY_S after any refusal: for rules that would else try the next thing the game refuses at once."""
    return any(t - at < RETRY_S for at in memo.get('refused', {}).values())


def keep(memo, live):
    """Forget the refusals of what is not tried for any more: live(key) says what is."""
    for what, key in list(memo.get('refusing', {}).items()):
        if not live(key):
            del memo['refusing'][what]
    for key in [k for k in memo.get('refused', {}) if not live(k)]:
        del memo['refused'][key]


# -- buildings, and those sent for ----------------------------------------------------------------------------------------
def built(view, *types):
    """Your finished buildings of these types."""
    return [b for b in view.buildings if b['type_index'] in types and b['built'] is not False]


def worked_on(view):
    """The ids of the sites some unit of yours is building."""
    return {u['builds'][1] for u in view.units if u.get('builds') and u['builds'][0] == view.me}


def coming(view, *types):
    """Whether a building of these types (names or type indices; none given: any but a gathering one) is going up
    with a builder on it: what only it could do is then on its way."""
    on = worked_on(view)
    return any(b['built'] is False and b['id'] in on and
               (b['type_index'] in types or b['type'] in types if types else b['type_index'] not in playcheck.GATHER)
               for b in view.buildings)


def offered(ask, name):
    """Whether the Citizens' build menu lets you put one up now (a name or a type index), money apart."""
    index = name if isinstance(name, int) else ask.resolve(name, 'build')
    return any((m['type'] == index or m['name'].lower() == str(name).lower()) and m['why'] != planpick.WHY['other']
               for m in ask.menu())


def absent(view, ask, memo, why, *types, research=True):
    """why, the word for something that is not there, as said() takes it: the one place that tells whether it can
    still come by itself. types: the buildings (names or type indices) any of which would bring it; none when what
    should bring it stands. research: whether a technology may open it.
    On its way, by a builder, a rule or an order of the list: a Wait. A building you could put up now and nobody will:
    Absent. Not offered yet: a Wait while research goes on, for LONG_WAIT_S at most (patient)."""
    if types and (coming(view, *types) or
                  any(n in types or ask.resolve(n, 'build') in types for n in view.planned)):
        return Wait(why)
    if research and not any(offered(ask, n) for n in types) and patient(memo, view.t, why) and view.opening:
        return Wait(why + LOCKED)
    return Absent(why)


def no_maker(view, ask, memo, name, line):
    """The reason (absent) that no building offers the unit `name`; line: the first type of its line. A building where
    it is trained is what is missing, unless one stands: a second would not offer it either."""
    makers = ask.makers(line)
    return absent(view, ask, memo, 'no building offers %s now' % name, *(() if built(view, *makers) else makers))


def shown(view, memo):
    """memo['sites']: (type name, city index, more) -> (game time, tile) of the builds the game took and does not show yet.
    One that shows is let go. One that never does was ignored: UNSHOWN times in a row leaves the type out. One whose
    city is lost says nothing about the game."""
    sites, unshown, counted = memo.setdefault('sites', {}), memo.setdefault('unshown', {}), set()
    cities = {c['index'] for c in view.cities}
    for key, (at, tile) in list(sites.items()):
        name, city = key[:2]
        if city in cities:
            if any(b['type'] == name and max(abs(b['x'] - tile[0]), abs(b['y'] - tile[1])) <= SHOWN_NEAR
                   for b in view.buildings):
                unshown.pop(name, None)
            elif view.t - at < SITE_S:
                continue
            elif (name, at) not in counted:                 # those sent for together count once
                counted.add((name, at))
                unshown[name] = unshown.get(name, 0) + 1    # its Citizen may have died on the way: once is not proof
                if unshown[name] >= UNSHOWN:
                    ignored(memo, name, any(b['type'] == name for b in view.buildings))
        del sites[key]


# -- the answer -----------------------------------------------------------------------------------------------------------
def said(view, memo, wants, word, why, saves=False, live=None, quiet=()):
    """A Said, and the one place that tells a stuck text from a word. Stuck is only what the agent must decide or put
    right; a Wait (short of money, a full or moving queue, a build of the rule's own under way, what may still come by
    itself) is a word, and so is a population limit that is being raised, for LONG_WAIT_S at the same limit. What was
    refused and has had no 'ok' since is stuck however the rest stands, and so is what is Absent. A type left out for
    the match is the whole word. live(key): what is still tried for, for a rule that keeps refusals by key; without it
    they all go once nothing is asked for. quiet: refusals of memo['refusing'] that are not stuck yet."""
    if why == POP_FULL and patient(memo, view.t, (POP_FULL, view.pop_cap)) and view.pop_raised:
        why = Wait(why)
    if live:
        keep(memo, live)
    waiting, why = (why, '') if isinstance(why, Wait) else ('', why)
    refusing = memo.get('refusing')
    if refusing:
        for name in memo.get('dead', ()):       # a dropped type is not asked for any more
            refusing.pop(name, None)
    standing = [what for what in refusing or () if what not in quiet]
    if standing and (live or wants or waiting):
        why = refusal(min(standing))
    elif wants and not isinstance(why, Absent):
        why = ''
    elif not why and refusing and not quiet:
        refusing.clear()                # nothing left to ask for
    if waiting and waiting not in word:
        word = ', '.join(filter(None, (word, waiting)))
    why = why or dead_word(memo)        # a type left out is for the agent to put right, whatever else goes on
    return Said(wants, dead_word(memo) or word, stuck(memo, view.t, why), saves=saves)


# -- one more unit --------------------------------------------------------------------------------------------------------
def train_replies(view, memo, has):
    """Work the answers to the last train sends into memo. has(name): whether you have a unit of the type. Every
    answer but 'ok' and 'held' is a refusal: that building is not asked again for RETRY_S (heard)."""
    for want, kind in memo.get('replies', ()):
        if want.args.get('verb') != 'train':
            continue
        name = want.args['type']
        key = want.args['ids'][0], name
        heard(memo, view.t, key, name, kind, name, has(name), at=memo.get('sent', {}).get(key, view.t))


def train(view, ask, memo, funds, building, names):
    """(Want for one more unit queued in `building`, '') or (None, why not). names: what the unit may be called
    there, the first the usual one."""
    for name in names:
        entry = planpick.queue_entries({'verb': 'train', 'type': name}, [building], None, ask)[building]
        if entry:
            break
    else:
        return None, '' if dead(memo, names[0]) else absent(view, ask, memo, 'no building offers %s now' % names[0])
    if dead(memo, name):
        return None, ''
    if refused_lately(memo, view.t, (building, name)):
        return None, refusal(name)
    if not entry['ok'] and entry['why'] != planpick.WHY['pay']:
        no = '%s: %s' % (name, entry['why'])
        return None, absent(view, ask, memo, no) if entry['why'] == planpick.WHY['avail'] else no
    cost = ask.price(name, 'train')
    if cost is None:
        return None, 'the price of %s cannot be read' % name
    why = short_of(funds, cost)
    if why:
        return None, why
    spend(funds, cost)
    memo.setdefault('sent', {})[building, name] = view.t
    return Want({'verb': 'train', 'ids': [building], 'type': name, 'count': 1}, cost, name), ''
