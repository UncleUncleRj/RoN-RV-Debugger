"""RON Revived's PLAY: the agent cfg's autoPlay, the event line, and the press and release under node."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import daemon  # noqa: E402
import game  # noqa: E402
from _game_fixtures import FakeSym, FakeTypes, no_frida  # noqa: E402


PLAY_LINE = 'play: pressed PLAY (RON Revived)'


class PlayTest(unittest.TestCase):
    """RON Revived's PLAY: the agent cfg's autoPlay (RVDBG_AUTO_PLAY), the event line, and hooks/revived-play.js's press
    and release run against a copy of RON Revived's wait loop (play_button.c c_play_wait) under node."""

    def setUp(self):
        no_frida(self)

    def cfg(self):
        g = game.Game(FakeSym(), FakeTypes)
        with mock.patch.object(game, 'd3dgl_cfg', lambda: {}):
            return g.agent_cfg()

    def test_auto_play_cfg(self):
        with mock.patch.dict(os.environ, {'RVDBG_AUTO_PLAY': '0'}):
            self.assertIs(self.cfg()['autoPlay'], False)
        with mock.patch.dict(os.environ):
            os.environ.pop('RVDBG_AUTO_PLAY', None)
            self.assertIs(self.cfg()['autoPlay'], True)
        with mock.patch.dict(os.environ, {'RVDBG_AUTO_PLAY': '1'}):
            self.assertIs(self.cfg()['autoPlay'], True)

    def test_revived_winmm_cfg(self):
        # the older RON Revived (winmm.dll with ron_camera.ini in the game folder) gets the same press
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(game, 'GAME', Path(tmp)):
            self.assertIs(self.cfg()['revivedWinmm'], False)
            (Path(tmp) / 'winmm.dll').write_bytes(b'MZ')
            self.assertIs(self.cfg()['revivedWinmm'], False)       # a winmm.dll alone may be another program's
            (Path(tmp) / 'ron_camera.ini').write_text('[qol]\r\nplay_button=1\r\n', encoding='utf-8')
            self.assertIs(self.cfg()['revivedWinmm'], True)

    def test_play_event_logged(self):
        g = game.Game(None, lambda: None)
        published = []
        g.hub = types.SimpleNamespace(publish=published.append)
        g._on_message({'type': 'send', 'payload': {'type': 'play', 'frame': 12}}, None)
        self.assertTrue(g.drain())                  # handled by the message worker (Game._on_message)
        evs, _ = g.events_since(0, ('log',))
        self.assertEqual([e['text'] for e in evs], [PLAY_LINE])
        self.assertEqual(evs[0]['frame'], 12)
        log = [e for e in published if e['type'] == 'log']
        acts = [e for e in published if e['type'] == 'action']
        self.assertEqual([e['text'] for e in log], [PLAY_LINE])
        self.assertEqual(len(acts), 1)
        self.assertEqual((acts[0]['source'], acts[0]['op'], acts[0]['result']['lines']),
                         ('engine', 'play', [PLAY_LINE]))
        d = daemon.Daemon(sym=FakeSym(), types=FakeTypes(), game_factory=lambda dd: g)
        d.game = g
        rep = d.handle({'op': 'log', 'args': {'grep': '^play:'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['lines'][1:], ['  f12 ' + PLAY_LINE])

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_press_and_release_against_revived_loop(self):
        src = game.AGENT_SRC
        begin, end = src.index(PLAY_BLOCK_BEGIN), src.index(PLAY_BLOCK_END)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'play_harness.js'
            script.write_text(PLAY_HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        first = r['first']
        self.assertEqual((first['broke'], first['key'], first['passes']), (True, 0x0D, 1))
        self.assertEqual(first['events'], [{'type': 'play', 'frame': 7, 'text': 'pressed PLAY (RON Revived)'}])
        self.assertEqual(first['gameSawEnter'], 0)              # the game's own queries never see the key
        self.assertFalse(first['heldAfter'])
        self.assertEqual(r['unarmed'], {'broke': False, 'events': 0})        # one press per wait
        self.assertEqual((r['rearmed']['broke'], r['rearmed']['events']), (True, 1))
        self.assertEqual(r['off'], {'broke': False, 'events': 0})            # RVDBG_AUTO_PLAY=0
        self.assertEqual(r['mp'], {'broke': False, 'events': 0})
        self.assertEqual(r['gameSpace'], {'events': 0, 'held': False})       # Space asked by the game itself
        self.assertEqual(r['agentEnter'], {'broke': True, 'events': 0, 'released': True})   # the agent's own Enter
        self.assertEqual(r['dropped'], {'held': False, 'timers': 0})         # a hold nobody asked about
        # the older build's wait runs in winmm.dll in the game folder: pressed only when cfg.revivedWinmm says it
        # is there, and never for the system's own winmm.dll
        self.assertEqual(r['winmmOff'], {'broke': False, 'events': 0})
        self.assertEqual(r['winmmOn'], {'broke': True, 'key': 0x0D, 'events': 1})
        self.assertEqual(r['systemWinmm'], {'broke': False, 'events': 0})


PLAY_BLOCK_BEGIN = "// -- RON Revived's PLAY"


PLAY_BLOCK_END = "// -- end of RON Revived's PLAY"


# hooks/revived-play.js's PLAY block with the agent's globals stubbed, driven by a JS copy of RON Revived's wait loop
# (play_button.c c_play_wait: was_* before the loop; per pass idle, then left button, Enter, Space while the
# game is in front; break on a new Enter or Space; then wait for the key's release).
PLAY_HARNESS = r'''
const vi = {keys: new Uint8Array(256)};
let sent = [];
function send(m) { sent.push(m); }
function frame() { return 7; }
let mp = false;
function isMp() { return mp; }
const timers = new Map();
let timerN = 0;
function setTimeout(fn, ms) { timers.set(++timerN, fn); return timerN; }
function clearTimeout(id) { timers.delete(id); }
const MODULES = {
  REV: {name: 'Ron Revived.DLL', path: 'C:\\Games\\Rise of Nations\\plugins\\Ron Revived.DLL'},
  OLDWINMM: {name: 'WINMM.dll', path: 'C:\\Games\\Rise of Nations\\WINMM.dll'},
  SYSWINMM: {name: 'winmm.dll', path: 'C:\\Windows\\SysWOW64\\winmm.dll'},
  GAME: {name: 'riseofnations.exe', path: 'C:\\Games\\Rise of Nations\\riseofnations.exe'},
};
const Process = {findModuleByAddress(a) { return a === 'NONE' ? null : MODULES[a]; }};
/*BLOCK*/
const isDown = (vk, ret) => (asyncKeyState(vk, ret) & 0x8000) !== 0;
let gameSawEnter = 0;
function playWait(maxPasses, onIdle, mod) {
  const down = (vk) => isDown(vk, mod || 'REV');
  let wasMouse = down(0x01), wasEnter = down(0x0D), wasSpace = down(0x20);
  let key = 0, passes = 0;
  for (;;) {
    if (++passes > maxPasses) return {broke: false};
    if (onIdle) onIdle(passes);
    if (isDown(0x0D, 'GAME') || isDown(0x0D, 'NONE')) gameSawEnter++;     // idle(): the game's own polls
    const mouse = down(0x01), enter = down(0x0D), space = down(0x20);
    if ((enter && !wasEnter) || (space && !wasSpace)) { key = enter ? 0x0D : 0x20; break; }
    wasMouse = mouse; wasEnter = enter; wasSpace = space;
  }
  let n = 0;
  while (key && down(key)) {
    if (++n > 20) return {broke: true, key: key, passes: passes, stuck: true};
    if (key === 0x0D && vi.keys[0x0D]) vi.keys[0x0D] = 0;             // the agent lets go of its own key
  }
  return {broke: true, key: key, passes: passes};
}
function run(maxPasses, onIdle, mod) {
  sent = []; const r = playWait(maxPasses, onIdle, mod); r.events = sent.length; return r;
}
const out = {};
pb.auto = true;
sent = [];
const first = playWait(20);
first.events = sent;
first.gameSawEnter = gameSawEnter;
first.heldAfter = pb.held;
out.first = first;
const u = run(20); out.unarmed = {broke: u.broke, events: u.events};
playRearm();
const ra = run(20); out.rearmed = {broke: ra.broke, events: ra.events};
playRearm(); pb.auto = false;
const off = run(20); out.off = {broke: off.broke, events: off.events};
pb.auto = true; mp = true;
const m = run(20); out.mp = {broke: m.broke, events: m.events};
mp = false;
sent = []; isDown(0x20, 'GAME'); isDown(0x20, 'NONE'); out.gameSpace = {events: sent.length, held: pb.held};
pb.auto = false;
const ag = run(20, (n) => { if (n === 2) vi.keys[0x0D] = 0x80; });      // the agent presses Enter in pass 2
out.agentEnter = {broke: ag.broke, events: ag.events, released: vi.keys[0x0D] === 0};
pb.auto = true; playRearm();
sent = []; isDown(0x20, 'REV');
for (const fn of [...timers.values()]) fn();
out.dropped = {held: pb.held, timers: timers.size};
const game = 'C:/Games/Rise of Nations/riseofnations.exe';      // Frida's path of the exe (any slash, any case)
playSetup({autoPlay: true, revivedWinmm: false}, game); playRearm();
const wo = run(20, null, 'OLDWINMM'); out.winmmOff = {broke: wo.broke, events: wo.events};
playSetup({autoPlay: true, revivedWinmm: true}, game); playRearm();
const sw = run(20, null, 'SYSWINMM'); out.systemWinmm = {broke: sw.broke, events: sw.events};
const wn = run(20, null, 'OLDWINMM'); out.winmmOn = {broke: wn.broke, key: wn.key, events: wn.events};
console.log(JSON.stringify(out));
'''


if __name__ == '__main__':
    unittest.main()
