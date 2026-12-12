"""Which game the person is watching: Vanilla Rise of Nations, RoN: Revived, or a Modded Game.

The answer comes from the DLLs the game process has loaded (rpc modpaths), not from the files on disk: a
plugin the loader skipped (safe start, a winmm.dll in the game folder, a failed load) does not count. A plugin
is a DLL straight in <game>\\plugins\\; its name, version, author and description come from the .ini of the
same name ([Plugin] section, the plugin loader's format). The older RON Revived build is a winmm.dll proxy in
the game folder with ron_camera.ini beside it (gamefind.revived_winmm).

Labels: no plugin -> "Vanilla Rise of Nations"; RON Revived alone -> "RoN: Revived"; anything else (two or more
plugins, or one that is not RON Revived) -> "Modded Game", whose list the window shows on a click.
"""
import os
from pathlib import Path

import gamefind

VANILLA, REVIVED, MODDED = 'vanilla', 'revived', 'modded'
LABELS = {VANILLA: 'Vanilla Rise of Nations', REVIVED: 'RoN: Revived', MODDED: 'Modded Game'}
TEXT_MAX = 300                       # an .ini value longer than this is cut (the window shows it as it is)


def _norm(p):
    """A path in one form for comparing (case and separators as Windows compares them)."""
    return os.path.normcase(os.path.normpath(str(p)))


def _clip(v):
    """An .ini value stripped and cut to TEXT_MAX characters; None for none or an empty one."""
    if v is None:
        return None
    v = str(v).strip()
    return v[:TEXT_MAX] if v else None


def plugin_meta(plugins_dir, stem):
    """<plugins>\\<stem>.ini -> {'name', 'version', 'author', 'description'} (None for what it lacks)."""
    ini = gamefind._ini(Path(plugins_dir) / (stem + '.ini')) or {}

    def key(k):                     # a key of the [Plugin] section, else of the file's top
        return ini.get(('plugin', k), ini.get(('', k)))
    return {'name': _clip(key('name')) or stem, 'version': _clip(key('version')),
            'author': _clip(key('author')), 'description': _clip(key('description'))}


def describe(game_dir, paths):
    """game_dir: the game folder; paths: the full paths of the modules loaded in the game process.
    -> {'kind', 'label', 'loader', 'plugins': [{'file', 'name', 'version', 'author', 'description'}]}."""
    game = Path(game_dir)
    plugins_dir = game / 'plugins'
    pdir, gdir = _norm(plugins_dir), _norm(game)
    loaded = {_norm(p): str(p) for p in paths or () if p}
    plugins, loader = [], None
    for key, path in sorted(loaded.items()):
        folder, name = os.path.split(key)
        if not name.endswith('.dll'):
            continue
        if folder == pdir:
            stem = Path(path).stem
            meta = plugin_meta(plugins_dir, stem)
            plugins.append(dict(file=Path(path).name, **meta))
        elif folder == gdir and name == gamefind.LOADER_DLL:
            loader = {'file': Path(path).name, 'version': _version(path)}
        elif folder == gdir and name == gamefind.WINMM_DLL and gamefind.revived_winmm(game) is not None:
            plugins.append({'file': Path(path).name, 'name': gamefind.REVIVED, 'version': _version(path),
                            'author': None, 'description': 'The older RON Revived build (winmm.dll in the game folder)'})
    if not plugins:
        kind = VANILLA
    elif len(plugins) == 1 and plugins[0]['name'].lower() == gamefind.REVIVED.lower():
        kind = REVIVED
    else:
        kind = MODDED
    return {'kind': kind, 'label': LABELS[kind], 'loader': loader, 'plugins': plugins}


def _version(path):
    """The DLL's file version, or None when it has none or cannot be read."""
    try:
        return gamefind.file_version(path)
    except OSError:
        return None
