// -- jobs on the main thread ---------------------------------------------------------------
// Python's jobs (rpc job; gamecalls.py Game.job) wait in st.queue and run on the game thread from the pump
// (System::modal_idle and Game::loop, hooked by rpc install), for up to st.budgetMs per pass; runJob hands
// most kinds to the part that does the work. 'wait' jobs sit in st.waits and are checked by the pump and by
// install's 100 ms timer; 'defer' and 'defer_state' are answered by rpc job itself (deferred-calls.js).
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
      finish(j, tileQuery(a));                      // tiles.js
    } else if (j.kind === 'sites') {
      finish(j, sitesQuery(a));                     // tiles.js: blocked_site over many tiles
    } else if (j.kind === 'sees') {
      const t0 = Date.now();                        // sight.js
      const r = seesQuery(a);
      r.ms = Date.now() - t0;                       // its own time on the game thread (the board's online budget)
      finish(j, r);
    } else if (j.kind === 'order') {
      finish(j, orderRun(a));                       // orders.js
    } else if (j.kind === 'diplo') {
      finish(j, diploRun(a));                       // diplomacy.js
    } else if (j.kind === 'chat') {
      finish(j, chatRun(a));                        // game-text.js
    } else if (j.kind === 'income') {
      finish(j, incomeQuery(a));                    // orders.js: the income period's terms
    } else if (j.kind === 'working') {
      finish(j, workingQuery(a));                   // orders.js: gatherers per gathering building
    } else if (j.kind === 'costs') {
      finish(j, costsQuery(a));                     // orders.js: your price now for types, and your stock
    } else if (j.kind === 'options') {
      finish(j, optionsQuery(a));                   // buttons.js: an object's buttons, as the panel's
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
  evPoll();                                          // events.js: spotted, idle citizens, resources
  deferArm();                                        // deferred-calls.js: a timer the game's loop runs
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
