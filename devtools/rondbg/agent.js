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
    } else if (j.kind === 'you_record_close') {
      // a You game ended by End, Restart or a new start (game.py _you_close_recording): RecordGame::close on
      // record_game, as Game::run does at every match end, so the recording is finished (gzipped) before the kill
      if (!you.on || !you.cfg) throw new Error('not a You game');
      if (youMp()) { finish(j, {closed: false, why: 'multiplayer'}); return; }
      if (!playing()) { finish(j, {closed: false, why: 'no match'}); return; }
      new NativeFunction(va(you.cfg.recordClose), 'void', ['pointer'], 'thiscall')(va(you.cfg.recordGame));
      finish(j, {closed: true});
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
    } else if (j.kind === 'sites') {
      finish(j, sitesQuery(a));                     // the tile query section: blocked_site over many tiles
    } else if (j.kind === 'sees') {
      const t0 = Date.now();                        // the Sight section at the end of this file
      const r = seesQuery(a);
      r.ms = Date.now() - t0;                       // its own time on the game thread (the board's online budget)
      finish(j, r);
    } else if (j.kind === 'order') {
      finish(j, orderRun(a));                       // the Orders section at the end of this file
    } else if (j.kind === 'diplo') {
      finish(j, diploRun(a));                       // the Diplomacy section, after Orders
    } else if (j.kind === 'chat') {
      finish(j, chatRun(a));                        // the Game text section at the end of this file
    } else if (j.kind === 'income') {
      finish(j, incomeQuery(a));                    // the Orders section: the income period's terms
    } else if (j.kind === 'working') {
      finish(j, workingQuery(a));                   // the Orders section: gatherers per gathering building
    } else if (j.kind === 'costs') {
      finish(j, costsQuery(a));                     // the Orders section: your price now for types, and your stock
    } else if (j.kind === 'options') {
      finish(j, optionsQuery(a));                   // the Orders section: an object's buttons, as the panel's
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
  evPoll();                                          // the Events section: spotted, idle citizens, resources
  deferArm();                                        // the Deferred calls section: a timer the game's loop runs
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

// a message box not shown: answered with the choice that lets the game go on, logged, sent (popup)
function popup(caption, text, type) {
  const answer = POPUP_ANSWER[type & 0xF] || 1;
  popupNote(caption, text, answer, false);
  return answer;
}

function popupNote(caption, text, answer, shown) {
  hl.popups.push({frame: frame(), caption: caption, text: text, answer: answer, shown: shown});
  if (hl.popups.length > 50) hl.popups.shift();
  send({type: 'popup', frame: frame(), caption: caption, text: text, answer: answer, shown: shown});
  send({type: 'log', src: 'P', frame: frame(), text: 'pop-up "' + caption + '": ' + text.replace(/\s+/g, ' ').slice(0, 300) +
        (shown ? ' -> shown' : ' -> answered ' + answer)});
}

// The game's message boxes, every start (docs/debug-sessions.md "No pop-ups during a match"): MessageBoxTimeoutW and
// MessageBoxIndirectW/A replaced once. While a match plays (or in a headless game, where nobody could see one) the
// box is not shown: popup() answers it and sends it. At the menus of a visible game it shows as always (the original
// through a NativeFunction on the target, which bypasses the replacement) and is sent as shown. A severe report's
// incident is opened by the Error::report hook (youInstall), which runs before the report reaches its box.
const bx = {on: false, headless: false, n: 0};

function boxHidden() { return bx.headless || playing() !== 0; }

function boxHooks(headless) {
  if (bx.on) return bx.n;
  bx.on = true;
  bx.headless = !!headless;
  const mbt = findExport(['user32.dll'], 'MessageBoxTimeoutW');
  if (mbt) {
    const orig = new NativeFunction(mbt, 'int', ['pointer', 'pointer', 'pointer', 'uint', 'uint16', 'uint'], 'stdcall');
    const cb = new NativeCallback((h, text, caption, type, lang, ms) => {
      const t = text.isNull() ? '' : text.readUtf16String();
      const c = caption.isNull() ? '' : caption.readUtf16String();
      if (boxHidden()) return popup(c, t, type);
      popupNote(c, t, null, true);
      return orig(h, text, caption, type, lang, ms);
    }, 'int', ['pointer', 'pointer', 'pointer', 'uint', 'uint16', 'uint'], 'stdcall');
    Interceptor.replace(mbt, cb);
    keep.push(cb);
    bx.n++;
  }
  for (const [name, wide] of [['MessageBoxIndirectW', true], ['MessageBoxIndirectA', false]]) {
    const a = findExport(['user32.dll'], name);
    if (!a) continue;
    const orig = new NativeFunction(a, 'int', ['pointer'], 'stdcall');
    const cb = new NativeCallback((pp) => {
      const rd = (q) => (q.isNull() ? '' : (wide ? q.readUtf16String() : q.readAnsiString()));
      const c = rd(pp.add(12).readPointer());
      const t = rd(pp.add(8).readPointer());
      if (boxHidden()) return popup(c, t, pp.add(16).readU32());
      popupNote(c, t, null, true);
      return orig(pp);
    }, 'int', ['pointer'], 'stdcall');
    Interceptor.replace(a, cb);
    keep.push(cb);
    bx.n++;
  }
  return bx.n;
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
  boxHooks(true);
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

// -- crash: the dump is taken before the game dies (docs/debug-sessions.md "The memory dump") ----------------------
// kernelbase!UnhandledExceptionFilter runs only for an exception nobody handled (the threads' top-level filter and
// the CRT's call it), and runs the filter a module set with SetUnhandledExceptionFilter (RON Revived's) from inside
// it, so onEnter comes first. Frida's single exception handler stays the watchpoints' (watchHandler): it would see
// handled exceptions too. onEnter tells the engine (crash-filter) and waits for its reply, a message type of its own
// per id ('crash-dumped-<id>', game.py crash_reply): Frida hands a message to the oldest waiting recv of its type, so
// with one shared type two threads crashing at once could take each other's reply and one would wait forever.
// recv().wait() releases the JS lock, so the engine's RPCs (threads()) run meanwhile; the engine always answers
// (within 10 s, whatever happened). Then the game's own path goes on (RON Revived's filter, the game's end).
const cr = {on: false, seq: 0, error: null, caught: 0};

function crashCatch() {
  if (cr.on) return;
  const a = findExport(['kernelbase.dll', 'kernel32.dll'], 'UnhandledExceptionFilter');
  if (!a) { cr.error = 'UnhandledExceptionFilter not found'; return; }
  keep.push(Interceptor.attach(a, {
    onEnter(args) {
      const ptrs = args[0];
      let code = null, address = null;
      try {
        const rec = ptrs.readPointer();                         // EXCEPTION_POINTERS.ExceptionRecord
        code = rec.readU32();                                   // ExceptionCode
        address = rec.add(12).readPointer().toUInt32();         // ExceptionAddress
      } catch (e) { /* unreadable: the engine reads what it can */ }
      const id = ++cr.seq;
      cr.caught++;
      send({type: 'crash-filter', id: id, code: code, address: address, threadId: this.threadId,
            ptrs: ptrs.toUInt32(), frame: frame()});
      try {
        recv('crash-dumped-' + id, () => {}).wait();
      } catch (e) { /* the script is unloading (the engine went away): the game goes on */ }
    },
  }));
  cr.on = true;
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

// ---- You play (Python: youplay.py, game.py on_you; docs/you-play.md) ----------------------------------------
// The person plays the game in its own window; these hooks only read and send {type: 'you', kind, frame, ...}
// messages for the Recorder. The one write: the profile's "Record games" bit (PlayerProfile::prefs, cfg.prefs, bit
// cfg.recordBit), set in memory only at Game::run's test of it (cfg.recordTest, before the recording check;
// LoadGame::load_game's own test runs inside the same window) and put back at the first Game::loop after it, so the
// profile file never sees it. Nothing is forced while a multiplayer match runs (the multiplayer debug mode: reads
// only, every player's commands logged).
const you = {on: false, cfg: null, recordSet: false, lastMatch: null, lastPause: null, lastSpeed: null, lastModal: null,
             lastActive: null, lastDraw: 0, activeSince: 0, mpSent: false, lastWait: null, errs: {},
             stacked: new Set()};
const YOU_CMD_MAX = 64;               // bytes of a command sent
const YOU_GROUP_MAX = 200;            // ids of a group resolved to types
// the interface's own commands, never sent on (commands.py SILENT, a test keeps the two equal): process_camera every
// frame, process_player_speed every 8 frames
const YOU_SILENT = [0x48, 0x4F];
const YOU_ERR_PER_S = 5;              // the same error report at most this often a second (the rest counted)
const YOU_STACK_MAX = 48;             // frames of a severe report's stack
const YOU_STACKS = 200;               // distinct severe reports a session takes a stack for (20 incidents at most)

// whether this severe report gets its stack: once per distinct report per session (its level, its call site and its
// text without numbers, as the incident's identity strips them), the first time only; later repeats send none
// (Book.open counts them into the first incident, which has its stack already)
function youWantsStack(level, caller, text) {
  if (level < 2) return false;
  const k = level + '|' + caller + '|' + String(text).replace(/\d+/g, '');
  if (you.stacked.has(k) || you.stacked.size >= YOU_STACKS) return false;
  you.stacked.add(k);
  return true;
}

// a severe report's own stack (docs/debug-sessions.md "The memory dump"): taken in the Error::report hook, on the
// reporting thread, before the report reaches its box (answered during a match) and the thread moves on; the
// incident's dump.txt shows it first. Read only, no hold: the registers and an accurate backtrace (fuzzy when that
// fails), the first frame the report's own entry.
function youReportStack(ctx) {
  const regs = {};
  for (const r of ['eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'eip', 'esp', 'ebp']) {
    try { regs[r] = ctx[r].toUInt32(); } catch (e) { /* not in this context */ }
  }
  let bt = [];
  try {
    bt = Thread.backtrace(ctx, {backtracer: Backtracer.ACCURATE, limit: YOU_STACK_MAX - 1});
  } catch (e) {
    try { bt = Thread.backtrace(ctx, {backtracer: Backtracer.FUZZY, limit: YOU_STACK_MAX - 1}); } catch (e2) { bt = []; }
  }
  const stack = (regs.eip !== undefined ? [regs.eip] : []).concat(bt.map((a) => a.toUInt32())).slice(0, YOU_STACK_MAX);
  return {stack: stack, regs: regs, threadId: Process.getCurrentThreadId()};
}

function youSend(m) { m.type = 'you'; if (m.frame === undefined) m.frame = frame(); send(m); }

function youConsolePlay() {
  try { return va(you.cfg.consoleRef).readPointer().add(you.cfg.consolePlay).readS32(); } catch (e) { return -1; }
}

function youType(who, id) {
  try {
    if (!(who >= 0 && who < 8) || !(id >= 0 && id < IDS)) return -1;
    const arr = va(you.cfg.objectsRef).readPointer().add(0x14 + 0x1C * who).readPointer();
    if (arr.isNull()) return -1;
    const p = arr.add(4 * id).readPointer();
    return p.isNull() ? -1 : evType(p);
  } catch (e) {
    return -1;
  }
}

// the multiplayer debug mode (docs/debug-sessions.md): on while a multiplayer match plays, said once per match
function youMp() {
  if (!isMp()) return false;
  if (!you.mpSent) { you.mpSent = true; youSend({kind: 'mp', on: true}); }
  return true;
}

// a multiplayer turn waiting for another player's commands: CommandManager::message_set (cfg.waitFlag), which
// CommandManager::process_turn sets with the "Waiting on <player>" line after 1 s without the package and clears
// when the turn runs (Atlas sync.html#turns). Read only.
function youWaiting() {
  if (!you.cfg.waitFlag || !isMp()) return false;
  try { return va(you.cfg.waitFlag).readS32() !== 0; } catch (e) { return false; }
}

// Game::loop: the match runs, so the forced bit goes back (the profile is never saved with it)
function youLoop() {
  if (!you.recordSet) return;
  try {
    const p = va(you.cfg.prefs);
    p.writeU32((p.readU32() & ~you.cfg.recordBit) >>> 0);
  } catch (e) { /* keep going */ }
  you.recordSet = false;
}

// the 100 ms timer: the match, pause, speed and the window's focus (d3dgl's MessageHandler::is_active)
function youPoll() {
  const m = playing() !== 0;
  if (m !== you.lastMatch) {
    if (you.lastMatch !== null || m) youSend({kind: 'match', on: m});
    if (!m && you.mpSent) youSend({kind: 'mp', on: false});
    you.lastMatch = m;
    you.mpSent = false;
    if (!m) youLoop();                // a run that never reached Game::loop: the bit back all the same
  }
  if (m) youMp();                     // the multiplayer debug mode switches on by itself
  const w = m && youWaiting();
  if (w !== you.lastWait) { if (you.lastWait !== null || w) youSend({kind: 'waiting', on: w}); you.lastWait = w; }
  const pz = isPaused();
  if (pz !== you.lastPause) { if (you.lastPause !== null) youSend({kind: 'pause', on: pz}); you.lastPause = pz; }
  // a game window open in a match (the in-game menu, a dialog): the match may wait without the pause bit (live
  // check 2026-12-07: 5 s without a sim frame while drawing went on, logged as a freeze); at the menus every screen
  // is one, so only in a match
  const md = m && isModal();
  if (md !== you.lastModal) { if (you.lastModal !== null) youSend({kind: 'window', on: md}); you.lastModal = md; }
  const sp = st.speedAddr ? st.speedAddr.readS32() : null;
  if (sp !== you.lastSpeed) { if (you.lastSpeed !== null) youSend({kind: 'speed', value: sp}); you.lastSpeed = sp; }
  if (hl.d3) {
    const a = hl.d3.isActive.readS32() !== 0;
    if (a !== you.lastActive) {
      youSend({kind: 'active', on: a});
      you.lastActive = a;
      if (a) you.activeSince = Date.now();
    }
  }
}

// Scene::render: a gap between two drawn frames longer than cfg.gapMs while the window stayed active in a match
function youDraw() {
  const now = Date.now();
  const last = you.lastDraw;
  you.lastDraw = now;
  if (!last || last < you.activeSince || you.lastActive === false || !playing()) return;
  const gap = now - last;
  if (gap > you.cfg.gapMs) youSend({kind: 'draw-gap', ms: gap});
}

function youInstall(c) {
  you.cfg = c;
  you.on = true;
  const out = {record: false, cmd: false, error: false, msgbox: 0};
  if (c.recordForce) {
    // recordTest is an instruction inside Game::run (+0x1AA), not a function's first byte, so it takes Frida's
    // probe form (a plain function). The {onEnter} form traps the return too: it overwrites [esp] with its
    // on-leave trampoline, and at +0x1AA [esp] is the saved EDI, Game::run_solo's Game *. A Conquer the World
    // campaign's second battle then ran Game::run on Frida's own memory and crashed (2026-12-09)
    keep.push(Interceptor.attach(va(c.recordTest), function () {
      if (youMp()) return;            // a multiplayer match: nothing forced
      try {
        const p = va(c.prefs);
        const v = p.readU32();
        const forced = (v & c.recordBit) === 0;
        if (forced) { p.writeU32((v | c.recordBit) >>> 0); you.recordSet = true; }
        youSend({kind: 'record', forced: forced});
      } catch (e) { youSend({kind: 'record', forced: false, error: e.message}); }
    }));
    // PlayerProfile::save writes prefs (+0x34) to the profile file, and any of its 31 callers (setup screens, saves,
    // options) may run while the bit is forced: the bit is out for the save and back after (LoadGame::load_game's
    // own test may still be ahead), so the person's profile is never saved with it
    keep.push(Interceptor.attach(va(c.profileSave), {
      onEnter() {
        this.put = false;
        if (!you.recordSet) return;
        try {
          const p = va(c.prefs);
          p.writeU32((p.readU32() & ~c.recordBit) >>> 0);
          this.put = true;
        } catch (e) { /* keep going */ }
      },
      onLeave() {
        if (!this.put || !you.recordSet) return;
        try {
          const p = va(c.prefs);
          p.writeU32((p.readU32() | c.recordBit) >>> 0);
        } catch (e) { /* keep going */ }
      },
    }));
    out.record = true;
  }
  // CommandPackage::process(Command *): every command on its way to its handler; the length is its return value.
  // Read only. A single-player game: this machine's own commands; a multiplayer match (the multiplayer debug mode):
  // every player's, each with its play and whether it is this machine's
  keep.push(Interceptor.attach(va(c.process), {
    onEnter(args) { this.pkg = this.context.ecx; this.cmd = args[0]; },
    onLeave(rv) {
      try {
        const mp = youMp();
        const play = this.pkg.add(4).readS32();
        const own = play === youConsolePlay();
        if (!own && !mp) return;                        // only the person's own commands
        const len = rv.toInt32();
        if (len > 0 && YOU_SILENT.indexOf(this.cmd.readU8()) >= 0) return;
        const n = Math.max(0, Math.min(len, YOU_CMD_MAX));
        const m = {kind: 'cmd', play: play, own: own, len: len, hex: n ? hex(this.cmd.readByteArray(n)) : ''};
        if (n >= 3 && this.cmd.readU8() === 0) {        // a group: [00][count][who] + count shorts (0 = the last)
          const count = this.cmd.add(1).readU8();
          const who = this.cmd.add(2).readU8();
          if (count > 0) {
            const ids = [];
            const types = [];
            for (let i = 0; i < Math.min(count, YOU_GROUP_MAX); i++) {
              const id = this.cmd.add(3 + 2 * i).readU16();
              ids.push(id);
              types.push(youType(who, id));
            }
            m.group = {who: who, ids: ids, types: types};
          }
        }
        youSend(m);
      } catch (e) { /* an unreadable command is skipped */ }
    },
  }));
  out.cmd = true;
  // Error::report(int, String const &msg, int, String const &, unsigned char *ignore_always, int level): every
  // report, its level and the calling function. The level is the last argument: each call site pushes it as a number
  // just before its ignore_always byte (Atlas base-library.html; e.g. LoadGame::walk_test 0x0043DB3F push 3)
  keep.push(Interceptor.attach(va(c.report), {
    onEnter(args) {
      try {
        const level = args[5].toInt32();
        const text = stringText(args[1]);
        const caller = toVa(this.returnAddress);
        const key = level + '|' + caller + '|' + text;
        const now = Date.now();
        let e = you.errs[key];
        if (!e || now - e.t >= 1000) e = you.errs[key] = {t: now, n: 0, dropped: 0, carry: e ? e.dropped : 0};
        if (++e.n > YOU_ERR_PER_S) { e.dropped++; return; }      // a report in a loop: counted, not sent
        const m = {kind: 'error', level: level, text: text, caller: caller};
        if (youWantsStack(level, caller, text)) Object.assign(m, youReportStack(this.context));   // once per report
        if (e.n === 1 && e.carry) m.dropped = e.carry;             // the same report left out in the second before
        youSend(m);
      } catch (err) { /* unreadable: skipped */ }
      const keys = Object.keys(you.errs);
      if (keys.length > 500) you.errs = {};
    },
  }));
  out.error = true;
  // the message boxes: one replacement for every start (boxHooks; a headless game's is already on)
  out.msgbox = boxHooks(!!c.headless);
  return out;
}

// ---- end of You play

// ---- Mod list: the game's own list of mods (Python: installed.py; docs/debug-sessions.md) -----------------------
// TheModManager's m_mods, an MSVC std::list<ModPackage *> (_Myhead is the sentinel node; _Next of the last node is
// _Myhead again). Every offset comes from rise.pdb through installed.modlist_layout (L); read only, never a call.
function readModList(mgr, L) {
  const MAX_MODS = 500, MAX_CHARS = 1000;
  const sky = (s) => {                          // SkyString: m_Data (wchar_t *), m_Length characters
    const d = s.add(L.strData).readPointer();
    const n = s.add(L.strLen).readU32();
    return d.isNull() || !n ? '' : d.readUtf16String(Math.min(n, MAX_CHARS));
  };
  const list = mgr.add(L.mods);
  const head = list.add(L.head).readPointer();
  const n = Math.min(list.add(L.size).readU32(), MAX_MODS);
  const out = [];
  let node = head.add(L.next).readPointer();
  for (let i = 0; i < n && !node.isNull() && !node.equals(head); i++) {
    const m = node.add(L.val).readPointer();
    if (!m.isNull()) {
      out.push({name: sky(m.add(L.title)), local: m.add(L.storage).readS32() === L.localPoint,
                workshopId: m.add(L.workshop).readU64().toString(), enabled: m.add(L.enabled).readU8() !== 0,
                priority: m.add(L.priority).readS32(), path: sky(m.add(L.dir))});
    }
    node = node.add(L.next).readPointer();
  }
  return out;
}
// ---- end of Mod list

// ---- The quit guard (Python: common.AGENT_SYMBOLS cancel_ticket; docs/debug-sessions.md "The quit crash") -------
// On the way out Main::main cancels the Steam sign-in ticket: SteamAuthentication::CancelSteamAuthTicket asks
// SteamInternal_ContextInit for Steam's context and calls the user interface at its +4. When SteamAPI_Init failed
// (Steam not signed in, or kept out) that interface is null, and the stock game dies reading address 0 after every
// quit (app run 2026-12-10-004: the match ended, automation quit, then the access violation). The replacement asks
// for the same context and runs the original only when the interface is there; else nothing needs cancelling.
const qg = {on: false, skipped: 0};
// push <context static>; mov esi, ecx; call [<SteamInternal_ContextInit import>]; add esp, 4; mov ecx, [eax+4]
const QUIT_GUARD_BYTES = [0x56, 0x68, -1, -1, -1, -1, 0x8B, 0xF1, 0xFF, 0x15, -1, -1, -1, -1, 0x83, 0xC4, 0x04,
                          0x8B, 0x48, 0x04];

function quitGuard(addr) {
  if (qg.on || !addr) return qg.on;
  const a = va(addr);
  const b = new Uint8Array(a.readByteArray(QUIT_GUARD_BYTES.length));
  for (let i = 0; i < QUIT_GUARD_BYTES.length; i++) {
    if (QUIT_GUARD_BYTES[i] >= 0 && b[i] !== QUIT_GUARD_BYTES[i]) return false;     // another build: left alone
  }
  const context = a.add(2).readPointer();       // the push's operand, relocated with the exe
  const slot = a.add(10).readPointer();         // the import slot, read at the call (bound by then)
  const orig = new NativeFunction(a, 'void', ['pointer'], 'thiscall');
  let init = null;
  const cb = new NativeCallback(function (self) {
    try {
      if (init === null) init = new NativeFunction(slot.readPointer(), 'pointer', ['pointer'], 'mscdecl');
      const c = init(context);
      if (c.isNull() || c.add(4).readPointer().isNull()) {
        qg.skipped++;
        send({type: 'log', src: 'H', frame: frame(),
              text: 'quit guard: Steam did not start, so the sign-in ticket cancel was skipped (the stock game would crash here)'});
        return;
      }
    } catch (e) {
      return;                                   // no context to ask: the original would fault the same way
    }
    orig(self);
  }, 'void', ['pointer'], 'thiscall');
  Interceptor.replace(a, cb);
  keep.push(cb);
  qg.on = true;
  return true;
}
// ---- end of The quit guard

rpc.exports = {
  early(opts) {
    const exe = Process.enumerateModules()[0];
    BASE = exe.base;
    SIZE = exe.size;
    const out = {base: BASE.toString(), size: SIZE, modules: Process.enumerateModules().length,
                 warmed: false, steamHooked: false, steamWatched: false, quiet: false};
    crashCatch();               // from the first instruction: a crash while loading is dumped too
    out.crashCatch = cr.on ? true : cr.error;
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
    } else {
      // Steam on: SteamAPI_Init runs later in the start, so its answer comes through status (steamInit), not here
      const a = findExport(['steam_api.dll'], 'SteamAPI_Init');
      if (a) {
        keep.push(Interceptor.attach(a, { onLeave(rv) { st.steamInit = (rv.toInt32() & 0xFF) !== 0; } }));
        out.steamWatched = true;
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
    if (opts.you) out.youKeys = youKeyHook();     // RON Revived's PLAY in the person's own game (You play)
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
    keep.push(Interceptor.attach(va(v.game_loop), {
      onEnter() { st.loopCalls++; playRearm(); if (you.on) youLoop(); if (dl.q.length) dbglineDrain(); pump(); },
    }));
    // waits on plain memory (frame, playing) are also checked from a timer, so they resolve even
    // when neither pump point is being called
    setInterval(() => { holdActive(); checkWaits(); if (you.on) youPoll(); }, 100);
    if (v.scene_render) {
      keep.push(Interceptor.attach(va(v.scene_render), { onEnter() { hl.drawn++; if (you.on) youDraw(); } }));
    }
    st.modalPtr = v.window_modal ? va(v.window_modal) : null;
    deferInit(v);                                             // the Deferred calls section: engine button presses
    try { quitGuard(v.cancel_ticket); } catch (e) { /* the stock way out */ }   // the quit guard section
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
    crashCatch();               // an attach: from now on
    const out = {base: BASE.toString(), size: SIZE, crashCatch: cr.on ? true : cr.error};
    if (cfg.you) out.you = youInstall(cfg.you);
    return out;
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
      if (kind === 'defer' || kind === 'defer_state') {
        // the Deferred calls section: answered here, on the RPC thread, so they work while a deferred call
        // waits inside a window it opened (the pump's job queue may not drain then)
        try { finish(j, kind === 'defer' ? deferQueue(args) : deferState(args)); } catch (e) { finish(j, null, e); }
      } else if (kind === 'wait') { st.waits.push(j); checkWaits(); } else st.queue.push(j);
    });
  },

  hook(id, vaddr, spec) {
    const target = spec.addr ? ptr(spec.addr) : va(vaddr);
    const h = {id: id, n: spec.n || 20, calls: 0, sent: 0, count: !!spec.count, done: false, timer: null};
    const nargs = spec.nargs || 0;
    const conv = spec.conv || 'cdecl';
    // probe: the target is not a function's first byte (the daemon decides). Frida's {onEnter, onLeave} form
    // overwrites [esp] with its on-leave trampoline: at a function's first byte that is the return address, inside
    // a function it is whatever the code keeps there (a saved register: youInstall). Inside one: the probe form,
    // with no caller and no return value
    const probe = !!spec.probe;
    const wantRet = !!spec.ret && !probe;
    const strs = spec.strs || {};
    const enter = function (args) {
      h.calls++;
      if (h.count || h.done || h.sent >= h.n) return;
      const rec = {type: 'hook', id: id, i: h.calls, frame: frame(), tid: this.threadId};
      if (probe) {
        rec.caller = 'none (hooked inside a function)';
      } else {
        const ra = this.returnAddress;
        rec.caller = toVa(ra);
        if (rec.caller === null) rec.caller = ra.toString();
      }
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
    };
    const leave = function (rv) {
      if (!this.rec) return;
      this.rec.ret = rv.toString();
      send(this.rec);
      if (h.sent >= h.n) finishHook(h, 'limit');
    };
    h.listener = probe ? Interceptor.attach(target, enter)
                       : Interceptor.attach(target, {onEnter: enter, onLeave: leave});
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
      frames: st.frames, steamInit: st.steamInit, quitGuard: {on: qg.on, skipped: qg.skipped},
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
      events: evStatus(),
      dbgline: {queued: dl.q.length, posted: dl.posted, dropped: dl.dropped, error: dl.error},
    };
  },

  modpaths() {
    // every DLL loaded in the game, by full path: mods.py picks the plugins and the loader out of it
    return Process.enumerateModules().map((m) => m.path);
  },

  modlist(manager, L) {
    // the game's mod list (TheModManager at manager, a VA): [{name, local, workshopId, enabled, priority, path}]
    return readModList(va(manager), L);
  },

  // An incident's dump (dumptext.py): every thread's registers and fuzzy stack (eip first, then the return
  // addresses), the game thread marked, and the modules; the RPC's own thread left out (Frida's are cloaked).
  threads(maxFrames) {
    const max = maxFrames || 48;
    const me = Process.getCurrentThreadId();
    const out = [];
    for (const t of Process.enumerateThreads()) {
      if (t.id === me) continue;
      const c = t.context;
      const regs = {};
      for (const r of ['eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'eip', 'esp', 'ebp']) regs[r] = c[r].toUInt32();
      let frames = [regs.eip];
      try {
        frames = frames.concat(Thread.backtrace(c, {backtracer: Backtracer.FUZZY, limit: max - 1})
          .map((a) => a.toUInt32()));
      } catch (e) { /* eip only */ }
      out.push({id: t.id, main: t.id === st.mainTid, pc: regs.eip, sp: regs.esp, regs: regs, frames: frames});
    }
    const modules = Process.enumerateModules().map((m) => ({name: m.name, base: m.base.toUInt32(), size: m.size,
                                                             path: m.path}));
    return {threads: out, modules: modules, crash: {on: cr.on, caught: cr.caught, error: cr.error}};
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

  // the Events section (Python: events.py): hooks on or off, and the ring drained
  eventsOn(on, cfg) { return evOn(on, cfg); },
  eventsDrain() { return evDrain(); },

  // the Game text section (Python: gametext.py): the hooks on, once per game process
  gametextOn(cfg) { return gtOn(cfg); },

  // errors on screen (docs/debug-sessions.md): a line for the game's message log, added at the next Game::loop
  dbgline(text, cfg) { return dbglineQueue(text, cfg); },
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

// The sites job (Python: PlayOps.op_sites): blocked_site for each tile of a list, as tileQuery asks it for one, with
// the finds' scratch saved once around the loop and written back. A tile off the map gets null, and no call.
function sitesQuery(a) {
  const bt = a.first_only ? NULL : va(a.buildtypes_ref).readPointer().add(4 * a.build).readPointer();
  if (!a.first_only && bt.isNull()) throw new Error('no building type ' + a.build);
  const blocked = new NativeFunction(va(a.fn.blocked_site), 'int', ['pointer', 'int', 'int', 'int', 'int', 'pointer'],
                                     'thiscall');
  const scratch = va(a.find_scratch);
  const saved = scratch.readByteArray(8);
  const codes = [];
  if (a.first_only) {
    // cities: for each building type, the first tile of the list (nearest first) where it can stand, or null
    const first = {};
    try {
      for (const b of a.builds) {
        const bt2 = va(a.buildtypes_ref).readPointer().add(4 * b).readPointer();
        first[String(b)] = null;
        if (bt2.isNull()) continue;
        for (const t of a.tiles) {
          if (!(t[0] >= 0 && t[1] >= 0 && t[0] < a.tiles_x && t[1] < a.tiles_y)) continue;
          if (blocked(bt2, t[0] * 192 + 96, t[1] * 192 + 96, a.who, -1, NULL) === 0) { first[String(b)] = t; break; }
        }
      }
    } finally {
      scratch.writeByteArray(saved);
    }
    return {first: first};
  }
  try {
    for (const t of a.tiles) {
      const tx = t[0];
      const ty = t[1];
      if (!(tx >= 0 && ty >= 0 && tx < a.tiles_x && ty < a.tiles_y)) { codes.push(null); continue; }
      codes.push(blocked(bt, tx * 192 + 96, ty * 192 + 96, a.who, -1, NULL));
    }
  } finally {
    scratch.writeByteArray(saved);
  }
  return {codes: codes};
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

// ---- Events (Python: events.py; docs/research/events-sight.md (b))
// Hooks on engine functions record what happens into a ring (cfg.ring entries, Int32Array); events drains it.
// Every hook only reads: it copies the fields it needs as the call starts (the object may be freed after) and
// calls nothing but the named is_seen / is_now_seen functions the Sight section calls (sightAllowed), for your
// player (cfg.me), so each entry carries what your player saw at that moment. Python passes every address.
// Entry: kind, frame, who, id, x, y, type, a, b, seen, me (events.py FIELDS). seen: bit 0 the subject, bit 1 the
// other object (the attacker); a hook never records an unknown answer as seen.
// cfg.keep_all (Engine) keeps every event; without it (In sight) only yours, what you see, ages, and cities you take
// or lose; a switch to In sight drops the entries kept for Engine and the count of those lost before it.
// The poll (spotted, citizen idle, resources) runs from the pump, on the game thread, once per cfg.poll_frames;
// the spotted sweep tests at most cfg.slice objects per pump pass. The first sweep after the hooks attach (or after
// a new match, seen as the frame going backwards) only learns what is in sight, so it reports nothing.
// Diplomacy: the respond hook (another player's proposal or answer to you) and the stance poll (your stance with
// each player), both about your own pairs, so the player knows them too (the game tells them by chat lines).
const EVF = 11;
const EVK = {attacked: 1, trained: 2, finished: 3, tech: 4, died: 5, swapped: 6, city: 7, idle: 8, spotted: 9,
             cap: 10, low: 11, diplo: 12, stance: 13};
const IDS = 32768;                    // per leader: object ids as shorts (SubObjectData +0x0A)
const ev = {on: false, cfg: null, listeners: [], hooks: [], failed: {}, ring: null, cap: 0, head: 0, n: 0,
            dropped: 0, lastHit: null, lastSpot: null, wasSeen: null, wasIdle: null, res: null, sweep: null,
            lastPoll: -1};

function evPush(k, who, id, x, y, type, a, b, seen) {
  let slot;
  if (ev.n < ev.cap) { slot = (ev.head + ev.n) % ev.cap; ev.n++; } else {
    slot = ev.head; ev.head = (ev.head + 1) % ev.cap; ev.dropped++;
  }
  const r = ev.ring, i = slot * EVF;
  r[i] = k; r[i + 1] = frame(); r[i + 2] = who; r[i + 3] = id; r[i + 4] = x; r[i + 5] = y; r[i + 6] = type;
  r[i + 7] = a; r[i + 8] = b; r[i + 9] = seen; r[i + 10] = ev.cfg.me;
}

function evEntries() {
  const out = [];
  for (let j = 0; j < ev.n; j++) {
    const i = ((ev.head + j) % ev.cap) * EVF;
    out.push(Array.from(ev.ring.subarray(i, i + EVF)));
  }
  return out;
}

// In sight keeps: yours, what you saw, every player's age, cities you take or lose, objects that become yours
function evKeep(e) {
  const me = ev.cfg.me;
  if (me < 0 || e[10] !== me) return e[0] === EVK.tech && e[6] >= ev.cfg.age_first && e[6] <= ev.cfg.age_last;
  if (e[0] === EVK.city) return e[7] === me || e[8] === me;
  if (e[0] === EVK.tech) return e[2] === me || (e[6] >= ev.cfg.age_first && e[6] <= ev.cfg.age_last);
  if (e[0] === EVK.swapped && e[7] === me) return true;
  return e[2] === me || (e[9] & 1) !== 0;
}

function evPurge() {
  const kept = evEntries().filter(evKeep);
  ev.head = 0; ev.n = 0; ev.dropped = 0;
  for (const e of kept) { ev.ring.set(e, ev.n * EVF); ev.n++; }
}

function evObjects() { return va(ev.cfg.objects_ref).readPointer(); }
function evObj(who, id) {
  if (!(who >= 0 && who < 8) || !(id >= 0 && id < IDS)) return null;
  const arr = evObjects().add(0x14 + 0x1C * who).readPointer();
  if (arr.isNull()) return null;
  const p = arr.add(4 * id).readPointer();
  return p.isNull() ? null : p;
}
function evTile(p, off) { return Math.floor(((p.add(off).readU32() ^ 0x63637) >>> 0) / 192); }
function evType(p) {
  const t = p.add(0x18).readPointer();
  return t.isNull() ? -1 : t.add(4).readS32();
}

// does your player see p (id) now: 1, else 0 (unknown counts as not)
function evSeen(p, id) {
  const c = ev.cfg;
  if (p === null || !(c.me >= 0 && c.me < 8)) return 0;
  try {
    const vt = p.readPointer();
    if (id >= c.building_first) {
      const f = vt.add(0x17C).readPointer();
      if (!sightAllowed(f, c.now_fns)) return 0;
      return (sightFn(f, ['pointer', 'int'])(p, c.me) & 0xFF) !== 0 ? 1 : 0;
    }
    const f = vt.add(0x48).readPointer();
    if (!sightAllowed(f, c.seen_fns)) return 0;
    return (sightFn(f, ['pointer', 'int', 'int'])(p, c.me, 0) & 0xFF) !== 0 ? 1 : 0;
  } catch (e) {
    return 0;
  }
}

// an object's fields as the call starts, or null for a free slot / a dead object
function evRead(p) {
  if ((p.add(8).readU8() & 1) === 0) return null;
  const who = p.add(9).readU8();
  const id = p.add(0xA).readS16();
  if (who > 7 || id < 0) return null;
  return {who: who, id: id, x: evTile(p, 0x10), y: evTile(p, 0x14), type: evType(p)};
}

function evSubject(o, p) { return o.who === ev.cfg.me ? 1 : evSeen(p, o.id); }

function evWanted(who, seen) { return ev.cfg.keep_all || who === ev.cfg.me || (seen & 1) !== 0; }

const evHooks = {
  // Object::take_damage: victim ECX; attacker id and player the 7th and 8th stack arguments (-1: attrition)
  take_damage: {onEnter(args) {
    if (!ev.on || frame() <= 0) return;
    try {
      const p = this.context.ecx;
      if ((p.add(8).readU8() & 1) === 0) return;
      const who = p.add(9).readU8();
      const id = p.add(0xA).readS16();
      if (who > 7 || id < 0) return;
      const f = frame() + 1;
      const k = who * IDS + (id & (IDS - 1));
      // the stamp: +frame once recorded (hit_frames), -frame when its sight said no (asked again after
      // hit_recheck_frames, so a hit not kept never holds back a later one that is)
      const last = ev.lastHit[k];
      if (last > 0 && f >= last && f - last < ev.cfg.hit_frames) return;
      if (last < 0 && f >= -last && f + last < ev.cfg.hit_recheck_frames) return;
      const aid = args[6].toInt32();
      const awho = args[7].toInt32();
      let seen = who === ev.cfg.me ? 1 : evSeen(p, id);
      if (!evWanted(who, seen)) { ev.lastHit[k] = -f; return; }
      ev.lastHit[k] = f;
      if (awho === ev.cfg.me) seen |= 2;
      else if (awho >= 0 && awho < 8 && aid >= 0) {
        try { if (evSeen(evObj(awho, aid), aid)) seen |= 2; } catch (e) { /* not seen */ }
      }
      evPush(EVK.attacked, who, id, evTile(p, 0x10), evTile(p, 0x14), evType(p), awho, aid, seen);
    } catch (e) { /* unreadable: no entry */ }
  }},
  // Object::die: victim ECX (Unit::die and Wall::die jump to it)
  die: {onEnter(args) {
    if (!ev.on || frame() <= 0) return;
    try {
      const p = this.context.ecx;
      const o = evRead(p);
      if (o === null) return;
      const seen = evSubject(o, p);
      if (evWanted(o.who, seen)) evPush(EVK.died, o.who, o.id, o.x, o.y, o.type, -1, -1, seen);
    } catch (e) { /* unreadable */ }
  }},
  // Build::train(TypeIndex): building ECX; the new unit's id the return (-1 failed)
  train: {
    onEnter(args) {
      this.evb = null;
      if (!ev.on || frame() <= 0) return;
      try {
        const o = evRead(this.context.ecx);
        if (o !== null) { o.t = args[0].toInt32(); this.evb = o; }
      } catch (e) { /* unreadable */ }
    },
    onLeave(rv) {
      const o = this.evb;
      if (!o || !ev.on) return;
      try {
        const nid = rv.toInt32();
        if (nid < 0) return;
        let seen = o.who === ev.cfg.me ? 1 : 0;
        let x = o.x;
        let y = o.y;
        try {                                        // the new unit's own tile and sight, else the building's tile
          const p = evObj(o.who, nid);
          if (p !== null) {
            x = evTile(p, 0x10); y = evTile(p, 0x14);
            if (!seen) seen = evSeen(p, nid);
          }
        } catch (e) { /* the building's tile; not seen */ }
        if (evWanted(o.who, seen)) evPush(EVK.trained, o.who, nid, x, y, o.t, -1, o.id, seen);
      } catch (e) { /* unreadable */ }
    },
  },
  // Build::activate(int, int, int): arg 1 = 0 is construction complete (captures and start cities pass 1)
  activate: {onEnter(args) {
    if (!ev.on || frame() <= 0 || args[0].toInt32() !== 0) return;
    try {
      const p = this.context.ecx;
      const o = evRead(p);
      if (o === null) return;
      const seen = evSubject(o, p);
      if (evWanted(o.who, seen)) evPush(EVK.finished, o.who, o.id, o.x, o.y, o.type, -1, -1, seen);
    } catch (e) { /* unreadable */ }
  }},
  // Leader::gain_tech(TypeIndex, ...): leader ECX (its index from the leader array), the tech arg 1
  gain_tech: {onEnter(args) {
    if (!ev.on || frame() <= 0) return;
    try {
      const c = ev.cfg;
      const v = toVa(this.context.ecx);
      if (v === null) return;
      const off = v - c.leaders_va;
      if (off < 0 || off % c.leader_bytes !== 0 || off / c.leader_bytes > 7) return;
      const who = off / c.leader_bytes;
      const t = args[0].toInt32();
      const age = t >= c.age_first && t <= c.age_last;
      // researched: called from the research-finished path (its return address); else granted (start, bonus, script)
      const researched = (c.research_sites || []).indexOf(toVa(this.returnAddress)) >= 0 ? 1 : 0;
      if (c.keep_all || who === c.me || age) {
        evPush(EVK.tech, who, -1, -1, -1, t, -1, researched, who === c.me ? 1 : 0);
      }
    } catch (e) { /* unreadable */ }
  }},
  // Cities::capture_city(capturer, the city's index in the old owner's list, old owner)
  capture_city: {onEnter(args) {
    if (!ev.on || frame() <= 0) return;
    const cap = args[0].toInt32();
    const i = args[1].toInt32();
    const old = args[2].toInt32();
    if (!(old >= 0 && old < 8)) return;
    const me = ev.cfg.me;
    if (ev.cfg.keep_all || cap === me || old === me) evPush(EVK.city, old, i, -1, -1, -1, cap, old, 0);
  }},
  // Unit::swap_team / Build::swap_team(new owner): object ECX (old owner before); the new id the return
  unit_swap: null,
  build_swap: null,
  // Leader::action_respond(whom, r) 0x006D03C0 (ECX the answering leader; one exit, ret 8): r 1 propose or accept,
  // 2 reject, 0 withdraw. Every proposal and answer passes here, a computer's (Leader::diplomacy) and a human's
  // (process_accept / process_reject) alike, and a computer's demand too (action_offer(-n), then action_respond(1)).
  // Kept: another player answering you (whom = your leader); on Engine every pair but your own answers (the op
  // reports those). Static; Live: a human's answer online passes here through process_accept / process_reject. The terms are read from the actor's record about whom before the call (a deal that runs clears
  // both), the outcome after it: 1 proposes (its agree set), 2 accepts your offer (you had agreed; the table cleared),
  // 3 gives (a deal asking nothing of you ran at once), 4 rejects your offer, 5 clears the terms (a reject with no
  // offer of yours), 6 withdraws its offer, 7 could not agree (its agree unset, the table kept: too few resources).
  // Entry: who the actor, id the joint-attack mask, x the goods it gives (mask), y the goods it asks (mask), type the
  // treaty (-1 none, 1 peace, 2 alliance), a the outcome, b whom.
  respond: {
    onEnter(args) {
      this.dv = null;
      if (!ev.on || frame() <= 0) return;
      try {
        const c = ev.cfg;
        const who = this.context.ecx.add(8).readS32();
        const whom = args[0].toInt32();
        const r = args[1].toInt32();
        if (!(who >= 0 && who < 8 && whom >= 0 && whom < 8) || who === whom || who === c.me) return;
        if (whom !== c.me && !c.keep_all) return;
        const rec = evDip(who, whom);
        const t = {treaty: rec.add(c.dip_treaty).readS32(), gives: 0, asks: 0, attacks: 0};
        for (let g = 0; g < 6; g++) {
          const v = rec.add(c.dip_offers + 4 * g).readS32();
          if (v > 0) t.gives |= 1 << g; else if (v < 0) t.asks |= 1 << g;
        }
        for (let p = 0; p < 8; p++) if (rec.add(c.dip_attacks + 4 * p).readS32()) t.attacks |= 1 << p;
        this.dv = {who: who, whom: whom, r: r, t: t, theirs: rec.readS32(), mine: evDip(whom, who).readS32()};
      } catch (e) { /* unreadable */ }
    },
    onLeave() {
      const d = this.dv;
      if (!d || !ev.on) return;
      try {
        const c = ev.cfg;
        const rec = evDip(d.who, d.whom);
        const after = rec.readS32();
        let empty = rec.add(c.dip_treaty).readS32() < 1;
        for (let g = 0; g < 6 && empty; g++) if (rec.add(c.dip_offers + 4 * g).readS32()) empty = false;
        for (let p = 0; p < 8 && empty; p++) if (rec.add(c.dip_attacks + 4 * p).readS32()) empty = false;
        let code;
        if (d.r === 0) code = 6;
        else if (d.r === 2) code = d.mine === 1 ? 4 : 5;
        else if (after === 1) { if (d.theirs === 1) return; code = 1; }    // already agreed: no new proposal
        else if (!empty) code = 7;
        else code = d.mine === 1 ? 2 : 3;
        evPush(EVK.diplo, d.who, d.t.attacks, d.t.gives, d.t.asks, d.t.treaty, code, d.whom,
               d.whom === c.me ? 1 : 0);
      } catch (e) { /* unreadable */ }
    },
  },
};
const evSwap = {
  onEnter(args) {
    this.evs = null;
    if (!ev.on || frame() <= 0) return;
    try {
      const p = this.context.ecx;
      const o = evRead(p);
      if (o === null) return;
      o.to = args[0].toInt32();
      o.seen = evSubject(o, p);
      this.evs = o;
    } catch (e) { /* unreadable */ }
  },
  onLeave(rv) {
    const o = this.evs;
    if (!o || !ev.on) return;
    if (evWanted(o.who, o.seen) || o.to === ev.cfg.me) {
      evPush(EVK.swapped, o.who, o.id, o.x, o.y, o.type, o.to, rv.toInt32(), o.seen);
    }
  },
};
evHooks.unit_swap = evSwap;
evHooks.build_swap = evSwap;

function evResetPoll() {
  ev.lastSpot = new Int32Array(8 * IDS);
  ev.wasSeen = new Uint8Array(8 * IDS);
  ev.wasIdle = new Uint8Array(IDS);
  ev.res = null;
  ev.sweep = null;
  ev.lastPoll = -1;
  ev.seeded = false;          // the first sweep only learns what is in sight (no burst of "spotted")
  ev.dip = null;              // the stance poll: the first one only learns the stances
}

// the game frame went backwards: a new match in the same game; nothing of the last one's poll state holds
function evNewMatch() {
  evResetPoll();
  if (ev.lastHit) ev.lastHit.fill(0);
}

function evOff() {
  for (const l of ev.listeners) { try { l.detach(); } catch (e) { /* gone */ } }
  ev.listeners = []; ev.hooks = []; ev.failed = {};
  ev.on = false; ev.head = 0; ev.n = 0; ev.dropped = 0; ev.sweep = null;
}

function evStatus() {
  return {on: ev.on, hooks: ev.hooks.slice(), failed: Object.assign({}, ev.failed), kept: ev.n, dropped: ev.dropped,
          keep_all: ev.cfg ? !!ev.cfg.keep_all : null, me: ev.cfg ? ev.cfg.me : null};
}

// on: attach the hooks (once), or detach them and empty the ring. A new configuration (a switch, your player)
// keeps the hooks; a switch to In sight drops what it would hide. A hook that cannot attach is listed in failed.
function evOn(on, cfg) {
  if (!on) { evOff(); return evStatus(); }
  const fresh = !ev.on;
  const toInsight = !fresh && ev.cfg.keep_all && !cfg.keep_all;
  if (fresh || ev.cfg.me !== cfg.me) evResetPoll();
  if (fresh) {
    ev.cap = cfg.ring; ev.ring = new Int32Array(cfg.ring * EVF); ev.head = 0; ev.n = 0; ev.dropped = 0;
    if (!ev.lastHit) ev.lastHit = new Int32Array(8 * IDS);
  }
  ev.cfg = cfg;
  if (toInsight) evPurge();
  if (fresh) {
    for (const name of Object.keys(cfg.fns)) {
      const cbs = evHooks[name];
      if (!cbs) { ev.failed[name] = 'no hook of that name'; continue; }
      try {
        ev.listeners.push(Interceptor.attach(va(cfg.fns[name]), cbs));
        ev.hooks.push(name);
      } catch (e) {
        ev.failed[name] = e.message;
      }
    }
    ev.on = true;
  }
  return evStatus();
}

function evDrain() {
  const out = {events: ev.on ? evEntries() : [], dropped: ev.dropped, on: ev.on};
  ev.head = 0; ev.n = 0; ev.dropped = 0;
  return out;
}

function evLeader(who) { return va(ev.cfg.leaders_va + who * ev.cfg.leader_bytes); }
// leader a's Diplomacy record about b (LeaderData::dip +0x692C, 0x5C each; +0 agree)
function evDip(a, b) { return evLeader(a).add(ev.cfg.dip_off + b * ev.cfg.dip_bytes); }

// your stance with each other player (LeaderData::diplos +0x74, both sides: alliance when both 2, war when either 0,
// else peace, as is_ally / is_peace read them): a change is a stance event (who the other player, a the old stance,
// b the new). Who caused it is not read here: a declaration, a deal, a team-mate pulled along.
function evPollDiplo() {
  const c = ev.cfg;
  const me = c.me;
  const first = ev.dip === null;
  if (first) ev.dip = [-1, -1, -1, -1, -1, -1, -1, -1];
  for (let x = 0; x < 8; x++) {
    if (x === me) continue;
    let s = -1;
    try {
      if (evLeader(x).readU8() & 1) {
        const a = evLeader(me).add(c.diplos_off + 4 * x).readS32();
        const b = evLeader(x).add(c.diplos_off + 4 * me).readS32();
        s = a === 2 && b === 2 ? 2 : (a === 0 || b === 0 ? 0 : 1);
      }
    } catch (e) { s = -1; }
    if (!first && s >= 0 && ev.dip[x] >= 0 && s !== ev.dip[x]) evPush(EVK.stance, x, -1, -1, -1, -1, ev.dip[x], s, 1);
    ev.dip[x] = s;
  }
}

// your Citizens on the map with no order (the game's find_idle_citizen test), and your resources (low, at the
// commerce cap)
function evPollOwn() {
  const c = ev.cfg;
  const me = c.me;
  const objs = evObjects();
  const arr = objs.add(0x14 + 0x1C * me).readPointer();
  const end = Math.min(objs.add(0x15C + 4 * me).readS32(), c.building_first, IDS);
  for (let id = 0; id < end && !arr.isNull(); id++) {
    try {
      const p = arr.add(4 * id).readPointer();
      if (p.isNull()) { ev.wasIdle[id] = 0; continue; }
      const o = evRead(p);
      if (o === null || o.who !== me || o.type < c.citizen_first || o.type > c.citizen_last) {
        ev.wasIdle[id] = 0;
        continue;
      }
      const idle = (p.add(c.on_map_off).readU16() & 0x8000) !== 0 && p.add(c.idle_off).readPointer().isNull();
      if (idle && !ev.wasIdle[id]) evPush(EVK.idle, me, id, o.x, o.y, o.type, -1, -1, 1);
      ev.wasIdle[id] = idle ? 1 : 0;
    } catch (e) { ev.wasIdle[id] = 0; }
  }
  try {
    const blk = evLeader(me).add(c.leader_block).readPointer();
    if (blk.isNull()) return;
    const first = ev.res === null;
    if (first) ev.res = {armed: [], cap: []};
    for (let r = 0; r < 6; r++) {
      const amount = (blk.add(4 * r).readU32() ^ c.treasury_key) | 0;
      const atCap = ((blk.add(c.cap_off + 4 * r).readU32() ^ c.cap_key) >>> 0) !== 0;
      if (first) { ev.res.armed[r] = amount >= c.rearm; ev.res.cap[r] = false; }
      if (atCap && !ev.res.cap[r]) evPush(EVK.cap, me, -1, -1, -1, -1, r, amount, 1);
      ev.res.cap[r] = atCap;
      if (amount < c.low && ev.res.armed[r]) {
        evPush(EVK.low, me, -1, -1, -1, -1, r, amount, 1);
        ev.res.armed[r] = false;
      }
      if (amount >= c.rearm) ev.res.armed[r] = true;
    }
  } catch (e) { /* unreadable */ }
}

// one slice of the spotted sweep: other players' objects (not those whose sight you share) that came into sight
function evSweepSlice() {
  const c = ev.cfg;
  const s = ev.sweep;
  const f = frame() + 1;
  let budget = c.slice;
  while (budget > 0) {
    if (s.who > 7) { s.done = true; ev.seeded = true; return; }
    if (s.ids === null) {
      try {
        const lead = evLeader(s.who);
        const skip = s.who === c.me || (lead.readU32() & 1) === 0 || ((s.allies >> s.who) & 1) !== 0;
        if (skip) { s.who++; continue; }
        const objs = evObjects();
        s.arr = objs.add(0x14 + 0x1C * s.who).readPointer();
        s.uEnd = Math.min(objs.add(0x15C + 4 * s.who).readS32(), c.building_first);
        s.bEnd = Math.min(objs.add(0x184 + 4 * s.who).readS32(), IDS);
        s.ids = 0;
      } catch (e) { s.who++; s.ids = null; continue; }
      if (s.arr.isNull()) { s.who++; s.ids = null; continue; }
    }
    if (s.ids < c.building_first && s.ids >= s.uEnd) s.ids = c.building_first;
    if (s.ids >= s.bEnd) { s.who++; s.ids = null; continue; }
    const id = s.ids++;
    budget--;
    const k = s.who * IDS + id;
    try {
      const p = s.arr.add(4 * id).readPointer();
      const o = p.isNull() ? null : evRead(p);
      if (o === null || o.who !== s.who) { ev.wasSeen[k] = 0; continue; }
      const seen = evSeen(p, id) === 1;
      const last = ev.lastSpot[k];         // f < last: a stamp from an earlier match
      if (seen && !ev.wasSeen[k] && !s.seed && (last === 0 || f < last || f - last >= c.spot_frames)) {
        ev.lastSpot[k] = f;
        evPush(EVK.spotted, s.who, id, o.x, o.y, o.type, -1, -1, 1);
      }
      ev.wasSeen[k] = seen ? 1 : 0;
    } catch (e) { ev.wasSeen[k] = 0; }
  }
}

// from the pump: a sweep in slices, a new one (and your own poll) once per poll_frames of game time
function evPoll() {
  if (!ev.on || !ev.cfg || !(ev.cfg.me >= 0 && ev.cfg.me < 8)) return;
  try {
    const f = frame();
    if (f <= 0 || !playing()) return;
    if (ev.lastPoll >= 0 && f < ev.lastPoll) evNewMatch();
    if (ev.sweep === null || ev.sweep.done) {
      if (ev.lastPoll >= 0 && f >= ev.lastPoll && f - ev.lastPoll < ev.cfg.poll_frames) return;
      ev.lastPoll = f;
      evPollOwn();
      try { evPollDiplo(); } catch (e) { /* unreadable */ }
      ev.sweep = {who: 0, ids: null, arr: null, uEnd: 0, bEnd: 0, done: false, seed: !ev.seeded,
                  allies: evLeader(ev.cfg.me).add(ev.cfg.ally_mask).readU8()};
    }
    evSweepSlice();
  } catch (e) { ev.sweep = null; }
}
// ---- end of Events

// ---- Orders (Play-by-Wire; Python: orders.py, docs/research/orders.md)
// One order = one player command, made as a click makes it but without the selection: a Group of our own (0x9D4
// bytes, zeroed: +0x00 Group::vftable, +0x04 / +0x08 -1, +0x0C count, +0x4A the leader index, +0x8CC the ids as
// shorts; the only fields CommandPackage::add_group reads are +0x0C, +0x4A and +0x8CC), then the verb's
// CommandManager::issue_* (thiscall; it loads command_manager and the package itself, asks check_accept_issue, and
// calls add_group + add_command). Unqueue takes the building's object pointer instead of a group.
// Before the call, as the interface does: check_accept_issue; the ids filtered as add_group would (alive, this
// leader's, units below ObjectsData::unit_mark[who], since add_group reports any other id in an error dialog; a
// soldier replaced by its squad captain through the named get_captain, as add_group skips non-captains); the checks
// of GroupOut::issue_queue_up and issue_gather (can_pay_cost, type_avail, researching, can_queue, gather_max; for a
// tech also has_tech, which BuildData::can_make asks and the others do not), each
// called only when its function is the named one. Then the room: the order's budget must fit what is left of the
// package's 0x200 bytes this pass (else 'package_full': Python retries next pass).
// Accepted when the package grew by the command (CommandPackage::size, a short): the issue_* functions return
// nothing. Nothing here writes into the game but the issue function; the group buffer is our own.
// The unit and building commands (docs/research/wire-units.md) add: no-group commands on a unit of yours (its
// unqueue, come out); the click's own check before the command (validate_va: validate_spell / validate_disband on
// the group, Console::verify_trade on the console); target checks (is_peace, is_map_unit, the garrison limit,
// can_carry); and, for a unit group, the UNIT_AI_CONTROL clear a click sends first (orderAiClear).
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

// Why each building of a refused train or research cannot queue the type, for the refusal line (in ptrs' order):
// whether it is finished, read as its vtable +0x4C reads it when that slot is WallData::is_active (flags +8 & 4;
// BuildData::can_make says no for a building that is not active, a construction site, before anything else), and
// can_queue's own reason (BuildData::queue_fail: 1 cannot make it here, 2 queue full or too many gatherers, 5 cannot
// pay). Only reads and the queue checks, which change nothing but queue_fail, a static no function reads.
function orderQueueWhy(a, t, ptrs) {
  const f = orderFn(va(a.fn.can_queue), 'int', ['pointer', 'int']);
  return ptrs.map((p) => {
    const b = orderBuildData(a, p);
    if (b === null) return {building: false};
    const isActive = p.readPointer().add(0x4C).readPointer();
    const active = orderNamed(isActive, a.active_fns || []) ? (p.add(8).readU8() & 4) !== 0 : null;
    const ok = f(b, t) !== 0;
    return {building: true, active: active, fail: ok ? 0 : a.queue_fail_va ? va(a.queue_fail_va).readS32() : null};
  });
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
  if (c.check === 'city') {
    // Options::picked_spot: a city type (BuildTypeData::is_city, vtable +0x64) other than the Forbidden City is
    // refused at the city limit (LeaderData::at_city_limit); a type whose slot holds another function: no check
    const t = va(a.types_ref).readPointer().add(4 * c.type).readPointer();
    if (t.isNull()) return 'no_type';
    const fn = t.readPointer().add(0x64).readPointer();
    if (!orderNamed(fn, a.city_fns) || c.type === a.city_exempt) return null;
    if (orderFn(fn, 'int', ['pointer'])(t) === 0) return null;
    return orderFn(va(a.fn.at_city_limit), 'int', ['pointer'])(leader) !== 0 ? 'city_limit' : null;
  }
  if (c.check === 'researched') {
    return orderFn(va(a.fn.has_tech), 'int', ['pointer', 'int'])(leader, c.type) !== 0 ? 'researched' : null;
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
  // the target checks the click makes (docs/research/wire-units.md, selection trap 2)
  if (c.check === 'peace') {
    // attack ground: Options::picked_spot 0x22 and GroupOut::issue_attack_ground refuse the ground of a player you
    // are at peace with: LeaderData::is_peace(other) on your leader (0x00723391)
    return orderFn(va(a.fn.is_peace), 'int', ['pointer', 'int'])(leader, c.other) !== 0 ? 'peace' : null;
  }
  if (c.check === 'map_unit') {
    // follow: picked_spot 7 follows only what ObjectData::is_map_unit says (ECX = the target)
    const p = orderObject(a, c.who, c.id);
    if (p === null) return 'target_gone';
    return orderFn(va(a.fn.is_map_unit), 'int', ['pointer'])(p) !== 0 ? null : 'not_map_unit';
  }
  if (c.check === 'garrison') {
    // flee to: picked_spot 0xC wants a building with a garrison limit: vtable +0x178 (WallData::get_garrison_limit,
    // only the named one) on its BuildData (vtable +0x3C)
    const p = orderObject(a, a.who, c.id);
    const b = p === null ? null : orderBuildData(a, p);
    if (b === null) return 'target_gone';
    const fn = b.readPointer().add(0x178).readPointer();
    if (!orderNamed(fn, a.garrison_fns)) return 'unchecked';
    return orderFn(fn, 'int', ['pointer'])(b) !== 0 ? null : 'no_garrison';
  }
  if (c.check === 'carry_air') {
    // transfer: picked_spot 0x23: the target alive and ObjectData::can_carry(DomainIndex 2, air)
    const p = orderObject(a, c.who, c.id);
    if (p === null) return 'target_gone';
    return orderFn(va(a.fn.can_carry), 'int', ['pointer', 'int'])(p, 2) !== 0 ? null : 'no_carry';
  }
  return 'unchecked';
}

// A 'pay' refusal's numbers, read as can_pay_cost(who, -1, -1, 1) reads them: the cost per resource from
// TypeData::get_cost(r, who, -1, -1, 0, 1, -1) (vtable +0x78, only the named one) and the stock, the leader's
// +0x6EB8 words xor 0x8221. Costs rise with how many you own, so the refusal shows them instead of a guess.
function orderCostStock(a, type) {
  const out = {cost: null, stock: null};
  try {
    const t = va(a.types_ref).readPointer().add(4 * type).readPointer();
    if (!t.isNull()) {
      const costFn = t.readPointer().add(0x78).readPointer();
      if (orderNamed(costFn, a.cost_fns)) {
        const f = orderFn(costFn, 'int', ['pointer', 'int', 'int', 'int', 'int', 'int', 'int', 'int']);
        out.cost = [0, 1, 2, 3, 4, 5].map((r) => f(t, r, a.who, -1, -1, 0, 1, -1));
      }
    }
    const s = va(a.leaders_va + a.who * a.leader_bytes).add(a.stock_off).readPointer();
    if (!s.isNull()) out.stock = [0, 1, 2, 3, 4, 5].map((r) => s.add(4 * r).readS32() ^ a.stock_key);
  } catch (e) {
    out.cost_error = String(e);
  }
  return out;
}

// Your price now for each type (info, play.py _prices): TypeData::get_cost as orderCostStock asks it, the same
// number the game charges and its tooltip shows (it rises with how many you own and, for a technology, with the age),
// and your stock once. A type with no named cost function gets null.
function costsQuery(a) {
  const out = {costs: {}, stock: null};
  for (const type of a.types) {
    const r = orderCostStock(a, type);
    out.costs[type] = r.cost;
    if (out.stock === null && r.stock) out.stock = r.stock;
    if (r.cost_error) out.error = r.cost_error;
  }
  return out;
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

// Selection trap 1 (docs/research/wire-units.md): every Options::exec press and right-click on a unit selection first
// sends issue_unitmask(UNIT_AI_CONTROL 0x40000, 1) when GameInfo::flags (gamec +0x20) & 0x10 and the owner's
// leader_flags (leadersc + who * 0x6EEC, +0) & 8 (Options::exec 0x00718919..0x0071895C); Group::action_unitmask only
// ever clears that bit. -> the clear's description when this unit group needs it, else null.
function orderAiClear(a) {
  const c = a.ai_clear;
  if (!c || !a.group || a.kind !== 'unit') return null;
  const game = va(c.gamec_ref).readPointer();
  if (game.isNull() || !(game.add(c.flags_off).readU8() & c.flags_bit)) return null;
  const leaders = va(c.leadersc_ref).readPointer();
  if (leaders.isNull() || !(leaders.add(a.who * a.leader_bytes).readU8() & c.leader_bit)) return null;
  return c;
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
  } else if (a.kind === 'leader') {
    first = va(a.leaders_va + a.who * a.leader_bytes);   // a Market trade: the command takes your LeaderData
  } else {
    // no group: the command takes the object (a building's unqueue; a unit's unqueue or come out, whose receivers
    // check only alive + uid, never the sender: so only your own live object of the job's kind is sent)
    first = orderObject(a, a.who, a.object);
    const isUnit = a.object < a.building_first;
    if (first === null || isUnit !== (a.kind === 'unit') ||
        (isUnit && a.object >= va(a.unit_mark_va + 4 * a.who).readS32())) { out.refused = 'no_valid'; return out; }
    out.sent = [a.object];
    ptrs = [first];
  }
  for (const c of a.checks || []) {
    const r = orderCheck(a, c, ptrs);
    if (r) {
      out.refused = r;
      if (r === 'pay') Object.assign(out, orderCostStock(a, c.type));
      const q = (a.checks || []).find((k) => k.check === 'can_queue');
      if ((r === 'pay' || r === 'can_queue') && q && ptrs.length) {
        try { out.buildings = orderQueueWhy(a, q.type, ptrs); } catch (e) { out.buildings_error = String(e.message); }
      }
      return out;
    }
  }
  const sizeAt = va(a.size_va);
  let size0 = sizeAt.readS16();
  const aiClear = orderAiClear(a);
  let budget = a.group ? 3 + 2 * out.sent.length + 2 + a.len + 2 : a.len + 2;
  if (aiClear) budget += aiClear.len + 2 + 3 + 2;   // the clear takes the whole group, the command then repeats it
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
  if (a.validate_va) {
    // the click's own check first, 0 = valid: a cast's GroupOut::validate_spell on our group (Options::target_spell)
    // with the command's args; a disband's GroupOut::validate_disband on the group, no args (Options::do_disband);
    // a trade route's Console::verify_trade(ox1, who1, ox2, who2) on the console (Console::execute_at_cursor)
    const vargs = a.validate_args || a.args;
    const self = a.validate_this === 'console' ? va(a.console_ref).readPointer() : first;
    const vtypes = ['pointer'].concat(vargs.map(() => 'int'));
    if (orderFn(va(a.validate_va), 'int', vtypes).apply(null, [self].concat(vargs)) !== 0) {
      out.refused = a.validate_refusal || 'spell_invalid';
      return out;
    }
  }
  if (aiClear) {
    // selection trap 1: what Options::exec and Console::execute_at_cursor send before a unit selection's command
    orderFn(va(aiClear.fn), 'void', ['pointer', 'pointer', 'int', 'int'])(cm, first, aiClear.mask, 1);
    const s = sizeAt.readS16();
    out.ai_clear = s - size0;
    size0 = s;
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
// The income job (Python: PlayOps._income_terms): each live leader's LeaderData::get_gather_handicap (fastcall on the
// leader, a read) and Game::is_turbo_resources (fastcall on the game): the terms of the resource tooltip's period.
function incomeQuery(a) {
  const hcap = orderFn(va(a.fn.handicap), 'int', ['pointer']);
  const out = {handicap: {}, turbo: orderFn(va(a.fn.turbo), 'int', ['pointer'])(va(a.gamec_ref).readPointer()) !== 0};
  for (let who = 0; who < 8; who++) {
    const lead = va(a.leaders_va + who * a.leader_bytes);
    if (lead.readU8() & 1) out.handicap[String(who)] = hcap(lead);
  }
  return out;
}

// The working job (Python: units' working counts): for each building of yours that takes gatherers
// (BuildData::gather_max +0x80 above 0), BuildData::num_gatherers(0, 0) (the named function, as order gather's 'full'
// check asks it) and the room: {id: [n, max]}.
function workingQuery(a) {
  const f = orderFn(va(a.fn.num_gatherers), 'int', ['pointer', 'int', 'int']);
  const out = {};
  for (const id of a.ids) {
    const p = orderObject(a, a.who, id);
    const b = p === null ? null : orderBuildData(a, p);
    if (b === null) continue;
    const room = b.add(0x80).readS8();
    if (room > 0) out[String(id)] = [f(b, 0, 0), room];
  }
  return {working: out};
}

// A queue type's checks on one building, as the order job makes them and as `can` reported them (Python:
// orders.queue_why): type_avail(t, 1) (4 = available), has_tech(t) and researching(t, -1, 0, 0) for techs,
// can_pay_cost(who, -1, -1, 1), can_queue(t) with queue_fail (1 cannot make here, 2 queue full, 5 cannot pay), and
// the cost TypeData::get_cost(r, who, -1, -1, 0, 1, -1) (vtable +0x78) per resource. Each engine function only when
// its slot holds the named one.
function queueCheck(a, leader, b, t) {
  const tp = va(a.types_ref).readPointer().add(4 * t).readPointer();
  if (tp.isNull()) return null;
  const it = {avail: orderFn(va(a.fn.type_avail), 'int', ['pointer', 'int', 'int'])(leader, t, 1), researched: null,
    researching: null,
    pay: null, cost: null, can_queue: false, queue_fail: 0};
  if (t >= a.tech_first) {
    if (a.fn.has_tech) it.researched = orderFn(va(a.fn.has_tech), 'int', ['pointer', 'int'])(leader, t) !== 0;
    it.researching = orderFn(va(a.fn.researching), 'int', ['pointer', 'int', 'int', 'int', 'int'])(leader, t, -1, 0, 0) !== 0;
  }
  const vt = tp.readPointer();
  const payFn = vt.add(0x84).readPointer();
  if (orderNamed(payFn, a.pay_fns)) {
    it.pay = orderFn(payFn, 'int', ['pointer', 'int', 'int', 'int', 'int'])(tp, a.who, -1, -1, 1) !== 0;
  }
  const costFn = vt.add(0x78).readPointer();
  if (orderNamed(costFn, a.cost_fns)) {
    const f = orderFn(costFn, 'int', ['pointer', 'int', 'int', 'int', 'int', 'int', 'int', 'int']);
    it.cost = [0, 1, 2, 3, 4, 5].map((r) => f(tp, r, a.who, -1, -1, 0, 1, -1));
  }
  if (b !== null) {
    it.can_queue = orderFn(va(a.fn.can_queue), 'int', ['pointer', 'int'])(b, t) !== 0;
    it.queue_fail = va(a.queue_fail_va).readS32();
    const isActive = b.readPointer().add(0x4C).readPointer();     // finished, as orderQueueWhy reads it
    it.active = orderNamed(isActive, a.active_fns || []) ? (b.add(8).readU8() & 4) !== 0 : null;
  }
  return it;
}

function bytesSame(x, y) {
  const p = new Uint8Array(x);
  const q = new Uint8Array(y);
  if (p.length !== q.length) return false;
  for (let i = 0; i < p.length; i++) if (p[i] !== q[i]) return false;
  return true;
}

// One group's buttons: the group goes into the local selection slot (num +0xC, buildings +0x49, who +0x4A, list
// +0x8CC), the panel is set to the page asked (Options mode +0x74, mode_data +0x78, selecting_spot +0x24 = 0, num
// +0x20 = 0, rebuild +0x90 = 1) and SelectGroup::make_options fills the list (docs/research/buttons.md). Read while
// the group is still in the slot: an ability's casters (GroupData::get_spellcaster / get_valid_spellcaster on the
// slot, only for a type inside the craft range with a SpellType: the Carrier's code-4 entry is not a craft and would
// crash get_spellcaster), a Market button's price (calc_market_prices(good, &buy, &sell)), a queue type's checks.
function optionsGroup(a, grp, sel, opts, make, scratch) {
  const g = orderIds(Object.assign({}, a, {ids: grp.ids, kind: grp.buildings ? 'building' : 'unit'}));
  const out = {ids: g.ids.length ? g.ids : grp.ids, dropped: g.dropped, entries: []};
  if (!g.ids.length) return out;
  sel.add(0xC).writeS32(g.ids.length);
  sel.add(0x49).writeU8(grp.buildings ? 1 : 0);
  sel.add(0x4A).writeU8(a.who);
  g.ids.forEach((id, i) => sel.add(0x8CC + 2 * i).writeS16(id));
  opts.add(0x20).writeS32(0);
  opts.add(0x24).writeS32(0);
  opts.add(0x74).writeS32(a.mode);
  opts.add(0x78).writeS32(a.mode_data);
  opts.add(0x90).writeS32(1);
  make(sel);
  const leader = va(a.leaders_va + a.who * a.leader_bytes);
  const first = g.ptrs[0];
  const b = grp.buildings ? orderBuildData(a, first) : null;
  if (b !== null) {
    out.queued = first.add(0x82).readU8();
    out.queue_max = first.add(0x88).readS32();
    if (out.queue_max > 0) out.endless = (first.add(0x60).readU16() & 0x40) !== 0;   // WallData::build_masks, INFINITE
  }
  const n = Math.min(opts.add(0x20).readS32(), a.option_room);
  const list = opts.add(0x10).readPointer();
  const spelltypes = va(a.spelltypes_ref).readPointer();
  const types = va(a.types_ref).readPointer();
  for (let i = 0; i < n && !list.isNull(); i++) {
    const o = list.add(i * a.option_bytes);
    const e = {code: o.readS32(), type: o.add(4).readS32(), count: o.add(8).readS32(), disabled: o.add(0xC).readS32(),
      gx: o.add(0x10).readS8(), gy: o.add(0x11).readS8()};
    if (a.queue_codes.indexOf(e.code) >= 0 && e.type > 0) {
      e.check = queueCheck(a, leader, b, e.type);
    } else if (e.code === a.spell_code) {
      const st = e.type >= a.craft_first && e.type <= a.craft_last ? spelltypes.add(4 * e.type).readPointer() : null;
      e.craft = st !== null && !st.isNull();
      if (e.craft) {
        e.caster = orderFn(va(a.fn.spellcaster), 'int', ['pointer', 'int'])(sel, e.type);
        e.valid = orderFn(va(a.fn.valid_spellcaster), 'int', ['pointer', 'int'])(sel, e.type);
        e.target = st.add(0x1C8).readS32() & 0xE;
      } else if (e.type > 0) {
        const tp = types.add(4 * e.type).readPointer();
        if (!tp.isNull()) e.domain = tp.add(0x218).readU8();
      }
    } else if (a.market_codes.indexOf(e.code) >= 0 && e.type >= 0 && e.type < 6) {
      scratch.writeS32(0);
      scratch.add(4).writeS32(0);
      orderFn(va(a.fn.market_prices), 'void', ['pointer', 'int', 'pointer', 'pointer'])(leader, e.type, scratch,
        scratch.add(4));
      e.price = e.code <= a.buy_last ? scratch.readS32() : scratch.add(4).readS32();
    }
    out.entries.push(e);
  }
  return out;
}

// Your objects' buttons as the panel would show them (Python: PlayOps.op_options, buttons.py). The person's
// selection slot, the Options header and its list are saved before and written back after, whatever happens, and
// compared: 'restored' false means the bytes read back differ (reported, never silent).
let optionsScratch = null;
function optionsQuery(a) {
  const play = va(a.console_ref).readPointer().add(0x2A0).readS32();
  const sel = va(a.sel_ref).readPointer().add(play * a.sel_bytes);
  const opts = va(a.options_ref).readPointer();
  const list = opts.add(0x10).readPointer();
  const room = a.option_bytes * a.option_room;
  const saved = [[sel, sel.readByteArray(a.sel_bytes)], [opts, opts.readByteArray(a.options_bytes)]];
  if (!list.isNull()) saved.push([list, list.readByteArray(room)]);
  if (optionsScratch === null) { optionsScratch = Memory.alloc(8); keep.push(optionsScratch); }
  const make = orderFn(va(a.make_fn), 'void', ['pointer']);
  const out = {groups: [], restored: true};
  try {
    for (const grp of a.groups) out.groups.push(optionsGroup(a, grp, sel, opts, make, optionsScratch));
  } finally {
    for (const [p, bytes] of saved) p.writeByteArray(bytes);
    for (const [p, bytes] of saved) if (!bytesSame(p.readByteArray(bytes.byteLength), bytes)) out.restored = false;
  }
  return out;
}
// ---- end of Orders

// ---- Diplomacy (Play-by-Wire; Python: diplomacy.py, play.py op_diplomacy and op_order signal / rename;
// docs/research/wire-diplomacy.md)
// Battle diplomacy and the leader commands as player commands, one job per deal: the calls go into the local package in
// one pass, so they run in one turn and in order (a proposal's terms, then its accept). The calls:
// - 'leader': CommandManager::issue_treaty 0x00942100 / declare / clear_all / accept / reject / tribute /
//   demand_tribute / propose_attack (thiscall, ECX ignored: each loads command_manager itself; the first stack argument
//   is your leader record, leaders + who * 0x6EEC, whose LeaderData::who (+8) is the sender). Each raises
//   Error::report (a dialog) when the sender or whom is not a valid leader (leader_flags & 1, 0x0094213D), so both
//   are tested here first and a failed test sends nothing.
// - 'leaderout': LeaderOut::issue_ping(x, y) 0x006D3240 (ECX your leader record): Console::chat_flood_protection (it
//   counts only online, game+0x820 & 4), then CommandManager::issue_ping 0x00942AD0.
// - 'rename': CommandManager::issue_rename_city(who, ox, String const &) 0x009411D0 (no leader record); it copies at
//   most 20 characters of the String into the command at once. The String is one the game owns, made as the chat job
//   makes it.
// None adds a group or opens a window. Before the calls: check_accept_issue, the checks Python cannot read (teams:
// Game::teams_locked on the game and LeaderData::is_neutral on either leader, as IFaceDiplo::update_visibility enables
// the stance button; LeaderData::afford_dow(whom, cancel, &short); Game::war_allowed), and the room for every call.
// A call is accepted when the package grew by its command (len, online + 0..2 padding); the first that did not stops
// the rest ('flood' for a signal that grew nothing). Nothing is written into the game but by the issue functions.
function diploCheck(a, c, leader, game) {
  const f1 = (fn, ptr0) => orderFn(va(fn), 'int', ['pointer'])(ptr0);
  if (c.check === 'teams') {
    if (f1(a.fn.teams_locked, game) === 0) return null;
    if (f1(a.fn.is_neutral, leader) !== 0) return null;
    if (f1(a.fn.is_neutral, va(a.leaders_va + c.whom * a.leader_bytes)) !== 0) return null;
    return c.ally_ok && a.allied ? null : 'teams_locked';
  }
  if (c.check === 'afford') {
    const out = Memory.alloc(4);
    out.writeS32(-1);
    const ok = orderFn(va(a.fn.afford_dow), 'int', ['pointer', 'int', 'int', 'pointer'])(leader, c.whom, c.cancel, out);
    return ok !== 0 ? null : 'afford';
  }
  if (c.check === 'war_allowed') return f1(a.fn.war_allowed, game) !== 0 ? null : 'no_war';
  return 'unchecked';
}

function diploString(a, text) {
  // an owned String, as chatRun makes one: borrow ours, dup_string into the game's heap; both closed after the call
  const w = Memory.allocUtf16String(text);
  const b = Memory.alloc(0x40);
  const s = Memory.alloc(0x40);
  new NativeFunction(va(a.string_wctor), 'pointer', ['pointer', 'pointer'], 'thiscall')(b, w);
  new NativeFunction(va(a.string_default), 'pointer', ['pointer'], 'thiscall')(s);
  new NativeFunction(va(a.string_dup), 'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(b, s, 0, -1);
  return [s, b, w];
}

function diploRun(a) {
  const out = {ok: false, frame: frame(), refused: null, grew: [], done: 0};
  if (!(a.who >= 0 && a.who < 8)) throw new Error('no player for diplomacy: ' + a.who);
  const cm = va(a.command_manager);
  if (orderFn(va(a.check_accept), 'int', ['pointer'])(cm) === 0) { out.refused = 'not_accepted'; return out; }
  const leader = va(a.leaders_va + a.who * a.leader_bytes);
  const valid = (w) => w >= 0 && w < 8 && (va(a.leaders_va + w * a.leader_bytes).readU8() & 1) !== 0;
  if (!valid(a.who)) { out.refused = 'no_leader'; return out; }
  for (const c of a.calls) {
    if (c.kind === 'leader' && !valid(c.args[0])) { out.refused = 'no_leader'; out.failed = c.name; return out; }
  }
  const game = va(a.gamec_ref).readPointer();
  for (const c of a.checks || []) {
    const r = diploCheck(a, c, leader, game);
    if (r) {
      out.refused = r;
      if (r === 'afford') Object.assign(out, orderCostStock(a, a.dow_types[c.cancel ? 1 : 0] + c.whom));
      return out;
    }
  }
  const sizeAt = va(a.size_va);
  let need = 0;
  for (const c of a.calls) need += c.len + 2;
  if (sizeAt.readS16() + need > a.package_max) { out.refused = 'package_full'; return out; }
  const pad = a.mp ? 2 : 0;
  for (const c of a.calls) {
    const s0 = sizeAt.readS16();
    if (c.kind === 'leader') {
      const types = ['pointer', 'pointer'].concat(c.args.map(() => 'int'));
      orderFn(va(c.fn), 'void', types).apply(null, [cm, leader].concat(c.args));
    } else if (c.kind === 'leaderout') {
      orderFn(va(c.fn), 'void', ['pointer', 'int', 'int'])(leader, c.args[0], c.args[1]);
    } else if (c.kind === 'rename') {
      const [s, b] = diploString(a, c.text);
      try {
        orderFn(va(c.fn), 'void', ['pointer', 'int', 'int', 'pointer'])(cm, c.args[0], c.args[1], s);
      } finally {
        F.dtor(s);
        F.dtor(b);
      }
    } else {
      throw new Error('unknown diplomacy call kind ' + c.kind);
    }
    const g = sizeAt.readS16() - s0;
    out.grew.push(g);
    if (!(g >= c.len && g <= c.len + pad)) {
      out.refused = g === 0 ? (c.kind === 'leaderout' ? 'flood' : 'not_sent') : 'size_mismatch';
      out.failed = c.name;
      return out;
    }
    out.done++;
  }
  out.ok = true;
  return out;
}
// ---- end of Diplomacy

// ---- Game text (Python: gametext.py; docs/notices-and-chat.md)
// What the game tells the player in words, and other players' chat, one send() per line ({type: 'gametext'}).
// Hooks only read; they call String::str (stringText) and, in the setup room, NetPlayer::get_name (a const read
// into our own String, closed after). Attached once per game process (gtOn), in every Play and Sight mode: what they
// pass is on the player's screen. Lines our own jobs cause on the pump thread are not seen (hooks do not fire inside
// a hook callback); the orders report their own refusals.
// - MessageWin adds: add_message (String const& at args[0]); add_feedback, add_instructions, add_scen_message (a
//   String by value at esp+4). Each add does nothing while MessageWin::tell (+0x604) is 0, so neither does the hook;
//   a log line made by Leader::receive_chat (display_chat) is chat and is left to the chat hooks (gt.inChat).
// - IFaceMainBase::do_notice, the form with a texture (args[2] the text): every centre notice.
// - CommandPackage::process_chat: ChatCommand::bits (+0x1, -1 everyone) for the lines it delivers.
// - Leader::receive_chat: ECX the recipient leader; args[0] the text; args[1] the sender's setup row, whose leader is
//   game + row * 0x8C + 0x77 (Player::who). Once per recipient: only the call for the local player's leader
//   (Console::who, console+0x298) passes, and not a line that player sent.
// - SetupWin::add_chat: args[0] the text, args[2] the sender's NetPlayer (null: the room's own line, a notice).
const gt = {on: false, cfg: null, listeners: [], failed: {}, bits: null, inChat: 0, nameFn: null, sent: 0};

function gtSend(kind, text, extra) {
  if (!text) return;
  gt.sent++;
  send(Object.assign({type: 'gametext', kind: kind, text: text, frame: frame()}, extra || {}));
}

function gtText(p) {
  try { return stringText(p); } catch (e) { return ''; }
}

function gtTell(ctx) {
  try { return ctx.ecx.add(gt.cfg.tell).readU8() !== 0; } catch (e) { return false; }
}

function gtByValue(kind) {
  return {onEnter() {
    if (gt.inChat || !gtTell(this.context)) return;
    gtSend(kind, gtText(this.context.esp.add(4)));
  }};
}

function gtNetName(np) {
  const s = Memory.alloc(0x40);
  try {
    gt.nameFn(np, s);
    try { return stringText(s); } finally { F.dtor(s); }
  } catch (e) {
    return '';
  }
}

const gtHooks = {
  add_message: {onEnter(args) {
    if (gt.inChat || !gtTell(this.context)) return;
    gtSend('log', gtText(args[0]));
  }},
  add_feedback: gtByValue('feedback'),
  add_instructions: gtByValue('instructions'),
  add_scen_message: gtByValue('scenario'),
  do_notice: {onEnter(args) { gtSend('notice', gtText(args[2])); }},
  process_chat: {
    onEnter(args) { try { gt.bits = args[0].add(gt.cfg.bits).readS32(); } catch (e) { gt.bits = null; } },
    onLeave() { gt.bits = null; },
  },
  receive_chat: {
    onEnter(args) {
      gt.inChat++;
      this.counted = true;
      try {
        const c = gt.cfg;
        const to = Math.round(this.context.ecx.sub(va(c.leaders_va)).toInt32() / c.leader_bytes);
        const row = args[1].toInt32();
        const from = row >= 0 && row < 8 ? va(c.game + row * c.player_bytes + c.player_who).readU8() : -1;
        const me = va(c.console).readPointer().add(c.console_who).readS32();
        if (to !== me || from === me) return;         // the line as your screen gets it; not your own
        gtSend('chat', gtText(args[0]), {to: to, from: from, me: me, bits: gt.bits});
      } catch (e) { /* unreadable: no line */ }
    },
    onLeave() { if (this.counted) gt.inChat--; },
  },
  setup_add_chat: {onEnter(args) {
    const text = gtText(args[0]);
    if (args[2].isNull()) { gtSend('setup', text); return; }
    gtSend('chat', text, {room: 'setup', name: gtNetName(args[2])});
  }},
};

function gtOn(cfg) {
  if (gt.on) return gtStatus();
  gt.cfg = cfg;
  gt.nameFn = new NativeFunction(va(cfg.fns.netplayer_name), 'pointer', ['pointer', 'pointer'], 'thiscall');
  for (const name of Object.keys(gtHooks)) {
    try {
      gt.listeners.push(Interceptor.attach(va(cfg.fns[name]), gtHooks[name]));
    } catch (e) {
      gt.failed[name] = e.message;
    }
  }
  gt.on = true;
  return gtStatus();
}

function gtStatus() { return {on: gt.on, hooks: gt.listeners.length, failed: gt.failed, sent: gt.sent}; }

// job 'chat' (Play-by-Wire, in a match): LeaderOut::issue_chat on your leader, as the chat box's Enter calls it
// (ChatBox::on_modal_end: ECX = leaders + who * 0x6EEC, a String, the mode). It runs the game's own flood check,
// taunt numbers and chat commands, and issues the chat command; sent when the local package grew.
function chatRun(a) {
  const out = {frame: frame(), sent: false, refused: null};
  if (!(a.who >= 0 && a.who < 8)) throw new Error('no player to chat for: ' + a.who);
  const cm = va(a.command_manager);
  if (orderFn(va(a.check_accept), 'int', ['pointer'])(cm) === 0) { out.refused = 'not_accepted'; return out; }
  const size = va(a.package_size);
  const before = size.readS16();
  // String(wchar_t const*) only borrows the text (it stores the pointer, +0xA = 1), and a borrowed String handed to
  // issue_chat arrived in the package with its first 8 bytes and last character overwritten (live, 2026-12-02): the
  // chat box hands it a String that owns its text. So: borrow ours (kept alive), dup_string it into a String of the
  // game's own heap (as NetPlayer::get_name makes its result), pass that, and close both.
  const w = Memory.allocUtf16String(a.text);
  const b = Memory.alloc(0x40);
  const s = Memory.alloc(0x40);
  new NativeFunction(va(a.string_wctor), 'pointer', ['pointer', 'pointer'], 'thiscall')(b, w);
  new NativeFunction(va(a.string_default), 'pointer', ['pointer'], 'thiscall')(s);
  new NativeFunction(va(a.string_dup), 'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(b, s, 0, -1);
  try {
    new NativeFunction(va(a.issue_chat), 'void', ['pointer', 'pointer', 'int'], 'thiscall')(
      va(a.leaders_va + a.who * a.leader_bytes), s, a.mode);
  } finally {
    F.dtor(s);
    F.dtor(b);
  }
  out.grew = size.readS16() - before;
  out.sent = out.grew > 0;
  if (!out.sent) out.refused = 'not_sent';
  return out;
}
// ---- end of Game text

// ---- Errors on screen (Python: daemon._post_line, youplay.LineGate; docs/debug-sessions.md "Errors on screen") ----
// rpc dbgline(text) queues a line; the game thread adds it at the next Game::loop onEnter (never inside the error's
// own call): MessageWin::add_simple_message(String const &, int duration, int ping), thiscall on the message window
// object (cfg.msgwin), as LeaderOut::display_chat adds a chat line (duration -3: twice the profile's message length;
// ping 0). The text goes in as a String the game owns: a borrowed one (String(wchar_t const *) stores our pointer,
// +0xA = 1) would be kept as that pointer by the entry's String::operator=, and ours is freed at once; an owned one
// (dup_string, as the chat job makes it) is shared by its count, so both of ours are closed after the call. Dropped
// when the window's tell flag (+0x604) is clear (every add tests it), when it waited over DL_MAX_AGE_MS, or past
// DL_MAX_QUEUE. The line is drawn on this machine only: nothing in it is sent or checksummed.
const DL_MAX_QUEUE = 10;
const DL_MAX_AGE_MS = 10000;
const DL_PER_LOOP = 2;
const dl = {q: [], cfg: null, posted: 0, dropped: 0, error: null};

function dbglineQueue(text, cfg) {
  if (cfg) dl.cfg = cfg;
  dl.q.push({text: String(text || ''), t: Date.now()});
  while (dl.q.length > DL_MAX_QUEUE) { dl.q.shift(); dl.dropped++; }
  return {queued: dl.q.length, posted: dl.posted, dropped: dl.dropped, error: dl.error};
}

function dbglineDrain() {
  const c = dl.cfg;
  if (!c) { dl.dropped += dl.q.length; dl.q = []; return; }
  const win = va(c.msgwin);
  for (let i = 0; i < DL_PER_LOOP && dl.q.length; i++) {
    const it = dl.q.shift();
    if (!it.text || Date.now() - it.t > DL_MAX_AGE_MS) { dl.dropped++; continue; }
    try {
      if (win.add(c.tell).readU8() === 0) { dl.dropped++; continue; }
      const w = Memory.allocUtf16String(it.text);
      const b = Memory.alloc(0x40);
      const s = Memory.alloc(0x40);
      new NativeFunction(va(c.string_wctor), 'pointer', ['pointer', 'pointer'], 'thiscall')(b, w);
      new NativeFunction(va(c.string_default), 'pointer', ['pointer'], 'thiscall')(s);
      const dtor = new NativeFunction(va(c.string_dtor), 'void', ['pointer'], 'thiscall');
      try {
        new NativeFunction(va(c.string_dup), 'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(b, s, 0, -1);
        new NativeFunction(va(c.fn), 'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(win, s, c.duration, c.ping);
        dl.posted++;
      } finally {
        dtor(s);
        dtor(b);
      }
    } catch (e) {
      dl.dropped++;
      dl.error = '' + e.message;
    }
  }
}
// ---- end of Errors on screen

// ---- Campaign (Play-by-Wire on the Conquer the World map; Python: campaign.py; docs/research/wire-ctw.md)
// The strategic map's actions as its clicks make them: each kind runs the click's own gates at the moment of the call,
// replays the UI state the click writes, and calls the function the click calls: ConquestWin::on_left_click 0x00779B90
// (the army pick-up and drop, then one branch per picking mode), ConquestIFace::on_left_click 0x00761FE0 (arming a
// card), ConquestWin::on_right_click 0x00779B20 (leaving a mode). They are deferred calls (DEFER_KINDS below): most can
// open a window (a BasePop question, ConquestWonderWin, ConquestNegotiateWin, ConquestRewardWin), which the next
// deferred call answers. A refusal the game shows as a timed line on the map (ConquestWin::add_error 0x0076C7B0: the
// String at win+0x59BC, its time at +0x59D0) comes back as the result's error. Function addresses come from Python
// (a.fn, by the map's names); layouts from rise.pdb: ConquestGame (GameAccess::conquest_game), ConquestWin
// (cg+0x1328), ConquestLeader (0x484 bytes, cg+0x198), ConquestNode (0xAC, cg+0x1E4), ConquestPiece (lists per tribe:
// count cg+0x324+tribe*0x1C, pointers cg+0x330+tribe*0x1C).
const CW = {
  player: 0x4, gameEnd: 0x40, retFromScen: 0xBC, nextTribe: 0xC4, stepAi: 0xC8, attackingPiece: 0xDC,
  attackingTribe: 0xE0, allyMove: 0x130, foucheTribe: 0x154, teleport: 0x15C, levelCapAge: 0x180, leaders: 0x198,
  nodeCount: 0x1D8, nodes: 0x1E4, pieces: 0x31C, pieceCount: 0x324, pieceList: 0x330, noNegotiation: 0x7A8,
  cardTypes: 0xA50, win: 0x1328,
  // ConquestWin
  curCountry: 0xE30, curLink: 0xE34, nukeEffect: 0xE40, picking: 0xE48, selectedCard: 0xE4C, overrun: 0xE50,
  iface: 0x101C, diploWin: 0x19D8, wonderWin: 0x2E5C, invadeWin: 0x332C, cardWin: 0x4678, pickWin: 0x4B44,
  errText: 0x59BC, errTime: 0x59D0, stackCount: 0x5B48, dragPiece: 0x60EC, dragMove: 0x60F0, dragAttack: 0x60F4,
};
const CL = {bytes: 0x484, tribute: 0x20, vassalOf: 0x44, stances: 0x60, handCount: 0x3DC, hand: 0x3E8};
const CN = {bytes: 0xAC, owner: 0x0, level: 0x4, wonder: 0x14, target: 0xA8};
const CP = {dragging: 0x8, moved: 0x10, move: 0x18, attack: 0x1C, node: 0x20};
// the modes a territory click acts in while the diplomacy window is shown (on_left_click 0x00779BF0..0x00779C1C)
const CW_DIPLO_MODES = [3, 4, 5, 6, 8];
const cwFns = {};

function cwFn(a, key, ret, args) {
  const v = (a.fn || {})[key];
  if (!v) throw new Error('campaign: no address for ' + key);
  const k = key + ':' + v;
  if (!cwFns[k]) cwFns[k] = new NativeFunction(va(v), ret, args, 'thiscall');
  return cwFns[k];
}

function cwI(p, off) { return p.add(off).readS32(); }

function cwCtx(a) {
  const cg = va(a.cg).readPointer();
  if (cg.isNull()) throw new Error('no campaign is loaded');
  const win = cg.add(CW.win).readPointer();
  if (win.isNull()) throw new Error('the campaign map is not up');
  const me = cwI(cg, CW.player);
  return {cg: cg, win: win, me: me, L: cg.add(CW.leaders).readPointer().add(me * CL.bytes),
          nodeCount: cwI(cg, CW.nodeCount)};
}

function cwNode(c, n) {
  if (!(n >= 0 && n < c.nodeCount)) throw new Error('no territory ' + n + ' (the map has ' + c.nodeCount + ')');
  return c.cg.add(CW.nodes).readPointer().add(n * CN.bytes);
}

function cwOwner(c, n) {
  // owner', the click's own rule: the node's owner, or its overlord when the owner is a vassal
  const o = cwI(cwNode(c, n), CN.owner);
  if (o < 0) return o;
  const over = cwI(c.cg.add(CW.leaders).readPointer().add(o * CL.bytes), CL.vassalOf);
  return over < 0 ? o : over;
}

function cwPiece(c, tribe, i) {
  const n = cwI(c.cg, CW.pieceCount + tribe * 0x1C);
  if (!(i >= 0 && i < n)) throw new Error('no army ' + i + ' (you have ' + n + ')');
  return c.cg.add(CW.pieceList + tribe * 0x1C).readPointer().add(i * 4).readPointer();
}

function cwShown(w) {
  // Window::is_visible 0x00A54740: flags bit 0 on the window and every parent
  for (let i = 0; !w.isNull() && i < 16; i++) {
    if (!(w.add(W_FLAGS).readU32() & 1)) return false;
    w = w.add(W_PARENT).readPointer();
  }
  return true;
}

function cwSafe(c) {
  // the safe point (docs/research/wire-ctw.md section 1): the map is the top modal window and its post-turn step is
  // not running (stack_count is raised only around ConquestWin::post_turn_processing)
  const m = st.modalPtr ? st.modalPtr.readPointer() : NULL;
  if (!m.equals(c.win)) throw new Error('a window is up over the map: answer it first (modal reads it, modal --press answers it)');
  if (cwI(c.win, CW.stackCount) !== 0) throw new Error('the map is busy with the turn (its post-turn step runs): try again in a moment');
}

function cwMapGate(c, mode) {
  // ConquestWin::on_left_click's own gate (0x00779BB7..0x00779C61), with mode the picking mode the click acts in
  if (cwI(c.cg, CW.retFromScen) >= 0 && mode !== 1 && mode !== 7 && mode !== 10) {
    throw new Error('the turn is being played (the other nations move): wait for your turn (campaign wait)');
  }
  if (cwI(c.cg, CW.gameEnd) !== 0) throw new Error('the campaign has ended');
  if (cwI(c.win, CW.nukeEffect) !== 0) throw new Error('a nuclear strike is playing on the map: wait for it');
  if (cwShown(c.win.add(CW.diploWin)) && CW_DIPLO_MODES.indexOf(mode) < 0) {
    throw new Error('the diplomacy window is open: campaign cancel closes it');
  }
  if (cwShown(c.win.add(CW.invadeWin))) {
    throw new Error('You are being invaded. You must resolve the battle before proceeding. (modal --press start, or bribe)');
  }
}

function cwPanelGate(c) {
  // ConquestIFace::on_button_clicked's gate (0x00762830, pseudocode lines 1-5) and its game_end test
  if (cwI(c.cg, CW.retFromScen) >= 0) throw new Error('the turn is being played (the other nations move): wait for your turn (campaign wait)');
  if (cwI(c.win, CW.picking) >= 0) throw new Error('a picking mode is on (' + cwI(c.win, CW.picking) + '): campaign cancel leaves it');
  if (cwI(c.win, CW.nukeEffect) !== 0) throw new Error('a nuclear strike is playing on the map: wait for it');
  if (cwI(c.cg, CW.gameEnd) !== 0) throw new Error('the campaign has ended');
}

function cwErrMark(c) { return c.win.add(CW.errTime).readU32(); }

function cwErrSince(c, mark) {
  // the line ConquestWin::add_error put on the map since mark, or null
  if (c.win.add(CW.errTime).readU32() === mark) return null;
  try { return stringText(c.win.add(CW.errText)) || null; } catch (e) { return null; }
}

function cwWithString(name, fn) {
  // a game String holding name, for the handlers that compare a button's name (on_button_clicked(String const &))
  const s = Memory.alloc(0x40);
  F.ctor(s, Memory.allocAnsiString(name));
  try { return fn(s); } finally { F.dtor(s); }
}

function cwPieceState(c, i) {
  const p = cwPiece(c, c.me, i);
  return {piece: i, node: cwI(p, CP.node), move: cwI(p, CP.move), attack: cwI(p, CP.attack), moved: cwI(p, CP.moved)};
}

function ctwMove(a) {
  // the two clicks of a move: pick the army up (on_left_click 0x00779FA2..0x0077A107: refused while moved != 0; else
  // piece.dragging = 1, win.dragging_piece = piece, win.dragging_move_node = piece.move_node, piece.move_node = -1,
  // and for the attacking piece the attack fields too) and drop it on the target (0x00779CC7..0x00779CFC:
  // ConquestPieces::drop_piece(tribe, piece, node, 0), thiscall on cg+0x31C, ret 0x10; then, unless a Teleport card
  // is being played, win.dragging_piece = -1). Dropping on the army's own node clears its move or attack (drop_piece's
  // LAB_007add28 path). drop_piece may ask (a war declaration, a truce, the dangerous-attack advice): a BasePop.
  const c = cwCtx(a);
  cwSafe(c);
  const mode = cwI(c.win, CW.picking);
  if (mode >= 0) throw new Error('a picking mode is on (' + mode + '): campaign cancel leaves it, or finish it');
  cwMapGate(c, mode);
  const target = a.node;
  cwNode(c, target);
  const piece = a.piece;
  const p = cwPiece(c, c.me, piece);
  const dp = cwI(c.win, CW.dragPiece);
  const teleport = cwI(c.cg, CW.teleport) !== 0;
  if (dp >= 0 && dp !== piece) {
    throw new Error(teleport ? 'a Teleport card waits for army ' + dp + ': move that army'
                             : 'army ' + dp + ' is picked up: campaign cancel puts it back');
  }
  if (dp < 0) {
    if (cwI(p, CP.moved) !== 0) {
      throw new Error('this army may not move this turn: armies gained during the current turn, or that performed an ' +
                      'overrun, may not move or support (the game\'s rule)');
    }
    p.add(CP.dragging).writeS32(1);
    c.win.add(CW.dragPiece).writeS32(piece);
    c.win.add(CW.dragMove).writeS32(cwI(p, CP.move));
    p.add(CP.move).writeS32(-1);
    if (piece === cwI(c.cg, CW.attackingPiece)) {
      c.win.add(CW.dragAttack).writeS32(cwI(p, CP.attack));
      p.add(CP.attack).writeS32(-1);
      c.cg.add(CW.attackingPiece).writeS32(-1);
      c.cg.add(CW.attackingTribe).writeS32(-1);
      c.win.add(CW.curCountry).writeS32(-1);
      c.win.add(CW.curLink).writeS32(-1);
    }
  }
  const mark = cwErrMark(c);
  // can_drop_army's answer code before the drop (ConquestNode::can_drop_army 0x007A6540, read-only: Atlas
  // conquest.html#moving), for the reply
  let code = null;
  try {
    code = cwFn(a, 'can_drop_army', 'int', ['pointer', 'int', 'int', 'int'])(
      cwNode(c, target), c.me, piece, piece === cwI(c.cg, CW.attackingPiece) ? 1 : 0);
  } catch (e) { code = null; }
  cwFn(a, 'drop_piece', 'int', ['pointer', 'int', 'int', 'int', 'int'])(c.cg.add(CW.pieces), c.me, piece, target, 0);
  if (cwI(c.cg, CW.teleport) === 0) c.win.add(CW.dragPiece).writeS32(-1);
  return Object.assign(cwPieceState(c, piece), {code: code, target: target, error: cwErrSince(c, mark),
                                                 arrow: cwI(c.win, CW.curLink) >= 0});
}

function cwEnter(a, c) {
  // turn a picking mode on as its button does: build_button through ConquestIFace::on_button_clicked 0x00762830
  // (ECX = win+0x101C: picking_node = 2), the diplomacy window's territory, vassal, peace, war and negotiate through
  // ConquestDiploWin::on_button_clicked 0x00748B30 (ECX = win+0x19D8: picking_node = 3..6 or 8 and
  // ConquestGame::set_diplo_targets(player, mode), which marks the targets' ConquestNode::card_target +0xA8)
  cwPanelGate(c);
  if (a.enter === 'build') {
    cwWithString('build_button', (s) => cwFn(a, 'iface_clicked', 'void', ['pointer', 'pointer'])(c.win.add(CW.iface), s));
    return;
  }
  if (a.enter === 'negotiate' && c.cg.add(CW.noNegotiation + 8).readU16() !== 0) {
    // ConquestDiploWin::update_visibility 0x007496D0 disables the negotiate button while no_negotiation_text is set
    throw new Error('this campaign has no negotiation (the diplomacy window\'s Negotiate button is disabled)');
  }
  cwWithString(a.enter, (s) => cwFn(a, 'diplo_clicked', 'void', ['pointer', 'pointer'])(c.win.add(CW.diploWin), s));
}

function cwTargetOf(c, nation) {
  // a marked territory of the nation (owner' as the click reads it), for the deals made on a nation
  for (let n = 0; n < c.nodeCount; n++) {
    if (cwI(cwNode(c, n), CN.target) !== 0 && cwOwner(c, n) === nation) return n;
  }
  return -1;
}

function ctwClick(a) {
  // a territory click in a picking mode (ConquestWin::on_left_click's switch, 0x0077A128 on): a.enter turns the mode
  // on first (cwEnter), a.mode is the mode the caller expects, a.node the territory or a.nation the nation whose marked
  // territory takes the click. The calls and their ECX are on_left_click's (disassembly 0x0077A18C..0x0077A9BF).
  const c = cwCtx(a);
  cwSafe(c);
  const before = cwI(c.win, CW.picking);
  let entered = false;
  if (a.enter && !(a.enter === 'build' && before === 2)) {
    if (before >= 0) throw new Error('a picking mode is on (' + before + '): campaign cancel leaves it first');
    cwEnter(a, c);
    entered = true;
  }
  const mode = cwI(c.win, CW.picking);
  const reset = () => { if (entered && cwI(c.win, CW.picking) === mode) c.win.add(CW.picking).writeS32(-1); };
  try {
    if (a.mode !== undefined && mode !== a.mode) {
      throw new Error(mode < 0 ? 'the game is not asking for this now (no picking mode is on)'
                              : 'the game is in picking mode ' + mode + ', not ' + a.mode);
    }
    cwMapGate(c, mode);
    let node = a.node;
    if (a.nation !== undefined && a.nation !== null) {
      node = cwTargetOf(c, a.nation);
      if (node < 0) throw new Error('no territory of that nation is highlighted for this: the game does not offer it now');
    }
    const N = cwNode(c, node);
    const marked = cwI(N, CN.target) !== 0;
    const over = cwOwner(c, node);
    const L = c.L;
    const mark = cwErrMark(c);
    const out = {mode: mode, node: node};
    const refuse = (msg) => { throw new Error(msg); };
    switch (mode) {
      case 1: {    // place an army: own (or ally's with ally_move) territory without one
        const own = over === c.me || (cwI(c.cg, CW.allyMove) !== 0 && over >= 0 &&
                    cwI(c.cg.add(CW.leaders).readPointer().add(over * CL.bytes), CL.stances + c.me * 4) === 2);
        const has = cwFn(a, 'has_army', 'int', ['pointer'])(N);
        if (!own) refuse('You must place armies in your own territories');
        if (has) refuse('Only one army may occupy a territory');
        cwFn(a, 'add_army', 'void', ['pointer', 'int', 'int'])(c.cg.add(CW.pieces), node, cwI(c.win, CW.overrun) === 0 ? 1 : 0);
        cwFn(a, 'find_links', 'int', ['pointer', 'int', 'int'])(c.cg, c.me, 0);
        if (!cwFn(a, 'need_new_armies', 'int', ['pointer'])(L)) {
          c.win.add(CW.picking).writeS32(-1);
          if (cwI(c.cg, CW.stepAi) !== 0) c.cg.add(CW.nextTribe).writeS32(1);
          out.done = true;
        }
        break;
      }
      case 7: {    // remove an army from an own territory
        if (over !== c.me) refuse('You must remove an army from your own territory');
        if (!cwFn(a, 'has_army', 'int', ['pointer'])(N)) refuse('You must select a territory with an army');
        cwFn(a, 'remove_army', 'void', ['pointer', 'int'])(c.cg.add(CW.pieces), node);
        c.win.add(CW.picking).writeS32(-1);
        if (cwI(c.cg, CW.stepAi) !== 0) c.cg.add(CW.nextTribe).writeS32(1);
        else cwFn(a, 'find_links', 'int', ['pointer', 'int', 'int'])(c.cg, c.me, 0);
        out.done = true;
        break;
      }
      case 2: {    // build: raise the level (the click's popup for too little tribute is given as the refusal line)
        if (!cwFn(a, 'can_buy_infra', 'int', ['pointer', 'int'])(L, node)) {
          if (over !== c.me) refuse('You may only upgrade your own territories.');
          const cost = cwFn(a, 'get_build_cost', 'int', ['pointer', 'int'])(L, node);
          if (cwI(L, CL.tribute) < cost) {
            refuse('You do not have enough Tribute to upgrade this territory\'s strength.  You need ' + cost + ' Tribute.');
          }
          refuse('Territories may not be upgraded beyond level ' + (cwI(c.cg, CW.levelCapAge) + 1) + '.');
        }
        out.cost = cwFn(a, 'get_build_cost', 'int', ['pointer', 'int'])(L, node);
        cwFn(a, 'buy_build', 'int', ['pointer', 'int'])(L, node);
        c.win.add(CW.picking).writeS32(-1);
        break;
      }
      case 3:      // buy a territory (its own refusal lines when not marked come from add_error)
        if (!marked) refuse('the game does not offer this territory for sale (it is not highlighted): a barbarian ' +
                            'one, another nation\'s capital, or not on your border');
        cwFn(a, 'propose_buy_territory', 'int', ['pointer', 'int', 'int'])(L, node, over);
        break;
      case 4:
        if (!marked) refuse('that nation is not highlighted for a vassal offer');
        cwFn(a, 'propose_buy_vassal', 'int', ['pointer', 'int'])(L, over);
        break;
      case 5:
        if (!marked) refuse('that nation is not highlighted for peace or an alliance');
        cwFn(a, 'propose_peace', 'int', ['pointer', 'int'])(L, over);
        c.win.add(CW.picking).writeS32(-1);
        break;
      case 6:
        if (!marked) refuse('that nation is not highlighted for a declaration of war');
        cwFn(a, 'declare_war', 'int', ['pointer', 'int', 'int'])(L, over, 0);
        c.win.add(CW.picking).writeS32(-1);
        break;
      case 8: {    // negotiate: the diplomacy window hides (vtable +0x14), then ConquestNegotiateWin::exec(owner', 0)
        if (!marked) refuse('that nation is not highlighted for negotiation');
        const dw = c.win.add(CW.diploWin);
        new NativeFunction(dw.readPointer().add(0x14).readPointer(), 'void', ['pointer'], 'thiscall')(dw);
        c.win.add(CW.picking).writeS32(-1);
        cwFn(a, 'negotiate_exec', 'int', ['pointer', 'int', 'pointer'])(c.win.add(0x1E84), over, NULL);
        break;
      }
      case 9:
        if (!cwFn(a, 'can_buy_nuke', 'int', ['pointer', 'int'])(L, node)) {
          if (over !== c.me) refuse('You may only place nuclear missiles in your own territory.');
          refuse('the game does not let you place a nuclear missile there now');
        }
        cwFn(a, 'buy_nuke', 'int', ['pointer', 'int'])(L, node);
        c.win.add(CW.picking).writeS32(-1);
        break;
      default:
        throw new Error(mode < 0 ? 'no picking mode is on: nothing to click a territory for'
                                 : 'picking mode ' + mode + ' has no engine route here (10 nuclear targets: a click)');
    }
    out.error = cwErrSince(c, mark);
    out.after = cwI(c.win, CW.picking);
    return out;
  } finally {
    // a mode this call turned on is left as the window's Close (or the build button again) leaves it: the panel and
    // the army clicks work only with no picking mode on
    reset();
  }
}

function ctwCard(a) {
  // play a strategic card from the hand: the hover (ConquestMouseover::set_bonus_card 0x0076BD80 ->
  // ConquestGame::set_card_targets(player, index, 0), ECX = cg, which marks card_target), the card click
  // (ConquestIFace::on_left_click 0x00761FE0: refused while ret_from_scen >= 0, game_end, or picking mode 1 or 10;
  // a strategic card (type data +0x3C) is armed only while no_negotiation_text is empty: picking_node = 0,
  // selected_card = index), then the territory click in mode 0 (marked: ConquestGame::play_strategic_card(player,
  // index, node), ret 0xC). Build Wonder opens ConquestWonderWin, Talleyrand and Fouche pop-ups, after them
  // ConquestRewardWin. A card already armed (Fouche's second territory) skips the hover and the arming.
  const c = cwCtx(a);
  cwSafe(c);
  const mode = cwI(c.win, CW.picking);
  const idx = a.card;
  const n = cwI(c.L, CL.handCount);
  if (!(idx >= 0 && idx < n)) throw new Error('no card ' + idx + ' in your hand (you hold ' + n + ')');
  const type = cwI(c.L.add(CL.hand).readPointer().add(idx * 0x10), 4);
  const data = c.cg.add(CW.cardTypes).readPointer().add(type * 0x58);
  const armed = mode === 0 && cwI(c.win, CW.selectedCard) === idx;
  if (!armed) {
    if (cwI(c.cg, CW.retFromScen) >= 0) throw new Error('the turn is being played (the other nations move): wait for your turn');
    if (cwI(c.cg, CW.gameEnd) !== 0) throw new Error('the campaign has ended');
    if (mode === 1 || mode === 10) throw new Error('the game is asking for something else first (picking mode ' + mode + ')');
    if (cwI(data, 0x3C) === 0) throw new Error('not a strategic card: it is played in a battle (campaign pick in the cards window before one)');
    if (c.cg.add(CW.noNegotiation + 8).readU16() !== 0) throw new Error('this campaign does not let strategic cards be played');
    c.win.add(CW.picking).writeS32(-1);
    c.win.add(CW.selectedCard).writeS32(-1);
    cwFn(a, 'set_card_targets', 'int', ['pointer', 'int', 'int', 'pointer'])(c.cg, c.me, idx, NULL);
    c.win.add(CW.picking).writeS32(0);
    c.win.add(CW.selectedCard).writeS32(idx);
  }
  const disarm = () => { c.win.add(CW.picking).writeS32(-1); c.win.add(CW.selectedCard).writeS32(-1); };
  try {
    cwMapGate(c, 0);
  } catch (e) { disarm(); throw e; }
  const node = a.node;
  const N = cwNode(c, node);
  if (cwI(N, CN.target) === 0) {
    const over = cwOwner(c, node);
    disarm();
    if (type === 1 && over === c.me && cwI(N, CN.wonder) >= 0) throw new Error('Only one Wonder can be built in a territory.');
    throw new Error('Card must be played in a highlighted territory');
  }
  const mark = cwErrMark(c);
  cwFn(a, 'play_strategic_card', 'void', ['pointer', 'int', 'int', 'int'])(c.cg, c.me, idx, node);
  return {card: idx, type: type, node: node, error: cwErrSince(c, mark), after: cwI(c.win, CW.picking),
          teleport: cwI(c.cg, CW.teleport) !== 0, drag: cwI(c.win, CW.dragPiece)};
}

function ctwPick(a) {
  // a choice in the window the game opened, which only a pointer makes there, then its OK:
  // - ConquestPickCardWin (win+0x4B44, a bought card): index +0x4DC = 0..2 (on_left_click 0x007583E0 writes it), then
  //   on_button_clicked 0x00758270 ("okay" closes when index >= 0);
  // - ConquestWonderWin (win+0x2E5C, the Build Wonder card): t +0x4AC = avail_wonders[i] (SimpleArray +0x4B0: count
  //   +0x4B4, data +0x4C0; on_left_click 0x0075B3D0 writes it), then on_button_clicked 0x0075B1D0 ("okay");
  // - ConquestCardWin (win+0x4678, tactical cards before a battle): the hand card i moves between the available list
  //   (avail_cards +0x480: count +0x484, data +0x490; scroll cur_avail +0x4C0) and the chosen one (select_cards +0x49C:
  //   count +0x4A0, data +0x4AC; cur_select +0x4C4) by the two spot calls a double click makes, slot indices, no
  //   pixels: on_spot_left_click 0x00746E70 then on_spot_left_double_click 0x00746DA0 (thiscall(slot, list, rect)).
  //   The single click is ignored for 350 ms after a double click (double_click_time +0x4C8).
  const c = cwCtx(a);
  const m = st.modalPtr.readPointer();
  const i = a.choice;
  if (m.equals(c.win.add(CW.pickWin))) {
    if (!(i >= 0 && i < 3)) throw new Error('choose card 0, 1 or 2');
    m.add(0x4DC).writeS32(i);
    cwWithString('okay', (s) => cwFn(a, 'pick_clicked', 'void', ['pointer', 'pointer'])(m, s));
    return {window: 'ConquestPickCardWin', choice: i};
  }
  if (m.equals(c.win.add(CW.wonderWin))) {
    const n = cwI(m, 0x4B4);
    if (!(i >= 0 && i < n)) throw new Error('choose a wonder 0..' + (n - 1));
    m.add(0x4AC).writeS32(cwI(m.add(0x4C0).readPointer(), i * 4));
    cwWithString('okay', (s) => cwFn(a, 'wonder_clicked', 'void', ['pointer', 'pointer'])(m, s));
    return {window: 'ConquestWonderWin', choice: i, wonder: cwI(m, 0x4AC)};
  }
  if (m.equals(c.win.add(CW.cardWin))) {
    const find = (cnt, data) => {
      const k = cwI(m, cnt);
      const p = m.add(data).readPointer();
      for (let j = 0; j < k; j++) if (cwI(p, j * 4) === i) return j;
      return -1;
    };
    let list = 0;
    let at = find(0x484, 0x490);
    if (at < 0) { list = 1; at = find(0x4A0, 0x4AC); }
    if (at < 0) throw new Error('card ' + i + ' of your hand is not in this window\'s lists (only tactical cards are)');
    if (cwI(m, 0x478) >= 0) m.add(0x478).writeS32(-1);
    const tg = findExport(['winmm.dll', 'kernel32.dll'], 'timeGetTime');
    if (tg && ((new NativeFunction(tg, 'uint', [], 'stdcall')() - m.add(0x4C8).readU32()) | 0) <= 0x15D) {
      throw new Error('too soon after the last card: try again in half a second');
    }
    const slot = at - cwI(m, list === 0 ? 0x4C0 : 0x4C4);
    cwFn(a, 'card_spot', 'int', ['pointer', 'int', 'int', 'pointer'])(m, slot, list, NULL);
    cwFn(a, 'card_spot_double', 'int', ['pointer', 'int', 'int', 'pointer'])(m, slot, list, NULL);
    const moved = list === 0 ? find(0x4A0, 0x4AC) >= 0 : find(0x484, 0x490) >= 0;
    return {window: 'ConquestCardWin', choice: i, chosen: list === 0 ? moved : !moved, moved: moved};
  }
  throw new Error('no choice to make: the window up is not a card, wonder or battle-card choice');
}

function ctwCancel(a) {
  // the right click (ConquestWin::on_right_click 0x00779B20, thiscall(x, y), ret 8: leaves modes 0, 2, 8, 9 and puts
  // a picked-up army back), the diplomacy window's Close (ConquestDiploWin::on_button_clicked "close": hide,
  // pending_close, picking_node = -1) when that window is shown, and picking_node = -1 for modes 3..6 (what Close
  // writes). Modes 1 and 7 are the game's own questions: the right click leaves them too, so they stay.
  const c = cwCtx(a);
  cwSafe(c);
  const before = {mode: cwI(c.win, CW.picking), drag: cwI(c.win, CW.dragPiece)};
  cwFn(a, 'right_click', 'void', ['pointer', 'int', 'int'])(c.win, 0, 0);
  let closed = false;
  if (cwShown(c.win.add(CW.diploWin))) {
    cwWithString('close', (s) => cwFn(a, 'diplo_clicked', 'void', ['pointer', 'pointer'])(c.win.add(CW.diploWin), s));
    closed = true;
  }
  const m = cwI(c.win, CW.picking);
  if (m >= 3 && m <= 6) c.win.add(CW.picking).writeS32(-1);
  return {before: before, after: {mode: cwI(c.win, CW.picking), drag: cwI(c.win, CW.dragPiece)}, closed: closed};
}
// ---- end of Campaign

// ---- Deferred calls (Python: play.py op_modal _press; docs/pure-wire.md)
// Game calls that may open a window of their own run here, not as jobs. A job runs inside our pump hook, and hooks do
// not fire inside a hook callback: a window opened there would run its modal loop with no pump, so nothing could
// answer it. A deferred call runs from a one-shot thread timer instead (SetTimer with a NativeCallback, armed from the
// pump): the game's own message loop (d3dgl.dll: PeekMessageW, DispatchMessageW) calls it outside every hook, so a
// window it opens pumps as usual, and a deferred call queued meanwhile runs nested in that window's loop and can
// answer it (up to DF_MAX_DEPTH deep). Python queues one with job('defer') and follows it with job('defer_state');
// both answer at once from the RPC thread, so they work while a deferred call waits inside a window it opened.
// - press: the vtable slot on_left_click (+0xD8; Window's virtual, thiscall(x, y)) of a button in the modal window,
//   the function a real click ends in. Button::on_left_click never reads x or y: it checks Window::is_enabled on the
//   parent and its own flags & 0x18, runs the ButtonGroup step and tells the parent on_button_clicked (Button*, id and
//   name forms). Only Button, CheckBox and DropButton (the slot holds one of those three): a ListBox or Scroll reads
//   the point. Checked at the moment of the press: the modal window is still the one listed, the button is under it,
//   it and every window up to the modal one are shown (flags bit 0), and it and every parent are enabled (flags &
//   0x18 == 0, which is all Window::is_enabled 0x0042A390 tests). Window: +0x08 flags, +0x74 parent (rise.pdb).
const df = {items: [], seq: 0, armed: false, depth: 0, cb: null, setTimer: null, killTimer: null, clicks: []};
const DF_MAX_DEPTH = 4, DF_KEEP = 40;
const W_FLAGS = 0x08, W_PARENT = 0x74, W_ON_LEFT_CLICK = 0xD8;

function deferInit(v) {
  df.clicks = [v.button_click, v.checkbox_click, v.dropbutton_click].filter((x) => x).map((x) => va(x));
  df.setTimer = u32fn('SetTimer', 'pointer', ['pointer', 'pointer', 'uint', 'pointer']);
  df.killTimer = u32fn('KillTimer', 'int', ['pointer', 'pointer']);
  df.cb = new NativeCallback((hwnd, msg, id, time) => {
    try { df.killTimer(NULL, id); } catch (e) { /* a one-shot either way: armed is cleared below */ }
    df.armed = false;
    deferRun();
  }, 'void', ['pointer', 'uint', 'pointer', 'uint'], 'stdcall');
  keep.push(df.cb);
}

function deferArm() {
  // from the pump (the game thread: a thread timer belongs to the thread that sets it)
  if (df.armed || !df.setTimer || df.depth >= DF_MAX_DEPTH) return;
  const d = df.items.find((x) => x.state === 'queued');
  if (!d) return;
  if (df.setTimer(NULL, NULL, 0, df.cb).isNull()) {
    d.state = 'error';
    d.error = 'SetTimer failed: the deferred call cannot run';
    return;
  }
  df.armed = true;
}

function deferRun() {
  const d = df.items.find((x) => x.state === 'queued');
  if (!d) return;
  d.state = 'running';
  d.depth = ++df.depth;
  try {
    d.result = DEFER_KINDS[d.kind](d.args) || {};
    d.state = 'done';
  } catch (e) {
    d.state = 'error';
    d.error = ('' + e.message).indexOf('system error') >= 0
      ? 'the game raised an exception inside the ' + d.kind + '; the game carried on, but check its state'
      : '' + e.message;
  } finally {
    df.depth--;
    d.frame = frame();
    d.ended = Date.now();
  }
}

function deferQueue(a) {
  if (!DEFER_KINDS[a.kind]) throw new Error('unknown deferred call ' + a.kind);
  if (a.kind === 'press') pressCheck(a, false);      // a wrong target is refused now, not in the timer
  const d = {id: ++df.seq, kind: a.kind, args: a, state: 'queued', queued: Date.now()};
  df.items.push(d);
  if (df.items.length > DF_KEEP) df.items = df.items.filter((x) => x.state === 'queued' || x.state === 'running' ||
                                                                    Date.now() - x.ended < 60000);
  return {id: d.id};
}

function deferState(a) {
  const d = df.items.find((x) => x.id === a.id);
  if (!d) throw new Error('no deferred call ' + a.id);
  if (a.cancel && d.state === 'queued') { d.state = 'error'; d.error = 'cancelled before it ran'; d.ended = Date.now(); }
  return {id: d.id, kind: d.kind, state: d.state, error: d.error || null, result: d.result || null,
          depth: d.depth || 0, frame: d.frame === undefined ? frame() : d.frame,
          modal: st.modalPtr ? st.modalPtr.readPointer().toString() : null};
}

function pressCheck(a, now) {
  // -> the on_left_click to call; throws a plain reason when the press would do nothing or the wrong thing
  const btn = ptr(a.btn);
  const root = ptr(a.root);
  if (now) {
    const m = st.modalPtr ? st.modalPtr.readPointer() : NULL;
    if (!m.equals(root)) throw new Error('the window changed before the press (the modal window is now ' +
                                         (m.isNull() ? 'none' : m) + ')');
  }
  const fn = btn.readPointer().add(W_ON_LEFT_CLICK).readPointer();
  if (!df.clicks.some((c) => c.equals(fn))) {
    const v = toVa(fn);
    throw new Error('not a button: no engine press for this control (its on_left_click is ' +
                    (v === null ? fn : '0x' + v.toString(16)) + ', not Button, CheckBox or DropButton)');
  }
  let w = btn;
  let under = false;
  for (let i = 0; !w.isNull() && i < 16; i++) {
    const f = w.add(W_FLAGS).readU32();
    if (!under && !(f & 1)) throw new Error(w.equals(btn) ? 'the button is hidden' : 'the window holding the button is hidden');
    if (f & 0x18) throw new Error(w.equals(btn) ? 'the button is disabled' : 'the window holding the button is disabled');
    if (w.equals(root)) under = true;
    w = w.add(W_PARENT).readPointer();
  }
  if (!under) throw new Error('the button is not in the modal window');
  return fn;
}

function pressRun(a) {
  const fn = pressCheck(a, true);
  new NativeFunction(fn, 'void', ['pointer', 'int', 'int'], 'thiscall')(ptr(a.btn), 0, 0);
  return {pressed: true};
}

const DEFER_KINDS = {press: pressRun, ctw_move: ctwMove, ctw_click: ctwClick, ctw_card: ctwCard, ctw_pick: ctwPick,
                     ctw_cancel: ctwCancel};    // ctw_*: the Campaign section
// ---- end of Deferred calls
