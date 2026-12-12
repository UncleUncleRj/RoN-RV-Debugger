// ---- You play (Python: youplay.py, game.py on_you; docs/you-play.md) ----------------------------------------
// The person plays the game in its own window; these hooks only read and send {type: 'you', kind, frame, ...}
// messages for the Recorder. The one write: the profile's "Record games" bit (PlayerProfile::prefs, cfg.prefs, bit
// cfg.recordBit), set in memory only at Game::run's test of it (cfg.recordTest, before the recording check;
// LoadGame::load_game's own test runs inside the same window) and put back at the first Game::loop after it, so the
// profile file never sees it. Nothing is forced while a multiplayer match runs (the multiplayer debug mode: reads
// only, every player's commands logged).
// rpc install puts it on (cfg.you: youInstall); Game::loop, install's 100 ms timer and the scene render call
// youLoop, youPoll and youDraw; the job you_record_close finishes the recording.
// the hooks' cfg, the forced bit, and the last value sent of each state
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
  // a game window open in a match (the in-game menu, a dialog): the match may wait without the pause bit (5 s
  // without a sim frame while drawing goes on, which would be logged as a freeze); at the menus every screen is
  // one, so only in a match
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
    // on-leave trampoline, and at +0x1AA [esp] is the saved EDI, Game::run_solo's Game *: with that form a
    // Conquer the World campaign's second battle runs Game::run on Frida's own memory and crashes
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
