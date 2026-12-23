"""unitorders: each unit's order list from the game's memory."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  (the tests' own state)
import unitorders as uo  # noqa: E402
from _order_fixtures import S  # noqa: E402
import units  # noqa: E402

OBJS, ARR = 0x2000000, 0x2100000
VTABLE = {known[0]: va for va, known in uo.ORDERS.items()}
# each OrderIndex as its class is named
NAMES = {uo.MOVE_TO: 'MOVE', uo.ATTACK_TO: 'ATTACKTO', uo.EXPLORE_TO: 'EXPLORETO', uo.FLEE_TO: 'FLEETO',
         uo.PATROL: 'PATROL', uo.BUILD_AT: 'BUILD', uo.GATHER: 'GATHER', uo.BOARD_SHIP: 'BOARD',
         uo.AWAIT_BOARD: 'AWAITBOARD', uo.ATTACK: 'ATTACK', uo.FOLLOW: 'FOLLOW', uo.GUARD: 'GUARD',
         uo.REPAIR: 'REPAIR', uo.CAST_SPELL: 'CAST', uo.TRADE_ROUTE: 'TRADE', uo.STRAFE: 'STRAFE',
         uo.AIR_PATROL: 'AIRPATROL', uo.CHANGE_FORM: 'FORM', uo.GROUP_MOVE: 'GROUPMOVE',
         uo.GROUP_ATTACK: 'GROUPATTACK', uo.GROUP_ATTACK_TO: 'GROUPATTACKTO', uo.GROUP_PATROL: 'GROUPPATROL',
         uo.ATTACK_GROUND: 'ATTACKGROUND', uo.AIR_ATTACK_GROUND: 'AIRATTACKGROUND', uo.SPECIAL_ANIM: 'SPECIALANIM',
         uo.GARRISON: 'GARRISON', uo.THINK: 'THINK'}


class Memory:
    """A game at its stock base: a read of anything not written fails."""
    base = 0x400000

    def __init__(self):
        self.bytes = {}
        self.put(units.OBJECTS_REF, 'I', OBJS)
        self.put(OBJS + 0x14, 'I', ARR)

    def put(self, addr, fmt, *values):
        for i, b in enumerate(struct.pack('<' + fmt, *values)):
            self.bytes[addr + i] = b

    def read(self, addr, n):
        span = range(addr, addr + n)
        if any(a not in self.bytes for a in span):
            raise MemoryError('cannot read 0x%X' % addr)
        return bytes(self.bytes[a] for a in span)

    def unit(self, oid, *orders, inside=-1, inside_who=0):
        """A unit of player 0 whose orders are given in the order it carries them out: (index, flags, words), words
        {offset in the order's object: value}. The ring's head is the last; each node's prev is the next one done."""
        p = 0x3000000 + 0x10000 * oid
        self.put(ARR + 4 * oid, 'I', p)
        self.put(p, '%dx' % 0xE4)
        self.put(p + 8, 'BB', 1, 0)
        self.put(p + 0x82, 'h', inside)
        self.put(p + 0xB4, 'B', inside_who)
        nodes = [p + 0x1000 + 0x20 * n for n in range(len(orders))]
        self.put(p + 0xD8, 'iI', len(orders), nodes[-1] if nodes else 0)
        for n, (index, flags, words) in enumerate(orders):
            vtable = VTABLE.get(index, 0x00ABCDEF)
            known = uo.ORDERS.get(vtable)
            obj = p + 0x2000 + 0x100 * n
            at = obj + (known[1] if known else 0x40)        # the list holds the UnitOrder, after the object
            self.put(nodes[n], 'III', nodes[n - 1], nodes[(n + 1) % len(nodes)], at)
            self.put(at, 'IB', vtable, flags)
            for off, value in words.items():
                self.put(obj + off, 'i', value)
        return p


class InsideTest(unittest.TestCase):
    """inside_up (+0x82) is the container only for the first unit in; a later one names the unit put in before it
    (Object::insert_inside). ObjectData::get_inside follows the links to the outermost container."""
    def read(self, g, *ids):
        got = uo.read(g, 0, list(ids))
        return {i: (got[i]['inside'], got[i]['inside_who']) for i in ids}

    def test_three_in_one_building(self):
        g = Memory()
        g.unit(1, inside=2000)
        g.unit(2, inside=1)
        g.unit(3, inside=2)
        self.assertEqual(self.read(g, 1, 2, 3), {1: (2000, 1), 2: (2000, 1), 3: (2000, 1)})
        self.assertEqual(self.read(g, 3), {3: (2000, 1)})             # the links not asked for are read
        self.assertFalse(uo.read(g, 0, [3])[3]['on_map'])

    def test_two_in_a_ship(self):
        g = Memory()
        g.unit(9)                                                       # the ship, on the map
        g.unit(1, inside=9)
        g.unit(2, inside=1)
        self.assertEqual(self.read(g, 1, 2, 9), {1: (9, 1), 2: (9, 1), 9: (-1, 1)})

    def test_cargo_of_a_ship_that_is_inside_is_in_the_outermost(self):
        g = Memory()
        g.unit(9, inside=2000)
        g.unit(1, inside=9)
        g.unit(2, inside=1)
        self.assertEqual(self.read(g, 1, 2, 9), {1: (2000, 1), 2: (2000, 1), 9: (2000, 1)})

    def test_an_allys_link_is_read_from_that_players_units(self):
        g = Memory()
        theirs, p = 0x2200000, 0x2300000
        g.put(OBJS + 0x14 + 0x1C * 2, 'I', theirs)
        g.put(theirs + 4 * 5, 'I', p)
        g.put(p, '%dx' % 0xE4)
        g.put(p + 8, 'BB', 1, 2)
        g.put(p + 0x82, 'h', 2001)
        g.put(p + 0xB4, 'B', 2)
        g.unit(1, inside=5, inside_who=2)
        self.assertEqual(self.read(g, 1), {1: (2001, 3)})

    def test_a_chain_that_does_not_end_is_inside_with_no_container(self):
        for what, links in (('circular', {1: 2, 2: 3, 3: 1}), ('itself', {1: 1}), ('a slot that cannot be read', {1: 7}),
                            ('an empty slot', {1: 8}), ('a unit that is gone', {1: 6})):
            g = Memory()
            g.put(ARR + 4 * 8, 'I', 0)
            g.unit(6)
            g.put(0x3000000 + 0x10000 * 6 + 8, 'B', 0)                  # not in use
            for oid, up in links.items():
                g.unit(oid, inside=up)
            g.unit(4)
            got = uo.read(g, 0, [1, 4])
            self.assertEqual((got[1]['on_map'], got[1]['inside'], got[1]['inside_who']), (False, links[1], 0), what)
            self.assertEqual(got[4]['inside'], -1, what)


class AddressTest(unittest.TestCase):
    """The vtables against the shipped symbols."""
    def test_each_vtable_is_its_order_classs(self):
        for va, known in uo.ORDERS.items():
            name = S.name_at(va)
            self.assertEqual(name.split('::')[0].replace('Order', '').upper(), NAMES[known[0]], hex(va))


class ReadTest(unittest.TestCase):
    def test_orders_under_way_first(self):
        g = Memory()
        g.unit(3, (uo.MOVE_TO, 0, {4: 2112, 8: 4224}), (uo.GATHER, 0, {8: 2001, 0xC: 0}),
               (uo.BUILD_AT, 0, {8: 2040, 0xC: 2}))
        got = uo.read(g, 0, [3])[3]
        self.assertEqual((got['on_map'], got['inside'], got['count']), (True, -1, 3))
        self.assertEqual(got['chain'], [
            {'index': uo.MOVE_TO, 'walk': True, 'target': None, 'point': (2112, 4224)},
            {'index': uo.GATHER, 'walk': False, 'target': (1, 2001), 'point': None},
            {'index': uo.BUILD_AT, 'walk': False, 'target': (3, 2040), 'point': None}])

    def test_a_move_somebody_gave_is_no_walk_and_a_guard_has_both(self):
        g = Memory()
        g.unit(1, (uo.MOVE_TO, 4, {4: 192, 8: 192}))
        g.unit(2, (uo.GUARD, 0, {8: -1, 0xC: -1, 0x1C: 384, 0x20: 576}))
        got = uo.read(g, 0, [1, 2])
        self.assertFalse(got[1]['chain'][0]['walk'])
        self.assertEqual(got[2]['chain'][0], {'index': uo.GUARD, 'walk': False, 'target': None, 'point': (384, 576)})

    def test_no_order_inside_and_an_unknown_class(self):
        g = Memory()
        g.unit(1, inside=2050, inside_who=2)
        g.unit(2, (99, 0, {}))
        got = uo.read(g, 0, [1, 2])
        self.assertEqual((got[1]['on_map'], got[1]['inside'], got[1]['inside_who'], got[1]['chain']),
                         (False, 2050, 3, []))
        self.assertEqual(got[2]['chain'], [uo.UNKNOWN])

    def test_a_gone_unit_is_none_and_an_unread_one_an_error(self):
        g = Memory()
        g.put(ARR + 4, 'I', 0)
        p = g.unit(2, (uo.GATHER, 0, {8: 2001, 0xC: 0}))
        g.unit(3)
        g.put(ARR + 4 * 3 + 0, 'I', g.unit(3))
        g.put(0x3000000 + 0x10000 * 3 + 8, 'BB', 0, 0)          # the slot's object is not in use
        self.assertEqual(uo.read(g, 0, [1, 3]), {1: None, 3: None})
        for lost in (p + 0x2000 + 8, p + 0x1000 + 4, p + 0xD8):
            kept = g.bytes.pop(lost)
            with self.assertRaises(MemoryError):
                uo.read(g, 0, [2])
            g.bytes[lost] = kept

    def torn(self, address, value, reads=None):
        """A unit with two orders whose word at `address(p)` reads `value` for its first `reads` reads (None:
        always)."""
        g = Memory()
        p = g.unit(3, (uo.GATHER, 0, {8: 2001, 0xC: 0}), (uo.BUILD_AT, 0, {8: 2040, 0xC: 0}))
        at, real, seen = address(p), g.read, []

        def read(addr, n):
            data = real(addr, n)
            if addr <= at < addr + n:
                seen.append(1)
                if reads is None or len(seen) <= reads:
                    data = data[:at - addr] + struct.pack('<I', value(p)) + data[at - addr + 4:]
            return data
        g.read = read
        return g

    def test_a_torn_list_is_read_again_and_then_unknown(self):
        second = lambda p: p + 0x1020                       # noqa: E731  (the second node, the head)
        tears = {'null data': (lambda p: p + 0x1000 + 8, lambda p: 0),
                 'no return to the head': (lambda p: second(p) - 0x20 + 4, lambda p: p + 0x1000),
                 'a count of more': (lambda p: p + 0xD8, lambda p: 3),
                 'a count of less': (lambda p: p + 0xD8, lambda p: 1),
                 'a null head with orders counted': (lambda p: p + 0xDC, lambda p: 0),
                 'a head with no order counted': (lambda p: p + 0xD8, lambda p: 0),
                 'a negative count': (lambda p: p + 0xD8, lambda p: 0xFFFFFFFF)}
        for name, (address, value) in tears.items():
            healed = uo.read(self.torn(address, value, reads=1), 0, [3])[3]
            self.assertEqual([o['index'] for o in healed['chain']], [uo.GATHER, uo.BUILD_AT], name)
            lasting = uo.read(self.torn(address, value), 0, [3])[3]
            self.assertEqual(lasting['chain'], [uo.UNKNOWN], name)
            self.assertGreater(lasting['count'], 0, name)

    def test_a_read_that_fails_is_an_error(self):
        g = Memory()
        p = g.unit(3, (uo.GATHER, 0, {8: 2001, 0xC: 0}))
        del g.bytes[p + 0x1000 + 8]
        with self.assertRaises(MemoryError):
            uo.read(g, 0, [3])

    def test_a_list_longer_than_the_limit_gives_its_first_orders(self):
        g = Memory()
        g.unit(1, *[(uo.MOVE_TO, 4, {4: 192 * n, 8: 192}) for n in range(uo.ORDERS_MOST + 5)])
        got = uo.read(g, 0, [1])[1]
        self.assertEqual((got['count'], len(got['chain']), got['chain'][0]['point']),
                         (uo.ORDERS_MOST + 5, uo.ORDERS_MOST, (0, 192)))

    def test_every_order_class_has_its_own_index(self):
        self.assertEqual(sorted(k[0] for k in uo.ORDERS.values()),
                         sorted(set(range(1, 28))))


if __name__ == '__main__':
    unittest.main()
