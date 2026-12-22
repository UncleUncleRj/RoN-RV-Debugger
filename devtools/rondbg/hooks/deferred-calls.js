// ---- Deferred calls (Python: modalops.py op_modal _press; docs/pure-wire.md)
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
// the calls queued and their ids, the timer and its depth, the on_left_click functions a press may reach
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
  gameFn(fn, 'void', ['pointer', 'int', 'int'])(ptr(a.btn), 0, 0);
  return {pressed: true};
}

function gameFn(addr, ret, args, abi) {
  // a game function a deferred call runs as a click would: exceptions 'propagate', so the game's own try/catch gets
  // the C++ exceptions it throws and catches itself (Compiler::compile behind a diplomacy offer's script, the end
  // window's Continue). Frida's default, 'steal', takes every exception raised during the call, caught by the game or
  // not, and turns it into a JS error ("system error"): the call stops half way through. An exception the game does
  // not catch ends the game, as the same click would.
  return new NativeFunction(addr, ret, args, {abi: abi || 'thiscall', exceptions: 'propagate'});
}

const DEFER_KINDS = {press: pressRun, ctw_move: ctwMove, ctw_click: ctwClick, ctw_card: ctwCard, ctw_pick: ctwPick,
                     ctw_cancel: ctwCancel};    // ctw_*: campaign.js
// ---- end of Deferred calls
