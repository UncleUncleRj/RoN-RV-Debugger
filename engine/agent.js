// rondbg agent (Frida 17), loaded into riseofnations.exe by game.py.
// It knows addresses and byte layouts only; names, formatting and safety rules live in Python.
// Addresses from Python are stock VAs (image base 0x400000); va() rebases them on the live exe.
'use strict';

const IMG = 0x400000;
const OPT_BYTES = 30;                  // GameInfo::data, uchar[0x1e]: one byte per setup option
let BASE = null;
let SIZE = 0;
const keep = [];                       // NativeCallbacks and listeners that must stay alive
const F = {};                          // engine functions
const st = {
  queue: [], waits: [], draining: false, budgetMs: 2,
  lastPump: 0, pumpCalls: 0, loopCalls: 0, mainTid: null, frames: 0,
  hooks: {}, capture: null, odsInW: {},
  frameAddr: null, playingAddr: null, mpAddr: null, mpMask: 0, autoAddr: null, consoleWinPtr: null,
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

// -- jobs on the main thread ---------------------------------------------------------------
function finish(j, val, err) {
  if (j.done) return;
  j.done = true;
  clearTimeout(j.timer);
  if (err) j.reject(err instanceof Error ? err : new Error('' + err)); else j.resolve(val);
}

function waitReached(j) {
  const a = j.args;
  if (a.frame !== undefined) return frame() >= a.frame;
  if (a.playing) return playing() !== 0;
  if (a.menu) return playing() === 0 && st.pumpCalls > 0;
  if (a.pump) return st.pumpCalls > 0;
  return true;
}

function checkWaits() {
  if (!st.waits.length) return;
  const left = [];
  for (const j of st.waits) {
    if (j.done) continue;
    let ok = false;
    try { ok = waitReached(j); } catch (e) { finish(j, null, e); continue; }
    if (ok) finish(j, {frame: frame(), playing: playing()}); else left.push(j);
  }
  st.waits = left;
}

function runJob(j) {
  const a = j.args;
  try {
    if (j.kind === 'console') {
      if (isMp()) throw new Error('refused: this is a multiplayer game');
      const cw = st.consoleWinPtr.readPointer();
      if (cw.isNull()) throw new Error('the console object does not exist yet (MiscAccess::console_win is null)');
      // Replies are lines added to ConsoleWin::text (a ConsLinkList). Hooks don't fire on this thread
      // while it runs inside our modal_idle callback, so read the list: nodes that weren't there before.
      const L = st.cons;
      const list = cw.add(L.text);
      const maxp = list.add(L.max_lines);
      const oldMax = maxp.readS32();
      const before = new Set(listNodes(list).map(String));
      maxp.writeS32(100000);
      const s = Memory.alloc(0x40);
      F.ctor(s, Memory.allocAnsiString(a.line));
      let r;
      let lines = [];
      try {
        r = F.parse(cw, s, 0, 0);
      } finally {
        F.dtor(s);
        lines = listNodes(list).filter((n) => !before.has(n.toString())).map((n) => {
          try { return stringText(n.add(L.node_data)); } catch (e) { return '<unreadable>'; }
        }).reverse();                     // the list keeps the newest line at its head
        maxp.writeS32(oldMax);
      }
      finish(j, {ret: r, lines: lines, frame: frame()});
    } else if (j.kind === 'call') {
      const fn = new NativeFunction(a.va ? va(a.va) : ptr(a.addr), a.ret || 'int', a.types, a.conv || 'mscdecl');
      const argv = a.values.map((v, i) => {
        const t = a.types[i];
        if (t === 'pointer') return typeof v === 'string' && v.startsWith('str:') ? Memory.allocAnsiString(v.slice(4)) : ptr(v);
        return v;
      });
      const r = fn.apply(null, argv);
      finish(j, {ret: r === undefined ? null : r.toString()});
    } else if (j.kind === 'input') {
      if (!vi.on) throw new Error('virtual input needs a headless run');
      if (vi.job) throw new Error('another input action is still running');
      vi.job = j; vi.steps = a.steps; vi.i = 0; vi.wait = 0; vi.waitUntil = 0; vi.startPass = st.pumpCalls;
      vi.modalBefore = isModal();
      return;                                        // inputTick finishes it over the next passes
    } else if (j.kind === 'tile') {
      finish(j, tileQuery(a));                      // the tile query section at the end of this file
    } else if (j.kind === 'sees') {
      finish(j, seesQuery(a));                      // the Sight section at the end of this file
    } else if (j.kind === 'order') {
      finish(j, orderRun(a));                       // the Orders section at the end of this file
    } else if (j.kind === 'read') {
      finish(j, {hex: hex(ptr(a.addr).readByteArray(a.n))});
    } else if (j.kind === 'write') {
      const p = ptr(a.addr);
      const bytes = [];
      for (let i = 0; i < a.hex.length; i += 2) bytes.push(parseInt(a.hex.substr(i, 2), 16));
      p.writeByteArray(bytes);
      finish(j, {written: bytes.length});
    } else {
      throw new Error('unknown job ' + j.kind);
    }
  } catch (e) {
    if (('' + e.message).indexOf('system error') >= 0) {
      // a C++ exception (or SEH) left the game function; the game's own outer handlers never saw it
      e = new Error('the game raised an exception inside ' + j.kind + ' (for example a bad eval or script); ' +
                    'the call was abandoned and the game carried on, but check its state');
    }
    finish(j, null, e);
  }
}

function pump() {
  st.pumpCalls++;
  st.lastPump = Date.now();
  if (st.mainTid === null) st.mainTid = Process.getCurrentThreadId();
  holdActive();
  sendActivateOnce();
  loadCap();
  inputTick();
  if (!st.draining && st.queue.length) {
    st.draining = true;
    const t0 = Date.now();
    try {
      while (st.queue.length && Date.now() - t0 < st.budgetMs) {
        const j = st.queue.shift();
        if (!j.done) runJob(j);
      }
    } finally {
      st.draining = false;
    }
  }
  checkWaits();
}

function timeoutText(j, ms) {
  const age = st.lastPump ? Date.now() - st.lastPump : -1;
  if (j.kind === 'wait') {
    return 'wait ' + JSON.stringify(j.args) + ' not reached within ' + ms + ' ms (frame ' + frame() +
      ', playing ' + playing() + ', last pump ' + age + ' ms ago)';
  }
  if (age < 0) return 'pump never ran: System::modal_idle has not been called yet (deadline ' + ms + ' ms)';
  if (age > 500) return 'pump stalled for ' + age + ' ms: System::modal_idle is not being called (deadline ' + ms + ' ms)';
  return 'deadline of ' + ms + ' ms passed with the pump running';
}

// -- headless (notes/headless-play.md section 1) ---------------------------------------------
// The renderer draws and presents only while d3dgl's MessageHandler::is_active is set, and only
// MessageHandler::OnActivate writes it. Headless runs hold it at 1 through a pointer (the default)
// or patch its two readers (the fallback), and keep the window off-screen and off the taskbar.
const hl = {
  on: false, draw: false, activation: null, cfg: null, d3: null, hwnd: null, offX: 0, offY: 0,
  drawn: 0, flips: 0, presented: 0, activeCleared: 0, held: false, activateSent: false, blocked: {},
  error: null, cloaked: false, popups: [],
};
const U = {};

function u32fn(name, ret, args) {
  const a = findExport(['user32.dll'], name);
  return a ? new NativeFunction(a, ret, args, 'stdcall') : null;
}

function matchHex(p, pat) {
  const n = pat.length / 2;
  const d = new Uint8Array(p.readByteArray(n));
  for (let i = 0; i < n; i++) {
    const h = pat.substr(i * 2, 2);
    if (h !== '??' && parseInt(h, 16) !== d[i]) return false;
  }
  return true;
}

function holdActive() {
  if (!hl.d3 || hl.activation !== 'pointer') return;
  try {
    if (hl.held && hl.d3.isActive.readS32() === 0) hl.activeCleared++;
    hl.d3.isActive.writeS32(1);
    hl.d3.dmt.writeS32(1);
    hl.held = true;
  } catch (e) { hl.error = 'holding is_active: ' + e.message; }
}

function sendActivateOnce() {
  // one WM_ACTIVATE (WA_ACTIVE) through the game's own window procedure: its activation path runs,
  // the real foreground does not change. Runs on the main thread from the pump.
  if (!hl.draw || hl.activateSent || !hl.hwnd || !hl.d3 || !U.SendMessageW) return;
  hl.activateSent = true;
  try { U.SendMessageW(hl.hwnd, 0x0006, ptr(1), ptr(0)); } catch (e) { hl.error = 'WM_ACTIVATE: ' + e.message; }
}

function applyPatch() {
  const o = hl.cfg.off;
  const orig = hl.cfg.orig;
  const b = hl.d3.base;
  const iwa = b.add(o.is_window_active + orig.is_window_active[0]);
  const je = b.add(o.flip + orig.flip[0]);
  if (!matchHex(iwa, orig.is_window_active[1]) || !matchHex(je, orig.flip[1])) {
    hl.error = 'patch refused: d3dgl.dll bytes differ from the expected ones';
    return false;
  }
  Memory.patchCode(iwa, 6, (code) => { code.writeByteArray([0xB8, 0x01, 0x00, 0x00, 0x00, 0xC3]); });  // mov eax,1; ret
  Memory.patchCode(je, 2, (code) => { code.writeByteArray([0x90, 0x90]); });                         // present always
  hl.activation = 'patch';
  return true;
}

function onD3dgl(mod) {
  if (hl.d3 || !hl.cfg) return;
  const o = hl.cfg.off;
  const b = mod.base;
  hl.d3 = {base: b, isActive: b.add(o.is_active), dmt: b.add(o.dont_minimize_on_tab)};
  if (!matchHex(b.add(o.is_window_active), hl.cfg.orig.is_window_active[1])) {
    hl.error = 'd3dgl.dll is not the expected build: headless drawing off';
    hl.draw = false;
  }
  if (hl.draw) {
    if (hl.activation === 'patch') {
      if (!applyPatch()) hl.activation = null;
    } else {
      hl.activation = 'pointer';
      // the game's own deactivation (ClipCursor, minimise) never runs: every call sees "active"
      keep.push(Interceptor.attach(b.add(o.on_activate), { onEnter() { this.context.edx = ptr(1); } }));
      holdActive();
    }
  }
  keep.push(Interceptor.attach(b.add(o.flip), {
    onEnter() {
      hl.flips++;
      if (hl.activation === 'patch' || hl.d3.isActive.readS32() !== 0) hl.presented++;
      if (cap.ready) capOnFlip(this.context.ecx);
    },
  }));
  send({type: 'log', src: 'H', frame: frame(), text: 'd3dgl.dll at ' + b + ', activation ' + (hl.activation || 'off')});
}

function watchD3dgl() {
  const m = Process.findModuleByName('d3dgl.dll');
  if (m) { onD3dgl(m); return; }
  if (typeof Process.attachModuleObserver === 'function') {
    keep.push(Process.attachModuleObserver({
      onAdded(mod) { if (mod.name.toLowerCase() === 'd3dgl.dll') onD3dgl(mod); },
    }));
    return;
  }
  const ldr = findExport(['ntdll.dll'], 'LdrLoadDll');
  keep.push(Interceptor.attach(ldr, {
    onLeave() { if (!hl.d3) { const d = Process.findModuleByName('d3dgl.dll'); if (d) onD3dgl(d); } },
  }));
}

function isOurs(h) { return hl.hwnd !== null && h.equals(hl.hwnd); }

function blockCall(name, ret, args, value) {
  const a = findExport(['user32.dll'], name);
  if (!a) return;
  hl.blocked[name] = 0;
  const cb = new NativeCallback(function () {
    hl.blocked[name]++;
    return typeof value === 'function' ? value.apply(null, arguments) : value;
  }, ret, args, 'stdcall');
  Interceptor.replace(a, cb);
  keep.push(cb);
}

function cloakWindow(h) {
  // DWMWA_CLOAK: composed by DWM but never shown. The renderer needs its window on a monitor
  // ("Could not fetch active DXGI output!" off every monitor, run 2026-11-29-072), so headless means
  // cloaked in place, at the bottom of the z-order, off the taskbar, never activated.
  const dwm = Process.findModuleByName('dwmapi.dll') || Module.load('dwmapi.dll');
  const set = new NativeFunction(dwm.getExportByName('DwmSetWindowAttribute'), 'int',
                                 ['pointer', 'uint', 'pointer', 'uint'], 'stdcall');
  const one = Memory.alloc(4);
  one.writeU32(1);
  return set(h, 13, one, 4);
}

const POPUP_ANSWER = {0: 1, 1: 1, 2: 5, 3: 7, 4: 7, 5: 2, 6: 11};   // OK, OK, IGNORE, NO, NO, CANCEL, CONTINUE

function popup(caption, text, type) {
  const answer = POPUP_ANSWER[type & 0xF] || 1;
  hl.popups.push({frame: frame(), caption: caption, text: text, answer: answer});
  if (hl.popups.length > 50) hl.popups.shift();
  send({type: 'popup', frame: frame(), caption: caption, text: text, answer: answer});
  send({type: 'log', src: 'P', frame: frame(), text: 'pop-up "' + caption + '": ' + text.replace(/\s+/g, ' ').slice(0, 300) +
        ' -> answered ' + answer});
  return answer;
}

function headlessWindowHooks(opts) {
  hl.popups = [];
  U.SendMessageW = u32fn('SendMessageW', 'pointer', ['pointer', 'uint', 'pointer', 'pointer']);
  U.ShowWindow = u32fn('ShowWindow', 'int', ['pointer', 'int']);
  U.SetWindowPos = u32fn('SetWindowPos', 'int', ['pointer', 'pointer', 'int', 'int', 'int', 'int', 'uint']);
  const fixEx = (ex) => ((ex | 0x80 | 0x08000000) & ~0x40000) >>> 0;   // +TOOLWINDOW +NOACTIVATE -APPWINDOW
  for (const [name, wide] of [['CreateWindowExW', true], ['CreateWindowExA', false]]) {
    const a = findExport(['user32.dll'], name);
    if (!a) continue;
    keep.push(Interceptor.attach(a, {
      onEnter(args) {
        const c = args[1];
        if (c.compare(ptr(0x10000)) < 0) return;          // a class atom, not ours
        let cls = '';
        try { cls = wide ? c.readUtf16String(64) : c.readAnsiString(64); } catch (e) { return; }
        if (cls !== 'BigHugeClass') return;
        args[0] = ptr(fixEx(args[0].toUInt32()));
        const style = args[3].toUInt32();
        this.visible = (style & 0x10000000) !== 0;
        args[3] = ptr((style & ~0x10000000) >>> 0);       // created hidden; shown once cloaked
        this.ours = true;
      },
      onLeave(rv) {
        if (!this.ours || rv.isNull()) return;
        hl.hwnd = ptr(rv.toString());   // a copy: the return-value object reads 0 once the callback ends
        let hr = -1;
        try { hr = cloakWindow(rv); } catch (e) { hl.error = 'cloak: ' + e.message; }
        hl.cloaked = hr === 0;
        if (!hl.cloaked) hl.error = hl.error || 'DwmSetWindowAttribute(DWMWA_CLOAK) failed: ' + hr;
        U.SetWindowPos(rv, ptr(1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10);         // HWND_BOTTOM, NOSIZE|NOMOVE|NOACTIVATE
        if (this.visible) U.ShowWindow(rv, 4);                            // SW_SHOWNOACTIVATE
        send({type: 'log', src: 'H', frame: frame(), text: 'headless window ' + rv + (hl.cloaked ? ' cloaked' : ' NOT cloaked')});
      },
    }));
  }
  for (const name of ['SetWindowLongW', 'SetWindowLongA']) {
    const a = findExport(['user32.dll'], name);
    if (!a) continue;
    keep.push(Interceptor.attach(a, {
      onEnter(args) { if (isOurs(args[0]) && args[1].toInt32() === -20) args[2] = ptr(fixEx(args[2].toUInt32())); },
    }));
  }
  // message boxes can't be seen in a headless run: log them, answer them, never show them
  const mbt = findExport(['user32.dll'], 'MessageBoxTimeoutW');
  if (mbt) {
    const cb = new NativeCallback((h, text, caption, type, lang, ms) => {
      const t = text.isNull() ? '' : text.readUtf16String();
      const c = caption.isNull() ? '' : caption.readUtf16String();
      return popup(c, t, type);
    }, 'int', ['pointer', 'pointer', 'pointer', 'uint', 'uint16', 'uint'], 'stdcall');
    Interceptor.replace(mbt, cb);
    keep.push(cb);
  }
  for (const [name, wide] of [['MessageBoxIndirectW', true], ['MessageBoxIndirectA', false]]) {
    const a = findExport(['user32.dll'], name);
    if (!a) continue;
    const cb = new NativeCallback((pp) => {
      const rd = (q) => (q.isNull() ? '' : (wide ? q.readUtf16String() : q.readAnsiString()));
      return popup(rd(pp.add(12).readPointer()), rd(pp.add(8).readPointer()), pp.add(16).readU32());
    }, 'int', ['pointer'], 'stdcall');
    Interceptor.replace(a, cb);
    keep.push(cb);
  }
  // hands off the user's devices: nothing in the game may move, confine or synthesise them
  blockCall('ClipCursor', 'int', ['pointer'], 1);
  blockCall('SetCursorPos', 'int', ['int', 'int'], 1);
  blockCall('SendInput', 'uint', ['uint', 'pointer', 'int'], (n) => n);
  blockCall('mouse_event', 'void', ['uint', 'uint', 'uint', 'uint', 'pointer'], undefined);
  blockCall('keybd_event', 'void', ['uint8', 'uint8', 'uint', 'pointer'], undefined);
  headlessInputHooks();
  hl.on = true;
}

// -- virtual input (notes/headless-play.md section 3) ------------------------------------------
// In a headless run the game's cursor and key queries answer from this state only, so the user's
// real mouse and keyboard never reach the game; actions post window messages to the game window.
const vi = {on: false, x: 0, y: 0, keys: new Uint8Array(256), job: null, steps: null, i: 0, wait: 0,
            waitUntil: 0, startPass: 0, posted: 0};
const PAIRS = {0x10: [0xA0], 0x11: [0xA2], 0x12: [0xA4]};    // generic modifier -> left-hand key

function setKey(code, down) {
  vi.keys[code] = down ? 0x80 : 0;
  for (const c of PAIRS[code] || []) vi.keys[c] = down ? 0x80 : 0;
}

function mk() {
  let w = 0;
  if (vi.keys[1]) w |= 0x1;
  if (vi.keys[2]) w |= 0x2;
  if (vi.keys[0x10]) w |= 0x4;
  if (vi.keys[0x11]) w |= 0x8;
  if (vi.keys[4]) w |= 0x10;
  return w;
}

function lp(x, y) { return ((y & 0xFFFF) << 16 | (x & 0xFFFF)) >>> 0; }

function post(msg, w, l) {
  if (!hl.hwnd || hl.hwnd.isNull()) throw new Error('no game window yet');
  U.PostMessageW(hl.hwnd, msg, ptr(w >>> 0), ptr(l >>> 0));
  vi.posted++;
}

function doStep(s) {
  if (s.op === 'cursor') {
    vi.x = s.x; vi.y = s.y; vi.placed = true;
    post(0x200, mk(), lp(s.x, s.y));
  } else if (s.op === 'mouse') {
    const m = s.msg;
    if (m === 0x201 || m === 0x203) setKey(1, true);
    else if (m === 0x202) setKey(1, false);
    else if (m === 0x204 || m === 0x206) setKey(2, true);
    else if (m === 0x205) setKey(2, false);
    else if (m === 0x207) setKey(4, true);
    else if (m === 0x208) setKey(4, false);
    vi.x = s.x; vi.y = s.y; vi.placed = true;
    post(m, mk(), lp(s.x, s.y));
  } else if (s.op === 'wheel') {
    const pt = Memory.alloc(8);
    pt.writeS32(s.x); pt.add(4).writeS32(s.y);
    U.ClientToScreen(hl.hwnd, pt);
    post(0x20A, ((s.delta & 0xFFFF) << 16 | mk()) >>> 0, lp(pt.readS32(), pt.add(4).readS32()));
  } else if (s.op === 'key') {
    setKey(s.vk, s.down);
    post(s.sys ? (s.down ? 0x104 : 0x105) : (s.down ? 0x100 : 0x101), s.vk, s.lparam);
  } else if (s.op === 'char') {
    post(0x102, s.code, 1);
  }
}

function inputTick() {
  const j = vi.job;
  if (!j) return;
  if (j.done) { vi.job = null; return; }          // timed out on the Python side
  if (vi.wait > 0) { vi.wait--; return; }
  if (vi.waitUntil) { if (Date.now() < vi.waitUntil) return; vi.waitUntil = 0; }
  try {
    while (vi.i < vi.steps.length) {
      const s = vi.steps[vi.i++];
      if (s.op === 'gap') {
        vi.wait = s.passes || 0;
        if (s.ms) vi.waitUntil = Date.now() + s.ms;
        return;
      }
      doStep(s);
    }
  } catch (e) {
    vi.job = null;
    finish(j, null, e);
    return;
  }
  vi.job = null;
  finish(j, {frame: frame(), passes: st.pumpCalls - vi.startPass, modal: isModal(), modalBefore: vi.modalBefore,
             paused: isPaused(),
             x: vi.x, y: vi.y});
}

function isModal() { return st.modalPtr ? !st.modalPtr.readPointer().isNull() : false; }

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
const VK_RETURN = 0x0D;
const VK_SPACE = 0x20;
const PLAY_MODULE = 'ron revived.dll';
const PLAY_WINMM = 'winmm.dll';
const PLAY_HOLD_MS = 3000;          // a hold RON Revived never asks about again is dropped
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

// GetAsyncKeyState in headless runs: the virtual keys, plus the Enter press RON Revived's PLAY wait gets
function asyncKeyState(code, ret) {
  const vk = code & 0xFF;
  let down = (vi.keys[vk] & 0x80) !== 0;
  if (pb.auto && (vk === VK_SPACE || (vk === VK_RETURN && pb.held)) && fromRevived(ret)) {
    if (vk === VK_SPACE) {
      if (pb.armed && !pb.held && !isMp()) {
        pb.armed = false;
        pb.held = true;
        pb.presses++;
        pb.timer = setTimeout(playRelease, PLAY_HOLD_MS);
        send({type: 'play', frame: frame(), text: 'pressed PLAY (RON Revived)'});
      }
    } else {
      down = true;
      playRelease();                // seen down once: its next query sees the release
    }
  }
  return down ? -32768 : 0;
}
// -- end of RON Revived's PLAY ------------------------------------------------------------------------

function headlessInputHooks() {
  U.PostMessageW = u32fn('PostMessageW', 'int', ['pointer', 'uint', 'pointer', 'pointer']);
  U.ClientToScreen = u32fn('ClientToScreen', 'int', ['pointer', 'pointer']);
  U.GetClientRect = u32fn('GetClientRect', 'int', ['pointer', 'pointer']);
  const rep = (name, ret, args, fn) => {
    const a = findExport(['user32.dll'], name);
    if (!a) return false;
    const cb = new NativeCallback(fn, ret, args, 'stdcall');
    Interceptor.replace(a, cb);
    keep.push(cb);
    return true;
  };
  rep('GetCursorPos', 'int', ['pointer'], (pt) => {
    if (pt.isNull()) return 0;
    if (!vi.placed && hl.hwnd && !hl.hwnd.isNull()) {
      // start in the middle of the picture: at (0, 0) the game edge-scrolls the camera to the map corner
      const r = Memory.alloc(16);
      if (U.GetClientRect(hl.hwnd, r) && r.add(8).readS32() > 0) {
        vi.x = r.add(8).readS32() >> 1; vi.y = r.add(12).readS32() >> 1;
        vi.placed = true;
      }
    }
    pt.writeS32(vi.x); pt.add(4).writeS32(vi.y);
    if (hl.hwnd) U.ClientToScreen(hl.hwnd, pt);
    return 1;
  });
  rep('GetKeyState', 'int16', ['int'], (code) => (vi.keys[code & 0xFF] & 0x80 ? -128 : 0));
  // a function, not an arrow: Interceptor.replace binds this.returnAddress to the caller's return address
  rep('GetAsyncKeyState', 'int16', ['int'], function (code) { return asyncKeyState(code, this.returnAddress); });
  // the game's window is in front for the game itself (RON Revived's PLAY wait and its other "in front"
  // checks); before the window exists, the real answer
  const fg = findExport(['user32.dll'], 'GetForegroundWindow');
  const realFg = fg ? new NativeFunction(fg, 'pointer', [], 'stdcall') : null;   // inside the replacement: the original
  rep('GetForegroundWindow', 'pointer', [], () => (hl.hwnd && !hl.hwnd.isNull() ? hl.hwnd : realFg()));
  rep('GetKeyboardState', 'int', ['pointer'], (buf) => {
    if (buf.isNull()) return 0;
    buf.writeByteArray(vi.keys);
    return 1;
  });
  vi.on = true;
}

// -- capture DLL (notes/headless-play.md section 2) ---------------------------------------------
const cap = {ready: false, path: null, failed: null, fn: null, hdr: null, audHdr: null, muteHost: true, audioHooks: false};

function loadCap() {
  // from System::init (before d3dgl and dssl load) or from the pump (attach), on the main thread
  if (cap.ready || cap.failed || !cap.path) return;
  try {
    const m = Module.load(cap.path);
    const initEx = m.findExportByName('cap_init_ex');
    const r = initEx
      ? new NativeFunction(initEx, 'int', ['int', 'int', 'int'])(Process.id, cap.muteHost ? 1 : 0, cap.audioHooks ? 1 : 0)
      : new NativeFunction(m.getExportByName('cap_init'), 'int', ['int'])(Process.id);
    if (r !== 0) throw new Error('cap_init returned ' + r);
    cap.hdr = new NativeFunction(m.getExportByName('cap_header'), 'pointer', [])();
    const ah = m.findExportByName('cap_audio_header');
    cap.audHdr = ah ? new NativeFunction(ah, 'pointer', [])() : null;
    cap.fn = new NativeFunction(m.getExportByName('cap_on_flip'), 'void', ['pointer', 'int']);
    cap.ready = true;
    send({type: 'log', src: 'C', frame: frame(), text: 'capture DLL loaded'});
  } catch (e) {
    cap.failed = e.message;
    send({type: 'log', src: 'C', frame: frame(), text: 'capture DLL failed: ' + e.message});
  }
}

function capOnFlip(sys) {
  const h = cap.hdr;
  if (!h.add(40).readU32() && h.add(52).readU32() === h.add(56).readU32()) return;   // nobody wants a frame
  const sc = sys.add(0x508).readPointer();
  if (!sc.isNull()) cap.fn(sc, frame());
}


// -- watch: hardware watchpoints on the main thread ------------------------------------------------
const wt = {slots: [null, null, null, null], handler: false};

function watchHandler(details) {
  if (details.type !== 'single-step') return false;
  const pc = details.address;
  for (let i = 0; i < 4; i++) {
    const w = wt.slots[i];
    if (!w || w.done) continue;
    w.hits++;
    if (w.sent < w.n) {
      let stack = [];
      try {
        stack = Thread.backtrace(details.context, Backtracer.FUZZY).slice(0, 8).map((a) => {
          const v = toVa(a);
          return v !== null ? v : a.toString();
        });
      } catch (e) { /* no stack */ }
      const v = toVa(pc);
      send({type: 'watch', id: w.id, pc: v !== null ? v : pc.toString(), frame: frame(), stack: stack});
      w.sent++;
    }
    if (w.sent >= w.n) { w.done = true; setTimeout(() => unwatchSlot(i), 0); }
    return true;            // one slot fired; a data watchpoint traps after the access, so carry on
  }
  return false;
}

function mainThread() {
  if (st.mainTid === null) throw new Error('the main thread is not known yet (the pump has not run)');
  const t = Process.enumerateThreads().find((x) => x.id === st.mainTid);
  if (!t) throw new Error('main thread ' + st.mainTid + ' not found');
  return t;
}

function unwatchSlot(i) {
  const w = wt.slots[i];
  if (!w) return;
  try { mainThread().unsetHardwareWatchpoint(i); } catch (e) { /* thread gone */ }
  wt.slots[i] = null;
  send({type: 'watch-done', id: w.id, hits: w.hits, sent: w.sent});
}

// -- hooks -----------------------------------------------------------------------------------
function finishHook(h, why) {
  if (h.done) return;
  h.done = true;
  if (h.timer) clearTimeout(h.timer);
  setTimeout(() => { try { h.listener.detach(); } catch (e) { /* already gone */ } }, 0);
  send({type: 'hook-done', id: h.id, why: why, calls: h.calls, sent: h.sent});
}

function readArgStr(ctx, args, k, kind) {
  const idx = +k;
  const p = idx === -1 ? ctx.ecx : args[idx];
  if (p.isNull()) return null;
  if (kind === 'String') return stringText(p);
  if (kind === 'w') return p.readUtf16String(200);
  return p.readAnsiString(200);
}

// ---- Battle teams: a team per player for an autostart match ---------------------------------------------------
// autostart.ini has no team key and GameInfo::init leaves every Player::team at 8 (NO_TEAM), so the daemon arms
// this with the teams of a New battle. Game::init_rules_and_teams (int __thiscall Game*(int, int), ecx = the
// Game) runs once at the start of the match; on entry the teams are written into the game's player slots
// (Game+0xC info, GameInfo+0x38 player[8], 0x8C each, Player+0x34 team: game+0x78+n*0x8C; 0-3 teams 1-4,
// 5 RANDOM_TEAM, 8 NO_TEAM). Game::init_teams, called from it, then keeps 0-3, deals out 5 and leaves 8, as
// for a match from the setup screen. On leaving, what the game made of them is logged ("teams: ...").
// Only the first call is changed: a later match in the same process keeps its own setup.
const TEAM_SLOT0 = 0x78, TEAM_SLOT_BYTES = 0x8c, TEAM_FLAGS = 0x74;
const tm = {armed: null, done: false, game: null};

function teamsLine(game) {
  const out = [];
  for (let n = 0; n < 8; n++) {
    const at = game.add(n * TEAM_SLOT_BYTES);
    if ((at.add(TEAM_FLAGS).readU8() & 1) === 0) continue;          // slot not in the game
    const b = at.add(TEAM_SLOT0).readS8();
    out.push('player ' + (n + 1) + ' ' + (b >= 0 && b < 4 ? 'team ' + (b + 1) : b === 8 ? 'none' : 'byte ' + b));
  }
  return out.join(', ');
}

function teamsArm(opts) {
  tm.armed = (opts.teams || []).map((t) => [t[0] | 0, t[1] | 0]).filter((t) => t[0] >= 0 && t[0] < 8);
  tm.done = false;
  keep.push(Interceptor.attach(va(opts.initRules), {
    onEnter() {
      this.ours = false;
      if (tm.done || !tm.armed) return;
      tm.done = true;
      this.ours = true;
      const game = this.context.ecx;
      tm.game = game;
      try {
        for (const [n, b] of tm.armed) game.add(TEAM_SLOT0 + n * TEAM_SLOT_BYTES).writeU8(b);
        send({type: 'log', src: 'H', frame: frame(), text: 'teams written at the match start: ' +
              tm.armed.map(([n, b]) => 'player ' + (n + 1) + ' ' + (b === 5 ? 'random' : b === 8 ? 'none' : 'team ' + (b + 1))).join(', ')});
      } catch (e) {
        send({type: 'log', src: 'H', frame: frame(), text: 'teams NOT written: ' + e});
      }
    },
    onLeave() {
      if (!this.ours) return;
      try {
        const game = tm.game;
        send({type: 'log', src: 'H', frame: frame(), text: 'teams as the match starts: ' + teamsLine(game) +
              '; num_teams ' + game.add(0x6a4).readS32() + ', num_sides ' + game.add(0x6a8).readS32()});
      } catch (e) { /* the log line only */ }
    },
  }));
  return {armed: tm.armed.length};
}
// ---- end of Battle teams

rpc.exports = {
  early(opts) {
    const exe = Process.enumerateModules()[0];
    BASE = exe.base;
    SIZE = exe.size;
    const out = {base: BASE.toString(), size: SIZE, modules: Process.enumerateModules().length,
                 warmed: false, steamHooked: false, quiet: false};
    if (opts.warmup) {
      const b = Process.findModuleByName('bcrypt.dll') || Module.load('bcrypt.dll');
      const gen = new NativeFunction(b.getExportByName('BCryptGenRandom'), 'int',
                                     ['pointer', 'pointer', 'uint', 'uint'], 'stdcall');
      out.warmed = gen(NULL, Memory.alloc(16), 16, 2) === 0;   // BCRYPT_USE_SYSTEM_PREFERRED_RNG
    }
    if (opts.nosteam) {
      const a = findExport(['steam_api.dll'], 'SteamAPI_Init');
      if (a) {
        const cb = new NativeCallback(() => 0, 'int', [], 'mscdecl');
        Interceptor.replace(a, cb);
        keep.push(cb);
        out.steamHooked = true;
      }
    }
    if (opts.quiet) {
      const sfw = findExport(['user32.dll'], 'SetForegroundWindow');
      const sw = findExport(['user32.dll'], 'ShowWindow');
      if (sfw) {
        const cb = new NativeCallback(() => 1, 'int', ['pointer'], 'stdcall');
        Interceptor.replace(sfw, cb);
        keep.push(cb);
      }
      if (sw) {
        keep.push(Interceptor.attach(sw, {
          onEnter(args) {
            const c = args[1].toInt32();
            if (c === 1 || c === 3 || c === 5 || c === 9 || c === 10) args[1] = ptr(4);   // SW_SHOWNOACTIVATE
            else if (isOurs(args[0]) && (c === 2 || c === 6 || c === 7 || c === 11)) args[1] = ptr(4);  // never minimised
          },
        }));
      }
      const swp = findExport(['user32.dll'], 'SetWindowPos');
      if (swp) {
        keep.push(Interceptor.attach(swp, {
          onEnter(args) {
            const f = args[6].toUInt32();
            args[6] = ptr((f | 0x10) >>> 0);                                                 // SWP_NOACTIVATE
            if (isOurs(args[0]) && !(f & 0x4)) args[1] = ptr(1);                             // HWND_BOTTOM
          },
        }));
      }
      const bwt = findExport(['user32.dll'], 'BringWindowToTop');
      if (bwt) {
        const cb2 = new NativeCallback(() => 1, 'int', ['pointer'], 'stdcall');
        Interceptor.replace(bwt, cb2);
        keep.push(cb2);
      }
      out.quiet = !!(sfw && sw && swp && bwt);
    }
    if (opts.d3dgl) {
      hl.cfg = opts.d3dgl;
      hl.draw = !!(opts.headless && opts.draw);
      hl.activation = opts.activation === 'patch' ? 'patch' : null;
      if (opts.headless) headlessWindowHooks(opts);
      watchD3dgl();
      out.headless = hl.on;
    }
    if (opts.nextGame) {
      // Main::run_game_loop sets Game+0x9ec (the menu loop's "next game") to -1, then calls
      // GameInfo::load_from_config; on each pass the loop runs TopMenu::exec only while that slot is -1 or 0,
      // else it plays the game type in it. Writing a type there as load_from_config returns skips the main
      // menu (9 = Conquer the World -> Game::run_solo(0,1,0), the campaign setup screen).
      const ng = opts.nextGame;
      let done = false;
      keep.push(Interceptor.attach(va(ng.loadFromConfig), {
        onLeave() {
          if (done) return;
          done = true;
          try { va(ng.gameRef).readPointer().add(0x9ec).writeS32(ng.type); } catch (e) { /* menu as usual */ }
        },
      }));
      out.nextGame = ng.type;
    }
    if (opts.loads) {
      // every library load attempt, failed ones included: ntdll!LdrLoadDll(path, flags, UNICODE_STRING *name, handle *)
      const ldr = findExport(['ntdll.dll'], 'LdrLoadDll');
      const t0 = Date.now();
      const skip = /^(ntdll|kernelbase|kernel32|apphelp|frida)/i;
      if (ldr) {
        keep.push(Interceptor.attach(ldr, {
          onEnter(args) {
            let name = '<unreadable>';
            try { name = args[2].add(4).readPointer().readUtf16String(args[2].readU16() / 2); } catch (e) { /* keep */ }
            let caller = '?';
            try {
              for (const a of Thread.backtrace(this.context, Backtracer.ACCURATE).slice(0, 12)) {
                const m = Process.findModuleByAddress(a);
                if (m && skip.test(m.name)) continue;
                const v = toVa(a);
                caller = v !== null ? '0x' + v.toString(16) : (m ? m.name + '+0x' + a.sub(m.base).toString(16) : a.toString());
                break;
              }
            } catch (e) { /* keep '?' */ }
            this.loadInfo = {name: name, caller: caller};
          },
          onLeave(ret) {
            const i = this.loadInfo;
            const status = ret.toUInt32();
            send({type: 'log', src: 'L', frame: frame(), tid: this.threadId,
                  text: 'load ' + i.name + ' -> ' + (status === 0 ? 'ok' : '0x' + status.toString(16)) +
                        ' t+' + (Date.now() - t0) + 'ms from ' + i.caller});
          },
        }));
        out.loads = true;
      }
    }
    return out;
  },

  install(cfg) {
    if (BASE === null) {
      const exe = Process.enumerateModules()[0];
      BASE = exe.base;
      SIZE = exe.size;
    }
    const v = cfg.va;
    st.frameAddr = va(v.game + cfg.off.frame);
    st.playingAddr = va(v.game + cfg.off.playing);
    st.mpAddr = va(v.game + cfg.mp[0]);
    st.mpMask = cfg.mp[1];
    st.autoAddr = va(cfg.automation);
    st.consoleWinPtr = va(v.console_win);
    st.pauseAddr = va(v.turn_control + cfg.off.pause);
  st.speedAddr = va(v.turn_control + cfg.off.speed);
    st.gameTypeAddr = va(v.game_type);                        // GameIndex (gamekind.py)
    st.optAddr = va(v.game + cfg.off.options);                // GameInfo::data: the setup's option bytes
    if (cfg.budgetMs) st.budgetMs = cfg.budgetMs;
    // RON Revived's PLAY, pressed in headless runs (headlessInputHooks); the first module is the exe
    playSetup(cfg, Process.enumerateModules()[0].path);
    F.ctor = new NativeFunction(va(v.string_ctor), 'pointer', ['pointer', 'pointer'], 'thiscall');
    F.dtor = new NativeFunction(va(v.string_dtor), 'void', ['pointer'], 'thiscall');
    F.str = new NativeFunction(va(v.string_str), 'pointer', ['pointer'], 'thiscall');
    F.parse = new NativeFunction(va(v.parse_cmd), 'int', ['pointer', 'pointer', 'int', 'int'], 'thiscall',
                                 {traps: 'all'});
    // Two pump points: System::modal_idle (menus and modal loops) and Game::loop (called straight
    // from Game::run during a match, where modal_idle is not called). Nested calls don't re-drain.
    keep.push(Interceptor.attach(va(v.modal_idle), { onEnter() { pump(); } }));
    keep.push(Interceptor.attach(va(v.game_loop), { onEnter() { st.loopCalls++; playRearm(); pump(); } }));
    // waits on plain memory (frame, playing) are also checked from a timer, so they resolve even
    // when neither pump point is being called
    setInterval(() => { holdActive(); checkWaits(); }, 100);
    if (v.scene_render) keep.push(Interceptor.attach(va(v.scene_render), { onEnter() { hl.drawn++; } }));
    st.modalPtr = v.window_modal ? va(v.window_modal) : null;
    cap.path = cfg.capDll || null;
    cap.muteHost = cfg.muteHost !== false;
    cap.audioHooks = !!cfg.audioHooks;
    if (v.system_init) keep.push(Interceptor.attach(va(v.system_init), { onEnter() { loadCap(); } }));
    // WM_ACTIVATEAPP(0) tells SoundSys::on_focus(0) to pause static sounds and deactivate audio paths
    if (v.on_activate_app && hl.draw) {
      keep.push(Interceptor.attach(va(v.on_activate_app), { onEnter(args) { args[0] = ptr(1); } }));
    }
    if (!hl.cfg && cfg.d3dgl) { hl.cfg = cfg.d3dgl; watchD3dgl(); }     // attach: count flips, no headless
    keep.push(Interceptor.attach(va(v.do_frame), { onLeave() { st.frames++; checkWaits(); } }));
    st.cons = cfg.cons;
    keep.push(Interceptor.attach(va(v.console_say), {
      onEnter(args) {
        let t;
        try { t = stringText(args[0]); } catch (e) { t = '<unreadable>'; }
        if (st.capture) st.capture.push(t); else send({type: 'console', text: t, frame: frame()});
      },
    }));
    for (const [name, wide] of [['OutputDebugStringA', false], ['OutputDebugStringW', true]]) {
      const a = findExport(['kernelbase.dll', 'kernel32.dll'], name);
      if (!a) continue;
      keep.push(Interceptor.attach(a, {
        onEnter(args) {
          const tid = this.threadId;
          if (wide) st.odsInW[tid] = true; else if (st.odsInW[tid]) return;
          let t = '';
          try { t = wide ? args[0].readUtf16String() : args[0].readAnsiString(); } catch (e) { t = '<unreadable>'; }
          const rec = {type: 'log', src: wide ? 'W' : 'A', text: t, frame: frame(), tid: tid};
          const c = toVa(this.returnAddress);       // the writer: In sight shows only lines of classified writers
          if (c !== null) rec.caller = c;
          send(rec);
        },
        onLeave() { if (wide) delete st.odsInW[this.threadId]; },
      }));
    }
    return {base: BASE.toString(), size: SIZE};
  },

  // A new Conquer the World campaign without its two pop-up windows, each answered once and then restored:
  // ConquestSetupWin::exec_nation_select (int __thiscall(void)) returns at once with the nation chosen, as its
  // "nation_start" button would leave the fields (tribe +0x9BC, -1 = Random; cancelled +0xAF4; the two option
  // checkboxes +0xAF8/+0xAFC unticked, their default; +0xB00 cleared); ConquestIntroWin::exec
  // (int __thiscall(int, int)), the nation's introduction, only shows text, a picture and a voice-over.
  ctwskip(opts) {
    const out = {};
    const once = (target, ret, args, fill) => {
      let used = false;
      Interceptor.replace(target, new NativeCallback(function (self) {
        if (!used) {
          used = true;
          try { fill(self); } catch (e) { /* the fields stay as they were */ }
          setTimeout(() => { try { Interceptor.revert(target); } catch (e) { /* gone */ } }, 0);
        }
        return 0;
      }, ret, args, 'thiscall'));
    };
    if (opts.nationSelect) {
      once(va(opts.nationSelect), 'int', ['pointer'], (self) => {
        self.add(0x9bc).writeS32(opts.tribe);
        self.add(0xaf4).writeS32(0);
        self.add(0xaf8).writeS32(0);
        self.add(0xafc).writeS32(0);
        self.add(0xb00).writeS32(0);
      });
      out.nation = opts.tribe;
    }
    if (opts.introExec) {
      once(va(opts.introExec), 'int', ['pointer', 'int', 'int'], () => {});
      out.intro = true;
    }
    return out;
  },

  base() { return {base: BASE.toString(), size: SIZE}; },

  readabs(addr, n) {
    try {
      return hex(ptr(addr).readByteArray(n));
    } catch (e) {
      throw new Error('unreadable memory at ' + ptr(addr) + ' (' + n + ' bytes)');
    }
  },

  job(kind, args, deadlineMs) {
    return new Promise((resolve, reject) => {
      const j = {kind: kind, args: args, resolve: resolve, reject: reject, done: false};
      j.timer = setTimeout(() => {
        if (j.done) return;
        j.done = true;
        st.waits = st.waits.filter((x) => x !== j);
        reject(new Error(timeoutText(j, deadlineMs)));
      }, deadlineMs);
      if (kind === 'wait') { st.waits.push(j); checkWaits(); } else st.queue.push(j);
    });
  },

  hook(id, vaddr, spec) {
    const target = spec.addr ? ptr(spec.addr) : va(vaddr);
    const h = {id: id, n: spec.n || 20, calls: 0, sent: 0, count: !!spec.count, done: false, timer: null};
    const nargs = spec.nargs || 0;
    const conv = spec.conv || 'cdecl';
    const wantRet = !!spec.ret;
    const strs = spec.strs || {};
    h.listener = Interceptor.attach(target, {
      onEnter(args) {
        h.calls++;
        if (h.count || h.done || h.sent >= h.n) return;
        const rec = {type: 'hook', id: id, i: h.calls, frame: frame(), tid: this.threadId};
        const ra = this.returnAddress;
        rec.caller = toVa(ra);
        if (rec.caller === null) rec.caller = ra.toString();
        if (conv === 'thiscall' || conv === 'fastcall') rec.ecx = this.context.ecx.toString();
        if (conv === 'fastcall') rec.edx = this.context.edx.toString();
        if (spec.owner && conv === 'thiscall') {
          // an object's method: its owner (SubObjectData +0x09 who) and id (+0x0A o) as the call starts, so In
          // sight can show the calls about the player's own or seen objects only
          try {
            const o = this.context.ecx;
            if (!o.isNull()) rec.own = [o.add(9).readU8(), o.add(0xA).readS16()];
          } catch (e) { /* unreadable: the call is not attributed */ }
        }
        const a = [];
        for (let i = 0; i < nargs; i++) a.push(args[i].toString());
        rec.args = a;
        const s = {};
        for (const k in strs) {
          try { s[k] = readArgStr(this.context, args, k, strs[k]); } catch (e) { s[k] = '<unreadable>'; }
        }
        rec.strs = s;
        h.sent++;
        if (wantRet) {
          this.rec = rec;
        } else {
          send(rec);
          if (h.sent >= h.n) finishHook(h, 'limit');
        }
      },
      onLeave(rv) {
        if (!this.rec) return;
        this.rec.ret = rv.toString();
        send(this.rec);
        if (h.sent >= h.n) finishHook(h, 'limit');
      },
    });
    if (spec.ms) h.timer = setTimeout(() => finishHook(h, 'time'), spec.ms);
    st.hooks[id] = h;
    return true;
  },

  unhook(id) {
    const ids = id === 'all' ? Object.keys(st.hooks) : [id];
    let n = 0;
    for (const k of ids) {
      const h = st.hooks[k];
      if (!h) continue;
      if (!h.done) { finishHook(h, 'unhook'); n++; }
      delete st.hooks[k];
    }
    return n;
  },

  hookcounts() {
    const out = {};
    for (const k in st.hooks) out[k] = {calls: st.hooks[k].calls, sent: st.hooks[k].sent, done: st.hooks[k].done};
    return out;
  },

  status() {
    return {
      frame: frame(), playing: playing(), mp: isMp(), paused: isPaused(),
      speed: st.speedAddr ? st.speedAddr.readS32() : null,      // TurnControl::speed: 0 Very Slow .. 3 Fast
      automation: st.autoAddr ? st.autoAddr.readU8() : null,
      pumpAgeMs: st.lastPump ? Date.now() - st.lastPump : -1, pumpCalls: st.pumpCalls, loopCalls: st.loopCalls,
      frames: st.frames,
      mainTid: st.mainTid, queue: st.queue.length, waits: st.waits.length,
      hooks: Object.keys(st.hooks).filter((k) => !st.hooks[k].done).length,
      mode: hl.on ? (hl.draw ? 'headless' : 'headless-nodraw') : 'visible',
      activation: hl.activation, drawn: hl.drawn, flips: hl.flips, presented: hl.presented,
      activeCleared: hl.activeCleared, isActive: hl.d3 ? hl.d3.isActive.readS32() : null,
      blocked: hl.blocked, hwnd: hl.hwnd ? hl.hwnd.toString() : null, headlessError: hl.error,
      cloaked: hl.cloaked, popups: hl.popups.slice(-5),
      modal: st.modalPtr ? !st.modalPtr.readPointer().isNull() : null,
      captureDll: cap.ready ? 'loaded' : (cap.failed ? 'failed: ' + cap.failed : (cap.path ? 'waiting' : 'not built')),
      input: vi.on ? {x: vi.x, y: vi.y, posted: vi.posted, busy: !!vi.job} : null,
      gameType: st.gameTypeAddr ? st.gameTypeAddr.readS32() : null,
      opts: st.optAddr ? Array.from(new Uint8Array(st.optAddr.readByteArray(OPT_BYTES))) : null,
    };
  },

  modpaths() {
    // every DLL loaded in the game, by full path: mods.py picks the plugins and the loader out of it
    return Process.enumerateModules().map((m) => m.path);
  },

  watch(id, addr, len, kind, n) {
    if ([1, 2, 4].indexOf(len) < 0) throw new Error('watch length must be 1, 2 or 4');
    if (addr % len) throw new Error('a watchpoint of ' + len + ' bytes needs an address aligned to ' + len);
    const i = wt.slots.indexOf(null);
    if (i < 0) throw new Error('all four hardware watchpoints are in use ("unwatch" frees them)');
    if (!wt.handler) { Process.setExceptionHandler(watchHandler); wt.handler = true; }
    wt.slots[i] = {id: id, hits: 0, sent: 0, n: n || 20, done: false};
    try {
      mainThread().setHardwareWatchpoint(i, ptr(addr), len, kind === 'rw' ? 'rw' : 'w');
    } catch (e) {
      wt.slots[i] = null;
      throw e;
    }
    return {slot: i};
  },

  unwatch(id) {
    let n = 0;
    for (let i = 0; i < 4; i++) if (wt.slots[i] && (id === 'all' || wt.slots[i].id === id)) { unwatchSlot(i); n++; }
    return n;
  },

  selftestinput() {
    // what the game's own calls see: the hooked exports, called like any caller (a plugin included)
    const f = (n, r, a) => new NativeFunction(findExport(['user32.dll'], n), r, a, 'stdcall');
    const pt = Memory.alloc(8);
    f('GetCursorPos', 'int', ['pointer'])(pt);
    const kb = Memory.alloc(256);
    f('GetKeyboardState', 'int', ['pointer'])(kb);
    const bytes = new Uint8Array(kb.readByteArray(256));
    let down = 0;
    for (let i = 0; i < 256; i++) if (bytes[i] & 0x80) down++;
    const sc = Memory.alloc(8);
    sc.writeS32(vi.x); sc.add(4).writeS32(vi.y);
    if (hl.hwnd) U.ClientToScreen(hl.hwnd, sc);
    return {cursor: [pt.readS32(), pt.add(4).readS32()], expected: [sc.readS32(), sc.add(4).readS32()],
            shift: f('GetKeyState', 'int16', ['int'])(0x10), lbutton: f('GetAsyncKeyState', 'int16', ['int'])(1),
            keysDown: down, virtualDown: vi.keys.reduce((n, b) => n + (b & 0x80 ? 1 : 0), 0)};
  },

  setactivation(mode) {
    // switch a running game to the patch fallback (or report why not)
    if (!hl.d3) throw new Error('d3dgl.dll is not loaded yet');
    if (mode !== 'patch') throw new Error('only "patch" can be switched to at run time');
    if (hl.activation === 'patch') return {activation: 'patch', already: true};
    hl.draw = true;
    if (!applyPatch()) throw new Error(hl.error);
    return {activation: hl.activation};
  },

  // a New battle's teams, written as the match starts (the "Battle teams" section above)
  teams(opts) { return teamsArm(opts); },
};

// == tile query (job 'tile', tiles.py) ====================================================================
// Read-only. Python passes every address (stock VAs). Calls, all on the main thread inside one job:
//   Console::find_cam_vec 0x007C63A0 (thiscall; int x, int y, Point<float>&, Vector<float>&, int, int; ret 0x18)
//     and TerrainOut::convert_mouse_to_terrain 0x00874840 (thiscall on [MiscAccess::terrain]; Point&, Vector&,
//     int*, int*; ret 0x10): the game's own mouse picking, as Console::on_mouse_move does it. They write only
//     their outputs (and the camera's cached transform, view state).
//   CityData::get_radius 0x00738410 (thiscall, no stack arguments): no stores.
//   BuildTypeData::blocked_site 0x00636A50 (thiscall; Coord x, Coord y, int who, int, int*; ret 0x14): the
//     check the placement ghost makes. Its finds write ObjectsData::find_dist / find_who (objects +0x1FC,
//     +0x200: scratch results, not saved by Objects::walk_data): both are copied before the call and written
//     back after it, so the game's memory is as it was.
function tileQuery(a) {
  const rd = (v) => va(v).readPointer();
  const out = {};
  try {
    const con = rd(a.console_ref);
    if (!con.isNull()) out.game_cursor = [con.add(a.cursor_off).readS32(), con.add(a.cursor_off + 4).readS32()];
  } catch (e) { /* not there yet */ }
  if (a.cursor && !vi.on) {
    // no virtual cursor (a --visible run): the tile under the game's own cursor at its last mouse move
    if (!out.game_cursor) throw new Error('no virtual cursor and no game cursor; give a tile or pixels');
    out.from_game_cursor = true;
    out.wx = out.game_cursor[0] * 192 + 96; out.wy = out.game_cursor[1] * 192 + 96;
  } else if (a.px !== undefined || a.cursor) {
    let px = a.px;
    let py = a.py;
    if (a.cursor) { px = vi.x; py = vi.y; }
    const con = rd(a.console_ref);
    const terrain = rd(a.terrain_ref);
    if (con.isNull() || terrain.isNull()) throw new Error('the console or the terrain does not exist yet');
    const pt = Memory.alloc(32);
    const vec = Memory.alloc(32);
    const wxy = Memory.alloc(8);
    new NativeFunction(va(a.fn.find_cam_vec), 'void', ['pointer', 'int', 'int', 'pointer', 'pointer', 'int', 'int'],
                       'thiscall')(con, px, py, pt, vec, 0, 0);
    new NativeFunction(va(a.fn.convert), 'void', ['pointer', 'pointer', 'pointer', 'pointer', 'pointer'],
                       'thiscall')(terrain, pt, vec, wxy, wxy.add(4));
    out.px = px; out.py = py;
    out.wx = wxy.readS32(); out.wy = wxy.add(4).readS32();
  }
  const radius = new NativeFunction(va(a.fn.get_radius), 'int', ['pointer'], 'thiscall');
  out.cities = [];
  for (let p = 0; p < 8; p++) {
    const lead = va(a.leaders_va + p * a.leader_bytes);
    if (!(lead.readU8() & 1)) continue;
    const n = Math.min(lead.add(a.city_mark_off).readS32(), 200);
    const arr = va(a.cities_va + p * 0x1C + 0x10).readPointer();
    for (let i = 0; i < n && !arr.isNull(); i++) {
      const c = arr.add(4 * i).readPointer();
      if (c.isNull() || !(c.add(4).readU16() & 1)) continue;
      out.cities.push({who: p, index: i, ptr: c.toString(), radius: radius(c)});
    }
  }
  if (a.build !== undefined && a.build !== null) {
    const bt = rd(a.buildtypes_ref).add(4 * a.build).readPointer();
    if (bt.isNull()) throw new Error('no building type ' + a.build);
    // the centre of the tile, as BuildTypeOut::draw_template passes it: tile * 192 + 96
    const tx = a.tx !== undefined ? a.tx : Math.floor(out.wx / 192);
    const ty = a.ty !== undefined ? a.ty : Math.floor(out.wy / 192);
    if (!(tx >= 0 && ty >= 0 && tx < a.tiles_x && ty < a.tiles_y)) throw new Error('the point is off the map');
    const scratch = va(a.find_scratch);
    const saved = scratch.readByteArray(8);
    let r;
    try {
      r = new NativeFunction(va(a.fn.blocked_site), 'int', ['pointer', 'int', 'int', 'int', 'int', 'pointer'],
                             'thiscall')(bt, tx * 192 + 96, ty * 192 + 96, a.who, -1, NULL);
    } finally {
      scratch.writeByteArray(saved);
    }
    out.blocked = r;
  }
  return out;
}

// ---- Sight (Play-by-Wire + In sight; Python: sight.py)
// Read-only answers to "does the player see this": one job for a whole read, on the main thread.
//   Objects: [[0x00C0AB84 + 0x1C * who] + 4 * id] (Atlas objects.html#object-table). Each object answers through
//   its own virtual is_seen(int who, int flag) at vtable +0x48 (UnitData::is_seen 0x00607A60: in sight now;
//   flag 0 keeps the stealth test; BuildData::is_seen 0x0062E1A0: seen once) and, for buildings (ids from 2000),
//   is_now_seen(int who) at +0x17C (BuildData::is_now_seen 0x0062E130, introduced by WallData). Both thiscall,
//   reading only; the answer is in AL (bool), so only the low byte counts. A slot is called only when it holds
//   one of the implementations Python names from the map (a.seen_fns, a.now_fns: stock VAs); any other function
//   is never called and the object counts as not seen.
//   Tiles: WorldData::was_seen(FCoord const &fx, FCoord const &fy, int who) 0x006B53F0 (explored) and
//   WorldData::is_seen 0x006B55C0 (in sight now), thiscall on the world ([0x00C061D0], GameAccessConst::worldc),
//   the fog cell (tile / 2) by pointer; yes when AL is not 0.
// An object or tile it cannot answer (a free slot, another owner in the slot, a function not on the list, a read
// that fails, a tile off the map) gives null: Python counts that as not seen.
const sightFns = {};
function sightFn(addr, args) {
  const k = addr.toString() + '/' + args.length;
  if (!sightFns[k]) sightFns[k] = new NativeFunction(addr, 'int', args, 'thiscall');
  return sightFns[k];
}

function sightAllowed(fn, list) {
  const v = toVa(fn);
  return v !== null && (list || []).indexOf(v) >= 0;
}

function seesQuery(a) {
  const me = a.me;
  if (!(me >= 0 && me < 8)) throw new Error('no player to see for: ' + me);
  const out = {objects: [], tiles: []};
  for (const o of a.objects || []) {
    let r = null;
    try {
      const who = o[0];
      const id = o[1];
      const arr = va(a.objects_va + who * 0x1C).readPointer();
      const p = arr.isNull() ? null : arr.add(4 * id).readPointer();
      if (p !== null && !p.isNull() && (p.add(8).readU8() & 1) && p.add(9).readU8() === who) {
        const vt = p.readPointer();
        const seenFn = vt.add(0x48).readPointer();
        if (sightAllowed(seenFn, a.seen_fns)) {
          const seen = (sightFn(seenFn, ['pointer', 'int', 'int'])(p, me, 0) & 0xFF) !== 0;
          let now = null;
          if (id >= a.building_first) {
            const nowFn = vt.add(0x17C).readPointer();
            if (sightAllowed(nowFn, a.now_fns)) now = (sightFn(nowFn, ['pointer', 'int'])(p, me) & 0xFF) !== 0;
          }
          r = [seen, now];
        }
      }
    } catch (e) {
      r = null;
    }
    out.objects.push(r);
  }
  const tiles = a.tiles || [];
  if (tiles.length) {
    const world = va(a.worldc_ref).readPointer();
    const wasSeen = sightFn(va(a.was_seen), ['pointer', 'pointer', 'pointer', 'int']);
    const isSeen = sightFn(va(a.tile_seen), ['pointer', 'pointer', 'pointer', 'int']);
    const cell = Memory.alloc(8);
    for (const t of tiles) {
      let r = null;
      try {
        if (!world.isNull() && t[0] >= 0 && t[1] >= 0 && t[0] < a.tiles_x && t[1] < a.tiles_y) {
          cell.writeS32(t[0] >> 1);
          cell.add(4).writeS32(t[1] >> 1);
          const explored = (wasSeen(world, cell, cell.add(4), me) & 0xFF) !== 0;
          cell.writeS32(t[0] >> 1);
          cell.add(4).writeS32(t[1] >> 1);
          r = [explored, explored && (isSeen(world, cell, cell.add(4), me) & 0xFF) !== 0];
        }
      } catch (e) {
        r = null;
      }
      out.tiles.push(r);
    }
  }
  return out;
}
// ---- end of Sight

// ---- Orders (Play-by-Wire; Python: orders.py, docs/research/orders.md)
// One order = one player command, made as a click makes it but without the selection: a Group of our own (0x9D4
// bytes, zeroed: +0x00 Group::vftable, +0x04 / +0x08 -1, +0x0C count, +0x4A the leader index, +0x8CC the ids as
// shorts; the only fields CommandPackage::add_group reads are +0x0C, +0x4A and +0x8CC), then the verb's
// CommandManager::issue_* (thiscall; it loads command_manager and the package itself, asks check_accept_issue, and
// calls add_group + add_command). Unqueue takes the building's object pointer instead of a group.
// Before the call, as the interface does: check_accept_issue; the ids filtered as add_group would (alive, this
// leader's, units below ObjectsData::unit_mark[who], since add_group reports any other id in an error dialog; a
// soldier replaced by its squad captain through the named get_captain, as add_group skips non-captains); the checks
// of GroupOut::issue_queue_up and issue_gather (can_pay_cost, type_avail, researching, can_queue, gather_max), each
// called only when its function is the named one. Then the room: the order's budget must fit what is left of the
// package's 0x200 bytes this pass (else 'package_full': Python retries next pass).
// Accepted when the package grew by the command (CommandPackage::size, a short): the issue_* functions return
// nothing. Nothing here writes into the game but the issue function; the group buffer is our own.
const orderFns = {};
let orderGroup = null;
function orderFn(addr, ret, args) {
  const k = addr.toString() + '/' + ret + '/' + args.length;
  if (!orderFns[k]) orderFns[k] = new NativeFunction(addr, ret, args, 'thiscall');
  return orderFns[k];
}

function orderNamed(fn, list) {
  const v = toVa(fn);
  return v !== null && (list || []).indexOf(v) >= 0;
}

function orderObject(a, who, id) {
  if (!(id >= 0)) return null;
  const arr = va(a.objects_va + who * 0x1C).readPointer();
  if (arr.isNull()) return null;
  const p = arr.add(4 * id).readPointer();
  if (p.isNull() || !(p.add(8).readU8() & 1) || p.add(9).readU8() !== who) return null;
  return p;
}

function orderIds(a) {
  const who = a.who;
  const mark = va(a.unit_mark_va + 4 * who).readS32();
  const ids = [];
  const ptrs = [];
  const dropped = [];
  for (const id of a.ids) {
    const unit = id < a.building_first;
    if (unit !== (a.kind === 'unit')) { dropped.push([id, a.kind === 'unit' ? 'a building' : 'a unit']); continue; }
    if (unit && id >= mark) { dropped.push([id, 'no such unit']); continue; }
    let p = orderObject(a, who, id);
    if (p === null) { dropped.push([id, 'gone']); continue; }
    let c = id;
    if (unit && p.add(0x8E).readS16() >= 0) {             // UnitData::is_captain: bit 15 of o_up
      const fn = p.readPointer().add(0xE4).readPointer();
      c = orderNamed(fn, a.captain_fns) ? orderFn(fn, 'int', ['pointer'])(p) : -1;
      p = c >= 0 && c < mark ? orderObject(a, who, c) : null;
      if (p === null || p.add(0x8E).readS16() >= 0) { dropped.push([id, 'no squad captain']); continue; }
    }
    if (ids.indexOf(c) < 0) { ids.push(c); ptrs.push(p); }
  }
  return {ids: ids, ptrs: ptrs, dropped: dropped};
}

function orderBuildData(a, p) {
  // a building's BuildData: its vtable +0x3C, which for buildings returns this; only that function is accepted
  return orderNamed(p.readPointer().add(0x3C).readPointer(), a.self_fns) ? p : null;
}

function orderCheck(a, c, ptrs) {
  const leader = va(a.leaders_va + a.who * a.leader_bytes);
  if (c.check === 'pay') {
    const t = va(a.types_ref).readPointer().add(4 * c.type).readPointer();
    if (t.isNull()) return 'no_type';
    const fn = t.readPointer().add(0x84).readPointer();
    if (!orderNamed(fn, a.pay_fns)) return 'unchecked';
    return orderFn(fn, 'int', ['pointer', 'int', 'int', 'int', 'int'])(t, a.who, -1, -1, 1) !== 0 ? null : 'pay';
  }
  if (c.check === 'avail') {
    return orderFn(va(a.fn.type_avail), 'int', ['pointer', 'int', 'int'])(leader, c.type, 1) === 4 ? null : 'avail';
  }
  if (c.check === 'researching') {
    const r = orderFn(va(a.fn.researching), 'int', ['pointer', 'int', 'int', 'int', 'int'])(leader, c.type, -1, 0, 0);
    return r !== 0 ? 'researching' : null;
  }
  if (c.check === 'can_queue') {
    const f = orderFn(va(a.fn.can_queue), 'int', ['pointer', 'int']);
    let n = 0;
    for (const p of ptrs) {
      const b = orderBuildData(a, p);
      if (b !== null && f(b, c.type) !== 0) n++;
    }
    return n ? null : 'can_queue';
  }
  if (c.check === 'full') {
    const p = orderObject(a, a.who, c.target);
    const b = p === null ? null : orderBuildData(a, p);
    if (b === null) return 'no_valid';
    const n = orderFn(va(a.fn.num_gatherers), 'int', ['pointer', 'int', 'int'])(b, 0, 0);
    return n >= b.add(0x80).readS8() ? 'full' : null;          // BuildData::gather_max
  }
  return 'unchecked';
}

// What the package's growth says: the group is 3 + 2n bytes, or 3 when it repeats the last group sent
// (CommandPackage::add_group), then the command's len; online each add is followed by 0..2 padding bytes (solo none).
// 'accepted' when it grew by group + command; 'dropped' when by a group alone (add_command refused: the package was
// full); 'not_accepted' when not at all; 'size_mismatch' otherwise (an unknown layout: reported, not called sent).
function orderSizeVerdict(a, n, grew) {
  const pad = a.mp ? 2 : 0;
  const near = (want, adds) => grew >= want && grew <= want + pad * adds;
  if (!a.group) {
    if (near(a.len, 1)) return 'accepted';
    return grew === 0 ? 'not_accepted' : 'size_mismatch';
  }
  if (near(3 + 2 * n + a.len, 2) || near(3 + a.len, 2)) return 'accepted';
  if (grew === 0) return 'not_accepted';
  if (near(3 + 2 * n, 1) || near(3, 1)) return 'dropped';
  return 'size_mismatch';
}

function orderRun(a) {
  const out = {ok: false, frame: frame(), accepted: false, refused: null, sent: [], dropped: []};
  if (!(a.who >= 0 && a.who < 8)) throw new Error('no player to order for: ' + a.who);
  const cm = va(a.command_manager);
  if (orderFn(va(a.check_accept), 'int', ['pointer'])(cm) === 0) { out.refused = 'not_accepted'; return out; }
  let first;
  let ptrs = [];
  if (a.group) {
    const g = orderIds(a);
    out.dropped = g.dropped;
    if (!g.ids.length) { out.refused = 'no_valid'; return out; }
    out.sent = g.ids;
    ptrs = g.ptrs;
  } else {
    first = orderObject(a, a.who, a.object);
    if (first === null || a.object < a.building_first) { out.refused = 'no_valid'; return out; }
    out.sent = [a.object];
    ptrs = [first];
  }
  for (const c of a.checks || []) {
    const r = orderCheck(a, c, ptrs);
    if (r) { out.refused = r; return out; }
  }
  const sizeAt = va(a.size_va);
  const size0 = sizeAt.readS16();
  const budget = a.group ? 3 + 2 * out.sent.length + 2 + a.len + 2 : a.len + 2;
  if (size0 + budget > a.package_max) { out.refused = 'package_full'; return out; }
  if (a.group) {
    if (orderGroup === null) { orderGroup = Memory.alloc(a.group_bytes); keep.push(orderGroup); }
    const g = orderGroup;
    for (let i = 0; i < a.group_bytes; i += 4) g.add(i).writeS32(0);
    g.writePointer(va(a.group_vtable));
    g.add(0x4).writeS32(-1);
    g.add(0x8).writeS32(-1);
    g.add(0xC).writeS32(out.sent.length);
    g.add(0x4A).writeU8(a.who);
    out.sent.forEach((id, i) => g.add(0x8CC + 2 * i).writeS16(id));
    first = g;
  }
  const types = ['pointer', 'pointer'].concat(a.args.map(() => 'int'));
  orderFn(va(a.fn_va), 'void', types).apply(null, [cm, first].concat(a.args));
  const size1 = sizeAt.readS16();
  out.size0 = size0;
  out.size1 = size1;
  out.grew = size1 - size0;
  out.accepted = orderSizeVerdict(a, out.sent.length, out.grew) === 'accepted';
  if (!out.accepted) out.refused = orderSizeVerdict(a, out.sent.length, out.grew);
  out.ok = out.accepted;
  return out;
}
// ---- end of Orders
