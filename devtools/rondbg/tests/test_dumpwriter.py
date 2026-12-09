"""game.dmp: the small minidump the 64-bit engine writes of a 32-bit process (docs/debug-sessions.md "The memory
dump"). The tests dump a 32-bit child (SysWOW64's cmd.exe waiting in `pause`), never the game."""
import ctypes
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from ctypes import wintypes as wt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import dumpwriter  # noqa: E402

CMD32 = r'C:\Windows\SysWOW64\cmd.exe'
THREAD_LIST, MODULE_LIST, MEMORY_LIST, EXCEPTION, MEMORY64_LIST = 3, 4, 5, 6, 9

_k32 = ctypes.WinDLL('kernel32', use_last_error=True)
_k32.OpenProcess.restype = wt.HANDLE
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.VirtualAllocEx.restype = ctypes.c_void_p
_k32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
_k32.WriteProcessMemory.restype = wt.BOOL
_k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
_k32.CloseHandle.argtypes = [wt.HANDLE]


def streams(data):
    """{stream type: (size, rva)} of a minidump's stream directory."""
    sig, _ver, n, rva = struct.unpack_from('<4sIII', data)
    assert sig == b'MDMP'
    out = {}
    for i in range(n):
        t, size, r = struct.unpack_from('<III', data, rva + 12 * i)
        out.setdefault(t, (size, r))
    return out


def memory_at(data, addr, n):
    """n bytes at addr from the dump's MemoryListStream or Memory64ListStream, or None."""
    st = streams(data)
    if MEMORY_LIST in st:
        r = st[MEMORY_LIST][1]
        for i in range(struct.unpack_from('<I', data, r)[0]):
            start, size, rva = struct.unpack_from('<QII', data, r + 4 + 16 * i)
            if start <= addr and addr + n <= start + size:
                return data[rva + addr - start:rva + addr - start + n]
    if MEMORY64_LIST in st:
        r = st[MEMORY64_LIST][1]
        count, rva = struct.unpack_from('<QQ', data, r)
        for i in range(count):
            start, size = struct.unpack_from('<QQ', data, r + 16 + 16 * i)
            if start <= addr and addr + n <= start + size:
                return data[rva + addr - start:rva + addr - start + n]
            rva += size
    return None


class Child:
    """A hidden 32-bit cmd.exe waiting in `pause`, with a page of our own in it."""
    def __init__(self, tc):
        self.p = subprocess.Popen([CMD32, '/c', 'pause'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, creationflags=0x08000000)    # CREATE_NO_WINDOW
        tc.addCleanup(self.close)
        self.pid = self.p.pid
        self.h = _k32.OpenProcess(0x1F0FFF, False, self.pid)
        end = time.time() + 10
        while time.time() < end:            # loaded far enough for a dump (kernel32 is in)
            try:
                if 'kernel32.dll' in [m['name'].lower() for m in dumpwriter.native_modules(self.pid)]:
                    break
            except OSError:         # the module list changing under the snapshot (still loading)
                pass
            time.sleep(0.05)
        self.page = _k32.VirtualAllocEx(self.h, None, 0x1000, 0x3000, 0x04)    # MEM_COMMIT|RESERVE, READWRITE

    def put(self, addr, data):
        b = ctypes.create_string_buffer(bytes(data), len(data))
        assert _k32.WriteProcessMemory(self.h, ctypes.c_void_p(addr), b, len(data), None)

    def close(self):
        if self.h:
            _k32.CloseHandle(self.h)
            self.h = None
        self.p.kill()
        self.p.wait(10)
        self.p.stdin.close()


class DumpWriterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='dumpwriter-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_dumps_a_32bit_process(self):
        c = Child(self)
        path = self.tmp / 'game.dmp'
        n = dumpwriter.write(c.pid, path)
        data = path.read_bytes()
        self.assertEqual(n, len(data))
        self.assertEqual(data[:4], b'MDMP')
        st = streams(data)
        self.assertIn(THREAD_LIST, st)
        self.assertIn(MODULE_LIST, st)
        self.assertNotIn(EXCEPTION, st)                         # no crash given
        self.assertLess(n, 50 * 2 ** 20)
        self.assertEqual([p.name for p in self.tmp.iterdir()], ['game.dmp'])     # no part file left

    def test_extra_region_included(self):
        c = Child(self)
        marker = b'RVDBG-OBJECT-' + bytes(range(51))
        c.put(c.page + 0x40, marker)
        extra = self.tmp / 'extra.dmp'
        # (no control dump without the region: a stale stack value pointing into the new page makes dbghelp keep it
        # as indirectly referenced memory now and then)
        dumpwriter.write(c.pid, extra, extra=[(c.page + 0x40, 64), (0x10, 64)])     # the second is unreadable
        self.assertEqual(memory_at(extra.read_bytes(), c.page + 0x40, 64), marker)

    def test_unicode_path(self):
        c = Child(self)
        folder = self.tmp / 'Usuário' / 'incidents' / '01-03.07-crash ação'
        folder.mkdir(parents=True)
        n = dumpwriter.write(c.pid, folder / 'game.dmp')
        self.assertEqual((folder / 'game.dmp').stat().st_size, n)
        self.assertEqual((folder / 'game.dmp').read_bytes()[:4], b'MDMP')

    def test_bad_pid_raises(self):
        path = self.tmp / 'game.dmp'
        with self.assertRaises(OSError) as cm:
            dumpwriter.write(0xFFFFFFF0, path)
        self.assertIsNotNone(cm.exception.winerror)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_crash_record_from_32bit_pointers(self):
        # the game's EXCEPTION_POINTERS are 32-bit; the dump's exception stream gets the code, address, parameters and
        # registers, and the x86 record and context stay in the dump's memory for `.exr` / `.cxr`
        c = Child(self)
        ptrs, rec, ctx = c.page, c.page + 0x100, c.page + 0x400
        tid = dumpwriter.native_threads(c.pid)[0]['id']
        c.put(rec, struct.pack('<5I15I', 0xC0000005, 0, 0, 0x00401234, 2, 1, 0xDEADBEEF, *[0] * 13))
        context = bytearray(0x2CC)
        for off, v in ((0, 0x10007), (0xAC, 0x0A1B2C30), (0xB4, 0x0019FF40), (0xB8, 0x00401234), (0xC4, 0x0019FF00)):
            struct.pack_into('<I', context, off, v)
        c.put(ctx, context)
        c.put(ptrs, struct.pack('<II', rec, ctx))
        path = self.tmp / 'game.dmp'
        notes = []
        dumpwriter.write(c.pid, path, crash={'thread_id': tid, 'exception_ptrs': ptrs}, notes=notes)
        self.assertEqual(notes, [])
        data = path.read_bytes()
        r = streams(data)[EXCEPTION][1]
        got_tid, _al, code, _fl, _inner, addr, nparams, _u = struct.unpack_from('<IIIIQQII', data, r)
        info = struct.unpack_from('<2Q', data, r + 40)
        self.assertEqual((got_tid, code, addr, nparams, info), (tid, 0xC0000005, 0x401234, 2, (1, 0xDEADBEEF)))
        csize, crva = struct.unpack_from('<II', data, r + 160)
        self.assertEqual(csize, dumpwriter.AMD64_CONTEXT_SIZE)
        rip, rcx, cs = (struct.unpack_from('<Q', data, crva + 0xF8)[0], struct.unpack_from('<Q', data, crva + 0x80)[0],
                        struct.unpack_from('<H', data, crva + 0x38)[0])
        self.assertEqual((rip, rcx, cs), (0x401234, 0x0A1B2C30, 0x23))
        self.assertEqual(memory_at(data, ptrs, 8), struct.pack('<II', rec, ctx))
        self.assertEqual(memory_at(data, ctx, 0x2CC), bytes(context))

    def test_crash_pointers_unreadable_still_dumps(self):
        c = Child(self)
        notes = []
        path = self.tmp / 'game.dmp'
        dumpwriter.write(c.pid, path, crash={'thread_id': 1, 'exception_ptrs': 0x10}, notes=notes)
        self.assertNotIn(EXCEPTION, streams(path.read_bytes()))
        self.assertEqual(len(notes), 1)
        self.assertIn('no exception record', notes[0])

    def test_native_threads_and_modules(self):
        # the readers for a game that does not answer: x86 registers and 32-bit modules from outside
        c = Child(self)
        mods = dumpwriter.native_modules(c.pid)
        cmd = [m for m in mods if m['name'].lower() == 'cmd.exe']
        self.assertEqual(len(cmd), 1)
        self.assertLess(cmd[0]['base'], 1 << 32)
        threads = dumpwriter.native_threads(c.pid)
        self.assertTrue(threads)
        t = threads[0]
        self.assertEqual(t['frames'], [t['regs']['eip']])
        self.assertTrue(any(m['base'] <= t['regs']['eip'] < m['base'] + m['size'] for m in mods))
        self.assertLess(t['regs']['esp'], 1 << 32)
        self.assertEqual(dumpwriter.read(c.pid, cmd[0]['base'], 2), b'MZ')


if __name__ == '__main__':
    unittest.main()
