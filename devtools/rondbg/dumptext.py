"""dump.txt, the agent's view of an incident's dump (docs/debug-sessions.md "The memory dump"), read before game.dmp.

Namer names an address the way WinDbg does: `module!Function+0xN` for the game (rise_z.map) and the companion DLLs
(their maps in <game>\\sbl\\, rebased by the loaded base), `module+0xOFFSET` for every other module; owner() says
whose code it is (a plugin is a module under <game>\\plugins\\). find_objects() names the game objects the threads'
registers and stack slots point at (the first dword is a known vtable); compose() writes the text, a severe
Error::report's own stack (taken by hooks/you-play.js at the report) first.
"""
import bisect
import ctypes
import os
import struct
from ctypes import wintypes as wt
from pathlib import PureWindowsPath

EXE = 'riseofnations.exe'
FUNC_SPAN = 0x20000                     # past this far from the last map symbol an address is named module+offset
STACK_SLOTS = 32                        # dwords from each thread's esp looked at for objects
OBJECTS_PER_THREAD = 8
OBJECTS_MAX = 48
OBJECT_BYTES = 64                       # each named object's bytes kept in game.dmp
TIMELINE_LINES = 20
REG_ORDER = ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp', 'esp', 'eip')
CODES = {0xC0000005: 'access violation', 0xC0000094: 'integer divide by zero', 0xC00000FD: 'stack overflow',
         0xC000001D: 'illegal instruction', 0xC0000096: 'privileged instruction', 0x80000003: 'breakpoint',
         0xC0000409: 'stack buffer overrun (fail fast)', 0xC0000374: 'heap corruption', 0xE06D7363: 'C++ exception',
         0xC000008E: 'float divide by zero', 0xC0000090: 'float invalid operation', 0x80000001: 'guard page',
         0xC0000006: 'in-page error', 0xC0000417: 'invalid CRT parameter'}


def _int(v):
    """An int from an int, a decimal string or a '0x' hex string."""
    if isinstance(v, str):
        return int(v, 16) if v.lower().startswith('0x') else int(v)
    return int(v)


def code_text(code):
    """An exception code with its name: '0xC0000005 (access violation)'."""
    return '0x%08X (%s)' % (code, CODES.get(code, 'unknown code'))


class Namer:
    """Names addresses in the game process. symbols: the game's map (rise_z.map); maps: {module file name: map} for
    the companion DLLs; modules: the loaded modules [{name, base, size, path}] (a row that does not parse is left
    out)."""

    def __init__(self, symbols, maps: dict, modules: list[dict]):
        self.sym = symbols
        self.maps = {k.lower(): v for k, v in (maps or {}).items()}
        mods = []
        for m in modules or []:
            try:
                mods.append({'name': str(m['name']), 'base': _int(m['base']), 'size': _int(m['size']),
                             'path': str(m.get('path') or m['name'])})
            except (KeyError, TypeError, ValueError):
                continue
        self.modules = sorted(mods, key=lambda m: m['base'])
        self._bases = [m['base'] for m in self.modules]
        exe = [m for m in self.modules if m['name'].lower() == EXE] or \
            [m for m in self.modules if m['name'].lower().endswith('.exe')]
        self.exe = exe[0] if exe else None
        self.game_dir = str(PureWindowsPath(self.exe['path']).parent) if self.exe else None
        self._plugins = (self.game_dir.lower().rstrip('\\') + '\\plugins\\') if self.game_dir else None
        root = os.environ.get('SystemRoot') or 'C:\\Windows'
        self._system = root.lower().rstrip('\\') + '\\'

    def module_at(self, va):
        """The loaded module that holds va, or None."""
        i = bisect.bisect_right(self._bases, va) - 1
        if i >= 0:
            m = self.modules[i]
            if va < m['base'] + m['size']:
                return m
        return None

    def _map_of(self, m):
        """The symbol map of module m: the game's for the exe, a companion DLL's, or None."""
        if m is self.exe:
            return self.sym
        return self.maps.get(m['name'].lower())

    def owner(self, va) -> str:
        """Whose code va is: 'game', 'companion' (a DLL with a map), 'plugin' (under <game>\\plugins\\), 'system'
        (under the Windows folder) or '?'."""
        m = self.module_at(va)
        if m is None:
            return '?'
        if m is self.exe:
            return 'game'
        if m['name'].lower() in self.maps:
            return 'companion'
        path = m['path'].lower()
        if self._plugins and path.startswith(self._plugins):
            return 'plugin'
        if path.startswith(self._system):
            return 'system'
        return '?'

    def name(self, va) -> str:
        """va as WinDbg names it: module!Function+0xN within FUNC_SPAN of a map symbol, else module+0xOFFSET, or the
        bare address outside every module."""
        m = self.module_at(va)
        if m is None:
            return '0x%08X' % va
        stem = m['name'].rsplit('.', 1)[0] if '.' in m['name'] else m['name']
        sym = self._map_of(m)
        if sym is not None:
            mva = va - m['base'] + getattr(sym, 'base', 0x400000)
            f = sym.func_at(mva)
            if f and 0 <= mva - f[0] < FUNC_SPAN:
                off = mva - f[0]
                return '%s!%s%s' % (stem, f[1], '+0x%X' % off if off else '')
        return '%s+0x%X' % (stem, va - m['base'])

    def frame(self, va) -> str:
        """A frame's text: the name, marked [plugin] when it is a plugin's code."""
        return self.name(va) + (' [plugin]' if self.owner(va) == 'plugin' else '')

    def vtable_class(self, value) -> str | None:
        """The class whose vtable is at value (a dword read from memory), when value is in the game's exe."""
        exe = self.exe
        if exe is None or self.sym is None or not exe['base'] <= value < exe['base'] + exe['size']:
            return None
        return self.sym.vtable_class(value - self.exe['base'] + getattr(self.sym, 'base', 0x400000))


def find_objects(threads: list, read, namer: Namer) -> tuple[list[str], list[tuple[int, int]]]:
    """The game objects the threads point at: each register and the first STACK_SLOTS stack dwords whose value
    points at a dword that is a known vtable. Returns the lines (`thread 1234 ECX 0x0A1B2C30 -> Unit`) and the
    (address, OBJECT_BYTES) regions for game.dmp. read(addr, n) gives bytes or None."""
    lines, regions, seen = [], [], set()
    for thread in threads:
        if len(regions) >= OBJECTS_MAX:
            break
        candidates = [(r.upper(), _int(v)) for r, v in (thread.get('regs') or {}).items() if r not in ('eip', 'esp')]
        sp = thread.get('sp')
        if sp is not None:
            raw = read(_int(sp), STACK_SLOTS * 4)
            if raw:
                candidates += [('[esp+0x%X]' % (4 * i), v)
                               for i, v in enumerate(struct.unpack('<%dI' % STACK_SLOTS, raw))]
        found = 0                       # objects named for this thread
        for where, v in candidates:
            if found >= OBJECTS_PER_THREAD or len(regions) >= OBJECTS_MAX:
                break
            if v < 0x10000 or v & 3:    # no object there: in the first 64 KB, or not dword-aligned
                continue
            raw = read(v, 4)
            if not raw:
                continue
            cls = namer.vtable_class(struct.unpack('<I', raw)[0])
            if not cls:
                continue
            lines.append('thread %s %s 0x%08X -> %s' % (thread.get('id'), where, v, cls))
            found += 1
            if v not in seen:
                seen.add(v)
                regions.append((v, OBJECT_BYTES))
    return lines, regions


def _after_call(read, va) -> bool:
    """Whether the bytes before va end in an x86 call: E8 rel32, or FF /2 (register, [reg], disp8, SIB, disp32)."""
    b = read(va - 7, 7)
    if not b:
        return False
    if b[2] == 0xE8:
        return True
    return any(b[7 - k] == 0xFF and (b[8 - k] & 0x38) == 0x10 for k in (2, 3, 4, 6, 7))


def scan_frames(read, esp: int, eip: int, namer: Namer, max_frames=48, span=0x4000) -> list[int]:
    """A fuzzy stack of a thread known only by its registers (the crash's faulting thread, from the exception's
    context): eip, then each stack dword from esp up that points into a module just after a call instruction."""
    out = [eip]
    raw = read(esp, span)
    while raw is None and span > 0x100:         # the stack's top may be nearer than span
        span //= 2
        raw = read(esp, span)
    if not raw:
        return out
    for (v,) in struct.iter_unpack('<I', raw[:len(raw) // 4 * 4]):
        if len(out) >= max_frames:
            break
        if namer.module_at(v) is not None and _after_call(read, v):
            out.append(v)
    return out


# -- module facts (version, time stamp) from the file on disk -------------------------------------------------------
_facts = {}
_ver = ctypes.WinDLL('version')
_ver.GetFileVersionInfoSizeW.restype = wt.DWORD
_ver.GetFileVersionInfoSizeW.argtypes = [wt.LPCWSTR, ctypes.c_void_p]
_ver.GetFileVersionInfoW.restype = wt.BOOL
_ver.GetFileVersionInfoW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p]
_ver.VerQueryValueW.restype = wt.BOOL
_ver.VerQueryValueW.argtypes = [ctypes.c_void_p, wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                ctypes.POINTER(wt.UINT)]


def file_facts(path) -> tuple[str | None, int | None]:
    """(file version 'a.b.c.d', PE time stamp) of a module's file; None where not known."""
    if path in _facts:
        return _facts[path]
    version = stamp = None
    try:
        with open(path, 'rb') as f:
            head = f.read(4096)
        if head[:2] == b'MZ':
            pe = struct.unpack_from('<I', head, 0x3C)[0]
            if head[pe:pe + 4] == b'PE\0\0':
                stamp = struct.unpack_from('<I', head, pe + 8)[0]
    except (OSError, struct.error):
        pass
    try:
        size = _ver.GetFileVersionInfoSizeW(str(path), None)
        if size:
            buf = ctypes.create_string_buffer(size)
            info, info_len = ctypes.c_void_p(), wt.UINT()
            # the root block is VS_FIXEDFILEINFO (52 bytes): dwFileVersionMS and dwFileVersionLS at +8
            if _ver.GetFileVersionInfoW(str(path), 0, size, buf) and \
                    _ver.VerQueryValueW(buf, '\\', ctypes.byref(info), ctypes.byref(info_len)) and info_len.value >= 52:
                high, low = struct.unpack_from('<II', ctypes.string_at(info.value, 52), 8)
                version = '%d.%d.%d.%d' % (high >> 16, high & 0xFFFF, low >> 16, low & 0xFFFF)
    except OSError:
        pass
    _facts[path] = (version, stamp)
    return version, stamp


# -- the text ---------------------------------------------------------------------------------------------------------
def _regs_lines(regs):
    """The registers in REG_ORDER, six to a line ('eax=0040ABCD ...'); [] without any."""
    have = [(r, _int(regs[r])) for r in REG_ORDER if r in regs]
    if not have:
        return []
    parts = ['%s=%08X' % (r, v) for r, v in have]
    return ['  ' + ' '.join(parts[:6])] + (['  ' + ' '.join(parts[6:])] if parts[6:] else [])


def _order(threads, exception):
    """The threads in dump.txt's order: the faulting thread, the game thread, then the rest by id."""
    fault = exception.get('thread_id') if exception else None

    def sort_key(t):
        return (0 if fault is not None and t.get('id') == fault else 1 if t.get('main') else 2, t.get('id') or 0)
    return sorted(threads, key=sort_key)


def _report_lines(report, namer):
    """The section of a severe Error::report: the reporting thread as hooks/you-play.js read it at the report (its
    registers, frames and the objects its registers point at), before the box was answered and the thread moved on."""
    level = {2: 'ERROR', 3: 'FATAL'}.get(report.get('level'), 'level %s' % report.get('level'))
    L = ['%s report on thread %s: %s' % (level, report.get('thread_id', 'not known'), report.get('text') or ''),
         '(taken when the game raised it; the Threads below are from the dump, a moment later)']
    L += _regs_lines(report.get('regs') or {})
    frames = [_int(f) for f in (report.get('frames') or [])]
    if not frames:
        L.append('  (no frames)')
    for i, va in enumerate(frames):
        L.append('  #%02d 0x%08X %s' % (i, va, namer.frame(va)))
    L += ['Objects its registers point at:']
    L += ['  ' + ln for ln in report.get('objects') or []] or ['  none found']
    return L


def compose(*, exception: dict | None, threads: list, modules: list, namer: Namer, state_lines: list[str],
            objects: list[str], note: str | None, report: dict | None = None) -> str:
    """dump.txt's text (CRLF): how to open game.dmp, then the report's stack (a severe Error::report), the
    exception, every thread's registers and named frames, the plugin frames, the objects (find_objects' lines), the
    game state, and the modules with their file versions. exception: {code, address, params, thread_id, record,
    context} or None (not a crash); note: why something is missing, or None."""
    game_dir = namer.game_dir or '<game>'
    L = ['dump.txt: the debugger\'s view of the game at this incident (read this before game.dmp).',
         '',
         'game.dmp is a small minidump written by the 64-bit debugger of the 32-bit game. Open it in WinDbg (or cdb)',
         'with the game\'s symbols (rise.pdb and the companion DLLs\' .pdb files):',
         '  .sympath %s\\sbl' % game_dir,
         '  .effmach x86        (the game\'s own 32-bit view of the dump; without it the stacks are WOW64\'s)',
         '  .reload',
         '  ~*k                 (every thread\'s stack)']
    if exception and exception.get('record') is not None and exception.get('context') is not None:
        L.append('  .exr 0x%08X; .cxr 0x%08X; k   (the crash: its record, then the faulting stack)'
                 % (_int(exception['record']), _int(exception['context'])))
    if note:
        L += ['', 'Note: ' + note]

    if report:
        L += ['', '== Stack at the report ==']
        L += _report_lines(report, namer)

    L += ['', '== Exception ==']
    if not exception:
        L.append('none (not a crash: the threads as they were when the incident was seen)')
    else:
        code, addr = exception.get('code'), exception.get('address')
        L.append('code: %s' % (code_text(_int(code)) if code is not None else 'not known'))
        if code is not None and _int(code) == 0xC0000005 and len(exception.get('params') or []) >= 2:
            p = [_int(x) for x in exception['params']]
            how = {0: 'read', 1: 'write', 8: 'execute'}.get(p[0], 'access %d' % p[0])
            L.append('access: %s at 0x%08X' % (how, p[1]))
        if addr is not None:
            a = _int(addr)
            L.append('at: 0x%08X %s (%s)' % (a, namer.frame(a), namer.owner(a)))
        L.append('thread: %s' % exception.get('thread_id', 'not known'))

    fault = exception.get('thread_id') if exception else None
    L += ['', '== Threads ==']
    if not threads:
        L.append('no threads were read' + (' (see the note above)' if note else ''))
    plugin_rows = []
    for t in _order(threads, exception):
        tid = t.get('id')
        what = ' (faulting)' if fault is not None and tid == fault else ' (game thread)' if t.get('main') else ''
        L += ['', 'Thread %s%s' % (tid, what)]
        L += _regs_lines(t.get('regs') or {})
        frames = [_int(f) for f in (t.get('frames') or [])]
        if not frames:
            L.append('  (no frames)')
        in_plugins = []                 # this thread's frames in a plugin: '#NN module'
        for i, va in enumerate(frames):
            L.append('  #%02d 0x%08X %s' % (i, va, namer.frame(va)))
            if namer.owner(va) == 'plugin':
                m = namer.module_at(va)
                in_plugins.append('#%02d %s' % (i, m['name'] if m else '?'))
        if in_plugins:
            plugin_rows.append('thread %s%s: %s' % (tid, what, ', '.join(in_plugins)))

    L += ['', '== Plugin frames ==']
    L += plugin_rows or ['none: no thread has a frame in a plugin (a module under %s\\plugins\\)' % game_dir]

    L += ['', '== Objects ==']
    L += objects or ['none found (no register or stack slot pointed at an object with a known vtable)']

    L += ['', '== Game state ==']
    L += state_lines or ['not read']

    L += ['', '== Modules ==']
    if not namer.modules:
        L.append('not read')
    for m in namer.modules:
        version, stamp = file_facts(m['path'])
        L.append('0x%08X-0x%08X %-24s %-9s version %-15s stamp %s  %s'
                 % (m['base'], m['base'] + m['size'], m['name'], namer.owner(m['base']), version or '-',
                    '%08X' % stamp if stamp is not None else '-', m['path']))
    return '\r\n'.join(L) + '\r\n'
