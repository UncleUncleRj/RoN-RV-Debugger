"""count's clean-up: it removes only the hooks it set, so a trace or watch that runs beside it keeps its hooks."""
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from daemon import Daemon  # noqa: E402


class FakeRpc:
    """The rpc calls count makes, with the unhook ids it was given."""
    def __init__(self):
        self.unhooked = []

    def status(self):
        return {'frames': 100}

    def hook(self, hid, va, spec):
        return True

    def hookcounts(self):
        return {'c1': {'calls': 3}, 'c2': {'calls': 5}}

    def unhook(self, hid):
        self.unhooked.append(hid)
        return 1


class CountTest(unittest.TestCase):
    def test_count_removes_only_its_hooks(self):
        rpc = FakeRpc()
        vas = {'A': 0x401000, 'B': 0x402000}
        d = types.SimpleNamespace(
            hook_seq=0,
            _game=lambda: types.SimpleNamespace(rpc=rpc),
            _resolve_fn=lambda fn: (vas[fn], None),
            _inside_fn=lambda va, spec: spec,
            _limit_now=lambda: None,
            sym=types.SimpleNamespace(name_at=lambda va: 'fn_%x' % va))
        r = Daemon.op_count(d, ['A', 'B'], seconds=0)
        self.assertEqual(sorted(rpc.unhooked), ['c1', 'c2'])
        self.assertNotIn('all', rpc.unhooked)
        self.assertEqual(r['counts'], {'A': 3, 'B': 5})


if __name__ == '__main__':
    unittest.main()
