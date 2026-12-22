"""unitorders: each unit's order list read from the game's memory: what it does, on what, and where to.

Pure reads, so no function of the game is called: an order's kind comes from its vtable address, which ORDERS lists
for every order class of the exe (rise_z.map's `vftable'{for UnitOrder}, its get_type, and its size in rise.pdb). A
read that fails raises MemoryError; only a unit that is gone is left unread. Order lists: UnitData +0xC8 OrderList,
a ring of nodes {next, prev, data}; the order under way is head->prev and the walk goes on through prev to the head,
which is the last (UnitData::get_action). Engine facts: docs/research/orders.md, "A unit's order list".
"""
from dwords import i32, u32
from units import O_FLAGS, O_ON_MAP, O_ORDERS, OBJECTS_REF

O_INSIDE_WHO = 0xB4             # UnitData::inside_up_who: the container's leader
ORDER_FLAGS = 0x4               # UnitOrder::flags, after the vtable
NOT_A_WALK = 0x4                # a move order with this flag is one somebody gave; without it, the way to the next
ORDERS_MOST = 32                # of a unit's order list: its first ones tell what it does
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
    """{id: {on_map, inside (the container's id, -1 none), inside_who (its player, from 1), count, chain} or None for
    a unit that is gone} of player who's (0 = the first) units. chain: the orders, the one under way first."""
    objs = u32(g.read(OBJECTS_REF - 0x400000 + g.base, 4))
    arr = u32(g.read(objs + 0x14 + 0x1C * who, 4))
    out = {}
    for i in ids:
        p = u32(g.read(arr + 4 * i, 4))
        try:
            out[i] = _unit(g, p, who) if p else None
        except MemoryError:
            if u32(g.read(arr + 4 * i, 4)) == p:
                raise
            out[i] = None
    return out


def _unit(g, p, who):
    head = g.read(p + O_FLAGS, 2)
    if not head[0] & 1 or head[1] != who:
        return None
    up = int.from_bytes(g.read(p + O_ON_MAP, 2), 'little', signed=True)
    container_who = g.read(p + O_INSIDE_WHO, 1)[0] if up >= 0 else 0
    listed = g.read(p + O_ORDERS - 4, 8)
    count, first = i32(listed, 0), u32(listed, 4)
    return {'on_map': up < 0, 'inside': up if up >= 0 else -1, 'inside_who': container_who + 1,
            'count': max(count, 0), 'chain': _chain(g, first) if first else []}


def _chain(g, head):
    out = []
    node = u32(g.read(head + 4, 4))
    while len(out) < ORDERS_MOST:
        if not node:
            raise MemoryError('an order list cannot be read')
        order = u32(g.read(node + 8, 4))
        if order:
            out.append(_order(g, order))
        if node == head:
            break
        node = u32(g.read(node + 4, 4))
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
