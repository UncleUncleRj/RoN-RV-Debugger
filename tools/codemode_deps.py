r"""Fetch what Code Mode needs on a developer's checkout: mini-racer and the TypeScript compiler.

    python -P -E tools/codemode_deps.py [--cache DIR] [--mini-racer-wheel FILE] [--typescript-tgz FILE]

Puts mini-racer into devtools\rondbg\vendor\site and the compiler at devtools\rondbg\vendor\typescript.js
(its licence beside it as typescript-LICENSE.txt); the folder is git-ignored. The pins, the downloads and the
checks are tools\payload.py's. A file already in place with the pinned content is left alone.
Exit 0 with one summary line, or 1 with one error: line.
"""
import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / 'devtools' / 'rondbg' / 'vendor'


def load_payload():
    spec = importlib.util.spec_from_file_location('payload', ROOT / 'tools' / 'payload.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_mini_racer(payload, wheel, vendor):
    """pip install --no-deps --target vendor\\site, unless the pinned wheel is already installed."""
    site = vendor / 'site'
    stamp = site / 'py_mini_racer' / '.wheel-sha256'
    if stamp.is_file() and stamp.read_text().strip() == payload.MINI_RACER_WHEEL_SHA256:
        return False
    if site.exists():
        shutil.rmtree(site)
    p = subprocess.run([sys.executable, '-P', '-E', '-m', 'pip', 'install', '--no-deps', '--no-index',
                        '--disable-pip-version-check', '--target', str(site), str(wheel)],
                       capture_output=True, text=True, errors='replace')
    if p.returncode != 0:
        last = (p.stderr.strip() or p.stdout.strip() or 'no output').splitlines()[-1]
        raise payload.PayloadError('pip install of %s failed (exit %d): %s' % (wheel.name, p.returncode, last))
    stamp.write_text(payload.MINI_RACER_WHEEL_SHA256)
    return True


def install_typescript(payload, tgz, vendor):
    """Extract typescript.js and its licence into vendor, unless the pinned tarball's compiler is already there."""
    stamp = vendor / 'typescript.sha256'
    target = vendor / 'typescript.js'
    if target.is_file() and stamp.is_file() and stamp.read_text().strip() == payload.TYPESCRIPT_TGZ_SHA256:
        return False
    with tempfile.TemporaryDirectory(prefix='typescript-') as unpacked:
        payload.extract_typescript(tgz, Path(unpacked))
        vendor.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(unpacked) / 'LICENSE.txt', vendor / 'typescript-LICENSE.txt')
        shutil.copyfile(Path(unpacked) / 'typescript.js', target)
    stamp.write_text(payload.TYPESCRIPT_TGZ_SHA256)
    return True


def main(argv=None):
    payload = load_payload()
    ap = argparse.ArgumentParser(prog='codemode_deps.py', description=__doc__.splitlines()[0])
    ap.add_argument('--cache', help='where downloads are kept (default: <root>\\.cache)')
    ap.add_argument('--mini-racer-wheel', help='this mini-racer wheel instead of the download')
    ap.add_argument('--typescript-tgz', help='this TypeScript tarball instead of the download')
    a = ap.parse_args(argv)
    cache = Path(os.path.abspath(a.cache)) if a.cache else ROOT / '.cache'
    try:
        wheel = payload.get_input(a.mini_racer_wheel, cache / payload.MINI_RACER_WHEEL,
                                  payload.MINI_RACER_WHEEL_SHA256, True, payload.download_mini_racer)
        tgz = payload.get_input(a.typescript_tgz, cache / payload.TYPESCRIPT_TGZ,
                                payload.TYPESCRIPT_TGZ_SHA256, True, payload.download_typescript)
        changed = [name for name, did in (('mini-racer', install_mini_racer(payload, wheel, VENDOR)),
                                          ('typescript.js', install_typescript(payload, tgz, VENDOR))) if did]
    except (payload.PayloadError, OSError) as e:
        print('error: %s' % e, file=sys.stderr)
        return 1
    print('Code Mode dependencies in %s: %s' % (VENDOR, ('installed ' + ', '.join(changed)) if changed else 'up to date'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
