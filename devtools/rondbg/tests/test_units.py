import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import

import units  # noqa: E402


class FakeGame:
    """Memory as a dict of address -> bytes blocks, for units.player_units."""
    def __init__(self):
        self.base = 0x400000
        self.mem = {}

    def put(self, addr, data):
        self.mem[addr] = data

    def read(self, addr, n):
        for a, d in self.mem.items():
            if a <= addr and addr + n <= a + len(d):
                return d[addr - a:addr - a + n]
        raise MemoryError('unmapped 0x%X' % addr)


class UnitsTest(unittest.TestCase):
    def setUp(self):
        g = self.g = FakeGame()
        objs, arr, typ = 0x10000, 0x20000, 0x30000
        g.put(units.OBJECTS_REF, struct.pack('<I', objs))
        table = bytearray(0x200)
        struct.pack_into('<I', table, 0x14 + 0x1C * 1, arr)      # player 1 (counted from 0) object pointers
        struct.pack_into('<i', table, 0x15C + 4 * 1, 3)          # three unit slots
        g.put(objs, bytes(table))
        g.put(arr, struct.pack('<3I', 0x40000, 0, 0x40100))
        g.put(typ, struct.pack('<ii', 0, 55))                    # type index 55 -> military mask[5]

        def obj(x_tiles, y_tiles, hp, dmg, owner=1, used=1):
            b = bytearray(0x28)
            b[units.O_FLAGS] = used
            b[units.O_OWNER] = owner
            struct.pack_into('<I', b, units.O_X, int(x_tiles * 192) ^ units.POS_XOR)
            struct.pack_into('<I', b, units.O_Y, int(y_tiles * 192) ^ units.POS_XOR)
            struct.pack_into('<I', b, units.O_TYPE, typ)
            struct.pack_into('<ii', b, units.O_HP, hp, dmg)
            return bytes(b)
        g.put(0x40000, obj(30, 20, 100, 25))
        g.put(0x40100, obj(31, 21, 80, 0, used=0))               # a free slot: skipped

    def test_reads_live_units_in_tiles(self):
        mask = [False] * 5 + [True]
        us = units.player_units(self.g, 1, lambda p: 'Slingers', mask, 50)
        self.assertEqual(len(us), 1)
        u = us[0]
        self.assertEqual((u['id'], u['type'], u['military'], u['x'], u['y'], u['hp'], u['max_hp']),
                         (0, 'Slingers', True, 30.0, 20.0, 75, 100))

    def test_group_lines(self):
        us = [{'id': i, 'type': 'Bowmen', 'x': 10 + i, 'y': 5, 'hp': 50, 'max_hp': 60 if i else 50}
              for i in range(3)]
        line = units.group_lines(us)[0]
        self.assertIn('3 Bowmen around tile (11, 5), 2 hurt: ids 0 1 2', line)


class BuiltTest(unittest.TestCase):
    """A construction site: a building whose vtable +0x4C is WallData::is_active and whose flags +8 lack bit 4."""
    def test_built_and_the_list(self):
        g = FakeGame()
        g.put(0x1000, struct.pack('<I', 0x9000) + bytes(4) + bytes([1]))           # vtable 0x9000, flags 1
        g.put(0x2000, struct.pack('<I', 0x9000) + bytes(4) + bytes([1 | 4]))       # finished
        g.put(0x3000, struct.pack('<I', 0x9100) + bytes(4) + bytes([1]))           # another +0x4C: unknown
        g.put(0x9000, bytes(0x4C) + struct.pack('<I', units.ACTIVE_FN))
        g.put(0x9100, bytes(0x4C) + struct.pack('<I', 0x00472351))
        self.assertEqual([units.built(g, p) for p in (0x1000, 0x2000, 0x3000, 0x4000)], [False, True, None, None])
        b = {'id': 2049, 'type': 'Siege Factory', 'x': 10, 'y': 20, 'hp': 50, 'max_hp': 900, 'built': False}
        self.assertEqual(units.building_lines([b]), ['  1 Siege Factory: #2049 at (10, 20) BEING BUILT'])
        self.assertEqual(units.building_lines([dict(b, built=True)]), ['  1 Siege Factory: #2049 at (10, 20) hurt'])


class IdleTest(unittest.TestCase):
    """The game's idle test (find_idle_citizen): on the map (word +0x82, bit 15) and no order (+0xDC is 0)."""
    def test_idle_flags(self):
        g = FakeGame()
        objs, arr = 0x10000, 0x20000
        g.put(units.OBJECTS_REF, struct.pack('<I', objs))
        table = bytearray(0x40)
        struct.pack_into('<I', table, 0x14, arr)                  # player 0's object pointers
        g.put(objs, bytes(table))
        g.put(arr, struct.pack('<4I', 0x40000, 0x40100, 0x40200, 0))

        def unit(inside, order):
            b = bytearray(0xE0)
            struct.pack_into('<H', b, units.O_ON_MAP, inside & 0xFFFF)
            struct.pack_into('<I', b, units.O_ORDERS, order)
            return bytes(b)
        g.put(0x40000, unit(-1, 0))                               # on the map, no order: idle
        g.put(0x40100, unit(2005, 0))                             # inside building #2005: not idle
        g.put(0x40200, unit(-1, 0x7777))                          # on the map with an order
        self.assertEqual(units.idle_flags(g, 0, [0, 1, 2, 3]), {0: True, 1: False, 2: False, 3: None})


if __name__ == '__main__':
    unittest.main()
