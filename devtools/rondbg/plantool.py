"""plantool.py: the MCP tool `plan`: its arguments, and the description, which is all an agent reads before playing.

What the engine can do is taken from its code (the order verbs, the rules of the pack), so the text cannot name a rule
or verb that is not there, nor leave one out.
"""
import planops
import planwords
from orders import VERBS_ALL
from plan import BUDGET

_TEXT = '''\
Your turn: standing orders the engine carries out, and the next report.
Once a match: plan({handshake: {every: 60}}). Then each turn: plan with your changes, or plan({}). It sleeps until the \
next report and returns it. OUT OF SYNC: plan({resync: true}). HANDSHAKE ENDED: handshake again.

Arguments, all optional:
- handshake {every}: first call of a player; every: game seconds between reports, 10 to 300. sync {every}: change it.
- rules [{rule, ...settings}]: add or replace standing rules. orders [order, ...]: add to the list (numbered 1, 2 ...).
- drop [rule names, order numbers, or "orders" for all]; undo true: also take those orders back in the game.
- first [order numbers]: move to the front, served first. hold true: send nothing until false.
- now true: the report at once. resync true: read the match anew, give the full report.

An order is {verb, ...}: %(verbs)s.
Fields: ids or take; x, y (tile); target (id); type (name); count; city (name); button (use). An army order is \
{army: true, order: move|attack-to|patrol|explore, x, y, ids|type|idle|take}.
Also: after (an order number or "last": starts when that one is done), within (game seconds to get started, default \
%(within)d, then it fails).
train, research: no ids. build {type, city} or {type, x, y}: no ids needed; {target} sends Citizens to a site.
Example: orders [{verb: "build", type: "Market", city: "Boston"}, {verb: "train", type: "Merchant", after: "last"}]
take, in place of ids: {count, job, city, type, near}, all optional: units picked by description, idle first. job: as \
the report names them (idle, wood, farms, mine ...); city, near: your city names.

Rules:
%(rules)s
Refused on Play-by-LMH.'''

_BUDGET = '- %s (keep={resource: amount}): holds that much back from all other rules, not from your orders.' % BUDGET


def _rule_line(name, rule):
    """One rule of the pack in a line: its settings with their defaults, then what it does."""
    required = getattr(rule, 'required', ())
    settings = ', '.join('%s (must be set)' % key if key in required else
                         key if value is None else '%s=%s' % (key, _short(value))
                         for key, value in getattr(rule, 'settings', {}).items())
    doc = (getattr(getattr(rule, 'fn', rule), '__doc__', None) or '').strip() if rule is not None else ''
    return '- %s%s%s' % (name, ' (%s)' % settings if settings else '',
                         ': ' + doc.split('\n')[0] if doc else '')


def _short(value):
    if isinstance(value, dict):
        return '{%s}' % ', '.join('%s %s' % item for item in value.items())
    if isinstance(value, (list, tuple)):
        return '[%s]' % ', '.join(str(x) for x in value)
    return str(value).lower() if isinstance(value, bool) else str(value)


def description(rules=None):
    """The tool's description, for the rules of the pack (planops.plan_rules())."""
    rules = planops.plan_rules() if rules is None else rules
    lines = [_rule_line(name, rule) for name, rule in rules.items()] + [_BUDGET]
    if not rules:
        lines.append('There are no other rules yet: play with orders.')
    return _TEXT % {'verbs': ', '.join(VERBS_ALL), 'within': planwords.WITHIN_S, 'rules': '\n'.join(lines)}


def _array(items, desc):
    return {'type': 'array', 'items': items, 'description': desc}


def _typed(kind, desc):
    return {'type': kind, 'description': desc}


def schema():
    """The tool's inputSchema. What the callers of the op add for its slices (cont, call, got, slice_s) is not the
    agent's to give."""
    return {'type': 'object', 'required': [], 'additionalProperties': False, 'properties': {
        'rules': _array({'type': 'object'}, 'Rules to add or change.'),
        'orders': _array({'type': 'object'}, 'Orders to add.'),
        'drop': _array({}, 'Rule names, order numbers, "orders".'),
        'undo': _typed('boolean', 'Take the dropped orders back in the game.'),
        'first': _array({'type': 'integer'}, 'Order numbers to move to the front.'),
        'hold': _typed('boolean', 'Send nothing until false.'),
        'handshake': _typed('object', '{every: game seconds}: the first call of a player.'),
        'sync': _typed('object', '{every: game seconds}: other report times.'),
        'now': _typed('boolean', 'The report as it stands, at once.'),
        'resync': _typed('boolean', 'Read the match anew; the full report.')}}
