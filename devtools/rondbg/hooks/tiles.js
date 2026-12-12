// == tile query (jobs 'tile' and 'sites'; Python: tiles.py, play.py op_tile and op_sites) ===================
// Read-only. Python passes every address (stock VAs). Calls, all on the main thread inside one job:
//   Console::find_cam_vec 0x007C63A0 (thiscall; int x, int y, Point<float>&, Vector<float>&, int, int; ret 0x18)
//     and TerrainOut::convert_mouse_to_terrain 0x00874840 (thiscall on [MiscAccess::terrain]; Point&, Vector&,
//     int*, int*; ret 0x10): the game's own mouse picking, as Console::on_mouse_move does it. They write only
//     their outputs (and the camera's cached transform, view state).
//   CityData::get_radius 0x00738410 (thiscall, no stack arguments): no stores.
//   BuildTypeData::blocked_site 0x00636A50 (thiscall; Coord x, Coord y, int who, int, int*; ret 0x14): the
//     check the placement ghost makes. Its finds write ObjectsData::find_dist / find_who (objects +0x1FC,
//     +0x200: scratch results, not saved by Objects::walk_data): both are copied before the call and written
//     back after it, so the game's memory is as it was.
function tileQuery(a) {
  const rd = (v) => va(v).readPointer();
  const out = {};
  try {
    const con = rd(a.console_ref);
    if (!con.isNull()) out.game_cursor = [con.add(a.cursor_off).readS32(), con.add(a.cursor_off + 4).readS32()];
  } catch (e) { /* not there yet */ }
  if (a.cursor && !vi.on) {
    // no virtual cursor (a --visible run): the tile under the game's own cursor at its last mouse move
    if (!out.game_cursor) throw new Error('no virtual cursor and no game cursor; give a tile or pixels');
    out.from_game_cursor = true;
    out.wx = out.game_cursor[0] * 192 + 96; out.wy = out.game_cursor[1] * 192 + 96;
  } else if (a.px !== undefined || a.cursor) {
    let px = a.px;
    let py = a.py;
    if (a.cursor) { px = vi.x; py = vi.y; }
    const con = rd(a.console_ref);
    const terrain = rd(a.terrain_ref);
    if (con.isNull() || terrain.isNull()) throw new Error('the console or the terrain does not exist yet');
    const pt = Memory.alloc(32);
    const vec = Memory.alloc(32);
    const wxy = Memory.alloc(8);
    new NativeFunction(va(a.fn.find_cam_vec), 'void', ['pointer', 'int', 'int', 'pointer', 'pointer', 'int', 'int'],
                       'thiscall')(con, px, py, pt, vec, 0, 0);
    new NativeFunction(va(a.fn.convert), 'void', ['pointer', 'pointer', 'pointer', 'pointer', 'pointer'],
                       'thiscall')(terrain, pt, vec, wxy, wxy.add(4));
    out.px = px; out.py = py;
    out.wx = wxy.readS32(); out.wy = wxy.add(4).readS32();
  }
  const radius = new NativeFunction(va(a.fn.get_radius), 'int', ['pointer'], 'thiscall');
  out.cities = [];
  for (let p = 0; p < 8; p++) {
    const lead = va(a.leaders_va + p * a.leader_bytes);
    if (!(lead.readU8() & 1)) continue;
    const n = Math.min(lead.add(a.city_mark_off).readS32(), 200);
    const arr = va(a.cities_va + p * 0x1C + 0x10).readPointer();
    for (let i = 0; i < n && !arr.isNull(); i++) {
      const c = arr.add(4 * i).readPointer();
      if (c.isNull() || !(c.add(4).readU16() & 1)) continue;
      out.cities.push({who: p, index: i, ptr: c.toString(), radius: radius(c)});
    }
  }
  if (a.build !== undefined && a.build !== null) {
    const bt = rd(a.buildtypes_ref).add(4 * a.build).readPointer();
    if (bt.isNull()) throw new Error('no building type ' + a.build);
    // the centre of the tile, as BuildTypeOut::draw_template passes it: tile * 192 + 96
    const tx = a.tx !== undefined ? a.tx : Math.floor(out.wx / 192);
    const ty = a.ty !== undefined ? a.ty : Math.floor(out.wy / 192);
    if (!(tx >= 0 && ty >= 0 && tx < a.tiles_x && ty < a.tiles_y)) throw new Error('the point is off the map');
    const scratch = va(a.find_scratch);
    const saved = scratch.readByteArray(8);
    let r;
    try {
      r = new NativeFunction(va(a.fn.blocked_site), 'int', ['pointer', 'int', 'int', 'int', 'int', 'pointer'],
                             'thiscall')(bt, tx * 192 + 96, ty * 192 + 96, a.who, -1, NULL);
    } finally {
      scratch.writeByteArray(saved);
    }
    out.blocked = r;
  }
  return out;
}

// The sites job (Python: PlayOps.op_sites): blocked_site for each tile of a list, as tileQuery asks it for one, with
// the finds' scratch saved once around the loop and written back. A tile off the map gets null, and no call.
function sitesQuery(a) {
  const bt = a.first_only ? NULL : va(a.buildtypes_ref).readPointer().add(4 * a.build).readPointer();
  if (!a.first_only && bt.isNull()) throw new Error('no building type ' + a.build);
  const blocked = new NativeFunction(va(a.fn.blocked_site), 'int', ['pointer', 'int', 'int', 'int', 'int', 'pointer'],
                                     'thiscall');
  const scratch = va(a.find_scratch);
  const saved = scratch.readByteArray(8);
  const codes = [];
  if (a.first_only) {
    // cities: for each building type, the first tile of the list (nearest first) where it can stand, or null
    const first = {};
    try {
      for (const b of a.builds) {
        const bt2 = va(a.buildtypes_ref).readPointer().add(4 * b).readPointer();
        first[String(b)] = null;
        if (bt2.isNull()) continue;
        for (const t of a.tiles) {
          if (!(t[0] >= 0 && t[1] >= 0 && t[0] < a.tiles_x && t[1] < a.tiles_y)) continue;
          if (blocked(bt2, t[0] * 192 + 96, t[1] * 192 + 96, a.who, -1, NULL) === 0) { first[String(b)] = t; break; }
        }
      }
    } finally {
      scratch.writeByteArray(saved);
    }
    return {first: first};
  }
  try {
    for (const t of a.tiles) {
      const tx = t[0];
      const ty = t[1];
      if (!(tx >= 0 && ty >= 0 && tx < a.tiles_x && ty < a.tiles_y)) { codes.push(null); continue; }
      codes.push(blocked(bt, tx * 192 + 96, ty * 192 + 96, a.who, -1, NULL));
    }
  } finally {
    scratch.writeByteArray(saved);
  }
  return {codes: codes};
}
