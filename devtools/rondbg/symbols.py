"""Names and addresses from the game's own rise_z.map, demangled with Windows' dbghelp.

Symbols.load(map) parses "Publics by Value" and "Static symbols" (both have the same columns:
section:offset, mangled name, VA, optional 'f' for functions, object file) and caches the index
in <state>\\cache keyed on the map's size and mtime. Short names are dbghelp's NAME_ONLY form
(Class::method, game, Unit::`vftable').
"""
import bisect
import ctypes
import difflib
import re
from collections import namedtuple
from pathlib import Path

from common import CACHE_DIR  # app mode

Sig = namedtuple('Sig', 'conv ret params static text')

_LINE = re.compile(r'^\s*[0-9a-f]{4}:[0-9a-f]{8}\s+(\S+)\s+([0-9a-f]{8})\s+(f\s)?')
UNDNAME_COMPLETE = 0x0000
UNDNAME_NAME_ONLY = 0x1000

_dbghelp = ctypes.WinDLL('dbghelp')
_und = _dbghelp.UnDecorateSymbolName
_und.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32]
_und.restype = ctypes.c_uint32
_buf = ctypes.create_string_buffer(4096)


def undecorate(name, flags=UNDNAME_NAME_ONLY):
    if not name.startswith('?'):
        return name[1:] if name.startswith('_') and flags == UNDNAME_NAME_ONLY else name
    if not _und(name.encode('latin-1'), _buf, len(_buf), flags):
        return name
    return _buf.value.decode('latin-1')


def split_params(s):
    """'class String const &,int,int' -> ['class String const &', 'int', 'int'] (depth-0 commas)."""
    out, depth, cur = [], 0, ''
    for ch in s:
        if ch in '<(':
            depth += 1
        elif ch in '>)':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur.strip())
            cur = ''
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return [] if out == ['void'] else out


def parse_signature(text):
    """dbghelp COMPLETE text -> Sig. Returns None for data symbols."""
    m = re.search(r'__(thiscall|cdecl|stdcall|fastcall)\b', text)
    if not m:
        return None
    conv = m.group(1)
    head = text[:m.start()].strip()
    static = bool(re.search(r'\bstatic\b', head))
    ret = re.sub(r'^(public|private|protected):\s*', '', head)
    ret = re.sub(r'\b(static|virtual)\s+', '', ret).strip()
    rest = text[m.end():]
    # the parameter list is the last top-level (...) group before any trailing const/throw
    depth, start, end = 0, None, None
    for i, ch in enumerate(rest):
        if ch == '(':
            if depth == 0:
                start = i
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0:
                end = i
    params = split_params(rest[start + 1:end]) if start is not None and end is not None else []
    return Sig(conv, ret, params, static, text)


class Symbols:
    def __init__(self, rows, timestamp, base=0x400000):
        # rows: (va, is_func, mangled, short); VAs at the map's preferred load address (base)
        self.rows = sorted(rows)
        self.timestamp = timestamp
        self.base = base
        self.vas = [r[0] for r in self.rows]
        self.by_mangled = {}
        self.by_short = {}
        for va, f, mg, sh in self.rows:
            self.by_mangled.setdefault(mg, va)
            self.by_short.setdefault(sh, []).append((va, f, mg))

    @classmethod
    def load(cls, map_path, cache_dir=CACHE_DIR):     # app mode
        map_path = Path(map_path)
        st = map_path.stat()
        cache = Path(cache_dir) / ('symbols-%d-%d.tsv' % (st.st_size, st.st_mtime_ns))
        if cache.exists():
            rows = []
            with open(cache, encoding='latin-1') as f:
                head = f.readline().split()       # 'timestamp <hex> base <hex>'; older: no base, parsed again
                if len(head) >= 4 and head[2] == 'base':
                    for line in f:
                        va, fl, mg, sh = line.rstrip('\n').split('\t')
                        rows.append((int(va, 16), fl == 'f', mg, sh))
                    return cls(rows, int(head[1], 16), int(head[3], 16))
        rows, ts, base = [], 0, None
        with open(map_path, encoding='latin-1') as f:
            for line in f:
                if ts == 0 and 'Timestamp is' in line:
                    ts = int(line.split('Timestamp is')[1].split()[0], 16)
                if base is None and 'Preferred load address is' in line:
                    base = int(line.split('Preferred load address is')[1].split()[0], 16)
                m = _LINE.match(line)
                if not m:
                    continue
                mg, va, fn = m.group(1), int(m.group(2), 16), bool(m.group(3))
                if va == 0:
                    continue
                rows.append((va, fn, mg, undecorate(mg)))
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix('.part')
        base = 0x400000 if base is None else base
        with open(tmp, 'w', encoding='latin-1', newline='\n') as f:
            f.write('timestamp %x base %x\n' % (ts, base))
            for va, fn, mg, sh in rows:
                f.write('%08x\t%s\t%s\t%s\n' % (va, 'f' if fn else '-', mg, sh.replace('\t', ' ')))
        tmp.replace(cache)
        return cls(rows, ts, base)

    def candidates(self, name):
        if name in self.by_mangled:
            return [(self.by_mangled[name], True, name)]
        return self.by_short.get(name, [])

    def addr(self, name):
        """VA of a mangled name, a short name (if all its entries share one VA) or '0x...' text."""
        if re.fullmatch(r'0x[0-9a-fA-F]+', name):
            return int(name, 16)
        c = self.candidates(name)
        vas = sorted({va for va, _f, _m in c})
        if len(vas) == 1:
            return vas[0]
        if len(vas) > 1:
            listed = '; '.join('%s @0x%X' % (m, va) for va, _f, m in c[:6])
            raise KeyError('%s is ambiguous (%d addresses); pass a mangled name: %s' % (name, len(vas), listed))
        raise KeyError('no symbol %s%s' % (name, self.suggest(name)))

    def suggest(self, name):
        pool = list(self.by_short)
        if '::' in name:
            cls_ = name.rsplit('::', 1)[0] + '::'
            same = [n for n in pool if n.startswith(cls_)]
            pool = same or pool
        close = difflib.get_close_matches(name, pool, n=5, cutoff=0.6)
        return ('; did you mean: ' + ', '.join(close)) if close else ''

    def search(self, rx, limit=40):
        r = re.compile(rx)
        out = [(va, f, mg, sh) for va, f, mg, sh in self.rows if r.search(sh) or r.search(mg)]
        return out[:limit], len(out)

    def name_at(self, va):
        i = bisect.bisect_right(self.vas, va) - 1
        if i < 0:
            return '0x%X' % va
        sva, _f, _mg, sh = self.rows[i]
        return sh if va == sva else '%s+0x%X' % (sh, va - sva)

    def func_at(self, va):
        """(start VA, short name) of the function containing va, or None."""
        i = bisect.bisect_right(self.vas, va) - 1
        while i >= 0 and not self.rows[i][1]:
            i -= 1
        return (self.rows[i][0], self.rows[i][3]) if i >= 0 else None

    def is_func_start(self, va):
        """True when va is the first byte of a function the map names. A Frida hook anywhere else must take the
        probe form (agent.js hook)."""
        f = self.func_at(va)
        return f is not None and f[0] == va

    def vtable_class(self, va):
        i = bisect.bisect_left(self.vas, va)
        while i < len(self.rows) and self.rows[i][0] == va:
            mg, sh = self.rows[i][2], self.rows[i][3]
            if mg.startswith('??_7'):
                return sh.split('::`vftable')[0]
            i += 1
        return None

    def signature(self, name):
        c = self.candidates(name)
        mangled = [m for _va, _f, m in c if m.startswith('?')]
        if not mangled:
            return None
        return parse_signature(undecorate(mangled[0], UNDNAME_COMPLETE))

    def data_type_text(self, name):
        """'class Game game' -> 'class Game'; None if not a C++ data symbol."""
        c = self.candidates(name)
        for _va, f, mg in c:
            if not mg.startswith('?') or f:
                continue
            full = undecorate(mg, UNDNAME_COMPLETE)
            short = undecorate(mg)
            full = re.sub(r'^(public|private|protected):\s*', '', full)
            full = re.sub(r'^static\s+', '', full)
            if full.endswith(short):
                return full[:-len(short)].strip()
        return None


COMPANIONS = ('d3dgl', 'xasl', 'dssl', 'CrossplayNetLib', 'wmstubber')   # the DLLs whose maps ship in sbl\


def companion_maps(sbl_dir, cache_dir=CACHE_DIR) -> dict:
    """The companion DLLs' maps in <game>\\sbl\\, keyed by the DLL's lower-case file name ('d3dgl.dll'); a map that is
    missing or does not load is left out. Each has its own preferred base (Symbols.base): rebase by the loaded base."""
    out = {}
    for stem in COMPANIONS:
        try:
            out[(stem + '.dll').lower()] = Symbols.load(Path(sbl_dir) / (stem + '.map'), cache_dir)
        except (OSError, ValueError, IndexError):
            continue
    return out
