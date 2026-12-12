// ---- Buttons (job 'options'; Python: buttons.py, ButtonOps.op_options and op_can in buttonops.py; docs/research/buttons.md)
// An object's buttons as the panel shows them, with each queue type's checks; it uses orders.js's helpers. The
// node tests take the Orders block from orders.js's first line to this part's last line ("end of Orders").

// A queue type's checks on one building, as the order job makes them and as `can` reported them (Python:
// orders.queue_why): type_avail(t, 1) (4 = available), has_tech(t) and researching(t, -1, 0, 0) for techs,
// can_pay_cost(who, -1, -1, 1), can_queue(t) with queue_fail (1 cannot make here, 2 queue full, 5 cannot pay), and
// the cost TypeData::get_cost(r, who, -1, -1, 0, 1, -1) (vtable +0x78) per resource. Each engine function only when
// its slot holds the named one.
function queueCheck(a, leader, b, t) {
  const tp = va(a.types_ref).readPointer().add(4 * t).readPointer();
  if (tp.isNull()) return null;
  const it = {avail: orderFn(va(a.fn.type_avail), 'int', ['pointer', 'int', 'int'])(leader, t, 1), researched: null,
    researching: null,
    pay: null, cost: null, can_queue: false, queue_fail: 0};
  if (t >= a.tech_first) {
    if (a.fn.has_tech) it.researched = orderFn(va(a.fn.has_tech), 'int', ['pointer', 'int'])(leader, t) !== 0;
    it.researching = orderFn(va(a.fn.researching), 'int', ['pointer', 'int', 'int', 'int', 'int'])(leader, t, -1, 0, 0) !== 0;
  }
  const vt = tp.readPointer();
  const payFn = vt.add(0x84).readPointer();
  if (orderNamed(payFn, a.pay_fns)) {
    it.pay = orderFn(payFn, 'int', ['pointer', 'int', 'int', 'int', 'int'])(tp, a.who, -1, -1, 1) !== 0;
  }
  const costFn = vt.add(0x78).readPointer();
  if (orderNamed(costFn, a.cost_fns)) {
    const f = orderFn(costFn, 'int', ['pointer', 'int', 'int', 'int', 'int', 'int', 'int', 'int']);
    it.cost = [0, 1, 2, 3, 4, 5].map((r) => f(tp, r, a.who, -1, -1, 0, 1, -1));
  }
  if (b !== null) {
    it.can_queue = orderFn(va(a.fn.can_queue), 'int', ['pointer', 'int'])(b, t) !== 0;
    it.queue_fail = va(a.queue_fail_va).readS32();
    const isActive = b.readPointer().add(0x4C).readPointer();     // finished, as orderQueueWhy reads it
    it.active = orderNamed(isActive, a.active_fns || []) ? (b.add(8).readU8() & 4) !== 0 : null;
  }
  return it;
}

function bytesSame(x, y) {
  const p = new Uint8Array(x);
  const q = new Uint8Array(y);
  if (p.length !== q.length) return false;
  for (let i = 0; i < p.length; i++) if (p[i] !== q[i]) return false;
  return true;
}

// One group's buttons: the group goes into the local selection slot (num +0xC, buildings +0x49, who +0x4A, list
// +0x8CC), the panel is set to the page asked (Options mode +0x74, mode_data +0x78, selecting_spot +0x24 = 0, num
// +0x20 = 0, rebuild +0x90 = 1) and SelectGroup::make_options fills the list (docs/research/buttons.md). Read while
// the group is still in the slot: an ability's casters (GroupData::get_spellcaster / get_valid_spellcaster on the
// slot, only for a type inside the craft range with a SpellType: the Carrier's code-4 entry is not a craft and would
// crash get_spellcaster), a Market button's price (calc_market_prices(good, &buy, &sell)), a queue type's checks.
function optionsGroup(a, grp, sel, opts, make, scratch) {
  const g = orderIds(Object.assign({}, a, {ids: grp.ids, kind: grp.buildings ? 'building' : 'unit'}));
  const out = {ids: g.ids.length ? g.ids : grp.ids, dropped: g.dropped, entries: []};
  if (!g.ids.length) return out;
  sel.add(0xC).writeS32(g.ids.length);
  sel.add(0x49).writeU8(grp.buildings ? 1 : 0);
  sel.add(0x4A).writeU8(a.who);
  g.ids.forEach((id, i) => sel.add(0x8CC + 2 * i).writeS16(id));
  opts.add(0x20).writeS32(0);
  opts.add(0x24).writeS32(0);
  opts.add(0x74).writeS32(a.mode);
  opts.add(0x78).writeS32(a.mode_data);
  opts.add(0x90).writeS32(1);
  make(sel);
  const leader = va(a.leaders_va + a.who * a.leader_bytes);
  const first = g.ptrs[0];
  const b = grp.buildings ? orderBuildData(a, first) : null;
  if (b !== null) {
    out.queued = first.add(0x82).readU8();
    out.queue_max = first.add(0x88).readS32();
    if (out.queue_max > 0) out.endless = (first.add(0x60).readU16() & 0x40) !== 0;   // WallData::build_masks, INFINITE
  }
  const n = Math.min(opts.add(0x20).readS32(), a.option_room);
  const list = opts.add(0x10).readPointer();
  const spelltypes = va(a.spelltypes_ref).readPointer();
  const types = va(a.types_ref).readPointer();
  for (let i = 0; i < n && !list.isNull(); i++) {
    const o = list.add(i * a.option_bytes);
    const e = {code: o.readS32(), type: o.add(4).readS32(), count: o.add(8).readS32(), disabled: o.add(0xC).readS32(),
      gx: o.add(0x10).readS8(), gy: o.add(0x11).readS8()};
    if (a.queue_codes.indexOf(e.code) >= 0 && e.type > 0) {
      e.check = queueCheck(a, leader, b, e.type);
    } else if (e.code === a.spell_code) {
      const st = e.type >= a.craft_first && e.type <= a.craft_last ? spelltypes.add(4 * e.type).readPointer() : null;
      e.craft = st !== null && !st.isNull();
      if (e.craft) {
        e.caster = orderFn(va(a.fn.spellcaster), 'int', ['pointer', 'int'])(sel, e.type);
        e.valid = orderFn(va(a.fn.valid_spellcaster), 'int', ['pointer', 'int'])(sel, e.type);
        e.target = st.add(0x1C8).readS32() & 0xE;
      } else if (e.type > 0) {
        const tp = types.add(4 * e.type).readPointer();
        if (!tp.isNull()) e.domain = tp.add(0x218).readU8();
      }
    } else if (a.market_codes.indexOf(e.code) >= 0 && e.type >= 0 && e.type < 6) {
      scratch.writeS32(0);
      scratch.add(4).writeS32(0);
      orderFn(va(a.fn.market_prices), 'void', ['pointer', 'int', 'pointer', 'pointer'])(leader, e.type, scratch,
        scratch.add(4));
      e.price = e.code <= a.buy_last ? scratch.readS32() : scratch.add(4).readS32();
    }
    out.entries.push(e);
  }
  return out;
}

// Your objects' buttons as the panel would show them (Python: ButtonOps.op_options, buttons.py). The person's
// selection slot, the Options header and its list are saved before and written back after, whatever happens, and
// compared: 'restored' false means the bytes read back differ (reported, never silent).
let optionsScratch = null;            // 8 bytes optionsGroup writes into, made once and kept
function optionsQuery(a) {
  const play = va(a.console_ref).readPointer().add(0x2A0).readS32();
  const sel = va(a.sel_ref).readPointer().add(play * a.sel_bytes);
  const opts = va(a.options_ref).readPointer();
  const list = opts.add(0x10).readPointer();
  const room = a.option_bytes * a.option_room;
  const saved = [[sel, sel.readByteArray(a.sel_bytes)], [opts, opts.readByteArray(a.options_bytes)]];
  if (!list.isNull()) saved.push([list, list.readByteArray(room)]);
  if (optionsScratch === null) { optionsScratch = Memory.alloc(8); keep.push(optionsScratch); }
  const make = orderFn(va(a.make_fn), 'void', ['pointer']);
  const out = {groups: [], restored: true};
  try {
    for (const grp of a.groups) out.groups.push(optionsGroup(a, grp, sel, opts, make, optionsScratch));
  } finally {
    for (const [p, bytes] of saved) p.writeByteArray(bytes);
    for (const [p, bytes] of saved) if (!bytesSame(p.readByteArray(bytes.byteLength), bytes)) out.restored = false;
  }
  return out;
}
// ---- end of Orders
