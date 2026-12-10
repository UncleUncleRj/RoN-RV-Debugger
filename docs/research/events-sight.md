# Sight tests and event sources

Research for the spec's "Information" and "The raw tools on In sight" (`docs/wire-play.md`). Static only:
`riseofnations.exe` EE `0x6674863F`, names from `rise_z.map` / `rise.pdb`, read with `ron.py` (pseudocode and
machine code) and `pdb_types.py` / `vmethods.py`. Rates are estimates from the code; the live counts are probes
for the main session (last section).

Conventions: object = `SubObjectData`: `+0x08` flags (bit 0 alive), `+0x09` who (owner), `+0x0A` o (id),
`+0x10/+0x14` x/y in world units XOR `0x63637` (192 per tile), `+0x18` type (`[+0x18]+4` = `TypeIndex`).
Object pointer: `[[0x00C0AB84 + who*0x1C] + 4*o]`. Leaders: `0x00E3A390 + who*0x6EEC` (`LeaderData`);
`+0x00` leader_flags, `+0x6929` ally_mask (byte). World: `[0x00C061D0]` (`GameAccessConst::worldc`, the
`World` at `0x00C097E8`).

## (a) Does player P see object O

**One call for every object kind: the virtual at vtable `+0x48`, `is_seen(int who, int flag)`**, `__thiscall`
(`this` = the object), returns int (non-zero = seen). Introduced by `SubObjectData` (`vmethods.py
SubObjectData`: `+0x48 is_seen`, `+0x4C is_active`). The slot holds, per class (read from the vtables):

| Class (vtable) | `+0x48` | Meaning |
|---|---|---|
| `UnitData` `0x00B41B08`, `Unit` `0x00B417D0` | `UnitData::is_seen` `0x00607A60` | seen **now** |
| `Build` `0x00B42174`, `BuildData` `0x00B426DC` | `BuildData::is_seen` `0x0062E1A0` | ever seen (last known), or infiltrated |
| `WallData` `0x00B43054` | `WallData::is_seen` `0x00642BD0` | ever seen |
| `GoodData`/`Good` `0x00B44668`/`0x00B447E8` | `GoodData::is_seen` `0x0066E4C0` | ground explored |
| `ObjectData`/`Object` | `SubObjectData::is_seen` `0x00661F10` | ground explored |
| (`AnimalData::is_seen` `0x005D8160`, `ItemData::is_seen` `0x00677850`) | | herd animals, items |

Second caller, same slot and arguments: the script function `is_seen` (`ScenarioFuncSet::is_seen`
`0x009E49B0`) calls `[vtable+0x48](who-1, 0)`; `CityData::is_seen` `0x00739560` and `AnimalData::is_seen` call it
on another object with `(who, 0)`. **Pass `flag = 0`.** In `UnitData::is_seen` a non-zero flag skips the stealth
test (below).

What each test reads:

- `UnitData::is_seen(who, flag)`: if `flag == 0` and the unit is stealthy (unit_masks `+0x68 & 0x800`, or
  type flags `+0x2B4 & 0x4000`, or unit_masks2 `+0x6C & 0x8000`, or type `+0x2B4 & 0x40000` with no order) and
  not `+0x68 & 0x1000`, it must pass `UnitData::is_detected(who)`. Then: own unit -> seen; `GameInfo::reveal_map`
  (`game+0x30`) == 3 -> seen; else `WorldData::is_seen(fog cell of the unit, who)` or the unit's `visible` mask
  (`ObjectData +0x40`) has bit `who`.
- `WorldData::is_seen(FCoord const &fx, FCoord const &fy, int who)` `0x006B55C0` (thiscall on the world): 1 if
  `who > 7` or `reveal_map == 3`, or leader flag `0x800` (`LEADER_REVEAL_ENEMY` in rise.pdb; the script function
  `set_explored(p)` sets it), or the leader has a living unit of type 371 (`FOUCHE`, `num_units` at
  `leader+0x59E4`), or leader flag `0x2000` and the block's territory owner (`WData +0x0F`) is an ally; else
  `world.seen[fy*fog_xs + fx] & leader.ally_mask` (`WorldData +0x15C seen`, `+0x0C fog_xs`).
- `BuildData::is_seen` / `WallData::is_seen(who)`: own -> seen; needs the building started (`flags & 2`) or its
  owner in `who`'s ally_mask; then seen if `reveal_map == 3`, `ever_seen` (`WallData +0x62`) & ally_mask, leader
  flag `0x800`, Fouché, or a special case (building flag `0x20`, single player, both leaders human). Infiltrated
  buildings (`+0x3A`) are seen by the infiltrator.
- **Seen now, for buildings**: `is_now_seen(int who)`, vtable `+0x17C` (introduced by `WallData`):
  `BuildData::is_now_seen` `0x0062E130` -> `WallData::is_now_seen` `0x00642CA0` -> `WorldData::is_seen` on the
  building's cell.
- `GoodData::is_seen(who)`: own-shared mask `+0x20` & ally_mask, else `WorldData::was_seen` (explored) or, for
  some goods, `was_really_seen`.

**The `ally_mask` part.** `leader+0x6929` is the set of players whose sight this player shares; every test ANDs
the world's per-cell player bits (or `ever_seen`) with it, so it must hold the player's own bit (inferred: a
player sees its own units' surroundings). Allies' bits are added only when the setup's reveal option is on or
the leader has the "Ally's Line-of-Sight visible" bonus (Atlas `diplomacy.html`). The fog cells:
`WorldData +0x15C seen` (who sees each cell now; cleared and repainted by `GameDaemon::update_all_seen` ->
`World::clear_seen` `0x006B2250`), `+0x160 seen2` (ever seen = explored; cleared only by `World::wipe`), `+0x164
seen3`, `+0x168 wcoord_seen` (per 4x4 block). `World::set_seen(FCoord, FCoord, who, ...)` `0x006B3C60` sets the
bit in `seen`, `seen2` and the block masks.

**FCoord** (fog cell) = 2 x 2 tiles: every test converts an object's position with `div_3_table[(w ^ 0x63637)
>> 7]` = `w / 384` = `tile / 2`; the block index is `fx >> 1` (blocks are 4 x 4 tiles).

### Is tile T explored for P

`WorldData::was_seen(FCoord const &fx, FCoord const &fy, int who)` `0x006B53F0`, thiscall, `ECX` =
`[0x00C061D0]`, both coordinates **by pointer** (`fx = tile_x / 2`), returns non-zero when explored:
1 if `who > 7` or `reveal_map > 1`, or leader flag `0x1000` (`LEADER_EXPLORE_MAP`) or `0x800`, or Fouché; or the
block's territory owner is an ally with a non-zero per-region counter (`leader + 0x125E` / `+0x12DE`, indexed by
`ally*0x3776 + WData+4`); else `seen2[fy*fog_xs + fx] & ally_mask`. Pure read equivalent: the same formula on
the arrays. Seen now: `WorldData::is_seen` (same arguments) `0x006B55C0`; `WorldData::is_really_seen`
`0x006B42C0` is the same test written against `worldc` (no `this`).

## (b) Event sources

| Event | Hook (map name, VA) | Object and owner | Notes | Rate (estimate) |
|---|---|---|---|---|
| under attack | `Object::take_damage` `0x00652020` (the only body of vtable `+0x16C` in the unit, building and wall tables; `ret 0x24`) | victim = `ECX` (`+9` who, `+0xA` o); attacker o = **7th** stack arg (`[esp+0x1C]` on entry), attacker who = **8th** (`[esp+0x20]`); arg 1 whole damage, arg 2 sixteenths | returns 0 at once for a dead victim (`flags & 1`); attrition passes attacker -1/-1 (`Unit::suffer_attrition` `0x005E1BB9..`). A hit from a non-enemy declares war (`Leader::action_declare`, line 110). Friendly fire is real: a missed shell (`Ammo::do_damage` `0x00678060`, `Ammo::hit_target` fails) damages what stands where it lands through `Ammo::check_hit` `0x00678D90`, the shooter's own side included (static reading). Run 2026-12-10-001 logged our Farm hit by our own #2010 while our Keeps shot an enemy Scout; since 0.7.10 `events` names a hit whose attacker is the victim's own player "own fire", not an attack. | hot: one call per hit and per splash target; tens to hundreds a second in a battle. Rate-limit per victim (e.g. one event per object per 5 s). |
| unit trained | `Build::train(TypeIndex)` `0x0062F9B0`, onLeave | building = `ECX` (`+9` owner); arg 1 type; return = new unit's id, -1 failed | also runs for free units (`Build::activate`, `Build::process`, `Leader::gain_tech`, `City::assimilate`, `Setup::place_unit` at the start). Queue completion only: `Build::finished(TypeIndex)` `0x00628490` (vtable `+0x1B0`, called only from `Build::do_queue`) returns 1 when done. | low: a few per minute per player |
| building finished | `Build::activate(int, int, int)` `0x00623E20` (vtable `+0x1A8`) | building = `ECX` | construction complete is `activate(0, 1, 1)` from `Wall::do_construct` (`0x0064365D`); captures call `activate(1, 1, 0)` (`Cities::capture_city`); also start cities, scenario creation, bribes. Filter on arg 1 = 0 and the frame > 0. | low |
| research done / age reached | `Leader::gain_tech(TypeIndex, Coord, Coord, int, int)` `0x006DCB60` | leader = `ECX` (player = `(ECX - 0x00E3A390) / 0x6EEC`); arg 1 the tech | ages are techs `CLASSICAL_AGE` 544 .. `INFORMATION_AGE` 550 (`rise.pdb` TypeIndex). Called from `Build::finished` (research done), `Build::queue_up`, `Leader::init` (start techs), scripts and itself (free bonus techs); the `int` overload `0x00471110` is a thunk to it. Current age: leader block `+0xDC ^ 0x62766`. | low |
| citizen idle | poll, no hook | own Citizens (types `0x32`, `0x33`; Scholars `0x34`/`0x35` never go idle: they work inside a University; before 0.7.11 they were counted) | the game's test (`ScenarioFuncSet::find_idle_citizen` `0x009EAD70`, `is_idle` `0x009F9370`): the player's Citizen type, on the map (`UnitData::is_on_map` `0x0046CE30`, vtable `+0xBC`: word `+0x82` bit 15; a Citizen inside a building is not idle), captain and no order: `UnitData +0xDC` == 0, or the first order's type (vtable `+0x10`) == 0. `Unit::do_idle` (vtable `+0x184`) runs every frame for every idle unit (too hot to hook). Read, do not call `UnitData::order_type` (it writes `+0xCC..+0xD4`). | poll once a second |
| unit lost, building lost | `Object::die(char, int, float)` `0x00647080` (`Unit::die` `0x0060EDA0` and `Wall::die` `0x0063F6C0`, vtable `+0x158` in unit and building tables, are one-line jumps to it) | victim = `ECX` | the death path of `take_damage`, disband, sabotage, fuel, defeat, nukes and others (17 calls through `+0x158` in the object code, 28 code references to `Object::die` itself). Each soldier of a squad dies on its own: count per squad. Ownership changes do not die: they go through `swap_team` (next row). `die` calls `close` (vtable `+0x150`). | moderate in battles (a few a second), else rare |
| converted or captured | `Unit::swap_team(int)` `0x006118D0`, `Build::swap_team(int)` `0x00628210` (vtable `+0x94`) | object = `ECX` (old owner `+9` before), arg 1 new owner; returns the new id | conversions, bribes, captured buildings | rare |
| city captured or lost | `Cities::capture_city(int, int, int)` `0x00733380` (thiscall) | arg 1 the capturer, arg 2 the city's index in the old owner's list (`[0x00C09970 + old*0x1C][i]`), arg 3 the old owner | evidence: it posts "City of X captured." when arg 1 is the local player and "... lost." when arg 3 is (`0x00733380` lines 472-520). Also called by assimilation, bribes, defeat and the scenario functions `switch_teams` / `switch_building_type`. | rare |
| enemy spotted | poll, no hook | other players' objects | each second, for every live object of another player, `is_seen(P, 0)` (slot `+0x48`); an object that turns from unseen to seen is "spotted". Vision is repainted by `Object::update_seen` / `GameDaemon::update_all_seen` per move, far too hot to hook. | poll once a second; cost = objects x 1 vcall |
| resources low, at the cap | poll, no hook | own leader | block `[leader+0x6EB8]`: treasury `+0x00+4r ^ 0x8221`, commerce cap `(+0x30+4r ^ 0x1281) >> 4`, "at the cap" flag `+0x4C+4r ^ 0x8932`, rate x16 `+0x64+4r ^ 0x872` (Atlas `players.html`) | poll once a second |

Hooks fire for every player and for computer players; filter by owner for In sight.

## (c) Computer players' lines in the debug output

**The computer players write nothing of their own to the debug output.** Census: every function that calls
`OutputDebugStringW`/`A` (99 functions, `ron.py grep OutputDebugString`); their classes are the network and lobby
code, the script compiler and lexer (`Compiler`, `Lexer`, `OpCode`, ...), `ScriptGameInterface` (script errors and
`print`), `StringUtilFuncSet`, the art loaders, `ConsoleWin`, `CommandManager`, `SyncLogger`, `Telemetry` and
`Log` (every game-log line). None is an AI class (`Leader` planners, `Army`, `Unit::think`). The game log's 36
categories (Atlas `logs.html`) have none for the computer either.

What could still give plans away, and what to hide on In sight:

- `COMMANDMANAGER` game-log lines (`Log::say` with category 3, e.g. "process_attack", "process_queue_up type num",
  "process_move_to"): every machine logs every player's commands. Shown only when that category's level is
  raised; on In sight hide them (they name other humans' orders; computer players send no commands).
- `SyncLogger` lines (memory only, `SyncLogger::logToMemory`) go to `SyncLog *.txt`, not the debug output.
- Script output (`print`, compile errors) comes from scenario and CtW scripts, which may steer computer sides;
  prefix "Script" / the script's own text. Hide on In sight unless the agent's own.

## (d) Script functions on In sight

Table: `docs/research/script-functions-sight.tsv` (CRLF, tab-separated, one row per registered function, 873
rows). Columns: `index` (registration order within its set), `set`, `name`, `returns`, `player_args`
(1-based positions of `int who*`/`whom` parameters), `object_args` (positions of `*_o` parameters, with the
position of the owner argument before them), `tile_args` (`x,y` pairs), `class`, `rule` (the rule that
classified it), `params` (as registered). Source: the registration census
`decomp/ron-ee-6674863f/census/script-functions.tsv` (read from the machine code of the five `init_funcs`) and
`script-functions-mp.tsv` (which handlers send commands or touch the interface). The script engine passes
players 1-based (`ScenarioFuncSet::is_seen` uses `who - 1`).

Classes (counts): `pure` 31 (string, math, array, trigger utilities), `shared` 53 (age, score, name, nation,
defeated, game settings, the clock), `own-only` 246 (reads: player args must be the agent's own, objects own or
seen, tiles explored), `own-relation` 21 (two or more players, e.g. `have_war`, `was_attacked`, `is_seen`: one
must be the agent), `reveals` 7 (`set_explored` x2, `set_explored_show_buildings`, `add_reveal_point`,
`set_seen`, `show_all_map_enable`, `add_visibility`), `changes-game` 320 (orders, creation, resources, rules,
diplomacy, pings and chat), `interface` 133 (camera, mouse, messages, menus, selection), `script-state` 62
(groups, timers, objectives, files, CtW values). None unclassified. The classes come from name rules, written
in the `rule` column so a row can be audited; the rules are conservative (a name that might change the game
is `changes-game`). Not checked per function: whether an `own-only` read with no player argument (e.g.
`find_city_owner(name)`) can name a hidden object; the builder should also apply the object and tile limits to
the **results** (ids and positions returned).

## Live probes (main session, Task 4 step 4)

Solo battle, 60 s of play with fighting, `count` on each:

1. `Object::take_damage` `0x00652020`: calls per minute; also log `ECX+9/+0xA` and `[esp+0x1C]/[esp+0x20]` for
   five calls to confirm victim and attacker.
2. `Object::die` `0x00647080`, `Build::train` `0x0062F9B0` (retval), `Build::activate` `0x00623E20` (arg 1),
   `Leader::gain_tech` `0x006DCB60` (arg 1), `Cities::capture_city` `0x00733380`, `Unit::swap_team`
   `0x006118D0`: counts.
3. Sight: for one enemy unit at the edge of the agent's vision, call vtable `+0x48` with `(me, 0)` every second
   while it walks in and out; compare with the picture. For one explored-but-unseen enemy building compare
   `+0x48` (expect 1) with `+0x17C` (expect 0).
4. Explored: `WorldData::was_seen(&fx, &fy, me)` on a tile in the black and one in the grey.
5. Type names: read the `String` at `TypeData +0xB0` for `0x32`, `0x220`, `0x19E` (see `orders.md`).
