// -- virtual input hooks ------------------------------------------------------------------------
// headlessInputHooks (called by headlessWindowHooks, headless.js) replaces user32's GetCursorPos, GetKeyState,
// GetAsyncKeyState, GetForegroundWindow and GetKeyboardState in a headless run, so the game sees the virtual
// input (input.js) and RON Revived's PLAY press (revived-play.js) instead of the real devices.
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
