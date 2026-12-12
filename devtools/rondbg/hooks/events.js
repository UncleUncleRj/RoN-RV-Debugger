// ---- Events (rpc eventsOn / eventsDrain, evPoll from the pump; Python: events.py; docs/research/events-sight.md (b))
// Hooks on engine functions record what happens into a ring (cfg.ring entries, Int32Array); events drains it.
// Every hook only reads: it copies the fields it needs as the call starts (the object may be freed after) and
// calls nothing but the named is_seen / is_now_seen functions sight.js calls (sightAllowed), for your
// player (cfg.me), so each entry carries what your player saw at that moment. Python passes every address.
// Entry: kind, frame, who, id, x, y, type, a, b, seen, me (events.py FIELDS). seen: bit 0 the subject, bit 1 the
// other object (the attacker); a hook never records an unknown answer as seen.
// cfg.keep_all (Engine) keeps every event; without it (In sight) only yours, what you see, ages, and cities you take
// or lose; a switch to In sight drops the entries kept for Engine and the count of those lost before it.
// The poll (spotted, citizen idle, resources) runs from the pump, on the game thread, once per cfg.poll_frames;
// the spotted sweep tests at most cfg.slice objects per pump pass. The first sweep after the hooks attach (or after
// a new match, seen as the frame going backwards) only learns what is in sight, so it reports nothing.
// Diplomacy: the respond hook (another player's proposal or answer to you) and the stance poll (your stance with
// each player), both about your own pairs, so the player knows them too (the game tells them by chat lines).
const EVF = 11;                      // Int32 fields per ring entry (the Entry list above)
const EVK = {attacked: 1, trained: 2, finished: 3, tech: 4, died: 5, swapped: 6, city: 7, idle: 8, spotted: 9,
             cap: 10, low: 11, diplo: 12, stance: 13};
const IDS = 32768;                    // per leader: object ids as shorts (SubObjectData +0x0A)
// the hooks, the ring and its counters, and what the poll saw on its last pass
const ev = {on: false, cfg: null, listeners: [], hooks: [], failed: {}, ring: null, cap: 0, head: 0, n: 0,
            dropped: 0, lastHit: null, lastSpot: null, wasSeen: null, wasIdle: null, res: null, sweep: null,
            lastPoll: -1};

function evPush(k, who, id, x, y, type, a, b, seen) {
  let slot;
  if (ev.n < ev.cap) { slot = (ev.head + ev.n) % ev.cap; ev.n++; } else {
    slot = ev.head; ev.head = (ev.head + 1) % ev.cap; ev.dropped++;
  }
  const r = ev.ring, i = slot * EVF;
  r[i] = k; r[i + 1] = frame(); r[i + 2] = who; r[i + 3] = id; r[i + 4] = x; r[i + 5] = y; r[i + 6] = type;
  r[i + 7] = a; r[i + 8] = b; r[i + 9] = seen; r[i + 10] = ev.cfg.me;
}

function evEntries() {
  const out = [];
  for (let j = 0; j < ev.n; j++) {
    const i = ((ev.head + j) % ev.cap) * EVF;
    out.push(Array.from(ev.ring.subarray(i, i + EVF)));
  }
  return out;
}

// In sight keeps: yours, what you saw, every player's age, cities you take or lose, objects that become yours
function evKeep(e) {
  const me = ev.cfg.me;
  if (me < 0 || e[10] !== me) return e[0] === EVK.tech && e[6] >= ev.cfg.age_first && e[6] <= ev.cfg.age_last;
  if (e[0] === EVK.city) return e[7] === me || e[8] === me;
  if (e[0] === EVK.tech) return e[2] === me || (e[6] >= ev.cfg.age_first && e[6] <= ev.cfg.age_last);
  if (e[0] === EVK.swapped && e[7] === me) return true;
  return e[2] === me || (e[9] & 1) !== 0;
}

function evPurge() {
  const kept = evEntries().filter(evKeep);
  ev.head = 0; ev.n = 0; ev.dropped = 0;
  for (const e of kept) { ev.ring.set(e, ev.n * EVF); ev.n++; }
}

function evObjects() { return va(ev.cfg.objects_ref).readPointer(); }
function evObj(who, id) {
  if (!(who >= 0 && who < 8) || !(id >= 0 && id < IDS)) return null;
  const arr = evObjects().add(0x14 + 0x1C * who).readPointer();
  if (arr.isNull()) return null;
  const p = arr.add(4 * id).readPointer();
  return p.isNull() ? null : p;
}
function evTile(p, off) { return Math.floor(((p.add(off).readU32() ^ 0x63637) >>> 0) / 192); }
function evType(p) {
  const t = p.add(0x18).readPointer();
  return t.isNull() ? -1 : t.add(4).readS32();
}

// does your player see p (id) now: 1, else 0 (unknown counts as not)
function evSeen(p, id) {
  const c = ev.cfg;
  if (p === null || !(c.me >= 0 && c.me < 8)) return 0;
  try {
    const vt = p.readPointer();
    if (id >= c.building_first) {
      const f = vt.add(0x17C).readPointer();
      if (!sightAllowed(f, c.now_fns)) return 0;
      return (sightFn(f, ['pointer', 'int'])(p, c.me) & 0xFF) !== 0 ? 1 : 0;
    }
    const f = vt.add(0x48).readPointer();
    if (!sightAllowed(f, c.seen_fns)) return 0;
    return (sightFn(f, ['pointer', 'int', 'int'])(p, c.me, 0) & 0xFF) !== 0 ? 1 : 0;
  } catch (e) {
    return 0;
  }
}

// an object's fields as the call starts, or null for a free slot / a dead object
function evRead(p) {
  if ((p.add(8).readU8() & 1) === 0) return null;
  const who = p.add(9).readU8();
  const id = p.add(0xA).readS16();
  if (who > 7 || id < 0) return null;
  return {who: who, id: id, x: evTile(p, 0x10), y: evTile(p, 0x14), type: evType(p)};
}

function evSubject(o, p) { return o.who === ev.cfg.me ? 1 : evSeen(p, o.id); }

function evWanted(who, seen) { return ev.cfg.keep_all || who === ev.cfg.me || (seen & 1) !== 0; }

const evHooks = {
  // Object::take_damage: victim ECX; attacker id and player the 7th and 8th stack arguments (-1: attrition)
  take_damage: {onEnter(args) {
    if (!ev.on || frame() <= 0) return;
    try {
      const p = this.context.ecx;
      if ((p.add(8).readU8() & 1) === 0) return;
      const who = p.add(9).readU8();
      const id = p.add(0xA).readS16();
      if (who > 7 || id < 0) return;
      const f = frame() + 1;
      const k = who * IDS + (id & (IDS - 1));
      // the stamp: +frame once recorded (hit_frames), -frame when its sight said no (asked again after
      // hit_recheck_frames, so a hit not kept never holds back a later one that is)
      const last = ev.lastHit[k];
      if (last > 0 && f >= last && f - last < ev.cfg.hit_frames) return;
      if (last < 0 && f >= -last && f + last < ev.cfg.hit_recheck_frames) return;
      const aid = args[6].toInt32();
      const awho = args[7].toInt32();
      let seen = who === ev.cfg.me ? 1 : evSeen(p, id);
      if (!evWanted(who, seen)) { ev.lastHit[k] = -f; return; }
      ev.lastHit[k] = f;
      if (awho === ev.cfg.me) seen |= 2;
      else if (awho >= 0 && awho < 8 && aid >= 0) {
        try { if (evSeen(evObj(awho, aid), aid)) seen |= 2; } catch (e) { /* not seen */ }
      }
      evPush(EVK.attacked, who, id, evTile(p, 0x10), evTile(p, 0x14), evType(p), awho, aid, seen);
    } catch (e) { /* unreadable: no entry */ }
  }},
  // Object::die: victim ECX (Unit::die and Wall::die jump to it)
  die: {onEnter(args) {
    if (!ev.on || frame() <= 0) return;
    try {
      const p = this.context.ecx;
      const o = evRead(p);
      if (o === null) return;
      const seen = evSubject(o, p);
      if (evWanted(o.who, seen)) evPush(EVK.died, o.who, o.id, o.x, o.y, o.type, -1, -1, seen);
    } catch (e) { /* unreadable */ }
  }},
  // Build::train(TypeIndex): building ECX; the new unit's id the return (-1 failed)
  train: {
    onEnter(args) {
      this.evb = null;
      if (!ev.on || frame() <= 0) return;
      try {
        const o = evRead(this.context.ecx);
        if (o !== null) { o.t = args[0].toInt32(); this.evb = o; }
      } catch (e) { /* unreadable */ }
    },
    onLeave(rv) {
      const o = this.evb;
      if (!o || !ev.on) return;
      try {
        const nid = rv.toInt32();
        if (nid < 0) return;
        let seen = o.who === ev.cfg.me ? 1 : 0;
        let x = o.x;
        let y = o.y;
        try {                                        // the new unit's own tile and sight, else the building's tile
          const p = evObj(o.who, nid);
          if (p !== null) {
            x = evTile(p, 0x10); y = evTile(p, 0x14);
            if (!seen) seen = evSeen(p, nid);
          }
        } catch (e) { /* the building's tile; not seen */ }
        if (evWanted(o.who, seen)) evPush(EVK.trained, o.who, nid, x, y, o.t, -1, o.id, seen);
      } catch (e) { /* unreadable */ }
    },
  },
  // Build::activate(int, int, int): arg 1 = 0 is construction complete (captures and start cities pass 1)
  activate: {onEnter(args) {
    if (!ev.on || frame() <= 0 || args[0].toInt32() !== 0) return;
    try {
      const p = this.context.ecx;
      const o = evRead(p);
      if (o === null) return;
      const seen = evSubject(o, p);
      if (evWanted(o.who, seen)) evPush(EVK.finished, o.who, o.id, o.x, o.y, o.type, -1, -1, seen);
    } catch (e) { /* unreadable */ }
  }},
  // Leader::gain_tech(TypeIndex, ...): leader ECX (its index from the leader array), the tech arg 1
  gain_tech: {onEnter(args) {
    if (!ev.on || frame() <= 0) return;
    try {
      const c = ev.cfg;
      const v = toVa(this.context.ecx);
      if (v === null) return;
      const off = v - c.leaders_va;
      if (off < 0 || off % c.leader_bytes !== 0 || off / c.leader_bytes > 7) return;
      const who = off / c.leader_bytes;
      const t = args[0].toInt32();
      const age = t >= c.age_first && t <= c.age_last;
      // researched: called from the research-finished path (its return address); else granted (start, bonus, script)
      const researched = (c.research_sites || []).indexOf(toVa(this.returnAddress)) >= 0 ? 1 : 0;
      if (c.keep_all || who === c.me || age) {
        evPush(EVK.tech, who, -1, -1, -1, t, -1, researched, who === c.me ? 1 : 0);
      }
    } catch (e) { /* unreadable */ }
  }},
  // Cities::capture_city(capturer, the city's index in the old owner's list, old owner)
  capture_city: {onEnter(args) {
    if (!ev.on || frame() <= 0) return;
    const cap = args[0].toInt32();
    const i = args[1].toInt32();
    const old = args[2].toInt32();
    if (!(old >= 0 && old < 8)) return;
    const me = ev.cfg.me;
    if (ev.cfg.keep_all || cap === me || old === me) evPush(EVK.city, old, i, -1, -1, -1, cap, old, 0);
  }},
  // Unit::swap_team / Build::swap_team(new owner): object ECX (old owner before); the new id the return
  unit_swap: null,
  build_swap: null,
  // Leader::action_respond(whom, r) 0x006D03C0 (ECX the answering leader; one exit, ret 8): r 1 propose or accept,
  // 2 reject, 0 withdraw. Every proposal and answer passes here, a computer's (Leader::diplomacy) and a human's
  // (process_accept / process_reject) alike, and a computer's demand too (action_offer(-n), then action_respond(1)).
  // Kept: another player answering you (whom = your leader); on Engine every pair but your own answers (the op
  // reports those). Static; Live: a human's answer online passes here through process_accept / process_reject. The terms are read from the actor's record about whom before the call (a deal that runs clears
  // both), the outcome after it: 1 proposes (its agree set), 2 accepts your offer (you had agreed; the table cleared),
  // 3 gives (a deal asking nothing of you ran at once), 4 rejects your offer, 5 clears the terms (a reject with no
  // offer of yours), 6 withdraws its offer, 7 could not agree (its agree unset, the table kept: too few resources).
  // Entry: who the actor, id the joint-attack mask, x the goods it gives (mask), y the goods it asks (mask), type the
  // treaty (-1 none, 1 peace, 2 alliance), a the outcome, b whom.
  respond: {
    onEnter(args) {
      this.dv = null;
      if (!ev.on || frame() <= 0) return;
      try {
        const c = ev.cfg;
        const who = this.context.ecx.add(8).readS32();
        const whom = args[0].toInt32();
        const r = args[1].toInt32();
        if (!(who >= 0 && who < 8 && whom >= 0 && whom < 8) || who === whom || who === c.me) return;
        if (whom !== c.me && !c.keep_all) return;
        const rec = evDip(who, whom);
        const t = {treaty: rec.add(c.dip_treaty).readS32(), gives: 0, asks: 0, attacks: 0};
        for (let g = 0; g < 6; g++) {
          const v = rec.add(c.dip_offers + 4 * g).readS32();
          if (v > 0) t.gives |= 1 << g; else if (v < 0) t.asks |= 1 << g;
        }
        for (let p = 0; p < 8; p++) if (rec.add(c.dip_attacks + 4 * p).readS32()) t.attacks |= 1 << p;
        this.dv = {who: who, whom: whom, r: r, t: t, theirs: rec.readS32(), mine: evDip(whom, who).readS32()};
      } catch (e) { /* unreadable */ }
    },
    onLeave() {
      const d = this.dv;
      if (!d || !ev.on) return;
      try {
        const c = ev.cfg;
        const rec = evDip(d.who, d.whom);
        const after = rec.readS32();
        let empty = rec.add(c.dip_treaty).readS32() < 1;
        for (let g = 0; g < 6 && empty; g++) if (rec.add(c.dip_offers + 4 * g).readS32()) empty = false;
        for (let p = 0; p < 8 && empty; p++) if (rec.add(c.dip_attacks + 4 * p).readS32()) empty = false;
        let code;
        if (d.r === 0) code = 6;
        else if (d.r === 2) code = d.mine === 1 ? 4 : 5;
        else if (after === 1) { if (d.theirs === 1) return; code = 1; }    // already agreed: no new proposal
        else if (!empty) code = 7;
        else code = d.mine === 1 ? 2 : 3;
        evPush(EVK.diplo, d.who, d.t.attacks, d.t.gives, d.t.asks, d.t.treaty, code, d.whom,
               d.whom === c.me ? 1 : 0);
      } catch (e) { /* unreadable */ }
    },
  },
};
const evSwap = {
  onEnter(args) {
    this.evs = null;
    if (!ev.on || frame() <= 0) return;
    try {
      const p = this.context.ecx;
      const o = evRead(p);
      if (o === null) return;
      o.to = args[0].toInt32();
      o.seen = evSubject(o, p);
      this.evs = o;
    } catch (e) { /* unreadable */ }
  },
  onLeave(rv) {
    const o = this.evs;
    if (!o || !ev.on) return;
    if (evWanted(o.who, o.seen) || o.to === ev.cfg.me) {
      evPush(EVK.swapped, o.who, o.id, o.x, o.y, o.type, o.to, rv.toInt32(), o.seen);
    }
  },
};
evHooks.unit_swap = evSwap;
evHooks.build_swap = evSwap;

function evResetPoll() {
  ev.lastSpot = new Int32Array(8 * IDS);
  ev.wasSeen = new Uint8Array(8 * IDS);
  ev.wasIdle = new Uint8Array(IDS);
  ev.res = null;
  ev.sweep = null;
  ev.lastPoll = -1;
  ev.seeded = false;          // the first sweep only learns what is in sight (no burst of "spotted")
  ev.dip = null;              // the stance poll: the first one only learns the stances
}

// the game frame went backwards: a new match in the same game; nothing of the last one's poll state holds
function evNewMatch() {
  evResetPoll();
  if (ev.lastHit) ev.lastHit.fill(0);
}

function evOff() {
  for (const l of ev.listeners) { try { l.detach(); } catch (e) { /* gone */ } }
  ev.listeners = []; ev.hooks = []; ev.failed = {};
  ev.on = false; ev.head = 0; ev.n = 0; ev.dropped = 0; ev.sweep = null;
}

function evStatus() {
  return {on: ev.on, hooks: ev.hooks.slice(), failed: Object.assign({}, ev.failed), kept: ev.n, dropped: ev.dropped,
          keep_all: ev.cfg ? !!ev.cfg.keep_all : null, me: ev.cfg ? ev.cfg.me : null};
}

// on: attach the hooks (once), or detach them and empty the ring. A new configuration (a switch, your player)
// keeps the hooks; a switch to In sight drops what it would hide. A hook that cannot attach is listed in failed.
function evOn(on, cfg) {
  if (!on) { evOff(); return evStatus(); }
  const fresh = !ev.on;
  const toInsight = !fresh && ev.cfg.keep_all && !cfg.keep_all;
  if (fresh || ev.cfg.me !== cfg.me) evResetPoll();
  if (fresh) {
    ev.cap = cfg.ring; ev.ring = new Int32Array(cfg.ring * EVF); ev.head = 0; ev.n = 0; ev.dropped = 0;
    if (!ev.lastHit) ev.lastHit = new Int32Array(8 * IDS);
  }
  ev.cfg = cfg;
  if (toInsight) evPurge();
  if (fresh) {
    for (const name of Object.keys(cfg.fns)) {
      const cbs = evHooks[name];
      if (!cbs) { ev.failed[name] = 'no hook of that name'; continue; }
      try {
        ev.listeners.push(Interceptor.attach(va(cfg.fns[name]), cbs));
        ev.hooks.push(name);
      } catch (e) {
        ev.failed[name] = e.message;
      }
    }
    ev.on = true;
  }
  return evStatus();
}

function evDrain() {
  const out = {events: ev.on ? evEntries() : [], dropped: ev.dropped, on: ev.on};
  ev.head = 0; ev.n = 0; ev.dropped = 0;
  return out;
}

function evLeader(who) { return va(ev.cfg.leaders_va + who * ev.cfg.leader_bytes); }
// leader a's Diplomacy record about b (LeaderData::dip +0x692C, 0x5C each; +0 agree)
function evDip(a, b) { return evLeader(a).add(ev.cfg.dip_off + b * ev.cfg.dip_bytes); }

// your stance with each other player (LeaderData::diplos +0x74, both sides: alliance when both 2, war when either 0,
// else peace, as is_ally / is_peace read them): a change is a stance event (who the other player, a the old stance,
// b the new). Who caused it is not read here: a declaration, a deal, a team-mate pulled along.
function evPollDiplo() {
  const c = ev.cfg;
  const me = c.me;
  const first = ev.dip === null;
  if (first) ev.dip = [-1, -1, -1, -1, -1, -1, -1, -1];
  for (let x = 0; x < 8; x++) {
    if (x === me) continue;
    let s = -1;
    try {
      if (evLeader(x).readU8() & 1) {
        const a = evLeader(me).add(c.diplos_off + 4 * x).readS32();
        const b = evLeader(x).add(c.diplos_off + 4 * me).readS32();
        s = a === 2 && b === 2 ? 2 : (a === 0 || b === 0 ? 0 : 1);
      }
    } catch (e) { s = -1; }
    if (!first && s >= 0 && ev.dip[x] >= 0 && s !== ev.dip[x]) evPush(EVK.stance, x, -1, -1, -1, -1, ev.dip[x], s, 1);
    ev.dip[x] = s;
  }
}

// your Citizens on the map with no order (the game's find_idle_citizen test), and your resources (low, at the
// commerce cap)
function evPollOwn() {
  const c = ev.cfg;
  const me = c.me;
  const objs = evObjects();
  const arr = objs.add(0x14 + 0x1C * me).readPointer();
  const end = Math.min(objs.add(0x15C + 4 * me).readS32(), c.building_first, IDS);
  for (let id = 0; id < end && !arr.isNull(); id++) {
    try {
      const p = arr.add(4 * id).readPointer();
      if (p.isNull()) { ev.wasIdle[id] = 0; continue; }
      const o = evRead(p);
      if (o === null || o.who !== me || o.type < c.citizen_first || o.type > c.citizen_last) {
        ev.wasIdle[id] = 0;
        continue;
      }
      const idle = (p.add(c.on_map_off).readU16() & 0x8000) !== 0 && p.add(c.idle_off).readPointer().isNull();
      if (idle && !ev.wasIdle[id]) evPush(EVK.idle, me, id, o.x, o.y, o.type, -1, -1, 1);
      ev.wasIdle[id] = idle ? 1 : 0;
    } catch (e) { ev.wasIdle[id] = 0; }
  }
  try {
    const blk = evLeader(me).add(c.leader_block).readPointer();
    if (blk.isNull()) return;
    const first = ev.res === null;
    if (first) ev.res = {armed: [], cap: []};
    for (let r = 0; r < 6; r++) {
      const amount = (blk.add(4 * r).readU32() ^ c.treasury_key) | 0;
      const atCap = ((blk.add(c.cap_off + 4 * r).readU32() ^ c.cap_key) >>> 0) !== 0;
      if (first) { ev.res.armed[r] = amount >= c.rearm; ev.res.cap[r] = false; }
      if (atCap && !ev.res.cap[r]) evPush(EVK.cap, me, -1, -1, -1, -1, r, amount, 1);
      ev.res.cap[r] = atCap;
      if (amount < c.low && ev.res.armed[r]) {
        evPush(EVK.low, me, -1, -1, -1, -1, r, amount, 1);
        ev.res.armed[r] = false;
      }
      if (amount >= c.rearm) ev.res.armed[r] = true;
    }
  } catch (e) { /* unreadable */ }
}

// one slice of the spotted sweep: other players' objects (not those whose sight you share) that came into sight
function evSweepSlice() {
  const c = ev.cfg;
  const s = ev.sweep;
  const f = frame() + 1;
  let budget = c.slice;
  while (budget > 0) {
    if (s.who > 7) { s.done = true; ev.seeded = true; return; }
    if (s.ids === null) {
      try {
        const lead = evLeader(s.who);
        const skip = s.who === c.me || (lead.readU32() & 1) === 0 || ((s.allies >> s.who) & 1) !== 0;
        if (skip) { s.who++; continue; }
        const objs = evObjects();
        s.arr = objs.add(0x14 + 0x1C * s.who).readPointer();
        s.uEnd = Math.min(objs.add(0x15C + 4 * s.who).readS32(), c.building_first);
        s.bEnd = Math.min(objs.add(0x184 + 4 * s.who).readS32(), IDS);
        s.ids = 0;
      } catch (e) { s.who++; s.ids = null; continue; }
      if (s.arr.isNull()) { s.who++; s.ids = null; continue; }
    }
    if (s.ids < c.building_first && s.ids >= s.uEnd) s.ids = c.building_first;
    if (s.ids >= s.bEnd) { s.who++; s.ids = null; continue; }
    const id = s.ids++;
    budget--;
    const k = s.who * IDS + id;
    try {
      const p = s.arr.add(4 * id).readPointer();
      const o = p.isNull() ? null : evRead(p);
      if (o === null || o.who !== s.who) { ev.wasSeen[k] = 0; continue; }
      const seen = evSeen(p, id) === 1;
      const last = ev.lastSpot[k];         // f < last: a stamp from an earlier match
      if (seen && !ev.wasSeen[k] && !s.seed && (last === 0 || f < last || f - last >= c.spot_frames)) {
        ev.lastSpot[k] = f;
        evPush(EVK.spotted, s.who, id, o.x, o.y, o.type, -1, -1, 1);
      }
      ev.wasSeen[k] = seen ? 1 : 0;
    } catch (e) { ev.wasSeen[k] = 0; }
  }
}

// from the pump: a sweep in slices, a new one (and your own poll) once per poll_frames of game time
function evPoll() {
  if (!ev.on || !ev.cfg || !(ev.cfg.me >= 0 && ev.cfg.me < 8)) return;
  try {
    const f = frame();
    if (f <= 0 || !playing()) return;
    if (ev.lastPoll >= 0 && f < ev.lastPoll) evNewMatch();
    if (ev.sweep === null || ev.sweep.done) {
      if (ev.lastPoll >= 0 && f >= ev.lastPoll && f - ev.lastPoll < ev.cfg.poll_frames) return;
      ev.lastPoll = f;
      evPollOwn();
      try { evPollDiplo(); } catch (e) { /* unreadable */ }
      ev.sweep = {who: 0, ids: null, arr: null, uEnd: 0, bEnd: 0, done: false, seed: !ev.seeded,
                  allies: evLeader(ev.cfg.me).add(ev.cfg.ally_mask).readU8()};
    }
    evSweepSlice();
  } catch (e) { ev.sweep = null; }
}
// ---- end of Events
