"""Timed hooks and probes (count / trace with time, probe): the read texts (probereads.py), the time summary
(hooktimes.py), the Frida side's aggregation and reads (hooks/probes.js addTime, readExpr) under node, and the ops
(hookops.py) on a fake game."""
import inspect
import json
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP  # noqa: E402
from daemon import Daemon  # noqa: E402
import game  # noqa: E402
import hooktimes  # noqa: E402
import probereads  # noqa: E402
from symbols import Symbols  # noqa: E402

S = Symbols.load(MAP)


class ProbeReadsTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(probereads.parse('ECX'), {'reg': 'ecx'})
        self.assertEqual(probereads.parse('eip'), {'reg': 'pc'})
        self.assertEqual(probereads.parse('[esp+8]'), {'mem': {'reg': 'esp'}, 'off': 8, 'size': 4})
        self.assertEqual(probereads.parse('word [ecx + 0x14]'), {'mem': {'reg': 'ecx'}, 'off': 0x14, 'size': 2})
        self.assertEqual(probereads.parse('byte ptr [ebp-0x6C]'), {'mem': {'reg': 'ebp'}, 'off': -0x6C, 'size': 1})
        self.assertEqual(probereads.parse('dword [[esi+4]+9]'),
                         {'mem': {'mem': {'reg': 'esi'}, 'off': 4, 'size': 4}, 'off': 9, 'size': 4})
        self.assertEqual(probereads.parse('[eax]'), {'mem': {'reg': 'eax'}, 'off': 0, 'size': 4})

    def test_parse_refuses(self):
        for bad in ('', 'xyz', '[ecx+0x14', 'word ecx', '[ecx*4]', 'ecx+4', '[ecx+]'):
            with self.assertRaises(ValueError, msg=bad):
                probereads.parse(bad)
        with self.assertRaisesRegex(ValueError, 'at least one'):
            probereads.parse_all([])
        with self.assertRaisesRegex(ValueError, 'at most 16'):
            probereads.parse_all(['ecx'] * 17)
        self.assertEqual(len(probereads.parse_all('ecx')), 1)          # one string is one read

    def test_label_round_trip(self):
        for text, want in (('ecx', 'ecx'), ('[esp+8]', '[esp+0x8]'), ('word [ecx+0x14]', 'word [ecx+0x14]'),
                           ('byte [ebp-0x6c]', 'byte [ebp-0x6C]'), ('[[esi+4]+9]', '[[esi+0x4]+0x9]'),
                           ('eip', 'eip')):
            self.assertEqual(probereads.label(probereads.parse(text)), want)
            self.assertEqual(probereads.parse(want), probereads.parse(text))

    def test_values(self):
        reg, dw, w, b = (probereads.parse(t) for t in ('ecx', '[esp+8]', 'word [ecx]', 'byte [ecx]'))
        self.assertEqual(probereads.value_text(reg, 0x1A2B), '0x00001A2B')
        self.assertEqual(probereads.value_text(dw, 2320), '2320')
        self.assertEqual(probereads.value_text(dw, 0x00941960), '9705824 (0x941960)')
        self.assertEqual(probereads.value_text(dw, 0xFFFFFFFF), '-1 (0xFFFFFFFF)')
        self.assertEqual(probereads.value_text(w, 0xFFFE), '-2 (0xFFFE)')
        self.assertEqual(probereads.value_text(b, 0x80), '-128 (0x80)')
        self.assertEqual(probereads.value_text(dw, None), '?')
        e = {'i': 3, 'frame': 120, 'reads': [0x10, None]}
        self.assertEqual(probereads.hit_text(e, [reg, dw]), '#3 f120  ecx=0x00000010  [esp+0x8]=?')


class HookTimesTest(unittest.TestCase):
    def test_summarize(self):
        t = {'calls': 4, 'total_us': 1000.0, 'min_us': 100.0, 'max_us': 500.0, 'sampled': False,
             'sample': [500.0, 100.0, 200.0, 200.0], 'slow': [{'us': 500.0, 'i': 2, 'frame': 9}]}
        s = hooktimes.summarize(t)
        self.assertEqual((s['calls'], s['total_ms'], s['mean_us'], s['median_us']), (4, 1.0, 250.0, 200.0))
        self.assertEqual((s['min_us'], s['max_us'], s['p90_us']), (100.0, 500.0, 500.0))
        self.assertIsNone(hooktimes.summarize(None))
        self.assertEqual(hooktimes.summarize({'calls': 0})['mean_us'], 0.0)

    def test_lines(self):
        s = hooktimes.summarize({'calls': 2, 'total_us': 1604.0 + 35.4, 'min_us': 35.4, 'max_us': 1604.0,
                                 'sample': [35.4, 1604.0], 'sampled': True,
                                 'slow': [{'us': 1604.0, 'i': 7, 'frame': 40}]})
        out = hooktimes.lines(s)
        self.assertIn('2 calls, total 1.6 ms', out[0])
        self.assertIn('max 1,604 us (median of a sample)', out[0])
        self.assertEqual(out[1:], ['  slowest 1:', '      1,604 us  #7 f40'])
        self.assertEqual(hooktimes.us_text(118200.0), '118.2 ms')
        self.assertEqual(hooktimes.lines(None), ['  timing: no timed calls'])


TIMES_HARNESS = r'''
const Process = {pageSize: 4096};
/*BLOCK*/
const tm = newTimes(3);
const durs = [5, 1, 9, 3, 9.5, 2, 7];
for (let i = 0; i < durs.length; i++) addTime(tm, durs[i], () => ({i: i + 1}));
const out = timesOut(tm);
// reads on a fake context: memory as a map of address -> bytes
const mem = {};
function put(a, v) { for (let k = 0; k < 4; k++) mem[a + k] = (v >>> (8 * k)) & 0xFF; }
put(0x1000, 0x2000); put(0x2008, 0xAABBCCDD);
function rd(a, n) { let v = 0; for (let k = n - 1; k >= 0; k--) { if (!(a + k in mem)) throw new Error('bad'); v = v * 256 + mem[a + k]; } return v; }
function ptr(s) { const a = parseInt(s); return {readU8: () => rd(a, 1), readU16: () => rd(a, 2), readU32: () => rd(a, 4)}; }
const reg = (v) => ({toUInt32: () => v});
const ctx = {ecx: reg(0x1000), esp: reg(0x2000)};
const reads = readAll(ctx, [{reg: 'ecx'}, {mem: {mem: {reg: 'ecx'}, off: 0, size: 4}, off: 8, size: 2},
                            {mem: {reg: 'esp'}, off: 8, size: 4}, {mem: {reg: 'esp'}, off: 0x100, size: 1}]);
// the sample keeps every duration up to its size, then a uniform sample of that size
const big = newTimes(1);
for (let i = 0; i < TIME_SAMPLE + 500; i++) addTime(big, i < TIME_SAMPLE ? 1 : 1000, () => ({}));
let thousands = 0;
for (let i = 0; i < big.kept; i++) if (big.sample[i] === 1000) thousands++;
console.log(JSON.stringify({out: out, reads: reads, kept: big.kept, thousands: thousands, sampled: timesOut(big).sampled}));
'''


class FridaSideTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_add_time_and_reads(self):
        src = game.AGENT_SRC
        begin, end = src.index('const TIME_SAMPLE'), src.index('function readAll(')
        block = src[begin:src.index('\n}\n', end) + 3]
        block = block.replace(block[block.index('function clock()'):block.index('function newTimes(')], '')
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'times_harness.js'
            script.write_text(TIMES_HARNESS.replace('/*BLOCK*/', block), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        o = r['out']
        self.assertEqual((o['calls'], o['total_us'], o['max_us'], o['min_us'], o['sampled']), (7, 36.5, 9.5, 1, False))
        self.assertEqual([(e['i'], e['us']) for e in o['slow']], [(5, 9.5), (3, 9), (7, 7)])   # slowest first
        self.assertEqual(sorted(o['sample']), sorted([5, 1, 9, 3, 9.5, 2, 7]))
        self.assertEqual(r['reads'], [0x1000, 0xCCDD, 0xAABBCCDD, None])        # unreadable memory: null
        self.assertEqual(r['kept'], 20000)
        self.assertTrue(r['sampled'])
        self.assertLess(r['thousands'], 500)            # the late calls replace some of the kept ones, at random

    def test_hook_times_on_leave(self):
        src = game.AGENT_SRC
        self.assertIn('if (tm) this.t0 = now();', src)          # the clock starts after the hook's own work
        self.assertIn('us = ((now() - this.t0) >>> 0) / clk.perUs;', src)
        self.assertIn('hooktimes(id) {', src)


class FakeRpc:
    def __init__(self):
        self.hooks, self.unhooked = {}, []

    def status(self):
        return {'frames': 100 + 50 * len(self.unhooked)}

    def hook(self, hid, va, spec):
        self.hooks[hid] = (va, spec)
        return True

    def hookcounts(self):
        return {h: {'calls': 12, 'sent': 0, 'done': False} for h in self.hooks}

    def hooktimes(self, hid):
        return {'calls': 12, 'total_us': 1200.0, 'min_us': 50.0, 'max_us': 300.0, 'sample': [100.0] * 12,
                'sampled': False, 'slow': [{'us': 300.0, 'i': 4, 'frame': 120, 'caller': 0x591EF0}]}

    def unhook(self, hid):
        self.unhooked.append(hid)
        return 1


class FakeGame:
    def __init__(self, evs=()):
        self.rpc, self.evs = FakeRpc(), list(evs)

    def events_since(self, idx, kinds=None):
        return list(self.evs), len(self.evs)

    def wait_event(self, pred, timeout):
        return {'type': 'hook-done', 'id': 'p1', 'why': 'limit', 'calls': 2}


def _daemon(g):
    d = types.SimpleNamespace(sym=S, hook_seq=0, _tl=types.SimpleNamespace(mode=None))
    for name in ('_inside_fn', '_resolve_fn', '_resolve_at', '_slow_n', '_insight_times', '_slow_where',
                 '_unhook_own', '_limit_now', '_limited', '_probe_lines', '_fmt_call'):
        f = inspect.getattr_static(Daemon, name, None)
        if f is None:
            for base in Daemon.__mro__:
                if name in base.__dict__:
                    f = base.__dict__[name]
                    break
        setattr(d, name, f.__func__ if isinstance(f, staticmethod) else f.__get__(d))
    d._game = lambda: g
    return d


class OpsTest(unittest.TestCase):
    def test_count_with_time(self):
        g = FakeGame()
        d = _daemon(g)
        import time as _t
        orig, _t.sleep = _t.sleep, lambda s: None
        try:
            r = Daemon.op_count(d, ['Game::do_frame'], seconds=1, time=True, slow=3)
            plain = Daemon.op_count(d, ['Game::do_frame'], seconds=1)
        finally:
            _t.sleep = orig
        self.assertEqual(g.rpc.hooks['c1'][1], {'count': True, 'ms': 1000, 'time': True, 'slow': 3})
        self.assertEqual(g.rpc.hooks['c2'][1], {'count': True, 'ms': 1000})       # plain count: no time keys
        self.assertNotIn('times', plain)
        t = r['times']['Game::do_frame']
        self.assertEqual((t['calls'], t['mean_us'], t['median_us'], t['max_us']), (12, 100.0, 100.0, 300.0))
        self.assertTrue(any('timing: 12 calls' in ln for ln in r['lines']))
        self.assertTrue(any('#4 f120  from Game::do_frame' in ln for ln in r['lines']))
        with self.assertRaisesRegex(ValueError, '1 to 50'):
            Daemon.op_count(d, ['Game::do_frame'], seconds=1, time=True, slow=0)

    def test_time_needs_a_function_start(self):
        d = _daemon(FakeGame())
        with self.assertRaisesRegex(ValueError, r'--time needs the first byte.*Game::do_frame\+0x4'):
            Daemon._inside_fn(d, 0x591EF4, {}, time=True)

    def test_probe(self):
        evs = [{'type': 'hook', 'id': 'p1', 'i': 1, 'frame': 50, 'tid': 7, 'reads': [0x10, 2320]},
               {'type': 'hook', 'id': 'p1', 'i': 2, 'frame': 51, 'tid': 7, 'reads': [0x20, None]},
               {'type': 'hook', 'id': 'h9', 'i': 1, 'frame': 51}]
        g = FakeGame(evs)
        d = _daemon(g)
        r = Daemon.op_probe(d, 'Game::do_frame+0x4', reads=['ecx', '[ebp-0x6c]'], n=5, seconds=2)
        va, spec = g.rpc.hooks['p1']
        self.assertEqual(va, 0x591EF4)
        self.assertEqual(spec['reads'][1], {'mem': {'reg': 'ebp'}, 'off': -0x6C, 'size': 4})
        self.assertEqual((spec['probe'], spec['n'], spec['ms'], spec['nargs']), (True, 5, 2000, 0))
        self.assertEqual(r['reads'], ['ecx', '[ebp-0x6C]'])
        self.assertEqual([h['values'] for h in r['hits']], [[0x10, 2320], [0x20, None]])
        self.assertIn('  #1 f50  ecx=0x00000010  [ebp-0x6C]=2320', r['lines'])
        # placed without waiting: results shows its hits
        r2 = Daemon.op_probe(d, '0x591EF4', reads='ecx', wait=False, seconds=0)
        self.assertEqual(r2['id'], 'p2')
        self.assertEqual(g.rpc.hooks['p2'][1]['ms'], 0)
        self.assertEqual(d._probe_lines('p1', evs[:2])[0], 'Game::do_frame+0x4 (p1): 2 hit(s) recorded')
        with self.assertRaisesRegex(ValueError, 'probe read'):
            Daemon.op_probe(d, 'Game::do_frame', reads=['[ecx'])

    def test_resolve_at(self):
        d = _daemon(FakeGame())
        self.assertEqual(d._resolve_at('Game::do_frame+0x4'), 0x591EF4)
        self.assertEqual(d._resolve_at('Game::do_frame + 4'), 0x591EF4)
        self.assertEqual(d._resolve_at('0x591EF4'), 0x591EF4)
        self.assertEqual(d._resolve_at(0x591EF4), 0x591EF4)


if __name__ == '__main__':
    unittest.main()
