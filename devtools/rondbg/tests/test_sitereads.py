"""sitereads: the unbuilt wonders, the finished ones, read from the game's memory."""
import struct
import unittest

from _game_fixtures import FakeSym  # noqa: F401,E402  (sets the path and the tests' own state)
import sitereads  # noqa: E402
from _order_fixtures import S  # noqa: E402
from addrs import GAMEC_REF  # noqa: E402
from units import OBJECTS_REF  # noqa: E402

BASE = 0x500000                     # loaded away from the image base: every stock address is rebased
OBJS, ARR, GAME, ENTRIES = 0x10000, 0x11000, 0x20000, 0x30000
CONSTRUCT = 0x0062D5C0


def live(va):
    return va - 0x400000 + BASE


class Game:
    base = BASE

    def __init__(self):
        self.mem, self.calls, self.ret = {}, [], '200'

    def put(self, addr, data):
        for i, b in enumerate(data):
            self.mem[addr + i] = b

    def u32(self, addr, v):
        self.put(addr, struct.pack('<I', v & 0xFFFFFFFF))

    def read(self, addr, n):
        if any(addr + i not in self.mem for i in range(n)):
            raise MemoryError('cannot read 0x%X' % addr)
        return bytes(self.mem[addr + i] for i in range(n))

    def job(self, kind, args, ms):
        self.calls.append(args)
        return {'ret': self.ret}

    def thing(self, p, leader, oid, type_index, flags=3, work=0):
        """A live object of player `leader` (from 0) at p."""
        self.u32(live(OBJECTS_REF), OBJS)
        self.u32(OBJS + 0x14 + 0x1C * leader, ARR + 0x10000 * leader)
        self.u32(ARR + 0x10000 * leader + 4 * oid, p)
        self.put(p, bytes(0x100))
        self.u32(p, 0x40000 + p)                        # its vtable
        self.u32(0x40000 + p + 0x18C, live(CONSTRUCT))
        self.put(p + 8, bytes([flags, leader]))
        self.u32(p + 0x18, p + 0x200)
        self.u32(p + 0x204, type_index)
        self.u32(p + 0x48, work)


def wonder_list(g, leader, ids):
    at = live(sitereads.UNBUILT_WONDERS) + 0x1C * leader
    g.u32(at + 4, len(ids))
    g.u32(at + 0x10, ENTRIES + 0x100 * leader)
    for n, oid in enumerate(ids):
        g.put(ENTRIES + 0x100 * leader + 4 * n, struct.pack('<hbB', oid, leader, 0))


class AddressTest(unittest.TestCase):
    """The addresses against the shipped symbols."""
    def test_the_named_ones(self):
        self.assertEqual(S.name_at(sitereads.UNBUILT_WONDERS), 'unbuilt_wonders')
        self.assertEqual(S.name_at(sitereads.HAS_WONDER), 'LeaderData::has_wonder')
        self.assertEqual([S.name_at(v) for v in sitereads.CONSTRUCT_TIMES],
                         ['BuildData::construct_time', 'WallData::construct_time'])


class SiteReadsTest(unittest.TestCase):
    def test_unbuilt_wonders_of_a_player(self):
        g = Game()
        wonder_list(g, 1, [2040, -1, 2041])
        g.thing(0x50000, 1, 2040, 0x20E, flags=3, work=111)
        g.thing(0x51000, 1, 2041, 0x20F, flags=1, work=0)
        self.assertEqual(sitereads.unbuilt(g, 2), [
            {'id': 2040, 'type_index': 0x20E, 'percent': 55, 'started': True},
            {'id': 2041, 'type_index': 0x20F, 'percent': 0, 'started': False}])
        call = g.calls[0]           # BuildData::construct_time(0) on the object
        self.assertEqual((call['va'], call['values'], call['conv']), (CONSTRUCT, [hex(0x50000), 0], 'thiscall'))

    def test_another_construct_time_is_not_called(self):
        g = Game()
        wonder_list(g, 0, [2040])
        g.thing(0x50000, 0, 2040, 0x20E)
        g.u32(0x40000 + 0x50000 + 0x18C, live(0x00401000))
        with self.assertRaises(RuntimeError):
            sitereads.unbuilt(g, 1)
        self.assertEqual(g.calls, [])

    def test_how_far_a_site_is(self):
        g = Game()
        g.thing(0x50000, 0, 2031, 0x1B0, work=91)
        self.assertEqual(sitereads.needed(g, 1, 2031), 200)
        self.assertEqual(sitereads.percent(g, 1, 2031, 200), 45)
        self.assertEqual(len(g.calls), 1)               # only what it needs is a call
        g.u32(0x50000 + 0x48, -3)                       # an enemy's hits take work off again
        self.assertEqual(sitereads.percent(g, 1, 2031, 200), 0)

    def test_a_site_that_is_not_there_or_not_yours(self):
        g = Game()
        g.thing(0x50000, 0, 2031, 0x1B0, flags=0)
        g.u32(ARR + 4 * 2032, 0)
        for oid in (2031, 2032):
            with self.assertRaises(RuntimeError):
                sitereads.needed(g, 1, oid)
        self.assertEqual(g.calls, [])

    def test_finished_wonders_and_has_wonder(self):
        g = Game()
        g.u32(live(GAMEC_REF), GAME)
        g.put(GAME + 0x618, struct.pack('<17I', *([1, 0, 1] + [0] * 14)))
        self.assertEqual(sitereads.finished(g), [0x20E, 0x210])
        g.ret = '1'
        self.assertTrue(sitereads.has_wonder(g, 2, 0x20E))
        self.assertEqual((g.calls[-1]['va'], g.calls[-1]['values']),
                         (0x006EBC10, [hex(live(sitereads.LEADERS_VA + sitereads.LEADER_BYTES)), 0x20E]))
        g.ret = '2'                     # granted without the building
        self.assertFalse(sitereads.has_wonder(g, 2, 0x20E))


if __name__ == '__main__':
    unittest.main()
