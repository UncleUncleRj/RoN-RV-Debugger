"""codedeps.py: finding mini-racer and the TypeScript compiler, and saying how to get them when missing."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codedeps  # noqa: E402


class CodeDepsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='codedeps-test-', ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.vendor = Path(tmp.name)
        # The real vendor\site, which an earlier mini_racer() in this process may have put on sys.path.
        self.real_site = str(codedeps.VENDOR / 'site')
        patch = mock.patch.object(codedeps, 'VENDOR', self.vendor)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.forget)
        self.forget()

    @staticmethod
    def forget():
        for name in [n for n in sys.modules if n == 'py_mini_racer' or n.startswith('py_mini_racer.')]:
            del sys.modules[name]

    def clean_path(self):
        """sys.path without the real vendor\site, so only the stub vendor can provide py_mini_racer."""
        return [p for p in sys.path if p != self.real_site]

    def stub_vendor(self, typescript=True):
        package = self.vendor / 'site' / 'py_mini_racer'
        package.mkdir(parents=True)
        (package / '__init__.py').write_text('STUB = True\n')
        if typescript:
            (self.vendor / 'typescript.js').write_text('// compiler\n')

    def no_import(self):
        return mock.patch.object(codedeps, '_import_mini_racer', side_effect=ImportError('nope'))

    def test_status_missing_names_the_fix(self):
        with self.no_import():
            ok, reason = codedeps.status()
        self.assertFalse(ok)
        self.assertIn('codemode_deps.py', reason)
        self.assertNotIn('\n', reason)

    def test_status_ok_with_vendor(self):
        self.stub_vendor()
        with mock.patch.object(sys, 'path', self.clean_path()):
            self.assertEqual(codedeps.status(), (True, ''))

    def test_typescript_missing_is_reported(self):
        self.stub_vendor(typescript=False)
        with mock.patch.object(sys, 'path', self.clean_path()):
            ok, reason = codedeps.status()
        self.assertFalse(ok)
        self.assertIn('TypeScript', reason)
        with self.assertRaises(RuntimeError) as caught:
            codedeps.typescript_js()
        self.assertIn('codemode_deps.py', str(caught.exception))

    def test_mini_racer_comes_from_vendor_site(self):
        self.stub_vendor()
        with mock.patch.object(sys, 'path', self.clean_path()):
            self.assertTrue(codedeps.mini_racer().STUB)

    def test_typescript_js_path(self):
        self.stub_vendor()
        self.assertEqual(codedeps.typescript_js(), self.vendor / 'typescript.js')

    def test_mini_racer_missing_raises_with_the_fix(self):
        with self.no_import(), self.assertRaises(RuntimeError) as caught:
            codedeps.mini_racer()
        self.assertIn('codemode_deps.py', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
