// -- virtual input ------------------------------------------------------------------------------
// In a headless run the game's cursor and key queries answer from this state only, so the person's
// real mouse and keyboard never reach the game; actions post window messages to the game window.
// This part: the state (vi), the steps of an 'input' job (runJob starts it, inputTick runs it from the
// pump) and isModal. Python: vinput.py describes the steps, inputops.py sends them. input-hooks.js installs
// the query replacements that answer from this state.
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
