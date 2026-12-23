"""planwords.py: the plan book's words: an order entry read and named, the engine's replies sorted.

Part of the plan book (plan.py).
"""
import math

import planpickunits
from ordertables import RES_NAMES, VERBS_ALL
from ordertargets import target_of
from orderwords import QUEUE_WHY, REFUSED, UNREAD, WHY

PAUSE, CANCEL = SITE_VERBS = 'pause-build', 'cancel-build'      # the list's own: planpause.py carries them out

WITHIN_S = 120.0                # game seconds an order may wait to start when it does not say itself
PAY_WITHIN_S = 600.0            # and to have its price, which only comes in with time

RETRY = {'pay', 'can_queue', 'package_full', 'unfinished', 'pop_cap', 'unread'}
NONE_OFFERS = 'no building offers it yet'
PASSING = (WHY['pay'], WHY['full'])      # a building refusing for one of these still offers the thing
_UNFINISHED = WHY['building'].split('the building ')[1]
_WORDS = (                      # the first kind whose words are in the text
    ('unread', (UNREAD,)),
    ('unfinished', (_UNFINISHED,)),
    ('can_queue', (REFUSED['can_queue'].split('{')[0], QUEUE_WHY[2], WHY['full'])),
    ('pay', (REFUSED['pay'].split('{')[0], WHY['pay'], QUEUE_WHY[5])),
    ('package_full', (REFUSED['package_full'].split(' (')[0], REFUSED['dropped'])),
    ('pop_cap', ('population limit', 'population cap')),
    ('blocked', ('the site is blocked',)),
    ('nothing', (': nothing',)),
)

ORDER_KEYS = {'verb', 'ids', 'x', 'y', 'target', 'type', 'count', 'stance', 'slot', 'queue', 'siege', 'button', 'on',
              'off', 'city', 'angle', 'name', 'take'}
BUILD_MOST = 10                 # buildings one order may ask for
COLLECT = 'collect'             # the plan's own verb: save up amounts; nothing of it is sent to the game
ARMY_KEYS = {'army', 'order', 'x', 'y', 'ids', 'type', 'idle', 'take'}
ARMY_ORDERS = ('move', 'attack-to', 'patrol', 'explore')
_NUMBERS = (('count', True, 1), ('x', True, None), ('y', True, None), ('slot', True, 0), ('angle', False, None))


class GoalMean(str):
    """The owner of a send that collects for the goals of the list: which of their means it is."""


class ViewError(RuntimeError):
    """The match could not be read; the text says why in a few words. An Ask raises it for an answer it cannot read:
    what was asking changes nothing and tries again at the next tick."""


_GONE = (': not there (dead, or no such id of yours)', 'not your unit:', REFUSED['no_valid'])


def building_gone(error):
    """Whether a refusal says that what was to take the order is not there, or not yours any more."""
    return any(words in error for words in _GONE)


def classify(error):
    """A refusal or outcome line -> one of RETRY, 'blocked', 'nothing' or 'final'."""
    return next((kind for kind, words in _WORDS if any(w in error for w in words)), 'final')


def ids_of(args):
    """The ids named, as ints; None when none are named or some are not plain ids (@GROUP, PLAYER:ID)."""
    ids = args.get('ids')
    if isinstance(ids, str):
        ids = ids.replace(',', ' ').split()
    elif isinstance(ids, int):
        ids = [ids]
    if not ids or not all(str(i).isdigit() for i in ids):
        return None
    return [int(i) for i in ids]


def verb_of(args):
    return str(args.get('order') if args.get('army') else args.get('verb') or '').lower()


def describe(args):
    verb, kind = verb_of(args), args.get('type')
    if verb == COLLECT:
        return 'collect %s' % ', '.join('%g %s' % (n, r) for r, n in args['amounts'].items())
    tile = '(%s, %s)' % (args.get('x'), args.get('y'))
    if verb == 'build' and args.get('target') is not None:
        count = len(ids_of(args) or ()) or (args.get('take') or {}).get('count') or int(args.get('count') or 1)
        return '%s to #%s' % ('%d Citizens' % count if count > 1 else 'a Citizen', str(args['target']).split(':')[-1])
    if verb == 'build':
        if args.get('city') is None and args.get('x') is None:
            return str(kind)
        return '%s %s' % (kind, 'in %s' % args['city'] if args.get('city') is not None else 'at ' + tile)
    if verb == 'train':
        count = int(args.get('count') or 1)
        return '%d %s' % (count, kind) if count > 1 else str(kind)
    if verb == 'research':
        return str(kind)
    if args.get('target') is not None:
        return '%s %s%s' % (verb, '#' if verb in SITE_VERBS else '', args['target'])
    return '%s to %s' % (verb, tile) if args.get('x') is not None else verb


def _number(value, whole=True):
    """value as an int (whole) or a float, numeric text included; None when it is not one."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not whole:
        return number if math.isfinite(number) else None
    return int(number) if number.is_integer() else None


def _bare(value):
    """Ids as given, without the '#' the reports write them with."""
    if isinstance(value, (list, tuple)):
        return [_bare(v) for v in value]
    return value.replace('#', '') if isinstance(value, str) else value


def _read_collect(args):
    """Why a collect without its `after` and `within` is refused, '' when it is good."""
    unknown = sorted(set(args) - {'verb', 'amounts'})
    if unknown:
        return 'collect takes amounts, after and within, not %s' % ', '.join(unknown)
    amounts = args.get('amounts')
    if not isinstance(amounts, dict) or not amounts:
        return 'collect needs amounts: {resource: number}'
    odd = [str(r) for r in amounts if r not in RES_NAMES]
    if odd:
        return 'collect: there is no resource %s: %s' % (', '.join(odd), ', '.join(RES_NAMES))
    numbers = {r: _number(n, False) for r, n in amounts.items()}
    if any(n is None or n <= 0 for n in numbers.values()):
        return 'collect: each amount is a number above 0'
    args['amounts'] = numbers
    return ''


def _name_site(verb, args):
    """Give the args of a pause or cancel the site as their target, named so or as the one of ids; '' or why not."""
    ids, target = args.pop('ids', None), args.get('target')
    others = sorted(k for k in args if k not in ('verb', 'target') and args[k] is not None)
    if others:
        return '%s names only the site: not with %s' % (verb, ', '.join(others))
    if ids is not None:
        named = ids_of({'ids': ids}) or ()
        if len(named) != 1 or target is not None:
            return '%s: name one site, as target' % verb
        args['target'] = target = named[0]
    if target is None or target_of(args, 0)[1] is None:
        return '%s: the target is a building id, not %r' % (verb, target)
    return ''


def several(entry):
    """How many buildings a build order asks for when it is more than one: 0 for any other, or why it cannot."""
    if not isinstance(entry, dict) or verb_of(entry) != 'build' or _number(entry.get('count')) in (None, 1) or \
            any(entry.get(k) is not None for k in ('target', 'x', 'y')):        # at one place: the Citizens' number
        return 0
    count = _number(entry['count'])
    if not 1 < count <= BUILD_MOST:
        return 'count: 1 to %d buildings in one order' % BUILD_MOST
    if entry.get('city') is None or entry.get('ids') is not None:
        return 'count: name the city, and no ids'
    return count


def read_entry(entry):
    """(args, after, within, '') of one order entry, within None when it gives none; or (None, None, None, why it is
    refused)."""
    bad = lambda why: (None, None, None, why)          # noqa: E731
    if not isinstance(entry, dict):
        return bad('an order is an object')
    args = dict(entry)
    for key in ('ids', 'target'):
        if args.get(key) is not None:
            args[key] = _bare(args[key])
    after, within = args.pop('after', None), args.pop('within', None)
    army = bool(args.get('army'))
    collect = not army and verb_of(args) == COLLECT
    why = _read_collect(args) if collect else ''
    if why:
        return bad(why)
    unknown = [] if collect else sorted(set(args) - (ARMY_KEYS if army else ORDER_KEYS))
    if unknown:
        return bad('unknown field %s' % ', '.join(unknown))
    verb = verb_of(args)
    if not collect and verb not in (ARMY_ORDERS if army else VERBS_ALL + SITE_VERBS):
        return bad('unknown %s %r' % ('army order' if army else 'verb', verb))
    if army and (args.get('x') is None or args.get('y') is None):
        return bad('an army order needs x and y')
    if verb in SITE_VERBS:
        why = _name_site(verb, args)
        if why:
            return bad(why)
    if verb == 'build' and args.get('target') is not None:
        if any(args.get(k) is not None for k in ('type', 'x', 'y', 'city')):
            return bad('build: name a target, or a type with a place, not both')
        if target_of(args, 0)[1] is None:
            return bad('build: the target is a building id, not %r' % (args['target'],))
    if args.get('take') is not None:
        try:
            args['take'] = planpickunits.read_take(verb, army, args['take'], args.get('ids'), args.get('type') if army
                                                   else None, args.get('idle'))
        except ValueError as e:
            return bad(str(e))
    for key, whole, least in _NUMBERS:
        if args.get(key) is None:
            continue
        args[key] = _number(args[key], whole)
        if args[key] is None or (least is not None and args[key] < least):
            return bad('%s is a %snumber%s, not %r' % (key, 'whole ' if whole else '',
                                                       '' if least is None else ' from %d' % least, entry[key]))
    given, within = within is not None, _number(within, False)
    if given and (within is None or within <= 0):
        return bad('within is a number of game seconds above 0')
    if after not in (None, 'last'):
        after = _number(after)
        if after is None:
            return bad('after is an order number or "last", not %r' % entry['after'])
    return args, after, within, ''
