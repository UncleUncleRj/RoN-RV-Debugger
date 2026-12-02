# Play-by-Wire: orders and events instead of looking

Design, 2026-12-01. Status: design agreed with the user; plan and build follow. Applies to RoN-RV-Debugger
only (its `engine/`, `ui/`, `agent/`); rondbg is no longer developed and is not changed.

## Intent

The app's two play modes are to be two real ways of playing, not "every command" vs. "a short list":

- **Play-by-LMH** (look, mouse, hotkeys) plays as a person does: pictures, clicks, keys. Unchanged.
- **Play-by-Wire** plays as a bot does: the agent sends **orders** to the engine and gets **information**
  back from the engine's hooks, with little looking (user: "shouldn't involve much looking").

Why: today Wire only means "nothing is refused" (`engine/rules.py` `LMH_OPS`). The agent still plays by
`look` + `click` (a picture costs ~300 to 1,850 tokens; clicks depend on the camera), information is
polled (`state`, `units`, `panel`), and the one order command, `army`, goes through script functions that
change the game only on this machine.

## Decisions taken with the user (2026-12-01)

1. **Orders go through the game's own player commands** (approach 1 below): the same `issue_*` functions a
   click ends in, so an order is a real player command: it travels online like a click, it is in the
   replay, and it can do nothing a player cannot.
2. **What the agent knows is limited to what the player could see in the game** while the switch is on
   In sight (where it starts: single player Engine, multiplayer In sight, below): its own side whole; other players only as the game shares them (the shared fields
   of the Players strip, `play.shared_view`); other players' units and buildings only while the player's
   side sees them (fog of war).
3. **The window's Players strip keeps showing what it shows now**: it is the person's, not the agent's.
4. **A switch in the toolbar lets the agent know more from the engine.** Only the person flips it; the
   agent is told, as with the play-mode switch. Designed with the frontend-design skill.
5. All of it in the app; rondbg is not touched.

## Goals

- The agent can play a whole match in Wire with few or no pictures: economy, building, research, army.
- Every Wire order is a player command (`CommandManager` / `GroupOut::issue_*`), never a script function
  or a memory write; the same in solo and online; orders do not mark the run altered.
- Information arrives as events (pushed) plus a few filtered reads (pulled), each a short line.
- The knowledge limit is enforced by the engine daemon, not left to the agent's good manners.

## Non-goals

- No change to LMH's rules, to the online default (an online start is LMH) or to who switches play modes.
- No AI of our own: Wire gives the agent hands and senses; the agent still decides.
- Not all ~121 `issue_*` functions: diplomacy, market, tribute, chat and spells can come later.
- No change to rondbg (`devtools/rondbg`) or to the live checks that use it (`devtools/unit-stress`).

## Anti-goals (a failure even if it works)

- An order that changes the game outside the command stream (desync online, altered run, cheating).
- "In sight" leaking what the player could not see (a unit in the fog, another player's treasury) through
  any route: order replies and refusals, events, `units`, `state`, `tile`, `eval`, error messages.
- Changing the person's selection, camera or interface mode to issue an order (they watch the game).

## Approaches considered

1. **The game's own player commands (chosen).** The daemon queues orders; the Frida agent runs them on the
   game thread from its pump (`Game::loop`, `engine/agent.js` `pump`), building a group from the unit
   ids and calling the matching `issue_*`, which writes into the local `CommandPackage` (0x00E8FF88) that
   `CommandManager::process_turn` sends once per turn (Atlas `sync.html#commands`). The most work (each
   order type checked against the engine), but online-safe, replay-valid and fair.
2. Clicks and keys under the hood: an order becomes select + click. Little engine work, but fragile
   (camera, off-screen targets) and it moves the person's selection and camera: LMH in disguise.
3. More script functions, as `army` does today (`unit_move_order` & co.). Quick, but local only: desyncs
   online, marks the run altered, and scenario functions can do what a player cannot.

## The design

### Orders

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

- Units and buildings are named by the ids `units` prints; unit types and techs by their game names.
- An order a player could not give is refused before it is sent, with the reason in one line: not our
  object, a target we do not see (In sight), an unknown type, a site where the building cannot stand
  (`tile --build`'s verdict, `BuildTypeData::blocked_site`), too few resources, a tech not available.
- `CommandManager::check_accept_issue` is asked first, as the interface does. A package holds 0x200
  bytes; an order too big for one turn is split over turns (Atlas: 128 single units do not fit one).
- The reply says what was sent (frame, command, ids) and, after the turn ran, what the engine did with
  it (moving, queued, or nothing and why when readable). Online it waits for the turn the command lands
  in, as input does today (`rules.order_wait_frames`).
- Orders do not touch the person's selection, camera or interface mode.
- `army` stays as a short form of `order` for the agent's own military (move, attack-to, patrol).
  `army --who N` (another seat's units) and `explore` (no command code) remain script functions,
  allowed only with Engine knowledge, and mark the run altered as today. **Our call.**

### Information

**Events, pushed.** Hooks in the engine record what the player is told or could see, into a short ring the
agent reads with `events [--wait S]` (like `inbox --wait`; one line each, with frame, ids, tile): under
attack (own unit or building, `Object::take_damage`), unit trained, building finished, research done, age
reached, citizen idle, unit lost, building lost, enemy spotted, city captured or lost, resources low or
at the cap. Which functions to hook is found by RE (`ron-re`, the Atlas first); each finding goes on the
Atlas. Events from other players' objects pass the same sight test as reads.

**Reads, pulled, filtered.** `state`, `units`, `tile`, the Players data and a new `seen` (other players'
objects in sight now, with tiles) pass through one knowledge filter:

- own side: everything;
- other players, allies included: the shared fields only (allies' units and buildings come through the
  sight test, which already includes shared vision: the `ally_mask` the `is_seen` tests read, Atlas
  `diplomacy.html`). **Our call.**
- other players' objects: only those the engine says the local player sees, by the objects' own `is_seen`
  virtuals for that player (`UnitData::is_seen` 0x00607A60, `BuildData::is_now_seen`, `WorldData::is_seen`,
  `is_seen_wcoord`): the test the minimap and the sounds use (Atlas `hud.html`, `sound.html`);
- terrain only where explored.

### The knowledge switch (toolbar)

- A second switch in the toolbar beside `Play-by-Wire | Play-by-LMH`: **what the agent may know**, two
  positions: **In sight** and **Engine** (anything in the game's memory). Wording and look by
  frontend-design. Route `POST /api/knowledge`, the person's only, like `/api/playmode`; the agent gets a
  message on each change; `status` names it.
- **The switch decides what the engine gives the agent** (user, 2026-12-01: "a switch that enables the
  engine to give more data to the agent"). The limit to what a player can see holds only while it is on
  In sight. On **Engine** the same tools give the whole picture, each line marked as engine knowledge:
  `state` every player's treasury, income, techs and queues; `units` and `seen` every player's units and
  buildings, in the fog too; `events` also what happens to other players (their units trained, their
  buildings finished, fights out of sight); `tile` what lies under the fog; and the raw engine tools
  (`eval`, `get`, `set`, `call`, `console`, `watch`, `trace`) work again.
- **Where the switch starts follows the kind of game** (user, 2026-12-01), as the play mode's default
  follows online or not: a single-player start (solo battle, CtW, New battle) begins on **Engine**; a
  multiplayer start (`--online`, and any match the game reports as multiplayer) begins on **In sight**.
  The same rule for app mode and for developer probes of the engine alone. The person can flip it
  either way at any time. In a match In sight refuses the raw engine reads and writes:
  `eval`, `get`, `dump`, `watch`, `trace`, `hooks`, `count`, `set`, `call`, `console`, `units --enemies`,
  `army --who` (the list in `rules.py` beside `LMH_OPS`). At the menus and in the lobby everything works,
  as with LMH.
- In LMH the switch is shown dimmed (LMH reads only the screen whatever it says); `events` is refused in
  LMH and the event hooks are off then. **Our call.**
- Online, switching to Engine takes a second click within 4 s after a warning, as switching to Wire does.
- A match that becomes multiplayer after a single-player start (joining from the menus) switches to In
  sight when it starts, and the agent is told. **Our call.**

### Looking in Wire

`look`, clicks and keys stay allowed in Wire. The agent's instructions (`agent/CLAUDE.md`, `ronplay.md`,
the play skill, the ron-player agent) say to play by orders and events and look only to check something
or when the person asks.

## Constraints

- Orders run on the game thread (the pump at `Game::loop`), between turns, never from the RPC thread.
- Works with RON Revived and other plugins loaded, stock exe or `stock+4gb`.
- The agent's CLAUDE.md stays under ~10 KB (it loads every turn).
- Engine findings go on the Atlas in the same task; CRLF everywhere; `pwsh -File build.ps1 -Test` passes.

## Done when

- A solo match against the computer played start to end in Wire with the switch set to In sight (and the
  refusals checked), with no `look` needed for
  the economy and army, and the run not marked altered by orders.
- An online check (orders arrive on the other machine, no desync) is a follow-up when the person arranges
  a second player; it is not needed to merge. **Our call.**

## Every change, checked against the user's requests

| The user asked (2026-12-01) | Made by |
|---|---|
| Wire: the agent sends orders to the engine | the `order` tool and `army` on player commands (Orders) |
| Wire: information from the engine's hooks, not looking | `events` and the filtered reads (Information); the agent's instructions (Looking in Wire) |
| LMH: look, mouse, hotkeys, the human way | kept as it is; `events` refused in LMH |
| Orders by approach 1, the game's own player commands | Orders; approaches 2 and 3 not built |
| Limit what the agent knows to what a player could see, only when the switch says so | the knowledge filter and the refusals, on In sight only |
| The interface sees what is shared today (the player slots) | the Players strip unchanged; the agent gets the same shared fields of other players |
| A toolbar switch that makes the engine give the agent more data | the knowledge switch: on Engine every read and event gives the whole picture; `/api/knowledge`, person only, agent told |
| The switch made with frontend-design | the skill is used for its look, wording, the Guide overlay entry and the dimmed LMH state |
| Where the switch starts depends on single player or multiplayer | Engine for single player, In sight for multiplayer |
| All of it in the app, not rondbg | `engine/`, `ui/`, `agent/` only |
| Update any documentation as needed | the list below |

### Documentation to update in the same task

- RoN-RV-Debugger: `README.md` (players: the two switches, what Wire and LMH mean), `docs/design.md`
  (§6 the window's toolbar, §8 the agent, §9 the engine, §11 testing), `docs/developers.md`,
  `docs/open-items.md`, `engine/README.md` (the new tools and refusals), `engine/UPSTREAM.md` (the engine
  now goes its own way: rondbg is no longer developed), the agent workspace: `agent/CLAUDE.md`,
  `agent/ronplay.md`, the play, online and debug skills, the ron-player agent, the tool descriptions in
  `engine/mcp_tools.py`.
- RoN-Engine-Atlas: every engine finding (the order paths and argument layouts, the hooks behind each
  event, the sight tests), with `topics.txt` and the census.
- RoN workspace: `AGENTS.md` (the RoN-RV-Debugger row, rondbg no longer developed, the headless-play
  line), `notes/headless-play.md` pointer, memory.

## Left to the builder

- How a group is built from ids without touching the selection (a `GroupOut` of our own, or
  `CommandPackage::add_group` + `add_command` with the command bytes); each order's argument layout.
- Which hooks give each event, the ring's size, how "enemy spotted" is throttled.
- Tool and option names, reply wording.
