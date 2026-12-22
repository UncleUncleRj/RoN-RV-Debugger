"""The nations each game folder offers, as its game lists them.

The game loads its nations from the <TRIBES> list of Data\\rules.xml: each <TRIBE> names a file in tribes\\, whose
<TRIBE name="..."> is the nation's name (Tribes::init). A plugin's Folder serves its own copies of those files
ahead of the install's (the plugin loader's file service), so RON Revived's rules.xml lists a 25th nation and
its tribes\\romania.xml names it Romania. from_files() reads the same files the next start will read, so the list
is right before any game has run.

On every start the game also writes autostart.ini's [OPTIONS] PLAYER#_TRIBE: every nation it loaded, in tribe
order, then Random (GameInfo::load_from_config, 0x005D4DA0, walks the loaded nations). The engine puts
autostart.ini back byte for byte after each run, which would throw that list away, so a run's end keeps it here
first, one list per game folder: a stock copy of the game folder writes the stock list, the live install with a
mod writes the mod's, and neither replaces the other. It answers when the files cannot be read.
"""
import json
import os
import re
from pathlib import Path

from common import TMP

STORE = TMP / 'nations.json'           # {game folder, normcased: [nation names in tribe order, without Random]}
LOADER = 'shfolder.dll'                # the plugin loader: without it no plugin's files are served
XML_MAX = 4 << 20

_TRIBES = re.compile(r'<TRIBES>(.*?)</TRIBES>', re.S | re.I)
_FILE = re.compile(r'<TRIBE>\s*<FILE>\s*([^<]*?)\s*</FILE>', re.I)
_NAME = re.compile(r'<TRIBE\s+name\s*=\s*"([^"]*)"', re.I)
_COMMENT = re.compile(r'<!--.*?-->', re.S)


def _text(path):
    if not path or path.stat().st_size > XML_MAX:
        return None
    return _COMMENT.sub('', path.read_text(encoding='utf-8-sig', errors='replace'))


def from_files(game_dir, plugin_stems=None):
    """The nation names the next start of game_dir loads, in tribe order, from its rules.xml and tribe files as
    the plugin loader serves them (plugin_stems: the plugins switched on; None reads plugins\\load-order.txt);
    None when a file is missing or unreadable, or the list has fewer than two."""
    import flags
    game_dir = Path(game_dir)
    roots = [game_dir]
    if (game_dir / LOADER).is_file():
        stems = flags.load_order(game_dir / 'plugins') if plugin_stems is None else plugin_stems
        roots = flags.plugin_folders(game_dir, stems) + roots
    try:
        rules = _text(flags._find('Data\\rules.xml', roots))
        block = _TRIBES.search(rules or '')
        if not block:
            return None
        names = []
        for f in _FILE.findall(block.group(1)):
            m = _NAME.search(_text(flags._find('tribes\\' + f, roots)) or '')
            if not m or not m.group(1).strip():
                return None
            names.append(m.group(1).strip())
    except OSError:
        return None
    return names if len(names) >= 2 else None


def nations(game_dir):
    """The nations game_dir offers: from its files (from_files), else the list a run of it kept (lookup)."""
    try:
        got = from_files(game_dir)
    except Exception:
        got = None
    return got or lookup(game_dir)


def names_in(ini):
    """The nation names of autostart.ini's bytes, in tribe order, without Random; [] when it has no list."""
    from settings import get_ini
    v = get_ini(ini, 'OPTIONS', 'PLAYER#_TRIBE') if ini else None
    names = [x.strip() for x in v.split(',')] if v else []
    return [n for n in names if n and n.lower() != 'random']


def _key(game_dir):
    return os.path.normcase(os.path.abspath(str(game_dir)))


def _load(store):
    try:
        got = json.loads(store.read_text(encoding='utf-8'))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def record(game_dir, ini, store=None):
    """Keep the list in autostart.ini's bytes for game_dir; the names kept, or None when it has fewer than two."""
    store = store or STORE
    names = names_in(ini)
    if len(names) < 2:
        return None
    lists = _load(store)
    if lists.get(_key(game_dir)) != names:
        lists[_key(game_dir)] = names
        store.parent.mkdir(parents=True, exist_ok=True)
        tmp = store.with_suffix('.part')
        tmp.write_text(json.dumps(lists, indent=1), encoding='utf-8')
        tmp.replace(store)
    return names


def lookup(game_dir, store=None):
    """The list kept for game_dir, or None when no run of that folder has kept one."""
    names = _load(store or STORE).get(_key(game_dir))
    return list(names) if isinstance(names, list) and len(names) >= 2 else None
