// ---- Sight (Play-by-Wire + In sight; job 'sees'; Python: sight.py)
// Read-only answers to "does the player see this": one job for a whole read, on the main thread.
//   Objects: [[0x00C0AB84 + 0x1C * who] + 4 * id] (Atlas objects.html#object-table). Each object answers through
//   its own virtual is_seen(int who, int flag) at vtable +0x48 (UnitData::is_seen 0x00607A60: in sight now;
//   flag 0 keeps the stealth test; BuildData::is_seen 0x0062E1A0: seen once) and, for buildings (ids from 2000),
//   is_now_seen(int who) at +0x17C (BuildData::is_now_seen 0x0062E130, introduced by WallData). Both thiscall,
//   reading only; the answer is in AL (bool), so only the low byte counts. A slot is called only when it holds
//   one of the implementations Python names from the map (a.seen_fns, a.now_fns: stock VAs); any other function
//   is never called and the object counts as not seen.
//   Tiles: WorldData::was_seen(FCoord const &fx, FCoord const &fy, int who) 0x006B53F0 (explored) and
//   WorldData::is_seen 0x006B55C0 (in sight now), thiscall on the world ([0x00C061D0], GameAccessConst::worldc),
//   the fog cell (tile / 2) by pointer; yes when AL is not 0.
// An object or tile it cannot answer (a free slot, another owner in the slot, a function not on the list, a read
// that fails, a tile off the map) gives null: Python counts that as not seen.
const sightFns = {};                  // NativeFunctions made by sightFn, one per address and argument count
function sightFn(addr, args) {
  const k = addr.toString() + '/' + args.length;
  if (!sightFns[k]) sightFns[k] = new NativeFunction(addr, 'int', args, 'thiscall');
  return sightFns[k];
}

function sightAllowed(fn, list) {
  const v = toVa(fn);
  return v !== null && (list || []).indexOf(v) >= 0;
}

function seesQuery(a) {
  const me = a.me;
  if (!(me >= 0 && me < 8)) throw new Error('no player to see for: ' + me);
  const out = {objects: [], tiles: []};
  for (const o of a.objects || []) {
    let r = null;
    try {
      const who = o[0];
      const id = o[1];
      const arr = va(a.objects_va + who * 0x1C).readPointer();
      const p = arr.isNull() ? null : arr.add(4 * id).readPointer();
      if (p !== null && !p.isNull() && (p.add(8).readU8() & 1) && p.add(9).readU8() === who) {
        const vt = p.readPointer();
        const seenFn = vt.add(0x48).readPointer();
        if (sightAllowed(seenFn, a.seen_fns)) {
          const seen = (sightFn(seenFn, ['pointer', 'int', 'int'])(p, me, 0) & 0xFF) !== 0;
          let now = null;
          if (id >= a.building_first) {
            const nowFn = vt.add(0x17C).readPointer();
            if (sightAllowed(nowFn, a.now_fns)) now = (sightFn(nowFn, ['pointer', 'int'])(p, me) & 0xFF) !== 0;
          }
          r = [seen, now];
        }
      }
    } catch (e) {
      r = null;
    }
    out.objects.push(r);
  }
  const tiles = a.tiles || [];
  if (tiles.length) {
    const world = va(a.worldc_ref).readPointer();
    const wasSeen = sightFn(va(a.was_seen), ['pointer', 'pointer', 'pointer', 'int']);
    const isSeen = sightFn(va(a.tile_seen), ['pointer', 'pointer', 'pointer', 'int']);
    const cell = Memory.alloc(8);
    for (const t of tiles) {
      let r = null;
      try {
        if (!world.isNull() && t[0] >= 0 && t[1] >= 0 && t[0] < a.tiles_x && t[1] < a.tiles_y) {
          cell.writeS32(t[0] >> 1);
          cell.add(4).writeS32(t[1] >> 1);
          const explored = (wasSeen(world, cell, cell.add(4), me) & 0xFF) !== 0;
          cell.writeS32(t[0] >> 1);
          cell.add(4).writeS32(t[1] >> 1);
          r = [explored, explored && (isSeen(world, cell, cell.add(4), me) & 0xFF) !== 0];
        }
      } catch (e) {
        r = null;
      }
      out.tiles.push(r);
    }
  }
  return out;
}
// ---- end of Sight
