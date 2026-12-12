"""Shared by the coexistence and PLAY tests (test_coexistence.py, test_revived_play.py): no Frida device, and
stand-ins for the symbols and the types."""
import sys
import types
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import game  # noqa: E402


def no_frida(test):
    """Game() asks Frida for the local device, which unpacks Frida's helpers into TEMP: never in these tests."""
    p = mock.patch.object(game.frida, 'get_local_device', lambda: None)
    p.start()
    test.addCleanup(p.stop)


class FakeSym:
    """Symbols where every name is at 0x401000."""
    def addr(self, name):
        return 0x401000


class FakeTypes:
    """Types where every member is at offset 4."""
    def member(self, cls, name):
        return types.SimpleNamespace(offset=4)
