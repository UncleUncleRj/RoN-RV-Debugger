// -- probes -------------------------------------------------------------------------------------
// The debugger's probes, small jobs in this order: hardware watchpoints (rpc watch / unwatch; Python:
// sightops.py op_watch), the crash catch (crashCatch, from rpc early and install; Python: gamemessages.py
// crash_reply, incidentops.py _on_crash_filter), and the helpers of rpc hook / unhook (Python: hookops.py op_trace,
// op_count, op_probe, op_unhook): the hook end, string arguments, call times and probe reads.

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

// -- timing: the hooks' clock and per-hook call times (rpc hook spec.time; Python: hooktimes.py) -----------
// QueryPerformanceCounter through a small stub that returns its low dword from a buffer on its own stack, so calls
// on several threads never share one; a duration is the low dwords' difference (exact below 2^32 ticks, minutes)
const clk = {fn: null, perUs: 0};
const TIME_SAMPLE = 20000;                  // durations kept for the median: all of them, then a uniform sample

function clock() {
  if (clk.fn) return clk.fn;
  const k32 = Process.getModuleByName('kernel32.dll');
  const qpf = new NativeFunction(k32.getExportByName('QueryPerformanceFrequency'), 'int', ['pointer'],
                                 {abi: 'stdcall', exceptions: 'propagate'});
  const b = Memory.alloc(8);
  qpf(b);
  clk.perUs = b.readU64().toNumber() / 1e6;
  const code = Memory.alloc(Process.pageSize);
  Memory.protect(code, Process.pageSize, 'rwx');
  const w = new X86Writer(code, {pc: code});
  w.putSubRegImm('esp', 8);
  w.putPushReg('esp');                      // the buffer's address (push esp pushes the value before the push)
  w.putCallAddress(k32.getExportByName('QueryPerformanceCounter'));   // stdcall: pops its argument
  w.putMovRegRegPtr('eax', 'esp');
  w.putAddRegImm('esp', 8);
  w.putRet();
  w.flush();
  clk.fn = new NativeFunction(code, 'uint32', [], {scheduling: 'exclusive', exceptions: 'propagate'});
  return clk.fn;
}

function newTimes(k) {
  return {calls: 0, total: 0, max: 0, min: -1, k: k, slow: [], sample: new Float64Array(TIME_SAMPLE), kept: 0};
}

// one call's duration (us); entry() makes its record only when it is among the k slowest so far
function addTime(tm, us, entry) {
  tm.calls++;
  tm.total += us;
  if (us > tm.max) tm.max = us;
  if (tm.min < 0 || us < tm.min) tm.min = us;
  if (tm.kept < TIME_SAMPLE) tm.sample[tm.kept++] = us;
  else {
    const j = Math.floor(Math.random() * tm.calls);
    if (j < TIME_SAMPLE) tm.sample[j] = us;
  }
  const s = tm.slow;
  if (s.length < tm.k || us > s[s.length - 1].us) {
    const r = entry();
    r.us = us;
    let i = s.length;
    s.push(r);
    while (i > 0 && s[i - 1].us < us) { s[i] = s[i - 1]; i--; }
    s[i] = r;
    if (s.length > tm.k) s.pop();
  }
}

function timesOut(tm) {
  return {calls: tm.calls, total_us: tm.total, max_us: tm.max, min_us: tm.min < 0 ? 0 : tm.min, slow: tm.slow,
          sample: Array.from(tm.sample.subarray(0, tm.kept)), sampled: tm.calls > tm.kept};
}

// -- probe reads: a register, or a byte/word/dword at [expr + off] (rpc hook spec.reads; Python: probereads.py) --
function readExpr(ctx, r) {
  if (r.reg) return ctx[r.reg].toUInt32();
  const p = ptr(((readExpr(ctx, r.mem) + r.off) >>> 0).toString());
  return r.size === 1 ? p.readU8() : r.size === 2 ? p.readU16() : p.readU32();
}

function readAll(ctx, reads) {
  const out = [];
  for (const r of reads) {
    try { out.push(readExpr(ctx, r)); } catch (e) { out.push(null); }
  }
  return out;
}
