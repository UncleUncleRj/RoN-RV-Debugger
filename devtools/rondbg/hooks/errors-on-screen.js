// ---- Errors on screen (Python: recorderops._post_line, gamelines.LineGate; docs/debug-sessions.md "Errors on screen")
// rpc dbgline(text) queues a line; the game thread adds it at the next Game::loop onEnter (never inside the error's
// own call): MessageWin::add_simple_message(String const &, int duration, int ping), thiscall on the message window
// object (cfg.msgwin), as LeaderOut::display_chat adds a chat line (duration -3: twice the profile's message length;
// ping 0). The text goes in as a String the game owns: a borrowed one (String(wchar_t const *) stores our pointer,
// +0xA = 1) would be kept as that pointer by the entry's String::operator=, and ours is freed at once; an owned one
// (dup_string, as the chat job makes it) is shared by its count, so both of ours are closed after the call. Dropped
// when the window's tell flag (+0x604) is clear (every add tests it), when it waited over DL_MAX_AGE_MS, or past
// DL_MAX_QUEUE. The line is drawn on this machine only: nothing in it is sent or checksummed.
const DL_MAX_QUEUE = 10;
const DL_MAX_AGE_MS = 10000;
const DL_PER_LOOP = 2;
const dl = {q: [], cfg: null, posted: 0, dropped: 0, error: null};   // the queue, its cfg, counts, last error

function dbglineQueue(text, cfg) {
  if (cfg) dl.cfg = cfg;
  dl.q.push({text: String(text || ''), t: Date.now()});
  while (dl.q.length > DL_MAX_QUEUE) { dl.q.shift(); dl.dropped++; }
  return {queued: dl.q.length, posted: dl.posted, dropped: dl.dropped, error: dl.error};
}

function dbglineDrain() {
  const c = dl.cfg;
  if (!c) { dl.dropped += dl.q.length; dl.q = []; return; }
  const win = va(c.msgwin);
  for (let i = 0; i < DL_PER_LOOP && dl.q.length; i++) {
    const it = dl.q.shift();
    if (!it.text || Date.now() - it.t > DL_MAX_AGE_MS) { dl.dropped++; continue; }
    try {
      if (win.add(c.tell).readU8() === 0) { dl.dropped++; continue; }
      const w = Memory.allocUtf16String(it.text);
      const b = Memory.alloc(0x40);
      const s = Memory.alloc(0x40);
      new NativeFunction(va(c.string_wctor), 'pointer', ['pointer', 'pointer'], 'thiscall')(b, w);
      new NativeFunction(va(c.string_default), 'pointer', ['pointer'], 'thiscall')(s);
      const dtor = new NativeFunction(va(c.string_dtor), 'void', ['pointer'], 'thiscall');
      try {
        new NativeFunction(va(c.string_dup), 'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(b, s, 0, -1);
        new NativeFunction(va(c.fn), 'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(win, s, c.duration, c.ping);
        dl.posted++;
      } finally {
        dtor(s);
        dtor(b);
      }
    } catch (e) {
      dl.dropped++;
      dl.error = '' + e.message;
    }
  }
}
// ---- end of Errors on screen
