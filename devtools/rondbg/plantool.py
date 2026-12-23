"""plantool.py: the MCP tool `plan`: its arguments, and the description, which is all an agent reads before playing.

What the engine can do is taken from its code (the order verbs, the rules of the pack), so the text cannot name a rule
or verb that is not there, nor leave one out.
"""
import plancustom
import planops
import planwords
from orders import VERBS_ALL
from ordertables import COMBAT_STANCES
from plan import BUDGET
from plangoal import MARGIN

# the verbs of normal play, one line of the description a group: (verb, what follows it); ids go with each unless the
# group says otherwise. The rest of VERBS_ALL is named in one line.
_GROUPS = (
    ('Fight and move', (('move', '{x, y}'), ('attack', '{target} or {x, y}'), ('patrol', '{x, y}'),
                        ('guard', '{target}'), ('garrison', '{target}'), ('halt', ''),
                        ('stance', '{stance: %s}' % '/'.join(COMBAT_STANCES)))),
    ("Citizens' work", (('gather', '{target} or {x, y}'),
                        ('build', '{type, city} or {type, city, count} or {type, x, y} or {target} (sends Citizens to a site already there), '
                                  'no ids needed'),
                        ('repair', '{target}'),
                        ('pause-build', '{target} (keeps the site)'),
                        ('cancel-build', '{target} (refunds the rest)'))),
    ('Production, no ids', (('train', '{type, count}'), ('research', '{type}'),
                            ('collect', '{amounts: {metal: 300}} (until the stock holds +%d%%, kept for the '
                                        'order after it)' % MARGIN))),
    ('Buildings', (('rally', '{x, y}'), ('eject', ''), ('unqueue', '{slot} (0 = front)'))),
    ('Others', (('use', '{button} (from game.options)'), ('disband', ''),
                ('come-out', ''))),
)
GROUP_NAMES = tuple(name for name, _verbs in _GROUPS)

_TEXT = '''\
Your turn: standing orders the engine carries out, and the next report.
Once per player and match: plan({handshake: {every: 60}}). Each turn: ALL orders for the next minutes, or plan({}); \
it sleeps until the next report.

Answers:
- refused: not in; went in: those are. Comes at once: send only the corrected ones, or plan({}) to sleep.
- no report yet: plan({}) again.
- NO HANDSHAKE, HANDSHAKE ENDED (rules and orders gone): handshake.
- HANDSHAKE: without "ready": clear its reason, handshake again.
- a message for you: reply; resend only if it says nothing went in.
- OUT OF SYNC: plan({resync: true}), check the full report first.

Arguments:
- handshake {every}: game seconds between reports, 10 to 300. sync {every}: change it.
- rules [{rule, ...settings}]: add or replace. orders [order, ...]: add to the list (1, 2 ...).
- drop [rule names, order numbers, or "orders" for all]; undo true: also undone in the game.
- first [order numbers]: to the front. hold true: send nothing until false.
- now true: the report at once. resync true: read anew, full report.

An order is {verb, ids or take, ...}. ids: from the report. target: an id of yours, or "PLAYER:ID" \
for another's. x, y: tile. queue true: after what they do now.
%(groups)s
Rarer verbs (fields: order.order in api_reference): %(rare)s.
Army: {army: true, order: move|attack-to|patrol|explore, x, y, ids|type|idle|take}.
On any order: after (a number or "last": once it is done), within (game seconds to start, else it fails; \
without it: waits up to %(pay)d s for its price, %(within)d s for anything else). \
The engine collects what its price lacks.
E.g. [{verb: "build", type: "Farm", city: "Boston", count: 5}, \
{verb: "build", type: "Market", city: "Boston", after: "last"}]
take, for ids: {count, job, city, type, near}, idle units first. job: from the report (idle, wood, \
farms, mine ...); city, near: your cities.

Rules:
%(rules)s
Refused on Play-by-LMH.'''

_BUDGET = '- %s (keep={resource: amount}): kept from all other rules, not your orders.' % BUDGET

_CUSTOM = ('- %s (name, every=%d, why, code or routine): your own TypeScript, returns orders; how: api_reference, '
           '`rule`.' % (plancustom.KIND, plancustom.EVERY_S))


def _rule_line(name, rule):
    """One rule of the pack in a line: its settings with their defaults, then what it does: the first line of its
    function's docstring, which is a whole sentence for that."""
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
    lines = [_rule_line(name, rule) for name, rule in rules.items()] + [_BUDGET, _CUSTOM]
    if not rules:
        lines.append('There are no other rules yet.')
    groups = '\n'.join('%s: %s' % (name, ' | '.join(('%s %s' % verb).rstrip() for verb in verbs))
                       for name, verbs in _GROUPS)
    shown = {verb for _name, verbs in _GROUPS for verb, _fields in verbs}
    return _TEXT % {'groups': groups, 'rare': ', '.join(v for v in VERBS_ALL if v not in shown),
                    'within': planwords.WITHIN_S, 'pay': planwords.PAY_WITHIN_S, 'rules': '\n'.join(lines)}


def _array(items, desc):
    return {'type': 'array', 'items': items, 'description': desc}


def _typed(kind, desc):
    return {'type': kind, 'description': desc}


def schema():
    """The tool's inputSchema. What the callers of the op add for its slices (cont, call, got, slice_s) is not the
    agent's to give."""
    return {'type': 'object', 'required': [], 'additionalProperties': False, 'properties': {
        'rules': _array({'type': 'object'}, 'Rules to add or change; {rule: "custom", name, every, why, code} is one you write.'),
        'orders': _array({'type': 'object'}, 'Orders to add.'),
        'drop': _array({}, 'Rule names, order numbers, "orders".'),
        'undo': _typed('boolean', 'Take the dropped orders back in the game.'),
        'first': _array({'type': 'integer'}, 'Order numbers to move to the front.'),
        'hold': _typed('boolean', 'Send nothing until false.'),
        'handshake': _typed('object', '{every: game seconds}: the first call of a player.'),
        'sync': _typed('object', '{every: game seconds}: other report times.'),
        'now': _typed('boolean', 'The report as it stands, at once.'),
        'resync': _typed('boolean', 'Read the match anew; the full report.')}}
