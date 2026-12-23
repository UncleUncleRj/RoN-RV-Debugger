# Orders: issuing the game's own player commands from code

Research for `order` (spec `docs/wire-play.md`, "Orders"). Static only: `riseofnations.exe` EE build
`0x6674863F`, names from `sbl\rise_z.map` / `rise.pdb`, code from the whole-exe pseudocode and the machine code
(`ron.py pseudo|dis|xref|refs`). Every layout below was read from the `CommandManager::issue_*` disassembly and
checked against the receiving `CommandPackage::process_*` (two ways) unless marked otherwise. Facts that need the
running game are listed under "Live probes" with the exact probe.

## The path in one paragraph

The interface calls a `GroupOut::issue_*` wrapper with `this` = the selection (`SelectGroup`,
`[0x00E8D444] + [console+0x2A0] * 0x9F0`). The wrapper checks the replay flag, does interface work (feedback
lines, sounds, scenario-editor bookkeeping) and calls `CommandManager::issue_*(GroupOut const *, ...)`. That
function asks `CommandManager::check_accept_issue`, then `CommandPackage::add_group(group)` and
`CommandPackage::add_command(bytes, len)` on the local package at `0x00E8FF88`. Nothing else in the
`CommandManager::issue_*` functions reads the group: each pushes `[ebp+8]` straight to `add_group` (verified
in the disassembly of all 15 used below). **So the tool calls `CommandManager::issue_*` directly with a group
of its own and never touches the selection.**

## Calling convention (all `CommandManager::issue_*` used here)

- Declared `__thiscall` (`QAE`), but the body never reads `ECX`: it loads `ecx, 0xE8FF60` (command_manager) and
  `ecx, 0xE8FF88` (the package) itself. Callee pops (`ret N` below). Frida: `NativeFunction(addr, 'void',
  [...], 'thiscall')` with `this` = `ptr(0x00E8FF60)`.
- First stack argument: `GroupOut const *` (our buffer). `Coord` is a 4-byte class (`Coord::value`, int) passed
  by value: **plain world units, 192 per tile** (tile centre = `t * 192 + 96`). Only objects' stored positions
  (`SubObjectData::x_internal/y_internal`, `+0x10/+0x14`) are XORed with `0x63637`. Evidence: the minimap's
  move (`WorldMap::on_right_up`) passes mouse coordinates it has sign-tested (`js` at `0x008C7168`) and XORs
  object positions before `MessageWin::add_event` (`0x008C7574`); `Build::finished` XOR-decodes the
  building's position before passing it as `Coord` to `Leader::gain_tech` (pseudocode line 131).
- `QueuePos` (enum, `rise.pdb`): 0 `QUEUE_FIRST`, 1 `QUEUE_LAST` (shift: add to the end), 2 `QUEUE_NEW`
  (replace). A plain right-click passes 2 (replace); with the queue modifier held it passes 1 (0 with Alt too):
  `Console::execute_at_cursor` sets `[ebp-0x38]` = flag ? (Alt ^ 1) : 2 at `0x007C678D..0x007C679C` and pushes it
  as `q` (`0x007C765D`). Repair passes 2. (Corrected 2026-12-02: this line said the shift state.)
- `OrderIndex` (enum, 29 values): 0 NONE, 1 MOVE_TO, 2 ATTACK_TO, 3 EXPLORE_TO, 4 FLEE_TO, 5 PATROL, 6 BUILD_AT,
  7 GATHER, 10 ATTACK, 11 FOLLOW, 12 GUARD, 13 REPAIR, 26 GARRISON (full list: `pdb_types.py enum OrderIndex`).

## Per verb

Bytes are the command as written into the package (offset: field). "len" is what `add_command` is given and
what `process_*` returns. All `issue_*` below call `check_accept_issue` first and `add_group` before
`add_command` (except unqueue, which has no group).

| Verb | Function (map name, VA) | Args after the group | `ret` | Command bytes | len | Receiver |
|---|---|---|---|---|---|---|
| move | `CommandManager::issue_move_to` `0x00941720` | `Coord x, Coord y, QueuePos q, int a, int b, OrderIndex ord, int form, int form_mod, int e` | `0x28` | 0:`07` 1:x 5:y 9:a 13:b 17:ord(byte) 18:q(byte) 19:form(byte) 20:form_mod(byte) 21:e(byte) | 0x16 | `process_move_to` `0x009497C0` -> `Group::action_move_to` |
| attack (object) | `CommandManager::issue_attack` `0x009415E0` | `int ox, int whom, int exclude, QueuePos q` | `0x14` | 0:`04` 1:ox 5:whom 9:exclude 13:q(dword) | 0x11 | `process_attack` `0x00949C30` -> `Group::action_attack(ox, whom, 1, q, exclude)` |
| attack-move (tile) | `issue_move_to` with `ord = 2` (ATTACK_TO) | as move | | as move | 0x16 | as move |
| siege attack | `CommandManager::issue_siege_attack` `0x00941650` | `int ox, int whom, QueuePos q` | `0x10` | 0:`05` 1:ox 5:whom 9:q(dword) | 0xD | `process_siege_attack` `0x00949AE0` |
| patrol | `CommandManager::issue_patrol` `0x00941800` | `Coord x, Coord y, QueuePos q` | `0x10` | 0:`0A` 1:x 5:y 9:q(byte) | 0xA | `process_patrol` `0x00949380` ("to_x to_y queued") |
| guard | `CommandManager::issue_guard` `0x00941ED0` | `int ox, int whom, QueuePos q` | `0x10` | 0:`1F` 1:ox 5:whom 9:q(dword) | 0xD | `process_guard` `0x009478A0` ("ox whom queued") |
| halt | `CommandManager::issue_halt` `0x009418D0` | none | `4` | 0:`0C` | 1 | `process_halt` `0x00949140` |
| stance | `CommandManager::issue_stance` `0x00941530` | `int stance` | `8` | 0:`02` 1:stance | 5 | `process_stance` `0x00949ED0` -> `Group::action_stance` |
| gather | `CommandManager::issue_gather` `0x00941A20` | `int ox, QueuePos q` | `0xC` | 0:`13` 1:ox 5:q(dword) | 9 | `process_gather` `0x009488B0` ("ox queued") |
| build | `CommandManager::issue_build` `0x00941C30` | `Coord x1, Coord y1, Coord x2, Coord y2, TypeIndex t, QueuePos q` | `0x1C` | 0:`19` 1:x1 5:y1 9:x2 13:y2 17:t 21:q | 0x19 | `process_build` `0x00948110` -> `Group::action_build(x1,y1,x2,y2,t,q)` |
| repair | `CommandManager::issue_swarm_around` `0x009416B0` with `ord = 13` (REPAIR), `q = 2` | `int ox, int whom, QueuePos q, OrderIndex ord` | `0x14` | 0:`06` 1:ox 5:whom 9:q 13:ord | 0x11 | `process_swarm_around` `0x00949970` |
| train / research | `CommandManager::issue_queue_up` `0x00941BE0` (group of buildings) | `TypeIndex t, int num` | `0xC` | 0:`18` 1:t 5:num | 9 | `process_queue_up` `0x00948230` ("type num") -> `Group::action_queue_up(t, num)` |
| unqueue | `CommandManager::issue_unqueue(WallOut const *, int)` `0x00942C40` (`BuildOut::issue_unqueue(int)` `0x00629E70` is the same, with the building as `this`) | first arg is the **building object pointer**, not a group; `int slot` | `8` | 0:`30` 1:who(dword) 5:o(dword) 9:slot 13:uid(word) | 0xF | `process_unqueue` `0x009466F0` -> `Build::action_unqueue(slot)` |
| rally | `CommandManager::issue_gather_point` `0x00941B20` (group of buildings) | `Coord x, Coord y, int action, int add_to_end` | `0x14` | 0:`16` 1:x 5:y 9:action 13:add_to_end | 0x11 | `process_gather_point` `0x00948510` ("x y action add_to_end") |
| garrison | `CommandManager::issue_garrison` `0x00941A70` | `int ox, int whom, QueuePos q` | `0x10` | 0:`14` 1:ox 5:whom 9:q(dword) | 0xD | `process_garrison` `0x00948760` ("ox whom queued") |
| eject | `CommandManager::issue_eject_all` `0x00941CA0` (group of buildings) | `int back_to_work, int who, int eject_o, int eject_who` | `0x14` | 0:`1A` 1:back_to_work 5:who 9:eject_o 13:eject_who | 0x11 | `process_eject_all` `0x00947FE0` |

Field notes, each with its evidence:

- **move**: the interface sends `a = b = 0`, `form = Console::drag_form` (`+0x2E0`) or -1, `form_mod =
  Console::drag_form_mod` (`+0x2E4`) or -1, `e = 0`, `ord` 1 (move) or 2 (attack-move): calls at
  `0x007C7672`, `0x007C7819` (Console::execute_at_cursor) and `0x008C769E` / `0x008C76C4`
  (WorldMap::on_right_up, `ord` 2 when the modifier is held). Use `a=0, b=0, form=-1, form_mod=-1, e=0`.
  `form` and `form_mod` are stored as single bytes. `Group::action_move_to` just calls
  `Group::action_move_near(x, y, 0, q, ...)`.
- **attack**: `ox` = target id, `whom` = target's player. `CommandManager::issue_attack` returns without a
  command when either is negative (`js` at `0x009415F1`/`0x009415F8`); `process_attack` acts only while the
  target is alive (`flags & 1`) or either is negative. `exclude` (cmd+9) is a mask of members that do not
  attack: bit 1 units with attribute `0x3A`, bit 2 special units (`UnitData::is_special`), bit 4 those for which
  vtable `+0x10C` answers (Group::action_attack lines 339-361). The interface passes 0 (`0x007C71F7`).
  Re-read 2026-12-02 (live run 2026-12-02-009: an attack on player 3 was sent, the package grew, and no unit kept
  an order): the layout holds, two ways. `issue_attack` stores `[ebp+0xC]` at cmd+1, `[ebp+0x10]` at +5, `[ebp+0x14]`
  at +9, `[ebp+0x18]` at +0xD (`0x00941608..0x0094161F`); `process_attack` logs them as
  `logToMemory<int&,int&,int&,QueuePos&,int&>` (+1, +5, +9, +0xD, frame) and calls
  `Group::action_attack(ox, whom, 1, [+0xD], [+9])` (`0x00949D56..0x00949D70`). What the direct call skips is the
  interface's test before it (`Console::execute_at_cursor`, LAB `0x007C9D0A`): it sends the attack only when
  `LeaderData::is_enemy` (either side's `diplos` word is 0, war) and the target's `is_seen` (vtable `+0x48`) are
  true; an unseen enemy becomes a `GroupOut::issue_move_to` with feedback. The tool now refuses an attack on a
  non-enemy or on a target your player does not see (hypothesis for the live miss: player 3 an ally or not in
  sight; needs the live re-run).
- **siege attack**, **guard**, **garrison**: `ox, whom` = the target building / unit and its player, as the log
  strings of `process_*` name them ("ox: %d whom: %d queued: %d").
- **stance**: an index within the group's stance type (`GroupData::get_stance_type`): Combat 0..5
  (`CombatStanceIndex`: AGGRESSIVE, DEFENSIVE, STAND_GROUND, RAID, RAZE, HOLD_FIRE), Worker 0..3
  (`WorkerStanceIndex`: GATHER, BUILD_AND_GATHER, BUILD, STAND), caster/packer 0..1; -1 = next, -2 = previous
  (`Group::action_stance` `0x0070D440`). `Options::do_stance` (`0x00721480`) builds the same 5 bytes by hand.
- **gather**: `ox` is an object of the group's **own** player (`GroupOut::issue_gather` looks it up in
  `objects[group.who]`): the farm, camp, mine or other gathering building. The stock wrapper adds the "Building is
  FULL." check (`BuildData::num_gatherers(0, 0)` against the building's own `BuildData::gather_max`, `+0x80`, a
  signed byte, `0x0070AACD..0x0070AAE8`; corrected 2026-12-02, it said the type's); the direct call skips it (the agent
  should check it itself and say so).
- **repair**: no stock code sends command `0x10` (`process_repair` `0x00948CB0` exists; census: none of the 101
  callers of `add_command` stores `0x10` as a command byte; `Group::action_repair` is called only by
  `process_repair`, itself and `ScenarioData::issue_order`). The interface's repair (Options::picked_spot,
  `0x00722FBA..0x00722FD0`) sends **swarm around** with `q = 2, ord = 13 (REPAIR)`; the right-click path
  (`Console::execute_at_cursor`, LAB `0x007C7A16`) is the same function. Before it, the interface refuses a
  building in non-allied territory ("Cannot repair buildings in enemy territory", `WorldData::get_who` +
  `LeaderData::is_ally`).
- **build**: for a single building `x2 = x1, y2 = y1` (Group::action_build copies arg 1/2 into 3/4 in its
  `type_avail == 4` branch); walls use the two ends. `Options::picked_spot` passes its own four Coord arguments
  (`0x007223F6..0x00722402`). Site legality: `BuildTypeData::blocked_site(Coord, Coord, int, int, int *)`
  `0x00636A50` (already in `devtools/rondbg/tiles.py`). `Group::action_build` refuses at execution when the city limit is
  reached and puts feedback only on the local player's screen. Only Citizens build: `Group::action_swarm_around`
  `0x0070FBE0` (action 6) splits off every unit of a type other than `0x32`/`0x33` (unless it holds units or can
  cast a spell there) and only moves it to the site (a `GroupMoveOrder`; run 2026-12-10-002, a Rifleman). Since
  0.7.11 `order build` sends only Citizens and refuses when none is named.
- **build at a site** (`order build` with `target`, and `repair` on an unfinished building): a click on an
  unfinished building with Citizens selected sends **swarm around** with `q = 2, ord = 6` (BUILD_AT)
  (`Options::picked_spot` `0x00722E56`, `Console::execute_at_cursor` `0x007C7A14`); on a finished one `ord = 13`.
  Finished is `WallData::is_active` (flags `+0x8 & 4`). `Unit::do_repair` `0x005EE420` ends an `ord = 13` order on a
  building that is not active. The click was read from the code; a site joined this way is not yet run.
  `order.order` allows your own or an ally's building (diplos 2 both ways) and Citizens only.
- **train / research**: same command; `t` is a unit type for training and a technology for research (one
  numbering, `TypeIndex`). The stock wrapper `GroupOut::issue_queue_up` (`0x00708C90`) checks, in order:
  replay; `t == -1`; `TypeData::can_pay_cost` (vtable `+0x84`, `this` = `[0x00E85DDC][t]`, args `(who, -1, -1, 1)`;
  0 -> `LeaderOut::warn_resources`, refused); for a tech being researched
  (`LeaderData::researching(TypeIndex,int,int,int)` `0x006DB510`, which scans only the player's building queues)
  refused with feedback; then counts the group's
  buildings with `BuildData::can_queue(TypeIndex)` `0x0062DA00` and sends only if one can (plus a University
  scholar limit). Call those checks before `CommandManager::issue_queue_up` to refuse with a reason.
  `can_queue` leaves its reason in the global `BuildData::queue_fail` (`0x00CAB3A4`): 5 = cannot pay
  (`can_pay`), then `could_queue` `0x0062DA50`: 1 = the building does not make it (`can_make`, vtable `+0x198`),
  2 = the queue is full (or, at a University, more than 7 Scholars inside and queued: kinds `0x34`/`0x35`). `BuildData::can_make`
  `0x0062DB10` first asks vtable `+0x4C` (`WallData::is_active` `0x00472350`: byte `+8` bit 4) and refuses a
  building still under construction, so a construction site reads as code 1. Since 0.7.10 a refusal names, per
  building, "still being built" or the code's reason (`orders.queue_detail`). For a tech `can_make` also refuses
  one the leader already has (`LeaderData::has_tech(TypeIndex)` `0x006E0C80`: bit `t` of the leader's `+0x6C18`),
  again code 1; the interface never offers such a button, so the stock wrapper does not ask. Since 0.7.11 the
  research job asks `has_tech` first (refusal `researched`), and the line names the Library line's next level from
  the leader block's line counters, in the name the game shows in the player's age (`techlines.py`; run
  2026-12-10-002: The Art of War came with an Industrial start and read "does not make").
  `LeaderData::type_avail(TypeIndex, int)` `0x006E33A0` answers 4 when the type is available (Atlas `ai.html`).
- **unqueue**: `process_unqueue` acts only while the building is alive and its `uid` (`+0x30`) still matches;
  it does **not** check who sent it. `slot` is the queue position (negative -> 0); `Build::action_unqueue`
  `0x00620280`. The `UnitOut` overload (`0x00942CE0`) is for a unit's own queue and always sends slot 0.
- **rally**: the minimap passes `action = 0`, `add_to_end` = the shift state (`0x008C735E`).
- **eject**: the stock button (`Options::do_eject_all` -> `GroupOut::issue_eject_all(0, who)`) sends
  `back_to_work = 0, who = -1, eject_o = -1, eject_who = -1` when `who` is negative or the group's own player;
  log order "who back_to_work eject_o eject_who" = cmd+5, +1, +9, +13. "Back to work" sends 1.

## Wonders and building sites

Read from the code (static; `sitereads.py`); not yet run.

- **Unfinished wonders**: `unbuilt_wonders` `0x00E39C00`, `0x1C` a player: `+4` count, `+0x10` entries, 4 bytes each
  (int16 object id, -1 none; int8 owner). `StatWin::setup_entries` `0x007ED7B0`, page 8 (WONDERS), lists every
  player's with no sight test, another player's only when started (object `+8 & 2`, `WallData::is_started`), as
  `100 * [+0x48] / construct_time(0)` (vtable `+0x18C`, `BuildData::construct_time` `0x0062D5C0`). Types `0x20E` to
  `0x21E`.
- **Finished wonders**: the word at `Game + 0x618 + 4 * (type - 0x20E)`, bit 0 (`Wonder::init`, `Game::clear`);
  whose: `LeaderData::has_wonder(type)` `0x006EBC10`, bit 0.
- **Completing one** (`Build::activate` `0x00623E20`) disbands every other unfinished building of the type, of all
  players, the price paid back (`Object::disband(1)`); `disband` of one's own site pays back the part not built.
- **Builders**: each pass `Wall::do_construct` `0x006434D0` divides a builder's share by (byte `+0x64` + 1) and
  counts it up, so n builders work at `1 + 1/2 + ... + 1/n`.

## A unit's order list

Read from the code (static; `unitorders.py`); not yet run.

- **The list** (`UnitData +0xC8` `OrderList`): `+0xD8` length, `+0xDC` head node; node `+0` next, `+4` prev, `+8`
  `UnitOrder *`. A ring: `LinkListBase::add` `0x0046D5A0` makes the new node the head, behind `head->prev`, which is
  the order under way; the walk goes on through prev and ends at the head (`UnitData::get_action` `0x00608450`).
- **The way to the work** is its own order: `Unit::do_gather` puts a `MoveOrder` in front of its `GatherOrder`
  (`add_move_order` at `0x005EF45D`, not appended). `get_action` skips move orders (`UnitOrder::is_move`, vtable
  `+0x14`) whose flags (order `+4`) lack bit `0x4`, and `CHANGE_FORM`, unless it is the last one.
- **Kinds**: `get_type` (vtable `+0x10`) returns the `OrderIndex`; each class has its own vtable for `UnitOrder`
  (`unitorders.ORDERS`, `0x00B47628` to `0x00B4A12C`). The list holds the `UnitOrder`, a virtual base at the end of
  the object: the object starts `sizeof - 8` before it (Build `0x18`, Gather `0x2C`, Move `0x54`).
- **Target** (`TargetOrder`): `+8` ox (-1 none), `+0xC` whom (leader index). **Points**, world units, not xored:
  `MoveOrder +4/+8`, `AttackGroundOrder +4/+8`, `GuardOrder +0x1C/+0x20`.
- **Inside**: `UnitData +0x82` (-1, bit 15, on the map) and `+0xB4` (the leader) name the object before the unit in
  the container's chain: the container itself only for the first unit in, the unit put in before it for a later one
  (`Object::insert_inside` `0x00647E90`). `ObjectData::get_inside` `0x00651A80` follows them while the object is a
  unit that is itself inside, to the outermost container (`unitorders`, `come-out`). Citizens in an
  Oil Platform and Scholars in a University count as gathering by being inside (`BuildData::num_gatherers`
  `0x00630450`). What a building gathers: `BuildTypeData::get_good` `0x0063BD50` (types `0x1A1` to `0x1A6`); its
  room: `BuildData::gather_max` `+0x80`.
- **A type's line**: `TypeData +0x3C` `from`, the type before it.

## Building a group without the selection

Our own buffer, `0x9D4` bytes (`Group`), zeroed. `CommandPackage::add_group` (`0x0094BB60`) reads only these
fields (pseudocode and disassembly agree: `movzx ecx, byte [eax+0x4A]`, `lea ebx, [eax+0x8CC]`, the loop bound
`[eax+0xC]`):

| Offset | Field (`GroupData`, rise.pdb) | Write |
|---|---|---|
| `+0x0C` | `num` | member count, at most 128 (`0x80`; the id array is `short[0x80]`) |
| `+0x4A` | `who` (byte) | the agent's player (must equal the sender's seat, below) |
| `+0x8CC` | `list` (`short[128]`) | object ids (`SubObjectData::o`, `+0x0A`) |

Optional for a well-formed object: `+0x00` vtable `Group::vftable` `0x00B47C34`, `+0x04` id -1, `+0x08` army
-1, `+0x49` kind (units and buildings never mix). Nothing in `add_group` or the `CommandManager::issue_*`
functions reads them.

What `add_group` does with the list, per id (`objects[who]`, `[0x00C0AB84 + who*0x1C][id]`):

1. skipped unless alive (`flags +0x08 & 1`);
2. a unit (vtable `+0x18` `is_unit`) with `id >= objects.unit_mark[who]` (`objects+0x15C + 4*who`) raises
   `Error::report("CommandPackage::add_group-- o >= objects.unit_mark[who]", level 2)`: a dialog at the default
   Dialog Error Level. **Filter such ids out first.**
3. a unit that is not a squad captain (vtable `+0xE8` `is_captain`; `UnitData::is_captain` reads bit 15 of
   `+0x8E`) is skipped: a captain stands for his squad. Map soldiers to their captain first
   (`UnitData::get_captain`, vtable `+0xE4`) and de-duplicate.
4. zero valid ids: `Error::report("add_group called with 0 valid units", level 1)` (below the default dialog
   level, so no dialog), returns 0, no command.

Written to the package: `[00][count][who]` + `count` shorts = **3 + 2n bytes** (the unique ids go only into the
local `CommandPackage::last_uids_sent` `0x00CBFFB0`, never into the package). If `who` and the ids equal the
last group sent (`last_who_sent` `0x00C06354`, `last_num_sent` `0x00CAE5FB`, `last_objects_sent`
`0x00CBFEB0`, uids alike), it writes `[00][00][who]` (3 bytes), "repeat". The receiver
(`process_group` `0x0094A0C0`) returns `count*2 + 3`, confirming 2 bytes per id. **The Atlas said 4 bytes per
leader and "128 single units take 515 bytes"; that is wrong** (128 ids take 259 bytes): corrected on the
Atlas in this task.

**The engine's own guard:** `process_group` builds the group only when `cmd+2` (who) equals the sender's seat
(`game[0x77 + play*0x8C]`, `play` = package `+4`; in solo `play = console+0x2A0`). Otherwise it calls
`LeaderData::is_team` (result unused) and skips, leaving the package's current group (`+0x0C`) unchanged, so the
order that follows falls on whatever group was current before. Commands can therefore only move the sender's own
units; `army --who N` (another seat) cannot be done with commands, only with script functions (as the spec says).
The tool must never send a group for another player: the following order would act on a stale group.

## Names to indices

- **Types** (units, buildings, techs, resources, ages: one numbering, `TypeIndex`, 806 types): `types` at
  `0x00E85DC8`; count `+0x08` (`0x00E85DD0`), `Type **` list `+0x14` (`0x00E85DDC`); each `TypeData +0x04` =
  its index, `+0xB0` = `type_name` (`String`), the internal name compared by `Types::get_type_index(String
  const &, int)` `0x00668F30`. Read the list once per game (no call): `get_type_index` raises an
  `Error::report` "Type : X does not exist." for an unknown name. The internal names of the enum are in
  `rise.pdb` (`pdb_types.py enum TypeIndex`: `PEASANTS` 0x32, the Citizen; `CLASSICAL_AGE`..`INFORMATION_AGE`
  544..550); the strings at `+0xB0` are the data files' names (needs a live probe). Display names:
  `Type::lookup_display_name` `0x006677F0`.
- Ranges (Atlas `objects.html#types`): resources 0..5, units `0x32..0x19D`, buildings `0x19E..0x21E`, techs and
  ages above. `TypeData` vtable `+0x0C` is_unit_type, `+0x14` is_build_type.
- **Objects**: ids are `SubObjectData::o` (`+0x0A`, short) in `objects[who]`; buildings have ids from 2000
  (`devtools/rondbg/tiles.py`).

## `check_accept_issue`

`CommandManager::check_accept_issue` `0x00940A70`, `__fastcall`/thiscall, `ECX` = `command_manager`
(`0x00E8FF60`), no arguments, returns int 1 = may issue, 0 = not. Returns 0 when
`CommandManager::use_mp_playback` (`+0x15264`, byte) is set; otherwise 1 when not a replay (`game+0x820 &
0x10` clear) and either single player (`game+0x820 & 4` clear), the scenario editor (`game+0x821 & 8`), or in
multiplayer all of: no network library or its connection object (`[netsys+0x28]`) absent or its virtual `+0x10`
false; `Player::is_active_connection()`; and `turn_control+0x10 & 1` clear or `game+0x20 & 0x40` set. Every
`issue_*` asks it; calling it first only gives a reason before building bytes.

## How a refused or dropped command shows

Nothing is returned (every `issue_*` is `void`) and nothing is shown. Detect by the package's byte count, the
short at `0x00E8FF98` (`CommandPackage::size`, `+0x10`):

| Where | What happens | Visible as |
|---|---|---|
| `check_accept_issue` = 0 | no group, no command | size unchanged |
| `add_group` = 0 (no valid id, or 3+2n would pass 0x200) | no command | size unchanged |
| `add_command` = 0 (would pass 0x200) | the group bytes stay, the command is gone | size grew by the group only |
| at execution | `process_*` / `Group::action_*` decide (dead target, unit cannot do it, city limit...) | read the units' order afterwards: `UnitData +0xC8` `OrderList`, its `LinkListBase` at `+0xCC`: `length` `+0xD8` (0 = no order, idle), `head_node` `+0xDC`, a node's `data` (`UnitOrder *`) at `+0x8` (`RecycledOrderNode`: `+0` next, `+4` prev); the order's class by its vtable (the map's `*Order::`vftable'`; its vtable `+0x10` returns `OrderIndex`, a call); a building's queue count `BuildData::queued` `+0x82` |

Do not call `UnitData::order_type` (`0x00616E80`) to read it: it writes cache fields `+0xCC/+0xD0/+0xD4` of the
unit (pure reads are enough, as above).

## The 0x200 limit and splitting

`CommandPackage` (`rise.pdb`): `+0x00` stamp, `+0x04` play, `+0x08` valid, `+0x0C` group, `+0x10` size
(short), `+0x12` data `[0x200]`, `+0x214` padding (`Random`). `add_command` refuses when `size + len > 0x200`;
`add_group` when `size + 3 + 2n > 0x200`. In multiplayer (`game+0x820 & 4`) each `add_group`/`add_command` adds
0..2 random padding bytes after its bytes (the package's own `Random` at `+0x214`, seeded by `clear` from
`game+0x10`), and `process_all` skips the same amounts and XORs the data with a key from `game+0x10`: so **only
write through `add_group`/`add_command`**, never into the buffer. Budget per order: `(3 + 2n + 2) + (len + 2)`
bytes; the largest single order (128 leaders + build) is 3+256+25+4 = 288 bytes. Split rule: if `size + budget >
0x200`, keep the rest for the next turn (solo: the package is emptied every `Game::loop` pass; multiplayer: by
`send_local_package` at each turn). The person's own clicks share the same package.

## Where in the loop

`Game::loop` (`0x00591570`): `NetDaemon::process_all` -> `TurnControl::do_frame` -> (frame due)
`Game::do_frame` -> `Game::loop_render`. `TurnControl::do_frame` -> `do_frame_solo` (`0x009556A0`) calls
`CommandManager::process_turn` **before** its frame-due test, every pass; in solo `process_turn`
(`0x0093EF10`) runs the local package at once when its size is not 0 (stamp + 1, play = `console+0x2A0`,
`CommandPackage::process_all`). So an order added at `Game::loop` entry (the pump) runs in that same pass's
`process_turn`, before that pass's simulation frame, also while the game is paused (pause stops frames, not
`process_turn`; needs the probe below). Multiplayer: `do_frame_multi` -> `process_turn` sends the package with
`send_local_package` (`0x00940120`) at its turn and every machine runs it when that turn's packages are all in
(Atlas `sync.html#turns`). Issuing at loop entry is right: the same thread, between frames, as the interface.
Only the scenario editor (`game+0x821 & 8`) runs `process_turn` inside `add_command`.

## Search bounds

- `issue_*` list: every `issue_` symbol in `rise_z.map` (182 functions matched `issue`); no `issue_repair`.
- Command-byte census: all 101 functions that call `CommandPackage::add_command` (`ron.py xref 0x0094BAE0`),
  disassembled, searched for a byte store `0x10` into `[ebp/esp +- x]`: none.
- `add_group` field reads: its whole disassembly (304 instructions).

## Live probes (main session)

1. **move one unit, selection unchanged** (Task 2 step 4): solo battle; pick own unit id `o` (a captain);
   allocate 0x9D4 zero bytes `g`; `g+0x0C = 1`, `g+0x4A = me`, `g+0x8CC = o` (short); read short `0x00E8FF98`;
   call `CommandManager::issue_move_to` `0x00941720` (thiscall, this `0x00E8FF60`, args `g, X, Y, 1, 0, 0, 1,
   -1, -1, 0` with `X/Y = tile*192+96`); expect the size to grow by 3+2+0x16 (=27) or 3+0x16 (repeat) before the
   next pass and fall to 0 after it; the unit's order type `1` (MOVE_TO); the unit walks; `SelectGroup` at
   `[0x00E8D444] + [console+0x2A0]*0x9F0` unchanged (`+0x0C` count and `+0x8CC` ids).
2. **Coord units**: in the same probe, confirm the unit stops on tile (X/192, Y/192) (proves plain world units).
3. **Type names**: read `[[0x00E85DDC] + 4*0x32] + 0xB0` (String) and two more (a tech, a building): the
   strings the names map uses.
4. **train**: `issue_queue_up(g_building, t_citizen, 1)` with a Town Center group: queue count `+0x82` + 1.
5. **paused**: issue `halt` while paused; check the order list changes before resume.
6. **repair**: damage own building (`damage_object` script), send swarm-around `ord=13, q=2` with a citizen:
   the citizen's order becomes REPAIR (13).
