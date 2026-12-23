"""planneeds.py: what research an order of the list still waits for, and the technology a line's name means in one.

Part of the plan book (plan.py). Pure: it asks a plan.Ask.
"""
from orderwords import WHY
from planpick import There
from planwords import describe, verb_of

OPEN = ('waiting', 'under way')
COMING = ', on its way'


def _research(o):
    return not o.args.get('army') and verb_of(o.args) == 'research' and o.args.get('type') is not None


def name_level(o, orders, ask):
    """An order to research a line ('Commerce') becomes one for the level that means now: the first you have not that no
    other open order names. It stays that level, or it would never be done."""
    if not _research(o):
        return
    others = [x.args['type'] for x in orders if x is not o and x.state in OPEN and _research(x)]
    level = ask.line_level(o.args['type'], tuple(others))
    if level is None:
        return
    if not level:
        raise There(WHY['researched'])
    name, words = level
    o.args = dict(o.args, type=name)
    o.text = describe(dict(o.args, type=words))


def lacking(o, orders, techs, ask):
    """(what research the order's type needs first, whether that is on its way); ('', False) when it needs none.
    techs: the names the rules keep money back for or just sent for. On its way: being researched, or wanted by a rule
    or by another open order."""
    verb = '' if o.args.get('army') else verb_of(o.args)
    if verb not in ('build', 'train', 'research') or o.args.get('type') is None:
        return '', False
    words, missing = ask.needs(o.args['type'], verb)
    if not words:
        return '', False
    wanted = {ask.resolve(name, 'research') for name in techs if not isinstance(name, int)}
    wanted |= {name for name in techs if isinstance(name, int)}
    wanted |= {ask.resolve(x.args['type'], 'research') for x in orders if x is not o and x.state in OPEN and _research(x)}
    coming = any(index in wanted or ask.under_way(index) for index in missing)
    return 'needs ' + words + (COMING if coming else ''), coming
