"""installed.txt: the plugins and mods installed and loaded, the game exe, the versions and Steam
(docs/debug-sessions.md, the incident folder). Written once into the session folder at its start and again into
each incident (Daemon.installed_text).

Sources, all read only:
- Plugins: each DLL straight in <game>\\plugins\\ with its .ini (mods.plugin_meta), its place in load-order.txt
  (the loader's file: top loads first, a leading '-' turns a plugin off), loaded or not (the game process's
  modules, mods.describe) and why not (the loader's log, <game>\\plugins\\loader.log).
- The game's own mod list: ModManager (TheModManager, 0x00ED6760; Atlas mods.html), read by rpc modlist with
  the offsets modlist_layout takes from rise.pdb. ModManager::buildModPackages lists mods only with Steam's user
  interface up and a Steam user logged on (Atlas mods.html#finding-mods): with Steam off or signed out the list is
  empty, and the text says why.
- <game>\\mods\\mod-status.txt (ModManager::writeModStatus): UTF-16 with a byte-order mark, a header line, then
  one row per known mod: id, the quoted name, priority, enabled (Yes/No), local (Yes/No), the two halves of the
  Workshop time stamp (ModManager::readModStatus stores the first in the FILETIME's high word, ModPackage +0x164,
  the second in its low word, +0x160), the author and the Workshop id.
- Steam's Workshop items: <steam library>\\steamapps\\workshop\\content\\287450\\<item>\\. The game's own
  _publishinfo.txt in an item (PublishWorkshopWin::writePublishInfo) holds Visibility= and Description= lines,
  no title: an item is named by the mod-status.txt row or the loaded mod with its Workshop id.
"""
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import gamefind
import mods

APP_ID = 287450
MOD_MANAGER = '?TheModManager@@3VModManager@@A'     # rise_z.map: the global ModManager (0x00ED6760)
NO_STEAM = 'No mods were loaded: the game lists mods only with Steam signed in.'
NOT_RUNNING = 'the game was not running'
LOG_MAX = 512 * 1024                    # the loader's log: only its last part is read
_LIST = 'std::list<ModPackage *,std::allocator<ModPackage *> >'
_PAIR = ('std::_Compressed_pair<std::_Wrap_alloc<std::allocator<std::_List_node<ModPackage *,void *> > >,'
         'std::_List_val<std::_List_simple_types<ModPackage *> >,1>')
_VAL = 'std::_List_val<std::_List_simple_types<ModPackage *> >'
_NODE = 'std::_List_node<ModPackage *,void *>'
_ROW = re.compile(r'^\s*(-?\d+)\s+"([^"]*)"\s+(.*)$')
_LOADER = re.compile(r'\[loader\] RoN Plugin Loader (\S+)')
_FAILED = re.compile(r'\[loader\] plugin (.+?) failed: (.+)$')
# the loader's lines that load no plugin at all (the plugin loader's loader.c)
_NONE = re.compile(r'\[loader\] ((?:the last start did not reach the menu|unknown game build|old RON Revived '
                   r'winmm\.dll found)[^\r\n]*)$')


def modlist_layout(types):
    """What readModList (hooks/mod-list.js) needs, every offset named in rise.pdb: ModManager::m_mods (an MSVC
    std::list: _Myhead, the sentinel node, and _Mysize), the node's _Next and _Myval, and ModPackage's m_modTitle,
    m_modInstallDirectory, m_workshopID, m_storagePoint, m_priority and m_enabled; SkyString's m_Data and
    m_Length; StoragePoint::Location MYMODS (a local mod, mods\\<folder>)."""
    offset = lambda c, n: types.member(c, n).offset     # noqa: E731
    val = offset(_LIST, '_Mypair') + offset(_PAIR, '_Myval2')
    local = {n: v for v, n in types.enum_values('StoragePoint::Location').items()}.get('MYMODS')
    if local is None:
        raise KeyError('StoragePoint::Location has no MYMODS')
    return {'mods': offset('ModManager', 'm_mods') + val, 'head': offset(_VAL, '_Myhead'),
            'size': offset(_VAL, '_Mysize'), 'next': offset(_NODE, '_Next'), 'val': offset(_NODE, '_Myval'),
            'title': offset('ModPackage', 'm_modTitle'), 'dir': offset('ModPackage', 'm_modInstallDirectory'),
            'workshop': offset('ModPackage', 'm_workshopID'), 'storage': offset('ModPackage', 'm_storagePoint'),
            'priority': offset('ModPackage', 'm_priority'), 'enabled': offset('ModPackage', 'm_enabled'),
            'strData': offset('SkyString', 'm_Data'), 'strLen': offset('SkyString', 'm_Length'), 'localPoint': local}


def _text_file(path):
    """A text file the game wrote: UTF-16 with its byte-order mark, else UTF-8."""
    data = Path(path).read_bytes()
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return data.decode('utf-16', errors='replace')
    return data.decode('utf-8-sig', errors='replace')


def _yes(v):
    """'Yes' -> True, 'No' -> False, anything else None."""
    v = v.strip().lower()
    return True if v == 'yes' else False if v == 'no' else None


def _int(v):
    """int(v), or None when v is not a number."""
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def read_mod_status(path):
    """<game>\\mods\\mod-status.txt -> [{'id', 'name', 'priority', 'enabled', 'local', 'stamp_high', 'stamp_low',
    'author', 'workshop_id'}] in file order; [] when there is none. A row that does not parse is left out."""
    try:
        text = _text_file(path)
    except OSError:
        return []
    out = []
    for line in text.splitlines()[1:]:              # the first line is the header (readModStatus skips it too)
        m = _ROW.match(line)
        if not m:
            continue
        rest = m.group(3).split()
        if len(rest) < 7:
            continue
        out.append({'id': int(m.group(1)), 'name': m.group(2), 'priority': _int(rest[0]), 'enabled': _yes(rest[1]),
                    'local': _yes(rest[2]), 'stamp_high': _int(rest[3]), 'stamp_low': _int(rest[4]),
                    'author': _int(rest[5]), 'workshop_id': _int(rest[6])})
    return out


def workshop_items(steam_library, app=APP_ID):
    """The Workshop items Steam keeps for the game in one Steam library -> [{'id', 'folder', 'title',
    'description'}] by id. title: a Title= line of the item's _publishinfo.txt (the game writes none, so mostly
    None); description: its Description= line, shortened."""
    root = Path(steam_library) / 'steamapps' / 'workshop' / 'content' / str(app)
    try:
        folders = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: (len(p.name), p.name))
    except OSError:
        return []
    out = []
    for f in folders:
        info = {}
        try:
            for line in _text_file(f / '_publishinfo.txt').splitlines():
                k, sep, v = line.partition('=')
                if sep:
                    info.setdefault(k.strip().lower(), v.strip())
        except OSError:
            pass
        out.append({'id': f.name, 'folder': str(f), 'title': mods._clip(info.get('title')),
                    'description': (mods._clip(info.get('description')) or '')[:120] or None})
    return out


def _load_order(plugins_dir):
    """load-order.txt -> {stem (lower case): (place from 1, on)}."""
    try:
        text = (Path(plugins_dir) / 'load-order.txt').read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return {}
    order = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        on = not s.startswith('-')
        name = s.lstrip('-').strip()
        if name and name.lower() not in order:
            order[name.lower()] = (len(order) + 1, on)
    return order


def _last_start(log_text):
    """The loader's log from its last start line on."""
    text = log_text or ''
    i = text.rfind('RoN Plugin Loader ')
    return text[text.rfind('\n', 0, i) + 1:] if i >= 0 else text


def read_loader_log(game_dir):
    """<game>\\plugins\\loader.log (its last LOG_MAX bytes), or None."""
    p = Path(game_dir) / 'plugins' / 'loader.log'
    try:
        with open(p, 'rb') as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - LOG_MAX))
            return f.read().decode('utf-8', errors='replace')
    except OSError:
        return None


def plugins(game_dir, paths, log_text=None):
    """Every plugin DLL in <game>\\plugins\\ and every plugin the game loaded (mods.describe; the older winmm.dll
    build too) -> [{'file', 'name', 'version', 'author', 'order', 'loaded', 'why'}] in load order (unlisted ones
    last). paths: the game process's module paths, None when no game runs (loaded is then None). why: the reason
    a plugin did not load, when known (load-order.txt, a missing .ini, the loader's log)."""
    game = Path(game_dir)
    plugins_dir = game / 'plugins'
    order = _load_order(plugins_dir)
    loaded = None
    extra = []                          # loaded plugins whose DLL is not in the plugins folder (the winmm.dll build)
    if paths is not None:
        described = mods.describe(game, paths)
        loaded = {p['file'].lower() for p in described['plugins']}
        try:
            on_disk = {p.name.lower() for p in plugins_dir.glob('*.dll')}
        except OSError:
            on_disk = set()
        extra = [p for p in described['plugins'] if p['file'].lower() not in on_disk]
    log = _last_start(log_text)
    failed = {m.group(1).strip().lower(): m.group(2).strip() for m in map(_FAILED.search, log.splitlines()) if m}
    none = next((m.group(1).strip() for m in map(_NONE.search, log.splitlines()) if m), None)
    out = []
    try:
        dlls = sorted(p for p in plugins_dir.iterdir() if p.is_file() and p.suffix.lower() == '.dll')
    except OSError:
        dlls = []
    for dll in dlls:
        stem = dll.stem
        has_ini = (plugins_dir / (stem + '.ini')).is_file()
        meta = mods.plugin_meta(plugins_dir, stem)
        place, on = order.get(stem.lower(), (None, True))
        is_loaded = None if loaded is None else dll.name.lower() in loaded
        why = None
        if not is_loaded:
            if not has_ini:
                why = 'no %s.ini: not a plugin' % stem
            elif not on:
                why = 'turned off in load-order.txt'
            elif meta['name'].lower() in failed or stem.lower() in failed:
                why = failed.get(meta['name'].lower()) or failed.get(stem.lower())
            elif none:
                why = none
        out.append({'file': dll.name, 'name': meta['name'], 'version': meta['version'], 'author': meta['author'],
                    'order': place if has_ini else None, 'loaded': is_loaded, 'why': why})
    for p in extra:
        out.append({'file': p['file'], 'name': p['name'], 'version': p['version'], 'author': p['author'],
                    'order': None, 'loaded': True, 'why': None})
    big = 1 << 30                       # unlisted plugins sort last
    return sorted(out, key=lambda p: (p['order'] if p['order'] is not None else big,))


def versions(game_dir, debugger, log_text=None):
    """{'debugger', 'loader' (the loader log's 'RoN Plugin Loader x.y.z' line of the last start),
    'revived' (RON Revived's .ini Version)}; None for what is not there."""
    last = None                         # the last start's version line
    for last in _LOADER.finditer(log_text or ''):
        pass
    revived = None
    ini = Path(game_dir) / 'plugins' / (gamefind.REVIVED + '.ini')
    if ini.is_file():
        revived = mods.plugin_meta(ini.parent, ini.stem)['version']
    return {'debugger': debugger, 'loader': last.group(1) if last else None, 'revived': revived}


def _stamp(high, low):
    """The Workshop time stamp (a FILETIME's two halves) as a UTC date, or None."""
    if not high and not low:
        return None
    try:
        t = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=((high << 32) | low) // 10)
    except (OverflowError, TypeError, ValueError):
        return None
    return t.strftime('%Y-%m-%d %H:%M UTC')


def _onoff(v):
    """A mod's enabled flag in words ('enabled ?' when not known)."""
    return 'enabled' if v else 'disabled' if v is not None else 'enabled ?'


def text(*, plugins, game_mods, mod_status, workshop, exe, versions, steam, mods_why=None):
    """installed.txt's text (CRLF is the writer's). game_mods: rpc modlist's rows, None when not read
    (mods_why says why; default: the game was not running). steam: {'on', 'signed_in'} (signed_in None: not
    known yet)."""
    steam = steam or {}
    no_steam = steam.get('on') is False or (steam.get('on') and steam.get('signed_in') is False)
    ws_ids = {str(w['id']) for w in workshop or ()}
    names = {}
    for r in mod_status or ():
        if r.get('workshop_id'):
            names.setdefault(str(r['workshop_id']), r['name'])
    for r in game_mods or ():
        if not r.get('local') and str(r.get('workshopId') or '0') != '0':
            names.setdefault(str(r['workshopId']), r.get('name'))
    L = ['Plugins']
    if not plugins:
        L.append('  none (no plugin in the plugins folder)')
    for p in plugins or ():
        head = '%s (%s)' % (p['name'], p['file'])
        if p.get('version'):
            head += ' ' + p['version']
        if p.get('author'):
            head += ' by ' + p['author']
        state = {True: 'loaded', False: 'not loaded', None: 'not known whether loaded (no game running)'}[p.get('loaded')]
        if p.get('why'):
            state += ' (%s)' % p['why']
        L.append('  %s %s: %s' % ('%d.' % p['order'] if p.get('order') else '-', head, state))
    L.append('Game mods (loaded)')
    if no_steam:
        L.append('  ' + NO_STEAM)
    if game_mods is None:
        if not no_steam:
            L.append('  not read (%s)' % (mods_why or NOT_RUNNING))
    elif not game_mods:
        if not no_steam:
            L.append('  none')
    else:
        for r in game_mods:
            if r.get('local'):
                where = 'local (mods\\%s)' % r.get('path') if r.get('path') else 'local'
            else:
                where = 'Workshop %s' % r.get('workshopId')
                if str(r.get('workshopId')) not in ws_ids:
                    where += ' (its folder is not in the Workshop folder)'
            L.append('  %s. %s: %s, %s, priority %s' % (r.get('priority'), r.get('name'), where,
                                                        _onoff(r.get('enabled')), r.get('priority')))
    L.append('Mods known to the game (mod-status.txt)')
    if not mod_status:
        L.append('  none (no mod-status.txt, or it lists no mod)')
    for r in mod_status or ():
        where = 'local' if r.get('local') else 'Workshop %s' % r.get('workshop_id')
        line = '  %s: %s, %s, priority %s' % (r['name'], where, _onoff(r.get('enabled')), r.get('priority'))
        when = None if r.get('local') else _stamp(r.get('stamp_high') or 0, r.get('stamp_low') or 0)
        if when:
            line += ', Workshop time %s' % when
        L.append(line)
    L.append('Workshop items on disk')
    if not workshop:
        L.append('  none')
    for w in workshop or ():
        title = w.get('title') or names.get(str(w['id'])) or '(not in mod-status.txt)'
        L.append('  %s: %s, %s' % (w['id'], title, w['folder']))
    L.append('Game')
    exe = exe or {}
    L.append('  exe: %s%s' % (exe.get('variant') or 'not known',
                              ', sha256 %s' % exe['sha256'] if exe.get('sha256') else ''))
    if exe.get('folder'):
        L.append('  folder: %s' % exe['folder'])
    L.append('Versions')
    v = versions or {}
    L.append('  debugger %s' % (v.get('debugger') or 'not known'))
    L.append('  plugin loader %s' % (v.get('loader') or 'not known (no loader.log)'))
    L.append('  RON Revived %s' % (v.get('revived') or 'not installed'))
    L.append('Steam')
    if steam.get('on') is None:
        L.append('  not known (no game was started)')
    elif not steam.get('on'):
        L.append('  off (the start kept Steam out)')
    else:
        L.append('  on, ' + {True: 'signed in', False: 'not signed in (or not running)',
                             None: 'sign-in not known yet'}[steam.get('signed_in')])
    return '\n'.join(L) + '\n'
