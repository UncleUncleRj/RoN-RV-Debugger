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


if __name__ == '__main__':
    unittest.main()
