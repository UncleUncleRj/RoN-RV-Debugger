"""Struct layouts and field names from the game's own rise.pdb (its type records).

rise.pdb in <game>\\sbl\\ is the full program database: 305,734 type records, 19,863 complete
class/struct definitions with member names and offsets, and its GUID/age match the exe's
CodeView record (notes\\2026-11-24-plugin-system.txt P2). Use it to name an offset before
coining a name.

Usage (python -P -E; no third-party modules):
  pdb_types.py offset <Class> <hexoff> [<hexoff> ...]   which member holds each offset, following
                                                         nested structs (e.g. Game 0x550)
  pdb_types.py members <Class> [--max N]                 data members in offset order (default 60)
  pdb_types.py find <regex> [--max N]                    complete classes whose name matches
  pdb_types.py enum <regex> [--max N]                    enums whose name matches; the values of
                                                         each when 3 or fewer match (e.g. OptionMode)
  [--pdb PATH]  default: the Steam install's sbl\\rise.pdb (or %RON_DIR%\\sbl\\rise.pdb)

Reads only the MSF stream directory and the TPI stream (about 19 MB); a run takes a few seconds.
Bounds: `offset` descends into non-virtual base classes and nested structs; virtual bases are not
followed; `members` lists a class's own members only (bases are named, not expanded); bit fields
report their containing member; unknown field-list leaves stop the list with a warning; enum
values are read as signed when the record stores a signed numeric leaf.
"""
import os
import re
import struct
import sys

DEFAULT_GAME = r"C:\Program Files (x86)\Steam\steamapps\common\Rise of Nations"


def read_tpi(path):
    with open(path, 'rb') as f:
        sb = f.read(56)
        if sb[:32] != b"Microsoft C/C++ MSF 7.00\r\n\x1aDS\0\0\0":
            sys.exit("not an MSF 7.00 PDB: " + path)
        bs, _fpm, _nb, dirbytes, _unk, dirmap = struct.unpack('<6I', sb[32:56])
        nd = (dirbytes + bs - 1) // bs
        f.seek(dirmap * bs)
        dblocks = struct.unpack('<%dI' % nd, f.read(4 * nd))
        d = b''
        for b in dblocks:
            f.seek(b * bs)
            d += f.read(bs)
        d = d[:dirbytes]
        n = struct.unpack('<I', d[:4])[0]
        sizes = struct.unpack('<%dI' % n, d[4:4 + 4 * n])
        off = 4 + 4 * n
        for j in range(2):
            if sizes[j] != 0xFFFFFFFF:
                off += 4 * ((sizes[j] + bs - 1) // bs)
        k = (sizes[2] + bs - 1) // bs
        blocks = struct.unpack('<%dI' % k, d[off:off + 4 * k])
        t = b''
        for b in blocks:
            f.seek(b * bs)
            t += f.read(bs)
        return t[:sizes[2]]


def num(b, o):
    v = struct.unpack('<H', b[o:o + 2])[0]
    if v < 0x8000:
        return v, o + 2
    sz = {0x8000: 1, 0x8001: 2, 0x8002: 2, 0x8003: 4, 0x8004: 4, 0x8009: 8, 0x800A: 8}.get(v)
    if sz is None:
        raise ValueError("numeric leaf 0x%x" % v)
    fmt = {1: '<b', 2: '<H', 4: '<I', 8: '<Q'}[sz]
    return struct.unpack(fmt, b[o + 2:o + 2 + sz])[0], o + 2 + sz


def snum(b, o):
    """numeric leaf, signed where the leaf kind is signed (LF_CHAR, LF_SHORT, LF_LONG, LF_QUADWORD)"""
    v = struct.unpack('<H', b[o:o + 2])[0]
    if v < 0x8000:
        return v, o + 2
    kind = {0x8000: '<b', 0x8001: '<h', 0x8002: '<H', 0x8003: '<i', 0x8004: '<I', 0x8009: '<q',
            0x800A: '<Q'}.get(v)
    if kind is None:
        raise ValueError("numeric leaf 0x%x" % v)
    sz = struct.calcsize(kind)
    return struct.unpack(kind, b[o + 2:o + 2 + sz])[0], o + 2 + sz


def cstr(b, o):
    e = b.index(b'\0', o)
    return b[o:e].decode('latin-1'), e + 1


class Types:
    BASIC = {0x03: 'void', 0x10: 'char', 0x20: 'uchar', 0x68: 'int8', 0x69: 'uint8',
             0x11: 'short', 0x21: 'ushort', 0x72: 'int16', 0x73: 'uint16', 0x12: 'long',
             0x22: 'ulong', 0x74: 'int', 0x75: 'uint', 0x13: 'int64', 0x23: 'uint64',
             0x76: 'int64', 0x77: 'uint64', 0x40: 'float', 0x41: 'double', 0x30: 'bool',
             0x71: 'wchar_t', 0x7A: 'char16_t', 0x7B: 'char32_t'}

    def __init__(self, tpi):
        _ver, _hs, self.tmin, _tmax, _nb = struct.unpack('<5I', tpi[:20])
        self.recs = []
        pos = 56
        while pos + 4 <= len(tpi):
            ln, leaf = struct.unpack('<HH', tpi[pos:pos + 4])
            self.recs.append((leaf, tpi[pos + 4:pos + 2 + ln]))
            pos += 2 + ln
        self.full = {}
        self.enums = {}
        for i, (leaf, r) in enumerate(self.recs):
            if leaf == 0x1507:  # enum
                _cnt, prop, _ut, fl = struct.unpack('<HHII', r[:12])
                if not prop & 0x80:
                    self.enums.setdefault(cstr(r, 12)[0], fl)
                continue
            if leaf in (0x1504, 0x1505, 0x1506):  # class, structure, union
                if leaf == 0x1506:
                    cnt, prop, fl = struct.unpack('<HHI', r[:8])
                    o = 8
                else:
                    cnt, prop, fl, _der, _vsh = struct.unpack('<HHIII', r[:16])
                    o = 16
                if prop & 0x80:  # forward reference
                    continue
                size, o = num(r, o)
                name, _ = cstr(r, o)
                self.full.setdefault(name, (fl, size, cnt))

    def rec(self, ti):
        return self.recs[ti - self.tmin] if ti >= self.tmin else (None, None)

    def tname(self, ti):
        """(display name, class name or None)"""
        if ti < self.tmin:
            mode = (ti >> 8) & 7
            base = self.BASIC.get(ti & 0xFF, 'basic_%x' % (ti & 0xFF))
            return (base + '*' if mode else base), None
        leaf, r = self.rec(ti)
        if leaf in (0x1504, 0x1505, 0x1506):
            o = 8 if leaf == 0x1506 else 16
            _, o = num(r, o)
            n, _ = cstr(r, o)
            return n, n
        if leaf == 0x1507:  # enum
            _cnt, _prop, _ut, _fl = struct.unpack('<HHII', r[:12])
            n, _ = cstr(r, 12)
            return 'enum ' + n, None
        if leaf == 0x1002:  # pointer
            return self.tname(struct.unpack('<I', r[:4])[0])[0] + '*', None
        if leaf == 0x1001:  # modifier
            return self.tname(struct.unpack('<I', r[:4])[0])
        if leaf == 0x1503:  # array
            el, _idx = struct.unpack('<II', r[:8])
            size, _ = num(r, 8)
            en, ec = self.tname(el)
            return '%s[0x%x bytes]' % (en, size), None
        if leaf == 0x1205:  # bitfield
            typ, length, pos = struct.unpack('<IBB', r[:6])
            return '%s:%d@%d' % (self.tname(typ)[0], length, pos), None
        if leaf == 0x1008:
            return 'function', None
        return 'leaf_%x' % leaf, None

    def members(self, fl):
        """data members [(offset, name, type index)] and base classes [(offset, type index)]"""
        mem, bases = [], []
        while fl:
            leaf, fr = self.rec(fl)
            fl = 0
            o = 0
            while o < len(fr):
                lf = struct.unpack('<H', fr[o:o + 2])[0]
                if lf == 0x150D:  # member
                    _attr, typ = struct.unpack('<HI', fr[o + 2:o + 8])
                    off, o = num(fr, o + 8)
                    name, o = cstr(fr, o)
                    mem.append((off, name, typ))
                elif lf == 0x1400:  # base class
                    _attr, typ = struct.unpack('<HI', fr[o + 2:o + 8])
                    off, o = num(fr, o + 8)
                    bases.append((off, typ))
                elif lf in (0x1401, 0x1402):  # virtual base classes
                    o += 12
                    _, o = num(fr, o)
                    _, o = num(fr, o)
                elif lf in (0x150E, 0x150F, 0x1510):  # static member, method, nested type
                    _, o = cstr(fr, o + 8)
                elif lf == 0x1511:  # one method
                    attr = struct.unpack('<H', fr[o + 2:o + 4])[0]
                    o += 8
                    if (attr >> 2) & 7 in (4, 6):
                        o += 4
                    _, o = cstr(fr, o)
                elif lf == 0x1409:  # vfunctab
                    o += 8
                elif lf == 0x1404:  # continuation
                    fl = struct.unpack('<I', fr[o + 4:o + 8])[0]
                    break
                else:
                    print('  (warning: field-list leaf 0x%x not decoded; list may be short)' % lf)
                    break
                while o < len(fr) and fr[o] >= 0xF0:
                    o += fr[o] & 0x0F
        return sorted(mem), bases

    def enum_values(self, fl):
        """[(value, name)] of an enum's field list"""
        out = []
        while fl:
            _leaf, fr = self.rec(fl)
            fl = 0
            o = 0
            while o < len(fr):
                lf = struct.unpack('<H', fr[o:o + 2])[0]
                if lf == 0x1502:  # enumerate
                    v, o = snum(fr, o + 4)
                    name, o = cstr(fr, o)
                    out.append((v, name))
                elif lf == 0x1404:  # continuation
                    fl = struct.unpack('<I', fr[o + 4:o + 8])[0]
                    break
                else:
                    print('  (warning: enum leaf 0x%x not decoded; list may be short)' % lf)
                    break
                while o < len(fr) and fr[o] >= 0xF0:
                    o += fr[o] & 0x0F
        return out

    def locate(self, cls, off, depth=0):
        if cls not in self.full:
            return [('?', 'no complete type %s' % cls)]
        fl, size, _ = self.full[cls]
        mem, bases = self.members(fl)
        best = None
        for m in mem:
            if m[0] <= off:
                best = m
        for bo, bt in bases:  # an offset inside a base class (and past any own member before it)
            bn = self.tname(bt)[1]
            if bn in self.full and bo <= off < bo + self.full[bn][1] and (best is None or best[0] < bo) \
                    and depth < 8:
                return [('%s+0x%x' % (cls, bo), 'base', bn)] + self.locate(bn, off - bo, depth + 1)
        if best is None:
            return [('?', '+0x%x is before the first data member of %s (vtable or base class)' % (off, cls))]
        mo, mn, mt = best
        tn, tcls = self.tname(mt)
        step = ('%s+0x%x' % (cls, mo), mn, tn)
        if tcls and tcls in self.full and depth < 6 and off - mo < self.full[tcls][1]:
            return [step] + self.locate(tcls, off - mo, depth + 1)
        if off - mo:
            return [step, ('+', '0x%x into it' % (off - mo))]
        return [step]


def main(argv):
    pdb = os.path.join(os.environ.get('RON_DIR', DEFAULT_GAME), 'sbl', 'rise.pdb')
    mx = 60
    args = []
    i = 0
    while i < len(argv):
        if argv[i] == '--pdb':
            pdb = argv[i + 1]
            i += 2
        elif argv[i] == '--max':
            mx = int(argv[i + 1])
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if len(args) < 2:
        sys.exit(__doc__)
    T = Types(read_tpi(pdb))
    cmd = args[0]
    if cmd == 'find':
        rx = re.compile(args[1])
        hits = sorted(n for n in T.full if rx.search(n))
        print('%d complete classes match' % len(hits))
        for n in hits[:mx]:
            print('  %-50s size 0x%x' % (n, T.full[n][1]))
    elif cmd == 'enum':
        rx = re.compile(args[1])
        hits = sorted(n for n in T.enums if rx.search(n))
        print('%d enums match' % len(hits))
        for n in hits[:mx]:
            vals = T.enum_values(T.enums[n])
            print('  %s (%d values)' % (n, len(vals)))
            if len(hits) <= 3:
                for v, name in vals[:mx]:
                    print('    %-6d %s' % (v, name))
                if len(vals) > mx:
                    print('    ... %d more (--max)' % (len(vals) - mx))
    elif cmd == 'members':
        cls = args[1]
        if cls not in T.full:
            sys.exit('no complete type ' + cls)
        fl, size, cnt = T.full[cls]
        mem, bases = T.members(fl)
        print('%s: size 0x%x, %d field-list entries, %d data members, %d base classes'
              % (cls, size, cnt, len(mem), len(bases)))
        for off, typ in bases:
            print('  +0x%-5x base %s' % (off, T.tname(typ)[0]))
        for off, name, typ in mem[:mx]:
            print('  +0x%-5x %-32s %s' % (off, name, T.tname(typ)[0]))
        if len(mem) > mx:
            print('  ... %d more (--max)' % (len(mem) - mx))
    elif cmd == 'offset':
        cls = args[1]
        for a in args[2:]:
            path = T.locate(cls, int(a, 16))
            print('%s+%s: %s' % (cls, a, '  ->  '.join(' '.join(p) for p in path)))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
