# Buttons by name, and the agent's wishlist

Design, 2026-12-03. Status: approved by the user 2026-12-03 and built (0.3.0; plan
`docs/archive/plans/2026-12-03-buttons.md`, engine facts `docs/research/buttons.md`).
Applies to RoN-RV-Debugger only (`engine/`, `agent/`, docs); rondbg is not changed.

## Intent

The agent plays by Wire (`docs/wire-play.md`) and runs short in two ways:

1. **It cannot do some things at all**: unit upgrades, General abilities, Market buy and sell, the endless
   queue. Seen by the user (2026-12-03): to upgrade, the agent "was trying to find every single military
   unit upgrade possible by searching unit names and still not finding the right one". The reason: an
   upgrade carries the *next* unit of the line as its type, often the nation's own unique unit, and the
   game picks it through `LeaderData::check_predecessor`, `type_eligible` and `tribe_can_type` before it
   adds the button. `can` asks `BuildData::can_make` per type, which never sees upgrades or abilities, and
   `panel` reads only the buttons of the person's own selection.
2. **Some things cost it too many calls.** The agent's wishlist after a match, as it wrote it:
   (1) order verbs for Barracks unit upgrades, General abilities, Market buy/sell, endless-queue toggle;
   (2) a `sites` tool listing valid spots for a building near a city ("I burn many calls probing
   tile/build"); (3) `units` idle-Citizen list + auto-assign to a camp/farm with free slots; (4) `army`
   filtered by type/idle and group names so it need not paste ids; (5) events: drop enemy-attrition spam,
   merge under-attack lines; (6) income as per-minute and slots free per camp/farm; (7) a `wait(seconds)`
   that ignores events.

The user's direction: find the place in the engine where the current choices for a selected building or
unit are, and let the agent use that instead of guessing. And (user, 2026-12-03): "it also has trouble
building one of each building in all of its cities. a key aspect to the game" (part G).

## Decisions taken with the user (2026-12-03)

1. **Buttons by name**, not four new verbs: the agent asks an object for its buttons as the game makes
   them, and presses one by the name it was given. It never has to know or guess a type name.
2. **`can` folds into `options`** (one list, so two lists cannot disagree).
3. **The whole wishlist is in this design**, built after the buttons.
4. **Building out every city is a key part of the game** and gets its own part (G), built right after
   the buttons and `sites`, which it uses.

## Goals

- `options` lists every button the game would show for any of your buildings, a unit, or a group of
  your units, with what it does, its cost, and whether it works now (and why not).
- `order use` presses any of those buttons that has a Wire path, as the game's own player command.
- Upgrades, General abilities, Market buy/sell, the endless queue, the Senate, the City Center's
  idle-Citizen buttons all reachable this way in the first release.
- The wishlist's call-savers (parts B to F below) each cut a repeated multi-call pattern to one call.

## Non-goals

- Buttons that already have an `order` verb (move, attack, patrol, stance, garrison, eject, repair,
  gather, build, rally) keep their verbs; `use` on one answers with the verb to use.
- Diplomacy, tribute, chat and the Library's category panels stay out (as in `wire-play.md`).
- No change to Play-by-LMH, the Sight switch (Matrix Vision since 2026-12-09), the window or rondbg.

## Anti-goals (a failure even if it works)

- **The person's panel changes** because the agent asked for an object's buttons: their selection, their
  open build menu, a building waiting for its spot, the button list they see.
- **The agent can do something a player cannot**, or learns something the player could not see on In
  sight. (Own objects only; their buttons are what the player would see on selecting them.)
- **A guessed name**: any list the agent must name from that the engine did not produce.
- A button press that silently does the opposite of what was meant (the endless queue was toggled off
  once by pressing it while on, `ronplay.md`).

## Approaches considered

1. **Read the game's own button list for any object, press by the button's command (chosen).** Each
   object fills the command panel through its vtable +0x54: `BuildOut::make_options` (`0x00629ED0`) and
   `UnitOut::make_options` (`0x00615FC0`), into the global `MiscAccess::options` (`0x00C06204`;
   `Options::add(code, col, row, type, disabled, 0)`, 0x14 bytes per entry, at most 100; Atlas
   `hud.html#commands`). Calling it for the agent's object on the game thread, with the person's list
   saved before and put back after, gives exactly the player's choices. Pressing then sends the same
   player command `Options::exec` (`0x007188C0`) would. Covers every listed need and future buttons.
2. **Four dedicated verbs** (`upgrade`, `ability`, `buy`/`sell`, `endless`). Each needs its own type
   discovery; the agent still has to name the upgrade it wants, which is exactly the failure seen.
3. **Select the object and run `Options::exec` itself.** Touches the person's selection and panel, and
   online the selection is local UI state. Rejected (anti-goal).

## Engine facts the design rests on (static, from the code and rise.pdb)

- Button codes are the PDB enum `OptionIndex` (333 values; `pdb_types.py enum OptionIndex`). The ones
  this design uses: `OPTION_SPELL` 4, `OPTION_DISBAND` 15, `OPTION_BACK_TO_WORK` 30, `OPTION_TRAIN` 47,
  `OPTION_RESEARCH` 48, `OPTION_UPGRADE` 50, `OPTION_GATHER` 51, `OPTION_CITY_FARM_GATHER` 53,
  `_WOODCUTTER_` 54, `_MINE_` 55, `_ALL_` 56, `OPTION_BUY` 57 / `_500` 58 / `_ALL` 59, `OPTION_SELL` 60 /
  `_500` 61 / `_ALL` 62, `OPTION_INFINITE` 64, `OPTION_GOVERN` 162, `OPTION_QUEUE` 166.
- In `Options::exec`: 47, 48, 50 (and 0x32 RESEARCH_CATEGORY's neighbour cases, 162 with a type) go to
  `GroupOut::issue_queue_up`, the command `order train` / `research` already send (0x18). So an upgrade
  is a queue-up of the button's type. 4 goes to `Options::do_spell` → `target_spell` →
  `GroupOut::validate_spell` + `CommandManager::issue_spell` (`0x00941B80`); the ability path is on the
  Atlas (`abilities.html#casting`). 57–59 go to `LeaderOut::issue_buy` (`0x006D3EF0`), 60–62 to
  `LeaderOut::issue_sell` (`0x006D3EB0`). 64 goes to `GroupOut::issue_buildmask` (`0x00708820`).
  53–56 go to `Options::do_city_gather` → `GroupOut::issue_city_gather` (`0x0070AC70`): the City Center's
  own "send idle Citizens to …" buttons, the game's built-in answer to wishlist item 3.
- A group's buttons: `SelectGroup::make_options` (`0x00716320`) empties the list and asks each member's
  +0x54, Generals first (`UnitData::is_hero`), then Spy and Supply Wagon lines, then the rest, and
  `Options::purge` tidies. Ability buttons need a caster: `GroupData::get_spellcaster` (no points test)
  and `get_valid_spellcaster` (with `SpellTypeData::is_castable`). `get_spellcaster` crashes on a code-4
  entry whose type is not a craft (the Carrier's Build Aircraft, Atlas `abilities.html#not-crafts`).
- The Market's panel (`IFaceMarket::setup_selected`, `0x008134D0`) has its own rules: bonus type 0x2AD
  (Coinage in stock rules.xml) unless Nubian, no nuclear embargo, a sell button only from 100 of that
  resource. `BuildOut::make_options` calls `calc_market_prices`, so it likely adds 57–62 itself.

## Part A: buttons (wishlist 1, the user's ask)

### `options <ids>` (MCP `options`, CLI `rvdbg options`)

- **First step before any code (a stop point):** read what make_options writes. If any path writes
  simulation state (not only the `MiscAccess::options` list; `calc_market_prices` is the one to check)
  or needs the local selection, the fallback for those buttons is to rebuild their entries from the
  same engine checks make_options uses (`check_predecessor`, `type_eligible`, `tribe_can_type`,
  `queue_here`), never to make `options` single-player only. **Our call.**
- Takes one building id, or one or more unit ids (or a group name, part D). Your own objects only, with
  Matrix Vision on or off; any other id gets the same words as one that is not there (as `can` does now).
- One game-thread job: save the whole `MiscAccess::options` state (the list, `num`, `mode`,
  `selecting_spot`, `opt`, and any other field make_options writes); for a building call its +0x54; for
  units, call the members' +0x54 in `SelectGroup::make_options`'s order and then `Options::purge`; copy
  the entries out; put the saved state back. Nothing is drawn in between (the job runs between frames).
- One line per button, in the panel's order:
  `upgrade Phalanx: yes, 60 food 40 timber` / `ability Forced March: no, needs 1 craft point (has 0)` /
  `endless: on` / `sell timber (100): yes, 87 wealth` / `move: use order move`.
  - The label is the code's enum name without `OPTION_`, in plain words (`city all gather` → "send idle
    Citizens to work"); the name is the type's game name, as `order train` takes it.
  - Each line carries the name `use` takes: `<label> <type name>` when there is a type, else the label.
    Where two buttons would share a name, a number is added (`sell timber 500`).
  - Availability: the entry's disabled flag first; then for queue buttons the reasons `can` gives today
    (type_avail, researching, can_pay_cost, can_queue, the queue's room); for abilities a caster
    (`get_spellcaster`, skipping non-craft types) and `get_valid_spellcaster` (points), and the craft's
    target kind (none / a unit / ground); for Market buttons the price and the stock; for the endless
    queue its current state.
- The reply's `data` keeps code, type, grid cell and the raw disabled flag for tests and the window.
- `can <ids>` stays as a name for the same op, its output now `options`' queue buttons only. (Our call:
  the agent pack and old lessons say `can`.)

### `order use <ids> <button> [target] [--on|--off]`

- `<ids>`: one building, several buildings of the same type (each gets the same press: upgrade at
  three Barracks, sell at one Market; one reply line per building, a refusal for one does not stop the
  others), or a group of units (one press for the group, as the panel does). **Our call.**
- `<button>` is a name `options` printed (case and spacing ignored; a unique prefix is enough). The press
  re-reads the buttons first and refuses a name that is not there now, naming the closest ones.
- Per code, the same player command `Options::exec` would send:
  - TRAIN, RESEARCH, UPGRADE, GOVERN, QUEUE: `issue_queue_up` with the button's type, through the existing
    `train`/`research` code path (its refusals and before/after outcome read).
  - SPELL: `validate_spell`, then `issue_spell` with the group of casters, and a target when the craft
    needs one (a unit id or a tile; refused without one, naming which). The reply reads the caster's
    points before and after, or the cast order on the caster.
  - INFINITE: `issue_buildmask`. `--on` / `--off` make it safe: the current state is read first and the
    command is sent only when it differs; the reply gives the state before and after.
  - BUY / SELL (all six): `LeaderOut::issue_buy` / `issue_sell`; refused, with the reason, under the
    Market rules above; the reply gives the treasury before and after.
  - CITY_*_GATHER: `issue_city_gather`; the reply names how many Citizens took the order.
  - BACK_TO_WORK and DISBAND: by their `Options::exec` path, if it is a single player command; else
    left for later.
  - A button with an `order` verb: refused with "use order <verb>". Any other: listed by `options`
    with "not by wire yet", refused by `use`.
- The command layouts not read yet (`issue_buy`/`sell`, `issue_buildmask`, `issue_city_gather`,
  `issue_spell`'s package, the GOVERN and QUEUE types) are read from each issue_* and its process_*,
  as `docs/research/orders.md` "Per verb" did, and recorded there.
- Online: the commands travel like a click; the reply waits for the turn as other orders do. Sent only
  on Play-by-Wire and Hybrid (`rules.MODE_TABLE`: `options` is a read; `use` sits with `order`, refused on
  Play-by-LMH).

## Part B: `sites <building type> [--city N | --near x y] [--max 5]` (wishlist 2)

- One job: the tiles inside the city's radius (or within a few tiles of x y), tested with
  `BuildTypeData::blocked_site` as `tile --build` does, plus the city limit and territory rules
  `order build` already checks. Returns the best few, nearest the city centre; for a Farm, camp or mine,
  nearest the resource it works (Woodcutter's Camp: forest tiles near; mine: the mountain).
- For a city itself (`sites "Small City"`, no tile): the ground round your cities, ranked by what the new circle would hold
  (`cityspots.py`; docs/standing-orders.md, the rule `cities`).
- `order build --type X --city N` with no tile takes `sites`' first answer (our call: saves the second
  call; the reply names the tile it chose).
- With Matrix Vision off only explored tiles are offered (as `tile`).

## Part C: idle Citizens and free slots (wishlists 3 and 6b)

- `units --idle`: your idle Citizens only (the same test the idle event uses, the game's own: on the map,
  UnitData::is_on_map, and no order, UnitData +0xDC; `army --idle` uses it too, so a garrisoned unit is not idle),
  with tiles and the nearest city.
- Auto-assign is the City Center's own button: `order use <city> send idle Citizens to work` (or to
  farms / woodcutters / mines). No auto-assign of our own (anti-goal: nothing a player cannot do).
- `units` gives each Farm, camp and mine `working n/m` (gatherers there, and its room as the game counts
  it; where the game keeps that count is for the builder to find, Atlas first).

## Part D: `army` filters and group names (wishlist 4)

- `army ... --type <name|part>` and `--idle` (units with no order) pick from your military units; both
  also on `order` wherever it takes ids.
- `group NAME <ids>` saves a name; `group` lists them with live counts; `@NAME` works wherever ids are
  taken (`army`, `order`, `options`, `camera --follow`). Kept by the debugger per match, dead ids
  dropped on use. Not the game's own Ctrl+number groups: those are the person's.

## Part E: quieter events (wishlist 5)

- Attrition hits on other players' units are dropped with Matrix Vision on or off. Your own attrition is kept
  but folded (one line per 30 s).
- Under-attack lines are merged: hits on your objects within a few tiles and the same 10 s window become
  one line, "under attack near (x, y): 4 units, 1 Farm, by player 3 (Hoplite, Archer), 11 hits".
  The first hit in a new place still comes at once (it is what wakes the agent).
- `events --raw` keeps today's one-line-per-hit output.

## Part F: income per minute and a plain wait (wishlists 6a and 7)

- `state` and `players` show income per game minute, the number the game's own resource panel shows. The
  current `(+N)` is the rate word / 16; its unit is to be confirmed against the HUD with one probe.
- `wait --seconds S`: returns after S seconds of game time (15 frames each), with no game event ending
  it early, then one status line (time, treasury, population). A message from the person in the window
  still ends it at once (the agent answers every message first; **our call**), and S is capped at 120. Paused: it says so and
  returns at once (the person's pause is theirs). Built on the existing `wait` job (frame condition).

## Part G: `cities`, one of each building in every city

The agent should be able to see in one call what each city still lacks, and build each missing one in
one call.

- `cities`: for each of your cities, its name, centre tile, radius and age, the buildings that stand in
  it (by type, counted; under construction marked), and **what it can still have**: the buildings a
  Citizen's build menu offers now (`options` on one of your Citizens: the `OPTION_BUILD`,
  `_BUILD_MILITARY`, `_BUILD_WONDER` buttons, so availability, age and nation variants are the game's)
  minus those the city may not have more of. Each missing one with its cost, whether you can pay, and
  `sites`' first spot in that city (or "no room").
- Which buildings a city may have only once (Granary, Lumber Mill, Smelter, Temple, Market, …) and how
  the game counts "in this city" (the city an object belongs to, or the territory under it) is read from
  the engine, not listed by hand (anti-goal: no guessed list).
- **"Missing" means a type the city has none of** (the user: "one of each building in all of its
  cities"; our reading): every building type the build menu offers that has no copy in this city, built
  or under construction. Listed apart, not as missing: Wonders (the player's, not the city's), types
  the city may not have (the once-per-city rule, the city limit for City Centers), and types with no
  site in the city (a Dock on a city without coast reads "no room", once). Types the city already has
  are counted, not listed again. **Our call**; easy to narrow later to the once-per-city buildings. Where the game refuses a second one is
  for the builder to find (likely the placement test or `BuildTypeData` flags; Atlas first).
- Building one: `order build --type X --city N` (part B) with the Citizens named, or with no ids the
  nearest idle Citizens of that city (our call: one, or the count given). The reply names the tile.
- No "build everything missing" command: the agent decides what to build and in which order, one call
  per building (our call: keeps the agent the player; easy to add later if the calls still pile up).

## Constraints

- Everything a press sends is a real player command (`CommandManager` / `GroupOut` / `LeaderOut`
  `issue_*`), so it is in the replay, travels online, and is checked by `check_accept_issue`.
- Reads of your own objects only, so Matrix Vision needs no new rule, except `sites` (explored tiles) and
  part E (other players' events already pass the sight filter).
- The stock exe's addresses; a patched exe (CBP) is checked by the existing signature guard.
- Every new engine fact goes on the Atlas (`hud.html#commands`: the OptionIndex codes and their
  `exec` paths; `abilities.html`; the market page section), with topics and claims kept current.

## Done when

- Live, single player on Wire: `options` on a Barracks lists its upgrades by the nation's own names;
  `use` upgrades one and the units' line changes; a General's ability is cast by `use`; Market sell and
  buy change the treasury; the endless queue goes on and off with `--on`/`--off` and stays as asked;
  a City Center's idle-Citizen button sends idle Citizens to work; the person's panel and selection
  are the same before and after each call (read before and after).
- `cities` names, for a match with three cities, each city's missing buildings correctly (checked
  against the build menu in the picture once), and the agent builds them all with one `order build`
  each.
- `sites`, `units --idle`, working counts, `army --type/--idle`, `@group`, merged events, income per
  minute and `wait --seconds` each seen once in a live match.
- Engine tests for every new parser, name matcher and line format; the build's `-Test` passes.

## Documentation to update in the same task

`README.md` (players), `docs/developers.md` (tools, test count), `agent/CLAUDE.md` and the seeded
`ronplay.md` (`## wire`: "ask `options`, press with `use`; never search for type names"), the MCP tool
descriptions, `docs/open-items.md` (the market gap closes), the Atlas pages above, the workspace
`AGENTS.md` RoN-RV-Debugger row.

## Left to the builder

- Exactly which `MiscAccess::options` fields make_options writes (save all of them if unsure), and
  whether any make_options path reads the local selection or console (it must not need them).
- The command layouts listed in part A, and the Market buttons' exact source (make_options or
  `IFaceMarket` only).
- Where a Farm's and camp's gatherer room is kept.
- The merge window and distance for part E, and the folding of own attrition, within the shapes above.
