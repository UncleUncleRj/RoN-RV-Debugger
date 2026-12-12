"""The small minidump of a debug session's incident (docs/debug-sessions.md "The memory dump").

write() runs dbghelp's MiniDumpWriteDump from the engine (64-bit) on the game (32-bit, under WOW64): threads and their
stacks, the memory they point at, the modules (unloaded ones too), the thread and process data, plus the extra
regions the caller names (the objects dump.txt reads) through the callback's MemoryCallback. A 64-bit writer makes an
x64 dump of a WOW64 process: WinDbg shows the game's own (x86) view after `.effmach x86`.

At a crash the faulting thread's EXCEPTION_POINTERS are the game's (32-bit). The 64-bit dbghelp reads client
pointers in its own (64-bit) layout, so ClientPointers=TRUE with the game's own structures fails
(ERROR_NOACCESS); write() reads the 32-bit record and context itself and hands dbghelp a 64-bit copy
(ClientPointers=FALSE): the exception stream has the code, the address and the registers (an AMD64 CONTEXT with the
x86 values, cs 0x23). The x86 EXCEPTION_POINTERS, EXCEPTION_RECORD and CONTEXT and the faulting stack are added as
memory regions, so `.effmach x86` then `.cxr <ContextRecord>` gives the faulting thread's x86 stack.

The process readers beside it work without the game's help (a hung or dying game): read() through ReadProcessMemory,
native_threads() through Wow64GetThreadContext, native_modules() through a Toolhelp snapshot of the 32-bit modules.
"""
import ctypes
import os
import struct
import threading
from ctypes import wintypes as wt
from pathlib import Path

# MINIDUMP_TYPE: MiniDumpNormal | WithIndirectlyReferencedMemory | WithUnloadedModules | WithProcessThreadData |
# WithThreadInfo
DUMP_TYPE = 0x0000 | 0x0040 | 0x0020 | 0x0100 | 0x1000
MEMORY_CALLBACK = 5                     # MINIDUMP_CALLBACK_TYPE MemoryCallback
READ_MEMORY_FAILURE_CALLBACK = 14       # ReadMemoryFailureCallback: an unreadable region is left out, not fatal

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
THREAD_SUSPEND_RESUME = 0x0002
THREAD_GET_CONTEXT = 0x0008
THREAD_QUERY_INFORMATION = 0x0040
GENERIC_WRITE = 0x40000000
CREATE_ALWAYS = 2
FILE_ATTRIBUTE_NORMAL = 0x80
INVALID_HANDLE = wt.HANDLE(-1).value
TH32CS_SNAPTHREAD = 0x4
TH32CS_SNAPMODULE = 0x8
TH32CS_SNAPMODULE32 = 0x10
WOW64_CONTEXT_CONTROL_INTEGER = 0x00010001 | 0x00010002
REGS = ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'eip', 'esp', 'ebp')
# WOW64_CONTEXT (the x86 CONTEXT, 0x2CC bytes): the integer and control registers' offsets
_CTX_OFF = {'edi': 0x9C, 'esi': 0xA0, 'ebx': 0xA4, 'edx': 0xA8, 'ecx': 0xAC, 'eax': 0xB0, 'ebp': 0xB4, 'eip': 0xB8,
            'esp': 0xC4}
_CTX_SIZE = 0x2CC

_k32 = ctypes.WinDLL('kernel32', use_last_error=True)
_dbghelp = ctypes.WinDLL('dbghelp', use_last_error=True)
_lock = threading.Lock()                # dbghelp is single-threaded


# dbghelp.h declares its minidump structures inside pshpack4.h: 4-byte packing on x64 too
class MINIDUMP_EXCEPTION_INFORMATION(ctypes.Structure):
    _layout_ = 'ms'
    _pack_ = 4
    _fields_ = [('ThreadId', wt.DWORD), ('ExceptionPointers', ctypes.c_void_p), ('ClientPointers', wt.BOOL)]


_CALLBACK = ctypes.WINFUNCTYPE(wt.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


class MINIDUMP_CALLBACK_INFORMATION(ctypes.Structure):
    _layout_ = 'ms'
    _pack_ = 4
    _fields_ = [('CallbackRoutine', _CALLBACK), ('CallbackParam', ctypes.c_void_p)]


class _CallbackInputHead(ctypes.Structure):     # MINIDUMP_CALLBACK_INPUT up to its union
    _layout_ = 'ms'
    _pack_ = 4
    _fields_ = [('ProcessId', wt.ULONG), ('ProcessHandle', wt.HANDLE), ('CallbackType', wt.ULONG)]


class _MemoryOutput(ctypes.Structure):          # MINIDUMP_CALLBACK_OUTPUT for MemoryCallback
    _layout_ = 'ms'
    _pack_ = 4
    _fields_ = [('MemoryBase', ctypes.c_uint64), ('MemorySize', wt.ULONG)]


class THREADENTRY32(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('cntUsage', wt.DWORD), ('th32ThreadID', wt.DWORD),
                ('th32OwnerProcessID', wt.DWORD), ('tpBasePri', wt.LONG), ('tpDeltaPri', wt.LONG),
                ('dwFlags', wt.DWORD)]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('th32ModuleID', wt.DWORD), ('th32ProcessID', wt.DWORD),
                ('GlblcntUsage', wt.DWORD), ('ProccntUsage', wt.DWORD), ('modBaseAddr', ctypes.c_void_p),
                ('modBaseSize', wt.DWORD), ('hModule', wt.HMODULE), ('szModule', wt.WCHAR * 256),
                ('szExePath', wt.WCHAR * 260)]


def _fn(dll, name, restype, argtypes):
    """The DLL's function `name` with its result and argument types set."""
    func = getattr(dll, name)
    func.restype, func.argtypes = restype, argtypes
    return func


_OpenProcess = _fn(_k32, 'OpenProcess', wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD])
_OpenThread = _fn(_k32, 'OpenThread', wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD])
_CloseHandle = _fn(_k32, 'CloseHandle', wt.BOOL, [wt.HANDLE])
_CreateFileW = _fn(_k32, 'CreateFileW', wt.HANDLE, [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD,
                                                    wt.DWORD, wt.HANDLE])
_ReadProcessMemory = _fn(_k32, 'ReadProcessMemory', wt.BOOL, [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                                              ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)])
_Snapshot = _fn(_k32, 'CreateToolhelp32Snapshot', wt.HANDLE, [wt.DWORD, wt.DWORD])
_Thread32First = _fn(_k32, 'Thread32First', wt.BOOL, [wt.HANDLE, ctypes.POINTER(THREADENTRY32)])
_Thread32Next = _fn(_k32, 'Thread32Next', wt.BOOL, [wt.HANDLE, ctypes.POINTER(THREADENTRY32)])
_Module32FirstW = _fn(_k32, 'Module32FirstW', wt.BOOL, [wt.HANDLE, ctypes.POINTER(MODULEENTRY32W)])
_Module32NextW = _fn(_k32, 'Module32NextW', wt.BOOL, [wt.HANDLE, ctypes.POINTER(MODULEENTRY32W)])
_SuspendThread = _fn(_k32, 'Wow64SuspendThread', wt.DWORD, [wt.HANDLE])
_ResumeThread = _fn(_k32, 'ResumeThread', wt.DWORD, [wt.HANDLE])
_Wow64GetThreadContext = _fn(_k32, 'Wow64GetThreadContext', wt.BOOL, [wt.HANDLE, ctypes.c_void_p])
_MiniDumpWriteDump = _fn(_dbghelp, 'MiniDumpWriteDump', wt.BOOL,
                         [wt.HANDLE, wt.DWORD, wt.HANDLE, wt.DWORD, ctypes.POINTER(MINIDUMP_EXCEPTION_INFORMATION),
                          ctypes.c_void_p, ctypes.POINTER(MINIDUMP_CALLBACK_INFORMATION)])


def _error(code=None):
    """OSError for a Win32 error; dbghelp leaves HRESULTs of Win32 errors (0x8007xxxx) as its last error."""
    code = ctypes.get_last_error() if code is None else code
    if code & 0xFFFF0000 == 0x80070000:
        code &= 0xFFFF
    return ctypes.WinError(code)


def _open_process(pid, access=PROCESS_QUERY_INFORMATION | PROCESS_VM_READ):
    """A handle to process pid with the given access; OSError when it cannot be opened."""
    handle = _OpenProcess(access, False, int(pid))
    if not handle:
        raise _error()
    return handle


class EXCEPTION_RECORD64(ctypes.Structure):     # EXCEPTION_RECORD in the writer's (64-bit) layout
    _fields_ = [('ExceptionCode', wt.DWORD), ('ExceptionFlags', wt.DWORD), ('ExceptionRecord', ctypes.c_void_p),
                ('ExceptionAddress', ctypes.c_void_p), ('NumberParameters', wt.DWORD),
                ('ExceptionInformation', ctypes.c_uint64 * 15)]


class EXCEPTION_POINTERS64(ctypes.Structure):
    _fields_ = [('ExceptionRecord', ctypes.c_void_p), ('ContextRecord', ctypes.c_void_p)]


AMD64_CONTEXT_SIZE = 0x4D0
# AMD64 CONTEXT offsets: ContextFlags, SegCs, SegSs, EFlags, the integer registers and Rip
_AMD64 = {'flags': 0x30, 'cs': 0x38, 'ss': 0x42, 'eflags': 0x44, 'eax': 0x78, 'ecx': 0x80, 'edx': 0x88, 'ebx': 0x90,
          'esp': 0x98, 'ebp': 0xA0, 'esi': 0xA8, 'edi': 0xB0, 'eip': 0xF8}
EXCEPTION_RECORD32_SIZE = 0x50
STACK_KEEP = 0x4000                     # the faulting thread's x86 stack kept from its esp up (4 KB regions)


def exception32(read, ptrs: int) -> dict:
    """The game's 32-bit EXCEPTION_POINTERS at ptrs, read with read(addr, n): {record, context (addresses), code,
    flags, address, params, regs}. Raises OSError when a part is not readable."""
    raw = read(ptrs, 8)
    if raw is None:
        raise OSError('EXCEPTION_POINTERS at 0x%X not readable' % ptrs)
    rec_at, ctx_at = struct.unpack('<II', raw)
    rec, ctx = read(rec_at, EXCEPTION_RECORD32_SIZE), read(ctx_at, _CTX_SIZE)
    if rec is None or ctx is None:
        what, at = ('record', rec_at) if rec is None else ('context', ctx_at)
        raise OSError('the exception %s at 0x%X not readable' % (what, at))
    code, flags, _inner, address, n = struct.unpack_from('<IIIII', rec)
    params = list(struct.unpack_from('<15I', rec, 20))[:min(n, 15)]
    regs = {r: struct.unpack_from('<I', ctx, off)[0] for r, off in _CTX_OFF.items()}
    return {'record': rec_at, 'context': ctx_at, 'code': code, 'flags': flags, 'address': address, 'params': params,
            'regs': regs, 'eflags': struct.unpack_from('<I', ctx, 0xC0)[0]}


def _exception_copy(process, ptrs):
    """The 64-bit copy of the game's exception for MiniDumpWriteDump (kept alive by the caller), and the regions of
    the game's own x86 structures and faulting stack."""
    exc = exception32(lambda a, n: read(0, a, n, handle=process), ptrs)
    rec = EXCEPTION_RECORD64(exc['code'], exc['flags'], None, exc['address'] or None, len(exc['params']))
    for i, v in enumerate(exc['params']):
        rec.ExceptionInformation[i] = v
    ctx = ctypes.create_string_buffer(AMD64_CONTEXT_SIZE)
    struct.pack_into('<I', ctx, _AMD64['flags'], 0x00100003)        # CONTEXT_AMD64 | CONTROL | INTEGER
    struct.pack_into('<HH', ctx, _AMD64['cs'], 0x23, 0)               # the WOW64 32-bit code segment
    struct.pack_into('<H', ctx, _AMD64['ss'], 0x2B)
    struct.pack_into('<I', ctx, _AMD64['eflags'], exc['eflags'])
    for r, v in exc['regs'].items():
        struct.pack_into('<Q', ctx, _AMD64[r], v)
    pointers = EXCEPTION_POINTERS64(ctypes.addressof(rec), ctypes.addressof(ctx))
    esp = exc['regs']['esp'] & ~0xFFF
    regions = [(ptrs, 8), (exc['record'], EXCEPTION_RECORD32_SIZE), (exc['context'], _CTX_SIZE)]
    regions += [(esp + off, 0x1000) for off in range(0, STACK_KEEP, 0x1000)]
    return (pointers, rec, ctx), regions


def write(pid: int, path: Path, *, crash: dict | None = None, extra=(), notes: list | None = None) -> int:
    """Write the small minidump of process pid to path; return its size in bytes. crash: {thread_id, exception_ptrs}
    (the faulting thread and its EXCEPTION_POINTERS in the game) for the dump's exception stream (module docstring:
    a 64-bit copy); extra: (address, size) regions added through the MemoryCallback (an unreadable one is left out);
    notes gets what was left out. Raises OSError (the Win32 error); no file is left behind then."""
    path = Path(path)
    part = path.with_name(path.name + '.part')
    regions = [(int(a), int(n)) for a, n in extra if int(n) > 0]
    process = _open_process(pid)
    dump_file = None
    try:
        dump_file = _CreateFileW(str(part), GENERIC_WRITE, 0, None, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, None)
        if dump_file == INVALID_HANDLE or not dump_file:
            dump_file = None
            raise _error()
        exception_info, keep = None, None
        if crash:
            try:
                keep, more = _exception_copy(process, int(crash['exception_ptrs']))
                exception_info = MINIDUMP_EXCEPTION_INFORMATION(int(crash['thread_id']), ctypes.addressof(keep[0]),
                                                                False)
                regions += more
            except OSError as e:
                if notes is not None:
                    notes.append('no exception record in the dump (%s)' % e)
        pending = list(regions)             # the regions MemoryCallback has still to hand dbghelp, one per call

        def callback(_param, inp, out):
            try:
                kind = ctypes.cast(inp, ctypes.POINTER(_CallbackInputHead)).contents.CallbackType
                if kind == MEMORY_CALLBACK:
                    if not pending:
                        return False
                    base, size = pending.pop(0)
                    output = ctypes.cast(out, ctypes.POINTER(_MemoryOutput)).contents
                    output.MemoryBase, output.MemorySize = base, size
                    return True
                if kind == READ_MEMORY_FAILURE_CALLBACK:
                    ctypes.cast(out, ctypes.POINTER(ctypes.c_long)).contents.value = 0     # S_OK: go on
                    return True
                return True
            except Exception:           # never let an exception cross dbghelp
                return False

        callback_ptr = _CALLBACK(callback)
        info = MINIDUMP_CALLBACK_INFORMATION(callback_ptr, None)
        with _lock:
            ok = _MiniDumpWriteDump(process, int(pid), dump_file, DUMP_TYPE,
                                    ctypes.byref(exception_info) if exception_info else None, None,
                                    ctypes.byref(info))
            err = ctypes.get_last_error()
        if not ok:
            raise _error(err)
        _CloseHandle(dump_file)
        dump_file = None
        os.replace(part, path)
        return path.stat().st_size
    except BaseException:
        if dump_file is not None:
            _CloseHandle(dump_file)
            dump_file = None
        try:
            part.unlink()
        except OSError:
            pass
        raise
    finally:
        if dump_file is not None:
            _CloseHandle(dump_file)
        _CloseHandle(process)


def read(pid: int, addr: int, n: int, handle=None) -> bytes | None:
    """n bytes of process pid at addr, or None when they are not all readable."""
    h = handle or _open_process(pid, PROCESS_VM_READ)
    try:
        buf = ctypes.create_string_buffer(n)
        got = ctypes.c_size_t(0)
        if not _ReadProcessMemory(h, ctypes.c_void_p(int(addr)), buf, n, ctypes.byref(got)) or got.value != n:
            return None
        return buf.raw
    finally:
        if handle is None:
            _CloseHandle(h)


class Reader:
    """read() with one process handle kept open (many small reads); a context manager."""
    def __init__(self, pid):
        self.pid = pid
        self.h = _open_process(pid, PROCESS_VM_READ)

    def __call__(self, addr, n):
        """n bytes at addr, or None (also for no address, a null one or one past 32 bits)."""
        if addr is None or addr <= 0 or addr >= 1 << 32:
            return None
        return read(self.pid, addr, n, handle=self.h)

    def close(self):
        if self.h:
            _CloseHandle(self.h)
            self.h = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _thread_ids(pid):
    """The ids of process pid's threads, from a Toolhelp snapshot of every thread in the system."""
    snap = _Snapshot(TH32CS_SNAPTHREAD, 0)
    if snap == INVALID_HANDLE:
        raise _error()
    out = []
    try:
        entry = THREADENTRY32()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _Thread32First(snap, ctypes.byref(entry))
        while ok:
            if entry.th32OwnerProcessID == int(pid):
                out.append(entry.th32ThreadID)
            ok = _Thread32Next(snap, ctypes.byref(entry))
    finally:
        _CloseHandle(snap)
    return out


def native_threads(pid: int) -> list[dict]:
    """The game's threads as threads() gives them, read from outside (the game did not answer): each thread's x86
    registers by Wow64GetThreadContext (suspended for the read), its frames only eip."""
    out = []
    for tid in _thread_ids(pid):
        thread = _OpenThread(THREAD_GET_CONTEXT | THREAD_SUSPEND_RESUME | THREAD_QUERY_INFORMATION, False, tid)
        if not thread:
            continue
        try:
            ctx = ctypes.create_string_buffer(_CTX_SIZE)
            ctypes.c_uint32.from_buffer(ctx, 0).value = WOW64_CONTEXT_CONTROL_INTEGER
            suspended = _SuspendThread(thread) != 0xFFFFFFFF
            try:
                ok = _Wow64GetThreadContext(thread, ctx)
            finally:
                if suspended:
                    _ResumeThread(thread)
            if not ok:
                continue
            regs = {r: ctypes.c_uint32.from_buffer(ctx, off).value for r, off in _CTX_OFF.items()}
            out.append({'id': tid, 'pc': regs['eip'], 'sp': regs['esp'], 'regs': regs, 'frames': [regs['eip']]})
        finally:
            _CloseHandle(thread)
    return out


def native_modules(pid: int) -> list[dict]:
    """The game's 32-bit modules, as threads() gives them: [{name, base, size, path}]."""
    for _ in range(5):          # a module list changing under the snapshot: ERROR_PARTIAL_COPY or ERROR_BAD_LENGTH
        snap = _Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, int(pid))
        if snap != INVALID_HANDLE:
            break
        err = ctypes.get_last_error()
        if err not in (299, 24):
            raise _error(err)
    else:
        raise _error(err)
    out = []
    try:
        entry = MODULEENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _Module32FirstW(snap, ctypes.byref(entry))
        while ok:
            base = entry.modBaseAddr or 0
            # the WOW64 process's own (32-bit) modules, once (the exe is in the 64-bit list too); not the 64-bit ntdll
            # and wow64 DLLs
            if base < 1 << 32 and all(m['base'] != base for m in out):
                out.append({'name': entry.szModule, 'base': base, 'size': entry.modBaseSize, 'path': entry.szExePath})
            ok = _Module32NextW(snap, ctypes.byref(entry))
    finally:
        _CloseHandle(snap)
    return out
