// rondbg agent (Frida 17), loaded into riseofnations.exe by game.py.
// The script is the files of hooks/, which game.py (agent_source) joins in AGENT_PARTS order, each after a line
// naming its file, and loads with one create_script: the parts share one scope, so a part may use what any other
// part declares. The parts keep three rules: no import or export, no second script, and this part first ('use
// strict' below applies to the whole script only as its first statement).
// This part: the shared state (st, F, BASE, SIZE, keep) and the address and memory helpers every part uses.
// The script knows addresses and byte layouts only; names, formatting and safety rules live in Python.
// Addresses from Python are stock VAs (image base 0x400000); va() rebases them on the live exe.
'use strict';

const IMG = 0x400000;                  // the stock image base the addresses from Python are relative to
const OPT_BYTES = 30;                  // GameInfo::data, uchar[0x1e]: one byte per setup option
let BASE = null;                       // the live exe's base and size, set by rpc early or install
let SIZE = 0;
const keep = [];                       // NativeCallbacks and listeners that must stay alive
const F = {};                          // engine functions
const SAVE_MS = 30000;                 // a save under way for longer than this has not come back (saving)
const st = {                           // the job queue and waits, the pump's counters, the game's addresses
  queue: [], waits: [], draining: false, budgetMs: 2,
  lastPump: 0, pumpCalls: 0, loopCalls: 0, mainTid: null, frames: 0,
  matches: 0,                   // matches set up (new or loaded) since the script came in
  savingSince: 0,               // when the save being written began (Date.now), 0: none
  hooks: {}, capture: null, odsInW: {},
  frameAddr: null, playingAddr: null, mpAddr: null, mpMask: 0, autoAddr: null, consoleWinPtr: null,
  steamInit: null,      // what SteamAPI_Init returned (true: Steam running and signed in), null until it has run
};

function va(x) { return BASE.add(x - IMG); }
function toVa(p) {
  const off = ptr(p).sub(BASE);
  if (off.compare(ptr(SIZE)) >= 0) return null;
  return off.toUInt32() + IMG;
}
function hex(ab) {
  const u = new Uint8Array(ab);
  let s = '';
  for (let i = 0; i < u.length; i++) s += (u[i] < 16 ? '0' : '') + u[i].toString(16);
  return s;
}
function findExport(mods, name) {
  for (const m of mods) {
    const mod = Process.findModuleByName(m);
    if (mod) {
      const a = mod.findExportByName(name);
      if (a) return a;
    }
  }
  return null;
}
function frame() { return st.frameAddr ? st.frameAddr.readS32() : -1; }
function playing() { return st.playingAddr ? st.playingAddr.readS32() : 0; }
// The game writes a save now, with Game::playing at 0 meanwhile. An exception can unwind SaveGame::do_save without its
// onLeave, and the end of the match would then pass for a save: so only for SAVE_MS, far more than a save should need,
// as taking a slow save for the end would lose the plan, while a late word of the end costs only the wait.
function saveBegins() { st.savingSince = Date.now(); }
function saveEnds() { st.savingSince = 0; }
function saving() { return st.savingSince !== 0 && Date.now() - st.savingSince < SAVE_MS; }
function isMp() { return st.mpAddr ? (st.mpAddr.readU8() & st.mpMask) !== 0 : false; }
// ScenarioFuncSet::is_paused: turn_control+0x10 & 1 (semaphore bit 0)
function isPaused() { return st.pauseAddr ? (st.pauseAddr.readU8() & 1) !== 0 : false; }

function stringText(p) {
  // engine String: text pointer from String::str(), length curr_len (+0x8, ushort)
  const w = F.str(p);
  if (w.isNull()) return '';
  const n = p.add(8).readU16();
  return n ? w.readUtf16String(Math.min(n, 4000)) : '';
}

function listNodes(list) {
  // LinkListBase: length (+L.length), head_node (+L.head); LLNode: next at +L.node_next
  const L = st.cons;
  const n = Math.min(list.add(L.length).readS32(), 100000);
  const out = [];
  let p = list.add(L.head).readPointer();
  const first = p;
  for (let i = 0; i < n && !p.isNull(); i++) {
    out.push(p);
    p = p.add(L.node_next).readPointer();
    if (p.equals(first)) break;
  }
  return out;
}
