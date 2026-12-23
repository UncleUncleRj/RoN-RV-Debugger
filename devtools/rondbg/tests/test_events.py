"""events: engine hooks into a ring, filtered by sight (docs/wire-play.md, "Information" -> "Events, pushed")."""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from daemon import Daemon  # noqa: E402
import events  # noqa: E402
import mcp_tools  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
import sight  # noqa: E402
from game import AGENT_SRC  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]
E = events.entry
K = events.KIND

ME = 1                      # your player (from 1); your leader is 0
NAMES = {0x32: 'Citizen', 0x5A: 'Hoplite', 0x60: 'Archer', 0x1A5: 'Farm', 0x1AA: 'Barracks', 544: 'Classical Age',
         600: 'Bronze Working'}


class World:
    def type_name(self, i):
        return NAMES.get(i)


W = World()

# your own events: a hit by an unseen enemy, a hit by attrition, a unit trained, a building finished, a tech, an
# age, a unit lost, an idle citizen, a resource low, at the cap; all recorded for your leader (me = 0)
OWN = [E('attacked', 100, 0, 12, 30, 21, type=0x5A, a=1, b=40, seen=1),
       E('attacked', 101, 0, 13, 31, 21, type=0x5A, a=-1, b=-1, seen=1),
       E('trained', 102, 0, 45, 10, 11, type=0x32, b=2003, seen=1),
       E('finished', 103, 0, 2010, 12, 12, type=0x1A5, seen=1),
       E('tech', 104, 0, type=600, b=1),
       E('tech', 105, 0, type=544),
       E('died', 106, 0, 12, 30, 21, type=0x5A, seen=1),
       E('idle', 107, 0, 45, 10, 11, type=0x32, seen=1),
       E('low', 108, 0, a=2, b=42, seen=1),
       E('cap', 109, 0, a=0, b=900, seen=1)]
# other players' events: seen ones and unseen ones
SEEN_DEATH = E('died', 120, 1, 5, 40, 40, type=0x5A, seen=1)
UNSEEN_DEATH = E('died', 121, 1, 6, 80, 80, type=0x5A, seen=0)
UNSEEN_TRAIN = E('trained', 122, 1, 7, 81, 81, type=0x60, b=2001, seen=0)
ENEMY_RESEARCH = E('tech', 123, 1, type=600, b=1)
ENEMY_AGE = E('tech', 124, 1, type=544)
OTHERS_CITY = E('city', 125, 1, 0, a=2, b=1)        # player 3 takes a city of player 2: not yours
SPOTTED = E('spotted', 126, 1, 8, 50, 50, type=0x60, seen=1)
# seen bits recorded for another of your seats (a later match in the same game): not yours to read
OTHER_ME = E('died', 127, 1, 9, 41, 41, type=0x5A, seen=1, me=3)
ENGINE_ONLY = [UNSEEN_DEATH, UNSEEN_TRAIN, ENEMY_RESEARCH, OTHERS_CITY, OTHER_ME]


def text(lines):
    return '\n'.join(lines)


class FormatTest(unittest.TestCase):
    def test_own_events_pass(self):
        lines = events.format(OWN, ME, 'insight', W)
        t = text(lines)
        self.assertNotIn(sight.ENGINE, t)
        for word in ('under attack', 'unit trained', 'building finished', 'research done', 'age reached',
                     'unit lost', 'citizen idle', 'resources low', 'at the cap'):
            self.assertIn(word, t, word)
        self.assertIn('frame 102', t)
        self.assertIn('tile (30, 21)', t)
        self.assertIn('Bronze Working', t)
        # a hit from an attacker you do not see does not name it
        hit = [ln for ln in lines if 'frame 100' in ln][0]
        self.assertNotIn('player 2', hit)
        self.assertNotIn('40', hit.replace('tile (30, 21)', ''))
        self.assertIn('attrition', [ln for ln in lines if 'frame 101' in ln][0])
        for ln in lines:
            self.assertRegex(ln, r'^frame \d+ ')

    def test_enemy_event_needs_sight(self):
        lines = events.format([SEEN_DEATH, SPOTTED, ENEMY_AGE] + ENGINE_ONLY, ME, 'insight', W)
        t = text(lines)
        self.assertEqual(len(lines), 3, t)
        self.assertIn("player 2's Hoplite #5", t)
        self.assertIn('spotted', t)
        self.assertIn('age reached', t)
        for gone in ('#6', '#7', '#9', 'Bronze Working', 'city'):
            self.assertNotIn(gone, t)
        sel = events.select([SEEN_DEATH, UNSEEN_DEATH], ME, 'insight')
        self.assertEqual([e['id'] for e in sel], [5])
        seen_train = E('trained', 128, 1, 7, 81, 81, type=0x60, b=2001, seen=1)
        sel = events.select([seen_train], ME, 'insight')
        self.assertNotIn('building', sel[0])                 # where it came from: not seen
        self.assertEqual(events.select([seen_train], ME, 'engine')[0]['building'], 2001)
        # no sight answer at all (no player of yours): others fail closed
        self.assertEqual(events.format([SEEN_DEATH], None, 'insight', W), [])

    def test_engine_passes_all_marked(self):
        lines = events.format(OWN + [SEEN_DEATH] + ENGINE_ONLY, ME, 'engine', W)
        own = [ln for ln in lines if not ln.startswith(sight.ENGINE)]
        marked = [ln for ln in lines if ln.startswith(sight.ENGINE)]
        self.assertEqual(len(marked), len(ENGINE_ONLY) + 1, text(lines))   # + the hit naming an unseen attacker
        self.assertTrue(any("player 2's Hoplite #5" in ln for ln in own))
        hit = [ln for ln in marked if 'frame 100' in ln][0]
        self.assertIn("by player 2's #40", hit)
        self.assertTrue(any('Bronze Working' in ln and 'player 2' in ln for ln in marked))
        self.assertTrue(any('#6' in ln for ln in marked))
        self.assertTrue(all(e['engine'] for e in events.select(ENGINE_ONLY, ME, 'engine')))

    def test_same_frame_coalesced(self):
        raw = [E('died', 200, 0, i, 30, 21, type=0x5A, seen=1) for i in (20, 21, 22)]
        lines = events.format(raw, ME, 'insight', W)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('x3', lines[0])
        self.assertIn('#20, #21, #22', lines[0])
        self.assertTrue(lines[0].endswith('tile (30, 21)'))
        # on different tiles: each id with its own tile, no shared one
        raw = [E('died', 201, 0, i, 30 + i - 20, 21, type=0x5A, seen=1) for i in (20, 21, 22)]
        line = events.format(raw, ME, 'insight', W)[0]
        self.assertIn('#20 (30, 21), #21 (31, 21), #22 (32, 21)', line)
        self.assertNotIn('tile (', line)

    def test_granted_techs_one_line(self):
        raw = [E('tech', 135, 2, type=t) for t in (600, 601, 602, 603, 604)] + [E('tech', 135, 0, type=600)]
        names = {**NAMES, 601: 'Light Horse', 602: 'Catapult', 603: 'Merchant Fleet', 604: 'Fire Raft'}
        w = World()
        w.type_name = names.get
        lines = events.format(raw, ME, 'engine', w)
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith(sight.ENGINE), lines[0])
        self.assertIn('techs granted  player 3: Bronze Working, Light Horse, Catapult, Merchant Fleet, Fire Raft (5)',
                      lines[0])
        self.assertIn('tech granted  Bronze Working', lines[1])
        self.assertNotIn('research done', '\n'.join(lines))
        self.assertEqual(events.format(raw, ME, 'insight', w), [lines[1]])     # others' grants: hidden

    def test_swaps_and_cities(self):
        raw = [E('swapped', 300, 0, 12, 5, 5, type=0x5A, a=1, b=44, seen=1),       # yours, converted away
               E('swapped', 301, 1, 9, 6, 6, type=0x5A, a=0, b=46, seen=0),        # theirs, now yours
               E('city', 302, 1, 0, a=0, b=1),                                     # you take player 2's city
               E('city', 303, 0, 1, a=1, b=0)]                                     # player 2 takes yours
        t = text(events.format(raw, ME, 'insight', W))
        self.assertIn('converted', t)
        self.assertIn('#46', t)
        self.assertIn('city captured', t)
        self.assertIn('city lost', t)
        self.assertNotIn(sight.ENGINE, t)


class QuietTest(unittest.TestCase):
    """The wishlist's quieter events (docs/buttons.md, part E): others' attrition dropped, your hits merged."""
    ENEMY_ATTRITION = E('attacked', 200, 1, 5, 40, 40, type=0x5A, a=-1, b=-1, seen=1)

    def test_other_players_attrition_is_dropped(self):
        for side in ('insight', 'engine'):
            self.assertEqual(events.format([self.ENEMY_ATTRITION], ME, side, W), [])
        self.assertIn('attrition', text(events.format([self.ENEMY_ATTRITION], ME, 'engine', W, raw_lines=True)))

    def test_hits_in_one_place_and_time_are_one_line(self):
        hits = [E('attacked', 300, 0, 12, 30, 21, type=0x5A, a=1, b=40, seen=3),
                E('attacked', 310, 0, 13, 31, 22, type=0x5A, a=1, b=41, seen=3),
                E('attacked', 320, 0, 2010, 32, 21, type=0x1A5, a=1, b=40, seen=3),
                E('attacked', 330, 0, 12, 30, 21, type=0x5A, a=1, b=40, seen=3),
                E('attacked', 335, 0, 14, 90, 90, type=0x5A, a=1, b=50, seen=3),       # elsewhere
                E('attacked', 500, 0, 12, 30, 21, type=0x5A, a=1, b=40, seen=3)]       # later: a new line
        lines = events.format(hits, ME, 'insight', W)
        self.assertEqual(len(lines), 3, text(lines))
        self.assertIn('frame 300', lines[0])
        self.assertIn('under attack  near (30, 21): 2 Hoplite, 1 Farm, by player 2 (2 attackers), 4 hits', lines[0])
        self.assertIn('#14', lines[1])                       # a single hit keeps its own line
        self.assertIn('frame 500', lines[2])
        self.assertEqual(len(events.format(hits, ME, 'insight', W, raw_lines=True)), 6)

    def test_friendly_fire_is_not_an_attack(self):
        # from a real match: a Keep's arrows that missed an enemy Scout landed on the Farms beside it
        hits = [E('attacked', 300, 0, 2005, 30, 21, type=0x1A5, a=0, b=2010, seen=3),
                E('attacked', 310, 0, 2004, 31, 21, type=0x1A5, a=0, b=2008, seen=3),
                E('attacked', 312, 1, 2006, 50, 50, type=0x1A5, a=1, b=2009, seen=3)]
        lines = events.format(hits, ME, 'engine', W)
        self.assertEqual(len(lines), 3, text(lines))     # never merged into an "under attack" line
        self.assertIn('own fire  your Farm #2005 hit by your own #2010 (a stray shot of yours)', lines[0])
        self.assertIn("own fire  player 2's Farm #2006 hit by its own #2009 (a stray shot of theirs)", lines[2])
        self.assertNotIn('under attack', text(lines))

    def test_own_attrition_is_folded(self):
        hits = [E('attacked', f, 0, i, 30 + i, 21, type=0x5A, a=-1, b=-1, seen=1)
                for f, i in ((200, 1), (250, 2), (600, 3), (700, 4))]
        lines = events.format(hits, ME, 'insight', W)
        self.assertEqual(len(lines), 2, text(lines))
        self.assertIn('by attrition: 3 hits on 3 units within 30 s', lines[0])
        self.assertIn('#4', lines[1])


class FakeRpc:
    def __init__(self, drains=()):
        self.drains = list(drains)
        self.on_calls = []
        self.drain_calls = 0

    def status(self):
        return {'mp': False, 'playing': True, 'frame': 900, 'paused': False}

    def events_on(self, on, cfg=None):
        self.on_calls.append((on, dict(cfg or {})))
        return {'on': on, 'hooks': ['take_damage'] if on else [], 'failed': {}}

    def events_drain(self):
        self.drain_calls += 1
        if self.drains:
            return self.drains.pop(0)
        return {'events': [], 'dropped': 0, 'on': True}


class FakeGame:
    def __init__(self, rpc):
        self.rpc = rpc
        self.sym = None
        self.pid = 9
        self.run = 'run-t'

    def alive(self):
        return True


class FakeSym:
    def search(self, rx, n):
        return [], 0


def daemon(rpc, sight_mode='engine', play_mode='wire'):
    d = Daemon(sym=FakeSym(), types=object())
    d.game = FakeGame(rpc)
    d.play_mode, d.sight = play_mode, sight_mode
    patches = [mock.patch.object(Daemon, '_me', lambda self, g: ME),
               mock.patch.object(Daemon, 'type_name', lambda self, g, i, shown=True: NAMES.get(i))]
    for p in patches:
        p.start()
    d._patches = patches
    return d


class DaemonCase(unittest.TestCase):
    def make(self, rpc, **kw):
        d = daemon(rpc, **kw)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        d.events_poll_s = 0.01
        return d

    def run_op(self, d, op, args=None):
        rep = d.handle({'op': op, 'args': dict(args or {})})
        self.assertTrue(rep['ok'], rep.get('error'))
        return rep['data']


class OpTest(DaemonCase):
    def test_events_switch_drops_engine_only(self):
        rpc = FakeRpc([{'events': OWN + [SEEN_DEATH] + ENGINE_ONLY, 'dropped': 7, 'on': True}])
        d = self.make(rpc)
        d.handle({'op': 'status'})
        self.assertTrue(rpc.on_calls and rpc.on_calls[-1][0])
        self.assertTrue(rpc.on_calls[-1][1]['keep_all'])                    # Engine: the agent keeps everything
        d.set_sight('insight')
        on, cfg = rpc.on_calls[-1]
        self.assertTrue(on)
        self.assertFalse(cfg['keep_all'])                                   # the agent drops the Engine-only
        self.assertEqual(cfg['me'], ME - 1)
        data = self.run_op(d, 'events')
        t = text(data['lines'])
        self.assertNotIn(sight.ENGINE, t)
        for gone in ('#6', '#7', '#9', 'player 2: Bronze Working', 'city'):
            self.assertNotIn(gone, t)
        self.assertIn("player 2's Hoplite #5", t)
        self.assertIs(data['dropped'], True)                               # overflow without a number
        self.assertNotIn('7', [ln for ln in data['lines'] if 'overflow' in ln][0])
        dumped = json.dumps(data['events'])
        self.assertNotIn('"engine": true', dumped)
        hit = [e for e in data['events'] if e['frame'] == 100][0]
        self.assertNotIn('by_who', hit)                                    # the unseen attacker is not handed out
        self.assertNotIn('by_id', hit)

    def test_events_reach_tap_and_agent(self):
        first = [SEEN_DEATH, UNSEEN_DEATH]
        rpc = FakeRpc([{'events': first, 'dropped': 0}, {'events': [ENEMY_AGE], 'dropped': 4}])
        d = self.make(rpc)
        d.handle({'op': 'status'})
        got = []

        def broken(raw):
            raise ValueError('a tap of its own')
        d._event_taps += [broken, got.extend]
        d._you_events(None)                                 # the tick's drain
        data = d._events_take(d.game)                       # the agent's, with what the tick kept
        self.assertEqual(data['events'], first + [ENEMY_AGE])
        self.assertEqual(got, first + [ENEMY_AGE])          # each once
        self.assertEqual(d._events_lost, 4)
        got[0][3] = 999                                     # the tap's own copy
        self.assertEqual(first[0][3], 5)

    def test_switch_during_the_drain(self):
        rpc = FakeRpc()
        d = self.make(rpc)
        d.handle({'op': 'status'})

        def drain():                                        # the person switches while the agent is being asked
            d.set_sight('insight')
            return {'events': [UNSEEN_DEATH, SEEN_DEATH], 'dropped': 3, 'on': True}
        rpc.events_drain = drain
        data = self.run_op(d, 'events')
        t = text(data['lines'])
        self.assertNotIn(sight.ENGINE, t)
        self.assertNotIn('#6', t)
        self.assertIs(data['dropped'], False)                  # the overflow was the Engine side's: not told
        self.assertNotIn('overflow', t)

    def test_engine_dropped_is_a_number(self):
        rpc = FakeRpc([{'events': [SEEN_DEATH], 'dropped': 7, 'on': True}])
        d = self.make(rpc)
        data = self.run_op(d, 'events')
        self.assertEqual(data['dropped'], 7)
        self.assertTrue(any('7' in ln and 'overflow' in ln for ln in data['lines']))

    def test_wait_returns_on_first(self):
        hidden = {'events': [UNSEEN_DEATH], 'dropped': 0, 'on': True}
        empty = {'events': [], 'dropped': 0, 'on': True}
        rpc = FakeRpc([empty, hidden, {'events': [OWN[6]], 'dropped': 0, 'on': True}])
        d = self.make(rpc, sight_mode='insight')
        t0 = time.time()
        data = self.run_op(d, 'events', {'wait': 20})
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(rpc.drain_calls, 3)                    # a hidden event does not wake the wait
        self.assertEqual(len(data['lines']), 1, data['lines'])
        self.assertIn('unit lost', data['lines'][0])
        # nothing within the wait
        rpc2 = FakeRpc()
        d2 = self.make(rpc2, sight_mode='insight')
        data = self.run_op(d2, 'events', {'wait': 0.05})
        self.assertEqual(data['events'], [])
        self.assertIn('no events', data['lines'][0])

    def test_max_keeps_the_newest(self):
        raw = [E('idle', 400 + i, 0, i, 1, 1, type=0x32, seen=1) for i in range(30)]
        rpc = FakeRpc([{'events': raw, 'dropped': 0, 'on': True}])
        d = self.make(rpc, sight_mode='insight')
        data = self.run_op(d, 'events', {'max': 10})
        self.assertEqual(len(data['lines']), 11)
        self.assertIn('20 earlier', data['lines'][0])
        self.assertIn('frame 429', data['lines'][-1])

    def test_hooks_off_in_lmh_insight(self):
        rpc = FakeRpc()
        d = self.make(rpc, sight_mode='insight')
        d.handle({'op': 'status'})
        self.assertTrue(rpc.on_calls[-1][0])                    # Wire + In sight: on, filtered
        d.set_play_mode('lmh')
        self.assertFalse(rpc.on_calls[-1][0])                   # LMH + In sight: off (and the ring cleared)
        rep = d.handle({'op': 'events'})
        self.assertFalse(rep['ok'])
        self.assertIn('refused', rep['error'])
        self.assertEqual(rpc.drain_calls, 0)
        n = len(rpc.on_calls)
        d.handle({'op': 'status'})
        self.assertEqual(len(rpc.on_calls), n)                  # no change, no call
        d.set_sight('engine')
        self.assertTrue(rpc.on_calls[-1][0])                    # LMH + Engine: on again
        self.assertTrue(rpc.on_calls[-1][1]['keep_all'])

    def test_your_player_is_read_again(self):
        # read as a match loads, your player can name another seat: it is checked again every few seconds
        rpc = FakeRpc()
        d = self.make(rpc, sight_mode='insight')
        seat = {'me': ME + 1}
        with mock.patch.object(Daemon, '_me', lambda self, g: seat['me']):
            d._events_sync()
            self.assertEqual(rpc.on_calls[-1][1]['me'], ME)
            n = len(rpc.on_calls)
            d._events_sync()
            self.assertEqual(len(rpc.on_calls), n)              # too soon: not read again
            seat['me'] = ME
            d._ev['asked'] -= d.EVENTS_ME_CHECK_S + 1
            d._events_sync()
            self.assertEqual(rpc.on_calls[-1][1]['me'], ME - 1)  # read again, the hooks follow the new seat
            n = len(rpc.on_calls)
            d._ev['asked'] -= d.EVENTS_ME_CHECK_S + 1
            d._events_sync()
            self.assertEqual(len(rpc.on_calls), n)              # the same seat: no new call to the game

    def test_events_runs_on_wire_insight(self):
        from rules import FILTER_BUILT
        self.assertIn('events', FILTER_BUILT)
        d = self.make(FakeRpc(), sight_mode='insight')
        rep = d.handle({'op': 'events'})
        self.assertTrue(rep['ok'], rep.get('error'))

    def test_hook_failure_in_status(self):
        rpc = FakeRpc()
        rpc.events_on = lambda on, cfg=None: {'on': on, 'hooks': ['die'], 'failed': {'take_damage': 'bad'}}
        d = self.make(rpc)
        d.game.status = lambda: None
        d.handle({'op': 'status'})
        data = self.run_op(d, 'events')
        self.assertTrue(any('take_damage' in ln for ln in data['lines']), data['lines'])

    def test_config(self):
        cfg = events.hook_config(2, False, {'seen': [1], 'now': [2]})
        self.assertEqual(cfg['me'], 2)
        self.assertFalse(cfg['keep_all'])
        self.assertEqual(cfg['fns']['take_damage'], 0x00652020)
        self.assertEqual(cfg['fns']['die'], 0x00647080)
        self.assertEqual(cfg['fns']['train'], 0x0062F9B0)
        self.assertEqual(cfg['fns']['activate'], 0x00623E20)
        self.assertEqual(cfg['fns']['gain_tech'], 0x006DCB60)
        self.assertEqual(cfg['fns']['capture_city'], 0x00733380)
        self.assertEqual(cfg['fns']['unit_swap'], 0x006118D0)
        self.assertEqual(cfg['fns']['build_swap'], 0x00628210)
        self.assertEqual(cfg['spot_frames'], 900)
        self.assertEqual(cfg['ring'], 512)

    def test_mcp_and_cli(self):
        t = mcp_tools.BY_NAME['events']
        self.assertEqual(t['op'], 'events')
        self.assertEqual(set(t['inputSchema']['properties']), {'wait', 'max', 'raw'})
        self.assertGreaterEqual(mcp_tools.timeout_for(t, {'wait': 30}), 60)
        op, args, timeout = to_request(build_parser().parse_args(['events', '--wait', '30']))
        self.assertEqual((op, args), ('events', {'wait': 30.0, 'max': 20}))      # the global --max
        self.assertGreaterEqual(timeout, 60)
        op, args, _t = to_request(build_parser().parse_args(['events', '--raw']))
        self.assertTrue(args['raw'])


BLOCKS = (('// ---- Sight', '// ---- end of Sight'), ('// ---- Events', '// ---- end of Events'))

# hooks/sight.js and hooks/events.js with the agent's globals stubbed: memory as a map, Interceptor.attach keeping the
# callbacks for the test to call, NativeFunction calling a JS function per address
HARNESS = r'''
const IMG = 0x400000;
let FRAME = 100;
let PLAYING = 1;
function frame() { return FRAME; }
function playing() { return PLAYING; }
function va(x) { return mk(x); }
function toVa(p) { return p.v >= 0x400000 && p.v < 0x1000000 ? p.v : null; }
const mem = {};
function need(v) { if (!(v in mem)) throw new Error('access violation reading 0x' + v.toString(16)); return mem[v]; }
function mk(v) {
  return {
    v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, toString() { return '0x' + v.toString(16); },
    equals(o) { return o.v === v; },
    readPointer() { return mk(need(v)); }, readU8() { return need(v) & 0xFF; }, readS16() { return need(v); },
    readU16() { return need(v) & 0xFFFF; },
    readS32() { return need(v); }, readU32() { return need(v) >>> 0; }, toInt32() { return v | 0; },
  };
}
const calls = [];
const seenSet = new Set([0x5000, 0x5100]);     // the units your player sees
const fns = {
  0x607A60: (self, who, flag) => { calls.push(['unit', self.v, who, flag]); return seenSet.has(self.v) ? 1 : 0; },
  0x62E130: (self, who) => { calls.push(['bnow', self.v, who]); return self.v === 0x8000 ? 1 : 0; },
};
function NativeFunction(addr, ret, args, conv) {
  const f = fns[addr.v];
  if (!f) throw new Error('no function at ' + addr);
  return (...a) => f(...a);
}
const attached = {};
let detached = 0;
const Interceptor = {
  attach(target, cbs) {
    if (target.v === 0xBAD) throw new Error('unable to intercept function at 0xbad');
    attached[target.v] = cbs;
    return {detach() { detached++; delete attached[target.v]; }};
  },
};
function arg(n) { return {toInt32() { return n | 0; }}; }
function enter(fva, ecx, args, ra) {
  const ctx = {context: {ecx: mk(ecx)}, returnAddress: mk(ra || 0)};
  attached[fva].onEnter.call(ctx, args.map(arg));
  return ctx;
}
function leave(fva, ctx, ret) { attached[fva].onLeave.call(ctx, arg(ret)); }
/*BLOCK*/
// objects: [0xC0618C] -> 0x100000; leader w's list at 0x200000 + w*0x10000; units end, buildings end
mem[0xC0618C] = 0x100000;
for (let w = 0; w < 8; w++) { mem[0x100000 + 0x14 + 0x1C * w] = 0x200000 + w * 0x10000; mem[0x100000 + 0x15C + 4 * w] = 0;
                              mem[0x100000 + 0x184 + 4 * w] = 2000; }
function obj(p, who, id, type, tx, ty, vt) {
  mem[0x200000 + who * 0x10000 + 4 * id] = p;
  mem[p] = vt; mem[p + 8] = 1; mem[p + 9] = who; mem[p + 0xA] = id;
  mem[p + 0x10] = ((tx * 192) ^ 0x63637) >>> 0; mem[p + 0x14] = ((ty * 192) ^ 0x63637) >>> 0;
  mem[p + 0x18] = 0x900000 + type; mem[0x900000 + type + 4] = type; mem[p + 0xDC] = 0;
  mem[p + 0x82] = 0xFFFF;                        // UnitData::inside_up -1: on the map
}
mem[0x50000 + 0x48] = 0x607A60;                  // unit vtable
mem[0x60000 + 0x48] = 0x62E1A0; mem[0x60000 + 0x17C] = 0x62E130;   // building vtable
obj(0x4000, 0, 12, 0x5A, 30, 21, 0x50000);       // yours: Hoplite #12
obj(0x4100, 0, 45, 0x32, 10, 11, 0x50000);       // yours: Citizen #45, idle (no order)
obj(0x4200, 0, 46, 0x32, 10, 12, 0x50000);       // yours: Citizen #46, busy
mem[0x4200 + 0xDC] = 0x7777;
obj(0x4300, 0, 43, 0x34, 10, 13, 0x50000);       // yours: Scholar #43, no order: never idle (not a Citizen)
obj(0x4400, 0, 44, 0x32, 10, 14, 0x50000);       // yours: Citizen #44, no order, inside building #2005: not idle
mem[0x4400 + 0x82] = 2005;
obj(0x5000, 1, 5, 0x5A, 40, 40, 0x50000);        // player 2's Hoplite #5: seen
obj(0x6000, 1, 6, 0x5A, 80, 80, 0x50000);        // player 2's Hoplite #6: not seen
obj(0x8000, 1, 2001, 0x1AA, 41, 41, 0x60000);    // player 2's Barracks: in sight now
obj(0x5100, 2, 3, 0x60, 42, 42, 0x50000);        // player 3's Archer #3: seen, but player 3 shares sight with you
mem[0x100000 + 0x15C] = 47; mem[0x100000 + 0x15C + 4] = 7; mem[0x100000 + 0x184 + 4] = 2002;
mem[0x100000 + 0x15C + 8] = 4;
// leaders: 0xE3A390 + w*0x6EEC: flags (1 exists), ally_mask, the encoded block
for (let w = 0; w < 3; w++) { mem[0xE3A390 + w * 0x6EEC] = 1; mem[0xE3A390 + w * 0x6EEC + 0x6929] = 1 << w; }
mem[0xE3A390 + 0x6929] = 1 | 4;                  // you share player 3's sight
mem[0xE3A390 + 0x6EB8] = 0xA00000;
const treasury = [300, 200, 160, 0, 0, 0];
for (let r = 0; r < 6; r++) { mem[0xA00000 + 4 * r] = (treasury[r] ^ 0x8221) >>> 0; mem[0xA00000 + 0x4C + 4 * r] = 0x8932; }
const cfg = {me: 0, keep_all: true, ring: 8, hit_frames: 75, hit_recheck_frames: 15, research_sites: [0x62854D],
             spot_frames: 900, poll_frames: 15, slice: 1000,
             objects_ref: 0xC0618C, building_first: 2000, leaders_va: 0xE3A390, leader_bytes: 0x6EEC,
             ally_mask: 0x6929, leader_block: 0x6EB8, treasury_key: 0x8221, cap_key: 0x8932, cap_off: 0x4C,
             low: 100, rearm: 150, citizen_first: 0x32, citizen_last: 0x33, idle_off: 0xDC,
             on_map_off: 0x82,
             age_first: 544, age_last: 550, seen_fns: [0x607A60, 0x62E1A0], now_fns: [0x62E130],
             fns: {take_damage: 0x652020, die: 0x647080, train: 0x62F9B0, activate: 0x623E20, gain_tech: 0x6DCB60,
                   capture_city: 0x733380, unit_swap: 0x6118D0, build_swap: 0xBAD}};
const out = {};
out.on = evOn(true, cfg);
const TD = 0x652020;
// hits: yours (attacker seen), the same victim again within 75 frames (dropped), player 2's unseen #6, a dead one
enter(TD, 0x4000, [1, 0, 0, 0, 0, 0, 5, 1]);
enter(TD, 0x4000, [1, 0, 0, 0, 0, 0, 5, 1]);
enter(TD, 0x6000, [1, 0, 0, 0, 0, 0, 12, 0]);
mem[0x6000 + 8] = 0; enter(TD, 0x6000, [1, 0, 0, 0, 0, 0, 12, 0]); mem[0x6000 + 8] = 1;
FRAME = 180; enter(TD, 0x4000, [1, 0, 0, 0, 0, 0, -1, -1]);       // 80 frames later: again (attrition)
const t = enter(0x62F9B0, 0x8000, [0x60]); leave(0x62F9B0, t, 6);  // player 2's Barracks trains #6
enter(0x623E20, 0x8000, [0, 1, 1]);                                  // finished
enter(0x623E20, 0x8000, [1, 1, 0]);                                  // a capture's activate: not "finished"
enter(0x6DCB60, 0xE3A390 + 0x6EEC, [600], 0x62854D);                // player 2 researches (Build::finished)
enter(0x647080, 0x5000, [0, 0, 0]);                                  // player 2's #5 dies, seen
out.drain1 = evDrain();
// In sight: the agent keeps only yours and what you see
evOn(true, Object.assign({}, cfg, {keep_all: false}));
enter(TD, 0x6000, [1, 0, 0, 0, 0, 0, 12, 0]);                       // not seen: not kept, asked again after 15
seenSet.add(0x6000); FRAME = 190;
enter(TD, 0x6000, [1, 0, 0, 0, 0, 0, 12, 0]);                       // 10 frames on: not asked yet
FRAME = 200;
enter(TD, 0x6000, [1, 0, 0, 0, 0, 0, 12, 0]);                       // 20 frames on, now seen: kept
seenSet.delete(0x6000);
enter(0x6DCB60, 0xE3A390 + 0x6EEC, [600]);
enter(0x6DCB60, 0xE3A390 + 0x6EEC, [545]);                          // an age: shown to everyone
enter(0x733380, 0x123, [2, 0, 1]);                                   // player 3 takes player 2's city: not you
enter(0x733380, 0x123, [0, 0, 1]);                                   // you take player 2's city
out.drain2 = evDrain();
// the ring of 8 overflows
evOn(true, cfg);
for (let i = 0; i < 11; i++) { FRAME = 1000 + 100 * i; enter(TD, 0x4000, [1, 0, 0, 0, 0, 0, -1, -1]); }
out.drain3 = evDrain();
// a switch to In sight drops what In sight would hide and the count of what was lost before it
for (let i = 0; i < 9; i++) enter(0x6DCB60, 0xE3A390 + 0x6EEC, [600 + i]);
enter(0x647080, 0x6000, [0, 0, 0]);
enter(0x647080, 0x4000, [0, 0, 0]);
evOn(true, Object.assign({}, cfg, {keep_all: false}));
out.drain4 = evDrain();
// the polls: spotted (not player 3, whose sight you share), idle citizens, resources
FRAME = 5000;
evPoll(); evPoll();
out.drain5 = evDrain();
FRAME = 5015; mem[0xA00000 + 8] = (40 ^ 0x8221) >>> 0; mem[0xA00000 + 0x4C] = (1 ^ 0x8932) >>> 0;
seenSet.add(0x6000);                                                 // player 2's #6 walks into sight
evPoll(); evPoll();
out.drain6 = evDrain();
FRAME = 5030; evPoll(); evPoll();
out.drain7 = evDrain();
// a new match in the same game: the frame goes back; the first sweep learns, then #6 comes into sight again
FRAME = 30; evPoll(); evPoll();
out.drain8 = evDrain();
FRAME = 45; seenSet.delete(0x6000); evPoll(); evPoll();
FRAME = 60; seenSet.add(0x6000); evPoll(); evPoll();
out.drain9 = evDrain();
out.statusOn = evStatus();
out.off = evOn(false);
out.detached = detached;
out.drainOff = evDrain();
out.calls = calls;
console.log(JSON.stringify(out));
'''


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentEventsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        src = AGENT_SRC
        block = ''.join(src[src.index(a):src.index(b)] for a, b in BLOCKS)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'events_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', block), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        if out.returncode != 0:
            raise AssertionError(out.stderr)
        cls.r = json.loads(out.stdout)

    def kinds(self, drain):
        return [(events.KIND_NAMES[e[0]], e[2], e[3]) for e in drain['events']]

    def test_attach_and_failure(self):
        self.assertTrue(self.r['on']['on'])
        self.assertEqual(self.r['on']['failed'], {'build_swap': 'unable to intercept function at 0xbad'})
        self.assertIn('take_damage', self.r['on']['hooks'])

    def test_engine_records_everything(self):
        d = self.r['drain1']
        self.assertEqual(self.kinds(d), [('attacked', 0, 12), ('attacked', 1, 6), ('attacked', 0, 12),
                                         ('trained', 1, 6), ('finished', 1, 2001), ('tech', 1, -1),
                                         ('died', 1, 5)])
        first = d['events'][0]
        self.assertEqual(first[:9], [K['attacked'], 100, 0, 12, 30, 21, 0x5A, 1, 5])
        self.assertEqual(first[9], 3)           # yours (bit 0) and the attacker seen (bit 1)
        self.assertEqual(d['events'][1][9], 2)   # player 2's #6: not seen (bit 0 clear); the attacker, yours, is
        self.assertEqual(d['events'][2][7:9], [-1, -1])
        self.assertEqual(d['events'][3][6:9], [0x60, -1, 2001])
        self.assertEqual(d['events'][3][4:6], [80, 80])          # the new unit's tile, not the building's
        self.assertEqual(d['events'][5][6], 600)
        self.assertEqual(d['events'][5][8], 1)                  # researched: called from Build::finished
        self.assertEqual(d['events'][6][9], 1)
        self.assertEqual(d['dropped'], 0)

    def test_insight_keeps_yours_and_seen(self):
        self.assertEqual(self.kinds(self.r['drain2']), [('attacked', 1, 6), ('tech', 1, -1), ('city', 1, 0)])
        self.assertEqual(self.r['drain2']['events'][0][1], 200)  # a hit not kept held back only 15 frames
        self.assertEqual(self.r['drain2']['events'][1][6], 545)
        self.assertEqual(self.r['drain2']['events'][1][8], 0)    # granted: not from the research path

    def test_ring_overflow(self):
        d = self.r['drain3']
        self.assertEqual(len(d['events']), 8)
        self.assertEqual(d['dropped'], 3)
        self.assertEqual(d['events'][0][1], 1300)                  # the oldest were overwritten

    def test_switch_purges(self):
        d = self.r['drain4']
        self.assertEqual(self.kinds(d), [('died', 0, 12)])
        self.assertEqual(d['dropped'], 0)

    def test_polls(self):
        d5 = self.kinds(self.r['drain5'])
        self.assertEqual(d5, [('idle', 0, 45)])                    # the first sweep only learns (#5, #2001 in sight)
        d6 = self.r['drain6']['events']
        self.assertCountEqual([(events.KIND_NAMES[e[0]], e[2], e[3], e[7], e[8]) for e in d6],
                              [('low', 0, -1, 2, 40), ('cap', 0, -1, 0, 300), ('spotted', 1, 6, -1, -1)])
        self.assertEqual(self.r['drain7']['events'], [])           # no repeats
        self.assertNotIn(('spotted', 2, 3), self.kinds(self.r['drain6']))     # shared sight: an ally, not spotted

    def test_new_match(self):
        self.assertNotIn('spotted', [k for k, _w, _i in self.kinds(self.r['drain8'])])
        self.assertIn(('idle', 0, 45), self.kinds(self.r['drain8']))
        # #6 was spotted at frame 5015 of the last match: in this one it is news again
        self.assertEqual([k for k in self.kinds(self.r['drain9']) if k[0] == 'spotted'], [('spotted', 1, 6)])

    def test_off(self):
        self.assertFalse(self.r['off']['on'])
        self.assertEqual(self.r['detached'], 7)
        self.assertEqual(self.r['drainOff']['events'], [])
        self.assertTrue(self.r['statusOn']['on'])


if __name__ == '__main__':
    unittest.main()
