// ---- Orders (Play-by-Wire; jobs 'order', 'costs', 'income', 'working'; Python: orders.py, docs/research/orders.md)
// One order = one player command, made as a click makes it but without the selection: a Group of our own (0x9D4
// bytes, zeroed: +0x00 Group::vftable, +0x04 / +0x08 -1, +0x0C count, +0x4A the leader index, +0x8CC the ids as
// shorts; the only fields CommandPackage::add_group reads are +0x0C, +0x4A and +0x8CC), then the verb's
// CommandManager::issue_* (thiscall; it loads command_manager and the package itself, asks check_accept_issue, and
// calls add_group + add_command). Unqueue takes the building's object pointer instead of a group.
// Before the call, as the interface does: check_accept_issue; the ids filtered as add_group would (alive, this
// leader's, units below ObjectsData::unit_mark[who], since add_group reports any other id in an error dialog; a
// soldier replaced by its squad captain through the named get_captain, as add_group skips non-captains); the checks
// of GroupOut::issue_queue_up and issue_gather (can_pay_cost, type_avail, researching, can_queue, gather_max; for a
// tech also has_tech, which BuildData::can_make asks and the others do not), each
// called only when its function is the named one. Then the room: the order's budget must fit what is left of the
// package's 0x200 bytes this pass (else 'package_full': Python retries next pass).
// Accepted when the package grew by the command (CommandPackage::size, a short): the issue_* functions return
// nothing. Nothing here writes into the game but the issue function; the group buffer is our own.
// The unit and building commands (docs/research/wire-units.md) add: no-group commands on a unit of yours (its
// unqueue, come out); the click's own check before the command (validate_va: validate_spell / validate_disband on
// the group, Console::verify_trade on the console); target checks (is_peace, is_map_unit, the garrison limit,
// can_carry); and, for a unit group, the UNIT_AI_CONTROL clear a click sends first (orderAiClear).
const orderFns = {};                  // NativeFunctions made by orderFn, one per address, return and argument count
let orderGroup = null;                // our own Group buffer (a.group_bytes), made once and kept
function orderFn(addr, ret, args) {
  const k = addr.toString() + '/' + ret + '/' + args.length;
  if (!orderFns[k]) orderFns[k] = new NativeFunction(addr, ret, args, 'thiscall');
  return orderFns[k];
}

function orderNamed(fn, list) {
  const v = toVa(fn);
  return v !== null && (list || []).indexOf(v) >= 0;
}

function orderObject(a, who, id) {
  if (!(id >= 0)) return null;
  const arr = va(a.objects_va + who * 0x1C).readPointer();
  if (arr.isNull()) return null;
  const p = arr.add(4 * id).readPointer();
  if (p.isNull() || !(p.add(8).readU8() & 1) || p.add(9).readU8() !== who) return null;
  return p;
}

function orderIds(a) {
  const who = a.who;
  const mark = va(a.unit_mark_va + 4 * who).readS32();
  const ids = [];
  const ptrs = [];
  const dropped = [];
  for (const id of a.ids) {
    const unit = id < a.building_first;
    if (unit !== (a.kind === 'unit')) { dropped.push([id, a.kind === 'unit' ? 'a building' : 'a unit']); continue; }
    if (unit && id >= mark) { dropped.push([id, 'no such unit']); continue; }
    let p = orderObject(a, who, id);
    if (p === null) { dropped.push([id, 'gone']); continue; }
    let c = id;
    if (unit && p.add(0x8E).readS16() >= 0) {             // UnitData::is_captain: bit 15 of o_up
      const fn = p.readPointer().add(0xE4).readPointer();
      c = orderNamed(fn, a.captain_fns) ? orderFn(fn, 'int', ['pointer'])(p) : -1;
      p = c >= 0 && c < mark ? orderObject(a, who, c) : null;
      if (p === null || p.add(0x8E).readS16() >= 0) { dropped.push([id, 'no squad captain']); continue; }
    }
    if (ids.indexOf(c) < 0) { ids.push(c); ptrs.push(p); }
  }
  return {ids: ids, ptrs: ptrs, dropped: dropped};
}

function orderBuildData(a, p) {
  // a building's BuildData: its vtable +0x3C, which for buildings returns this; only that function is accepted
  return orderNamed(p.readPointer().add(0x3C).readPointer(), a.self_fns) ? p : null;
}

// Why each building of a refused train or research cannot queue the type, for the refusal line (in ptrs' order):
// whether it is finished, read as its vtable +0x4C reads it when that slot is WallData::is_active (flags +8 & 4;
// BuildData::can_make says no for a building that is not active, a construction site, before anything else), and
// can_queue's own reason (BuildData::queue_fail: 1 cannot make it here, 2 queue full or too many gatherers, 5 cannot
// pay). Only reads and the queue checks, which change nothing but queue_fail, a static no function reads.
function orderQueueWhy(a, t, ptrs) {
  const f = orderFn(va(a.fn.can_queue), 'int', ['pointer', 'int']);
  return ptrs.map((p) => {
    const b = orderBuildData(a, p);
    if (b === null) return {building: false};
    const isActive = p.readPointer().add(0x4C).readPointer();
    const active = orderNamed(isActive, a.active_fns || []) ? (p.add(8).readU8() & 4) !== 0 : null;
    const ok = f(b, t) !== 0;
    return {building: true, active: active, fail: ok ? 0 : a.queue_fail_va ? va(a.queue_fail_va).readS32() : null};
  });
}

function orderCheck(a, c, ptrs) {
  const leader = va(a.leaders_va + a.who * a.leader_bytes);
  if (c.check === 'pay') {
    const t = va(a.types_ref).readPointer().add(4 * c.type).readPointer();
    if (t.isNull()) return 'no_type';
    const fn = t.readPointer().add(0x84).readPointer();
    if (!orderNamed(fn, a.pay_fns)) return 'unchecked';
    return orderFn(fn, 'int', ['pointer', 'int', 'int', 'int', 'int'])(t, a.who, -1, -1, 1) !== 0 ? null : 'pay';
  }
  if (c.check === 'avail') {
    return orderFn(va(a.fn.type_avail), 'int', ['pointer', 'int', 'int'])(leader, c.type, 1) === 4 ? null : 'avail';
  }
  if (c.check === 'city') {
    // Options::picked_spot: a city type (BuildTypeData::is_city, vtable +0x64) other than the Forbidden City is
    // refused at the city limit (LeaderData::at_city_limit); a type whose slot holds another function: no check
    const t = va(a.types_ref).readPointer().add(4 * c.type).readPointer();
    if (t.isNull()) return 'no_type';
    const fn = t.readPointer().add(0x64).readPointer();
    if (!orderNamed(fn, a.city_fns) || c.type === a.city_exempt) return null;
    if (orderFn(fn, 'int', ['pointer'])(t) === 0) return null;
    return orderFn(va(a.fn.at_city_limit), 'int', ['pointer'])(leader) !== 0 ? 'city_limit' : null;
  }
  if (c.check === 'researched') {
    return orderFn(va(a.fn.has_tech), 'int', ['pointer', 'int'])(leader, c.type) !== 0 ? 'researched' : null;
  }
  if (c.check === 'researching') {
    const r = orderFn(va(a.fn.researching), 'int', ['pointer', 'int', 'int', 'int', 'int'])(leader, c.type, -1, 0, 0);
    return r !== 0 ? 'researching' : null;
  }
  if (c.check === 'can_queue') {
    const f = orderFn(va(a.fn.can_queue), 'int', ['pointer', 'int']);
    let n = 0;
    for (const p of ptrs) {
      const b = orderBuildData(a, p);
      if (b !== null && f(b, c.type) !== 0) n++;
    }
    return n ? null : 'can_queue';
  }
  if (c.check === 'full') {
    const p = orderObject(a, a.who, c.target);
    const b = p === null ? null : orderBuildData(a, p);
    if (b === null) return 'no_valid';
    const n = orderFn(va(a.fn.num_gatherers), 'int', ['pointer', 'int', 'int'])(b, 0, 0);
    return n >= b.add(0x80).readS8() ? 'full' : null;          // BuildData::gather_max
  }
  if (c.check === 'unfinished') {
    // an undone build's cancel: a disband razes a finished building. WallData::is_active: flags +8 bit 4
    const p = orderObject(a, a.who, c.id);
    if (p === null) return 'target_gone';
    const isActive = p.readPointer().add(0x4C).readPointer();
    return orderNamed(isActive, a.active_fns || []) && (p.add(8).readU8() & 4) === 0 ? null : 'finished';
  }
  // the target checks the click makes (docs/research/wire-units.md, selection trap 2)
  if (c.check === 'peace') {
    // attack ground: Options::picked_spot 0x22 and GroupOut::issue_attack_ground refuse the ground of a player you
    // are at peace with: LeaderData::is_peace(other) on your leader (0x00723391)
    return orderFn(va(a.fn.is_peace), 'int', ['pointer', 'int'])(leader, c.other) !== 0 ? 'peace' : null;
  }
  if (c.check === 'map_unit') {
    // follow: picked_spot 7 follows only what ObjectData::is_map_unit says (ECX = the target)
    const p = orderObject(a, c.who, c.id);
    if (p === null) return 'target_gone';
    return orderFn(va(a.fn.is_map_unit), 'int', ['pointer'])(p) !== 0 ? null : 'not_map_unit';
  }
  if (c.check === 'garrison') {
    // flee to: picked_spot 0xC wants a building with a garrison limit: vtable +0x178 (WallData::get_garrison_limit,
    // only the named one) on its BuildData (vtable +0x3C)
    const p = orderObject(a, a.who, c.id);
    const b = p === null ? null : orderBuildData(a, p);
    if (b === null) return 'target_gone';
    const fn = b.readPointer().add(0x178).readPointer();
    if (!orderNamed(fn, a.garrison_fns)) return 'unchecked';
    return orderFn(fn, 'int', ['pointer'])(b) !== 0 ? null : 'no_garrison';
  }
  if (c.check === 'carry_air') {
    // transfer: picked_spot 0x23: the target alive and ObjectData::can_carry(DomainIndex 2, air)
    const p = orderObject(a, c.who, c.id);
    if (p === null) return 'target_gone';
    return orderFn(va(a.fn.can_carry), 'int', ['pointer', 'int'])(p, 2) !== 0 ? null : 'no_carry';
  }
  return 'unchecked';
}

// A 'pay' refusal's numbers, read as can_pay_cost(who, -1, -1, 1) reads them: the cost per resource from
// TypeData::get_cost(r, who, -1, -1, 0, 1, -1) (vtable +0x78, only the named one) and the stock, the leader's
// +0x6EB8 words xor 0x8221. Costs rise with how many you own, so the refusal shows them instead of a guess.
function orderCostStock(a, type) {
  const out = {cost: null, stock: null};
  try {
    const t = va(a.types_ref).readPointer().add(4 * type).readPointer();
    if (!t.isNull()) {
      const costFn = t.readPointer().add(0x78).readPointer();
      if (orderNamed(costFn, a.cost_fns)) {
        const f = orderFn(costFn, 'int', ['pointer', 'int', 'int', 'int', 'int', 'int', 'int', 'int']);
        out.cost = [0, 1, 2, 3, 4, 5].map((r) => f(t, r, a.who, -1, -1, 0, 1, -1));
      }
    }
    const s = va(a.leaders_va + a.who * a.leader_bytes).add(a.stock_off).readPointer();
    if (!s.isNull()) out.stock = [0, 1, 2, 3, 4, 5].map((r) => s.add(4 * r).readS32() ^ a.stock_key);
  } catch (e) {
    out.cost_error = String(e);
  }
  return out;
}

// Your price now for each type (info, infoops.py _prices): TypeData::get_cost as orderCostStock asks it, the same
// number the game charges and its tooltip shows (it rises with how many you own and, for a technology, with the age),
// and your stock once. A type with no named cost function gets null.
function costsQuery(a) {
  const out = {costs: {}, stock: null};
  for (const type of a.types) {
    const r = orderCostStock(a, type);
    out.costs[type] = r.cost;
    if (out.stock === null && r.stock) out.stock = r.stock;
    if (r.cost_error) out.error = r.cost_error;
  }
  return out;
}

// What the package's growth says: the group is 3 + 2n bytes, or 3 when it repeats the last group sent
// (CommandPackage::add_group), then the command's len; online each add is followed by 0..2 padding bytes (solo none).
// 'accepted' when it grew by group + command; 'dropped' when by a group alone (add_command refused: the package was
// full); 'not_accepted' when not at all; 'size_mismatch' otherwise (an unknown layout: reported, not called sent).
function orderSizeVerdict(a, n, grew) {
  const pad = a.mp ? 2 : 0;
  const near = (want, adds) => grew >= want && grew <= want + pad * adds;
  if (!a.group) {
    if (near(a.len, 1)) return 'accepted';
    return grew === 0 ? 'not_accepted' : 'size_mismatch';
  }
  if (near(3 + 2 * n + a.len, 2) || near(3 + a.len, 2)) return 'accepted';
  if (grew === 0) return 'not_accepted';
  if (near(3 + 2 * n, 1) || near(3, 1)) return 'dropped';
  return 'size_mismatch';
}

// Selection trap 1 (docs/research/wire-units.md): every Options::exec press and right-click on a unit selection first
// sends issue_unitmask(UNIT_AI_CONTROL 0x40000, 1) when GameInfo::flags (gamec +0x20) & 0x10 and the owner's
// leader_flags (leadersc + who * 0x6EEC, +0) & 8 (Options::exec 0x00718919..0x0071895C); Group::action_unitmask only
// ever clears that bit. -> the clear's description when this unit group needs it, else null.
function orderAiClear(a) {
  const c = a.ai_clear;
  if (!c || !a.group || a.kind !== 'unit') return null;
  const game = va(c.gamec_ref).readPointer();
  if (game.isNull() || !(game.add(c.flags_off).readU8() & c.flags_bit)) return null;
  const leaders = va(c.leadersc_ref).readPointer();
  if (leaders.isNull() || !(leaders.add(a.who * a.leader_bytes).readU8() & c.leader_bit)) return null;
  return c;
}

function orderRun(a) {
  const out = {ok: false, frame: frame(), accepted: false, refused: null, sent: [], dropped: []};
  if (!(a.who >= 0 && a.who < 8)) throw new Error('no player to order for: ' + a.who);
  const cm = va(a.command_manager);
  if (orderFn(va(a.check_accept), 'int', ['pointer'])(cm) === 0) { out.refused = 'not_accepted'; return out; }
  let first;
  let ptrs = [];
  if (a.group) {
    const g = orderIds(a);
    out.dropped = g.dropped;
    if (!g.ids.length) { out.refused = 'no_valid'; return out; }
    out.sent = g.ids;
    ptrs = g.ptrs;
  } else if (a.kind === 'leader') {
    first = va(a.leaders_va + a.who * a.leader_bytes);   // a Market trade: the command takes your LeaderData
  } else {
    // no group: the command takes the object (a building's unqueue; a unit's unqueue or come out, whose receivers
    // check only alive + uid, never the sender: so only your own live object of the job's kind is sent)
    first = orderObject(a, a.who, a.object);
    const isUnit = a.object < a.building_first;
    if (first === null || isUnit !== (a.kind === 'unit') ||
        (isUnit && a.object >= va(a.unit_mark_va + 4 * a.who).readS32())) { out.refused = 'no_valid'; return out; }
    out.sent = [a.object];
    ptrs = [first];
  }
  for (const c of a.checks || []) {
    const r = orderCheck(a, c, ptrs);
    if (r) {
      out.refused = r;
      if (r === 'pay') Object.assign(out, orderCostStock(a, c.type));
      const q = (a.checks || []).find((k) => k.check === 'can_queue');
      if ((r === 'pay' || r === 'can_queue') && q && ptrs.length) {
        try { out.buildings = orderQueueWhy(a, q.type, ptrs); } catch (e) { out.buildings_error = String(e.message); }
      }
      return out;
    }
  }
  const sizeAt = va(a.size_va);
  let size0 = sizeAt.readS16();
  const aiClear = orderAiClear(a);
  let budget = a.group ? 3 + 2 * out.sent.length + 2 + a.len + 2 : a.len + 2;
  if (aiClear) budget += aiClear.len + 2 + 3 + 2;   // the clear takes the whole group, the command then repeats it
  if (size0 + budget > a.package_max) { out.refused = 'package_full'; return out; }
  if (a.group) {
    if (orderGroup === null) { orderGroup = Memory.alloc(a.group_bytes); keep.push(orderGroup); }
    const g = orderGroup;
    for (let i = 0; i < a.group_bytes; i += 4) g.add(i).writeS32(0);
    g.writePointer(va(a.group_vtable));
    g.add(0x4).writeS32(-1);
    g.add(0x8).writeS32(-1);
    g.add(0xC).writeS32(out.sent.length);
    g.add(0x4A).writeU8(a.who);
    out.sent.forEach((id, i) => g.add(0x8CC + 2 * i).writeS16(id));
    first = g;
  }
  if (a.validate_va) {
    // the click's own check first, 0 = valid: a cast's GroupOut::validate_spell on our group (Options::target_spell)
    // with the command's args; a disband's GroupOut::validate_disband on the group, no args (Options::do_disband);
    // a trade route's Console::verify_trade(ox1, who1, ox2, who2) on the console (Console::execute_at_cursor)
    const vargs = a.validate_args || a.args;
    const self = a.validate_this === 'console' ? va(a.console_ref).readPointer() : first;
    const vtypes = ['pointer'].concat(vargs.map(() => 'int'));
    if (orderFn(va(a.validate_va), 'int', vtypes).apply(null, [self].concat(vargs)) !== 0) {
      out.refused = a.validate_refusal || 'spell_invalid';
      return out;
    }
  }
  if (aiClear) {
    // selection trap 1: what Options::exec and Console::execute_at_cursor send before a unit selection's command
    orderFn(va(aiClear.fn), 'void', ['pointer', 'pointer', 'int', 'int'])(cm, first, aiClear.mask, 1);
    const s = sizeAt.readS16();
    out.ai_clear = s - size0;
    size0 = s;
  }
  const types = ['pointer', 'pointer'].concat(a.args.map(() => 'int'));
  orderFn(va(a.fn_va), 'void', types).apply(null, [cm, first].concat(a.args));
  const size1 = sizeAt.readS16();
  out.size0 = size0;
  out.size1 = size1;
  out.grew = size1 - size0;
  out.accepted = orderSizeVerdict(a, out.sent.length, out.grew) === 'accepted';
  if (!out.accepted) out.refused = orderSizeVerdict(a, out.sent.length, out.grew);
  out.ok = out.accepted;
  return out;
}
// The income job (Python: PlayerOps._income_terms): each live leader's LeaderData::get_gather_handicap (fastcall on the
// leader, a read) and Game::is_turbo_resources (fastcall on the game): the terms of the resource tooltip's period.
function incomeQuery(a) {
  const hcap = orderFn(va(a.fn.handicap), 'int', ['pointer']);
  const out = {handicap: {}, turbo: orderFn(va(a.fn.turbo), 'int', ['pointer'])(va(a.gamec_ref).readPointer()) !== 0};
  for (let who = 0; who < 8; who++) {
    const lead = va(a.leaders_va + who * a.leader_bytes);
    if (lead.readU8() & 1) out.handicap[String(who)] = hcap(lead);
  }
  return out;
}

// The working job (Python: units' working counts): for each building of yours that takes gatherers
// (BuildData::gather_max +0x80 above 0), BuildData::num_gatherers(0, 0) (the named function, as order gather's 'full'
// check asks it) and the room: {id: [n, max]}.
function workingQuery(a) {
  const f = orderFn(va(a.fn.num_gatherers), 'int', ['pointer', 'int', 'int']);
  const out = {};
  for (const id of a.ids) {
    const p = orderObject(a, a.who, id);
    const b = p === null ? null : orderBuildData(a, p);
    if (b === null) continue;
    const room = b.add(0x80).readS8();
    if (room > 0) out[String(id)] = [f(b, 0, 0), room];
  }
  return {working: out};
}
