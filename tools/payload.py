r"""Assemble the payload that RoN-RV-Debugger.exe carries and unpacks at its first start.

    python -P -E tools/payload.py [--root DIR] [--out DIR] [--zip FILE] [--cache DIR] [--version V]
                                  [--python-zip FILE] [--frida-wheel FILE]
                                  [--mini-racer-wheel FILE] [--typescript-tgz FILE]
                                  [--atlas-pages DIR | --atlas-index FILE] [--no-verify]

<out> (emptied first) gets:
  python\    Python's Windows embeddable package, with frida and mini-racer in Lib\site-packages
  engine\    the engine, from devtools\rondbg (rondbg), without tests\, viewer\, dist\, __pycache__\ and *.pyc; from capture\ only build\rondbg_cap.dll;
             plus version.txt, vendor\typescript.js (the TypeScript compiler) and vendor\atlas-index.json
             (the Engine Atlas's index, which the engine reads when the public Atlas cannot be reached)
  ui\        the window's page
  agent\     the workspace template, dot-folders included
  notices\   the third-party licence texts; those of frida, mini-racer and TypeScript come from the files that ship
--zip also writes a deterministic zip of <out> and, beside it, <zip stem>.build: the first 12 hex
characters of the zip's SHA-256, which is the build id.

The embeddable zip comes from python.org, the frida and mini-racer wheels through pip and the TypeScript
package from the npm registry; all are pinned by SHA-256 and kept in --cache. The Atlas index is built with the
engine's own atlas.py from --atlas-pages, else a sibling RoN-Engine-Atlas checkout (<root>\..\RoN-Engine-Atlas\
deploy\re), else the public Atlas (fetched, kept in --cache for a day); --atlas-index takes a ready index. Standard library only. Exit 0 with one summary line, or 1 with one error: line.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

# Python's Windows embeddable package (amd64). The SHA-256 is the value python.org publishes: the
# release_file API (https://www.python.org/api/v2/downloads/release_file/?release=1126, entry "Windows
# embeddable package (64-bit)", field sha256_sum); a download of the file has the same SHA-256.
PYTHON_VERSION = '3.14.8'
PYTHON_ZIP = 'python-%s-embed-amd64.zip' % PYTHON_VERSION
PYTHON_URL = 'https://www.python.org/ftp/python/%s/%s' % (PYTHON_VERSION, PYTHON_ZIP)
PYTHON_ZIP_SHA256 = 'a93abe456ab01bd96d7a085b3cdb6566b3063f4241360d114142fbdb07f0a310'

# frida's wheel for 64-bit Windows (abi3, so it fits Python 3.14). The SHA-256 is the value PyPI publishes
# (https://pypi.org/pypi/frida/17.27.4/json, digests.sha256 of this file); a download of the file has the
# same SHA-256. Its only requirement, typing_extensions, applies below Python 3.11, so no other package ships.
FRIDA_VERSION = '17.27.4'
FRIDA_WHEEL = 'frida-%s-cp37-abi3-win_amd64.whl' % FRIDA_VERSION
FRIDA_WHEEL_SHA256 = '9958304b63ee29fc27a67513a29b8f68e448f5e0aa6730f6bc20ac5594d44f69'

# mini-racer's wheel for 64-bit Windows (V8 for Python; one wheel for every Python 3). The SHA-256 is the
# value PyPI publishes for this file. Its module is py_mini_racer.
MINI_RACER_VERSION = '0.14.1'
MINI_RACER_WHEEL = 'mini_racer-%s-py3-none-win_amd64.whl' % MINI_RACER_VERSION
MINI_RACER_WHEEL_SHA256 = '4abd58c62c9955988dbc0cbf5a798914334fe570d2b192f8890bec20135ab6d1'

# The TypeScript compiler as the npm registry serves it; the engine runs package/lib/typescript.js in V8.
# The SHA-256 is that of the registry's tarball.
TYPESCRIPT_VERSION = '5.9.3'
TYPESCRIPT_TGZ = 'typescript-%s.tgz' % TYPESCRIPT_VERSION
TYPESCRIPT_TGZ_URL = 'https://registry.npmjs.org/typescript/-/' + TYPESCRIPT_TGZ
TYPESCRIPT_TGZ_SHA256 = '10e108c9cf7d5f2879053dff18515fb405abf2ccef63eaaf017d9c571687a1d3'
TYPESCRIPT_FILES = {'package/lib/typescript.js': 'typescript.js', 'package/LICENSE.txt': 'LICENSE.txt',
                    'package/ThirdPartyNoticeText.txt': 'ThirdPartyNoticeText.txt'}

CSPROJ = Path('src') / 'RoNRVDebugger' / 'RoNRVDebugger.csproj'
ENGINE_SOURCE = Path('devtools') / 'rondbg'     # the engine is rondbg; in the payload its folder is engine\
CAPTURE_DLL = ENGINE_SOURCE / 'capture' / 'build' / 'rondbg_cap.dll'
SOURCES = {'engine': ENGINE_SOURCE, 'ui': Path('ui'), 'agent': Path('agent'), 'notices': Path('notices')}  # payload: source
PAYLOAD = ('python',) + tuple(SOURCES)
SITE_PACKAGES = 'Lib\\site-packages'
ZIP_TIME = (1980, 1, 1, 0, 0, 0)
ZIP_ATTR = 0x20  # FILE_ATTRIBUTE_ARCHIVE, the same on every entry
USER_AGENT = 'RoN-RV-Debugger-build'


class PayloadError(Exception):
    """A failure, reported as one error: line."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise PayloadError(message)


def log(line):
    """Progress goes to stderr: stdout holds only the summary line."""
    print(line, file=sys.stderr)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def check_sha256(path, expected, name=None, note=''):
    actual = sha256_of(path)
    if actual != expected:
        raise PayloadError('%s: SHA-256 %s, expected %s%s' % (name or path, actual, expected, note))


def read_version(root):
    project = root / CSPROJ
    if project.is_file():
        m = re.search(r'<Version>\s*([^<]*?)\s*</Version>', project.read_text(encoding='utf-8-sig'))
        if m and m.group(1):
            return m.group(1)
    raise PayloadError('no version: pass --version, or set <Version> in %s' % project)


def check_sources(root):
    for source in SOURCES.values():
        if not (root / source).is_dir():
            raise PayloadError('missing folder %s' % (root / source))
    if not (root / CAPTURE_DLL).is_file():
        raise PayloadError('%s is missing: build it first with devtools\\rondbg\\capture\\build.ps1' % (root / CAPTURE_DLL))


def check_out(out):
    """--out is emptied, so it must be a missing or empty folder, or a payload from an earlier run."""
    if not out.exists():
        return
    if not out.is_dir():
        raise PayloadError('%s is not a folder' % out)
    others = sorted(p.name for p in out.iterdir() if p.name not in PAYLOAD)
    if others:
        raise PayloadError('%s holds %s, which is not part of a payload: refusing to empty it'
                           % (out, ', '.join(others[:3]) + (', ...' if len(others) > 3 else '')))


def empty(out):
    if out.exists():
        for p in out.iterdir():
            if p.is_dir() and not p.is_symlink() and not p.is_junction():
                shutil.rmtree(p)
            else:
                p.unlink()
    out.mkdir(parents=True, exist_ok=True)


def download_python(folder):
    part = folder / (PYTHON_ZIP + '.part')
    log('downloading %s' % PYTHON_URL)
    request = urllib.request.Request(PYTHON_URL, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=120) as r, open(part, 'wb') as f:
            shutil.copyfileobj(r, f, 1 << 20)
    except OSError as e:
        part.unlink(missing_ok=True)
        raise PayloadError('download of %s failed: %s' % (PYTHON_URL, e))
    return part, PYTHON_URL


def download_wheel(folder, name, project, version):
    """pip download of one pinned win_amd64 wheel into folder; returns (the .part file, where it came from)."""
    pip_dir = Path(tempfile.mkdtemp(prefix='pip-', dir=folder))
    try:
        log('downloading %s with pip' % name)
        p = subprocess.run([sys.executable, '-P', '-E', '-m', 'pip', 'download', '%s==%s' % (project, version),
                            '--only-binary=:all:', '--platform', 'win_amd64',
                            '--python-version', '.'.join(PYTHON_VERSION.split('.')[:2]), '--no-deps',
                            '--disable-pip-version-check', '-d', str(pip_dir)],
                           capture_output=True, text=True, errors='replace')
        if p.returncode != 0:
            last = (p.stderr.strip() or p.stdout.strip() or 'no output').splitlines()[-1]
            raise PayloadError('pip download %s==%s failed (exit %d): %s' % (project, version, p.returncode, last))
        got = pip_dir / name
        if not got.is_file():
            raise PayloadError('pip download gave %s, not %s'
                               % (', '.join(sorted(f.name for f in pip_dir.iterdir())) or 'nothing', name))
        part = folder / (name + '.part')
        got.replace(part)
        return part, name + ' from PyPI'
    finally:
        shutil.rmtree(pip_dir, ignore_errors=True)


def download_frida(folder):
    return download_wheel(folder, FRIDA_WHEEL, 'frida', FRIDA_VERSION)


def download_mini_racer(folder):
    return download_wheel(folder, MINI_RACER_WHEEL, 'mini-racer', MINI_RACER_VERSION)


def download_typescript(folder):
    part = folder / (TYPESCRIPT_TGZ + '.part')
    log('downloading %s' % TYPESCRIPT_TGZ_URL)
    request = urllib.request.Request(TYPESCRIPT_TGZ_URL, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=120) as r, open(part, 'wb') as f:
            shutil.copyfileobj(r, f, 1 << 20)
    except OSError as e:
        part.unlink(missing_ok=True)
        raise PayloadError('download of %s failed: %s' % (TYPESCRIPT_TGZ_URL, e))
    return part, TYPESCRIPT_TGZ_URL


def get_input(given, cached, expected, verify, download):
    """The given file, else the cached copy, else a download into the cache. Checked against its pin."""
    if given:
        path = Path(given)
        if not path.is_file():
            raise PayloadError('no such file: %s' % path)
        if verify:
            check_sha256(path, expected)
        return path
    if cached.is_file():
        if verify:
            check_sha256(cached, expected, note='; delete it to download it again')
        return cached
    cached.parent.mkdir(parents=True, exist_ok=True)
    part, source = download(cached.parent)
    try:
        if verify:
            check_sha256(part, expected, name=source)  # a bad download never lands in the cache
        part.replace(cached)
    finally:
        part.unlink(missing_ok=True)
    return cached


def add_site_packages(python):
    """List Lib\\site-packages in python3*._pth, after the stdlib zip; written with CRLF line ends."""
    pths = sorted(python.glob('python3*._pth'))
    if len(pths) != 1:
        raise PayloadError('the embeddable zip holds %d python3*._pth files, expected 1' % len(pths))
    lines = pths[0].read_bytes().decode('utf-8').splitlines()
    if SITE_PACKAGES not in lines:
        at = next((i + 1 for i, line in enumerate(lines) if line.lower().endswith('.zip')), 0)
        lines.insert(at, SITE_PACKAGES)
    pths[0].write_bytes(('\r\n'.join(lines) + '\r\n').encode('utf-8'))


def install_wheel(wheel, site, package='frida'):
    """Extract the wheel's modules into site; return its licence text, or None. *.dist-info is not installed.

    A wheel with Root-Is-Purelib false keeps its modules under <name>.data\\purelib\\; they land in site too.
    """
    licences = []
    with zipfile.ZipFile(wheel) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            top, _, rest = info.filename.partition('/')
            if top.endswith('.dist-info'):
                base = info.filename.rsplit('/', 1)[-1].upper()
                if '/licenses/' in info.filename or base.startswith(('LICENSE', 'LICENCE', 'COPYING')):
                    licences.append((info.filename, z.read(info)))
                continue
            if top.endswith('.data'):
                kind, _, rest = rest.partition('/')
                if kind not in ('purelib', 'platlib'):
                    continue
            else:
                rest = info.filename
            target = (site / rest).resolve()
            if not target.is_relative_to(site.resolve()):
                raise PayloadError('%s holds an unsafe path: %s' % (wheel, info.filename))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(info))
    if not (site / package / '__init__.py').is_file():
        raise PayloadError('%s holds no %s package' % (wheel, package))
    return b'\n\n'.join(text for _, text in sorted(licences)) or None


def extract_typescript(tgz, folder):
    """Extract the compiler, its licence and its third-party notices from the npm tarball into folder, under the
    names in TYPESCRIPT_FILES."""
    with tarfile.open(tgz) as t:
        for member, name in TYPESCRIPT_FILES.items():
            f = t.extractfile(member)
            if f is None:
                raise PayloadError('%s holds no %s' % (tgz, member))
            (folder / name).write_bytes(f.read())


def skip_caches(folder, names):
    return {n for n in names if n == '__pycache__' or n.endswith('.pyc')}


def engine_filter(engine):
    """copytree's ignore for the engine: no tests\\, viewer\\ (standalone rondbg's page), dist\\, caches or capture sources; only the built capture DLL, and from vendor\\ only pdb_types.py (app mode's rise.pdb reader) and typescript.js (the payload's own site-packages holds mini-racer)."""
    def ignore(folder, names):
        skip = skip_caches(folder, names)
        rel = Path(folder).relative_to(engine).parts
        if rel == ():
            skip |= {'tests', 'viewer', 'dist'} & set(names)
        elif rel == ('vendor',):
            skip |= set(names) - {'pdb_types.py', 'typescript.js'}
        elif rel == ('capture',):
            skip |= set(names) - {'build'}
        elif rel == ('capture', 'build'):
            skip |= set(names) - {'rondbg_cap.dll'}
        return skip
    return ignore


def build(root, out, python_zip, wheel, mini_racer, typescript, version, atlas):
    empty(out)
    python = out / 'python'
    with zipfile.ZipFile(python_zip) as z:
        z.extractall(python)
    add_site_packages(python)
    site = python / SITE_PACKAGES
    site.mkdir(parents=True, exist_ok=True)
    licence = install_wheel(wheel, site)
    mini_racer_licence = install_wheel(mini_racer, site, 'py_mini_racer')
    shutil.copytree(root / ENGINE_SOURCE, out / 'engine', ignore=engine_filter(root / ENGINE_SOURCE))
    (out / 'engine' / 'version.txt').write_bytes(version.encode('ascii'))
    for name in ('ui', 'agent', 'notices'):
        shutil.copytree(root / name, out / name, ignore=skip_caches)
    if licence:
        (out / 'notices' / 'frida-LICENSE.txt').write_bytes(licence)
    if mini_racer_licence:
        (out / 'notices' / 'mini-racer.txt').write_bytes(mini_racer_licence)
    with tempfile.TemporaryDirectory(prefix='typescript-') as unpacked:
        extract_typescript(typescript, Path(unpacked))
        vendor = out / 'engine' / 'vendor'
        vendor.mkdir(exist_ok=True)
        shutil.copyfile(Path(unpacked) / 'typescript.js', vendor / 'typescript.js')
        shutil.copyfile(Path(unpacked) / 'LICENSE.txt', out / 'notices' / 'typescript.txt')
        shutil.copyfile(Path(unpacked) / 'ThirdPartyNoticeText.txt',
                        out / 'notices' / 'typescript-ThirdPartyNoticeText.txt')
    (out / 'engine' / 'vendor' / 'atlas-index.json').write_text(
        json.dumps(atlas, sort_keys=True, separators=(',', ':')), encoding='utf-8')


ATLAS_SIBLING = Path('..') / 'RoN-Engine-Atlas' / 'deploy' / 're'   # from the repository root
ATLAS_CACHE = 'atlas-index.json'
ATLAS_MAX_AGE = 24 * 3600


def engine_atlas():
    """The engine's atlas module (this script's own repository), for its page parser and fetcher."""
    engine = str(Path(__file__).resolve().parent.parent / ENGINE_SOURCE)
    if engine not in sys.path:
        sys.path.insert(0, engine)
    import atlas
    return atlas


def atlas_index(root, cache, pages=None, given=None):
    """The Atlas index to ship: a given index file, else built from a pages folder (given, or the sibling
    checkout), else fetched from the public Atlas (cached a day). Only what the engine reads is kept (no
    fetch time or page stamps), so the same pages give the same bytes."""
    if given:
        try:
            data = json.loads(Path(given).read_text(encoding='utf-8'))
        except ValueError as e:
            raise PayloadError('%s: not a JSON index (%s)' % (given, e))
        source = str(given)
    else:
        folder = Path(pages) if pages else (root / ATLAS_SIBLING).resolve()
        if pages and not folder.is_dir():
            raise PayloadError('no Atlas pages folder: %s' % folder)
        if folder.is_dir():
            data = engine_atlas().build_index(folder)
            source = str(folder)
        else:
            cached = cache / ATLAS_CACHE
            data = None
            try:
                if time.time() - cached.stat().st_mtime < ATLAS_MAX_AGE:
                    data = json.loads(cached.read_text(encoding='utf-8'))
                    source = '%s (cached)' % cached
            except (OSError, ValueError):
                data = None
            if data is None:
                atlas = engine_atlas()
                log('fetching the Atlas index from %s' % atlas.SITE)
                try:
                    data = atlas.fetch_online()
                except Exception as e:
                    raise PayloadError('no Atlas pages at %s and the public Atlas could not be fetched: %s' %
                                       (folder, e))
                cache.mkdir(parents=True, exist_ok=True)
                cached.write_text(json.dumps(data), encoding='utf-8')
                source = data.get('site', 'the public Atlas')
    if not isinstance(data, dict) or not data.get('sections') or not data.get('functions'):
        raise PayloadError('the Atlas index from %s has no sections or no script functions' % source)
    return {'version': data.get('version', 1), 'sections': data['sections'], 'functions': data['functions']}


def write_zip(out, zip_path):
    """Zip every file under out: sorted by path, one fixed time and attribute, so equal inputs give equal bytes."""
    files = sorted((p.relative_to(out).as_posix(), p) for p in out.rglob('*') if p.is_file())
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    part = zip_path.with_name(zip_path.name + '.part')
    try:
        with zipfile.ZipFile(part, 'w') as z:
            for name, path in files:
                info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
                info.create_system = 0
                info.external_attr = ZIP_ATTR
                info.compress_type = zipfile.ZIP_DEFLATED
                info.compress_level = 9
                info.file_size = path.stat().st_size
                with open(path, 'rb') as src, z.open(info, 'w') as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
        part.replace(zip_path)
    finally:
        part.unlink(missing_ok=True)
    build_id = sha256_of(zip_path)[:12]
    (zip_path.parent / (zip_path.stem + '.build')).write_bytes(build_id.encode('ascii'))
    return build_id


def main(argv=None):
    ap = Parser(prog='payload.py', description=__doc__.splitlines()[0])
    ap.add_argument('--root', help='the repository root (default: the folder above tools\\)')
    ap.add_argument('--out', help='the payload folder, emptied first (default: <root>\\build\\payload)')
    ap.add_argument('--zip', help='also write this zip and, beside it, <zip stem>.build')
    ap.add_argument('--cache', help='where downloads are kept (default: <root>\\.cache)')
    ap.add_argument('--version', help='the version for engine\\version.txt (default: <Version> in the csproj)')
    ap.add_argument('--python-zip', help='this embeddable zip instead of the download')
    ap.add_argument('--frida-wheel', help='this frida wheel instead of the download')
    ap.add_argument('--mini-racer-wheel', help='this mini-racer wheel instead of the download')
    ap.add_argument('--typescript-tgz', help='this TypeScript tarball instead of the download')
    ap.add_argument('--atlas-pages', help='build the Atlas index from this folder of re\\ pages')
    ap.add_argument('--atlas-index', help='ship this ready Atlas index (JSON) instead of building one')
    ap.add_argument('--no-verify', action='store_true', help='skip the SHA-256 pins (tests only)')
    try:
        a = ap.parse_args(argv)
        root = Path(os.path.abspath(a.root)) if a.root else Path(__file__).resolve().parent.parent
        out = Path(os.path.abspath(a.out)) if a.out else root / 'build' / 'payload'
        cache = Path(os.path.abspath(a.cache)) if a.cache else root / '.cache'
        version = a.version or read_version(root)
        if not re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z.+-]*', version):
            raise PayloadError('bad version %r' % version)
        check_sources(root)
        check_out(out)
        verify = not a.no_verify
        if not verify:
            log('warning: --no-verify: the SHA-256 pins are not checked (for tests only)')
        python_zip = get_input(a.python_zip, cache / PYTHON_ZIP, PYTHON_ZIP_SHA256, verify, download_python)
        wheel = get_input(a.frida_wheel, cache / FRIDA_WHEEL, FRIDA_WHEEL_SHA256, verify, download_frida)
        mini_racer = get_input(a.mini_racer_wheel, cache / MINI_RACER_WHEEL, MINI_RACER_WHEEL_SHA256, verify,
                               download_mini_racer)
        typescript = get_input(a.typescript_tgz, cache / TYPESCRIPT_TGZ, TYPESCRIPT_TGZ_SHA256, verify,
                               download_typescript)
        atlas = atlas_index(root, cache, a.atlas_pages and Path(os.path.abspath(a.atlas_pages)),
                            a.atlas_index and Path(os.path.abspath(a.atlas_index)))
        build(root, out, python_zip, wheel, mini_racer, typescript, version, atlas)
        files = [p for p in out.rglob('*') if p.is_file()]
        summary = 'payload %s: %d files, %.1f MB' % (out, len(files), sum(p.stat().st_size for p in files) / 1e6)
        if a.zip:
            zip_path = Path(os.path.abspath(a.zip))
            build_id = write_zip(out, zip_path)
            summary += '; zip %s: %.1f MB, build %s' % (zip_path, zip_path.stat().st_size / 1e6, build_id)
    except (PayloadError, OSError, zipfile.BadZipFile, tarfile.TarError) as e:
        print('error: %s' % e, file=sys.stderr)
        return 1
    print(summary)
    return 0


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors='backslashreplace')
    sys.exit(main())
