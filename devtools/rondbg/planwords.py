"""planwords.py: the plan book's words: an order entry read and named, the engine's replies sorted.

Part of the plan book (plan.py).
"""
from ordertables import VERBS_ALL
from orderwords import QUEUE_WHY, REFUSED, WHY

WITHIN_S = 120.0                # game seconds an order may wait to start

RETRY = {'pay', 'can_queue', 'package_full', 'unfinished', 'pop_cap'}
_UNFINISHED = WHY['building'].split('the building ')[1]
_WORDS = (                      # the first kind whose words are in the text
    ('unfinished', (_UNFINISHED,)),
    ('can_queue', (REFUSED['can_queue'].split('{')[0], QUEUE_WHY[2], WHY['full'])),
    ('pay', (REFUSED['pay'].split('{')[0], WHY['pay'], QUEUE_WHY[5])),
    ('package_full', (REFUSED['package_full'].split(' (')[0], REFUSED['dropped'])),
    ('pop_cap', ('population limit', 'population cap')),
    ('blocked', ('the site is blocked',)),
    ('nothing', (': nothing',)),
)

ORDER_KEYS = {'verb', 'ids', 'x', 'y', 'target', 'type', 'count', 'stance', 'slot', 'queue', 'siege', 'button', 'on',
              'off', 'city', 'angle', 'name'}
ARMY_KEYS = {'army', 'order', 'x', 'y', 'ids', 'type', 'idle'}
ARMY_ORDERS = ('move', 'attack-to', 'patrol', 'explore')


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
    tile = '(%s, %s)' % (args.get('x'), args.get('y'))
    if verb == 'build':
        return '%s %s' % (kind, 'in %s' % args['city'] if args.get('city') is not None else 'at ' + tile)
    if verb == 'train':
        count = int(args.get('count') or 1)
        return '%d %s' % (count, kind) if count > 1 else str(kind)
    if verb == 'research':
        return str(kind)
    if args.get('target') is not None:
        return '%s %s' % (verb, args['target'])
    return '%s to %s' % (verb, tile) if args.get('x') is not None else verb


def read_entry(entry):
    """(args, after, within, '') of one order entry, or (None, None, None, why it is refused)."""
    bad = lambda why: (None, None, None, why)          # noqa: E731
    if not isinstance(entry, dict):
        return bad('an order is an object')
    args = dict(entry)
    after, within = args.pop('after', None), args.pop('within', WITHIN_S)
    army = bool(args.get('army'))
    unknown = sorted(set(args) - (ARMY_KEYS if army else ORDER_KEYS))
    if unknown:
        return bad('unknown field %s' % ', '.join(unknown))
    verb = verb_of(args)
    if verb not in (ARMY_ORDERS if army else VERBS_ALL):
        return bad('unknown %s %r' % ('army order' if army else 'verb', verb))
    if army and (args.get('x') is None or args.get('y') is None):
        return bad('an army order needs x and y')
    if not isinstance(within, (int, float)) or within <= 0:
        return bad('within is a number of game seconds above 0')
    return args, after, float(within), ''
