"""Probe reads: the text of a register or a memory read at a probe ("ecx", "[esp+8]", "word [ecx+0x14]",
"byte [[esi+4]+0x9]") as the spec the Frida side evaluates (hooks/probes.js readExpr), and a hit's values as text.

A read is a register (eax ebx ecx edx esi edi ebp esp eip) or [expr +/- offset] read as a dword, or as a word or
byte when its size word leads it. Reads nested inside the outer brackets are dwords (pointers)."""
import re

REGS = ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp', 'esp', 'eip')
SIZES = {'byte': 1, 'word': 2, 'dword': 4}
MAX_READS = 16
_SIGNED = {1: 0x80, 2: 0x8000, 4: 0x80000000}


def _expr(t, i):
    """(spec, next index) of the expression at t[i:] (whitespace removed)."""
    if t.startswith('[', i):
        inner, j = _expr(t, i + 1)
        off = 0
        m = re.compile(r'([+-])(0x[0-9a-f]+|\d+)').match(t, j)
        if m:
            off = int(m.group(2), 0) * (-1 if m.group(1) == '-' else 1)
            j = m.end()
        if not t.startswith(']', j):
            raise ValueError('expected "]" at %d' % j)
        return {'mem': inner, 'off': off, 'size': 4}, j + 1
    for r in REGS:
        if t.startswith(r, i):
            return {'reg': 'pc' if r == 'eip' else r}, i + len(r)
    raise ValueError('expected a register (%s) or "[" at %d' % (' '.join(REGS), i))


def parse(text):
    """One read's spec: {'reg': name} or {'mem': spec, 'off': n, 'size': 1|2|4}. ValueError names what is wrong."""
    src = str(text).strip().lower()
    size = None
    m = re.match(r'(byte|word|dword)\s+(?:ptr\s+)?', src)
    if m:
        size, src = SIZES[m.group(1)], src[m.end():]
    t = re.sub(r'\s+', '', src)
    try:
        spec, j = _expr(t, 0)
        if j != len(t):
            raise ValueError('unexpected "%s"' % t[j:])
    except ValueError as e:
        raise ValueError('probe read %r: %s; e.g. ecx, [esp+8], word [ecx+0x14], byte [[esi+4]+9]' % (text, e))
    if size is not None:
        if 'reg' in spec:
            raise ValueError('probe read %r: a size word needs a memory read ([...])' % text)
        spec['size'] = size
    return spec


def parse_all(texts):
    """The specs of a list of reads (a single string is one read); at most MAX_READS."""
    if isinstance(texts, str):
        texts = [texts]
    texts = list(texts or [])
    if not texts:
        raise ValueError('a probe needs at least one read, e.g. ecx or [esp+8]')
    if len(texts) > MAX_READS:
        raise ValueError('at most %d probe reads (%d given)' % (MAX_READS, len(texts)))
    return [parse(t) for t in texts]


def label(spec):
    """The canonical text of a spec ("ecx", "[esp+0x8]", "word [ecx+0x14]")."""
    def inner(s):
        if 'reg' in s:
            return 'eip' if s['reg'] == 'pc' else s['reg']
        off = s['off']
        tail = '' if not off else ('+0x%X' % off if off > 0 else '-0x%X' % -off)
        return '[%s%s]' % (inner(s['mem']), tail)
    size = {1: 'byte ', 2: 'word ', 4: ''}[spec.get('size', 4)] if 'mem' in spec else ''
    return size + inner(spec)


def value_text(spec, v):
    """A read's value as text: registers in hex; memory as decimal (signed when its top bit is set) with the hex
    when it is large or negative; None (unreadable) as '?'."""
    if v is None:
        return '?'
    if 'reg' in spec:
        return '0x%08X' % v
    size = spec.get('size', 4)
    if v & _SIGNED[size]:
        return '%d (0x%X)' % (v - (_SIGNED[size] << 1), v)
    return str(v) if v < 0x10000 else '%d (0x%X)' % (v, v)


def hit_text(e, specs):
    """One probe hit as a line: '#i f<frame>  label=value ...'."""
    vals = e.get('reads') or []
    parts = ['%s=%s' % (label(s), value_text(s, vals[k] if k < len(vals) else None)) for k, s in enumerate(specs)]
    return '#%d f%d  %s' % (e.get('i', 0), e.get('frame', -1), '  '.join(parts))
