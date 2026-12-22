"""Checks a real payload, as build.ps1 -Test does after tools/payload.py has made it.

    python -P -E tests/build/check_payload.py [--payload DIR] [--zip FILE]

Defaults: build\\payload and build\\payload.zip under the repository. It checks:
- the layout: the files the exe's runtime needs are there, and engine\\tests, __pycache__ and *.pyc are not;
- engine\\version.txt equals <Version> in the csproj;
- every file of the repository's notices\\ is in the payload's notices\\, and so are the notices the build takes
  from the packages it ships (BUILT_NOTICES);
- the payload's own python.exe: it is Python PYTHON_VERSION, imports frida FRIDA_VERSION from Lib\\site-packages,
  and compiles every .py file of the engine (nothing is written: the sources are compiled in memory);
- the zip holds exactly the folder's files, with the same bytes, and payload.build is the start of its SHA-256.

Prints one line per check and the problems (at most 20); exit 0 = all good, 1 = problems.
"""
import argparse
import ast
import hashlib
import importlib.util
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def load_payload_script():
    spec = importlib.util.spec_from_file_location('payload_script', REPO / 'tools' / 'payload.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Files the exe's runtime needs, as paths inside the payload.
NEEDED = [
    'python/python.exe',
    'python/python314._pth',
    'python/Lib/site-packages/frida/__init__.py',
    'engine/daemon.py',
    'engine/mcp_server.py',
    'engine/setup_check.py',
    'engine/game.py',
    'engine/hooks/state.js',
    'engine/capture/build/rondbg_cap.dll',
    'engine/vendor/pdb_types.py',
    'engine/vendor/typescript.js',
    'engine/vendor/atlas-index.json',
    'engine/version.txt',
    'ui/index.html',
    'ui/vendor/xterm/xterm.js',
    'agent/manifest.json',
    'agent/CLAUDE.md',
]

# Notices the payload build copies from the packages that ship (tools/payload.py build), beside the repository's own notices folder.
BUILT_NOTICES = ['frida-LICENSE.txt', 'mini-racer.txt', 'typescript.txt', 'typescript-ThirdPartyNoticeText.txt']

# Run by the payload's own python.exe: prints the versions, then one line per engine file that does not compile.
PROBE = r'''
import sys, pathlib
import frida
print(sys.version.split()[0])
print(frida.__version__)
print(pathlib.Path(frida.__file__).parent.parent)
for path in sorted(pathlib.Path(sys.argv[1]).rglob('*.py')):
    try:
        compile(path.read_bytes(), str(path), 'exec', dont_inherit=True)
    except SyntaxError as e:
        print('SYNTAX %s: %s' % (path, e))
'''


def files_of(folder):
    return {p.relative_to(folder).as_posix(): p for p in folder.rglob('*') if p.is_file()}


def agent_parts(payload):
    """The part names the payload's own engine/game.py joins into its Frida script (its AGENT_PARTS tuple), read
    with ast so that nothing of the engine is imported; None when game.py or the tuple is not there."""
    game = payload / 'engine' / 'game.py'
    if not game.is_file():
        return None
    for node in ast.parse(game.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'AGENT_PARTS' for t in node.targets):
            return list(ast.literal_eval(node.value))
    return None


def check_layout(payload, version, problems):
    files = files_of(payload)
    for name in NEEDED:
        if name not in files:
            problems.append('missing: %s' % name)
    hook_parts = agent_parts(payload)
    if hook_parts is None:
        if (payload / 'engine' / 'game.py').is_file():
            problems.append('engine/game.py: no AGENT_PARTS tuple')
    else:
        for name in hook_parts:
            if 'engine/hooks/' + name + '.js' not in files:
                problems.append('missing: engine/hooks/' + name + '.js')
    for name in files:
        parts = name.split('/')
        if name.startswith('engine/tests/') or '__pycache__' in parts or name.endswith('.pyc'):
            problems.append('should not ship: %s' % name)
        if name.startswith('engine/capture/') and name != 'engine/capture/build/rondbg_cap.dll':
            problems.append('should not ship: %s' % name)
    version_file = payload / 'engine' / 'version.txt'
    if version_file.exists() and version_file.read_text(encoding='utf-8') != version:
        problems.append('engine\\version.txt is %r, the csproj says %r' % (version_file.read_text(encoding='utf-8'), version))
    pth = payload / 'python' / 'python314._pth'
    if pth.exists() and 'Lib\\site-packages' not in pth.read_text(encoding='utf-8').splitlines():
        problems.append('python314._pth does not list Lib\\site-packages')
    for name in sorted({n.name for n in (REPO / 'notices').iterdir()} | set(BUILT_NOTICES)):
        if not (payload / 'notices' / name).is_file():
            problems.append('missing notice: notices\\%s' % name)
    print('layout: %d files, %.1f MB' % (len(files), sum(p.stat().st_size for p in files.values()) / 1e6))
    return files


def check_python(payload, script, problems):
    python = payload / 'python' / 'python.exe'
    if not python.exists():
        return
    run = subprocess.run([str(python), '-P', '-E', '-c', PROBE, str(payload / 'engine')],
                         capture_output=True, text=True, timeout=300)
    lines = run.stdout.splitlines()
    if run.returncode != 0 or len(lines) < 3:
        problems.append('the payload\'s python failed (%d): %s' % (run.returncode, run.stderr.strip()[-500:]))
        return
    py, frida, site = lines[:3]
    if py != script.PYTHON_VERSION:
        problems.append('payload python is %s, not %s' % (py, script.PYTHON_VERSION))
    if frida != script.FRIDA_VERSION:
        problems.append('payload frida is %s, not %s' % (frida, script.FRIDA_VERSION))
    if Path(site).resolve() != (payload / 'python' / 'Lib' / 'site-packages').resolve():
        problems.append('frida was imported from %s, not the payload' % site)
    problems.extend(line for line in lines[3:])
    print('python: %s, frida %s, engine sources compile: %s' % (py, frida, 'no' if lines[3:] else 'yes'))


def check_zip(payload, files, zip_path, problems):
    if not zip_path.exists():
        problems.append('missing: %s' % zip_path)
        return
    with zipfile.ZipFile(zip_path) as zf:
        infos = {i.filename: i for i in zf.infolist() if not i.is_dir()}
        if set(infos) != set(files):
            extra, gone = sorted(set(infos) - set(files)), sorted(set(files) - set(infos))
            problems.append('zip and folder differ: %d only in the zip %s, %d only in the folder %s'
                            % (len(extra), extra[:3], len(gone), gone[:3]))
        for name in sorted(set(infos) & set(files)):
            if infos[name].file_size != files[name].stat().st_size or zf.read(name) != files[name].read_bytes():
                problems.append('zip entry differs from the folder: %s' % name)
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    build_file = zip_path.with_suffix('.build')
    build = build_file.read_text(encoding='ascii') if build_file.exists() else None
    if build != digest[:12]:
        problems.append('%s is %r, the zip\'s SHA-256 starts %s' % (build_file.name, build, digest[:12]))
    print('zip: %d entries, %.1f MB, build %s' % (len(infos), zip_path.stat().st_size / 1e6, digest[:12]))


def check_atlas(payload, problems, least=800):
    """The bundled Atlas index (the engine's offline fallback) parses and holds the script-function table."""
    path = payload / 'engine' / 'vendor' / 'atlas-index.json'
    if not path.is_file():
        return                      # check_layout names it missing
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as e:
        problems.append('engine\\vendor\\atlas-index.json does not parse: %s' % e)
        return
    fns, sections = len(data.get('functions') or {}), len(data.get('sections') or [])
    if fns <= least or not sections:
        problems.append('engine\\vendor\\atlas-index.json: %d script functions (want more than %d), %d sections' %
                        (fns, least, sections))
    print('atlas index: %d sections, %d script functions' % (sections, fns))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--payload', default=str(REPO / 'build' / 'payload'))
    ap.add_argument('--zip', default=str(REPO / 'build' / 'payload.zip'))
    args = ap.parse_args(argv)
    payload, zip_path = Path(args.payload), Path(args.zip)
    if not payload.is_dir():
        print('error: no payload folder at %s (tools/payload.py makes it)' % payload, file=sys.stderr)
        return 1
    script = load_payload_script()
    problems = []
    files = check_layout(payload, script.read_version(REPO), problems)
    check_python(payload, script, problems)
    check_atlas(payload, problems)
    check_zip(payload, files, zip_path, problems)
    for line in problems[:20]:
        print('PROBLEM ' + line)
    if len(problems) > 20:
        print('... and %d more' % (len(problems) - 20))
    print('payload check: %s' % ('ok' if not problems else '%d problems' % len(problems)))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
