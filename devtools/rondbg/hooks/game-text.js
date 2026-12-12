// ---- Game text (rpc gametextOn, job 'chat'; Python: gametext.py; docs/notices-and-chat.md)
// What the game tells the player in words, and other players' chat, one send() per line ({type: 'gametext'}).
// Hooks only read; they call String::str (stringText) and, in the setup room, NetPlayer::get_name (a const read
// into our own String, closed after). Attached once per game process (gtOn), in every Play and Sight mode: what they
// pass is on the player's screen. Lines our own jobs cause on the pump thread are not seen (hooks do not fire inside
// a hook callback); the orders report their own refusals.
// - MessageWin adds: add_message (String const& at args[0]); add_feedback, add_instructions, add_scen_message (a
//   String by value at esp+4). Each add does nothing while MessageWin::tell (+0x604) is 0, so neither does the hook;
//   a log line made by Leader::receive_chat (display_chat) is chat and is left to the chat hooks (gt.inChat).
// - IFaceMainBase::do_notice, the form with a texture (args[2] the text): every centre notice.
// - CommandPackage::process_chat: ChatCommand::bits (+0x1, -1 everyone) for the lines it delivers.
// - Leader::receive_chat: ECX the recipient leader; args[0] the text; args[1] the sender's setup row, whose leader is
//   game + row * 0x8C + 0x77 (Player::who). Once per recipient: only the call for the local player's leader
//   (Console::who, console+0x298) passes, and not a line that player sent.
// - SetupWin::add_chat: args[0] the text, args[2] the sender's NetPlayer (null: the room's own line, a notice).
// the hooks and their cfg, a chat line's bits while it is received, lines sent
const gt = {on: false, cfg: null, listeners: [], failed: {}, bits: null, inChat: 0, nameFn: null, sent: 0};

function gtSend(kind, text, extra) {
  if (!text) return;
  gt.sent++;
  send(Object.assign({type: 'gametext', kind: kind, text: text, frame: frame()}, extra || {}));
}

function gtText(p) {
  try { return stringText(p); } catch (e) { return ''; }
}

function gtTell(ctx) {
  try { return ctx.ecx.add(gt.cfg.tell).readU8() !== 0; } catch (e) { return false; }
}

function gtByValue(kind) {
  return {onEnter() {
    if (gt.inChat || !gtTell(this.context)) return;
    gtSend(kind, gtText(this.context.esp.add(4)));
  }};
}

function gtNetName(np) {
  const s = Memory.alloc(0x40);
  try {
    gt.nameFn(np, s);
    try { return stringText(s); } finally { F.dtor(s); }
  } catch (e) {
    return '';
  }
}

const gtHooks = {
  add_message: {onEnter(args) {
    if (gt.inChat || !gtTell(this.context)) return;
    gtSend('log', gtText(args[0]));
  }},
  add_feedback: gtByValue('feedback'),
  add_instructions: gtByValue('instructions'),
  add_scen_message: gtByValue('scenario'),
  do_notice: {onEnter(args) { gtSend('notice', gtText(args[2])); }},
  process_chat: {
    onEnter(args) { try { gt.bits = args[0].add(gt.cfg.bits).readS32(); } catch (e) { gt.bits = null; } },
    onLeave() { gt.bits = null; },
  },
  receive_chat: {
    onEnter(args) {
      gt.inChat++;
      this.counted = true;
      try {
        const c = gt.cfg;
        const to = Math.round(this.context.ecx.sub(va(c.leaders_va)).toInt32() / c.leader_bytes);
        const row = args[1].toInt32();
        const from = row >= 0 && row < 8 ? va(c.game + row * c.player_bytes + c.player_who).readU8() : -1;
        const me = va(c.console).readPointer().add(c.console_who).readS32();
        if (to !== me || from === me) return;         // the line as your screen gets it; not your own
        gtSend('chat', gtText(args[0]), {to: to, from: from, me: me, bits: gt.bits});
      } catch (e) { /* unreadable: no line */ }
    },
    onLeave() { if (this.counted) gt.inChat--; },
  },
  setup_add_chat: {onEnter(args) {
    const text = gtText(args[0]);
    if (args[2].isNull()) { gtSend('setup', text); return; }
    gtSend('chat', text, {room: 'setup', name: gtNetName(args[2])});
  }},
};

function gtOn(cfg) {
  if (gt.on) return gtStatus();
  gt.cfg = cfg;
  gt.nameFn = new NativeFunction(va(cfg.fns.netplayer_name), 'pointer', ['pointer', 'pointer'], 'thiscall');
  for (const name of Object.keys(gtHooks)) {
    try {
      gt.listeners.push(Interceptor.attach(va(cfg.fns[name]), gtHooks[name]));
    } catch (e) {
      gt.failed[name] = e.message;
    }
  }
  gt.on = true;
  return gtStatus();
}

function gtStatus() { return {on: gt.on, hooks: gt.listeners.length, failed: gt.failed, sent: gt.sent}; }

// job 'chat' (Play-by-Wire, in a match): LeaderOut::issue_chat on your leader, as the chat box's Enter calls it
// (ChatBox::on_modal_end: ECX = leaders + who * 0x6EEC, a String, the mode). It runs the game's own flood check,
// taunt numbers and chat commands, and issues the chat command; sent when the local package grew.
function chatRun(a) {
  const out = {frame: frame(), sent: false, refused: null};
  if (!(a.who >= 0 && a.who < 8)) throw new Error('no player to chat for: ' + a.who);
  const cm = va(a.command_manager);
  if (orderFn(va(a.check_accept), 'int', ['pointer'])(cm) === 0) { out.refused = 'not_accepted'; return out; }
  const size = va(a.package_size);
  const before = size.readS16();
  // String(wchar_t const*) only borrows the text (it stores the pointer, +0xA = 1), and a borrowed String handed to
  // issue_chat arrives in the package with its first 8 bytes and last character overwritten; the chat box hands
  // it a String that owns its text. So: borrow ours (kept alive), dup_string it into a String of the
  // game's own heap (as NetPlayer::get_name makes its result), pass that, and close both.
  const w = Memory.allocUtf16String(a.text);
  const b = Memory.alloc(0x40);
  const s = Memory.alloc(0x40);
  new NativeFunction(va(a.string_wctor), 'pointer', ['pointer', 'pointer'], 'thiscall')(b, w);
  new NativeFunction(va(a.string_default), 'pointer', ['pointer'], 'thiscall')(s);
  new NativeFunction(va(a.string_dup), 'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(b, s, 0, -1);
  try {
    new NativeFunction(va(a.issue_chat), 'void', ['pointer', 'pointer', 'int'], 'thiscall')(
      va(a.leaders_va + a.who * a.leader_bytes), s, a.mode);
  } finally {
    F.dtor(s);
    F.dtor(b);
  }
  out.grew = size.readS16() - before;
  out.sent = out.grew > 0;
  if (!out.sent) out.refused = 'not_sent';
  return out;
}
// ---- end of Game text
