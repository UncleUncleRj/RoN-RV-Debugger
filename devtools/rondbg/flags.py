"""Nation flags for the Players strip: the flag art a mod declares for the game's setup screen.

RON Revived draws a round flag beside each nation in the game setup (its flags.c): IFACETEX cells named
flag_<tribe index> in Data\\setupwin.xml, on the atlas its IFACETEXLOAD names (art\\revived\\nation_flags.tga, 64 x 64
cells). The window shows the same art, from the files the game itself reads: the setupwin.xml that wins (the
lowest plugin in the load order whose Folder has it, as the plugin loader's file service serves it, else the game
folder's), and its atlas, found the same way. A nation's flag is the cell named for its tribe index (flag_24 is
Romania), else the one named for the nation (flag_italy), so a nation a mod adds brings its own flag in the cell
it declares. Without such cells (the stock game) there are no flags and the cards show none.
"""
import base64
import os
import re
import struct
import zlib
from pathlib import Path

import gamefind

SETUPWIN = 'Data\\setupwin.xml'
CELL_MAX = 256                      # a cell wider or taller than this is not a flag
ATLAS_MAX = 32 << 20                # an atlas file larger than this is not read
XML_MAX = 4 << 20

_LOAD = re.compile(r'<IFACETEXLOAD\b([^>]*)>', re.I)
_TEX = re.compile(r'<IFACETEX\b([^>]*)>', re.I)
_ATTR = re.compile(r'([A-Za-z_]+)\s*=\s*"([^"]*)"')
_FLAG = re.compile(r'flag_([A-Za-z0-9_]+)$', re.I)


def norm_name(s):
    """'Romanians' -> 'romanians': a nation or cell name as the lookup compares it (letters and digits only)."""
    return re.sub(r'[^a-z0-9]', '', str(s or '').lower())


def load_order(plugins_dir):
    """The plugin names of plugins\\load-order.txt, top (loads first) to bottom (wins); off ones (-name) left out."""
    try:
        text = (Path(plugins_dir) / 'load-order.txt').read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith(('#', ';', '-')):
            out.append(s)
    return out


def plugin_folders(game_dir, stems):
    """The Folders (under plugins\\) of the loaded plugins named by their DLL stems, lowest in the load order (the
    one whose files win) first. Plugins missing from load-order.txt count as loaded after it, by name."""
    plugins_dir = Path(game_dir) / 'plugins'
    order = [s.lower() for s in load_order(plugins_dir)]
    rank = {s: i for i, s in enumerate(order)}
    ranked = sorted(stems, key=lambda s: (rank.get(s.lower(), len(order)), s.lower()))
    out = []
    for stem in reversed(ranked):
        ini = gamefind._ini(plugins_dir / (stem + '.ini')) or {}
        folder = ini.get(('plugin', 'folder'), ini.get(('', 'folder')))
        if folder and '..' not in folder.replace('\\', '/').split('/'):
            out.append(plugins_dir / folder)
    return out


def _find(rel, roots):
    """The first roots/rel that is a file, or None; an empty or absolute rel, or one with a '..' step, is not looked
    for."""
    rel = rel.replace('/', '\\')
    while rel.startswith('.\\'):
        rel = rel[2:]
    if not rel or '..' in rel.split('\\') or os.path.isabs(rel):
        return None
    for root in roots:
        p = Path(root) / rel
        if p.is_file():
            return p
    return None


def declared(text):
    """setupwin.xml text -> ({texture id: file}, [(key, texture id, left, top, width, height)]) for every IFACETEX
    named flag_<key>; key is the tribe index as an int when it is a number, else the cell's name."""
    loads = {}
    for m in _LOAD.finditer(text):
        a = {k.lower(): v for k, v in _ATTR.findall(m.group(1))}
        if a.get('id') and a.get('file'):
            loads.setdefault(a['id'], a['file'])
    cells = []
    for m in _TEX.finditer(text):
        a = {k.lower(): v for k, v in _ATTR.findall(m.group(1))}
        f = _FLAG.match(a.get('name', ''))
        if not f or not a.get('texture'):
            continue
        try:
            box = tuple(int(a[k]) for k in ('left', 'top', 'width', 'height'))
        except (KeyError, ValueError):
            continue
        if box[0] < 0 or box[1] < 0 or not 0 < box[2] <= CELL_MAX or not 0 < box[3] <= CELL_MAX:
            continue
        key = f.group(1)
        cells.append((int(key) if key.isdigit() else key, a['texture']) + box)
    return loads, cells


def read_tga(path):
    """A true-colour .tga (type 2, or 10 run-length) of 24 or 32 bits -> (width, height, RGBA bytes, top row
    first). Raises ValueError for anything else."""
    data = Path(path).read_bytes()
    if len(data) < 18:
        raise ValueError('not a tga file')
    id_length, colour_map, kind = data[0], data[1], data[2]
    w, h, bpp, desc = struct.unpack_from('<HHBB', data, 12)
    if colour_map or kind not in (2, 10) or bpp not in (24, 32) or not w or not h:
        raise ValueError('a tga of type %d, %d bits: only true colour of 24 or 32 bits is read' % (kind, bpp))
    px, n = bpp // 8, w * h
    pos = 18 + id_length
    if kind == 2:
        raw = data[pos:pos + n * px]
        if len(raw) < n * px:
            raise ValueError('the tga is cut short')
    else:
        out, have = bytearray(), 0
        while have < n:
            if pos >= len(data):
                raise ValueError('the tga is cut short')
            head = data[pos]
            pos += 1
            count = (head & 0x7F) + 1
            if head & 0x80:
                out += data[pos:pos + px] * count
                pos += px
            else:
                out += data[pos:pos + px * count]
                pos += px * count
            have += count
        raw = bytes(out[:n * px])
    rgba = bytearray(n * 4)
    rgba[0::4], rgba[1::4], rgba[2::4] = raw[2::px], raw[1::px], raw[0::px]
    rgba[3::4] = raw[3::px] if px == 4 else b'\xff' * n
    if not desc & 0x20:                 # bottom row first: turn it over
        stride = w * 4
        rgba = b''.join(rgba[y * stride:(y + 1) * stride] for y in range(h - 1, -1, -1))
    return w, h, bytes(rgba)


def png(w, h, rgba):
    """RGBA bytes (top row first) -> a PNG file."""
    def chunk(tag, body):
        return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', zlib.crc32(tag + body) & 0xFFFFFFFF)
    stride = w * 4
    rows = b''.join(b'\x00' + rgba[y * stride:(y + 1) * stride] for y in range(h))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows, 9)) + chunk(b'IEND', b''))


def crop(atlas, box):
    """The RGBA bytes of box (left, top, width, height) in atlas (width, height, RGBA), or None when it reaches
    past the atlas."""
    w, h, rgba = atlas
    left, top, cw, ch = box
    if left + cw > w or top + ch > h:
        return None
    return b''.join(rgba[((top + y) * w + left) * 4:((top + y) * w + left + cw) * 4] for y in range(ch))


def load(game_dir, plugin_stems=()):
    """{'tribes': {tribe index: data URL}, 'names': {normalised name: data URL}, 'source': the setupwin.xml read
    (None: no flags)} for a game folder and the stems of the plugin DLLs the game loaded."""
    roots = plugin_folders(game_dir, plugin_stems) + [Path(game_dir)]
    out = {'tribes': {}, 'names': {}, 'source': None}
    xml = _find(SETUPWIN, roots)
    if not xml or xml.stat().st_size > XML_MAX:
        return out
    loads, cells = declared(xml.read_text(encoding='utf-8-sig', errors='replace'))
    if not cells:
        return out
    out['source'] = str(xml)
    atlases = {}
    for key, tex, *box in cells:
        if tex not in atlases:
            atlases[tex] = None
            f = _find(loads.get(tex, ''), roots)
            if f and f.stat().st_size <= ATLAS_MAX:
                try:
                    atlases[tex] = read_tga(f)
                except (OSError, ValueError):
                    atlases[tex] = None
        atlas = atlases[tex]
        cell = crop(atlas, box) if atlas else None
        if cell is None:
            continue
        url = 'data:image/png;base64,' + base64.b64encode(png(box[2], box[3], cell)).decode('ascii')
        if isinstance(key, int):
            out['tribes'].setdefault(key, url)
        else:
            out['names'].setdefault(norm_name(key), url)
    return out


_cache = {}


def cached(game_dir, plugin_stems=()):
    """load(), kept while the plugins and the setupwin.xml it would read are unchanged."""
    roots = plugin_folders(game_dir, plugin_stems) + [Path(game_dir)]
    xml = _find(SETUPWIN, roots)
    try:
        stamp = (str(xml), xml.stat().st_mtime_ns) if xml else None
    except OSError:
        stamp = None
    key = (str(game_dir), tuple(plugin_stems), stamp)
    if key not in _cache:
        _cache.clear()
        _cache[key] = load(game_dir, plugin_stems)
    return _cache[key]
