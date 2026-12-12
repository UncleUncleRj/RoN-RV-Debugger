"""State paths: parse, evaluate against live memory, format.

Grammar:  root ( .member | ->member | [index] )*
  root:   a data symbol from the map (game, MiscAccess::console_win)
          va:0xE37EC0[:Type]    a stock VA (rebased on the live exe)
          @0x12345678[:Type]    a live address
A '.' through a pointer (or reference) dereferences it. '[i]' indexes arrays and pointers.
"""
import re
import struct
from collections import namedtuple

from common import IMAGE_BASE
from pdbtypes import TypeInfo, basic

Value = namedtuple('Value', 'addr t path dyn')     # dyn: dynamic class name from the vtable, or None
# sym: Symbols; types: PdbTypes; read(addr, n) -> bytes of live memory; base, image_size: the loaded exe's
Ctx = namedtuple('Ctx', 'sym types read base image_size')

U32 = basic('uint', 4, 'uint32')


class PathError(Exception):
    """A path that does not parse or cannot be followed (no such symbol or member, null pointer, unreadable memory)."""
    pass


def parse(path):
    """-> (root text, [('m', name) | ('i', index)])."""
    s = path.strip()
    depth, i = 0, 0
    while i < len(s):
        ch = s[i]
        if ch == '<':
            depth += 1
        elif ch == '>' and not (i > 0 and s[i - 1] == '-'):
            depth -= 1
        elif depth == 0 and (ch in '.[' or s.startswith('->', i)):
            break
        i += 1
    root, rest = s[:i].strip(), s[i:]
    if not root:
        raise PathError('empty path')
    steps = []
    for m in re.finditer(r'\s*(?:(\.|->)\s*([A-Za-z_]\w*)|\[\s*(-?(?:0x[0-9a-fA-F]+|\d+))\s*\])', rest):
        steps.append(('m', m.group(2)) if m.group(2) else ('i', int(m.group(3), 0)))
    rebuilt = ''.join(m.group(0) for m in re.finditer(
        r'\s*(?:(\.|->)\s*([A-Za-z_]\w*)|\[\s*(-?(?:0x[0-9a-fA-F]+|\d+))\s*\])', rest))
    if rebuilt.replace(' ', '') != rest.replace(' ', ''):
        raise PathError('cannot parse %r after %r' % (rest, root))
    return root, steps


def _type_named(ctx, text):
    """The type a va:/@ root names: a class by its bare name, else type text ('unsigned int', 'Game *')."""
    text = text.strip()
    if ctx.types.has(text):
        return ctx.types.from_text('class ' + text)
    return ctx.types.from_text(text)


def _u32(ctx, addr):
    """The 32-bit unsigned number at a live address."""
    return struct.unpack('<I', ctx.read(addr, 4))[0]


def in_exe(ctx, addr):
    """True when a live address lies inside the loaded exe."""
    return ctx.base <= addr < ctx.base + ctx.image_size


def va_of(ctx, addr):
    """Live address -> stock VA."""
    return addr - ctx.base + IMAGE_BASE


def dyn_class(ctx, addr):
    """Class name from the vtable pointer at addr, if it points at a named vtable."""
    try:
        vp = _u32(ctx, addr)
    except Exception:
        return None
    if not in_exe(ctx, vp):
        return None
    return ctx.sym.vtable_class(va_of(ctx, vp))


def root_value(ctx, root):
    """The Value a path starts from: va:/@ with an optional type (default uint32), or a data symbol typed by its
    demangled name."""
    m = re.fullmatch(r'(va|@)[:]?\s*(0x[0-9a-fA-F]+)(?::(.+))?', root)
    if m:
        a = int(m.group(2), 16)
        addr = a - IMAGE_BASE + ctx.base if m.group(1) == 'va' else a
        t = _type_named(ctx, m.group(3)) if m.group(3) else U32
        return Value(addr, t, root, None)
    try:
        va = ctx.sym.addr(root)
    except KeyError as e:
        raise PathError(str(e).strip('"\''))
    text = ctx.sym.data_type_text(root)
    t = ctx.types.from_text(text) if text else U32
    return Value(va - IMAGE_BASE + ctx.base, t, root, None)


def deref(ctx, v):
    """Follow the pointer v -> the Value it points at (with the class its vtable names, for a class)."""
    try:
        p = _u32(ctx, v.addr)
    except Exception:
        raise PathError('unreadable memory at %s (0x%X)' % (v.path, v.addr))
    if p == 0:
        raise PathError('null pointer at %s' % v.path)
    t = v.t.target
    dyn = dyn_class(ctx, p) if t.kind == 'class' else None
    return Value(p, t, v.path, dyn)


def evaluate(ctx, path):
    """A path -> the Value at its end. A member missing from the static class is looked up in the dynamic one
    (the vtable's class)."""
    root, steps = parse(path)
    v = root_value(ctx, root)
    shown = root
    for kind, arg in steps:
        if kind == 'm':
            shown += '.' + arg
            if v.t.kind in ('ptr', 'ref'):
                v = deref(ctx, v)
            if v.t.kind != 'class':
                raise PathError('%s is %s, not a class' % (v.path, v.t.name))
            try:
                m = ctx.types.member(v.t.cls, arg)
            except KeyError as e:
                if v.dyn and v.dyn != v.t.cls and ctx.types.has(v.dyn):
                    try:
                        m = ctx.types.member(v.dyn, arg)
                    except KeyError:
                        raise PathError(str(e).strip('"\''))
                else:
                    raise PathError(str(e).strip('"\''))
            v = Value(v.addr + m.offset, m.t, shown, None)
        else:
            shown += '[%d]' % arg
            if v.t.kind == 'array':
                if not 0 <= arg < v.t.count:
                    raise PathError('index %d out of range for %s (%d elements)' % (arg, v.path, v.t.count))
                el = v.t.target
                v = Value(v.addr + arg * el.size, el, shown, None)
            elif v.t.kind in ('ptr', 'ref'):
                d = deref(ctx, v)
                el = d.t
                v = Value(d.addr + arg * (el.size or 4), el, shown, None)
            else:
                raise PathError('%s is %s; [] needs an array or a pointer' % (v.path, v.t.name))
    return v


def read_number(ctx, path):
    """The number at a state path (an int, enum, bool or float member)."""
    v = evaluate(ctx, path)
    size = v.t.size or 4
    raw = ctx.read(v.addr, size)
    if v.t.kind == 'float':
        return struct.unpack('<f' if size == 4 else '<d', raw)[0]
    return int.from_bytes(raw, 'little', signed=v.t.kind in ('int', 'char', 'enum'))


# -- formatting ------------------------------------------------------------------------------
def string_text(ctx, addr, limit=200):
    """Text of an engine String at addr, following String::str (flags +0xA bit 0)."""
    raw = ctx.read(addr, 0x14)
    # +0 const_string/data, +4 const_len, +6 offset, +8 curr_len, +0xA flags
    p0, _const_len, offset, length, flags = struct.unpack_from('<IHHHB', raw, 0)
    if flags & 1:
        ptr = p0 + offset * 2
    elif p0:
        ptr = _u32(ctx, p0) + offset * 2
    else:
        return ''
    n = min(length, limit)
    if not ptr or not n:
        return ''
    return ctx.read(ptr, n * 2).decode('utf-16-le', 'replace') + ('...' if length > limit else '')


def c_string(ctx, addr, wide=False, limit=120):
    """A zero-terminated string at addr (UTF-16 when wide, else latin-1), read in 32-byte steps up to limit
    characters. Without a terminator it keeps every whole step it read, so it can return up to the next multiple of
    32 bytes past limit characters."""
    out = b''
    step = 2 if wide else 1
    for i in range(0, limit * step, 32):
        chunk = ctx.read(addr + i, 32)
        out += chunk
        term = b'\0\0' if wide else b'\0'
        idx = -1
        for j in range(0, len(out), step):
            if out[j:j + step] == term:
                idx = j
                break
        if idx >= 0:
            out = out[:idx]
            break
    return out.decode('utf-16-le' if wide else 'latin-1', 'replace')


def scalar_text(ctx, addr, t):
    """One value of type t at addr as text: numbers (hex too when large), bools, characters, pointers with what
    they point at, strings, the first 8 elements of a number array, {Class} for other classes."""
    k = t.kind
    try:
        if k in ('int', 'uint', 'char', 'wchar', 'bool', 'enum', 'bitfield'):
            size = t.size or 4
            raw = ctx.read(addr, size)
            signed = k in ('int', 'char') or (k == 'enum')
            n = int.from_bytes(raw, 'little', signed=signed)
            if k == 'bitfield':
                pos, width = t.bits
                n = (int.from_bytes(raw, 'little') >> pos) & ((1 << width) - 1)
            if k == 'bool':
                return 'true' if n else 'false'
            if k == 'char' and 32 <= n < 127:
                return '%d %r' % (n, chr(n))
            if k == 'wchar' and 32 <= n:
                return '%d %r' % (n, chr(n))
            return '%d (0x%X)' % (n, n & ((1 << (8 * size)) - 1)) if abs(n) > 9 else str(n)
        if k == 'float':
            raw = ctx.read(addr, t.size)
            return '%g' % struct.unpack('<f' if t.size == 4 else '<d', raw)[0]
        if k in ('ptr', 'ref'):
            p = _u32(ctx, addr)
            if p == 0:
                return 'null'
            out = '0x%X' % p
            target = t.target
            if in_exe(ctx, p):
                out += ' = ' + ctx.sym.name_at(va_of(ctx, p))
            elif target.kind == 'class':
                dyn = dyn_class(ctx, p)
                if target.cls == 'String':
                    out += ' "%s"' % string_text(ctx, p)
                elif dyn:
                    out += ' -> ' + dyn
            elif target.kind in ('char', 'wchar'):
                out += ' "%s"' % c_string(ctx, p, wide=target.kind == 'wchar')
            return out
        if k == 'array':
            el = t.target
            if el.kind in ('char', 'wchar'):
                raw = ctx.read(addr, min(t.size, 512))
                text = raw.decode('utf-16-le' if el.kind == 'wchar' else 'latin-1', 'replace')
                return '"%s"' % text.split('\0')[0]
            if el.kind in ('int', 'uint', 'float', 'bool', 'enum', 'ptr'):
                n = min(t.count, 8)
                items = [scalar_text(ctx, addr + i * el.size, el).split(' ')[0] for i in range(n)]
                return '[' + ', '.join(items) + (', ...' if t.count > n else '') + '] (%d)' % t.count
            return '{%s}' % t.name
        if k == 'class':
            if t.cls == 'String':
                return '"%s"' % string_text(ctx, addr)
            return '{%s}' % t.cls
    except PathError:
        raise
    except Exception:
        return '<unreadable 0x%X>' % addr
    return '<%s>' % t.name


def format_value(ctx, v, max_lines=20):
    """Lines for a value: one line for scalars, a header plus members for classes."""
    where = '0x%X' % v.addr + (' (va 0x%X)' % va_of(ctx, v.addr) if in_exe(ctx, v.addr) else '')
    t = v.t
    if t.kind == 'class' and t.cls != 'String':
        cls = v.dyn if v.dyn and ctx.types.has(v.dyn) else t.cls
        if not ctx.types.has(cls):
            return ['%s = {%s} @%s (no layout in the pdb)' % (v.path, t.cls, where)]
        layout = ctx.types.cls(cls)
        lines = ['%s : %s @%s, size 0x%X' % (v.path, cls, where, layout.size)]
        for off, name, mt, owner in ctx.types.flat_members(cls):
            lines.append('  +0x%-5X %-28s = %s  %s%s' % (off, name, scalar_text(ctx, v.addr + off, mt), mt.name,
                                                       '  (%s)' % owner if owner else ''))
        if len(lines) > max_lines:
            extra = len(lines) - max_lines
            lines = lines[:max_lines] + ['  (+%d more members; --max to raise)' % extra]
        return lines
    return ['%s = %s  %s @%s' % (v.path, scalar_text(ctx, v.addr, t), t.name, where)]
