"""Income per minute, as the game's resource tooltip computes it, and a plain wait in game seconds
(docs/buttons.md, part F; the formula in docs/research/buttons.md, "Income per minute")."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402
import leaderdata  # noqa: E402
from daemon import Daemon  # noqa: E402
from _order_fixtures import FakeGame, ME, daemon  # noqa: E402
from game import AGENT_SRC  # noqa: E402

WORD = 30 * 16              # the income word: +30 a period, in sixteenths


class IncomeTest(unittest.TestCase):
    def test_plain(self):
        # GATHER_RATE 150 frames = a 10 s period: +30 every 10 s = 180 a minute
        self.assertEqual(leaderdata.income_per_minute(WORD, 150, 0, False, 2, 0), 180)

    def test_handicap_turbo_and_knowledge_speed(self):
        self.assertEqual(leaderdata.income_per_minute(WORD, 150, -35, False, 2, 0), 120)     # period 1000 // 65 = 15
        self.assertEqual(leaderdata.income_per_minute(WORD, 150, 0, True, 2, 0), 300)        # period 10 * 2 // 3 = 6
        self.assertEqual(leaderdata.income_per_minute(WORD, 150, 0, False, 5, 3), 138)       # knowledge: 10 * 4 // 3
        self.assertEqual(leaderdata.income_per_minute(WORD, 150, 0, False, 7, 3), 90)        # knowledge: 10 * 2
        self.assertEqual(leaderdata.income_per_minute(WORD, 150, 0, False, 5, 0), 180)       # speed only for knowledge

    def test_rounding_and_nothing(self):
        self.assertEqual(leaderdata.income_per_minute(0, 150, 0, False, 2, 0), 0)
        self.assertEqual(leaderdata.income_per_minute(24, 150, 0, False, 2, 0), 12)          # (24 + 8) >> 4 = 2 a period
        self.assertIsNone(leaderdata.income_per_minute(WORD, 0, 0, False, 2, 0))             # no period: unknown

    def test_treasury_line(self):
        p = {'treasury': {'food': 100, 'timber': 50}, 'per_min': {'food': 180, 'timber': 0}}
        self.assertEqual(leaderdata.treasury_line(p), 'food 100 (+180/min)  timber 50')


class IncomeCacheTest(unittest.TestCase):
    def test_a_failed_read_is_tried_again(self):
        class G:
            pid, run, base = 3, 'run', 0x400000
            reads = 0

            def read(self, addr, n):
                G.reads += 1
                raise MemoryError('not yet')
        ops = Daemon.__new__(Daemon)
        g = G()
        self.assertIsNone(ops._income_terms(g))
        self.assertIsNone(ops._income_terms(g))
        self.assertEqual(G.reads, 2)                       # asked again, not the cached failure

    def test_no_live_leader_is_not_kept(self):
        class G:
            pid, run, base = 3, 'run', 0x400000
            jobs = 0

            def read(self, addr, n):
                return (0x1000).to_bytes(4, 'little') if n == 4 else bytes([2])

            def job(self, kind, args, ms):
                G.jobs += 1
                return {'handicap': {}, 'turbo': False}
        ops = Daemon.__new__(Daemon)
        g = G()
        ops._income_terms(g)
        ops._income_terms(g)
        self.assertEqual(G.jobs, 2)

    def test_no_call_when_not_asked(self):
        # the multiplayer debug mode's match.txt: the terms only when already read, never the 'income' job
        class G:
            pid, run, base = 3, 'run', 0x400000
            jobs = 0

            def read(self, addr, n):
                return (0x1000).to_bytes(4, 'little') if n == 4 else bytes([2])

            def job(self, kind, args, ms):
                G.jobs += 1
                return {'handicap': {'0': 0}, 'turbo': False}
        ops = Daemon.__new__(Daemon)
        g = G()
        self.assertIsNone(ops._income_terms(g, ask=False))
        self.assertEqual(G.jobs, 0)
        terms = ops._income_terms(g)
        self.assertEqual(G.jobs, 1)
        self.assertEqual(ops._income_terms(g, ask=False), terms)     # cached: used, no call
        self.assertEqual(G.jobs, 1)


class WaitGame(FakeGame):
    def __init__(self, paused=False):
        super().__init__()
        self.frame = 900
        self.rpc.status = lambda: {'mp': False, 'playing': True, 'frame': self.frame, 'paused': paused,
                                   'pumpCalls': 1}

    def job(self, kind, args, deadline_ms):
        if kind == 'wait':
            self.jobs.append((kind, args))
            self.frame = args['frame']
            return {'frame': self.frame, 'playing': True}
        return super().job(kind, args, deadline_ms)


class WaitSecondsTest(unittest.TestCase):
    def make(self, g):
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        rows = [{'player': ME, 'you': True, 'treasury': {'food': 100}, 'per_min': {'food': 60}, 'pop': 12,
                 'pop_cap': 25}]
        p = mock.patch.object(Daemon, 'players', lambda self, g, shared=False: rows)
        p.start()
        self.addCleanup(p.stop)
        return d

    def test_waits_that_much_game_time_in_slices(self):
        g = WaitGame()
        d = self.make(g)
        rep = d.handle({'op': 'wait', 'args': {'seconds': 30}})
        self.assertTrue(rep['ok'], rep.get('error'))
        frames = [a['frame'] for k, a in g.jobs if k == 'wait']
        self.assertEqual(frames[-1], 900 + 30 * 15)
        self.assertGreater(len(frames), 1)                  # in slices, so a message can end it
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('waited 30 s of game time', text)
        self.assertIn('food 100 (+60/min)', text)
        self.assertIn('population 12 of 25', text)

    def test_capped(self):
        g = WaitGame()
        d = self.make(g)
        rep = d.handle({'op': 'wait', 'args': {'seconds': 500}})
        self.assertEqual([a['frame'] for k, a in g.jobs if k == 'wait'][-1], 900 + 120 * 15)
        self.assertIn('at most 120 s', '\n'.join(rep['data']['lines']))

    def test_paused_returns_at_once(self):
        g = WaitGame(paused=True)
        d = self.make(g)
        rep = d.handle({'op': 'wait', 'args': {'seconds': 30}})
        self.assertEqual([k for k, a in g.jobs if k == 'wait'], [])
        self.assertIn('paused', '\n'.join(rep['data']['lines']))

    def test_a_pause_in_the_middle_ends_it_at_once(self):
        g = WaitGame()
        state = {'paused': False, 'calls': 0}
        g.rpc.status = lambda: {'mp': False, 'playing': True, 'frame': g.frame, 'paused': state['paused'],
                                'pumpCalls': 1}

        def job(kind, args, deadline_ms):
            if kind != 'wait':
                return FakeGame.job(g, kind, args, deadline_ms)
            g.jobs.append((kind, args, deadline_ms))
            state['calls'] += 1
            if state['calls'] == 2:          # the person pauses: the frame stops, the slice times out
                state['paused'] = True
                raise RuntimeError('wait {"frame": 960} not reached within %d ms' % deadline_ms)
            g.frame = args['frame']
            return {'frame': g.frame, 'playing': True}
        g.job = job
        d = self.make(g)
        rep = d.handle({'op': 'wait', 'args': {'seconds': 60}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertIn('paused', '\n'.join(rep['data']['lines']))
        self.assertEqual(state['calls'], 2)
        self.assertTrue(all(ms <= 5000 for _k, _a, ms in g.jobs if _k == 'wait'))   # short slices: noticed soon

    def test_a_message_from_the_person_ends_it(self):
        g = WaitGame()
        d = self.make(g)
        d.inbox.post('come back')
        rep = d.handle({'op': 'wait', 'args': {'seconds': 30}})
        self.assertEqual([k for k, a in g.jobs if k == 'wait'], [])
        self.assertIn('message', '\n'.join(rep['data']['lines']))

    def test_wiring(self):
        import mcp_tools
        from rondbg import build_parser, to_request
        self.assertIn('seconds', mcp_tools.BY_NAME['wait']['inputSchema']['properties'])
        self.assertEqual(to_request(build_parser().parse_args(['wait', 'seconds', '30']))[1]['seconds'], 30)


ENGINE = Path(__file__).resolve().parents[1]
HARNESS = r"""
function va(x) { return mk(x); }
function toVa(p) { return p.v; }
const mem = {};
function mk(v) {
  return {v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, toString() { return '0x' + v.toString(16); },
    readPointer() { return mk(mem[v] || 0); }, readU8() { return mem[v] || 0; }};
}
const calls = [];
function NativeFunction(addr, ret, args, conv) {
  return addr.v === 0x6D66A0 ? (l) => { calls.push(['hcap', l.v]); return l.v === 0x1000 ? -35 : 0; }
                             : (gm) => { calls.push(['turbo', gm.v]); return 1; };
}
const keep = [];
/*BLOCK*/
mem[0x1000] = 1; mem[0x1000 + 0x6EEC] = 0; mem[0x1000 + 2 * 0x6EEC] = 1; mem[0xC061E8] = 0x7000;
console.log(JSON.stringify({out: incomeQuery({leaders_va: 0x1000, leader_bytes: 0x6EEC, gamec_ref: 0xC061E8,
  fn: {handicap: 0x6D66A0, turbo: 0x43ECB0}}), calls: calls}));
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentIncomeTest(unittest.TestCase):
    def test_income_job(self):
        src = AGENT_SRC
        begin, end = src.index('// ---- Orders'), src.index('// ---- end of Orders')
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'income_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r['out'], {'handicap': {'0': -35, '2': 0}, 'turbo': True})   # live leaders only
        self.assertIn(['turbo', 0x7000], r['calls'])


if __name__ == '__main__':
    unittest.main()
