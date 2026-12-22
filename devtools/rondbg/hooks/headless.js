// -- headless -----------------------------------------------------------------------------------
// The renderer draws and presents only while d3dgl's MessageHandler::is_active is set, and only
// MessageHandler::OnActivate writes it. Headless runs hold it at 1 through a pointer (the default)
// or patch its two readers (the fallback), and keep the window off-screen and off the taskbar.
// rpc early puts it on (headlessWindowHooks when opts.headless); the pump keeps it drawing (holdActive,
// sendActivateOnce); rpc setactivation switches a running game to the patch fallback. Python: game.py.
// This part holds a second job: between cloakWindow and headlessWindowHooks, the replacement of the game's
// message boxes that every start puts on (boxHooks), from here in a headless game and from youInstall
// (you-play.js) in a visible one.
const hl = {                           // the headless state: activation, the window, draw counts, pop-ups
  on: false, draw: false, activation: null, cfg: null, d3: null, hwnd: null, offX: 0, offY: 0,
  drawn: 0, flips: 0, presented: 0, shownScenes: 0, sceneSince: false, activeCleared: 0, held: false, activateSent: false, blocked: {},
  error: null, cloaked: false, popups: [],
};

// The battle's frames: drawn counts scene renders, shownScenes the shown flips that had a render since the flip
// before (presented counts menus and loading screens too), so shownScenes never passes drawn.
function countScene() { hl.drawn++; hl.sceneSince = true; }
function countFlip(shown) {
  hl.flips++;
  if (shown) {
    hl.presented++;
    if (hl.sceneSince) hl.shownScenes++;
  }
  hl.sceneSince = false;
}
const U = {};                          // user32 functions called directly (u32fn), by name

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
      countFlip(hl.activation === 'patch' || hl.d3.isActive.readS32() !== 0);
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
  // (off every monitor it fails with "Could not fetch active DXGI output!"), so headless means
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
  // hands off the person's devices: nothing in the game may move, confine or synthesise them
  blockCall('ClipCursor', 'int', ['pointer'], 1);
  blockCall('SetCursorPos', 'int', ['int', 'int'], 1);
  blockCall('SendInput', 'uint', ['uint', 'pointer', 'int'], (n) => n);
  blockCall('mouse_event', 'void', ['uint', 'uint', 'uint', 'uint', 'pointer'], undefined);
  blockCall('keybd_event', 'void', ['uint8', 'uint8', 'uint', 'pointer'], undefined);
  headlessInputHooks();
  hl.on = true;
}
