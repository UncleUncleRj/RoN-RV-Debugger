"""Tests for tools/payload.py, which assembles the payload the exe carries.

    python -P -E tests/build/test_payload.py

Each test builds a small repository in a temp folder, with a fake embeddable Python zip and a fake frida
wheel, so nothing is downloaded.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / 'tools' / 'payload.py'

# What python.org (release_file API, sha256_sum) and PyPI (JSON digests.sha256) publish for the pinned files.
PUBLISHED_PYTHON_ZIP_SHA256 = 'a93abe456ab01bd96d7a085b3cdb6566b3063f4241360d114142fbdb07f0a310'
PUBLISHED_FRIDA_WHEEL_SHA256 = '9958304b63ee29fc27a67513a29b8f68e448f5e0aa6730f6bc20ac5594d44f69'

PUBLISHED_MINI_RACER_WHEEL_SHA256 = '4abd58c62c9955988dbc0cbf5a798914334fe570d2b192f8890bec20135ab6d1'
PUBLISHED_TYPESCRIPT_TGZ_SHA256 = '10e108c9cf7d5f2879053dff18515fb405abf2ccef63eaaf017d9c571687a1d3'

# python314._pth exactly as python-3.14.8-embed-amd64.zip holds it.
PTH = b'python314.zip\r\n.\r\n\r\n# Uncomment to run site.main() automatically\r\n#import site\r\n'
FRIDA_COPYING = b'wxWindows Library Licence, Version 3.1\n(fixture copy)\n'
MINI_RACER_LICENCE = b'ISC licence (fixture copy)\n'
TYPESCRIPT_LICENCE = b'Apache licence (fixture copy)\n'
TYPESCRIPT_NOTICES = b'TypeScript ThirdPartyNotices (fixture copy)\r\n'


def write(path, data=b''):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
    return path


def csproj(version):
    return ('<Project Sdk="Microsoft.NET.Sdk.Web">\r\n  <PropertyGroup>\r\n    <Version>%s</Version>\r\n'
            '  </PropertyGroup>\r\n</Project>\r\n' % version)


ATLAS_PAGE = ('<html><body><main><h2 id="table">The table</h2><p>Every function '
              '<span class="ev ev-static">static</span></p><table>'
              '<tr><td><code>GetTime</code></td><td><code>int</code></td><td>&ndash;</td><td><code>0x5a1000</code></td></tr>'
              '<tr><td><code>SetVar</code></td><td><code>void</code></td><td>string name, int v</td>'
              '<td><code>0x5a2000</code></td></tr></table></main></body></html>')


def make_fixture(base):
    """A repository root, a fake embeddable Python zip and a fake frida wheel under base."""
    root = base / 'repo'
    write(root / 'devtools' / 'rondbg' / 'daemon.py', 'print("daemon")\n')
    write(root / 'devtools' / 'rondbg' / 'rondbg.py', 'print("rondbg")\n')
    write(root / 'devtools' / 'rondbg' / 'tests' / 'test_x.py', 'pass\n')
    write(root / 'devtools' / 'rondbg' / '__pycache__' / 'x.pyc', b'\x00\x00pyc')
    write(root / 'devtools' / 'rondbg' / 'capture' / 'build' / 'rondbg_cap.dll', b'MZ not a real dll')
    write(root / 'devtools' / 'rondbg' / 'capture' / 'src.c', 'int x;\n')
    write(root / 'devtools' / 'rondbg' / 'vendor' / 'site' / 'py_mini_racer' / '__init__.py', 'X = 0\n')  # a developer's copy
    write(root / 'devtools' / 'rondbg' / 'vendor' / 'pdb_types.py', 'pass\n')   # app mode's rise.pdb reader
    # a sibling Atlas checkout: one page of sections and the script-function table (the build reads it, no download)
    write(base / 'RoN-Engine-Atlas' / 'deploy' / 're' / 'script-functions.html', ATLAS_PAGE)
    write(root / 'devtools' / 'rondbg' / 'vendor' / 'typescript.js', '// older compiler\n')
    write(root / 'devtools' / 'rondbg' / 'vendor' / 'typescript.sha256', 'abc')
    write(root / 'devtools' / 'rondbg' / 'vendor' / 'typescript-LICENSE.txt', 'a licence')
    write(root / 'devtools' / 'rondbg' / 'viewer' / 'index.html', '<!doctype html>\n')   # standalone rondbg's page
    write(root / 'devtools' / 'rondbg' / 'dist' / 'rondbg-2.0.0.zip', b'PK old zip')
    write(root / 'ui' / 'index.html', '<!doctype html>\n')
    write(root / 'agent' / 'manifest.json', '{"version": "0.1.0"}\n')
    write(root / 'agent' / '.claude' / 'settings.json', '{}\n')
    write(root / 'notices' / 'x.txt', 'a licence\n')
    write(root / 'src' / 'RoNRVDebugger' / 'RoNRVDebugger.csproj', csproj('0.1.0'))
    pyzip = base / 'inputs' / 'python-3.14.8-embed-amd64.zip'
    pyzip.parent.mkdir(parents=True)
    with zipfile.ZipFile(pyzip, 'w') as z:
        z.writestr('python.exe', b'MZ not a real python')
        z.writestr('python314._pth', PTH)
        z.writestr('LICENSE.txt', b'PSF licence (fixture copy)\n')
    wheel = base / 'inputs' / 'frida-17.27.4-cp37-abi3-win_amd64.whl'
    with zipfile.ZipFile(wheel, 'w') as z:
        z.writestr('frida/__init__.py', '__version__ = "17.27.4"\n')
        z.writestr('_frida.pyd', b'MZ a top-level module')
        z.writestr('frida-17.27.4.dist-info/METADATA', 'Name: frida\nVersion: 17.27.4\n')
        z.writestr('frida-17.27.4.dist-info/RECORD', '')
        z.writestr('frida-17.27.4.dist-info/licenses/COPYING', FRIDA_COPYING)
    # mini-racer's wheel keeps its modules under <name>.data/purelib/
    racer = base / 'inputs' / 'mini_racer-0.14.1-py3-none-win_amd64.whl'
    with zipfile.ZipFile(racer, 'w') as z:
        z.writestr('mini_racer-0.14.1.data/purelib/py_mini_racer/__init__.py', 'X = 1\n')
        z.writestr('mini_racer-0.14.1.data/purelib/py_mini_racer/mini_racer.dll', b'MZ v8')
        z.writestr('mini_racer-0.14.1.dist-info/METADATA', 'Name: mini-racer\n')
        z.writestr('mini_racer-0.14.1.dist-info/licenses/LICENSE', MINI_RACER_LICENCE)
    tgz = base / 'inputs' / 'typescript-5.9.3.tgz'
    with tarfile.open(tgz, 'w:gz') as t:
        for name, data in (('package/lib/typescript.js', b'// compiler\n'), ('package/LICENSE.txt', TYPESCRIPT_LICENCE),
                           ('package/ThirdPartyNoticeText.txt', TYPESCRIPT_NOTICES), ('package/README.md', b'readme\n')):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return root, pyzip, wheel, racer, tgz


def run(*args):
    return subprocess.run([sys.executable, '-P', '-E', str(SCRIPT), *map(str, args)],
                          capture_output=True, text=True, errors='replace', timeout=300)


def error_lines(p):
    return [line for line in p.stderr.splitlines() if line.startswith('error:')]


def load_payload():
    spec = importlib.util.spec_from_file_location('payload_under_test', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def files_under(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file())


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PayloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='payload-test-', ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root, self.pyzip, self.wheel, self.racer, self.tgz = make_fixture(self.base)

    def args(self, out=None, verify=False):
        args = ['--root', self.root, '--out', out or self.base / 'out', '--cache', self.base / 'cache',
                '--python-zip', self.pyzip, '--frida-wheel', self.wheel,
                '--mini-racer-wheel', self.racer, '--typescript-tgz', self.tgz]
        return args if verify else args + ['--no-verify']

    def build(self, *extra, out=None, verify=False):
        return run(*self.args(out, verify), *extra)

    def built(self, *extra, out=None):
        p = self.build(*extra, out=out)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p, Path(out or self.base / 'out')

    def assertOneError(self, p, *parts):
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        errors = error_lines(p)
        self.assertEqual(len(errors), 1, p.stderr)
        for part in parts:
            self.assertIn(str(part), errors[0])
        self.assertEqual(p.stdout, '')
        return errors[0]

    def test_payload_layout(self):
        p, out = self.built()
        for rel in ['python/python.exe', 'python/Lib/site-packages/frida/__init__.py', 'engine/daemon.py',
                    'engine/rondbg.py', 'engine/capture/build/rondbg_cap.dll', 'ui/index.html',
                    'agent/manifest.json', 'agent/.claude/settings.json', 'notices/x.txt',
                    'python/Lib/site-packages/py_mini_racer/mini_racer.dll', 'engine/vendor/typescript.js']:
            self.assertTrue((out / rel).is_file(), rel)
        self.assertEqual((out / 'engine' / 'version.txt').read_bytes(), b'0.1.0')
        self.assertEqual(sorted(p.name for p in out.iterdir()), ['agent', 'engine', 'notices', 'python', 'ui'])
        self.assertFalse((out / 'engine' / 'tests').exists())
        self.assertFalse((out / 'engine' / 'viewer').exists())
        self.assertFalse((out / 'engine' / 'dist').exists())
        self.assertEqual(list(out.rglob('__pycache__')), [])
        self.assertEqual(list(out.rglob('*.pyc')), [])
        self.assertEqual(files_under(out / 'engine' / 'capture'), ['build/rondbg_cap.dll'])
        # one summary line, with the file count and the size
        lines = p.stdout.splitlines()
        self.assertEqual(len(lines), 1, p.stdout)
        self.assertRegex(lines[0], r'\b%d files\b' % len(files_under(out)))
        self.assertRegex(lines[0], r'\d+\.\d MB')
        self.assertEqual(p.stderr.splitlines(), [line for line in p.stderr.splitlines() if line.startswith('warning:')])

    def test_wheel_installs_its_modules_and_ships_its_licence(self):
        write(self.root / 'notices' / 'frida-LICENSE.txt', 'an older copy\n')
        _, out = self.built()
        site = out / 'python' / 'Lib' / 'site-packages'
        self.assertEqual(sorted(p.name for p in site.iterdir()), ['_frida.pyd', 'frida', 'py_mini_racer'])
        self.assertEqual((out / 'notices' / 'frida-LICENSE.txt').read_bytes(), FRIDA_COPYING)
        self.assertEqual((out / 'notices' / 'mini-racer.txt').read_bytes(), MINI_RACER_LICENCE)
        self.assertEqual((out / 'notices' / 'typescript.txt').read_bytes(), TYPESCRIPT_LICENCE)
        self.assertEqual((out / 'notices' / 'typescript-ThirdPartyNoticeText.txt').read_bytes(), TYPESCRIPT_NOTICES)
        self.assertEqual((out / 'engine' / 'vendor' / 'typescript.js').read_bytes(), b'// compiler\n')
        self.assertFalse((out / 'engine' / 'vendor' / 'site').exists())
        # no stamp, licence copy or site
        self.assertEqual(files_under(out / 'engine' / 'vendor'), ['atlas-index.json', 'pdb_types.py', 'typescript.js'])

    def test_atlas_index_from_the_sibling_checkout(self):
        p, out = self.built()
        data = json.loads((out / 'engine' / 'vendor' / 'atlas-index.json').read_text(encoding='utf-8'))
        self.assertEqual(sorted(data), ['functions', 'sections', 'version'])    # no page stamps or fetch time
        self.assertEqual(data['functions']['SetVar']['params'], ['string name', 'int v'])
        self.assertEqual(data['functions']['GetTime']['params'], [])
        self.assertEqual([(s['anchor'], s['evidence']) for s in data['sections']], [('table', ['static'])])

    def test_atlas_index_given_or_from_a_pages_folder(self):
        index = self.base / 'inputs' / 'index.json'
        write(index, json.dumps({'version': 1, 'fetched': 5, 'sections': [{'page': 'a.html'}],
                                 'functions': {'F': {'name': 'F'}}}))
        _, out = self.built('--atlas-index', index)
        data = json.loads((out / 'engine' / 'vendor' / 'atlas-index.json').read_text(encoding='utf-8'))
        self.assertEqual(data, {'version': 1, 'sections': [{'page': 'a.html'}], 'functions': {'F': {'name': 'F'}}})
        pages = self.base / 'pages'
        write(pages / 'script-functions.html', ATLAS_PAGE.replace('GetTime', 'GetDay'))
        _, out = self.built('--atlas-pages', pages)
        data = json.loads((out / 'engine' / 'vendor' / 'atlas-index.json').read_text(encoding='utf-8'))
        self.assertIn('GetDay', data['functions'])

    def test_atlas_index_problems_are_errors(self):
        self.assertOneError(self.build('--atlas-pages', self.base / 'no-pages'), 'no Atlas pages folder')
        empty = self.base / 'inputs' / 'empty.json'
        write(empty, '{"version": 1, "sections": [], "functions": {}}')
        self.assertOneError(self.build('--atlas-index', empty), 'no sections or no script functions')

    def test_pth_lists_site_packages(self):
        _, out = self.built()
        data = (out / 'python' / 'python314._pth').read_bytes()
        self.assertIn(b'\r\n', data)
        self.assertNotIn(b'\r\r\n', data)
        self.assertNotIn(b'\n', data.replace(b'\r\n', b''))
        self.assertNotIn(b'\r', data.replace(b'\r\n', b''))
        lines = data.split(b'\r\n')
        self.assertIn(b'Lib\\site-packages', lines)
        # the zip's own lines stay, in their order, with import site still commented out
        self.assertEqual([line for line in lines if line != b'Lib\\site-packages'], PTH.split(b'\r\n'))
        self.assertIn(b'#import site', lines)
        self.assertNotIn(b'import site', lines)

    def test_zip_is_deterministic(self):
        zip1, zip2 = self.base / 'z1' / 'payload.zip', self.base / 'z2' / 'payload.zip'
        p1, out1 = self.built('--zip', zip1, out=self.base / 'out1')
        # touched between runs
        os.utime(self.root / 'devtools' / 'rondbg' / 'daemon.py', (1_000_000_000, 1_000_000_000))
        p2, _ = self.built('--zip', zip2, out=self.base / 'out2')
        self.assertEqual(zip1.read_bytes(), zip2.read_bytes())
        build1, build2 = (zip1.parent / 'payload.build').read_bytes(), (zip2.parent / 'payload.build').read_bytes()
        self.assertEqual(build1, build2)
        self.assertRegex(build1.decode('ascii'), r'\A[0-9a-f]{12}\Z')
        self.assertEqual(build1.decode('ascii'), sha256(zip1)[:12])
        self.assertIn(build1.decode('ascii'), p1.stdout)
        self.assertEqual(len(p1.stdout.splitlines()), 1, p1.stdout)
        with zipfile.ZipFile(zip1) as z:
            infos = z.infolist()
        names = [i.filename for i in infos]
        self.assertEqual(names, sorted(names))
        self.assertEqual(names, files_under(out1))
        self.assertEqual({i.date_time for i in infos}, {(1980, 1, 1, 0, 0, 0)})
        self.assertEqual(len({(i.create_system, i.external_attr) for i in infos}), 1)

    def test_hash_mismatch_fails(self):
        write(self.base / 'out' / 'engine' / 'earlier.txt', 'from an earlier build')
        p = self.build(verify=True)
        self.assertOneError(p, self.pyzip.name, sha256(self.pyzip), PUBLISHED_PYTHON_ZIP_SHA256)
        # the inputs are checked before the old payload is touched
        self.assertTrue((self.base / 'out' / 'engine' / 'earlier.txt').is_file())

    def test_wheel_hash_mismatch_fails(self):
        payload = load_payload()
        payload.PYTHON_ZIP_SHA256 = sha256(self.pyzip)  # the fake zip passes, so the wheel is checked next
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(err):
            code = payload.main([str(a) for a in self.args(verify=True)])
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), '')
        errors = [line for line in err.getvalue().splitlines() if line.startswith('error:')]
        self.assertEqual(len(errors), 1, err.getvalue())
        for part in (self.wheel.name, sha256(self.wheel), PUBLISHED_FRIDA_WHEEL_SHA256):
            self.assertIn(part, errors[0])

    def test_cached_copies_are_used_and_checked(self):
        cache = self.base / 'cache'
        cached_zip = write(cache / 'python-3.14.8-embed-amd64.zip', self.pyzip.read_bytes())
        write(cache / 'frida-17.27.4-cp37-abi3-win_amd64.whl', self.wheel.read_bytes())
        write(cache / self.racer.name, self.racer.read_bytes())
        write(cache / self.tgz.name, self.tgz.read_bytes())
        args = ['--root', self.root, '--out', self.base / 'out', '--cache', cache]
        p = run(*args, '--no-verify')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn('downloading', p.stderr)
        self.assertTrue((self.base / 'out' / 'python' / 'python.exe').is_file())
        error = self.assertOneError(run(*args), cached_zip, sha256(cached_zip), PUBLISHED_PYTHON_ZIP_SHA256)
        self.assertIn('delete it', error)

    def test_pins_are_the_published_values(self):
        payload = load_payload()
        self.assertEqual(payload.PYTHON_URL, 'https://www.python.org/ftp/python/3.14.8/python-3.14.8-embed-amd64.zip')
        self.assertEqual(payload.PYTHON_ZIP_SHA256, PUBLISHED_PYTHON_ZIP_SHA256)
        self.assertEqual(payload.FRIDA_WHEEL, 'frida-17.27.4-cp37-abi3-win_amd64.whl')
        self.assertEqual(payload.FRIDA_WHEEL_SHA256, PUBLISHED_FRIDA_WHEEL_SHA256)
        self.assertEqual(payload.MINI_RACER_WHEEL, 'mini_racer-0.14.1-py3-none-win_amd64.whl')
        self.assertEqual(payload.MINI_RACER_WHEEL_SHA256, PUBLISHED_MINI_RACER_WHEEL_SHA256)
        self.assertEqual(payload.TYPESCRIPT_TGZ_URL, 'https://registry.npmjs.org/typescript/-/typescript-5.9.3.tgz')
        self.assertEqual(payload.TYPESCRIPT_TGZ_SHA256, PUBLISHED_TYPESCRIPT_TGZ_SHA256)

    def test_version_from_csproj(self):
        write(self.root / 'src' / 'RoNRVDebugger' / 'RoNRVDebugger.csproj', csproj('2.3.4'))
        _, out = self.built()
        self.assertEqual((out / 'engine' / 'version.txt').read_bytes(), b'2.3.4')
        _, out = self.built('--version', '9.8.7', out=self.base / 'out2')
        self.assertEqual((out / 'engine' / 'version.txt').read_bytes(), b'9.8.7')

    def test_missing_version_is_an_error(self):
        project = self.root / 'src' / 'RoNRVDebugger' / 'RoNRVDebugger.csproj'
        write(project, '<Project Sdk="Microsoft.NET.Sdk.Web">\r\n</Project>\r\n')
        self.assertOneError(self.build(), '--version', 'RoNRVDebugger.csproj')
        project.unlink()
        self.assertOneError(self.build(), '--version', 'RoNRVDebugger.csproj')
        self.assertFalse((self.base / 'out').exists())

    def test_bad_version_is_an_error(self):
        self.assertOneError(self.build('--version', '1.0 beta'), "'1.0 beta'")
        self.assertFalse((self.base / 'out').exists())

    def test_missing_capture_dll_is_an_error(self):
        (self.root / 'devtools' / 'rondbg' / 'capture' / 'build' / 'rondbg_cap.dll').unlink()
        self.assertOneError(self.build(), 'rondbg_cap.dll', 'devtools\\rondbg\\capture\\build.ps1')

    def test_missing_input_file_is_an_error(self):
        missing = self.base / 'inputs' / 'nothing-here.zip'
        p = run(*self.args(), '--python-zip', missing)
        self.assertOneError(p, missing)

    def test_out_is_emptied_first(self):
        write(self.base / 'out' / 'engine' / 'stale.py', 'from an earlier build')
        write(self.base / 'out' / 'python' / 'stale.txt', 'from an earlier build')
        _, out = self.built()
        self.assertFalse((out / 'engine' / 'stale.py').exists())
        self.assertFalse((out / 'python' / 'stale.txt').exists())

    def test_refuses_to_empty_a_folder_that_is_not_a_payload(self):
        folder = self.base / 'documents'
        write(folder / 'notes.txt', 'keep me')
        self.assertOneError(self.build(out=folder), folder, 'notes.txt')
        self.assertEqual((folder / 'notes.txt').read_bytes(), b'keep me')

    def test_bad_arguments_give_one_error_line(self):
        p = run('--no-such-option')
        self.assertOneError(p, '--no-such-option')
        self.assertEqual(p.stderr.splitlines(), error_lines(p))


if __name__ == '__main__':
    unittest.main()
