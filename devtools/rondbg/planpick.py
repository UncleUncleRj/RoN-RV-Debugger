"""planpick.py: which of your buildings queues a train or research, and why none of those named can.

Part of the plan book (plan.py). Pure: it asks a plan.Ask and reads a plan.View.
"""
from orderwords import WHY
from planpickunits import _of_type
from planwords import NONE_OFFERS, PASSING, ViewError, describe, ids_of, verb_of

KINDS = {'build': 'building', 'train': 'unit', 'research': 'technology'}     # what each verb's name names


class Failed(Exception):
    """An order that cannot start, ever."""


STANDS = 'it stands already'
ALREADY = (STANDS, WHY['researched'])           # what There says: done with nothing sent


class There(Exception):
    """What the order asks for is there already: the order is done. str() is what the report says of it."""


def price(ask, args, verb):
    cost = ask.price(args.get('type'), verb)
    if cost is None:               # no cost is known: it must not go out as if it were free
        raise Failed('no one %s type is called %s' % (KINDS[verb], args.get('type')))
    return cost


def researched(args, index):
    """What two research orders for one technology share."""
    return str(args.get('type')).strip().lower() if index is None else index


def own_unit(o, view, ask):
    """A nation with a unit of its own, or one upgraded since, has it under another name than the agent may use. Once
    such a unit is to be had, the order's type (of a train, or of its take) becomes its name, and the order's text says
    both."""
    take = o.args.get('take') or {}
    training = not o.args.get('army') and verb_of(o.args) == 'train'
    wanted = o.args.get('type') if training else take.get('type')
    if wanted is None or not training and _of_type(view.units, wanted):
        return
    index = ask.resolve(wanted, 'train')
    if index is None:
        return
    found = _units_offered(o, view, ask) if training else _units_had(view)
    if any(t == index for t, _name in found):
        return
    own = next((name for t, name in found if index in ask.line(t)), None)
    if own is None:
        return
    said = '%s (%s here)' % (wanted, own)
    if training:
        o.args = dict(o.args, type=own)
        o.text = describe(dict(o.args, type=said))
    else:
        o.args = dict(o.args, take=dict(take, type=own))
        o.text = '%s, %s' % (o.text, said)


def _units_offered(o, view, ask):
    """[(type index, name)] of the units the order's buildings offer, or every finished one, each type asked once."""
    ids, asked, out = set(ids_of(o.args) or ()), set(), []
    for b in sorted(view.buildings, key=lambda b: b['id']):
        if b.get('built') is False or b['type'] in asked or ids and b['id'] not in ids:
            continue
        asked.add(b['type'])
        try:
            out += [(q['type'], q['name']) for q in ask.queueable(b['id']) if q.get('kind') == 'unit']
        except ViewError:
            continue
    return out


def _units_had(view):
    """[(type index, name)] of your units' types, the most numerous first."""
    types = [(u['type_index'], u['type']) for u in view.units]
    return sorted(set(types), key=lambda t: (-types.count(t), t))


def find_building(o, args, view, ask, picked, researching):
    """(args, cost, reason) of a train or research that names no ids, as plan.Book prepares an order (args None:
    nothing is to be sent): the finished building that offers the thing and has the shortest queue, the lowest id on
    a tie. picked: building id -> orders queued in it this tick; researching: the technologies sent for this tick."""
    verb = verb_of(args)
    o.index = ask.resolve(args.get('type'), verb)
    each = price(ask, args, verb)
    count = 1
    if verb == 'research':
        state = ask.research(args.get('type'))
        if state == 'under way' or (state == 'done' and o.note):
            return None, {}, ''
        if state == 'done':
            raise There(WHY['researched'])
    else:
        count = int(args.get('count') or 1) - o.got
        if o.got:
            args['count'] = count
    cost = {r: v * count for r, v in each.items()}
    if verb == 'research' and researched(args, o.index) in researching:
        return args, cost, WHY['researching']
    if verb == 'train' and view.pop >= view.pop_cap:
        return args, cost, 'population limit (%d of %d)' % (view.pop, view.pop_cap)
    queued = {b['id']: b.get('queued') or 0 for b in view.buildings if b.get('built') is not False}
    entries = _offers(args, view, queued, o.index, ask)
    offering = [b for b, q in entries.items() if q and (q['ok'] or q['why'] in PASSING) and
                (verb == 'train' or q.get('kind') != 'unit')]
    if not offering:
        return args, cost, NONE_OFFERS
    room = [b for b in offering if entries[b]['why'] != WHY['full']]
    if not room:
        return args, cost, WHY['full']
    building = min(room, key=lambda b: (queued[b] + picked.get(b, 0), b))
    args['ids'], o.into = [building], [building]
    return args, cost, ''


def _offers(args, view, ids, index, ask):
    """queue_entries of the finished buildings `ids`, asking one of each type first and its fellows only when
    that one lists the thing at all. A building that cannot be read is left out; ViewError when none can."""
    kinds, entries, unread = {}, {}, None
    for b in sorted((b for b in view.buildings if b['id'] in ids), key=lambda b: b['id']):
        kinds.setdefault(b['type'], []).append(b['id'])
    for fellows in kinds.values():
        listed = None                   # not known until one of the type is read
        for b in fellows:
            if listed is False:
                break
            try:
                found = queue_entries(args, [b], index, ask)
            except ViewError as e:
                unread = e
                continue
            entries.update(found)
            if listed is None:
                listed = found[b] is not None
    if unread and not entries:
        raise unread
    return entries


def queue_entries(args, ids, index, ask):
    """{building: what queueable says of the type there, None when it does not offer it}."""
    name = str(args.get('type')).lower()
    train = verb_of(args) == 'train'

    def entry(building):
        found = [q for q in ask.queueable(building)
                 if (q.get('type') == index if index is not None else q['name'].lower() == name)]
        if not train:           # a unit of the name is not its research
            return next((q for q in found if q.get('kind') != 'unit'), next(iter(found), None))
        # an upgrade to the unit is not the unit: a building offering only that does not have it yet
        unit = next((q for q in found if q.get('kind') != 'upgrade'), None)
        return unit or (dict(found[0], ok=False, why=WHY['avail']) if found else None)
    return {b: entry(b) for b in ids}


def cannot_queue(args, ids, view, whys):
    """Why none of the buildings can queue it now, when the reason is not money."""
    named = [b for b in view.buildings if b['id'] in ids]
    if named and all(b.get('built') is False for b in named):
        return WHY['building']
    for final in (WHY['avail'], WHY['researched']):
        if all(w == final for w in whys.values()):
            if final == WHY['researched']:
                raise There(final)
            raise Failed('%s: %s' % (args.get('type'), final))
    return WHY['full'] if all(w == WHY['full'] for w in whys.values()) else ''
