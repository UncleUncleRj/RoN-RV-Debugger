import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import PDB  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402

P = PdbTypes.load(PDB)


class PdbTypesTest(unittest.TestCase):
    def test_game_fields(self):
        m = P.member('Game', 'frame')
        self.assertEqual((m.offset, m.t.kind, m.t.size), (0x550, 'int', 4))
        self.assertEqual(P.member('Game', 'playing').offset, 0x558)

    def test_string(self):
        self.assertEqual(P.cls('String').size, 0x14)
        m = P.member('String', 'const_string')
        self.assertEqual(m.t.kind, 'ptr')
        self.assertEqual(m.t.target.kind, 'wchar')
        self.assertEqual(P.member('String', 'flags').offset, 0xA)

    def test_typo(self):
        with self.assertRaises(KeyError) as cm:
            P.member('Game', 'fram')
        self.assertIn('frame', str(cm.exception))

    def test_from_text(self):
        t = P.from_text('class ConsoleWin *')
        self.assertEqual((t.kind, t.target.kind, t.target.cls), ('ptr', 'class', 'ConsoleWin'))
        t = P.from_text('class String const &')
        self.assertEqual((t.kind, t.target.cls), ('ref', 'String'))
        self.assertEqual(P.from_text('unsigned int').kind, 'uint')
        self.assertEqual(P.from_text('class Game').size, P.cls('Game').size)


if __name__ == '__main__':
    unittest.main()
