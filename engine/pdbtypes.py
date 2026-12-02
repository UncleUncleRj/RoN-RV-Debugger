"""Class layouts and member types from rise.pdb, on top of vendor/pdb_types.py.

TypeInfo.kind is one of: int uint float bool char wchar ptr ref array class enum bitfield void func
unknown. For ptr/ref/array, .target is the pointee/element; for class/enum, .cls is the name.
"""
import difflib
import importlib.util
import os
import pickle
import re
import struct
import sys
from collections import namedtuple
from pathlib import Path

from common import CACHE_DIR, pdb_types_script  # app mode

_spec = importlib.util.spec_from_file_location('pdb_types', pdb_types_script())
pdb_types = importlib.util.module_from_spec(_spec)
sys.modules['pdb_types'] = pdb_types          # so pickled Types objects can be loaded again
_spec.loader.exec_module(pdb_types)

TypeInfo = namedtuple('TypeInfo', 'kind size name target count cls bits')
Member = namedtuple('Member', 'name offset t')
ClassLayout = namedtuple('ClassLayout', 'name size members bases')

# basic type codes (low byte of a type index below tmin)
_BASIC = {
    0x03: ('void', 0), 0x10: ('char', 1), 0x70: ('char', 1), 0x68: ('int', 1), 0x20: ('uint', 1),
    0x69: ('uint', 1), 0x11: ('int', 2), 0x72: ('int', 2), 0x21: ('uint', 2), 0x73: ('uint', 2),
    0x12: ('int', 4), 0x74: ('int', 4), 0x22: ('uint', 4), 0x75: ('uint', 4), 0x13: ('int', 8),
    0x76: ('int', 8), 0x23: ('uint', 8), 0x77: ('uint', 8), 0x40: ('float', 4), 0x41: ('float', 8),
    0x30: ('bool', 1), 0x31: ('bool', 2), 0x32: ('bool', 4), 0x71: ('wchar', 2), 0x7A: ('wchar', 2),
    0x7B: ('uint', 4),
}
_TEXT_BASIC = {
    'void': ('void', 0), 'char': ('char', 1), 'signed char': ('int', 1), 'unsigned char': ('uint', 1),
    'short': ('int', 2), 'unsigned short': ('uint', 2), 'int': ('int', 4), 'unsigned int': ('uint', 4),
    'long': ('int', 4), 'unsigned long': ('uint', 4), '__int64': ('int', 8),
    'unsigned __int64': ('uint', 8), 'float': ('float', 4), 'double': ('float', 8),
    'bool': ('bool', 1), 'wchar_t': ('wchar', 2),
    # the pdb's own spellings, accepted in va:/@ types
    'uchar': ('uint', 1), 'ushort': ('uint', 2), 'uint': ('uint', 4), 'ulong': ('uint', 4),
    'int8': ('int', 1), 'uint8': ('uint', 1), 'int16': ('int', 2), 'uint16': ('uint', 2), 'int32': ('int', 4),
    'uint32': ('uint', 4), 'int64': ('int', 8), 'uint64': ('uint', 8), 'byte': ('uint', 1),
}


def basic(kind, size, name):
    return TypeInfo(kind, size, name, None, 0, None, None)


def ptr_to(t, kind='ptr'):
    return TypeInfo(kind, 4, t.name + ('&' if kind == 'ref' else '*'), t, 0, None, None)


class PdbTypes:
    def __init__(self, T):
        self.T = T
        self._cache = {}

    @classmethod
    def load(cls, pdb_path, cache_dir=CACHE_DIR):     # app mode
        """Parse rise.pdb's type stream once; later loads read a pickle keyed on the pdb's size and mtime."""
        st = os.stat(pdb_path)
        cache = Path(cache_dir) / ('pdbtypes-%d-%d.pickle' % (st.st_size, st.st_mtime_ns))
        if cache.exists():
            try:
                with open(cache, 'rb') as f:
                    return cls(pickle.load(f))
            except (OSError, pickle.UnpicklingError, EOFError, AttributeError):
                pass
        T = pdb_types.Types(pdb_types.read_tpi(str(pdb_path)))
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix('.part')
        with open(tmp, 'wb') as f:
            pickle.dump(T, f, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(cache)
        return cls(T)

    # -- type records -------------------------------------------------------------------------
    def type_info(self, ti, depth=0):
        if ti in self._cache:
            return self._cache[ti]
        t = self._decode(ti, depth)
        self._cache[ti] = t
        return t

    def _decode(self, ti, depth):
        T = self.T
        if ti < T.tmin:
            mode = (ti >> 8) & 7
            kind, size = _BASIC.get(ti & 0xFF, ('unknown', 0))
            b = basic(kind, size, T.tname(ti & 0xFF)[0])
            return ptr_to(b) if mode else b
        if depth > 12:
            return basic('unknown', 0, 'deep')
        leaf, r = T.rec(ti)
        if leaf in (0x1504, 0x1505, 0x1506):
            name = T.tname(ti)[0]
            size = T.full[name][1] if name in T.full else 0
            return TypeInfo('class', size, name, None, 0, name, None)
        if leaf == 0x1507:
            _cnt, _prop, utype, _fl = struct.unpack('<HHII', r[:12])
            u = self.type_info(utype, depth + 1)
            name = T.tname(ti)[0].replace('enum ', '')
            return TypeInfo('enum', u.size or 4, name, u, 0, name, None)
        if leaf == 0x1002:
            target, attr = struct.unpack('<II', r[:8])
            mode = (attr >> 5) & 7
            tt = self.type_info(target, depth + 1)
            return ptr_to(tt, 'ref' if mode in (1, 4) else 'ptr')
        if leaf == 0x1001:
            return self.type_info(struct.unpack('<I', r[:4])[0], depth + 1)
        if leaf == 0x1503:
            el, _idx = struct.unpack('<II', r[:8])
            size, _ = pdb_types.num(r, 8)
            et = self.type_info(el, depth + 1)
            count = size // et.size if et.size else 0
            return TypeInfo('array', size, '%s[%d]' % (et.name, count), et, count, None, None)
        if leaf == 0x1205:
            typ, length, pos = struct.unpack('<IBB', r[:6])
            u = self.type_info(typ, depth + 1)
            return TypeInfo('bitfield', u.size, '%s:%d' % (u.name, length), u, 0, None, (pos, length))
        if leaf in (0x1008, 0x1009):
            return basic('func', 0, 'function')
        return basic('unknown', 0, 'leaf_%x' % leaf)

    # -- classes ------------------------------------------------------------------------------
    def enum_values(self, name):
        """{value: name} of an enum (OptionIndex -> {0: 'OPTION_BUILD', ...}); {} when there is none."""
        fl = getattr(self.T, 'enums', {}).get(name)
        return {v: n for v, n in self.T.enum_values(fl)} if fl else {}

    def has(self, name):
        return name in self.T.full

    def cls(self, name):
        if name not in self.T.full:
            raise KeyError('no complete type %s%s' % (name, self._close(name, list(self.T.full))))
        fl, size, _cnt = self.T.full[name]
        mem, bases = self.T.members(fl)
        members = [Member(n, off, self.type_info(ti)) for off, n, ti in mem]
        bl = [(off, self.T.tname(ti)[1] or self.T.tname(ti)[0]) for off, ti in bases]
        return ClassLayout(name, size, members, bl)

    def member(self, cls_name, name, depth=0):
        lay = self.cls(cls_name)
        for m in lay.members:
            if m.name == name:
                return m
        for off, bname in lay.bases:
            if bname in self.T.full and depth < 8:
                try:
                    m = self.member(bname, name, depth + 1)
                    return Member(m.name, m.offset + off, m.t)
                except KeyError:
                    pass
        if depth:
            raise KeyError(name)
        names = self.all_member_names(cls_name)
        raise KeyError('%s has no member %s%s' % (cls_name, name, self._close(name, names)))

    def flat_members(self, cls_name, base_off=0, depth=0, owner=None):
        """[(offset, name, TypeInfo, owner base class or None)] including base-class members, by offset."""
        lay = self.cls(cls_name)
        out = []
        for off, bname in lay.bases:
            if bname in self.T.full and depth < 8:
                out += self.flat_members(bname, base_off + off, depth + 1, bname)
        out += [(base_off + m.offset, m.name, m.t, owner) for m in lay.members]
        return sorted(out, key=lambda x: x[0])

    def all_member_names(self, cls_name, depth=0):
        lay = self.cls(cls_name)
        out = [m.name for m in lay.members]
        for _off, bname in lay.bases:
            if bname in self.T.full and depth < 8:
                out += self.all_member_names(bname, depth + 1)
        return out

    def find(self, rx, limit=40):
        r = re.compile(rx)
        hits = sorted(n for n in self.T.full if r.search(n))
        return [(n, self.T.full[n][1]) for n in hits[:limit]], len(hits)

    @staticmethod
    def _close(name, pool):
        close = difflib.get_close_matches(name, pool, n=5, cutoff=0.6)
        return ('; did you mean: ' + ', '.join(close)) if close else ''

    # -- type text (from demangled names) -------------------------------------------------------
    def from_text(self, text):
        """'class ConsoleWin *' / 'class String const &' / 'unsigned int' -> TypeInfo."""
        s = re.sub(r'\b(const|volatile|__ptr64)\b', ' ', text).strip()
        suffix = ''
        while s and s[-1] in '*&':
            suffix = s[-1] + suffix
            s = s[:-1].strip()
        s = re.sub(r'\s+', ' ', s)
        m = re.fullmatch(r'(class|struct|union|enum) (.+)', s)
        if m:
            name = m.group(2)
            if m.group(1) == 'enum':
                t = TypeInfo('enum', 4, name, basic('int', 4, 'int'), 0, name, None)
            else:
                size = self.T.full[name][1] if name in self.T.full else 0
                t = TypeInfo('class', size, name, None, 0, name, None)
        elif s in _TEXT_BASIC:
            k, n = _TEXT_BASIC[s]
            t = basic(k, n, s)
        else:
            t = basic('unknown', 4, s)
        for ch in suffix:
            t = ptr_to(t, 'ref' if ch == '&' else 'ptr')
        return t
