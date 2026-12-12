// -- capture DLL --------------------------------------------------------------------------------
// Loads the capture DLL (cfg.capDll from rpc install) on the main thread and hands it each presented frame
// (capOnFlip, from headless.js's present hook) while a reader wants one. Python: game.py cap_dll; framebuf.py
// reads the frames from the DLL's shared memory.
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
