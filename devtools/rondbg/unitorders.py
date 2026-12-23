"""unitorders: each unit's order list read from the game's memory: what it does, on what, and where to.

Pure reads, so no function of the game is called: an order's kind comes from its vtable address, which ORDERS lists
for every order class of the exe (rise_z.map's `vftable'{for UnitOrder}, its get_type, and its size in rise.pdb). The
game runs on while it is read, so a list that does not hold together (no data in a node, or not as many nodes as
it counts) is read again; one that still does not is that unit's one order of no known kind, so that it alone is
neither idle nor known. A read that fails raises MemoryError; only a unit that is gone is left unread. Order lists: UnitData +0xC8 OrderList,
a ring of nodes {next, prev, data}; the order under way is head->prev and the walk goes on through prev to the head,
which is the last (UnitData::get_action). Engine facts: docs/research/orders.md, "A unit's order list".

Inside: UnitData +0x82 names the container only for the first unit in; a later one names the unit put in before it
(Object::insert_inside). The links are followed to the outermost container, as ObjectData::get_inside does.
"""
from dwords import i32, u32
from units import FIRST_BUILDING_ID, O_FLAGS, O_ON_MAP, O_ORDERS, OBJECTS_REF

O_INSIDE_WHO = 0xB4             # UnitData::inside_up_who: the leader of the object inside_up names
ORDER_FLAGS = 0x4               # UnitOrder::flags, after the vtable
NOT_A_WALK = 0x4                # a move order with this flag is one somebody gave; without it, the way to the next
ORDERS_MOST = 32                # of a unit's order list: its first ones tell what it does
READS = 3                       # of a unit, when it cannot be read whole or its list does not hold together
TARGET_OX = 0x8                 # TargetOrder::ox, ::whom (the leader index), from the order's object

# the OrderIndex values (rise.pdb)
(NONE, MOVE_TO, ATTACK_TO, EXPLORE_TO, FLEE_TO, PATROL, BUILD_AT, GATHER, BOARD_SHIP, AWAIT_BOARD, ATTACK, FOLLOW,
 GUARD, REPAIR, CAST_SPELL, TRADE_ROUTE, STRAFE, AIR_PATROL, CHANGE_FORM, GROUP_MOVE, GROUP_ATTACK,
 GROUP_ATTACK_TO, GROUP_PATROL, ATTACK_GROUND, AIR_ATTACK_GROUND, SPECIAL_ANIM, GARRISON, THINK) = range(28)

# vtable VA: (OrderIndex, where the order's object starts before its UnitOrder, where its target is in the object,
# where its point (two Coords, world units) is, whether it is a move order: UnitOrder::is_move)
ORDERS = {
    0x00B4A12C: (MOVE_TO, 0x54, None, 0x4, True),
    0x00B48850: (ATTACK_TO, 0x54, None, 0x4, True),
    0x00B48714: (EXPLORE_TO, 0x54, None, 0x4, True),
    0x00B485D8: (FLEE_TO, 0x54, None, 0x4, True),
    0x00B48AEC: (PATROL, 0x44, None, None, False),
    0x00B4834C: (BUILD_AT, 0x18, TARGET_OX, None, False),
    0x00B49C1C: (GATHER, 0x2C, TARGET_OX, None, False),
    0x00B48208: (BOARD_SHIP, 0x18, TARGET_OX, None, False),
    0x00B480BC: (AWAIT_BOARD, 0x18, TARGET_OX, None, False),
    0x00B47628: (ATTACK, 0x28, TARGET_OX, None, False),
    0x00B49A40: (FOLLOW, 0x24, TARGET_OX, None, False),
    0x00B498F4: (GUARD, 0x30, TARGET_OX, 0x1C, False),
    0x00B47F74: (REPAIR, 0x18, TARGET_OX, None, False),
    0x00B4976C: (CAST_SPELL, 0x28, TARGET_OX, None, False),
    0x00B489B8: (TRADE_ROUTE, 0x2C, TARGET_OX, None, False),
    0x00B47B08: (STRAFE, 0x4C, TARGET_OX, None, False),
    0x00B48C50: (AIR_PATROL, 0x60, None, None, False),
    0x00B49608: (CHANGE_FORM, 0x5C, None, None, True),
    0x00B494B4: (GROUP_MOVE, 0x70, None, 0x4, True),
    0x00B491FC: (GROUP_ATTACK, 0x4C, TARGET_OX, None, False),
    0x00B47E34: (GROUP_ATTACK_TO, 0x70, None, 0x4, True),
    0x00B48498: (GROUP_PATROL, 0x5C, None, None, False),
    0x00B49F1C: (ATTACK_GROUND, 0x18, None, 0x4, False),
    0x00B49D90: (AIR_ATTACK_GROUND, 0x40, None, 0x4, False),
    0x00B49078: (SPECIAL_ANIM, 0x24, None, None, False),
    0x00B48EE8: (GARRISON, 0x1C, TARGET_OX, None, False),
    0x00B48D88: (THINK, 0x0, None, None, False),
}
UNKNOWN = {'index': None, 'walk': False, 'target': None, 'point': None}


def read(g, who, ids):
    """{id: {on_map, inside (the outermost container's id, -1 none), inside_who (its player, from 1), count, chain}
    or None for a unit that is gone} of player who's (0 = the first) units. chain: the orders, the one under way
    first. A unit whose links lead to no container keeps its first link as inside, with inside_who 0."""
    objs = u32(g.read(OBJECTS_REF - 0x400000 + g.base, 4))
    arr = u32(g.read(objs + 0x14 + 0x1C * who, 4))
    out = {}
    for i in ids:
        out[i] = _read_one(g, arr + 4 * i, who)
    links = {(who, i): (u['inside'], u['inside_who'] - 1) for i, u in out.items() if u}
    for i, unit in out.items():
        if unit and unit['inside'] >= 0:
            found = _container(g, objs, links, (who, i))
            unit['inside'], unit['inside_who'] = (found[1], found[0] + 1) if found else (unit['inside'], 0)
    return out


def _container(g, objs, links, at):
    """(player, id) of what the unit at (player, id) is inside, at the end of its links: a building, or a unit that
    is on the map (a ship). None when they come round, or one of them cannot be read or is gone. links: {(player,
    id): (inside_up, its player)} of the units read, to which those read here are added."""
    seen = set()
    link = links[at]
    while True:
        up, who = link
        at = who, up
        if up >= FIRST_BUILDING_ID:
            return at
        if at in seen:
            return None
        seen.add(at)
        if at not in links:
            links[at] = _link(g, objs, *at)
        link = links[at]
        if link is None:
            return None
        if link[0] < 0:
            return at


def _link(g, objs, who, oid):
    """(inside_up, its player) of player who's unit oid, None when it cannot be read."""
    try:
        p = u32(g.read(u32(g.read(objs + 0x14 + 0x1C * who, 4)) + 4 * oid, 4))
        head = g.read(p + O_FLAGS, 2) if p else b'\0\0'
        if not head[0] & 1 or head[1] != who:
            return None
        up = int.from_bytes(g.read(p + O_ON_MAP, 2), 'little', signed=True)
        return up, g.read(p + O_INSIDE_WHO, 1)[0] if up >= 0 else 0
    except MemoryError:
        return None


def _read_one(g, slot, who):
    for attempt in range(READS):
        p = u32(g.read(slot, 4))
        try:
            unit = _unit(g, p, who) if p else None
        except MemoryError:
            if u32(g.read(slot, 4)) != p:
                return None
            if attempt == READS - 1:
                raise
            continue
        if not unit or unit['chain'] is not None:
            return unit
    return dict(unit, chain=[dict(UNKNOWN)], count=max(unit['count'], 1))


def _unit(g, p, who):
    head = g.read(p + O_FLAGS, 2)
    if not head[0] & 1 or head[1] != who:
        return None
    up = int.from_bytes(g.read(p + O_ON_MAP, 2), 'little', signed=True)
    container_who = g.read(p + O_INSIDE_WHO, 1)[0] if up >= 0 else 0
    listed = g.read(p + O_ORDERS - 4, 8)
    count, first = i32(listed, 0), u32(listed, 4)
    return {'on_map': up < 0, 'inside': up if up >= 0 else -1, 'inside_who': container_who + 1,
            'count': count, 'chain': _chain(g, first, count)}


def _chain(g, head, count):
    """The list's orders, the one under way first. A list of more than ORDERS_MOST gives its first ones; a shorter
    one must come back to the head after exactly `count` nodes, each with its order. None when it does not hold
    together."""
    if not head or not count:
        return None if head or count else []
    out, node = [], head
    while len(out) < min(count, ORDERS_MOST):
        node = u32(g.read(node + 4, 4))
        order = u32(g.read(node + 8, 4)) if node else 0
        if not order:
            return None
        out.append(_order(g, order))
        if node == head:
            break
    if count <= ORDERS_MOST and (node != head or len(out) != count):
        return None
    return out


def _order(g, at):
    """One order by its UnitOrder pointer: {index (None: a class not listed), walk, target ((player, id) or None),
    point ((x, y) in world units, or None)}."""
    head = g.read(at, ORDER_FLAGS + 1)
    known = ORDERS.get(u32(head) - g.base + 0x400000)
    if not known:
        return dict(UNKNOWN)
    index, before, target_at, point_at, move = known
    obj, target, point = at - before, None, None
    if target_at is not None:
        raw = g.read(obj + target_at, 8)
        ox, whom = i32(raw, 0), i32(raw, 4)
        if ox >= 0 and whom >= 0:
            target = whom + 1, ox
    if point_at is not None:
        raw = g.read(obj + point_at, 8)
        x, y = i32(raw, 0), i32(raw, 4)
        if x >= 0 and y >= 0:
            point = x, y
    return {'index': index, 'walk': move and not head[ORDER_FLAGS] & NOT_A_WALK, 'target': target, 'point': point}
