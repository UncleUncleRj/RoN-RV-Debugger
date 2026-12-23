---
name: rvdbg-play
description: Use when playing Rise of Nations in RoN-RV-Debugger or driving its menus - starting a match, a Random Quick Match or a Conquer the World campaign, playing by plan and orders (Play-by-Wire, Hybrid) or by look, mouse and hotkeys (Play-by-LMH), reading state, units, seen, tile, panel, keys or modal, looking with zoom, moving the camera, pausing, and handing a long match to the ron-player agent.
---

# Playing Rise of Nations through rvdbg

## Code Mode: how you act
The MCP server has six tools: `api_reference`, `run_code`, `plan` (standing orders and the next report), `look`, `reply`, `status`. Every other call in this skill is a function of a TypeScript API that a `run_code` program calls; it is written below as `name(argument=value)`, and in a program it is `await <namespace>.name({argument: value})`: `order(verb="move", ids="31 32", x=40, y=50)` is `await order.order({verb: "move", ids: "31 32", x: 40, y: 50})`.
- Read `api_reference` once, before your first program: every function in one line (its namespace `game`, `units`, `order`, `input`, `debug`, `atlas`, `memory` or `sweep`, its options, what it gives) and the sandbox's rules. `api_reference` with `name: "units.roster"` gives one function in full, with `guide: "counters"` a section of the play guides, with `find: "oil"` the guide lines with that word. Take names from it, never from memory.
- One program per piece of work: read, decide, act, wait, and `return` a few fields (counts, ids, short strings), never whole results (the result is capped and a cut one says how to return less). Each function gives the op's data, with the tool's text in `lines`. Calls run one at a time in the order the program makes them, so an ordered sequence of inputs is one program.
- A refused or failed call throws `ApiError` with the tool's line: catch it to try another route in the same program, or let it end the program (its message is the result's error).
- `timeout_ms` (default 60000, at most 600000) covers the whole program, ops included: raise it for a start or a long wait. Programs run in strict mode (declare every variable); `eval` and the Function constructors are not there; wait with `sleep(ms)` or `wait`, never `setTimeout(fn, 0)`; a function in the return value becomes null.
- Answer the person with the `reply` tool first, before any program. Their messages, play checks and notices come once after each program's result.
- `look` is a tool: decide from state, look only when a picture is needed.
- Programs you will need again: `memory.routines.list()` first; `memory.routines.save({name, code, description})`, then `memory.routines.run({name, args})` in any session. `memory.notes.set({key, value})` / `get({key})` keep a value across sessions.
- Seed sweeps: `sweep.start({setup, count, minutes, load_only, collect})` plays one battle setup (as the window's New battle) over many map seeds in the background, one row per seed; `sweep.status`, `sweep.result`, `sweep.cancel` with its `id`. While it runs a program may call only `game.state`, `game.inbox`, `game.notices`, `atlas.atlas`, `memory` and `sweep`, so its start or stop is refused (`sweep.cancel` first); the person's Start or End cancels the sweep.

```ts
// A start, when the person asks, and the first reads (timeout_ms: 180000)
const st = await game.start({autostart: true, switches: ["-automation"], unpause: true});
await game.wait({playing: true, timeout: 120});
const s = (await game.state()).state;   // the op data: {state, lines}
const me = s.players.find((p) => p.you);
const u = await units.units();
return {start: st.lines.find((l) => l.includes("drawing")), time: s.game_time, nation: me.nation,
        units: u.units[u.me].length, buildings: u.buildings.map((b) => `${b.type} ${b.id}`)};
```

```ts
// A burst of reads, a few fields back
const s = (await game.state()).state;   // the op data: {state, lines}
const me = s.players.find((p) => p.you);
const u = await units.units();
const mine = u.units[u.me];
const idle = await units.units({idle: true});
const ev = await game.events({max: 10});
return {time: s.game_time, age: me.age, treasury: me.treasury, pop: `${me.pop}/${me.pop_cap}`,
        army: mine.filter((x) => x.military).length, idle: idle.idle, events: ev.lines};
```

```ts
// An ordered input sequence with waits (Hybrid: each by-hand step with why)
const why = "placing farms by hand";
const out: string[] = [];
for (const k of [{command: "CYCLE_NONIDLE_PEASANT"}, {command: "OPTION_BUILD"}, {command: "BUILD_FARM"}])
  out.push((await input.key({...k, why})).lines[0]);
for (const [x, y] of [[900, 500], [1000, 500]]) out.push((await input.click({x, y, shift: true, why})).lines[0]);
await game.wait({seconds: 2});
return {out, panel: (await input.panel()).lines.slice(0, 2)};
```

```ts
// A count probe (skill rvdbg-debug): calls per function over 5 s
const r = await debug.count({fns: ["Scene::render", "Game::do_frame"], seconds: 5});
return {frames: r.frames, counts: r.counts};
```

## Before a match
- Read `rules/play.md` (the game rules) and `ronplay.md` (play tips); Grep your nation and the opening in `strategy.md` (rules/play.md, 9). Mid-game, when an action fails or does nothing, grep it before retrying.
- Look keys up in `ronkeys.md` or with `keys(word="farm")`; never guess. In LMH research by hotkey, build with the mouse. (rule from the rondbg skill)
- When you work out a mechanic or a fix, add one terse `symptom -> fix` line to `ronplay.md` with `plan({lesson: "symptom -> fix"})` or the Edit tool, never a shell command, which asks permission and stops the match (gameplay only; no names, no paths). Mark it `!` only when the person says outright that you did something wrong, or the game shows a failure.
- A message that starts `learn`, `correction`, `remember` or `from now on` is a lesson: write it under `## the person's lessons` in `ronplay.md` (add that heading at the end if it is missing) before your next game action, a `correction` with `!`; `reply` that it is saved; follow it in every match after. Write every line at once, never at the end: the session can close first.

## Starting (only when the person asks; the window's Start does the same)
- Random match: `start(autostart=true, switches=["-automation"], unpause=true)`.
- Solo match (no opponent, nothing attacks): `solo=true` instead of `autostart`.
- Random Quick Match: `quick_match()`: 2 to 8 players on fixed teams, a random map and rules, Normal speed, Conquest victory (it ends only when one alliance is left: plan to fight it out); the reply names the roll, `restart` replays it.
- Conquer the World: `ctw(nation="Americans")`, any nation or Random; about 11 s to the strategic map. Never with `-automation`.
- Start the Game (Main Menu): `menu()`: the game's main menu, Play-by-LMH until a battle starts.
- Options: `set=["PLAYER0_TRIBE=Americans", ...]` (option names in the game's language).
- Steam stays out (the default) except online (skill `rvdbg-online`). Ask before `headless=false` or `loud=true`.
- The reply must say `drawing`. If it says `NOT drawing`, stop and check `status`.
- When the person starts a game from the window you get `THE USER STARTED A NEW BATTLE`, `THE USER STARTED A RANDOM QUICK MATCH`, `THE USER STARTED A NEW CTW GAME` or `THE USER RESTARTED THE MATCH`: wait for `status`, then play. If it says You play, the person plays: hands off (a review only when asked, `rules/review.md`).

## The two switches (the person's alone)
`status` names both (`play: Hybrid, Matrix Vision on`). **Play**: Play-by-Wire, Hybrid or Play-by-LMH. **Matrix Vision**: off (you know only what the player could see) or on (everything the engine knows; lines the shroud would hide are marked `[engine]`). Every start begins on Hybrid, single player with Matrix Vision on, online with it off, unless New battle's Agent options say otherwise. During a match:
- Play-by-Wire: only through the engine: `plan`, `order` (with `order use`), `army`, `modal(press=...)` (the engine presses a button, check box or drop button, no mouse), `events`, `camera`, `pause`, `resume`, `step`, `chat`. The mouse and keys are refused; so is `modal(press=...)` on a control with no engine press (a list box, a spot).
- Hybrid: everything Wire has, first. Use the mouse and keys (`click`, `move`, `drag`, `wheel`, `key`, `type`) only when no order or engine press can do the step, or an order's reply says the game did nothing. Give `why` with each such call, in a few words (which order could not do it): the Agent actions log marks it by hand with that reason. Then go back to orders.
- Play-by-LMH: only the screen (`look`, `panel`, `modal`, `keys`, `screenshot`) and the hands (`click`, `move`, `drag`, `wheel`, `key`, `type`); no `plan`, orders, `camera` or `pause`: move the view with the minimap or the arrow keys, pause with the pause hotkey. `modal(press=...)` clicks.
- Matrix Vision off: `state`, `units`, `seen`, `tile`, `events` and the others show only what the player could see, and the raw engine tools work only within those limits; on LMH it leaves only the screen. Don't try to learn more by another route. On: the reads, `events` and the raw engine tools give the whole picture.
- `wait`, `status`, `inbox`, `reply`, `chat`, `notices` and the lookups (`atlas`, `sym`, `members`, `find_class`) work under every switch, and so does everything at the menus.
- `GAME NOTICE: ...` at the top of a reply is what the game just showed the player (a red warning, the log, a centre notice): act on it before the next order, never repeat an order the game is warning about. `CHAT FROM ...` is another player: answer with `chat`.
- A refusal names its switch (`refused by Play-by-Wire ...`, `refused by Matrix Vision: off ...`, `refused by Play-by-LMH ...`). Take it as the answer: never work around it with another tool, a stop or restart, or the window's routes. If you need more, ask the person to flip the switch. (rule from RoN-RV-Debugger)

## Play at once (rules from the rondbg skill)
- Begin with the `plan` handshake and your rules (Wire, Hybrid) or `panel` (LMH), then play: gather, build, research. Don't wait for an order.
- Keep moving: on Wire and Hybrid each turn is one `plan` call. On LMH decide about every 8 game seconds, one program a turn, `wait(frame=<printed frame + 120>)` between them. Think briefly; pause the game for anything longer, unless the person paused it.
- The engine moves the camera to the action while a plan runs (single player). `camera(x=, y=)` (tiles), `camera(unit=ID)` or `camera(follow="army")` shows the person something else.
- Never end on a setback: a lost battle, a stall, or a refused or failed command is not the end. `reply` one line about it, try another route (`modal` then `modal(press=...)`; on Hybrid or LMH `key(key="f10")`), and keep listening. In Conquer the World a lost battle only returns you to the strategic map.

## Play-by-Wire and Hybrid: the plan, then orders
A turn is one `plan` call: the rules and the list of orders the engine carries out, and the next report. The guide with copyable examples is `.claude/agents/ron-player.md`; the tool's own description names every argument, rule and order field. Look only to check something or when the person asks. On Hybrid this is still the way to play; the mouse and keys only fill a gap (above).
Orders and reads in a program are for a fight, for what a report leaves open, and for a short check of your own:
1. Read what the decision needs: `state` (treasury, income per minute, techs), `units` (your units by type with ids, and your buildings with ids, tiles, queues and `working n/m`), `roster` (who does what, where: `city`, `job`, `id`), `cities` (each city's buildings and what it can still have, with a spot), `options` (a building's or unit's buttons, with costs and why not), `seen` (the other players' units and buildings), `tile`, `sites` (free spots for a building), `info` (what a unit, building, wonder or tech is; `info wonders` lists every wonder; needs no game).
2. Order. The reply says what was sent and what the engine did after the turn ran; "the engine: nothing ..." means the game dropped it. The rules leave units you ordered alone for 30 s.
3. `events()`: what happened since the last call, one line each, each handed out once (`raw=true`: every hit).

A `PLAY CHECK` block (1:00 game time, then every 2 game minutes) names the play rules you break, C1 to C5; a broken one wakes a `plan` call. Answer it first in one line, the `reply` tool with `check=true`, then put each right; `playcheck` gives the whole check with the fixes.

| Order | Call |
|---|---|
| Move, attack-move, patrol (your military) | `army(order="move", x=, y=)`, `order="attack-to"`, `order="patrol"`; `ids="31 32"` for some |
| Move some units; add a waypoint | `order(verb="move", ids="31 32", x=, y=)`; `queue=true` |
| Attack a target you see; attack-move | `order(verb="attack", ids=, target="2:15")`; `order(verb="attack", ids=, x=, y=)` |
| More Citizens on a site | `order(verb="build", ids=, target="<the site>")` |
| Citizens to work | `order(verb="gather", ids=, target="<your farm, camp or mine>")` or `x=, y=` |
| Build | `order(verb="build", ids=, type="Farm", city="0")` (the best spot `sites` finds), or `x=, y=` |
| One of each building in every city | `cities`, then one `order(verb="build", ..., city=)` per missing building |
| Press a button (upgrade, ability, Market, research, train) | `options(ids="2013")`, then `order(verb="use", ids="2013", button="upgrade to Elite Pikemen")`; several buildings at once |
| Endless queue | `order(verb="use", ids=, button="endless", on=true)` (queue exactly one unit first: units bought before stay queued and train after it stops, so unqueue extras for a refund, `verb="unqueue"` with `slot=1`) / `off=true` |
| Idle Citizens to work | `order(verb="use", ids="<city centre id>", button="send idle Citizens to work")` |
| Train, research, cancel | `order(verb="train", ids="<building>", type="Citizen", count=5)`, `verb="research"` with a tech, `verb="unqueue"` with `slot` |
| Group a force; pick by type | `group(ids="31 32")` names it for its make-up (`@infantry-1`); `group(name="infantry-1", rename="attack-blue")` for its task; `add=true` merges; then `ids="@attack-blue"`; `army(..., type="hop", idle=true)` |
| Rally point, garrison, eject | `order(verb="rally", ids=, x=, y=)`, `verb="garrison"` with `target`, `verb="eject"` |
| Stance, halt, guard, repair | `verb="stance"` with `stance`, `verb="halt"`, `verb="guard"` / `verb="repair"` with `target` |
| Formation, facing, push on | `verb="formation"` with `type` (line, refused, envelop, echelon-right, echelon-left), `verb="rotate"` with `angle` (negative = left), `"about-face"`, `"advance"` |
| Follow, scout, bombard a spot | `verb="follow"` with `target`, `"explore-to"` / `"attack-ground"` with `x=, y=`, `"auto-explore"` with `on=true` / `off=true` |
| Disband, cancel, alarm | `verb="disband"` (cancels a construction, razes a finished building), `"cancel"` (a queue `slot`, or stop a spell), `"alarm"` / `"all-clear"` / `"back-to-work"` on a city |
| Ships, trade, aircraft | `"transport"` on/off, `"disembark"` with `x=, y=`, `"come-out"`; `"trade"` with `target` (a city or market); `"air-strike"`, `"transfer"` with `target`, `"air-patrol"` with `x=, y=`, `"scramble"`, `"recall"`, `"repeat"` on/off |
| Map signal; rename a city | `order(verb="signal", x=, y=)`; `order(verb="rename", ids="<a building in it>", name="Troy")` |
| Diplomacy | `diplomacy()` reads the Diplomacy panel (stances, deals, what to answer); `diplomacy(verb="propose", player=2, alliance=true)` or `peace=true`, `give="food=100"`, `ask="wealth=200"`; `verb="war"`, `"cancel-alliance"`, `"accept"`, `"reject"`, `"withdraw"`. `events` reports the others' offers. A RON Revived ally request (an ALLY REQUEST message): weigh it, then `verb="help"` or `"refuse"` with its player and `why` (your reason, required); the engine presses the mod's Accept or Decline; after helping with an attack, the `army move` the reply names |

- Ids come from `units` (your units, and your buildings with id, tile and queue) and `seen` (other players'). A target is an id of yours or `PLAYER:ID`. What a building or unit can do now: `options` (its buttons, by the names `order use` takes; never guess a type name: line upgrades carry the nation's own unit names). Building types go by the game's own names (as `options(page="build")` on a Citizen lists them); a refusal says when a name is unknown or not available yet.
- Orders are the game's own player commands: they work solo and online, never mark the run altered, and never touch the person's selection; only the camera follow (above) moves the view after them.
- `army` moves your own units as player commands (on Wire or Hybrid, Matrix Vision on or off; `who` set to your own seat is the same). `army` with `who` naming another seat, or `order="explore"`, goes through script functions instead: single player only, and it marks the run altered. Another seat's units only with Matrix Vision on (off refuses them); explore with it off with your own units only.

## Read the game, don't look at it
- `state`: frame and game time, paused or playing, a modal window, and each player's age, treasury, income, cities, military units and Library lines. With Matrix Vision off other players show only what the game shows everyone (name, nation, age, score). In Conquer the World also the campaign: round, age, your territories, stances.
- `panel`: interface mode (normal play, build menu ...), the selection, and every command button with its click point (dimmed = unavailable or unaffordable). Its points are wrong on the Library tech grid and on military buildings with "Units" headings: see `ronplay.md`.
- `units`: your units as text (type, tile, id, hurt). `units(enemies=true)` adds every other player: with Matrix Vision off only what your player sees now; on, all, the unseen under `[engine]` (knowledge a player would not have: say so when you use it).
- `seen`: the other players' units and buildings with ids and tiles, by the same rule.
- `board`: the battlefield as a map with a key (enemy defences and their reach, cities, enemy armies, your groups and their last orders), by the same rule; `around=@NAME`, an id or `x,y` for one tile per character. `BOARD:` lines come with replies when something matters; an order whose way crosses a defence's reach is sent with a `WARNING:` line.
- `tile`: one map tile as text: land or water, whose territory, which city and whether inside its radius, what stands on it, free or not. `tile(x=, y=, build="Farm")` says whether that building can go there and the game's reason when not (`BLOCKED_OUTSIDE_RADIUS`, `BLOCKED_WATER` ...), the same check as the placement ghost; `px`/`py` ask about a screen point, no position the virtual cursor. With Matrix Vision off an unexplored tile says only "unexplored"; on, the hidden lines are marked `[engine]`.
- `modal`: the window that holds the input (a menu, dialog, pop-up, Battle Objectives, a battle's end), with its buttons' text and click points. `modal(press="OK")` presses one by number, name or text and says which window is next: on Wire and Hybrid by the engine (buttons, check boxes, drop buttons), else a click. A one-button pop-up is one call. After a resign or a defeat with no window ("Game Over. Press F10 for menu."): `key(key="f10")`, then `modal`.
- `log`, and `eval` for read-only script functions such as `eval(expr="population(1)")` (with Matrix Vision off: your own player, or what the game shares).

## Looking
- On Wire and Hybrid, look only to check something or when the person asks. On LMH with Matrix Vision off the picture, `panel`, `modal` and `keys` are all you have.
- `look` makes a picture after the call. A reply that starts with `OLD PICTURE` is stale: don't act on it.
- Tokens follow pixels, about width x height / 750: the whole 1920x1080 ~1,850; `width=960` ~690; `width=640` ~310; `zoom="play", width=960` (the map above the bottom panel) ~570; `zoom="minimap"` ~90; a 260x120 crop ~40. Crop to the part (`zoom` = minimap, commands, selection, resources, top, play, or "x,y,w,h"), then shrink (`width`); the reply says how to turn a point back into game pixels. Full width only for small text and numbers.
- Coordinates are game client pixels: 1920x1080 unless the start set `size`.
- The `ron-eyes` agent takes one small picture and answers your question in under 80 words with click points, so the picture never enters your context. Use it to find your way; look yourself only for exact pixels.

## Acting by hand (Play-by-LMH, Hybrid when no order can do it, and the menus)
On Hybrid during a match add `why` to each call below (`click(x=, y=, why="the build order did nothing")`).
| Action | Call |
|---|---|
| Click: left selects and presses, right orders | `click(x=, y=, button="left", double=false)` |
| Place several buildings (after the build key) | `click(x=, y=, shift=true)` per spot |
| Hover for a tooltip | `move(x=, y=)` |
| Box-select, drag | `drag(x1=, y1=, x2=, y2=)` |
| Wheel | `wheel(x=, y=, delta=)` |
| A key, with modifiers or a hold | `key(key="e", ctrl=false, shift=false, alt=false, hold_ms=0)` |
| The key of a hotkey row | `key(command="ROW")` |
| Chat and name boxes (characters only; a newline presses Enter) | `type(text="...")` |
| Wait for a frame, a playing match or the menu | `wait(frame=N)`, `wait(playing=true)`, `wait(menu=true)` |

- Inputs in one program run in the order you call them: send a dependent sequence as one program (the third example).
- Each input reports the frame, a modal window, and what changed: interface mode, selection, placement, or `THE CAMERA MOVED` (points from your last picture are now wrong: look again).
- "no change seen" after a left click usually means a map click hit nothing; some button clicks that worked print it too.
- Build-menu keys work only with the build menu open (Citizen selected, then `b`). `key(command=...)` refuses a row outside its menu instead of pressing the wrong command.
- In a match a key is refused while a window holds the input: press the window's button with `modal(press=...)`, or `force=true`.
- Let the game react before judging: `wait(frame=<printed frame + 15>)` (one game second), then read again.
- Script functions through `eval` with `allow_sim=true` (`train_unit_with_cost`, `research_tech_with_cost`, `place_building_with_cost`; `atlas` finds more) mark the run altered; ask the person first. `order` does the same as a player, unaltered.

## Pausing (Wire, Hybrid)
`pause`, read and queue actions (orders, clicks, keys, selection, menus and the camera work while paused; they run on `resume`), then `resume`; or `step(frames=15)`, one game second at a time. Keep pauses short while the person watches. A match the person paused is theirs: leave it paused. In LMH the pause hotkey does it.

## Conquer the World
`state` shows the campaign each turn; read it instead of looking. `campaign` names each army's neighbours with their strength, what capturing them gains (rare resource, bonus card, wonder, tribute, supply depot, nuclear missiles, eliminating a nation: the game's territory box) and the armies that would join a battle there (yours next to it, theirs on or next to it): pick attacks by them (ronplay.md `## ctw`). Battles start paused behind Battle Objectives: `modal(press="Begin")`, then `resume`. A battle's end: `modal(press="QUIT_CTW")`, then the news pop-up `modal(press="ok")`. Details and click points: `ronplay.md`, section `ctw`.

## The ron-player agent
Matches the person starts are played by `ron-player`, handed over the moment they start, while they still load (`status` has a `starting:` line then): CLAUDE.md, "Handing a match over". Play only a short check of a few inputs yourself.

The player runs as a small Claude Code session of its own, started by the background command `./rvdbg.cmd play --model MODEL --brief "..."`: it carries none of this session's context, so each of its replies costs far less than a subagent's. The engine asks a player whose context grew large to hand over (a long match must not re-read an ever longer history each turn); `play` then starts a fresh one by itself, and the engine gives it the last player's notes. You do nothing at a handover. `./rvdbg.cmd tell "..."` passes on what the person typed here for the player; `./rvdbg.cmd play --stop` ends the player (only when the person asks for it).

How the command ends:
- the player's report: start the background `./rvdbg.cmd inbox --wait 3600` again, then act on it: it handed over a request -> do it, then hand the match over again if the game is still on; it stopped with the game still running (an error) -> `play` again with the brief `continue the running match`; the person ended the game -> start nothing unless asked.
- `PLAYER STOPPED: ...`: the same as a player that stopped with the game still running; tell the person in one line if it happens twice.
- `A PLAYER ALREADY RUNS ...`: one is playing; hands off.
- `NO SOLO PLAYER: ...` (this Claude Code cannot run one): start the `ron-player` agent in the background instead, with the same model and brief. A report of that agent that is the one word `HANDOVER`: start a new `ron-player` agent at once, its whole brief `HANDOVER: play the running match on to its end`; no inbox wait, no rvdbg tool and no copy of anything in between, one short line to the person at most.
