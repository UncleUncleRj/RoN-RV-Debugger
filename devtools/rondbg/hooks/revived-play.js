// -- RON Revived's PLAY (headless runs) --------------------------------------------------------------
// RON Revived holds every single-player match start at its PLAY button until the button is clicked, or
// Enter or Space goes down, while the game's window is in front (GetForegroundWindow answers with it in
// headless runs). Its wait loop asks GetAsyncKeyState for the left button, Enter and Space, in that order:
// once before the loop and again on every pass. A Space query from RON Revived's own module therefore means
// that wait is running. The engine then holds Enter for RON Revived's queries only, until one of its Enter
// queries has seen it down: the loop sees one press, and on its next query the release. Nothing else, the
// game included, sees the key. One press and one 'play' event per wait; Game::loop running (the match has
// begun) arms it again for the next match start. Off with RVDBG_AUTO_PLAY=0 (cfg.autoPlay).
// The wait runs in RON Revived.dll (a loader plugin) or, in RON Revived's older build, in winmm.dll in the
// game's own folder (a proxy of the system's winmm.dll with the same wait loop; cfg.revivedWinmm when its
// ron_camera.ini sits beside it). The system's own winmm.dll, in another folder, never counts.
// rpc install sets it up (playSetup), Game::loop arms it again (playRearm), and the key queries reach playKey
// through input-hooks.js (headless runs) or youKeyHook (the person's own game, from rpc early). Python: game.py
// (cfg.autoPlay, cfg.revivedWinmm).
const VK_RETURN = 0x0D;
const VK_SPACE = 0x20;
const PLAY_MODULE = 'ron revived.dll';
const PLAY_WINMM = 'winmm.dll';
const PLAY_HOLD_MS = 3000;          // a hold RON Revived never asks about again is dropped
// the press: wanted, armed for the next wait, Enter held now and its timer, presses made, the older build's folder
const pb = {auto: false, armed: true, held: false, timer: null, presses: 0, winmmDir: null};

function dirOf(path) {              // a file's folder, lower case, with backslashes and a trailing one
  const p = String(path).replace(/\//g, '\\').toLowerCase();
  return p.slice(0, p.lastIndexOf('\\') + 1);
}

// at install: whether to press PLAY, and the older build's folder (the exe's: its winmm.dll loads from there)
function playSetup(cfg, exePath) {
  pb.auto = !!cfg.autoPlay;
  pb.winmmDir = cfg.revivedWinmm && exePath ? dirOf(exePath) : null;
}

function fromRevived(ret) {
  let m = null;
  try { m = Process.findModuleByAddress(ret); } catch (e) { return false; }
  if (m === null) return false;
  const name = m.name.toLowerCase();
  if (name === PLAY_MODULE) return true;
  return pb.winmmDir !== null && name === PLAY_WINMM && dirOf(m.path) === pb.winmmDir;
}

function playRelease() {
  pb.held = false;
  if (pb.timer !== null) { clearTimeout(pb.timer); pb.timer = null; }
}

// Game::loop: a match is running, so the next match start gets its press
function playRearm() { if (!pb.held) pb.armed = true; }

// RON Revived's PLAY wait asking GetAsyncKeyState for vk from ret: true when the answer must be "down" (the held
// Enter, seen once); a Space query arms the press. Anything else: false, the caller's own answer stands.
function playKey(vk, ret) {
  if (!(pb.auto && (vk === VK_SPACE || (vk === VK_RETURN && pb.held)) && fromRevived(ret))) return false;
  if (vk === VK_SPACE) {
    if (pb.armed && !pb.held && !isMp()) {
      pb.armed = false;
      pb.held = true;
      pb.presses++;
      pb.timer = setTimeout(playRelease, PLAY_HOLD_MS);
      send({type: 'play', frame: frame(), text: 'pressed PLAY (RON Revived)'});
    }
    return false;
  }
  playRelease();                    // seen down once: its next query sees the release
  return true;
}

// GetAsyncKeyState in headless runs: the virtual keys, plus the Enter press RON Revived's PLAY wait gets
function asyncKeyState(code, ret) {
  const vk = code & 0xFF;
  let down = (vi.keys[vk] & 0x80) !== 0;
  if (playKey(vk, ret)) down = true;
  return down ? -32768 : 0;
}

// GetAsyncKeyState in the person's own game (You play): the real answer, except the Enter press RON Revived's
// PLAY wait gets (an attach, not a replacement: the person's keys reach the game as always)
function youKeyHook() {
  const a = findExport(['user32.dll'], 'GetAsyncKeyState');
  if (!a) return false;
  keep.push(Interceptor.attach(a, {
    onEnter(args) { this.vk = args[0].toInt32() & 0xFF; this.ret = this.returnAddress; },
    onLeave(rv) {
      if ((this.vk === VK_SPACE || this.vk === VK_RETURN) && playKey(this.vk, this.ret)) rv.replace(ptr(0xFFFF8000));
    },
  }));
  return true;
}
// -- end of RON Revived's PLAY ------------------------------------------------------------------------
