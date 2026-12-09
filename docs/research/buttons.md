# Buttons, presses, cities and income: the engine facts (2026-12-03)

For `docs/buttons.md`. Static reading of the stock exe (0x6674863F) with `ron.py` (pseudocode, disassembly) and
rise.pdb (`pdb_types.py`). Each line names its evidence. "Live" marks what the acceptance run must confirm.

## The button list is read-only to build (the design's stop point: passed)

- `BuildOut::make_options` 0x00629ED0 and `UnitOut::make_options` 0x00615FC0 (an object's vtable +0x54, `this` in
  ECX) store nothing outside their stack frames: no `mov/add/or/... ptr [...]` to a non-stack address in either
  (disassembly census of both functions). Everything they produce goes through `Options::add`
  (0x0072C290) into the Options that `MiscAccess::options` (0x00C06204, a pointer: `mov ecx, [0xC06204]` at
  0x0071632C) points to.
- Helpers they call are reads: `LeaderData::calc_market_prices` 0x006DC2A0 writes only into its two out-parameters
  (the caller's locals); `check_predecessor`, `type_eligible`, `queue_here`, `show_later_tech` store nothing
  (disassembly).
- **They read the local selection**, not only the object: `GroupData::get_num_cap_const` and `GroupData::count(0x1B,
  0, 0)` with ECX = `[0x00E8D444] + console.play * 0x9F0` (at 0x0062A0C3, 0x0062AFCF, 0x0062B0B2, 0x0062B15A), and
  the selection's count (`+0xC`) at 0x0062B3EE (`< 2` gates rename city, disband). They also read
  `options.mode` (+0x74), `mode_data` (+0x78), `selecting_spot` (+0x24) and `opt.option` (+0x7C).
- So the faithful way to ask an object for its buttons is the game's own: put a group of those objects in the local
  `SelectGroup` slot, set `options.mode`/`mode_data`/`selecting_spot` to the page wanted and `options.rebuild`
  (+0x90) to 1, and call **`SelectGroup::make_options` 0x00716320** (fastcall, ECX = the group). It returns at once
  unless `rebuild` is set; it writes only `options +0x20` (num) and `+0x90`, asks each member's +0x54 in its order
  (Generals first) and calls `Options::purge` 0x0072BFD0. Then restore the selection slot and the options bytes.

## Layouts (rise.pdb)

- `Options` 0xE8 (reached through the pointer at 0x00C06204): `Array<Option>` at +0 (its `ArrayBase` list pointer at +0x10), `num` +0x20, `selecting_spot`
  +0x24, `mode` +0x74 (`OptionMode`: 0 STANDARD, 1 BUILD, 2 STANCE, 3 GOVERN, ...), `mode_data` +0x78, `opt` +0x7C
  (an `Option`), `rebuild` +0x90, `cycle_opt` +0x9C, `shortcut_string` +0xD0 (a String: not touched by the fill;
  restoring its bytes is safe only because nothing reallocates it in between).
- `Option` 0x14: `option` (OptionIndex) +0, `object` (the type) +4, `count` +8, `disable` +0xC, `grid_x` +0x10,
  `grid_y` +0x11. The list's room is 100 (Atlas `hud.html#commands`).
- `SelectGroup` 0x9F0 (`Group` 0x9D4 + 7 ints): `GroupData::num` +0xC, `buildings` +0x49 (1 when the group is
  buildings), `who` +0x4A, `list` +0x8CC (shorts).
- `CityData` (a `City`'s data, 0xB8): `city_flags` +4, `city` +6 (index), `o` +8 (the city centre's object id), `x`
  +0xC, `y` +0x10 (Coords), `granary` +0x56, `lumber_mill` +0x57, `smelter` +0x58, `refinery` +0x59, `gatherers`
  +0x5C, `pop` +0x5D, `who` +0x5E, `race` +0x5F, `name` +0x90 (String). Per player a `PtrArray<City>` (0x1C bytes) at
  `citiesc + who * 0x1C`, its `City **` at +0x10 and `ArrayBaseMaster::length` at +4 (count: Live).
- `BuildData`: `city` +0x72 (the city index the building belongs to; make_options reads it at 0x0062A1xx),
  `gather_max` +0x80, `queued` +0x82, `build_queue` +0x88. `WallData::build_masks` +0x60 (short).

## OptionIndex codes and what a press sends (`Options::exec` 0x007188C0)

| Codes | Button | `exec` sends | Command |
|---|---|---|---|
| 47 TRAIN, 48 RESEARCH, 50 UPGRADE (and 162 GOVERN with a type; 166 QUEUE is a cancel, not a queue-up: corrected 2026-12-09, `wire-units.md`) | queue a type | `GroupOut::issue_queue_up(type, 1)` at 0x0071B6D2 | 0x18, as `order train` |
| 4 SPELL | an ability | `do_spell` -> `target_spell` -> `GroupOut::validate_spell` 0x007095E0 then `CommandManager::issue_spell` 0x00941B80 | 0x17, len 0x15 |
| 57 BUY, 58 BUY_500, 59 BUY_ALL | buy (type = resource 0..5) | `LeaderOut::issue_buy` 0x006D3EF0 -> `CommandManager::issue_buy` 0x00942A30 | 0x2E, len 0x0D |
| 60 SELL, 61 SELL_500, 62 SELL_ALL | sell | `LeaderOut::issue_sell` 0x006D3EB0 -> `issue_sell` 0x00942A80 | 0x2F, len 0x0D |
| 64 INFINITE | endless queue toggle | `GroupOut::issue_buildmask(0x40, _)` 0x00708820 at 0x0071A978 | 0x21, len 9 |
| 53..56 CITY_FARM/WOODCUTTER/MINE/ALL_GATHER | City Center sends idle Citizens | `Options::do_city_gather(t)` 0x0071CDB0, t = 0x1A1 / 0x1A2 / 0x1A3 / -1 (pushes at 0x0071A783..0x0071A7E0) -> `GroupOut::issue_city_gather` | 0x12, len 9 |

- **issue_spell** (ret 0x18; ECX ignored, the group first): `(group, type, target_id, target_who, x, y)`; package
  +1 target_id, +5 target_who, +9 type, +0xD x, +0x11 y. `Group::action_spell(TypeIndex, int, int, Coord, Coord)`
  (0x006FE1A0) stores the third argument as the target id (+0xA2) and the fourth as its player (+0xA8), and reads
  `objects[who][id]` (lines 411-422). Ground crafts: id and who -1 with x, y; no-target crafts: -1, -1, 0, 0
  (Atlas `abilities.html#casting`). `validate_spell` (0 = valid) is ECX = group, same five arguments.
- **issue_buy / issue_sell** (ret 0xC; ECX ignored): `(LeaderData *leader, good, flags)`; the package takes
  `leader+8` as `who`. `Leader::action_buy` 0x006CFA20: lots = flags bit 0 ? 5 : 1; bit 2 makes it 100 (or 10); bit 1
  is "all" (99999); each lot is `Leader::do_buy`, stopped by `can_buy_sell` and the nuke embargo. `exec` pushes 0, 1
  or 2 for the three buttons of a kind (at 0x00719F88..0x00719FB0); the mapping BUY->0, BUY_500->1, BUY_ALL->2 is
  read from the code order (Live: check the treasury change).
- **Market buttons come from `BuildOut::make_options`** (lines 905-933): for a Market (type 0x1B4) when the leader
  has bonus 0x2AD (`has_preq`) or is Nubian (`has_tribe_bonus(4)`), for each resource except wealth (2) and
  knowledge (3) available to the leader: SELL (0x3C, type = resource, disabled when the stock < 100) and BUY (0x39,
  disabled when the wealth < the price from `calc_market_prices`). Only SELL and BUY appear as buttons; the _500 and
  _ALL codes are what modifier keys make of them in `exec`.
- **issue_buildmask** (ret 8, ECX = group): `(mask, unused)`. `Group::action_buildmask` 0x006FC9A0: for each building
  of the group whose `build_masks` (+0x60) lacks the bit, the bit is set on all; if the first has it, it is cleared
  on all ("Infinite Queue Activated." / "Deactivated."). A building's vtable +0xB0 is `0x0041C000` (returns
  `this`), so the state is the building's own `+0x60 & 0x40`. The bit is only set when `WallData::valid_buildmask`
  0x0063E2A0 passes, which for 0x40 asks `BuildData::can_infinite` 0x0062D4D0: a training building whose queue
  (`queued` +0x82) holds a unit type the leader may train. Seen live: the toggle sent to a City Center with an empty
  queue changed nothing (run 2026-12-03-002).
- **issue_city_gather** (`CommandManager` 0x009419D0, ret 8): `(group, t)`, the group being the City Center
  (`buildings` = 1; `do_city_gather` requires a selected city type 0x19E and a building group). Processed by
  `Group::action_city_gather` 0x00701780.

## The build menu (for `cities`)

`UnitOut::make_options` with `options.mode` = 1 (BUILD_OPTIONS) lists buildings 0x19E..0x21E for page `mode_data`
0 (economy), 1 (military), 2 (wonders): the option code is the page (OPTION_BUILD 0, BUILD_MILITARY 1,
BUILD_WONDER 2), the type the building, disabled when `type_avail < 4` or (a city type other than the Forbidden City
0x213) at the city limit. Already-built Wonders (0x20E..0x21E, `BuildTypeData::already_built`) are left out. The
build menu therefore never hides a second Granary; the once-per-city rule is enforced at placement
(`CityData::granary`/`lumber_mill`/`smelter`/`refinery` count them; `blocked_site` refuses: Live through `sites`).

## Income per minute

The resource tooltip (`Options::describe` 0x00724460, lines 2890-2908) says "Currently collecting +$NUMBER0 every
$NUMBER1 seconds.": NUMBER0 = `LeaderData::income_get(r)` (stock +0x94 + 4r, xor 0x90236) / 16 rounded; NUMBER1 =
`GATHER_RATE` (constants +0x27C) / 15 * 100 / (`get_gather_handicap()` + 100), times 2/3 under
`Game::is_turbo_resources`, and for knowledge (r = 3) times 4/3 or 2 by the game speed byte `game+0x2F` (5..6 or 7+).
Per minute = NUMBER0 * 60 / NUMBER1. (The `+0x64` word that `state` showed as "+N" is `resources_get`, the per-tick
gather accumulator `Leader::gather` 0x006CE280 rewrites, not the income.)

The resource panel's own number (`IFaceResources::draw_resource` 0x00818840) is the same income word, `(word + 8) >>
4`, with no time unit: the amount per gather period. Seen live (run 2026-12-03-007, standard settings): the panel
showed food +40, timber +20, knowledge +10 while the formula gave +80, +40, +20 a minute, so the period was 30 s
(`GATHER_RATE` 450 frames).
