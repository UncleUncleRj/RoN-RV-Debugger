// -- rpc.exports: every method Python calls ----------------------------------------------------------
// game.py calls them through rpclink (Game.rpc); the keys and their answers are the engine's interface.
// Besides the table this holds real setup: early (at spawn: the crash catch, Steam, the headless window, the
// person's PLAY keys, the next game), install (after early, or alone on an attach: the game's addresses, the
// pump hooks on System::modal_idle and Game::loop, the deferred calls, the quit guard, the capture DLL, the
// You hooks) and hook / unhook (the probes of trace and count).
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
    // Game::init sets up every match, new or loaded, before its first frame: the count tells one match from the
    // next. The game clears `playing` while it writes a save, which looks like the end of the match otherwise.
    keep.push(Interceptor.attach(va(v.game_init), { onEnter() { st.matches++; st.saving = 0; } }));
    keep.push(Interceptor.attach(va(v.do_save), { onEnter() { st.saving++; }, onLeave() { st.saving--; } }));
    // waits on plain memory (frame, playing) are also checked from a timer, so they resolve even
    // when neither pump point is being called
    setInterval(() => { holdActive(); checkWaits(); if (you.on) youPoll(); }, 100);
    if (v.scene_render) {
      keep.push(Interceptor.attach(va(v.scene_render), { onEnter() { countScene(); if (you.on) youDraw(); } }));
    }
    st.modalPtr = v.window_modal ? va(v.window_modal) : null;
    deferInit(v);                                             // deferred-calls.js: engine button presses
    try { quitGuard(v.cancel_ticket); } catch (e) { /* the stock way out */ }   // quit-guard.js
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
        // deferred-calls.js: answered here, on the RPC thread, so they work while a deferred call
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
    const reads = spec.reads || null;          // probe reads (readAll): each hit records them in rec.reads
    // time: each call's duration (clock, on the calling thread; this per call, so recursion is safe), kept by
    // addTime until the hook ends on its time (not on its record limit); rpc hooktimes hands them out
    const tm = spec.time && !probe ? newTimes(spec.slow || 5) : null;
    if (tm) h.tm = tm;
    const now = tm ? clock() : null;
    const enter = function (args) {
      h.calls++;
      if (tm) {
        if (h.done) return;
        this.ci = h.calls;
        if (conv === 'thiscall' || conv === 'fastcall') this.ecx0 = this.context.ecx.toString();   // ecx at the call
        if (nargs) {
          const a = [];
          for (let i = 0; i < nargs; i++) a.push(args[i].toString());
          this.aw = a;
        }
      }
      if (!(h.count || h.done || h.sent >= h.n)) {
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
        if (reads) rec.reads = readAll(this.context, reads);
        h.sent++;
        if (wantRet || tm) {
          this.rec = rec;
        } else {
          send(rec);
          if (h.sent >= h.n) finishHook(h, 'limit');
        }
      }
      if (tm) this.t0 = now();                 // last: the hook's own work above is not timed
    };
    const leave = function (rv) {
      let us;
      if (this.t0 !== undefined) {
        us = ((now() - this.t0) >>> 0) / clk.perUs;
        const ctx = this;
        addTime(tm, us, () => {
          const r = {i: ctx.ci, frame: frame(), tid: ctx.threadId, caller: toVa(ctx.returnAddress)};
          if (ctx.aw) r.args = ctx.aw;
          if (ctx.ecx0) r.ecx = ctx.ecx0;
          return r;
        });
      }
      if (!this.rec) return;
      if (wantRet) this.rec.ret = rv.toString();
      if (us !== undefined) this.rec.us = us;
      send(this.rec);
      if (!tm && h.sent >= h.n) finishHook(h, 'limit');
    };
    h.listener = probe ? Interceptor.attach(target, enter)
                       : Interceptor.attach(target, {onEnter: enter, onLeave: leave});
    if (spec.ms) h.timer = setTimeout(() => finishHook(h, 'time'), spec.ms);
    st.hooks[id] = h;
    return true;
  },

  // a timed hook's call times (timesOut: calls, total, min, max, the slowest calls, the durations for a median)
  hooktimes(id) {
    const h = st.hooks[id];
    return h && h.tm ? timesOut(h.tm) : null;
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
      matches: st.matches, saving: st.saving > 0,
      speed: st.speedAddr ? st.speedAddr.readS32() : null,      // TurnControl::speed: 0 Very Slow .. 3 Fast
      automation: st.autoAddr ? st.autoAddr.readU8() : null,
      pumpAgeMs: st.lastPump ? Date.now() - st.lastPump : -1, pumpCalls: st.pumpCalls, loopCalls: st.loopCalls,
      frames: st.frames, steamInit: st.steamInit, quitGuard: {on: qg.on, skipped: qg.skipped},
      mainTid: st.mainTid, queue: st.queue.length, waits: st.waits.length,
      hooks: Object.keys(st.hooks).filter((k) => !st.hooks[k].done).length,
      mode: hl.on ? (hl.draw ? 'headless' : 'headless-nodraw') : 'visible',
      activation: hl.activation, drawn: hl.drawn, shownScenes: hl.shownScenes, flips: hl.flips,
      presented: hl.presented,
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

  // a New battle's teams, written as the match starts (battle-teams.js)
  teams(opts) { return teamsArm(opts); },

  // events.js (Python: events.py): hooks on or off, and the ring drained
  eventsOn(on, cfg) { return evOn(on, cfg); },
  eventsDrain() { return evDrain(); },

  // game-text.js (Python: gametext.py): the hooks on, once per game process
  gametextOn(cfg) { return gtOn(cfg); },

  // errors-on-screen.js (docs/debug-sessions.md): a line for the game's message log, added at the next Game::loop
  dbgline(text, cfg) { return dbglineQueue(text, cfg); },
};
