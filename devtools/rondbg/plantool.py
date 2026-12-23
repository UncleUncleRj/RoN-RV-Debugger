"""plantool.py: the MCP tool `plan`: its arguments, and the description, which is all an agent reads before playing.

What the engine can do is taken from its code (the order verbs, the rules of the pack), so the text cannot name a rule
or verb that is not there, nor leave one out. The agent re-reads all of it each turn, so a fact stands once: what an
argument means is in schema() only. A player's listing has the short text, without the rules and the rarer verbs;
api_reference({name: "plan"}) gives the full one.
"""
import planbrief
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
                        ('build', '{type, city} (Small City: none) or {type, city, count} or {type, x, y} or '
                                  '{target} (joins that site), no ids needed'),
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
Your turn: standing orders the engine carries out; sleeps until the next report.
Once per player and match: plan({handshake: {every: 60, intro: true}}). Then each turn ALL orders for the next \
minutes, or plan({}): the next report then comes later, up to 3 x every; news still at once.

Answers:
- refused: not in; went in: those are. Comes at once: send only the corrected ones, or plan({}) to sleep.
- no report yet: plan({}) again.
- NO HANDSHAKE, HANDSHAKE ENDED (rules and orders gone), HANDSHAKE without "ready" (clear its reason first): handshake.
- a message for you: answer in the next plan call (reply, to); resend only what did not go in.
- OUT OF SYNC: plan({resync: true}), check its report.

An order: {verb, ids or take, ...}. ids: from the report. target: your id, or "PLAYER:ID" for another's. x, y: tile. \
queue true: after what they do now.
%(groups)s
%(rare)sArmy: {army: true, order: move|attack-to|patrol|explore, x, y, ids|type|idle|take}.
On any order: after (a number or "last": once it is done), within (game seconds to start, else it fails; \
default: waits up to %(pay)d s for its price, %(within)d s for anything else). \
The engine collects what its price lacks.
take, for ids: {count, job (from the report: idle, wood, farms, mine ...), type, city, near (your cities)}, idle \
units first.

%(rules)s
Refused on Play-by-LMH.'''

_RARE = 'Rarer verbs (fields: api_reference({name: "order.order"})): %s.\n'

_SHORT_RULES = 'Rules: {rule: NAME, ...settings}. Their settings, and rarer verbs: api_reference({name: "plan"}).'

_BUDGET = '- %s (keep={resource: amount}): kept from all other rules, not your orders.' % BUDGET

_CUSTOM = ('- %s (name, every=%d, why, code or routine): your own TypeScript, returns orders; how: '
           'api_reference({name: "rule"}).' % (plancustom.KIND, plancustom.EVERY_S))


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


def _rules_text(rules):
    """The rules list of the full text."""
    lines = ['Rules:'] + [_rule_line(name, rule) for name, rule in rules.items()] + [_BUDGET, _CUSTOM]
    if not rules:
        lines.append('There are no other rules yet.')
    return '\n'.join(lines)


def _rare_text():
    """The verbs that _GROUPS leaves out, in one line."""
    shown = {verb for _name, verbs in _GROUPS for verb, _fields in verbs}
    return _RARE % ', '.join(v for v in VERBS_ALL if v not in shown)


def description(rules=None, short=False):
    """The tool's description, for the rules of the pack (planops.plan_rules()). short: one line in place of the rules
    and of the rarer verbs, which says where they are."""
    if short:
        rare, rules_text = '', _SHORT_RULES
    else:
        rare, rules_text = _rare_text(), _rules_text(planops.plan_rules() if rules is None else rules)
    groups = '\n'.join('%s: %s' % (name, ' | '.join(('%s %s' % verb).rstrip() for verb in verbs))
                       for name, verbs in _GROUPS)
    return _TEXT % {'groups': groups, 'rare': rare, 'within': planwords.WITHIN_S, 'pay': planwords.PAY_WITHIN_S,
                    'rules': rules_text}


def _array(items, desc):
    return {'type': 'array', 'items': items, 'description': desc}


def _typed(kind, desc):
    return {'type': kind, 'description': desc}


def schema():
    """The tool's inputSchema. What the callers of the op add (cont, call, got, slice_s, guides) is not the agent's to
    give."""
    return {'type': 'object', 'required': [], 'additionalProperties': False, 'properties': {
        'rules': _array({'type': 'object'}, 'Rules to add or replace: {rule, ...settings}.'),
        'orders': _array({'type': 'object'}, 'Orders to add to the list (1, 2 ...).'),
        'drop': _array({}, 'Rule names, order numbers, or "orders" for all.'),
        'undo': _typed('boolean', 'Dropped orders: also undone in the game.'),
        'first': _array({'type': 'integer'}, 'Order numbers to move to the front.'),
        'hold': _typed('boolean', 'Send nothing until false.'),
        'handshake': _typed('object', '{every: game seconds between reports, 10 to 300, intro: true (the last '
                                      "player's notes, lessons, guides, API)}"),
        'sync': _typed('object', '{every}: change it.'),
        'now': _typed('boolean', 'The report at once.'),
        'resync': _typed('boolean', 'Read the match anew; the full report.'),
        'reply': _typed('string', 'Your answer to the person.'),
        'to': {'description': 'Message number(s) it answers, "12" or [12, 14]; empty: all read so far.'},
        'check': _typed('boolean', 'It answers the last PLAY CHECK.'),
        'lesson': _typed('string', 'One line to keep for every match.'),
        'notes': _typed('string', 'What the next player of this match must know (%d characters, replaces the last); '
                                  'put them in a turn\'s call.' % planbrief.NOTES_MAX)}}
