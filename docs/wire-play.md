# Play-by-Wire: orders and events instead of looking

Design, 2026-12-01 (switches reworked 2026-12-02). Status: approved by the user 2026-12-02 and built.
Changed 2026-12-09 (user): Play-by-Wire became engine routes only (no mouse or keys during a match), so
Play got a third position, Hybrid, for the steps no order can do yet; Sight became one on/off switch,
Matrix Vision; every start is on Hybrid.
Applies to RoN-RV-Debugger only (its `devtools/rondbg/`, `ui/`, `agent/`); rondbg is no longer developed
and is not changed.

## Intent

The app's play modes are to be real ways of playing, not "every command" vs. "a short list":

- **Play-by-LMH** (look, mouse, hotkeys) plays as a person does: pictures, clicks, keys.
- **Play-by-Wire** plays as a bot does: the agent sends **orders** to the engine and gets **information**
  back from the engine's hooks, with little looking (user: "shouldn't involve much looking").
- **Hybrid** plays by orders first and uses the mouse and keys only where no order can do the step.

A second switch, **Matrix Vision**, decides how much the engine tells the agent: off, only what the
player could see in the game; on, everything the engine knows (user: "a switch that enables the engine to
give more data to the agent").

Why: today Wire only means "nothing is refused" (`devtools/rondbg/rules.py` `LMH_OPS`). The agent still plays by
`look` + `click` (a picture costs ~300 to 1,850 tokens; clicks depend on the camera), information is
polled (`state`, `units`, `panel`), the one order command, `army`, goes through script functions that
change the game only on this machine, and nothing limits what the agent may read.

## Decisions taken with the user (2026-12-01 and -02)

1. **Orders go through the game's own player commands** (approach 1 below): the same `issue_*` functions a
   click ends in, so an order is a real player command: it travels online like a click, it is in the
   replay, and it can do nothing a player cannot.
2. **Two switches in the toolbar, both the person's alone:** Play (`Wire | Hybrid | LMH`, 2026-12-09) and
   Matrix Vision (on | off). What each combination does is in "The two switches" below.
3. **With Matrix Vision off, the agent knows only what the player could see in the game**: its own
   side whole; other players only as the game shares them (the shared fields of the Players strip,
   `leaderdata.shared_view`); other players' units and buildings only while the player's side sees them (fog of
   war). **On, the engine gives the agent more:** the whole picture, through the same tools.
4. **Where Matrix Vision starts depends on the kind of game:** on in single player, off in
   multiplayer.
5. **The window's Players strip keeps showing what it shows now**: it is the person's, not the agent's.
6. **The switches are designed with the frontend-design skill.**
7. All of it in the app; rondbg is not touched.

## Goals

- The agent can play a whole match in Wire with few or no pictures: economy, building, research, army.
- Every Wire order is a player command (`CommandManager` / `GroupOut::issue_*`), never a script function
  or a memory write; the same in solo and online; orders do not mark the run altered.
- Information arrives as events (pushed) plus a few reads (pulled), each a short line.
- Both switches are enforced by the engine daemon, not left to the agent's good manners.

## Non-goals

- No change to who switches: only the person.
- No AI of our own: Wire gives the agent hands and senses; the agent still decides.
- Not all ~121 `issue_*` functions: diplomacy, market, tribute, chat and spells can come later.
- No change to rondbg (`devtools/rondbg`) or to the live checks that use it (`devtools/unit-stress`).

## Anti-goals (a failure even if it works)

- An order that changes the game outside the command stream (desync online, altered run, cheating).
- Matrix Vision off leaking what the player could not see (a unit in the fog, another player's treasury) through
  any route: order replies and refusals, events, `units`, `state`, `tile`, error messages.
- Changing the person's selection, camera or interface mode to issue an order (they watch the game).

## Approaches considered

1. **The game's own player commands (chosen).** The daemon queues orders; the Frida agent runs them on the
   game thread from its pump (`Game::loop`, `devtools/rondbg/hooks/jobs.js` `pump`), building a group from the unit
   ids and calling the matching `issue_*`, which writes into the local `CommandPackage` (0x00E8FF88) that
   `CommandManager::process_turn` sends once per turn (Atlas `sync.html#commands`). The most work (each
   order type checked against the engine), but online-safe, replay-valid and fair.
2. Clicks and keys under the hood: an order becomes select + click. Little engine work, but fragile
   (camera, off-screen targets) and it moves the person's selection and camera: LMH in disguise.
3. More script functions, as `army` does today (`unit_move_order` & co.). Quick, but local only: desyncs
   online, marks the run altered, and scenario functions can do what a player cannot.

## The two switches

The switches answer two separate questions, so every combination means something:

- **Play: how the agent acts.** Play-by-Wire (`wire`): only by engine routes: orders, engine button
  presses, the camera, the clock, the game's chat command; no mouse or keys during a match or on the Conquer the World map. Hybrid
  (`hybrid`): everything Wire has, plus the mouse and keys when no order or engine press can do the step,
  or an order's reply says the game did nothing. Play-by-LMH (`lmh`): by the screen, mouse and hotkeys,
  as a person; no orders.
- **Matrix Vision: what the agent may know.** Off (`insight`): what the player could see in the
  game. On (`engine`): everything the engine knows. It works with every Play position.

### The six combinations

The window's caption for each pair (`rules.CAPTIONS`) is in its tooltips, in its message after a change
and in the New battle window.

| | **Matrix Vision off** | **Matrix Vision on** |
|---|---|---|
| **Play-by-Wire** | "Gives orders only; knows only what you can see". **A bot playing fair.** Orders and engine presses; events and reads as text, limited to what the player could see. The raw engine tools and the script orders work, limited the same way (below). Looking allowed, seldom needed. | "Gives orders only; sees everything". **A bot with the engine open.** Orders; events and reads give the whole picture, marked as engine knowledge; the raw engine tools and the script orders work. For debugging and testing. |
| **Hybrid** | "Gives orders, uses the mouse when it must; knows only what you can see". As Wire off, plus the mouse and keys where no order can do it, each step with a reason. | "Gives orders, uses the mouse when it must; sees everything". As Wire on, plus the mouse and keys where no order can do it, each step with a reason. |
| **Play-by-LMH** | "Plays by mouse and keys; knows only the screen". **A person at the keyboard.** Mouse and hotkeys; knows only what the screen shows (`look`, `panel`, `modal`, `keys`). No orders, events or text reads. | "Plays by mouse and keys; may read the whole engine". **A person with a debugger beside them.** Mouse and hotkeys to act, no orders; but the engine may be read: events, `state`, `units`, `seen`, `tile` with the whole picture, and the raw engine tools. For reproducing a bug by hand while watching memory. |

### Tool by tool, during a match

Y = works, Filtered = works, limited to what the player could see, Limited = works within the Matrix Vision off
limits below, Whole = works, whole picture marked as engine knowledge, – = refused with a one-line reason
naming the switch that refuses it. "Off" and "on" are Matrix Vision.

| Tools | Wire, off | Wire, on | Hybrid, off | Hybrid, on | LMH, off | LMH, on |
|---|---|---|---|---|---|---|
| The screen: `look`, `frame`, `modal`, `panel`, `keys`, `screenshot` | Y | Y | Y | Y | Y | Y |
| `modal --press` | engine press | engine press | engine press, else a click | engine press, else a click | click | click |
| The hands: `move`, `click`, `drag`, `wheel`, `key`, `type`, `input_test` | – | – | Y, with a reason | Y, with a reason | Y | Y |
| Orders: `order`, `order use`, `army` (own units) | Y | Y | Y | Y | – | – |
| Reads: `state`, `units`, `seen`, `tile`, `can`, `options`, `sites`, `cities` | Filtered | Whole | Filtered | Whole | – | Whole |
| `events` (pushed) | Filtered | Whole | Filtered | Whole | – | Whole |
| The view and the clock: `camera`, `pause`, `resume`, `step`, `unpause` | Y | Y | Y | Y | – (minimap, arrow keys, the pause hotkey) | – |
| Script orders: `army --who N`, `explore` | Limited | Y | Limited | Y | – | – |
| Raw engine: `eval`, `get`, `dump`, `watch`, `trace`, `hooks`, `unhook`, `results`, `count`, `log` | Limited | Y | Limited | Y | – | Y |
| Engine writes: `set`, `call`, `console` (with `allow_write` / `allow_sim` as today) | Limited | Y | Limited | Y | – | Y |
| Always: lifecycle (`start`, `stop`, `restart`, `battle`, `ctw`, `status`, …), the window and talk (`view`, `inbox`, `reply`, `say`, `chat`), `wait`, the documentation (`atlas`, `sym`, `members`, `find_class`) | Y | Y | Y | Y | Y | Y |

Rules around the table:

- **Outside a match** (menus, setup, lobby) neither switch limits anything: every command works in every
  position.
- **Engine presses:** on Wire and Hybrid, `modal --press` presses a button, check box or drop button by
  the engine, with no mouse. A control with no engine press (a list box, a spot) is clicked: refused on
  Wire during a match, a mouse step on Hybrid. On LMH it clicks.
- **Hybrid's mouse and keys** are a fallback, not a second way to play: each such call takes a reason
  (MCP `why`, CLI `--why`) and the Agent actions log marks it by hand with that reason ("no reason given"
  without one). An engine press is not marked. The switch stays on Hybrid; the agent picks the tool per
  step.
- **Chat** is the game's own chat command on Wire and Hybrid, and the keys on LMH.
- **Multiplayer limits come on top** and no switch lifts them: input only in an online start; `eval`
  with game effects, `set`, `call`, `console`, the script orders and `camera` stay refused in a
  multiplayer game (they run on one machine and desync the others). Wire orders work in multiplayer,
  since they are player commands.
- **Where the switches start** (user, 2026-12-09): every start (solo battle, CtW, New battle, Random
  Quick Match, online) is on **Hybrid**; single player with Matrix Vision **on**, online with it
  **off**, unless the New battle window's Agent options say otherwise. A match found to be multiplayer
  moves Matrix Vision to off, and the agent is told ("This match is multiplayer: Matrix Vision
  moved to off."). A Main Menu start is the exception for Play (below).
- **Online, only turning Matrix Vision on** takes a second click within 4 s after a warning, and
  the switch shows honey while it is on in an online game. Play changes at once in every game: no
  position gives the agent more than Hybrid, where online games start.
- **A change takes effect at once.** The agent gets a message naming the new combination and what it now
  may and may not use; `status` names both switches (`play: Hybrid, Matrix Vision on`).
- **Looking on Wire and Hybrid** is allowed but not the way to play: the agent's instructions
  (`agent/CLAUDE.md`, `ronplay.md`, the play skill, the ron-player agent) say to play by orders and events
  and look only to check something or when the person asks.
- Event hooks run only while `events` may be used (Wire, Hybrid, or LMH with Matrix Vision on);
  on LMH with it off they are off.
- LMH with Matrix Vision off stays the screen only: no raw tools, limited or not (they are not a
  person's). **Our call.**

### The raw tools with Matrix Vision off (user, 2026-12-02: "should work in sight mode as well, but should be limited")

The principle: **Matrix Vision off limits what the agent learns, not what it may do.** Changing the game still
needs `allow_sim` / `allow_write` as today and marks the run altered, and the multiplayer refusals apply
on top. What goes into each tool and what comes out of it must stay within what the player could see:

| Tool | Limit with Matrix Vision off |
|---|---|
| `eval` (the game's script functions) | Each call is checked before it runs. Player arguments: the agent's own player, or another player only in functions that return what the game shares (age, score, name, nation, team, defeated). Unit and building ids: own, or seen now. Tiles: explored. Functions that reveal the map (`set_explored` and the like) are refused. |
| Script orders (`army --who`, `explore`) | Own units only; ordering another seat is refused. |
| `get`, `watch` (memory by name) | The agent's own side, the clock, the interface and the settings. Another player's records, objects not seen, and raw addresses are refused. |
| `set`, `call` | The same targets as `get`: own side only. |
| `console` | Commands that reveal the map (`reveal`, view all) refused; the rest as today. |
| `trace`, `count`, `hooks`, `results` | Calls about own or seen objects come through; the rest show only as a count ("12 calls hidden"). |
| `log` (the game's debug output) | The computer players' own lines are hidden (they give away the AI's plans). |

The classification (which script functions return shared facts or reveal the map, which named paths are
the player's own side, which log lines are the AI's) is a table in `devtools/rondbg/`, built from the Atlas's
script-function reference and `rise.pdb` names; anything not classified is refused with Matrix Vision off, not let
through.

### In the window

- Play is a three-way control in the toolbar (`Wire | Hybrid | LMH`), route `POST /api/playmode {mode}`;
  Matrix Vision is an on/off switch beside it, route `POST /api/knowledge {sight}` (`engine` on,
  `insight` off). Both are the person's only. The pair's caption is in the tooltip of every part of
  both. Look, wording, the warning, and the Guide overlay entry are made with the frontend-design skill.
  rondbg's browser viewer has the three-way Play only.

## Starting a game

### New battle: the Agent options

The New battle window gets an **Agent** group with two choices for that battle: **Play** (Wire, Hybrid
or LMH) and **Matrix Vision** (On or Off), with Hybrid and On preselected, and the pair's caption
below. The battle starts with the switches set that way; the toolbar switches still change them during the match. Restart game keeps them as they are
when it is pressed (a switch flipped during the match stays flipped), and the agent's message names
them. Made with the
frontend-design skill, in the window's existing style.

### Start the Game (Main Menu) (0.4.0, `docs/you-play.md`)

The game opens at its main menu and the agent plays the menus by look, mouse and hotkeys, so the Play
switch is locked on Play-by-LMH until a battle starts (`Daemon.play_locked`). Then it unlocks and stays on
LMH until the person flips it; back at the menus it locks again. Matrix Vision follows the
single-player default (on).
With You under Who plays, the game opens at its main menu in its own window and is the person's.

### Random Quick Match

A third item in **Start new game**, beside New battle and New Conquer the World campaign. No window: it
starts at once.

- **Players:** 2 to 8 in all, the agent plus 1 to 7 computer players, each on a random nation.
- **Teams:** fixed: every player is put on a team before the start and the teams are locked, the agent
  sometimes with allies; never every player alone.
- **Map type and size:** random from the game's own lists (`battle.catalog`).
- **Settings:** every rule random from its list (difficulty, game rules, starting and ending age,
  resources, victory conditions and the rest), leaving out choices that make the match pointless or end
  it at once: an ending age at or below the starting age, the shortest time limits, Scenario rules and
  Saved Game (`battle.NOT_OFFERED`). **Our call** for the exact exclusions.
- **Agent:** Hybrid, Matrix Vision on.
- The toolbar's kind-of-game line names what was rolled (map, size, players, teams), and Restart game
  replays the same roll (settings, nations, teams and map seed pinned, as Restart does today).
- It goes through the same start path as New battle (`battle.overrides`), so the checks there apply.

## Orders

A new tool `order` (MCP and `rvdbg.cmd`), one verb per kind. First set:

| Verb | Command (code) | Acts on |
|---|---|---|
| `move` | move to (0x07) | units -> tile |
| `attack` | attack (0x04) / siege attack (0x05) | units -> target id, or attack-move to a tile |
| `patrol`, `guard`, `halt`, `stance` | 0x0A, 0x1F, 0x0C, 0x02 | units |
| `gather` | gather (0x13) | citizens -> resource object or tile |
| `build` | build (0x19) | citizens -> building type at a tile |
| `repair` | repair (0x10) | citizens -> building |
| `train` | queue up (0x18) | building -> unit type, count |
| `research` | queue up (0x18) | building -> tech |
| `unqueue` | unqueue | building -> queue slot |
| `rally` | gather point (0x16) | building -> tile |
| `garrison`, `eject` | 0x14, 0x1A | units -> building; building |

Added 2026-12-09 (`docs/pure-wire.md` "New Wire commands"): the rest of the unit and building commands
(`follow`, `explore-to`, `attack-ground`, `formation`, `rotate`, `about-face`, `advance`, `disband`, `cancel`,
`alarm`, `all-clear`, `back-to-work`, `auto-explore`, `repeat`, `transport`, `disembark`, `come-out`, `trade`, the
aircraft commands, `clear-rally`), the leader's `signal` and `rename`, battle diplomacy as its own tool `diplomacy`,
and the Conquer the World map as `campaign`.

- Units and buildings are named by the ids `units` prints; unit types and techs by their game names.
- An order a player could not give is refused before it is sent, with the reason in one line: not our
  object, a target we do not see (with Matrix Vision off), an unknown type, a site where the building cannot stand
  (`tile --build`'s verdict, `BuildTypeData::blocked_site`), a city at the city limit
  (`LeaderData::at_city_limit`, which `Options::picked_spot` asks for a city type other than the Forbidden City), too few
  resources (the line gives the cost, `TypeData::get_cost` as `can_pay_cost` asks it, and the stock), a tech
  not available. An id of ours that is gone is left out and named, not a refusal of the whole order.
- `CommandManager::check_accept_issue` is asked first, as the interface does. A package holds 0x200
  bytes; an order too big for one turn is split over turns (Atlas: 128 single units do not fit one).
- The reply says what was sent (frame, command, ids) and, after the turn ran, what the engine did with
  it (moving, queued, or nothing and why when readable). Units are read before and after: one took the order
  when its first order is a new object or class, or its list grew; one still on its old order did not, so a
  build the game dropped reads `nothing` even while the units gather (it read "1 of 4 have an order now
  (GatherOrder 1)" before). Online it waits for the turn the command lands
  in, as input does today (`rules.order_wait_frames`).
- Orders do not touch the person's selection, camera or interface mode. After one that sends military units
  somewhere (move, attack, patrol, advance; not the scout line) the camera follow moves the view after them
  in single player, as rondbg's `army` did (0.7.4; without it the camera stood still all battle).
- `army` stays as a short form of `order` for the agent's own military (move, attack-to, patrol).
  `army --who N` (another seat's units) and `explore` (no command code) remain script functions: single
  player only, and they mark the run altered as today; with Matrix Vision off own units only
  (explore with your own units, another seat refused), as the table above says. **Our call.**

## Information

**Events, pushed.** Hooks in the engine record what happens into a short ring the agent reads with
`events [--wait S]` (like `inbox --wait`; one line each, with frame, ids, tile): under attack (own unit or
building, `Object::take_damage`), unit trained, building finished, research done, age reached, citizen
idle, unit lost, building lost, enemy spotted, city captured or lost, resources low or at the cap. With
Matrix Vision off only the player's own events and what it sees of others pass; on, also what
happens to other players. Which functions to hook is found by RE (`ron-re`, the Atlas first); each finding goes on the
Atlas.

**Reads, pulled.** `state`, `units`, `tile`, the Players data and a new `seen` (other players' objects,
with tiles) pass through one sight filter:

- With Matrix Vision off:
  - own side: everything;
  - other players, allies included: the shared fields only (allies' units and buildings come through the
    sight test, which already includes shared vision: the `ally_mask` the `is_seen` tests read, Atlas
    `diplomacy.html`). **Our call.**
  - other players' objects: only those the engine says the local player sees, by the objects' own
    `is_seen` virtuals for that player (`UnitData::is_seen` 0x00607A60, `BuildData::is_now_seen`,
    `WorldData::is_seen`, `is_seen_wcoord`): the test the minimap and the sounds use (Atlas `hud.html`,
    `sound.html`);
  - terrain only where explored.
- With it on: no filter. `state` gives every player's treasury, income, techs and queues; `units` and `seen`
  every player's units and buildings, in the fog too; `tile` what lies under the fog. Each such line is
  marked as engine knowledge.

## Constraints

- Orders run on the game thread (the pump at `Game::loop`), between turns, never from the RPC thread.
- Works with RON Revived and other plugins loaded, stock exe or `stock+4gb`.
- The agent's CLAUDE.md stays under ~10 KB (it loads every turn).
- Engine findings go on the Atlas in the same task; CRLF everywhere; `pwsh -File build.ps1 -Test` passes.

## Done when

- Random Quick Match starts a match from the menu with a different roll each time and Restart replays it;
  the New battle Agent options start a battle on the chosen switches.

- A solo match against the computer played start to end on Wire with Matrix Vision off (the
  switches set by hand), with no `look` needed for the economy and army, and the run not marked altered
  by orders.
- Each cell of the tool table checked by tests (`devtools/rondbg/tests`), and the combinations tried once live.
- An online check (orders arrive on the other machine, no desync) is a follow-up when the person arranges
  a second player; it is not needed to merge. **Our call.**

## Every change, checked against the user's requests

| The user asked | Made by |
|---|---|
| Wire: the agent sends orders to the engine | the `order` tool and `army` on player commands (Orders) |
| Wire: information from the engine's hooks, not looking | `events` and the reads (Information); the agent's instructions |
| LMH: look, mouse, hotkeys, the human way | LMH acts only by mouse and hotkeys; with Matrix Vision off it knows only the screen |
| Orders by approach 1, the game's own player commands | Orders; approaches 2 and 3 not built |
| Limit what the agent knows to what a player could see, when the switch says so | the sight filter and refusals, with Matrix Vision off only |
| The interface sees what is shared today (the player slots) | the Players strip unchanged; the agent gets the same shared fields of other players |
| A toolbar switch that makes the engine give the agent more data | Matrix Vision: on, every read and event gives the whole picture, the raw tools work; person only, agent told |
| The switch made with frontend-design | the skill is used for both switches' look, wording, warning and Guide entry |
| Where the Matrix Vision switch starts depends on single player or multiplayer | on for single player, off for multiplayer |
| Exactly what the Play and Sight switches do together | "The two switches": the six combinations and the tool table |
| Raw engine tools and script orders work on In sight too, but limited | "The raw tools with Matrix Vision off" |
| Wire is engine routes only; Hybrid for what no order can do yet; Sight renamed Matrix Vision (2026-12-09) | "The two switches"; every start on Hybrid |
| Agent play and sight options in the new game setup window | New battle: the Agent options |
| Random Quick Match: random map, size, 2 to 8 players, fixed teams, random settings | Random Quick Match |
| All of it in the app, not rondbg | `devtools/rondbg/`, `ui/`, `agent/` only |
| Update any documentation as needed | the list below |

### Documentation to update in the same task

- RoN-RV-Debugger: `README.md` (players: the two switches and their combinations, the Agent options, Random Quick Match), `docs/design.md`
  (§6 the window's toolbar, §8 the agent, §9 the engine, §11 testing), `docs/developers.md`,
  `docs/open-items.md`, `devtools/rondbg/README.md` (the new tools and refusals), `devtools/rondbg/UPSTREAM.md` (the engine
  now goes its own way: rondbg is no longer developed), the agent workspace: `agent/CLAUDE.md`,
  `agent/ronplay.md`, the play, online and debug skills, the ron-player agent, the tool descriptions in
  `devtools/rondbg/mcp_tools.py`.
- RoN-Engine-Atlas: every engine finding (the order paths and argument layouts, the hooks behind each
  event, the sight tests), with `topics.txt` and the census.
- RoN workspace: `AGENTS.md` (the RoN-RV-Debugger row, rondbg no longer developed, the headless-play
  line), `notes/headless-play.md` pointer, memory.

## Left to the builder

- How a group is built from ids without touching the selection (a `GroupOut` of our own, or
  `CommandPackage::add_group` + `add_command` with the command bytes); each order's argument layout.
- Which hooks give each event, the ring's size, how "enemy spotted" is throttled.
- Tool and option names, reply wording.
