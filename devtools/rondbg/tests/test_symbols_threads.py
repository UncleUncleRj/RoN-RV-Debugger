"""The demangler under several threads: a plan tick and the agent's program read the game at the same time."""
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import symbols

NAMES = {'?game@@3VGame@@A': 'class Game game',
         '?console@MiscAccess@@2AAVConsoleWin@@A': 'public: static class ConsoleWin & MiscAccess::console',
         '?get_attrition@UnitData@@QBEHH@Z': 'public: int __thiscall UnitData::get_attrition(int)const '}


class ThreadsTest(unittest.TestCase):
    def test_each_thread_gets_its_own_answer(self):
        wrong = []

        def work():
            for _ in range(300):
                for mangled, full in NAMES.items():
                    got = symbols.undecorate(mangled, symbols.UNDNAME_COMPLETE)
                    if got != full:
                        wrong.append((mangled, got))
        interval = sys.getswitchinterval()
        sys.setswitchinterval(1e-4)
        try:
            threads = [threading.Thread(target=work) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        finally:
            sys.setswitchinterval(interval)
        self.assertEqual(wrong[:3], [], '%d wrong' % len(wrong))


if __name__ == '__main__':
    unittest.main()
