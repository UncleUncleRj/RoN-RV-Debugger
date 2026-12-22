"""The nations each game folder offers, as its game lists them.

On every start the game writes autostart.ini's [OPTIONS] PLAYER#_TRIBE: every nation it loaded, in tribe
order, then Random (GameInfo::load_from_config, 0x005D4DA0, walks the loaded nations). A mod that adds nations
(RON Revived's Romanians) comes with it. The engine puts autostart.ini back byte for byte after each run, which
would throw that list away, so a run's end keeps it here first, one list per game folder: a stock copy of the
game folder writes the stock list, the live install with a mod writes the mod's, and neither replaces the other.
"""
import json
import os

from common import TMP

STORE = TMP / 'nations.json'           # {game folder, normcased: [nation names in tribe order, without Random]}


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
