"""An order's arguments checked as a player's click would: ids, tiles, targets, types, stances, formations, angles.

Part of the order tool (orders.py plans with these). Each check either returns the value the command takes (a
(player, id) pair, a tile, a type index, a stance or formation index, an angle in the game's units) or raises
ValueError with the one-line refusal a player would meet. A target that is not there and one your player does not
see (with Matrix Vision off) get the same words (orderwords.HIDDEN), so a refusal never tells whether a hidden
object exists.
"""
import re

from ordertables import COMBAT_STANCES, FORMS, FORM_STEPS, PER_TILE, STANCE_STEPS, WORKER_STANCES
from orderwords import HIDDEN
from units import FIRST_BUILDING_ID


_REF = re.compile(r'(?:#?(\d+)\s*:\s*)?#?(\d+)')     # '#' as the reports write an id


def target_of(args, me):
    """(player, id) of the target an order's args name, `me` for a bare id; (None, None) when it is not an id."""
    m = _REF.fullmatch(str(args.get('target')).strip())
    if not m:
        return None, None
    return (int(m.group(1)) if m.group(1) else me), int(m.group(2))


def _parse_ref(text, me):
    """'12' -> (me, 12); '2:12' -> (2, 12)."""
    s = str(text).strip()
    m = _REF.fullmatch(s)
    if not m:
        raise ValueError('%r is not an id: give a number as units prints it, or PLAYER:ID' % s)
    return (int(m.group(1)) if m.group(1) else int(me)), int(m.group(2))


def refs(ids, me):
    """ids as a string ('1 2,3 2:5') or a list -> [(player, id)] in order, each once."""
    if ids is None:
        return []
    items = ids if isinstance(ids, (list, tuple)) else str(ids).replace(',', ' ').split()
    return list(dict.fromkeys(_parse_ref(i, me) for i in items))


def world_xy(x, y):
    """A tile's centre in world units (Coord): tile * 192 + 96."""
    return int(x) * PER_TILE + PER_TILE // 2, int(y) * PER_TILE + PER_TILE // 2


def checked_tile(verb, args, world, need=True):
    """The tile (x, y) from args, on the map. need False: None when neither x nor y is given."""
    x, y = args.get('x'), args.get('y')
    if x is None and y is None and not need:
        return None
    if x is None or y is None:
        raise ValueError('%s needs a tile: x and y' % verb)
    w, h = world.map_tiles()
    if not (0 <= int(x) < w and 0 <= int(y) < h):
        raise ValueError('tile (%d, %d) is off the map (%d x %d tiles)' % (int(x), int(y), w, h))
    return int(x), int(y)


def checked_target(verb, args, me, world, own=False, need=True):
    """The target (player, id) after the checks a player's click makes: there, and seen on In sight. own: only your
    own objects (refused before any lookup, so nothing about another player is asked)."""
    t = args.get('target')
    if t is None:
        if need:
            raise ValueError('%s needs a target: an id (yours) or PLAYER:ID' % verb)
        return None
    who, oid = _parse_ref(t, me)
    if own and who != me:
        raise ValueError('%s: the target must be your own (%s is player %d\'s)' % (verb, t, who))
    o = world.object(who, oid)
    if o is None or (who != me and world.insight and not world.sees(who, oid)):
        raise ValueError(HIDDEN % ('%d:%d' % (who, oid)))
    return who, oid


def check_attackable(target, me, world):
    """What the interface checks before it sends an attack (Console::execute_at_cursor, 0x007C9D0A..): the target's
    player is an enemy (LeaderData::is_enemy: either side's diplos stance is war) and your player sees the target
    (its is_seen, vtable +0x48); otherwise the click becomes a move. The command itself checks neither: an attack
    on an ally, or on what you do not see, is queued and dropped (no unit keeps an order)."""
    who, oid = target
    if who == me:
        raise ValueError('attack: %d is your own; the game attacks only enemies' % oid)
    if not world.is_enemy(who):
        raise ValueError('attack: player %d is not at war with you (ally or at peace): the game attacks only '
                         'enemies' % who)
    if not world.sees(who, oid):
        if world.insight:
            raise ValueError(HIDDEN % ('%d:%d' % target))
        raise ValueError('attack: target %d:%d is not in sight of your player, and the game attacks only what you '
                         'see (attack-move to its tile instead)' % target)


def checked_type(verb, args, world, kind):
    """The type index from args: a button's own type_index as it is, else the type name looked up for kind ('unit',
    'building' or 'tech')."""
    if args.get('type_index') is not None:          # a button's own type (order use): no name round trip
        return int(args['type_index'])
    name = args.get('type')
    if name is None or str(name).strip() == '':
        raise ValueError('%s needs a type: a %s name or type index' % (verb, kind))
    return world.type_index(name, kind)


def stance_index(args):
    """The stance from args (stance or type) -> its index: CombatStanceIndex for military units, WorkerStanceIndex
    for Citizens, -1 / -2 for next / previous, or a number as it is."""
    s = args.get('stance') if args.get('stance') is not None else args.get('type')
    if s is None:
        raise ValueError('stance needs a stance: %s; %s; or next, previous' % (', '.join(COMBAT_STANCES),
                                                                             ', '.join(WORKER_STANCES)))
    w = str(s).strip().lower().replace('_', '-').replace(' ', '-')
    if re.fullmatch(r'-?\d+', w):
        return int(w)
    if w in STANCE_STEPS:
        return STANCE_STEPS[w]
    if w in COMBAT_STANCES:
        return COMBAT_STANCES.index(w)
    if w in WORKER_STANCES:
        return WORKER_STANCES.index(w)
    raise ValueError('no stance %r: %s (military); %s (citizens); next, previous' % (
        s, ', '.join(COMBAT_STANCES), ', '.join(WORKER_STANCES)))


def own_objects(verb, acts, me, args, world):
    """The ids the order acts on, each checked: yours, and units or buildings as the verb takes. -> (ids, missing):
    an id of yours that is not there (dead since the last read) is left out, as a selection loses a dead unit, and
    named in the sent line; the order is refused only when none is left."""
    rs = refs(args.get('ids'), me)
    if not rs:
        raise ValueError('%s: name your %s by id (ids as units prints them)' % (
            verb, 'units' if acts == 'unit' else 'buildings (ids from 2000)'))
    for who, oid in rs:
        if who != me:
            raise ValueError('not your unit: %d:%d (orders move only your own units and buildings)' % (who, oid))
    ids, missing = [], []
    for _who, oid in rs:
        o = world.object(me, oid)
        if o is None:
            missing.append(oid)
            continue
        if o.get('who', me) != me:
            raise ValueError('not your unit: %d (it belongs to player %s)' % (oid, o.get('who')))
        kind = o.get('kind') or ('building' if oid >= FIRST_BUILDING_ID else 'unit')
        if kind != acts:
            raise ValueError('%s takes %s; %d is a %s' % (verb, 'units' if acts == 'unit' else 'buildings', oid, kind))
        ids.append(oid)
    if not ids:
        oid = missing[0]
        raise ValueError('%s %d: not there (dead, or no such id of yours)%s' % (
            'building' if oid >= FIRST_BUILDING_ID else 'unit', oid,
            '' if len(missing) == 1 else '; none of the %d ids is there' % len(missing)))
    return ids, missing


def signed32(x):
    """x as a signed 32-bit int (the command's int)."""
    return ((int(x) + 2 ** 31) % 2 ** 32) - 2 ** 31


def angle_units(deg):
    """Degrees -> the game's angle (a full turn = 2**32, as UnitData::angle): 15 -> 0x0AAAAAAA, -45 -> 0xE0000000,
    as Options::exec pushes them for LEFT / RIGHT (0x0071A9CD..0x0071AA99); signed, as the command's int."""
    return signed32(int(float(deg) / 360.0 * 2 ** 32))


def project(x, y, angle, dist):
    """project(Coord, Coord, ulong, int, Coord *, Coord *) 0x0092CF40: x + dist * sin(angle), y - dist * cos(angle)
    (sin_table on the angle, then on the angle + 0x40000000). sin_table's rounding is not modelled; no run has
    measured the difference."""
    import math
    a = (int(angle) % 2 ** 32) / 2 ** 32 * 2 * math.pi
    return int(x + round(dist * math.sin(a))), int(y - round(dist * math.cos(a)))


def form_index(args):
    """The formation from args (type or form) -> FormIndex 0..4, -1 / -3 for next / previous, or a number -3..4."""
    s = args.get('type') if args.get('type') is not None else args.get('form')
    if s is None:
        raise ValueError('formation needs --type: %s; or next, previous' % ', '.join(FORMS))
    w = str(s).strip().lower().replace('_', '-').replace(' ', '-')
    if re.fullmatch(r'-?\d+', w) and -3 <= int(w) <= 4:
        return int(w)
    if w in FORM_STEPS:
        return FORM_STEPS[w]
    if w in FORMS:
        return FORMS.index(w)
    raise ValueError('no formation %r: %s; or next, previous' % (s, ', '.join(FORMS)))


def own_any(v, acts, me, args, world):
    """own_objects for a verb that takes units or buildings ('any'): all of one kind. -> (ids, missing, acts)."""
    if acts == 'any':
        kinds = {'building' if oid >= FIRST_BUILDING_ID else 'unit' for _w, oid in refs(args.get('ids'), me)}
        if len(kinds) > 1:
            raise ValueError('%s: name units or buildings, not both (they are separate commands)' % v)
        acts = kinds.pop() if kinds else 'unit'
    ids, missing = own_objects(v, acts, me, args, world)
    return ids, missing, acts


def checked_object_target(v, args, me, world, own=False, kind=None):
    """checked_target, and of the kind the verb needs ('unit' or 'building'; None: either)."""
    t = checked_target(v, args, me, world, own=own)
    if kind is not None and (t[1] >= FIRST_BUILDING_ID) != (kind == 'building'):
        raise ValueError('%s: the target must be a %s (%d:%d is a %s)' % (
            v, kind, t[0], t[1], 'building' if t[1] >= FIRST_BUILDING_ID else 'unit'))
    return t
