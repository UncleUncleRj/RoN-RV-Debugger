import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from paths import Ctx, PathError, evaluate, format_value, parse  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from symbols import Symbols  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)
BASE = 0x70000


def live(va):
    return va - 0x400000 + BASE


class FakeMem:
    def __init__(self):
        self.regions = {}

    def put(self, addr, data):
        self.regions[addr] = bytearray(data)

    def read(self, addr, n):
        for a, b in self.regions.items():
            if a <= addr and addr + n <= a + len(b):
                return bytes(b[addr - a:addr - a + n])
        raise MemoryError('unreadable 0x%X' % addr)


def ctx_with(mem):
    return Ctx(S, P, mem.read, BASE, 0x1000000)


class PathsTest(unittest.TestCase):
    def setUp(self):
        self.mem = FakeMem()
        game = bytearray(P.cls('Game').size)
        struct.pack_into('<i', game, 0x550, 1234)
        self.mem.put(live(0xE37EC0), game)
        self.ctx = ctx_with(self.mem)

    def test_parse(self):
        self.assertEqual(parse('game.frame'), ('game', [('m', 'frame')]))
        self.assertEqual(parse('va:0xE37EC0:Game->frame[2]'), ('va:0xE37EC0:Game', [('m', 'frame'), ('i', 2)]))
        self.assertEqual(parse('@0x10:BitMask<256>.bits'), ('@0x10:BitMask<256>', [('m', 'bits')]))

    def test_game_frame(self):
        v = evaluate(self.ctx, 'game.frame')
        self.assertEqual(v.addr, live(0xE37EC0) + 0x550)
        self.assertIn('1234', format_value(self.ctx, v)[0])

    def test_va_root(self):
        v = evaluate(self.ctx, 'va:0xE37EC0:Game.frame')
        self.assertEqual(v.addr, live(0xE37EC0) + 0x550)

    def test_pointer_member(self):
        first = P.cls('ConsoleWin').members[0]
        self.mem.put(live(0xE7FA84), struct.pack('<I', 0x2000000))
        self.mem.put(0x2000000, bytes(P.cls('ConsoleWin').size))
        v = evaluate(self.ctx, 'MiscAccess::console_win.' + first.name)
        self.assertEqual(v.addr, 0x2000000 + first.offset)

    def test_null_pointer(self):
        self.mem.put(live(0xE7FA84), struct.pack('<I', 0))
        first = P.cls('ConsoleWin').members[0]
        with self.assertRaises(PathError) as cm:
            evaluate(self.ctx, 'MiscAccess::console_win.' + first.name)
        self.assertIn('null pointer at MiscAccess::console_win', str(cm.exception))

    def test_array_index(self):
        arr = next(m for m in P.cls('Game').members if m.t.kind == 'array' and m.t.count >= 3)
        v = evaluate(self.ctx, 'game.%s[2]' % arr.name)
        self.assertEqual(v.addr, live(0xE37EC0) + arr.offset + 2 * arr.t.target.size)

    def test_string_text(self):
        text = 'Hello'.encode('utf-16-le')
        s = bytearray(0x14)
        struct.pack_into('<IHHHB', s, 0, 0x5000000, 5, 0, 5, 1)
        self.mem.put(0x1000, s)
        self.mem.put(0x5000000, text + b'\0\0')
        v = evaluate(self.ctx, '@0x1000:String')
        self.assertIn('"Hello"', format_value(self.ctx, v)[0])

    def test_unknown_member(self):
        with self.assertRaises(PathError) as cm:
            evaluate(self.ctx, 'game.fram')
        self.assertIn('frame', str(cm.exception))

    def test_unknown_root(self):
        with self.assertRaises(PathError) as cm:
            evaluate(self.ctx, 'gaem.frame')
        self.assertIn('no symbol gaem', str(cm.exception))

    def test_class_dump_capped(self):
        lines = format_value(self.ctx, evaluate(self.ctx, 'game'), max_lines=20)
        self.assertEqual(len(lines), 21)
        self.assertIn('more members', lines[-1])


if __name__ == '__main__':
    unittest.main()
