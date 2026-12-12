// ---- Diplomacy (Play-by-Wire; job 'diplo'; Python: diplomacy.py, diplomacyops.py op_diplomacy and
// orderops.py op_order signal / rename; docs/research/wire-diplomacy.md)
// Battle diplomacy and the leader commands as player commands, one job per deal: the calls go into the local package in
// one pass, so they run in one turn and in order (a proposal's terms, then its accept). The calls:
// - 'leader': CommandManager::issue_treaty 0x00942100 / declare / clear_all / accept / reject / tribute /
//   demand_tribute / propose_attack (thiscall, ECX ignored: each loads command_manager itself; the first stack argument
//   is your leader record, leaders + who * 0x6EEC, whose LeaderData::who (+8) is the sender). Each raises
//   Error::report (a dialog) when the sender or whom is not a valid leader (leader_flags & 1, 0x0094213D), so both
//   are tested here first and a failed test sends nothing.
// - 'leaderout': LeaderOut::issue_ping(x, y) 0x006D3240 (ECX your leader record): Console::chat_flood_protection (it
//   counts only online, game+0x820 & 4), then CommandManager::issue_ping 0x00942AD0.
// - 'rename': CommandManager::issue_rename_city(who, ox, String const &) 0x009411D0 (no leader record); it copies at
//   most 20 characters of the String into the command at once. The String is one the game owns, made as the chat job
//   makes it.
// None adds a group or opens a window. Before the calls: check_accept_issue, the checks Python cannot read (teams:
// Game::teams_locked on the game and LeaderData::is_neutral on either leader, as IFaceDiplo::update_visibility enables
// the stance button; LeaderData::afford_dow(whom, cancel, &short); Game::war_allowed), and the room for every call.
// A call is accepted when the package grew by its command (len, online + 0..2 padding); the first that did not stops
// the rest ('flood' for a signal that grew nothing). Nothing is written into the game but by the issue functions.
function diploCheck(a, c, leader, game) {
  const f1 = (fn, ptr0) => orderFn(va(fn), 'int', ['pointer'])(ptr0);
  if (c.check === 'teams') {
    if (f1(a.fn.teams_locked, game) === 0) return null;
    if (f1(a.fn.is_neutral, leader) !== 0) return null;
    if (f1(a.fn.is_neutral, va(a.leaders_va + c.whom * a.leader_bytes)) !== 0) return null;
    return c.ally_ok && a.allied ? null : 'teams_locked';
  }
  if (c.check === 'afford') {
    const out = Memory.alloc(4);
    out.writeS32(-1);
    const ok = orderFn(va(a.fn.afford_dow), 'int', ['pointer', 'int', 'int', 'pointer'])(leader, c.whom, c.cancel, out);
    return ok !== 0 ? null : 'afford';
  }
  if (c.check === 'war_allowed') return f1(a.fn.war_allowed, game) !== 0 ? null : 'no_war';
  return 'unchecked';
}

function diploString(a, text) {
  // an owned String, as chatRun makes one: borrow ours, dup_string into the game's heap; both closed after the call
  const w = Memory.allocUtf16String(text);
  const b = Memory.alloc(0x40);
  const s = Memory.alloc(0x40);
  new NativeFunction(va(a.string_wctor), 'pointer', ['pointer', 'pointer'], 'thiscall')(b, w);
  new NativeFunction(va(a.string_default), 'pointer', ['pointer'], 'thiscall')(s);
  new NativeFunction(va(a.string_dup), 'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(b, s, 0, -1);
  return [s, b, w];
}

function diploRun(a) {
  const out = {ok: false, frame: frame(), refused: null, grew: [], done: 0};
  if (!(a.who >= 0 && a.who < 8)) throw new Error('no player for diplomacy: ' + a.who);
  const cm = va(a.command_manager);
  if (orderFn(va(a.check_accept), 'int', ['pointer'])(cm) === 0) { out.refused = 'not_accepted'; return out; }
  const leader = va(a.leaders_va + a.who * a.leader_bytes);
  const valid = (w) => w >= 0 && w < 8 && (va(a.leaders_va + w * a.leader_bytes).readU8() & 1) !== 0;
  if (!valid(a.who)) { out.refused = 'no_leader'; return out; }
  for (const c of a.calls) {
    if (c.kind === 'leader' && !valid(c.args[0])) { out.refused = 'no_leader'; out.failed = c.name; return out; }
  }
  const game = va(a.gamec_ref).readPointer();
  for (const c of a.checks || []) {
    const r = diploCheck(a, c, leader, game);
    if (r) {
      out.refused = r;
      if (r === 'afford') Object.assign(out, orderCostStock(a, a.dow_types[c.cancel ? 1 : 0] + c.whom));
      return out;
    }
  }
  const sizeAt = va(a.size_va);
  let need = 0;
  for (const c of a.calls) need += c.len + 2;
  if (sizeAt.readS16() + need > a.package_max) { out.refused = 'package_full'; return out; }
  const pad = a.mp ? 2 : 0;
  for (const c of a.calls) {
    const s0 = sizeAt.readS16();
    if (c.kind === 'leader') {
      const types = ['pointer', 'pointer'].concat(c.args.map(() => 'int'));
      orderFn(va(c.fn), 'void', types).apply(null, [cm, leader].concat(c.args));
    } else if (c.kind === 'leaderout') {
      orderFn(va(c.fn), 'void', ['pointer', 'int', 'int'])(leader, c.args[0], c.args[1]);
    } else if (c.kind === 'rename') {
      const [s, b] = diploString(a, c.text);
      try {
        orderFn(va(c.fn), 'void', ['pointer', 'int', 'int', 'pointer'])(cm, c.args[0], c.args[1], s);
      } finally {
        F.dtor(s);
        F.dtor(b);
      }
    } else {
      throw new Error('unknown diplomacy call kind ' + c.kind);
    }
    const g = sizeAt.readS16() - s0;
    out.grew.push(g);
    if (!(g >= c.len && g <= c.len + pad)) {
      out.refused = g === 0 ? (c.kind === 'leaderout' ? 'flood' : 'not_sent') : 'size_mismatch';
      out.failed = c.name;
      return out;
    }
    out.done++;
  }
  out.ok = true;
  return out;
}
// ---- end of Diplomacy
