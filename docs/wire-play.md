# Play-by-Wire: orders and events instead of looking

Design, 2026-12-01 (switches reworked 2026-12-02). Status: under review with the user; plan and build
follow. Applies to RoN-RV-Debugger only (its `engine/`, `ui/`, `agent/`); rondbg is no longer developed
and is not changed.

## Intent

The app's two play modes are to be two real ways of playing, not "every command" vs. "a short list":

- **Play-by-LMH** (look, mouse, hotkeys) plays as a person does: pictures, clicks, keys.
- **Play-by-Wire** plays as a bot does: the agent sends **orders** to the engine and gets **information**
  back from the engine's hooks, with little looking (user: "shouldn't involve much looking").

A second switch, **Sight**, decides how much the engine tells the agent: only what the player could see
in the game, or everything the engine knows (user: "a switch that enables the engine to give more data to
the agent").

Why: today Wire only means "nothing is refused" (`engine/rules.py` `LMH_OPS`). The agent still plays by
`look` + `click` (a picture costs ~300 to 1,850 tokens; clicks depend on the camera), information is
polled (`state`, `units`, `panel`), the one order command, `army`, goes through script functions that
change the game only on this machine, and nothing limits what the agent may read.

## Decisions taken with the user (2026-12-01 and -02)

1. **Orders go through the game's own player commands** (approach 1 below): the same `issue_*` functions a
   click ends in, so an order is a real player command: it travels online like a click, it is in the
   replay, and it can do nothing a player cannot.
2. **Two switches in the toolbar, both the person's alone:** Play (`Play-by-Wire | Play-by-LMH`) and Sight
   (`In sight | Engine`). What each combination does is in "The two switches" below.
3. **On In sight, the agent knows only what the player could see in the game**: its own side whole; other
   players only as the game shares them (the shared fields of the Players strip, `play.shared_view`);
   other players' units and buildings only while the player's side sees them (fog of war). **On Engine,
   the engine gives the agent more:** the whole picture, through the same tools.
4. **Where the Sight switch starts depends on the kind of game:** single player on Engine, multiplayer on
   In sight.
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

- No change to the online default for Play (an online start is LMH) or to who switches.
- No AI of our own: Wire gives the agent hands and senses; the agent still decides.
- Not all ~121 `issue_*` functions: diplomacy, market, tribute, chat and spells can come later.
- No change to rondbg (`devtools/rondbg`) or to the live checks that use it (`devtools/unit-stress`).

## Anti-goals (a failure even if it works)

- An order that changes the game outside the command stream (desync online, altered run, cheating).
- In sight leaking what the player could not see (a unit in the fog, another player's treasury) through
  any route: order replies and refusals, events, `units`, `state`, `tile`, error messages.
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

## The two switches

The switches answer two separate questions, so every combination means something:

- **Play: how the agent acts.** Wire: by orders to the engine. LMH: by mouse and hotkeys, as a person.
- **Sight: what the agent may know.** In sight: what the player could see in the game. Engine: everything
  the engine knows.

### The four combinations

| | **In sight** | **Engine** |
|---|---|---|
| **Play-by-Wire** | **A bot playing fair.** Orders; events and reads as text, limited to what the player could see. No memory reads. Looking allowed, seldom needed. | **A bot with the engine open.** Orders; events and reads give the whole picture, marked as engine knowledge; the raw engine tools and the script orders work. For debugging and testing. |
| **Play-by-LMH** | **A person at the keyboard.** Mouse and hotkeys; knows only what the screen shows (`look`, `panel`, `modal`, `keys`). No orders, events or text reads. This is LMH as it is today. | **A person with a debugger beside them.** Mouse and hotkeys to act, no orders; but the engine may be read: events, `state`, `units`, `seen`, `tile` with the whole picture, and the raw engine tools. For reproducing a bug by hand while watching memory. |

### Tool by tool, during a match

Y = works, Filtered = works, limited to what the player could see, Whole = works, whole picture marked
as engine knowledge, – = refused with a one-line reason naming the switch that refuses it.

| Tools | Wire + In sight | Wire + Engine | LMH + In sight | LMH + Engine |
|---|---|---|---|---|
| The screen: `look`, `frame`, `modal`, `panel`, `keys`, `screenshot` | Y | Y | Y | Y |
| The hands: `move`, `click`, `drag`, `wheel`, `key`, `type` | Y | Y | Y | Y |
| Orders: `order`, `army` (own units) | Y | Y | – | – |
| Reads: `state`, `units`, `seen`, `tile` | Filtered | Whole | – | Whole |
| `events` (pushed) | Filtered | Whole | – | Whole |
| The view and the clock: `camera`, `pause`, `resume`, `step`, `unpause` | Y | Y | – (minimap, arrow keys, the pause hotkey) | – |
| Script orders: `army --who N`, `explore` | – | Y | – | – |
| Raw engine: `eval`, `get`, `watch`, `trace`, `hooks`, `unhook`, `results`, `count`, `log` | – | Y | – | Y |
| Engine writes: `set`, `call`, `console` | – | Y (with `allow_write` / `allow_sim` as today) | – | Y (same) |
| Always: lifecycle (`start`, `stop`, `restart`, `battle`, `ctw`, `status`, …), the window and talk (`view`, `inbox`, `reply`, `say`), `wait`, the documentation (`atlas`, `sym`, `members`, `find_class`) | Y | Y | Y | Y |

Rules around the table:

- **Outside a match** (menus, setup, lobby) neither switch limits anything, as LMH works today.
- **Multiplayer limits come on top** and no switch lifts them: input only in an online start; `eval`
  with game effects, `set`, `call`, `console`, the script orders and `camera` stay refused in a
  multiplayer game (they run on one machine and desync the others). Wire orders work in multiplayer,
  since they are player commands.
- **Where the switches start:** a single-player start (solo battle, CtW, New battle) on **Wire + Engine**;
  an online start on **LMH + In sight**. A single-player start that joins a multiplayer match from the
  menus moves to In sight when the match starts, and the agent is told. **Our call.**
- **Online, moving either switch toward more** (to Wire, or to Engine) takes a second click within 4 s
  after a warning, and the switch shows amber, as the Play switch does today.
- **A change takes effect at once.** The agent gets a message naming the new combination and what it now
  may and may not use; `status` names both switches.
- **Looking in Wire** is allowed but not the way to play: the agent's instructions (`agent/CLAUDE.md`,
  `ronplay.md`, the play skill, the ron-player agent) say to play by orders and events and look only to
  check something or when the person asks.
- Event hooks run only while `events` may be used (Wire, or LMH + Engine); in LMH + In sight they are off.

### In the window

- The Sight switch sits beside the Play switch in the toolbar, the same kind of control; route
  `POST /api/knowledge`, the person's only, like `/api/playmode`. Look, wording (a short label for each
  combination), the warning, and the Guide overlay entry are made with the frontend-design skill.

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

- Units and buildings are named by the ids `units` prints; unit types and techs by their game names.
- An order a player could not give is refused before it is sent, with the reason in one line: not our
  object, a target we do not see (on In sight), an unknown type, a site where the building cannot stand
  (`tile --build`'s verdict, `BuildTypeData::blocked_site`), too few resources, a tech not available.
- `CommandManager::check_accept_issue` is asked first, as the interface does. A package holds 0x200
  bytes; an order too big for one turn is split over turns (Atlas: 128 single units do not fit one).
- The reply says what was sent (frame, command, ids) and, after the turn ran, what the engine did with
  it (moving, queued, or nothing and why when readable). Online it waits for the turn the command lands
  in, as input does today (`rules.order_wait_frames`).
- Orders do not touch the person's selection, camera or interface mode.
- `army` stays as a short form of `order` for the agent's own military (move, attack-to, patrol).
  `army --who N` (another seat's units) and `explore` (no command code) remain script functions: Wire +
  Engine only, single player only, and they mark the run altered as today. **Our call.**

## Information

**Events, pushed.** Hooks in the engine record what happens into a short ring the agent reads with
`events [--wait S]` (like `inbox --wait`; one line each, with frame, ids, tile): under attack (own unit or
building, `Object::take_damage`), unit trained, building finished, research done, age reached, citizen
idle, unit lost, building lost, enemy spotted, city captured or lost, resources low or at the cap. On In
sight only the player's own events and what it sees of others pass; on Engine also what happens to other
players. Which functions to hook is found by RE (`ron-re`, the Atlas first); each finding goes on the
Atlas.

**Reads, pulled.** `state`, `units`, `tile`, the Players data and a new `seen` (other players' objects,
with tiles) pass through one sight filter:

- On In sight:
  - own side: everything;
  - other players, allies included: the shared fields only (allies' units and buildings come through the
    sight test, which already includes shared vision: the `ally_mask` the `is_seen` tests read, Atlas
    `diplomacy.html`). **Our call.**
  - other players' objects: only those the engine says the local player sees, by the objects' own
    `is_seen` virtuals for that player (`UnitData::is_seen` 0x00607A60, `BuildData::is_now_seen`,
    `WorldData::is_seen`, `is_seen_wcoord`): the test the minimap and the sounds use (Atlas `hud.html`,
    `sound.html`);
  - terrain only where explored.
- On Engine: no filter. `state` gives every player's treasury, income, techs and queues; `units` and `seen`
  every player's units and buildings, in the fog too; `tile` what lies under the fog. Each such line is
  marked as engine knowledge.

## Constraints

- Orders run on the game thread (the pump at `Game::loop`), between turns, never from the RPC thread.
- Works with RON Revived and other plugins loaded, stock exe or `stock+4gb`.
- The agent's CLAUDE.md stays under ~10 KB (it loads every turn).
- Engine findings go on the Atlas in the same task; CRLF everywhere; `pwsh -File build.ps1 -Test` passes.

## Done when

- A solo match against the computer played start to end in Wire + In sight (the switch set by hand), with
  no `look` needed for the economy and army, and the run not marked altered by orders.
- Each cell of the tool table checked by tests (`engine/tests`), and the four combinations tried once live.
- An online check (orders arrive on the other machine, no desync) is a follow-up when the person arranges
  a second player; it is not needed to merge. **Our call.**

## Every change, checked against the user's requests

| The user asked | Made by |
|---|---|
| Wire: the agent sends orders to the engine | the `order` tool and `army` on player commands (Orders) |
| Wire: information from the engine's hooks, not looking | `events` and the reads (Information); the agent's instructions |
| LMH: look, mouse, hotkeys, the human way | LMH acts only by mouse and hotkeys; on In sight it knows only the screen |
| Orders by approach 1, the game's own player commands | Orders; approaches 2 and 3 not built |
| Limit what the agent knows to what a player could see, when the switch says so | the sight filter and refusals, on In sight only |
| The interface sees what is shared today (the player slots) | the Players strip unchanged; the agent gets the same shared fields of other players |
| A toolbar switch that makes the engine give the agent more data | the Sight switch: on Engine every read and event gives the whole picture, the raw tools work; person only, agent told |
| The switch made with frontend-design | the skill is used for both switches' look, wording, warning and Guide entry |
| Where Sight starts depends on single player or multiplayer | Engine for single player, In sight for multiplayer |
| Exactly what the Play and Sight switches do together | "The two switches": the four combinations and the tool table |
| All of it in the app, not rondbg | `engine/`, `ui/`, `agent/` only |
| Update any documentation as needed | the list below |

### Documentation to update in the same task

- RoN-RV-Debugger: `README.md` (players: the two switches and the four combinations), `docs/design.md`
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
