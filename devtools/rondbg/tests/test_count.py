"""count's clean-up: it removes only the hooks it set, so a trace or watch that runs beside it keeps its hooks."""
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from daemon import Daemon  # noqa: E402


class FakeRpc:
    """The rpc calls count makes, with the unhook ids it was given. fail_hook: the hook call (1-based) that
    raises; unhook_fails: every unhook raises after recording its id."""
    def __init__(self, fail_hook=None, unhook_fails=False):
        self.unhooked = []
        self.hooks = 0
        self.fail_hook, self.unhook_fails = fail_hook, unhook_fails

    def status(self):
        return {'frames': 100}

    def hook(self, hid, va, spec):
        self.hooks += 1
        if self.hooks == self.fail_hook:
            raise RuntimeError('hook failed')
        return True

    def hookcounts(self):
        return {'c1': {'calls': 3}, 'c2': {'calls': 5}}

    def unhook(self, hid):
        self.unhooked.append(hid)
        if self.unhook_fails:
            raise RuntimeError('unhook failed')
        return 1


def fake_daemon(rpc):
    vas = {'A': 0x401000, 'B': 0x402000}
    return types.SimpleNamespace(
        hook_seq=0,
        _game=lambda: types.SimpleNamespace(rpc=rpc),
        _resolve_fn=lambda fn: (vas[fn], None),
        _inside_fn=lambda va, spec: spec,
        _limit_now=lambda: None,
        _unhook_own=Daemon._unhook_own,
        sym=types.SimpleNamespace(name_at=lambda va: 'fn_%x' % va))


class CountTest(unittest.TestCase):
    def test_count_removes_only_its_hooks(self):
        rpc = FakeRpc()
        r = Daemon.op_count(fake_daemon(rpc), ['A', 'B'], seconds=0)
        self.assertEqual(sorted(rpc.unhooked), ['c1', 'c2'])
        self.assertNotIn('all', rpc.unhooked)
        self.assertEqual(r['counts'], {'A': 3, 'B': 5})

    def test_failed_hook_still_removes_the_ones_set(self):
        rpc = FakeRpc(fail_hook=2)
        with self.assertRaisesRegex(RuntimeError, 'hook failed'):
            Daemon.op_count(fake_daemon(rpc), ['A', 'B'], seconds=0)
        self.assertIn('c1', rpc.unhooked)
        self.assertNotIn('all', rpc.unhooked)

    def test_unhook_error_does_not_hide_the_first_error(self):
        rpc = FakeRpc(fail_hook=2, unhook_fails=True)
        with self.assertRaisesRegex(RuntimeError, 'hook failed'):
            Daemon.op_count(fake_daemon(rpc), ['A', 'B'], seconds=0)
        self.assertIn('c1', rpc.unhooked)

    def test_unhook_error_alone_is_raised(self):
        rpc = FakeRpc(unhook_fails=True)
        with self.assertRaisesRegex(RuntimeError, 'unhook failed'):
            Daemon.op_count(fake_daemon(rpc), ['A', 'B'], seconds=0)
        self.assertEqual(sorted(rpc.unhooked), ['c1', 'c2'])


if __name__ == '__main__':
    unittest.main()
