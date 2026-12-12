// -- probes -------------------------------------------------------------------------------------
// The debugger's probes, three small jobs in this order: hardware watchpoints (rpc watch / unwatch; Python:
// sightops.py op_watch), the crash catch (crashCatch, from rpc early and install; Python: gamemessages.py
// crash_reply, incidentops.py _on_crash_filter), and the helpers of rpc hook / unhook (Python: hookops.py op_trace,
// op_count, op_unhook).

// -- watch: hardware watchpoints on the main thread ------------------------------------------------
const wt = {slots: [null, null, null, null], handler: false};    // the four debug registers' watches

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
// per id ('crash-dumped-<id>', gamemessages.py crash_reply): Frida hands a message to the oldest waiting recv of its
// type, so with one shared type two threads crashing at once could take each other's reply and one would wait forever.
// recv().wait() releases the JS lock, so the engine's RPCs (threads()) run meanwhile; the engine always answers
// (within 10 s, whatever happened). Then the game's own path goes on (RON Revived's filter, the game's end).
const cr = {on: false, seq: 0, error: null, caught: 0};    // on, the last reply id, why it failed, crashes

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
