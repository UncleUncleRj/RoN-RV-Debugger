# Wire: the unit and building commands it lacks (2026-12-09)

For Play-by-Wire (`docs/wire-play.md`). Static reading of the stock exe (0x6674863F) with `ron.py` (pseudocode,
disassembly, xref) and rise.pdb (`pdb_types.py`: `OptionIndex`, 331 codes plus `NUM_OPTIONS`; `UnitMask`). Names are
rise_z.map's. Each line names its evidence: **dis** (machine code), **pseudo** (Ghidra pseudocode), **both**. Nothing
here was run; "Live" marks what a run must confirm. Format of the per-command sections: `orders.md` "Per verb".

## How `Options::exec` (0x007188C0) dispatches

- Entry: returns at once while `game+0x823 & 0x10`; sets `options.rebuild` (+0x90) = 1; returns when the option's
  `disable` (+0xC) is set (dis 0x007188F1..0x00718913).
- **Side command on every press**: when the local selection is units (`+0x49 == 0`, `num != 0`), `gamec+0x20 & 0x10`
  (`GameInfo::flags`) and the selection owner's `leader_flags & 8`, it first sends `GroupOut::issue_unitmask(0x40000,
  1)`: clears `UNIT_AI_CONTROL` on the selection (dis 0x00718919..0x0071895C; `Group::action_unitmask` never sets
  0x40000, pseudo). `Console::execute_at_cursor+0xF5` does the same on a right-click (xref).
- Reads Ctrl/Shift/Alt with `GetKeyState` (0x11/0x10/0x12) for the modifiers (dis 0x0071896E..).
- Codes >= 0x13F (cycle / filter), and the first switch (pseudo line 90: menus, zoom, pause, speed, message scroll,
  resource panels, editor) are handled before the player checks.
- `switchD_00719128_caseD_3` (pseudo line 836): refuses all later codes when `game+0x820 & 0x40` or the local seat's
  `game[0x74 + play*0x8C]` word lacks bit 1 or has 0x100 / 0xD0 (not an active, living player). Then the switch on
  the code (pseudo lines 856-1900).

## Census: every OptionIndex code

"Covered" = Wire presses it today (`QUEUE_CODES`, `SPELL`, BUY/SELL, `INFINITE`, `CITY_GATHER`, `VERB_OF`).
Command codes are the package's first byte (Atlas `sync.html#commands`).

### Player commands (unit and building)

| Code | OptionIndex | `exec` calls | Ends in (command) | Wire |
|---|---|---|---|---|
| 0, 1, 2 | BUILD, BUILD_MILITARY, BUILD_WONDER | `Options::set_mode` (build page), then `picked_spot` | `issue_build` 0x19 | covered |
| 3 | REPAIR | `do_repair` | `issue_swarm_around` 0x06, ord 13 | covered |
| 4 | SPELL | `do_spell` | `issue_spell` 0x17 | covered |
| 6 | GUARD | `do_guard` | `issue_guard` 0x1F | covered |
| 7 | FOLLOW | `do_follow` | `issue_follow` 0x1E | **missing** |
| 8 | PATROL | `do_patrol` | `issue_patrol` 0x0A | covered |
| 9, 10 | MOVE_TO, ATTACK_TO | `do_move_to(9/10)` | `issue_move_to` 0x07 / `issue_attack` 0x04 | covered |
| 11 | EXPLORE_TO | `picked_spot` (units only) | see "explore to" | **missing** |
| 12 | FLEE_TO | `do_move_to(0xC)` | see "flee to" | **missing** |
| 14 | TRANSPORT | `do_transport` | see "transport" | **missing** |
| 15, 16 | DISBAND, DISBAND_ALL | `do_disband(0)`, `do_disband(1)` | `issue_disband` 0x15 | **missing** |
| 17, 18 | STANCE, STANCE_BACK | `do_stance(type)`, `do_stance(-2)` | `issue_stance` 0x02 | covered (`next`/`previous`) |
| 19, 20 | FORM, FORM_BACK | `do_formation(type)`, `do_formation(-3)` | `issue_form` 0x03 | **missing** |
| 21, 22 | LEFT, RIGHT | `do_rotate(angle)` | `issue_form` 0x03 (form -2) | **missing** |
| 23, 24 | ABOUT, ADVANCE | inline (pseudo 1618-1714) | `issue_move_to` 0x07, ord 2 | **missing** (a move with a=1) |
| 25 | HALT | `do_halt` | `issue_halt` 0x0C | covered |
| 26 | GARRISON | `do_garrison` | `issue_garrison` 0x14 | covered |
| 27, 28, 29 | ALARM_PEASANT, ALARM, ALL_CLEAR | `do_alarm` (all three) | alarm 0x1B | **missing** |
| 30 | BACK_TO_WORK | `do_back_to_work` | eject all 0x1A with back_to_work 1 | **missing** (eject with a flag) |
| 31 | EJECT_ALL | `do_eject_all` | `issue_eject_all` 0x1A | covered |
| 32 | DISEMBARK | `do_disembark` | see "disembark" | **missing** |
| 33 | AUTO_EXPLORE | `do_auto_explore(type)` | `issue_unitmask` 0x20, mask 0x100 | **missing** |
| 34 | ATTACK_GROUND | `do_attack_ground` -> `picked_spot` | `issue_attack_ground` 0x09 | **missing** |
| 35 | TRANSFER | `do_transfer` | see "transfer" | **missing** |
| 36 | AIRSTRIKE | `do_airstrike` -> `picked_spot` | `issue_flight` 0x1C | **missing** |
| 37 | AIR_PATROL | `do_air_patrol` -> `picked_spot` | `issue_launch_patrol` 0x0B | **missing** |
| 43 | SCRAMBLE | `scramble_aircraft` | `issue_scramble` 0x24 | **missing** |
| 44 | REPEAT | `set_air_repeat` | Airbase: `issue_buildmask` 0x21, mask 0x80; aircraft: unit mask 0x20, 0x200000 | **missing** |
| 45, 46 | RETURN, RECALL | `recall_aircraft` (both) | `issue_recall` 0x23 | **missing** |
| 47, 48, 50 | TRAIN, RESEARCH, UPGRADE | `GroupOut::issue_queue_up` | 0x18 | covered |
| 51 | GATHER | `do_gather` | `issue_gather_point` 0x16 | covered (rally) |
| 52 | CLEAR_GATHER | `do_clear_gather` | see "clear rally" | **missing** |
| 53..56 | CITY_*_GATHER | `do_city_gather` | 0x12 | covered |
| 64 | INFINITE | `GroupOut::issue_buildmask(0x40)` | 0x21 | covered |
| 162 | GOVERN | `GroupOut::issue_queue_up` | 0x18 | covered |
| 166 | QUEUE | **cancel**: per member `BuildOut::issue_unqueue`, `UnitOut::issue_unqueue` or `GroupOut::issue_stop_spell` (never queue up, see below) | 0x30 / 0x1D | **wrong in Wire** (`QUEUE_CODES` sends queue up); unit unqueue, stop spell missing |
| 170 | EJECT | `UnitOut::issue_come_out` (one unit out) | come out 0x31 | **missing** |

### Player commands that are not unit or building orders (out of this task)

| Code | OptionIndex | Ends in |
|---|---|---|
| 57..62 | BUY, SELL and their _500 / _ALL | `LeaderOut::issue_buy/sell` 0x2E/0x2F: covered |
| 68..77 | TREATY, DECLARE, TRIBUTE, CLEAR_TRIBUTES, CLEAR_ALL, DEMAND_TRIBUTE, PROPOSE_ATTACK, PROPOSE (75, no call), ACCEPT, REJECT | `LeaderOut::issue_*` (diplomacy, 0x25..0x2D) |
| 82..85 | CHAT, CHAT_ALL/_ALLIES/_ENEMIES | `ChatBox::exec`, `CommandManager::issue_chat_set` |
| 86 | PING | `Options::do_ping` (`issue_ping`) |
| 87 | RESIGN | a confirmation popup (`BasePop::exec`), then resign |
| 91, 92 | SLOWER, FASTER | `TurnControl::issue_speed_down/up` |
| 153 | PAUSE | `TurnControl::issue_toggle_pause` |
| 154 | CANNON_TIME | `CommandManager::issue_cannon_time` |
| 279 | RENAME_CITY | a text popup (pseudo 1160-1178), then `issue_rename_city` |

### Interface only (selection, camera, cycling, pages, menus, display)

| Codes | What `exec` does |
|---|---|
| 5 MOVE_MODE, 13 TRANSPORT_TO, 38 FLIGHT, 49 RESEARCH_CATEGORY, 75 PROPOSE | no case in `exec` (falls out of the switch; cursor modes set elsewhere) |
| 39..42 FIGHTERS, BOMBERS, HELIS, ALLAIR | `Options::select_air(0x11F / 0x130 / 0x136 / -1)`: selects aircraft (selection) |
| 63 BUILDING_STANCE, 65 NEXT, 66 BACK, 67 CANCEL, 163 DIPLO, 164 DIRECT_DIPLO | `Options::set_mode` (pages) |
| 78..81 DIPLO_GOOD, _CLOSE, _BACK, _STATUS_INFO; 165 GOOD | diplomacy panel pages |
| 88 QUIT, 89 MENU, 90 OPTIONS, 93 OBJECTIVES, 146 PREFS | menus and dialogs |
| 94..120, 319..329 | `do_cycle*`, `do_all_current`, `do_select_damaged`, `do_filter_onscreen`: select and centre (selection + camera) |
| 121..133, 330 TOGGLE_* | `Options::do_toggle(mask, name)`: XOR of the display flags at 0x00ECD064 and a feedback line |
| 134..145 STATWIN, STAT_* | the statistics window |
| 147..152 ZOOM, ZOOM_IN/OUT, SAVE_ZOOM_IN/OUT, CENTER | camera |
| 155..161 TIMER, VICTORY_TIMER, MESSAGE_UP/DOWN, IFACE_* | display |
| 167 OBJECT | selects / centres the clicked object (`SelectGroup::clear`, `select`, `do_center`) |
| 168 DRAG, 169 MOUSEOVER_OBJECT, 171..189, 192, 195..197 | drag and info icons: no case |
| 190 CANCELBUILD, 191 CANCELSPELL, 193 ASSIMILATE, 194 LAND | info icons; the progress-bar buttons go through `IFaceSelected::on_button_clicked` (below) |
| 198..313 ED_* (except 279) | `Options::exec_editor` (scenario editor) |
| 314..318 TOGGLE_IFACE_* | `IFaceResources::toggle_*` (panels) |

`IFaceSelected::on_button_clicked` 0x00826E00 (the selected-object panel's own buttons, pseudo): "object" ->
`exec(0xA7 OBJECT)` or `exec(0x98 CENTER)`; "disband" (the disband progress icon) -> `exec(0xF DISBAND, [this+0x47C])`;
"cancel_spell" -> `exec(0xA6 QUEUE, 0)`; "cancel_build" -> a local `Group` holding only the building under
construction (`+0x35C`, when its owner `+0x360` is the local player) and `GroupOut::issue_disband(0)`: **cancelling a
construction is a disband of the building**; "infinite_queue_*" -> `exec(0x40)`; any other queue icon ->
`exec(0xA6, item)`. "cancel_launch" and "assimilate" do nothing.

## Per command

(filled in below as found)

All `CommandManager::issue_*` below behave as in `orders.md` "Calling convention" (ECX unused, callee pops, group
first, `check_accept_issue` then `add_group` then `add_command`) unless a row says otherwise. Layouts were read with a
scripted pass over each function's disassembly (the byte stored at the command's first offset, every
`[ebp+N] -> [ebp-M]` store, the length pushed before `add_command`, the `ret`) and checked against the
`process_*` log string or its `Group::action_*` call (dis + pseudo).

| Verb | Function (map name, VA) | Args after the group | `ret` | Command bytes | len | Receiver |
|---|---|---|---|---|---|---|
| disband | `CommandManager::issue_disband` `0x00941AD0` | `int all` | `8` | 0:`15` 1:all | 5 | `process_disband` `0x00948660` -> `Group::action_disband(all)` `0x0070E260` |
| alarm | `CommandManager::issue_alarm` `0x00941D00` | none | `4` | 0:`1B` | 1 | `process_alarm` `0x00947EF0` -> `Group::action_alarm` `0x0070EC30` (units: `action_alarm_peasant` `0x006FD980`) |
| form / rotate | `CommandManager::issue_form` `0x00941580` | `int form, int rotate, QueuePos q` | `0x10` | 0:`03` 1:form 5:rotate 9:q | 0xD | `process_form` `0x00949D90` ("form rotate queued") -> `Group::action_form(form, rotate, q, pkg.group, 0)` `0x00707220` |
| unit mask (auto-explore) | `CommandManager::issue_unitmask` `0x00941F30` (no callers; `GroupOut::issue_unitmask` `0x00708880` inlines the same, ECX = group, ret 8) | `int mask, int set` | `0xC` | 0:`20` 1:mask 5:set | 9 | `process_unitmask` `0x00947790` ("unitmask set") -> `Group::action_unitmask(mask, set)` `0x006FCB90` |
| attack ground | `CommandManager::issue_attack_ground` `0x009417A0` | `Coord x, Coord y, QueuePos q` | `0x10` | 0:`09` 1:x 5:y 9:q(byte) | 0xA | `process_attack_ground` `0x009494A0` -> `Group::action_attack_ground(x, y, q)` `0x00704520` |
| follow | `CommandManager::issue_follow` `0x00941E70` | `int ox, int whom, QueuePos q` | `0x10` | 0:`1E` 1:ox 5:whom 9:q | 0xD | `process_follow` `0x009479C0` -> `Group::action_follow(ox, whom, q)` `0x006FD510` |
| air strike / missile | `CommandManager::issue_flight` `0x00941D40` | `int a1, int a2, int a3, int a4, int a5, int a6` | `0x1C` | 0:`1C` 1:a1 5:a2 9:a4 13:a5 17:a6 21:a3 | 0x19 | `process_flight` `0x00947DB0` -> `Group::action_flight(int, int, OrderIndex, int, int, int)` `0x006FB260` |
| air patrol | `CommandManager::issue_launch_patrol` `0x00941860` | six dwords | `0x1C` | 0:`0B` 1..21: args 1..6 in order | 0x19 | `process_launch_patrol` `0x00949230` -> `Group::action_launch_patrol(Coord, Coord, QueuePos, int, int, int)` `0x00703580` |
| recall | `CommandManager::issue_recall` `0x00941DB0` | none | `4` | 0:`23` | 1 | `process_recall` `0x00947BD0` -> `Group::action_recall` `0x006FA7E0` |
| scramble | `CommandManager::issue_scramble` `0x00941DF0` | none | `4` | 0:`24` | 1 | `process_scramble` `0x00947AE0` -> `Group::action_scramble` `0x007111C0` |
| stop spell | `CommandManager::issue_stop_spell` `0x00941E30` | none | `4` | 0:`1D` | 1 | `process_stop_spell` `0x00947CC0` -> `Group::action_stop_spell` `0x006FD7A0` |
| set transport | `CommandManager::issue_set_transport` `0x00941910` | `int a1` | `8` | 0:`0E` 1:a1 | 5 | `process_set_transport` `0x00948F60` -> `Group::action_set_transport(int)` `0x007024B0` |
| trade | `CommandManager::issue_trade` `0x00941960` | `int a1..a5` | `0x18` | 0:`11` 1..17: args 1..5 in order | 0x15 | `process_trade` `0x00948B20` -> `Group::action_trade(int, int, int, int, QueuePos)` `0x00701CC0` |
| come out | `CommandManager::issue_come_out` `0x00942C90` (**no group**: first arg is the unit object) | none | `4` | 0:`31` 1:dword 5:dword 9:word | 0xB | `process_come_out` `0x009465D0` -> `Unit::action_come_out` `0x005E20B0` |
| unqueue (unit) | `CommandManager::issue_unqueue(UnitOut const *, int)` `0x00942CE0` (**no group**) | `int` (not stored) | `8` | 0:`30` 1:dword 5:dword 9:`0` 13:word | 0xF | `process_unqueue` `0x009466F0` |

Note: the Atlas command table (`sync.html#commands`) lists 0x0D "Transport" and 0x0F "Board ship" but not 0x0E;
`issue_set_transport` writes **0x0E** (dis 0x0094191B). Who writes 0x0D and 0x0F: see "transport" below.

### disband (codes 15 DISBAND, 16 DISBAND_ALL; the panel's disband and cancel-construction icons)

- Path: `exec` case 0xF/0x10 pushes 0 / 1 (dis 0x0071A71A, 0x0071A734) -> `Options::do_disband(all)` 0x0071DF20:
  `Group::can_activate(0, -1)` on the selection, flashes it (`SelectGroup::flashing` +0x9D4, `flash_frame` +0x9E4:
  interface only), then unless replay (`game+0x820 & 0x10`) and unless `GroupOut::validate_disband` 0x0070A4A0 says
  1, `CommandManager::issue_disband(selection, all)` (pseudo). `GroupOut::issue_disband` 0x0070A470 (ECX = group,
  ret 4) = replay test + `validate_disband` + the same call; the panel's "cancel_build" icon uses it on a local
  `Group` holding only the building under construction (pseudo of `IFaceSelected::on_button_clicked`).
- Checks (`validate_disband`, 1 = refused, feedback only to the local player; pseudo): **units: always valid**.
  Buildings: more than one building in the group -> refused with feedback; a City Center whose city holds another
  living player's buildings (city `+0x68` mask) or still has buildings (`CityData::num_city_buildings`) -> refused; a
  city already disbanding (`CityData::is_disbanding`) -> refused; a building already being razed (vtable +400 on its
  data) -> "Building is already being razed."; finally a completed building is valid only when
  `SpellTypeData::is_castable` answers (razing is cast like a craft). One-line refusal: "the game would not disband
  this (GroupOut::validate_disband)".
- Effect (`Group::action_disband`, pseudo 0x0070E260): runs `validate_disband` again on the received group, then walks
  the members **from the last**: a unit or an unfinished building -> `Object::disband` 0x006455C0 (removed at once);
  with `all = 0` it **stops after the first one disbanded** (DISBAND removes one, DISBAND_ALL every member). A
  finished building gets a raze item through `Build::queue_up` (razing is a queue job); if none could be queued:
  "Raze order already queued for building.".
- Read afterwards: the object's alive bit (`+0x08 & 1`) clears for units; for a building, `BuildData::queued`
  (+0x82) rises by the raze item.

### alarm, all clear (27 ALARM_PEASANT, 28 ALARM, 29 ALL_CLEAR) and back to work (30)

- Path: all three alarm codes go to `Options::do_alarm` 0x0071C3F0 with no argument (pseudo: cases 0x1B, 0x1C fall
  into 0x1D). It writes the 1-byte command 0x1B itself (`check_accept_issue`, `add_group(selection)`,
  `add_command(.., 1)`), exactly what `CommandManager::issue_alarm(group)` writes. `GroupOut::issue_alarm`
  0x00708B40 is the wrapper. Check: `Group::can_activate(0, -1)` and not a replay.
- Effect: the group's kind decides, not the code. **Buildings** (`+0x49 != 0`): `Group::action_alarm` sets leader
  flag 0x2000000 and, per member building with a city (`BuildData::city` +0x72), toggles that city's alarm: when
  `CityData::city_flags` (+4) lacks 0x40 it gathers the Citizens inside the city radius (`CityData::get_radius`) and
  sends them in with `Group::action_garrison(.., 2, 1)`, then sets 0x40; when 0x40 is set ("all clear") it ejects the
  buildings' contents (`Object::eject_contents`), sends them back to work and clears 0x40 (pseudo lines 134-492).
  **Units**: `Group::action_alarm_peasant` gives each Citizen (type line 0x32/0x33) a garrison order (order 0x1A) into
  the nearest building `ObjectsData::find_building(x, y, 1, who, -1, 0x200, 0x15, ...)` found, at the head of its
  orders (pseudo 0x006FD980).
- Read afterwards: the city's `city_flags & 0x40` (on = alarm raised); for Citizens, their garrisoned state.
- **Back to work** (30): `Options::do_back_to_work` 0x0071C350, buildings only (`+0x49 != 0`), writes command 0x1A
  with `back_to_work = 1, who = eject_o = eject_who = -1` (len 0x11) itself: the eject-all layout of `orders.md` with
  +1 = 1. Wire's `eject` only needs that flag (`CommandManager::issue_eject_all(group, 1, -1, -1, -1)`).

### formation (19 FORM, 20 FORM_BACK) and rotate (21 LEFT, 22 RIGHT)

- Path: `Options::do_formation(form)` 0x007215B0: form = the button's type (`Option.object`, dis 0x0071A99B pushes
  `[esi+4]`), or -3 for FORM_BACK (dis 0x0071A9B5). q = Shift ? 1 : (Alt ? 0 : 2). Units only (`+0x49 == 0`),
  `Group::can_activate(1, -1)`, then `GroupOut::issue_form(form, 0, q)` 0x0070B090 (replay test + the command).
  `Options::do_rotate(angle)` 0x0071DFD0: `GroupOut::issue_form(-2, angle, Alt ? 0 : 1)`. Angles (a full turn =
  2^32, as `UnitData::angle` +0x50): LEFT -15 deg (0xF5555556), Ctrl -5 deg (0xFC71C71D), Shift -30 deg (0xEAAAAAAB),
  Alt -45 deg (0xE0000000); RIGHT the same positive (0x0AAAAAAA, 0x038E38E3, 0x15555555, 0x20000000) (dis
  0x0071A9CD..0x0071AA99).
- Effect (`Group::action_form`, pseudo): nothing unless the group is on the map, is units, has a leader that is not
  an aircraft (vtable +0xC0). form -1 = next ((current+1) % 5), -3 = previous (wraps to 4), -2 = keep the current
  formation (rotate); 0..4 = that formation. It writes `UnitData::form` (+0xAA, byte) on every member, then for q 1 or
  2 re-issues `Group::action_move_to` to the group's current destination (`GroupData::get_loc_to`) facing the leader's
  angle + rotate. With q 0 or 2 and no explicit insert it first halts and re-runs itself inside an insert.
- Read afterwards: `UnitData::form` (+0xAA) of the members.

### about face and advance (23 ABOUT, 24 ADVANCE)

- `exec` itself (pseudo 1618-1714, dis 0x0071AD6E): units only; from the leader's army group (unit `+0x80`) when the
  selection equals it, else from the leader, it takes the location and angle and projects a point -192 (ABOUT, one
  tile back) or +0x480 (ADVANCE, six tiles ahead) along the angle (`project`); it copies the selection into a local
  `Group`, **removes Citizens that are gathering** (`Group::kill`), and calls `GroupOut::issue_move_to(x, y, q, a = 1,
  b = angle, ord = 2 ATTACK_TO, form = -1, form_mod = -1, e = 0)`; q as for formation.
- So Wire's move verb does it when it lets `a = 1, b = angle` through (orders.md uses a = b = 0). Read afterwards:
  the leader's order (as for move).

### auto-explore (33) and the other unit-mask bits

- Path: `Options::do_auto_explore(type)` 0x0071CBF0 (exec pushes the button's `Option.object`, dis 0x0071A81E):
  `Group::can_activate(0, -1)`, units only, flashes the selection, `GroupOut::issue_unitmask(0x100, type)`; the sound
  follows `GroupData::get_auto_explore` (pseudo).
- `Group::action_unitmask(mask, set)` (pseudo, dis: `ret 8`, the second argument is never read): for units only, per
  member: the first member lacking the bit sets it, and the bit is then set on members while every earlier one lacked
  it; once a member already has it, it and every later member are cleared (a toggle led by the list order). Mask
  0x40000 (`UNIT_AI_CONTROL`) is only ever cleared. For 0x100 (`UNIT_AUTO_EXPLORE`) aircraft are skipped (vtable
  +0xC0, `UnitData::is_plane`: only type `+0x218 == 2` without `+0x2B4 & 0x20` pass), and each member also gets object
  flag `+0x08 |= 0x10`, loses `UNIT_MULTIMOVE` (0x4000000), `+0xC0 = 0`, and its orders are closed
  (`Unit::close_orders(0)`, `update_action`).
- Other senders of the same command: REPEAT (44) on aircraft sends mask 0x200000 `UNIT_REPEAT_AIR`, set 1
  (`Options::set_air_repeat` 0x0071C740 writes it itself); the `UNIT_AI_CONTROL` clear in `exec` and
  `execute_at_cursor` (above).
- Read afterwards: `UnitData::unit_masks` (+0x68) `& 0x100` on the members (`GroupData::get_auto_explore` reads the
  same bit).
- Status: ready (`CommandManager::issue_unitmask(group, 0x100, 0)`).

### attack ground (34)

- Path: `Options::do_attack_ground` 0x0071C1B0 sets `selecting_spot` and the cursor ("Left-click where you want to
  bombard."); the click runs `Options::picked_spot` case 0x22 (pseudo 949): checks the spot is on the map
  (`WorldData::valid`), counts the group's members that can bombard, the ocean and a tech (`LeaderData::has_preq`)
  for some, then `GroupOut::issue_attack_ground(x, y, q)` (dis 0x007233E2; `q` = the queue local).
- `GroupOut::issue_attack_ground` 0x0070AE60 (ECX = group, ret 0xC): refuses, with `Console::tell_no_war` for the
  local player, when the territory cell under the point (`worldc+0x134` cells of 0x1C bytes, owner byte +0xF; index
  from `div_3_table` of `x >> 8`, `y >> 8`) belongs to another player at peace (`LeaderData::is_peace`); else the
  command (pseudo).
- Effect: `Group::action_attack_ground` 0x00704520 refuses again ("You are not allowed to bombard allied
  territory"), then for members whose type `UnitTypeData::can_attack_ground` gives `Unit::add_attack_ground_order`;
  aircraft go through `Group::action_air_attack_ground` (outline).
- Read afterwards: the members' current order (`UnitData::get_action`) kind. Status: ready; open: the exact member
  filter of `picked_spot` 0x22 (has_preq / ocean) was not read line by line.

### follow (7)

- Path: `Options::do_follow` 0x0071D5C0 (units only) sets `selecting_spot` ("Left-click on the unit you want to
  follow."); `picked_spot` case 7 (pseudo 721): `Console::find_target(&who, 0, 1, 0, 0, 0)` = **the object under the
  cursor**; it must be `ObjectData::is_map_unit`; then `GroupOut::issue_follow(ox, whom, q)` 0x00708980 (replay test,
  editor bookkeeping, the 0x1E command; dis 0x0072291D).
- Effect: `Group::action_follow` 0x006FD510: for q 0/2 halts first inside an insert, then `Unit::add_follow_order` per
  member (outline).
- Read afterwards: the members' order kind is FOLLOW (OrderIndex 11). Status: ready (check `is_map_unit` and the
  target alive before sending).

### explore to (11) and flee to (12)

- **Explore to**: `picked_spot` case 0xB: `GroupOut::issue_move_to(x, y, q, 0, 0, ord = 3 EXPLORE_TO, -1, -1, 0)`
  (dis 0x00722B26). Wire's move verb with `ord = 3`. Ready.
- **Flee to**: `exec` -> `Options::do_move_to(0xC)`, then `picked_spot` case 0xC (pseudo 810): the target under the
  cursor (`find_target(.., 4)`) must be a building (vtable +0x20) with garrison room
  (`BuildTypeData::get_garrison_limit`, or the unit's vtable `+0x178` for a non-`Build`); then two commands:
  `GroupOut::issue_move_to(bx, by, q, 0, 0, ord = 4 FLEE_TO, -1, -1, 0)` to the building's position (XOR-decoded
  `+0x10/+0x14`) and `GroupOut::issue_garrison(ox, whom, q = 1 QUEUE_LAST)` (dis 0x00722C4E, 0x00722C72). Both
  commands exist in Wire; ready as the pair.

### aircraft: air strike (36), transfer (35), air patrol (37), scramble (43), repeat (44), return and recall (45, 46)

- **issue_flight fields** (dis 0x00941D40, `process_flight` logs +1, +5, +0x15, +9, +0xD, +0x11 and calls
  `Group::action_flight(+1, +5, +0x15, +9, +0xD, +0x11)`): `(group, ox, whom, OrderIndex ord, shift, ctrl, alt)`; ord
  10 ATTACK = strike the object, 1 MOVE_TO = rebase onto the object. The three trailing ints are the modifier keys
  as 0/1: `execute_at_cursor` passes `[ebp-0x3C]` (Shift), `[ebp-0x48]` (Ctrl), `[ebp-0x44]` (Alt) (dis
  0x007C6737..0x007C678A, call 0x007C69C7); the transfer and 0x007CB305 pass 0, 0, 0. Use 0, 0, 0.
- **Air strike** (36): `do_airstrike` 0x0071CB00 (units) sets `selecting_spot` ("Left-click on a target or a map
  location."); `picked_spot` case 0x24 stores the spot in `console+0x310/+0x314` and calls
  **`Console::execute_at_cursor`**: the strike is the right-click code with the cursor's target (calls of
  `GroupOut::issue_flight` at 0x007C69C7 `(ox, whom, 10, shift, ctrl, alt)` and 0x007CB305 `(ox, whom, 10, 0, 0, 0)`,
  and `GroupOut::issue_launch_patrol` at 0x007C7005 / 0x007CAC0B / 0x007CB048 for a ground point). Open: which branch
  of `execute_at_cursor` picks flight vs launch-patrol for aircraft (target object vs ground) was not traced.
- **Transfer** (35): `do_transfer` 0x0071C9B0 needs aircraft in the group (three `GroupData::count` kinds) ("Left-click
  on a new airbase for these aircraft."); `picked_spot` case 0x23 (pseudo 1046): target under the cursor
  (`find_target(.., 1)`), alive, `ObjectData::can_carry(DomainIndex)`; then writes the flight command itself: +1 ox,
  +5 whom, +9/+0xD/+0x11 = 0, +0x15 = 1 (MOVE_TO) (dis 0x0072355A). Ready: `CommandManager::issue_flight(group, ox,
  whom, 1, 0, 0, 0)`.
- **Air patrol** (37): `do_air_patrol` 0x0071D030 ("Left-click where you want to launch your patrol."); `picked_spot`
  case 0x25: `GroupOut::issue_launch_patrol(x, y, q, 0, 0, 0)` (dis 0x00722D56). Command 0x0B: +1 x, +5 y, +9 q,
  +0xD shift, +0x11 ctrl, +0x15 alt (`process_launch_patrol` logs them in that order and calls
  `Group::action_launch_patrol(Coord, Coord, QueuePos, int, int, int)`). Refusals inside the action: "You do not have
  the range to reach this target.", "This is not a valid target.", "All planes are refueling." (outline). Ready.
- **Scramble** (43): `Options::scramble_aircraft` 0x0071C5D0 writes the 1-byte 0x24 itself (= `issue_scramble`);
  check `can_activate(0, -1)`. `Group::action_scramble` 0x007111C0 launches the aircraft inside the group's
  buildings (`ObjectData::get_inside`, not busy). Ready.
- **Return / Recall** (45, 46): both `Options::recall_aircraft` 0x0071C670: the 1-byte 0x23 (= `issue_recall`); for an
  Airbase group it recalls its aircraft, for aircraft `Group::action_return` (outline of `Group::action_recall`
  0x006FA7E0). Ready.
- **Repeat** (44): `Options::set_air_repeat`: a building group (Airbase) -> `GroupOut::issue_buildmask(0x80)` (Wire's
  `endless` spec with mask 0x80); aircraft -> unit mask 0x200000, set 1 (command 0x20). Ready.
- Read afterwards: the aircraft's `inside_up` (+0x82) (in or out of the base) and order kind; repeat: `unit_masks &
  0x200000` or the Airbase's `build_masks & 0x80`.

### transport (14), disembark (32), board ship

- **Transport** (14) is a toggle, not a trip: `Options::do_transport` 0x0071C500 (units only) sends
  `GroupOut::issue_set_transport(!GroupData::can_transport())` 0x0070AD10 (ECX = group, ret 4, command 0x0E, 5
  bytes). `Group::action_set_transport(on)` 0x007024B0: units only; `on` is forced to 0 when the leader's transport
  level (`leader_flags` 0x100 / 0x200 / 0x400) is 0; sets or clears `UNIT_CAN_TRANSPORT` (0x800000 of `unit_masks`
  +0x68) on every member that `UnitData::can_ever_transport` (pseudo). Read: `unit_masks & 0x800000`. Ready.
- Boarding needs no command: a move whose path crosses the shore makes the unit cast the Transport craft on the
  water tile (Atlas `trade-and-transport.html#boat-swap`). Wire's move already does it for units with the mask.
- **Disembark** (32): `do_disembark` 0x0071C280 ("Left-click where you want to disembark."); `picked_spot` case 0x20:
  `GroupOut::issue_set_transport(1)`, then `GroupOut::issue_move_to(x, y, q, 0, 0, ord = 1, -1, -1, e = 1)` (dis
  0x00723170, 0x0072319F; note `e = 1`, the move's last byte, unlike the plain move). Ready as the pair; open: what
  `e` (+21) means in `Group::action_move_to`.
- **Board ship** (0x0F, `process_board_ship` 0x00948E00 -> `Group::action_board_ship(ox, q)`, 9 bytes) and
  **transport** (0x0D, `process_transport` -> `Group::action_transport(0)`, 1 byte): **no stock sender**. Census:
  the 102 code references to `CommandPackage::add_command` are all `CommandManager::issue_*`, the `GroupOut`/`Options`
  wrappers listed in this file, `Console::on_key_down` (two control-group 0x22 writes, dis 0x007CC824),
  `IFaceDiploBase::on_key_click` and `DropControl::process_drops`; none stores 0x0D, 0x0F, 0x08 (move near) or 0x10
  (repair); `CommandManager` has no `issue_transport`, `issue_board_ship` or `issue_move_near` (bounds: calls through
  registers are not seen). Not needed by Wire.

### caravan and merchant trade (`issue_trade`, no button)

- Paths: right-click (`Console::execute_at_cursor`, call 0x007CA072) and right-drag (`Console::on_right_up`, call
  0x007CD67E), both after `Console::find_second_target` and `Console::verify_trade(ox1, who1, ox2, who2)` 0x007C4FA0.
  `GroupOut::issue_trade` 0x0070ACE0 = replay test + `CommandManager::issue_trade(group, ox1, who1, ox2, who2, q)`
  (ret 0x18; +1 ox1, +5 who1, +9 ox2, +0xD who2, +0x11 q; `process_trade` logs them and sends nothing on when an
  endpoint (id and player both >= 0) is dead).
- `verify_trade` (pseudo, the check for a one-line refusal): each endpoint's owner is the local player, his team, or
  allied both ways (`leaders + 0x74` diplomacy words); a second endpoint may be -1; trading with a city not your own
  needs a technology (`LeaderData::has_preq`), else a feedback line naming it.
- Effect: `Group::action_trade` 0x00701CC0: for q 0/2 halts inside an insert, checks coast regions for sea traders
  (`WorldData::get_tregion`, `Region::is_coast`), `Unit::add_trade_order` per member (outline).
- Read afterwards: `unit_masks & 0x200` (`UNIT_TRADE_ROUTE`) and the caravan record (Atlas
  `trade-and-transport.html#caravans`). Status: partly; open: which of the two endpoints the click fills from the
  cursor and which from `find_second_target` (`execute_at_cursor` passes `[ebp+0xC]` as who2: the stack offsets in
  `on_right_up` were not resolved).

### come out (170 EJECT, one unit), unqueue of a unit and stop spell (166 QUEUE)

- **166 QUEUE is a cancel, not a queue-up** (dis: the main switch's index table at 0x0071BF3C maps 47/48/50 to
  entry 38 (0x0071B63C, `GroupOut::issue_queue_up`), 162 to entry 46 (0x0071B6AD), **166 to entry 47
  (0x0071B71E)** and 170 to entry 48). Entry 47 walks the selection: an active building ->
  `BuildOut::issue_unqueue(slot)` (dis 0x0071B805; `orders.md` unqueue); a unit with `UnitData::num_queued` (+0xA0)
  != 0 -> `UnitOut::issue_unqueue` 0x00607BC0; a unit with none -> `GroupOut::issue_stop_spell` 0x00708A20 (dis
  0x0071B821..0x0071B847). The panel sends 166 for "cancel_spell" and for queue icons (`IFaceSelected::
  on_button_clicked`). **This contradicts `buttons.md` and `QUEUE_CODES`, which treat 166 as queue up** (TRAIN with
  Shift queues 5: dis 0x0071B641..0x0071B64F).
- **Unit unqueue**: `CommandManager::issue_unqueue(UnitOut const *, int)` 0x00942CE0, `this` ignored, first arg the
  unit object: +1 who (obj +9), +5 o (+0xA), +9 slot 0, +0xD uid (+0x30); 0xF bytes, no group; `process_unqueue`
  as for buildings. Read: `num_queued` (+0xA0) drops.
- **Stop spell**: `CommandManager::issue_stop_spell(group)` 0x00941E30, 1 byte 0x1D. `Group::action_stop_spell`
  0x006FD7A0 closes the current orders and touches `unit_masks` (+0x68) (pseudo line 44: the casting bit, likely
  `UNIT_CASTING` 0x20000; open: the exact bit). Read: `unit_masks & 0x20000`.
- **Come out** (170): `exec` entry 48 (pseudo 1881): for the unit of the icon (`Units::operator[]`), when its container
  (`ObjectData::get_inside`) is a unit (a boat, vtable +0x18) -> `Options::do_eject_all` (everyone out); else (a
  building) `UnitOut::issue_come_out` 0x00607BE0 (replay test) -> the 0x31 command: `CommandManager::issue_come_out
  (unit)` 0x00942C90, ret 4, +1 who (obj +9 byte), +5 o (obj +0xA), +9 uid (obj +0x30 word), 0xB bytes, **no group**.
  `process_come_out` 0x009465D0 acts while the unit is alive and its uid matches -> `Unit::action_come_out` 0x005E20B0
  (closes orders, `Unit::come_out`). Like unqueue it does not check the sender: send it only for your own units.
  Read: `UnitData::inside_up` (+0x82) becomes -1.

### clear rally (52), do_transfer, move_near

- **Clear rally** (52): `Options::do_clear_gather` 0x0071CE70: buildings with gather points (`GroupData::count(0x17,
  0, 0)`) -> `GroupOut::issue_gather_point(-1, -1, 0, 0)`: Wire's rally with x = y = -1. Ready.
- **do_transfer**: see aircraft (it is the airbase transfer).
- **move_near** (0x08, 0x1A bytes, `process_move_near` 0x009495C0 -> `Group::action_move_near`): no stock sender (census
  above); `Group::action_move_to` itself calls `action_move_near(x, y, 0, q, ...)` (`orders.md`), so Wire's move is
  the way.

## Selection traps (direct `issue_*` with our own Group vs a click)

1. **The `UNIT_AI_CONTROL` clear**: every `exec` press and right-click on a unit selection first sends
   `issue_unitmask(0x40000, 1)` when `GameInfo::flags & 0x10` and the owner's `leader_flags & 8`. A direct call skips
   it, so units under AI control stay so. Faithful: send `CommandManager::issue_unitmask(group, 0x40000, 1)` first
   under the same two conditions.
2. **Targets from the cursor**: follow, flee-to, transfer, garrison and guard take the object from
   `Console::find_target` (the mouse), and the air strike runs `Console::execute_at_cursor` with
   `console+0x310/+0x314` overwritten. A direct call takes the id we choose: check what `picked_spot` checks
   (`is_map_unit`; building with garrison room; `can_carry`; alive) and never write the console fields.
3. **Modifier keys**: `exec`, `do_formation`, `do_rotate`, `execute_at_cursor` read `GetKeyState` for q, rotate angle,
   TRAIN x5 and the flight's three flags. Pass them explicitly (formation q 2, rotate q 1, flight 0, 0, 0).
4. **About / advance** move a copy of the selection without its gathering Citizens and take the angle from the army
   group (unit +0x80) when the selection equals it: build our group the same way.
5. **`Group::can_activate(need_military, -1)`** compares the group's owner with `console+0x298` (the local player) and
   asks vtable +4; with our own buffer the owner check is ours to make (orders.md: the sender's seat).
6. **Feedback goes to `console+0x298`**: `validate_disband`, `issue_attack_ground` and the actions print only for the
   local player; Wire must read effects, not feedback.
7. **No-group commands** (come out, unit unqueue): the receiver checks alive + uid only, not the sender: Wire must
   check ownership itself.
8. **Interface-only side effects** skipped by a direct call and harmless: `SelectGroup::flash` / `flashing`,
   `Options::reset`, sounds, `Console::ping_target`.

## Built (2026-12-09, `orders.py` `_plan_more`; static checks, not run)

Rechecked against the disassembly while building the verbs; corrections and new facts:

- **Layouts**: every `issue_*` row above matches its machine code (command byte, stores, length pushed, `ret`); the
  rotate angles are exactly `degrees / 360 * 2^32` truncated (15 -> 0x0AAAAAAA, -5 -> 0xFC71C71D).
- **Unit unqueue** is a carrier's aircraft queue: `Unit::action_unqueue` 0x005E1F20 decrements `num_queued` (+0xA0)
  and the count of `LeaderData::current_upgrade(0x134)` (0x134 is the Fighter Bomber line the Carrier builds);
  `process_unqueue` calls it with 1 when the object is a unit (vtable +0x1C == 0). The slot is not stored (+9 = 0).
- **166 with a slot**: exec's second argument is the slot; negative becomes -5 with Alt, -10 with Ctrl (dis
  0x0071B760..0x0071B77A). The stop spell is sent once per queueless unit, each time with the whole selection.
- **170's argument** is `id * 8 + who` (dis 0x0071B887..0x0071B8A0), from the panel's garrison icons, not an Option.
- **Alarm direction**: `Group::action_alarm` keeps two flags: after one city's alarm is raised (`local_40 = 1`, pseudo
  143) it rings no all clear in the same press, and after one all clear (`local_3c = 1`, pseudo 368) it raises no
  alarm; so a group of buildings with mixed cities does one direction only. Wire sends one building per city whose
  state differs.
- **Trade endpoints** (closes the open item): `execute_at_cursor` passes the clicked object as endpoint 1 (`esi`,
  `[ebp-0x14]`) and `Console::find_second_target` 0x007C57B0 as endpoint 2: `find_target_daemon` over a +-5 px box
  around the same cursor point (`console+0x330/+0x334`), i.e. a second object under the click, usually none.
  `Console::verify_trade` takes ECX = the console (`[ebx+0x298]` the local player). Live: endpoint 2's who when none
  is found (Wire sends -1, -1).
- **Garrison room** (flee to): `picked_spot` 0xC calls vtable +0x178 of the building's BuildData; in every building
  vtable (Build, BuildOut, BuildData, Wall, WallOut, WallData) that slot is `WallData::get_garrison_limit`
  0x0063ED40 = `BuildTypeData::get_garrison_limit(type, who)`.
- **Attack ground**, more of `picked_spot` 0x22 (dis 0x00723312..0x007233E2): for an ocean spot the owner is taken
  from the nearest land cell; when every member is a missile (`GroupData::count` pair equals the group size) and the
  owner has tech 0x2B5 (`LeaderData::has_preq`), "Enemy has a missile shield!  Launch aborted!" (I `unbuilt_cities`
  0xE6DC). Wire checks only the peace test (missiles: Live).
- **project** 0x0092CF40: ECX = angle, EDX = distance, stack x, y, out x, out y; x + d sin(a), y - d cos(a)
  (`sin_table` on the folded angle, then on angle + 0x40000000).
- **About face / advance** leader: `GroupData::find_leader` on the selection; the army group is `unit +0x80` (an index
  into the groups at 0x00E85F20, 0x9D4 each). Wire uses the first non-Citizen id and its own position and facing.
