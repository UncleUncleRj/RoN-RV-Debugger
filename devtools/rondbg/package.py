"""Make the tester package: one zip that runs on a PC with only the game installed.

    python -P -E devtools/rondbg/package.py [--out <dir>] [--python-zip <embeddable zip>]

dist/rondbg-<version>.zip holds:
  python/                Python's official Windows embeddable build (same version as this one) + Frida
  rondbg/                the tool, its viewer page, the built capture DLL, vendor/ (pdb_types.py, the
                         Engine Atlas index)
  rondbg.cmd             the command line (rondbg.cmd start, rondbg.cmd view, ...)
  rondbg-mcp.cmd         the MCP server, for an AI agent
  README.txt             for testers (from package/README.txt)
  ronplay.md             the agent's play tips (read before playing, added to while playing)
  ronkeys.md             every hotkey, grouped by what must be selected (from make_ronkeys.py)
  licenses/              Python's and Frida's licenses
The embeddable Python is downloaded once from python.org into %LOCALAPPDATA%\\rondbg\\cache.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import LOCAL_DIR, VERSION  # noqa: E402

TOOL_FILES = ['actions.py', 'agent.js', 'atlas.py', 'battle.py', 'common.py', 'ctw.py', 'daemon.py', 'framebuf.py', 'game.py', 'mcp_server.py',
              'mcp_tools.py', 'paths.py', 'pdbtypes.py', 'play.py', 'rondbg.py', 'rules.py', 'settings.py',
              'symbols.py', 'talk.py', 'units.py', 'viewer.py', 'windows.py', 'vinput.py', 'winproc.py']
VIEWER_FILES = ['index.html', 'view.js', 'view.css']


def embeddable_zip(given=None):
    if given:
        return Path(given)
    v = '%d.%d.%d' % sys.version_info[:3]
    name = 'python-%s-embed-amd64.zip' % v
    cache = LOCAL_DIR / 'cache' / name
    if not cache.exists():
        url = 'https://www.python.org/ftp/python/%s/%s' % (v, name)
        print('downloading', url)
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix('.part')
        req = urllib.request.Request(url, headers={'User-Agent': 'rondbg-package'})
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, 'wb') as f:
            shutil.copyfileobj(r, f)
        tmp.replace(cache)
    return cache


def copytree(src, dst):
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))


def build(out, python_zip=None):
    import frida
    from atlas import atlas_pages_dir, build_index
    from common import pdb_types_script
    dll = HERE / 'capture' / 'build' / 'rondbg_cap.dll'
    if not dll.exists():
        raise SystemExit('build the capture DLL first: pwsh -File devtools/rondbg/capture/build.ps1')
    pages = atlas_pages_dir()
    if not pages:
        raise SystemExit('no RoN-Engine-Atlas checkout found: the package needs it for its Atlas index')
    name = 'rondbg-%s' % VERSION
    stage = Path(out) / name
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    # Python + Frida
    py = stage / 'python'
    with zipfile.ZipFile(embeddable_zip(python_zip)) as z:
        z.extractall(py)
    pth = next(py.glob('python3*._pth'))
    lines = pth.read_text(encoding='utf-8').splitlines()
    if 'Lib\\site-packages' not in lines:
        lines.insert(1, 'Lib\\site-packages')
    pth.write_text('\r\n'.join(lines) + '\r\n', encoding='utf-8')
    site = py / 'Lib' / 'site-packages'
    site.mkdir(parents=True)
    copytree(Path(frida.__file__).parent, site / 'frida')
    lic = stage / 'licenses'
    lic.mkdir()
    shutil.copy2(py / 'LICENSE.txt', lic / 'python-LICENSE.txt')
    for dist in Path(frida.__file__).parent.parent.glob('frida-%s.dist-info' % frida.__version__):
        copytree(dist, site / dist.name)
        for f in dist.rglob('*'):
            if f.is_file() and ('LICEN' in f.name.upper() or 'COPYING' in f.name.upper()):
                shutil.copy2(f, lic / ('frida-' + f.name))

    # the tool
    tool = stage / 'rondbg'
    tool.mkdir()
    for f in TOOL_FILES:
        shutil.copy2(HERE / f, tool / f)
    (tool / 'viewer').mkdir()
    for f in VIEWER_FILES:
        shutil.copy2(HERE / 'viewer' / f, tool / 'viewer' / f)
    (tool / 'capture' / 'build').mkdir(parents=True)
    shutil.copy2(dll, tool / 'capture' / 'build' / dll.name)
    vendor = tool / 'vendor'
    vendor.mkdir()
    shutil.copy2(pdb_types_script(), vendor / 'pdb_types.py')
    (vendor / 'atlas-index.json').write_text(json.dumps(build_index(pages)), encoding='utf-8')

    # launchers and the guide
    (stage / 'rondbg.cmd').write_bytes(b'@echo off\r\n"%~dp0python\\python.exe" -P -E "%~dp0rondbg\\rondbg.py" %*\r\n')
    (stage / 'rondbg-mcp.cmd').write_bytes(b'@echo off\r\n"%~dp0python\\python.exe" -P -E "%~dp0rondbg\\mcp_server.py"\r\n')
    shutil.copy2(HERE / 'package' / 'README.txt', stage / 'README.txt')
    shutil.copy2(HERE / 'ronplay.md', stage / 'ronplay.md')
    shutil.copy2(HERE / 'ronkeys.md', stage / 'ronkeys.md')

    zpath = Path(out) / (name + '.zip')
    if zpath.exists():
        zpath.unlink()
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(stage.rglob('*')):
            if f.is_file():
                z.write(f, Path(name) / f.relative_to(stage))
    digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
    n = sum(1 for f in stage.rglob('*') if f.is_file())
    print('package %s: %d files, %.1f MB, sha256 %s' % (zpath, n, zpath.stat().st_size / 1e6, digest))
    return zpath, stage


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--out', default=str(HERE / 'dist'))
    ap.add_argument('--python-zip', help='a local python-<version>-embed-amd64.zip instead of downloading it')
    a = ap.parse_args(argv)
    build(a.out, a.python_zip)


if __name__ == '__main__':
    main()
