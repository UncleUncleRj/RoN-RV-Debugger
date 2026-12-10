import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP  # noqa: E402
from symbols import Symbols, parse_signature, split_params  # noqa: E402

S = Symbols.load(MAP)


class SymbolsTest(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(S.timestamp, 0x6674863F)

    def test_data_and_functions(self):
        self.assertEqual(S.addr('game'), 0xE37EC0)
        self.assertEqual(S.addr('ConsoleWin::parse_cmd'), 0x7D6470)
        self.assertEqual(S.addr('?console_say@ConsoleWin@@QAEXABVString@@@Z'), 0x7E5F70)
        self.assertEqual(S.addr('MiscAccess::console_win'), 0xE7FA84)
        self.assertEqual(S.addr('0x591EF0'), 0x591EF0)

    def test_name_at_and_vtable(self):
        self.assertEqual(S.name_at(0x591EF4), 'Game::do_frame+0x4')
        self.assertEqual(S.func_at(0x591EF4), (0x591EF0, 'Game::do_frame'))
        self.assertEqual((S.is_func_start(0x591EF0), S.is_func_start(0x591EF4)), (True, False))
        self.assertEqual(S.vtable_class(0xB417D0), 'Unit')

    def test_signature(self):
        sig = S.signature('ConsoleWin::parse_cmd')
        self.assertEqual(sig.conv, 'thiscall')
        self.assertEqual(sig.ret, 'int')
        self.assertEqual(sig.params, ['class String const &', 'int', 'int'])
        self.assertEqual(S.signature('Game::do_frame').params, [])

    def test_data_type_text(self):
        self.assertEqual(S.data_type_text('game'), 'class Game')
        self.assertEqual(S.data_type_text('MiscAccess::console_win'), 'class ConsoleWin *')

    def test_typo_suggests(self):
        with self.assertRaises(KeyError) as cm:
            S.addr('Game::do_fram')
        self.assertIn('Game::do_frame', str(cm.exception))

    def test_helpers(self):
        self.assertEqual(split_params('class A<int,2> const &,int'), ['class A<int,2> const &', 'int'])
        self.assertEqual(split_params('void'), [])
        sig = parse_signature('public: static void __cdecl System::modal_idle(void)')
        self.assertTrue(sig.static)
        self.assertEqual((sig.conv, sig.ret, sig.params), ('cdecl', 'void', []))


if __name__ == '__main__':
    unittest.main()
