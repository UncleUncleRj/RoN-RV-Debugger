// ---- The quit guard (Python: common.AGENT_SYMBOLS cancel_ticket; docs/debug-sessions.md "The quit crash") -------
// On the way out Main::main cancels the Steam sign-in ticket: SteamAuthentication::CancelSteamAuthTicket asks
// SteamInternal_ContextInit for Steam's context and calls Steam's user interface at its +4. When SteamAPI_Init
// failed (Steam not signed in, or kept out) that interface is null, and the stock game dies reading address 0 on
// every quit, automation's quit after a match included. The replacement asks for the same context and runs the
// original only when the interface is there; else nothing needs cancelling. rpc install puts it on
// (quitGuard(v.cancel_ticket)); rpc status reports qg.
const qg = {on: false, skipped: 0};
// push <context static>; mov esi, ecx; call [<SteamInternal_ContextInit import>]; add esp, 4; mov ecx, [eax+4]
const QUIT_GUARD_BYTES = [0x56, 0x68, -1, -1, -1, -1, 0x8B, 0xF1, 0xFF, 0x15, -1, -1, -1, -1, 0x83, 0xC4, 0x04,
                          0x8B, 0x48, 0x04];

function quitGuard(addr) {
  if (qg.on || !addr) return qg.on;
  const a = va(addr);
  const b = new Uint8Array(a.readByteArray(QUIT_GUARD_BYTES.length));
  for (let i = 0; i < QUIT_GUARD_BYTES.length; i++) {
    if (QUIT_GUARD_BYTES[i] >= 0 && b[i] !== QUIT_GUARD_BYTES[i]) return false;     // another build: left alone
  }
  const context = a.add(2).readPointer();       // the push's operand, relocated with the exe
  const slot = a.add(10).readPointer();         // the import slot, read at the call (bound by then)
  const orig = new NativeFunction(a, 'void', ['pointer'], 'thiscall');
  let init = null;
  const cb = new NativeCallback(function (self) {
    try {
      if (init === null) init = new NativeFunction(slot.readPointer(), 'pointer', ['pointer'], 'mscdecl');
      const c = init(context);
      if (c.isNull() || c.add(4).readPointer().isNull()) {
        qg.skipped++;
        send({type: 'log', src: 'H', frame: frame(),
              text: 'quit guard: Steam did not start, so the sign-in ticket cancel was skipped (the stock game would crash here)'});
        return;
      }
    } catch (e) {
      return;                                   // no context to ask: the original would fault the same way
    }
    orig(self);
  }, 'void', ['pointer'], 'thiscall');
  Interceptor.replace(a, cb);
  keep.push(cb);
  qg.on = true;
  return true;
}
// ---- end of The quit guard
