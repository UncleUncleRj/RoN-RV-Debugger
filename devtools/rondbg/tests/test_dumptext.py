"""dump.txt: the names of frames (the game's and the companion DLLs' maps, plugins as module+offset), the header that
tells how to open game.dmp, the objects the threads point at, and a dump whose threads could not be read
(docs/debug-sessions.md "The memory dump")."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import dumptext  # noqa: E402
from symbols import Symbols  # noqa: E402

GAME = 'C:\\Games\\Rise of Nations'
EXE_BASE = 0x00910000                   # the exe loaded away from its preferred 0x400000 (rebased names)
MODULES = [
    {'name': 'riseofnations.exe', 'base': '0x910000', 'size': 0x1000000, 'path': GAME + '\\riseofnations.exe'},
    {'name': 'd3dgl.dll', 'base': 0x05000000, 'size': 0x100000, 'path': GAME + '\\d3dgl.dll'},
    {'name': 'RON Revived.dll', 'base': 0x06000000, 'size': 0x80000, 'path': GAME + '\\plugins\\RON Revived.dll'},
    {'name': 'kernel32.dll', 'base': 0x76000000, 'size': 0x100000, 'path': 'C:\\Windows\\SysWOW64\\kernel32.dll'},
]


def game_symbols():
    return Symbols([(0x401200, True, '?foo@Unit@@QAEXXZ', 'Unit::foo'),
                    (0x401400, True, '?bar@Unit@@QAEXXZ', 'Unit::bar'),
                    (0x900000, False, '??_7Unit@@6B@', "Unit::`vftable'")], 0x6674863F)


def d3dgl_symbols():
    return Symbols([(0x10000100, True, '?draw@Render@@QAEXXZ', 'Render::draw')], 0x667485A4, 0x10000000)


def namer():
    return dumptext.Namer(game_symbols(), {'d3dgl.dll': d3dgl_symbols()}, MODULES)


def at(va_stock):
    """The live address of a stock (0x400000-based) game VA."""
    return va_stock - 0x400000 + EXE_BASE


class NamerTest(unittest.TestCase):
    def test_names_exe_and_plugin_frames(self):
        n = namer()
        self.assertEqual(n.name(at(0x401234)), 'riseofnations!Unit::foo+0x34')
        self.assertEqual(n.name(at(0x401400)), 'riseofnations!Unit::bar')
        self.assertEqual(n.owner(at(0x401234)), 'game')
        self.assertEqual(n.name(0x05000110), 'd3dgl!Render::draw+0x10')        # its map's base is 0x10000000
        self.assertEqual(n.owner(0x05000110), 'companion')
        self.assertEqual(n.name(0x06001234), 'RON Revived+0x1234')
        self.assertEqual(n.owner(0x06001234), 'plugin')
        self.assertEqual(n.frame(0x06001234), 'RON Revived+0x1234 [plugin]')
        self.assertEqual(n.name(0x76000010), 'kernel32+0x10')
        self.assertEqual(n.owner(0x76000010), 'system')
        self.assertEqual((n.name(0x1234), n.owner(0x1234)), ('0x00001234', '?'))
        thread = {'id': 77, 'main': True, 'regs': {'eip': at(0x401234)},
                  'frames': [at(0x401234), 0x06001234, 0x76000010]}
        text = dumptext.compose(exception=None, threads=[thread], modules=MODULES, namer=n, state_lines=[],
                                objects=[], note=None)
        self.assertIn('#00 0x%08X riseofnations!Unit::foo+0x34' % at(0x401234), text)
        self.assertIn('#01 0x06001234 RON Revived+0x1234 [plugin]', text)
        plugins = text.split('== Plugin frames ==')[1].split('==')[0]
        self.assertIn('thread 77 (game thread): #01 RON Revived.dll', plugins)

    def test_header_tells_effmach(self):
        exc = {'code': 0xC0000005, 'address': at(0x401234), 'thread_id': 9, 'params': [1, 0xDEADBEEF],
               'record': 0x19F000, 'context': 0x19F100}
        threads = [{'id': 8, 'main': True, 'frames': []},
                   {'id': 9, 'regs': {'eax': 1, 'ecx': 2, 'eip': at(0x401234)}, 'frames': [at(0x401234)]}]
        text = dumptext.compose(exception=exc, threads=threads, modules=MODULES, namer=namer(),
                                state_lines=['you (player 1, Romans): Classical age'], objects=[], note=None)
        self.assertNotIn('\n', text.replace('\r\n', ''))              # CRLF only
        head = text.split('== Exception ==')[0]
        self.assertIn('.effmach x86', head)
        self.assertIn('.sympath %s\\sbl' % GAME, head)
        self.assertIn('.exr 0x0019F000; .cxr 0x0019F100; k', head)
        order = [text.index('== %s ==' % s) for s in ('Exception', 'Threads', 'Plugin frames', 'Objects',
                                                      'Game state', 'Modules')]
        self.assertEqual(order, sorted(order))
        self.assertIn('code: 0xC0000005 (access violation)', text)
        self.assertIn('access: write at 0xDEADBEEF', text)
        self.assertIn('at: 0x%08X riseofnations!Unit::foo+0x34 (game)' % at(0x401234), text)
        self.assertLess(text.index('Thread 9 (faulting)'), text.index('Thread 8 (game thread)'))
        self.assertIn('you (player 1, Romans): Classical age', text)
        self.assertIn('RON Revived.dll', text.split('== Modules ==')[1])

    def test_vtable_objects(self):
        vtable = at(0x900000)
        memory = {0x0A1B2C30: struct.pack('<I', vtable), 0x0A000000: struct.pack('<I', 0x12345678),
                  0x0019F000: struct.pack('<%dI' % dumptext.STACK_SLOTS, 0x0A000000, 0x0A1B2C30,
                                          *[0] * (dumptext.STACK_SLOTS - 2))}

        def read(addr, n):
            raw = memory.get(addr)
            return raw[:n] if raw is not None and len(raw) >= n else None
        threads = [{'id': 5, 'sp': 0x0019F000, 'regs': {'eax': 0x0A000000, 'ecx': 0x0A1B2C30, 'esp': 0x0019F000,
                                                         'eip': at(0x401234)}}]
        lines, regions = dumptext.find_objects(threads, read, namer())
        self.assertEqual(lines, ['thread 5 ECX 0x0A1B2C30 -> Unit', 'thread 5 [esp+0x4] 0x0A1B2C30 -> Unit'])
        self.assertEqual(regions, [(0x0A1B2C30, dumptext.OBJECT_BYTES)])      # one region per object
        text = dumptext.compose(exception=None, threads=threads, modules=MODULES, namer=namer(), state_lines=[],
                                objects=lines, note=None)
        self.assertIn('thread 5 ECX 0x0A1B2C30 -> Unit', text.split('== Objects ==')[1])

    def test_scan_frames_after_calls(self):
        # the faulting thread known only by its registers: the stack dwords that return just after a call
        ret_call = at(0x401240)                 # after `call rel32` (E8)
        ret_reg = 0x06001010                    # after `call eax` (FF D0)
        not_ret = 0x06001020                    # in a module, but no call before it
        blocks = {at(0x401240) - 7: b'\x90\x90\xE8\x00\x00\x00\x00',
                  0x06001010 - 7: b'\x90\x90\x90\x90\x90\xFF\xD0',
                  0x06001020 - 7: b'\x90' * 7,
                  0x0019F000: struct.pack('<5I', 0x12345678, ret_call, not_ret, 0, ret_reg)}

        def read(addr, n):
            for base, raw in blocks.items():
                if base <= addr and addr + n <= base + len(raw):
                    return raw[addr - base:addr - base + n]
            return None
        frames = dumptext.scan_frames(read, 0x0019F000, at(0x401234), namer(), span=20)
        self.assertEqual(frames, [at(0x401234), ret_call, ret_reg])

    def test_report_stack_section_first(self):
        # a severe Error::report: the reporting thread's stack as hooks/you-play.js took it at the report, before the
        # box was answered and the thread moved on; the threads below are from the dump, later
        report = {'thread_id': 77, 'level': 2, 'text': 'Unit lost its path',
                  'frames': [at(0x401200), at(0x401234), 0x06001234],
                  'regs': {'eax': 1, 'ecx': 0x0A1B2C30, 'esp': 0x0019F000, 'eip': at(0x401200)},
                  'objects': ['thread 77 ECX 0x0A1B2C30 -> Unit']}
        threads = [{'id': 77, 'main': True, 'regs': {'eip': at(0x401400)}, 'frames': [at(0x401400)]}]
        text = dumptext.compose(exception=None, threads=threads, modules=MODULES, namer=namer(), state_lines=[],
                                objects=[], note=None, report=report)
        order = [text.index('== %s ==' % s) for s in ('Stack at the report', 'Exception', 'Threads',
                                                      'Plugin frames', 'Objects', 'Game state', 'Modules')]
        self.assertEqual(order, sorted(order))
        sec = text.split('== Stack at the report ==')[1].split('== Exception ==')[0]
        self.assertIn('ERROR report on thread 77: Unit lost its path', sec)
        self.assertIn('#00 0x%08X riseofnations!Unit::foo' % at(0x401200), sec)
        self.assertIn('#01 0x%08X riseofnations!Unit::foo+0x34' % at(0x401234), sec)
        self.assertIn('#02 0x06001234 RON Revived+0x1234 [plugin]', sec)
        self.assertIn('ecx=0A1B2C30', sec)
        self.assertIn('thread 77 ECX 0x0A1B2C30 -> Unit', sec)
        none = dumptext.compose(exception=None, threads=threads, modules=MODULES, namer=namer(), state_lines=[],
                                objects=[], note=None)
        self.assertNotIn('Stack at the report', none)                # a crash or a freeze: no such section

    def test_no_threads_note(self):
        note = 'the game did not answer in 2 s: the threads were read from outside (Wow64GetThreadContext), eip only'
        text = dumptext.compose(exception=None, threads=[], modules=[], namer=dumptext.Namer(game_symbols(), {}, []),
                                state_lines=[], objects=[], note=note)
        self.assertIn('Note: ' + note, text)
        self.assertIn('no threads were read (see the note above)', text)
        self.assertIn('.sympath <game>\\sbl', text)
        self.assertIn('== Modules ==\r\nnot read', text)


if __name__ == '__main__':
    unittest.main()
