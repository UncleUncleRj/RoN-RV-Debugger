# rondbg: run, watch and play Rise of Nations headless

Starts the game hidden but drawing (headless), streams its picture and stereo sound to a loopback viewer and to
screenshots, takes virtual mouse and keyboard input that never touches the user's own devices, reads
state by the developers' own names from `rise.pdb` and `rise_z.map`, runs developer-console commands and
script functions, traces, counts and watches, and puts every setting back afterwards. An MCP adapter gives
an AI agent all of it, as TypeScript programs it sends with `run_code` (Code Mode, below). Design: `../../docs/design.md` (the app and its engine); how the engine's pieces fit:
`../../docs/developers.md`.

This folder is rondbg and RoN-RV-Debugger's engine in one (`UPSTREAM.md`). Run on its own
(Claude Code's `rondbg` MCP server, this CLI) it keeps its state in `%LOCALAPPDATA%\rondbg\state`
(`RVDBG_STATE` overrides) and serves its own viewer page; in the app (`RVDBG_APP=1`) the CLI is `rvdbg`,
the state folder is the program's and the window is the viewer (`UPSTREAM.md`, App mode). Below, `<state>`
is that state folder. It also plays by Wire and Sight (the `order`, `can`, `events`,
`seen` and `quick_match` tools, the two switches and their limits, below; design `../../docs/wire-play.md`;
Play has three positions, Wire, Hybrid and LMH, and Sight is the Matrix Vision switch).

- Target: stock `riseofnations.exe` (EE, TimeDateStamp `0x6674863F`, SHA-256 checked), or the same exe
  with the 4 GB (LAA) flag, whatever its header checksum; anything else is refused. `status`, `run.json`
  (`exe_variant`), the viewer and the MCP `status` say which: `stock` or `stock+4gb`.
- Mods: anything the RoN Plugin Loader loads runs as usual (checked with RON Revived in a game mirror).
- Never writes into the game folder. Test settings go into `%APPDATA%\Microsoft Games\Rise of Nations\`,
  backed up first and restored byte for byte at `stop`, at daemon exit, or by the next `start` after a crash.
- Here: Python 3.14 with the user-site `frida` 17.27.4, run with `python -P -E` (`-I` hides the user site).
  Code Mode's V8 (mini-racer) and TypeScript compiler: `python -P -E tools/codemode_deps.py` from the repository
  root, once (into `vendor/`, git-ignored). For testers: the RoN-RV-Debugger installer.

## Use

```
python -P -E devtools/rondbg/rondbg.py start --autostart "--switch=-automation" --unpause
python -P -E devtools/rondbg/rondbg.py view                 # live viewer as a Brave tab
python -P -E devtools/rondbg/rondbg.py screenshot
python -P -E devtools/rondbg/rondbg.py click 380 640        # client pixels, as in a screenshot
python -P -E devtools/rondbg/rondbg.py state
python -P -E devtools/rondbg/rondbg.py stop
```

The first command starts a background daemon (port in `<state>\port.json`, log in `<state>\daemon.log`,
viewer address in `<state>\viewer.json`). It exits after an hour without requests, stopping a game it
started. `shutdown` ends it at once and returns once the process is gone. After editing a file in `hooks/` or the
Python files, or changing `RON_DIR`, `shutdown` so the next command loads the new code and folder.

Every command prints at most `--max` lines (default 20); `--json` prints the raw reply. Options go after
the command name, `--max` and `--json` before it.

| Command | Does |
|---|---|
| `start [--autostart] [--solo] [--set KEY=VALUE] [--switch=WORD] [--steam] [--loud] [--logs] [--reveal] [--trace FN] [--unpause] [--loads] [--visible] [--no-draw] [--activation pointer\|patch]` | Start the game, headless unless `--visible` or `--loud` (below) |
| `start --online` | Online multiplayer: headless, Steam on, the main menu; Hybrid with Matrix Vision off (below) |
| `attach [pid]` | Attach to a running game (no settings touched, no headless) |
| `stop`, `shutdown`, `restore [--kill]`, `status` | Stop and restore; stop the daemon too; restore after a crash; state, drawing and capture counters |
| `look [--zoom PART] [--width W] [--quality Q]` | A picture of any part at any width (`minimap` is found where the game has it, also at the top right where RON Revived's folded interface puts it): `PART` is `minimap`, `commands`, `selection`, `resources`, `top`, `play` (the map above the bottom panel) or `x,y,w,h`; `W` resizes it (area average in the capture DLL; tokens follow pixels); the reply gives the arithmetic back to game pixels |
| `units [--who P] [--enemies]` | A player's units as text, grouped by type: tile positions, ids, how many are hurt (the object table, Atlas objects.html); `--enemies` adds every other player. With Matrix Vision off another player's units only when your player sees them now (`sight.py`, the game's own `is_seen` virtual); with it on all of them, the seen ones as the shroud shows them and the rest under a line marked `[engine] ` |
| `roster [--city NAME] [--job JOB] [--id N]` | What each of your units does and where (`roster.py`): Citizens by city and work (`Farms 6 of 10`), the army by place and task, the idle by class (Citizens with the nearest free work, Merchants with the free rare resources, Scouts, military, ships, aircraft, others); with a filter a line for each unit, at most `--max`; `--job idle` alone gives the idle lines. Read from each unit's order list (`unitorders.py`) |
| `seen [--who P]` | The other players' units and buildings as text, with ids and tiles: with Matrix Vision off only what your player sees now (units in sight, buildings in sight now, allies' when their sight is shared; one `sees` job on the game thread); on, all of them, the lines your player would not see marked `[engine] ` |
| `events [--wait S]` | What happened in the match, one line each (frame, kind, ids, tile), oldest first, each handed out once (`events.py`, `hooks/events.js`): engine hooks for under attack (`Object::take_damage`, one entry per victim per 5 s), unit trained, building finished, research done (called from the research-finished path; since 0.7.11 named as the game shows it in that player's age, with its Library line and level: `Thermodynamics (Science 1, Written Word)`) or techs granted (start, bonus and age techs: one line per player and frame), age reached, unit or building lost, converted or captured, city captured or lost (script damage, `damage_object`, goes through `take_damage`, so it should make under attack events; one live test saw none, unexplained), and the agent's poll once a game second for spotted (another player's object coming into your sight, once per object per 60 s; players whose sight you share left out; the first sweep after the hooks attach or a new match only learns what is in sight), citizen idle (your Citizens on the map with no order, the game's own `find_idle_citizen` test; Scholars never go idle, and before 0.7.11 were wrongly counted) and resources low or at the cap. A ring of 512 entries between reads (an overflow is reported; with Matrix Vision off without a number). With Matrix Vision off only your events and what your player saw of others at that moment; on, every player's, each line the shroud would hide marked `[engine] `. The hooks are off on Play-by-LMH with Matrix Vision off; `status` lists them and any that could not attach. `--wait` blocks for the first event that may be shown, like `inbox --wait` |
| `tile [X Y] [--px PX --py PY] [--build NAME] [--who P]` | One map tile as text, read-only: land class and water, the territory owner and the runner-up claim, the city it belongs to and whether it is inside a city radius, the objects whose footprint covers it (units, buildings, goods) with type and owner, free or not; `--build` adds whether that building could be placed there for player P and the game's reason (`BlockIndex`); default position the virtual cursor (below, Tile query). With Matrix Vision off: an unexplored tile says only `unexplored`; others' objects only in sight now, no runner-up claim, a city (and the city-radius mark) only when its centre is explored, marks of what changes (roads, trees, goodies, resources, docks) only while the tile is in sight now, building marks only under a shown building, nothing unnamed (an allowlist, `tiles.insight_view`), `--build` for your own player only; with it on the whole tile, the lines the shroud would hide marked `[engine] ` |
| `order VERB [X Y] [--ids ...] [--target [P:]ID] [--type NAME] [--count N] [--stance S] [--slot N] [--queue] [--siege]` | Play-by-Wire and Hybrid: your units or buildings by the game's own player commands (`CommandManager::issue_*`, `orders.py`, the `order` job in `hooks/orders.js`), the same in single player and online, the run not altered, the selection and camera untouched. Verbs: `move`, `attack` (a target, or attack-move to a tile), `patrol`, `guard`, `halt`, `stance`, `gather`, `build`, `repair`, `train`, `research`, `unqueue`, `rally`, `garrison`, `eject`; since 2026-12-09 also `follow`, `explore-to`, `attack-ground`, `air-patrol`, `flee-to`, `formation --type T`, `rotate --angle DEG`, `about-face`, `advance`, `auto-explore`/`transport`/`repeat` with `--on`/`--off`, `come-out`, `disembark`, `trade`, `air-strike`, `transfer`, `disband`, `cancel [--slot N]` (code 166: unqueue, or stop casting), `alarm`, `scramble`, `recall`, `all-clear`, `back-to-work`, `clear-rally`, and the leader's `signal X Y` and `rename --ids B --name TEXT` (`docs/pure-wire.md` "New Wire commands"). Ids as `units` prints them (several words or commas; `x y` before `--ids`, or after `--`). Refused in one line before anything is sent: not yours, a target your player does not see (with Matrix Vision off the same words as a missing one), a player not at war (attack), an unknown or unfitting type, a blocked site (`tile --build`'s verdict), a city at the city limit (`LeaderData::at_city_limit`, as the interface checks), too few resources (with the cost and your stock: costs rise with how many you own), a tech not available, a tech already researched (since 0.7.11: the reply names the line's next level), a build order for units that are not Citizens (the game would only move them; others with Citizens are left out and named), a full building or queue. Techs go by the name the game shows in your age as well (`Thermodynamics` = Written Word in the Industrial Age; `techlines.py`, from `Data\techrules.xml` and `alternatenames.xml`). An id of yours that is gone (dead since the last read) is left out and named; refused only when none is left. The reply: what was sent (frame, command, ids; soldiers of a squad go as its captain, and the line says how many units in how many squads), then after the turn what the engine did: for units, read before and after, how many took the order (a new first order, or a longer list) and what the rest still do, so an order the game dropped reads `nothing` even when the units are busy; for buildings the queue before and after (stance, rally and eject are not read back). 64 ids per command; more are split. Online it waits for the turn as input does |
| `plan [--json ARGS\|-]` | Standing orders and the next report (MCP tool `plan`): rules and orders the engine carries out by itself, then the command sleeps until the report; `-` reads the JSON from stdin (`planops.py`, `planclient.py`; design: `docs/standing-orders.md`). The person's Hold and Go on in the window are the op `plan_hold` (`POST /api/plan {"hold": true \| false}`), which takes no other source: the agent holds with `{"hold": true}` and cannot release the person's hold |
| `diplomacy [show\|war\|cancel-alliance\|propose\|accept\|reject\|withdraw\|help\|refuse] [P] [--peace\|--alliance] [--give R=N ...] [--ask R=N ...] [--attack Q ...] [--why TEXT]` | Battle diplomacy by the game's own commands (`diplomacy.py`). `show` (the default) is what your Diplomacy panel shows: each listed player's stance with you (or not met), your chat setting toward them, and the deals on the table with what to answer; with Matrix Vision on also the other pairs' stances, marked `[engine]`. `war` and `cancel-alliance` send the declare command (never the confirm window); `propose` sends the terms and Propose in one turn (a gift alone runs at once); `accept`, `reject`, `withdraw` answer a deal; `help` and `refuse` answer player P's oldest open RON Revived ally request with `--why`, the reason (required): the engine presses Accept or Decline on the mod's panel (`allypanel.py`; by order when there is no panel), `docs/ally-requests.md`; `show` lists the open ones. The read runs as a read; every verb runs on Wire and Hybrid and is refused on LMH |
| `campaign [VERB ...]` | The Conquer the World map by the engine (`campaign.py`, deferred calls in `hooks/campaign.js` and `hooks/deferred-calls.js`): `show` (phase, armies, territories, hand, the window the game waits on), `map [--max N]`, `wait [--timeout S]`; `move ARMY TERRITORY`, `stay ARMY`, `end` (then `modal --press Yes`), `fight`; `place`, `remove`, `build`, `buy`, `click TERRITORY`; `vassal`, `peace`, `ally`, `war`, `negotiate NATION`; `card CARD TERRITORY`, `buy-card`, `pick N`; `cancel`. With Matrix Vision off only what your side sees. On the map Play-by-Wire refuses the mouse and keys; refused on LMH |
| `can --ids B [B...]` | Your buildings: what each can queue now (unit types and techs), with cost and yes, or why not (not available yet, already researched, being researched, too few resources, queue full, not here now). Names as `order --type` takes them back. Own side only, so it runs with Matrix Vision off; another player's id or a unit id is refused as missing |
| `army ORDER X Y [--ids ...] [--who P]` | A short form of `order` for your military: `move`, `attack-to` or `patrol` to tile (X, Y) for every military unit of yours (or the ids), as player commands (Play-by-Wire and Hybrid, the run not altered; in single player the camera follows them). `--who P` (another seat's units; your own seat is the same as no `--who`) and `explore` have no player command: they go through the game's script functions (`unit_*_order`), single player only, and mark the run altered (`--who` starts the camera follow, `explore` does not); with Matrix Vision off your own units only, on LMH refused |
| `modal [--press N\|NAME\|TEXT] [--all]` | The window that holds the input now (Window::modal) in text: its class and caption, and its buttons with text and click points (rect_nonclient for a top-level window, else rect_client, added up the parent chain); `--press` presses one by number, name or text and reports the next window: on Wire and Hybrid a button, check box or drop button by the engine (its `on_left_click`, no mouse); any other control (a list box, a spot) is clicked, which Play-by-Wire refuses during a match and Hybrid marks by hand (`--why`); on LMH a click. The save window's Save button needs `--save` (the person asked for a save) |
| `camera [X Y] [--unit ID] [--follow army\|off\|IDS] [--jump]` | Move the view, not the game, for a user watching the viewer: to tile (X, Y), onto a unit, or follow units every 5 s. In single player every order that sends military units somewhere (`order` move, attack, patrol or advance; `army` move, attack-to or patrol; `army --who`) starts following them by itself; `explore` and the scout line (Scout, Explorer, Commando, Special Forces) do not; a manual move pauses it, `--follow off` stops it. Script functions `move_camera`, `jump_camera`, `center_camera_on`; the run is not marked altered |
| `ctw [--nation N]` | Close any game and start a new Conquer the World campaign of The Entire World as `N` (default Americans; any nation the game lists, or Random), on the strategic map in about 11 s: the game starts with the menu loop's next game set to Conquer the World (no main menu), the nation list and the nation's introduction are answered in the game, and two clicks remain. `state` then shows the campaign (round, age, your territories, nations not at peace). `restart` starts another new campaign. Needs a profile that has played before (else the game first offers a tutorial) |
| `restart` | Stop and start the same match again: the last start's arguments with every setup option and nation pinned to what the match drew; says whether the map seed, nations and all 27 options came out equal |
| MCP `quick_match [seed]` (no CLI command) | Close any game and start a Random Quick Match: 2 to 8 players (you and 1 to 7 computer players on random nations), fixed teams (2 to 4, never every player alone), a random map and size that fits the players, every rule random except `battle.NOT_OFFERED`, the game speed (always Normal), the victory (always Conquest: the match ends only when one alliance is left), the shortest time limits, an ending age at or below the start and rules that forbid fighting the whole match (`battle.quick_match`). The roll is the seed (given, or new); the reply and the status row's kind of game name the roll, and `restart` replays it. Starts on Hybrid with Matrix Vision on. The window's Start new game menu calls it (`POST /api/quick`); refused online |
| `pause`, `resume`, `step [N]` | Stop game time while reading and deciding (clicks, keys, selection, menus and camera still work; orders wait); let it run; run N frames (default 15, one second) and pause again |
| `inbox [--wait S] [--peek]`, `reply "TEXT" [--to N] [--check]` | What the user wrote in the viewer (below); answer them in the viewer's feed (`--check`: the last `PLAY CHECK` block) |
| `play --model M [--brief TEXT] [--folder DIR]`, `play --stop` | Run the match with stand-alone players, each a small Claude Code session of its own (`claude -p`), a fresh one at each handover, until one ends with a report, which is all it prints; `--brief` (else stdin, else a default) is what the first player is told, `--folder` the agent pack (default the working folder, else the engine's own). Runs in the command itself, as long as the match lasts. `--stop` ends the player and its runner. Exit codes and files: `docs/developers.md`, "Stand-alone players" |
| `tell "TEXT"` | A message for the player, kept as if the person had written it in the Talk box; the sender takes no messages by it |
| `notices [--max N]` | The game's latest lines for the player again (`gametext.py`, `hooks/game-text.js`): every line the message window shows (the log, `MessageWin::add_message`; the red scroll, `add_feedback`; `add_instructions`; `add_scen_message`), the centre notices (`IFaceMainBase::do_notice`) and the setup room's own lines, the same kind and text within 30 s folded with a count. New ones come first in every agent reply as `GAME NOTICE: ...` (handed out once); they never wake `inbox --wait`. Hooked under every switch position (the player's screen shows them); lines the agent's own jobs cause on the pump thread are not seen |
| `chat "TEXT" [--to all\|allies\|enemies]` | Say a line in the game's chat (at most 128 characters; a first `*!;:@/` gets a space before it). In a match on Play-by-Wire and Hybrid: `LeaderOut::issue_chat` on your leader, as the chat box's Enter (the game's flood check; sent when the command package grew); on Play-by-LMH: the `CHAT_ALL` / `CHAT_ALLIES` / `CHAT_ENEMIES` hotkey, `type`, Enter; in the setup room: `type` and Enter in both modes. Other players' lines reach the agent as inbox messages `CHAT FROM <name> (to everyone \| to you \| to N players \| setup room): ...` (match: `Leader::receive_chat` for your leader, not your own lines; setup room: `SetupWin::add_chat` with a sender, your own echo dropped for 15 s); they wake `inbox --wait` and need no `reply` |
| `view [--no-open]` | The live viewer: open it as a Brave tab (default browser without Brave) |
| `look [--zoom minimap\|commands\|selection\|resources\|top\|X,Y,W,H]` | See the game now: one throwaway JPEG (`%TEMP%\rondbg\look.jpg`, overwritten each time), made after the call; it says OLD PICTURE when only an older one could be had. `--zoom`: that part at full resolution as `look-zoom.png` (small things such as the minimap's explored patch vanish when a whole picture is shown scaled down) |
| `panel` | The command panel without a picture: interface mode (normal play, build menu ...), the selection by type, and each button with what it is for, whether it is dimmed, and where to click it |
| `keys [WORD] [--mode normal\|build\|script]` | The hotkey rows (row name, key, the menu it works in, what must be selected), without pressing anything |
| `clean-shots [--run R] [--keep WORD]` | Delete a run's saved screenshots, except names with WORD (the `look` picture goes at `stop`) |
| `screenshot [--name W]` | Keep a picture: the next drawn frame as PNG, with a JSON sidecar, in the run's `shots\` (for evidence or a report, not for looking). The viewer's Save screenshot is the user's own: it goes to `<Pictures>\rondbg\` (`RONDBG_USER_SHOTS` overrides), named by date, time, run and frame |
| `move X Y`, `click X Y [--right] [--double] [--shift] [--ctrl]`, `drag X1 Y1 X2 Y2 [--right] [--steps N] [--shift] [--ctrl]`, `wheel X Y N` | Virtual mouse (headless runs). `--shift` / `--ctrl` hold the key until the game has acted on the click (300 ms after it): Shift-clicks place several buildings in a row. A click on a window says which control it landed on, and when that control is disabled. In the game's save window the Save button (a left click or drag ending on it, Enter, a typed newline) is refused unless `--save`: only when the person asked for a save, which ends a match the engine started. |
| `key KEY [--ctrl --shift --alt --hold MS]`, `key --command NAME [--force]`, `type "TEXT"` | Virtual keyboard; `--command` presses a key-map row's key (`cycle_peasant`, `build` ...). A build-menu row outside the build menu, or a normal row whose key the open menu takes, is refused, not pressed (`--force` presses it). During a match a key is refused while a window holds the input (it would go to the window: Enter on the end of a battle pressed Quit), Esc excepted, `--force` presses it. A wrong row name is a lookup, not a failed action. `type` sends characters only (WM_CHAR): capitals and punctuation come through and letters never act as hotkeys; a newline presses Enter, `\b` Backspace. In the game's save window the Save button (a left click or drag ending on it, Enter, a typed newline) is refused unless `--save`: only when the person asked for a save, which ends a match the engine started. |
| `input-test` | Check from inside the game that its cursor and key queries answer only the virtual state |
| `state` | Game time, pause, modal window, and each player's name, nation, age, treasury and income, cities, military units and the four Library lines (Atlas `players.html`). With Matrix Vision off the other players (allies too) only as the game shows everyone: name, nation, human or computer, age, score, defeated; on, everything, those lines marked `[engine] ` |
| `playcheck` | The play rules checked against the match now (`docs/play-check.md` in RoN-RV-Debugger): unit-production buildings outside the city circles, camps, mines and farms inside one, a Merchant on every rare resource in your territory, no idle Citizens, Caravans with two cities; each holds or is broken, with the building or resource and the fix; then the reminders. The same check comes at 1:00 game time and every 2 game minutes after (3:00, 5:00 ...) as a `PLAY CHECK` block on the agent's replies |
| `info NAME... [--matches N]` | What a unit, building, wonder or tech is, from the data files that win (plugins in load order, then the game; `gamedata.py`): in a match your price now first, from the engine (one `costs` job: `TypeData::get_cost(r, who, -1, -1, 0, 1, -1)` per resource, the price the game charges and a refusal names, with your stock and what you lack), then the data's cost (units and buildings x10) as its base, upkeep per one owned, stats, the upgrade line, the nations that have it, the game's help text with its `$NUMBERn` filled from `rules.xml` (`helpnumbers.py`), and in a running game the damage multipliers from the engine's table (`Balance::return_modifier`, `0x00C06AFC`, attacker row by target column). `info wonders` lists every wonder with its effect. Names match loosely (plurals, spacing, a tech's name in later ages); an unknown name suggests the nearest. No game needed; allowed in every Play and Matrix Vision position |
| `atlas "QUERY"` | Search the Engine Atlas: page#section, evidence levels, matching text. Reads the local checkout when there is one, else the public site (riseofnations-dev.neocities.org, cached a day in `%LOCALAPPDATA%\rondbg\atlas-online.json`), else offline the package's copy; `RONDBG_ATLAS=online` forces the site |
| `eval "EXPR" [--allow-sim]` | One script expression via console `eval`, checked against the Atlas's script-function table first |
| `watch PATH [--rw] [--len 1\|2\|4] [--for S] [--n N]` | Hardware watchpoint on the main thread: who writes (reads) it |
| `wait frame N \| playing \| menu \| pump [--timeout S]` | Wait for a state |
| `unpause` | Wait for the match, then unpause it with console `go` if it is paused |
| `get PATH`, `dump PATH` | Read state (paths below) |
| `members CLASS`, `find-class RE`, `sym NAME\|RE` | Layouts, classes, symbols; no game needed |
| `console "LINE" [--allow-sim]` | A developer-console line; prints the lines it adds to the console |
| `trace FN [--n 20] [--for 10] [--ret] [--no-args] [--time [--slow 5]]`, `count FN... [--for 5] [--time [--slow 5]]`, `probe AT [--read R]... [--n 50] [--for 10] [--no-wait]`, `results [ID]`, `hooks`, `unhook` | Calls. `--time` times every call (QueryPerformanceCounter around the call, in the calling thread, `hooks/probes.js` `clock`): calls, total, mean, median, p90, max and the slowest `--slow` calls (frame and caller; `trace` with their arguments), the median exact up to 20,000 calls and from a uniform sample above; a timed `trace` stays on for all of `--for` and shows each of its first `--n` calls with its time. It needs a function's first byte. Plain `count` only counts, as cheap as before (live: about 1 us per call of a plain count, about 4.5 us of a timed one). `probe` hooks any instruction, inside a function too (the probe form, onEnter only), and records each hit's frame and reads: a register (`eax` .. `esp`, `eip`) or `[expr+off]` as a dword, `word [..]` or `byte [..]`, brackets nesting (`byte [[esi+4]+9]`; `probereads.py`), up to 16 reads and `--n` hits; `--no-wait` leaves it on (`--for 0`: until `unhook`) and `results ID` shows its hits. During a match `probe` needs Matrix Vision on |
| `log [--grep RE] [--tail 20] [--console]` | Captured debug output and answered pop-ups |
| `incident [N] [--file incident.txt\|dump.txt\|match-log.txt\|guess.md] [--find RE] [--chars 4000] [--guess TEXT\|-]` | A severe problem of this run (`incidentfiles.py`; default the newest): one text file of its folder, cut at `--chars` (at most 12000), or only the lines that match; `--guess` writes the agent's guess there as `guess.md` (at most 4,000 characters; `-` reads stdin). In a program `debug.incident({n?, file?, find?, max?, guess?})`. Files only, so every switch and a You game allow it |
| `set PATH VALUE --allow-write`, `call FN ARGS... --allow-write` | Write memory; call a game function on the main thread |
| `window front\|back\|min\|restore` | Place the window of a `--visible` run (`front` takes focus) |

### start

- **Headless** (the default): the window is created hidden, DWM-cloaked (never shown, wherever it is),
  `WS_EX_TOOLWINDOW|WS_EX_NOACTIVATE` (off the taskbar and Alt+Tab), at the bottom of the z-order, and never
  activated. It stays on a monitor: off every monitor the renderer stops with "Could not fetch active DXGI
  output!". The game draws only while `d3dgl.dll`'s `MessageHandler::is_active` is set, so the agent holds it
  at 1 by pointer (each pump pass and every 100 ms) and forces `MessageHandler::OnActivate` to "active";
  `--activation patch` (and the automatic fallback when the pointer gives no frames within 15 s) instead
  patches its two readers, `SGLSys::is_window_active` and the check in `D3D11GLSys::flip`, after checking
  their bytes. `start` reports which one is drawing. `--no-draw` keeps the window headless but never
  activated, so nothing is drawn (`devtools/unit-stress` uses it: drawing costs about 47 ms a frame).
- Headless also stubs `ClipCursor`, `SetCursorPos`, `SendInput`, `mouse_event` and `keybd_event` in the game,
  answers `GetCursorPos`, `GetKeyState`, `GetAsyncKeyState` and `GetKeyboardState` from the virtual state
  only, and answers message boxes (logged as pop-ups: OK, Ignore for Abort/Retry/Ignore, No for yes/no)
  instead of showing them.
- Settings written (unless `--loud`): `rise2.ini` `Fullscreen=0`, `Windowed Width=1920`, `Windowed Height=1080` (`--size WxH` for another),
  `Sound Enabled=1` when drawing with the capture DLL (`0` for `--no-draw` speed runs or without the DLL; WASAPI output is silenced on the host PC so only the viewer plays sound), and always `SkipIntroMovies=1`. `--reveal` adds `StartReveal=1`; `--logs` sets `rise.ini`
  `AllowLogs=1` and copies new `Logs\` files into the run folder.
- `--autostart` sets `autostart.ini` `[CONTROL] USEAUTOSTART=1`; `--set key=value` overrides options.
  `mapstyles` and `mapsizes` are checked against the game's own lists (the `[OPTIONS]` the game writes into
  `autostart.ini`, the stock lists without it) before the start: a plain name (`mapstyles=Great Lakes`,
  `mapsizes=Standard`) gets the game's full entry (`#ICON98Great Lakes`, `Standard (4-player)`), and a value
  the game does not list is refused with the close names (a wrong one would start another map with no error).
  In a match rondbg starts, player 1 (the agent's) is named Agent Smith unless `--set PLAYER0_NAME=...`
  says otherwise.
  `--solo` starts a match with no opponent (`numberofplayers=0`, the count is stored from 0; implies
  `--autostart`): the one player plays on with no victory screen, and `restart` replays it solo.
  `--switch=-automation` passes the switch with its dash (write `--switch=` with `=`).
- Steam is kept out by default (`SteamAPI_Init` returns 0); `--steam` lets it run. The agent calls
  `BCryptGenRandom` once before the game's first instruction (the start-up deadlock fix).
- `--unpause`: matches start paused when the profile option "Start Game Paused (solo only)" is on or
  `rise2.ini` `StartPaused` is set; the tool unpauses with console `go` and never edits the profile.
- `--loads`: logs every library load attempt from the first instruction (`log --grep ^load`).

### Picture, input and the viewer

- `capture/rondbg_cap.dll` (C, `pwsh -File devtools/rondbg/capture/build.ps1`, output git-ignored) is loaded
  by the agent on entry to `System::init`, before graphics and sound start. At the top of `D3D11GLSys::flip`,
  on the game thread, it copies the back buffer into one of three staging textures and maps finished ones
  without waiting; a worker thread encodes JPEG (stream) or PNG (screenshots) with WIC into the shared memory
  `Local\rondbg-frame-<pid>` (`framebuf.py`). The same DLL hooks WASAPI's `IAudioClient` / `IAudioRenderClient`
  vtables (`Local\rondbg-audio-<pid>`): while a viewer listens it writes mixed stereo 16-bit PCM (`<= 48 kHz`)
  into a 1 MiB ring, and unless `--loud` was given it passes `AUDCLNT_BUFFERFLAGS_SILENT` so the host PC's own
  speakers stay silent (`SysMessageHandler::OnActivateApp` is also held active so `DSSLSys::on_focus` keeps
  playing while hidden). Both video and audio copy only while someone listens. The DLL pins the modules of
  the objects it keeps (the device, its context and the swap chain: `d3d11.dll`, `dxgi.dll`; `dsound.dll` and
  `AudioSes.dll` for the audio hooks) until the process ends: at shut-down the game unloads `d3dgl.dll`, and
  with it `d3d11.dll`, while the graphics driver's threads still run (`bighuge_close`; the same with or without
  this DLL). Without the pins, a thread that ran on in `d3d11.dll` crashed the game on its way out.
- Input is posted window messages to the game window plus the faked key and cursor queries; each action
  waits a game pass or two between its parts and reports the frame, and whether a modal window was open
  before (the game may have taken the input) or after it. The pointer starts at the window's centre: at
  (0, 0) the game edge-scrolls the camera to the map corner.
- After each input rondbg lets the message pump run four more passes, then reports what changed in the
  interface: its mode (build menu), the local selection, a building being placed, and a camera move (the
  "find idle citizen" keys move it, so points read from an older picture are off). A left click or drag
  that changed none of these says so.
- `look` waits up to 3 s for a picture encoded after the call. Without a viewer stream the DLL encodes
  nothing, and the slot used to hand back the previous look's picture (frame 5894 at frame 6151, in 0 ms).
  When none comes, or the picture is more than 15 frames behind, the reply starts with OLD PICTURE and says
  whether the game drew meanwhile (capture problem) or not (the hidden window stopped drawing).
- The viewer (`viewer.py`) listens on `127.0.0.1:5185` (or the next free port) and shows the RoN-RV-Debugger
  window's own interface, `ui/` (`apppage.py`, `hostroutes.py`), without what needs the program: Claude Code's
  terminal, the setup, updates, the mark keys and the program's settings. The page's choices are kept in
  `<state>\viewer-prefs.json`. Every API route answers this machine only: the `Host` must be this server, an `Origin` this server's, and
  cross-site fetches are refused (no token, so the address never changes and an open tab reconnects to a new
  daemon by itself). It shows the MJPEG stream, live Web Audio sound (`/audio.pcm`,
  with a `Mute` / `Unmute` button and `M` shortcut; `Enable sound` if the browser pauses autoplay until your first
  click), the agent's pointer and clicks, the action feed, the debug output and pop-ups, and status (exe variant, game time, drawing, capture and sound
  counters, a warning when the picture is frozen 3 s behind the game). The picture pane is always 16:9 out of
  full screen: its column is as wide as the window's height allows and the feeds take the rest of the width
  (at least 340 px; narrow windows stack). Theater mode (the button beside full screen, `T`) spreads the pane
  across the page, capped at the window's height, with the players and feeds below; the choice is remembered.
  On the picture's bottom centre, the play controls: slower, play / pause, faster and the game speed as four
  notches (`Space`, `-`, `=`; `POST /api/control`). They work in a solo match only (off in multiplayer and
  online): pause and play are the console's `pause` and `go`, and each reaches the agent as a message (`THE
  USER PAUSED THE MATCH`: leave it paused); the speed is the game's own Game Speed Slower / Faster keys, so
  the game keeps its range, Very Slow to Fast (`TurnControl::speed`, +0x30, now in `status` as `speed`). The
  user's own buttons are not the agent: no switch limits them. They dim while the pointer rests.
  Under the picture, a Players strip (Hide / Show, remembered) shows eight tiles, one per lobby slot (the
  player's row in the game setup, `players` field `slot`; not the player number, which is the colour and differs
  whenever the colours are not in row order, as in a Random Quick Match), refreshed every second: name,
  nation, human, agent or computer (the agent's seat, the local player, reads Agent), team (`team`: 1-4, 0 no
  team), age, score (`LeaderData::score`; in a team game also the team score, `team_score`, as the score list
  shows it: the average of the team's scores), treasury and
  income, cities, military units (counted as the game's `num_military_units` counts them) and the four Library
  lines; empty seats read No player and keep the same width. The RoN-RV-Debugger window's tiles also hang a
  pennant in the player's colour (`colour`, from the game's `team_colors` table, so `alternatecolors.xml` shows)
  and show the nation's flag: `/api/flags` (`flags.py`) cuts the `flag_<nation index>` / `flag_<name>` cells a mod
  declares in `Data\setupwin.xml` (RON Revived's `art\revived\nation_flags.tga`) from the files the game would
  read, so a nation a mod adds brings its own flag; the stock game has none. In multiplayer (and any online run) the other players' tiles show only what the
  game shows every player: lobby slot, team, colour, name, nation, human, agent or computer, age (the Diplomacy window,
  `IFaceDiplo::draw_player_age`), score and team score (the score list) and defeated; their resources, army and
  research stay private, and only our own seat's tile is whole. Its buttons: `Mute` / `Unmute`, `Save screenshot`,
  `Restart game` and `End game` (each needs a second click within 4 s), `Start new game` (a menu: New battle
  or New Conquer the World campaign, each opening a setup window whose Start is the confirmation), theater and
  full screen (`F`) in the lower-right corner of the picture pane, and the Talk to Agent box above the action
  feed.

### New battle: the setup screen in the viewer

`Start new game` -> `New battle…` opens the settings of the game's single-player setup screen (`battle.py`,
`GET /api/battle-options`, `POST /api/battle`): up to eight players (player 1 the agent, with its name; the
others computers, each with nation, colour and handicap; one colour each, as the game gives), and the rules
in four groups: Game (Teams & allies, map, map size, game rules, difficulty, game speed, map seed), Rules,
Victory and Uneven teams. The lists are the ones the game writes into `autostart.ini`'s `[OPTIONS]` (its
language, a mod's nations included; stock English lists without one), the starting point is the file's match
section, and the last setup started is remembered in the browser. With Game rules on Standard the match start
puts every rule from starting resources on back to its default except cannon times
(`Game::init_rules_and_teams`), so the window shows those as "Set by Standard rules". Start closes any running
game and runs `battle` (an autostart with `-automation`, unpaused); an empty map seed draws a new one, a
number builds that map again (and Restart game replays it). The daemon checks every value against the game's
lists before anything starts. Autostart cannot set the computers' names (the game gives each a leader's
name) or the setup screen's check boxes, so the window leaves them out.

Teams: autostart.ini has no team key, and a match started from it alone has every player on no team in every
Teams & allies style (`GameInfo::init` sets team 8; the setup screen, which deals the teams when the style
changes, is skipped), so a Teams of 2 autostart played as a free-for-all. The window therefore has a Team
column, shown by the style: Teams of 2/3/4, Team Diplomacy, Cooperative Teams, Custom Diplomacy and Custom
Teams let each player pick 1-4 or Random (the game deals Random out by the style's team size, as its setup
screen does), the last three also None (no team; neutral in Team Diplomacy); Barbarians at the Gates! shows
the teams the game sets (the agent 1, the computers 2); the other styles have no column. A setup with every
team picked and only one side is refused. The picks travel as `PLAYERn_TEAM=1-4|Random|None` (also usable
with `start --autostart --set`): the daemon keeps them out of `autostart.ini` and `hooks/battle-teams.js` writes them into
the game's player slots on entry to `Game::init_rules_and_teams` (`Player::team`, game+0x78+n*0x8C), before
`Game::init_teams` reads them; `log --grep teams` shows the result and `num_teams`/`num_sides`. Restart pins
each team as the match dealt it, so a Random team stays the same.

Agent options: the window's Agent group sends `setup.agent: {"play": "wire"|"hybrid"|"lmh", "sight":
"insight"|"engine"}` (`battle.agent_options`; default Hybrid with Matrix Vision on, `engine`; anything
else refused). The battle
starts on those switches with no "switched" message, the reply names them, and Restart game starts on
them again (the start's choice, not a later flip). Online starts refuse Agent options.

### Talking with the agent

The viewer's Talk to Agent box (Enter sends) and its End game / Restart game buttons post to the daemon
(`talk.py`). End game stops the game at once and Restart game runs `restart`, without waiting for the agent;
New battle runs `battle` (above), and New Conquer the World campaign runs `ctw` with the nation picked in its
window (the game's own nation list: Random, then A to Z, so a mod's nations appear; remembered in the
browser); each also leaves the agent a message, as do the play controls' pause and play. The agent gets the
unread messages three ways: appended to the reply of whatever it runs next (CLI and MCP, lines starting
`MESSAGE FROM THE USER`, `THE USER ENDED THE GAME`, `THE USER RESTARTED THE MATCH`, `THE USER STARTED A NEW
BATTLE`, `THE USER STARTED A NEW CTW GAME`, `THE USER PAUSED THE MATCH`, `THE USER RESUMED THE MATCH`), from
`inbox`, and from `inbox --wait S`, which blocks until one arrives: an
agent that leaves it running in the background is woken when the user writes. `reply "TEXT"` shows the
agent's answer in the feed. Each typed message has a number, shown in the feed and in what the agent gets
(`MESSAGE FROM THE USER #12 ...`); the feed marks it "Read, no answer yet" once delivered and "Answered" once
the agent replies to it: `reply "..." --to 12` (MCP `to`) answers that one, a plain `reply` every message read
so far, `reply "..." --check` (MCP `check`) the last `PLAY CHECK` block (no message unless `--to` names it: the
check shows in the feed as "Play check", posted by the engine, and waits for that answer with
`Please answer the play check at 4:02 ...` on each reply). Other players' chat comes the same way (`CHAT FROM ...`, kind `chat`), and the game's own lines for the
player come first in every reply (`GAME NOTICE: ...`, above). Until then every reply the agent gets ends with `Please respond to message #12` (the number, not the
text again: the user's idea); the buttons' messages need no answer. Both directions go into `actions.jsonl` as `say` and `reply`.

### Online mode and play modes

- **The two switches** (`rules.PLAY_MODES`, `SIGHT_MODES`). Play, three positions: Play-by-Wire (`wire`)
  acts only by engine routes (orders, engine button presses, the camera, pause, step and resume, the
  game's chat command, and the reads the other switch allows); Hybrid (`hybrid`) has all of that plus the
  mouse and keys when no order or engine press can do the step, or an order's reply says the game did
  nothing; Play-by-LMH (`lmh`) acts only by the screen, mouse and keys. Matrix Vision, on or off:
  off (`insight`) the agent knows only what the player could see, on (`engine`) everything the engine
  knows; it works with every Play position. During a match each agent request is looked up in
  `rules.MODE_TABLE` (`Daemon.mode_of`); outside a match (menus, setup, lobby) everything runs in every
  position, and the viewer's own requests are never limited. A refusal is one line naming the switch that
  refuses it (`rules.refusal`): `refused by Play-by-Wire (engine routes only, no mouse or keys) during a
  match: ...`, `refused by Matrix Vision: off (only what the player could see) during a match: ...`,
  or `refused by Play-by-LMH ...`. Only the window changes them (`POST /api/playmode {mode}`, `POST
  /api/knowledge {sight}`), so the agent cannot; each change reaches the agent as a message naming the new
  combination and what it may use (`rules.COMBINATIONS`); the window shows a one-line caption for the pair
  (`rules.CAPTIONS`). `status` names both: `play: Hybrid, Matrix Vision on`. This folder's own
  browser viewer has the three-way Play only.

  On Hybrid each mouse or key call during a match (`move`, `click`, `drag`, `wheel`, `key`, `type`,
  `input_test`, and a `modal --press` that falls back to a click) takes a reason, MCP `why` or CLI `--why`
  (`rules.by_hand`); the Agent actions log marks the step by hand with it, or "no reason given". An engine
  press is not marked. The switch stays on Hybrid; the agent picks the tool per step.

  | Tools | Wire, off | Wire, on | Hybrid, off | Hybrid, on | LMH, off | LMH, on |
  |---|---|---|---|---|---|---|
  | the screen (`look`, `frame`, `modal`, `panel`, `keys`, `screenshot`) | yes | yes | yes | yes | yes | yes |
  | the hands (`move`, `click`, `drag`, `wheel`, `key`, `type`, `input_test`) | refused | refused | yes, with `why` | yes, with `why` | yes | yes |
  | orders: `order`, `order use`, `army` (player commands) | yes | yes | yes | yes | refused | refused |
  | reads: `state`, `units`, `seen`, `tile`, `can`, `options`, `sites`, `cities`, `playcheck`, `events` | filtered | whole, marked `[engine] ` | filtered | whole, marked `[engine] ` | refused | whole |
  | view and clock: `camera`, `pause`, `resume`, `step`, `unpause` | yes | yes | yes | yes | refused | refused |
  | script orders: `army --who`, `army explore` | own units only | yes | own units only | yes | refused | refused |
  | raw engine: `eval`, `get`, `dump`, `watch`, `trace`, `hooks`, `unhook`, `results`, `count`, `log`, `set`, `call`, `console` | limited | yes | limited | yes | refused | yes |
  | lifecycle, talk (`chat` included), `wait`, `status`, `incident`, the documentation | yes | yes | yes | yes | yes | yes |

  An op missing from the table is refused with Matrix Vision off. Where they start: every start
  (`start`, `battle`, `ctw`, `quick_match`, `start --online`) on Hybrid; a single-player one with Matrix
  Vision on, unless the New battle Agent options say otherwise, `start --online` with it off. A
  Main Menu start (`menu`) keeps Play on LMH until a battle starts. A single-player start that reaches a
  multiplayer match moves Matrix Vision to off once, when the agent's first request in it arrives,
  with a `NOTE FROM THE ENGINE` (`talk.py` kind `notice`): "This match is multiplayer: Matrix Vision
  moved to off." `restart` (and the viewer's Restart game) keeps the switches as they are at Restart, not the
  start's defaults or the battle's Agent options, and its reply and the agent's message name the
  combination; an online start keeps its own rules. `trace`, `watch` and `count` read the switches again
  before they answer: turning Matrix Vision off while they waited limits the reply, a switch that refuses them
  refuses it.
- **The limits for Matrix Vision off** (`sightlimits.py`, tables in `sightlimits_data.py`) change what goes in and comes
  out, not what may be done: `allow_sim` / `allow_write` and the multiplayer refusals still apply.
  - `eval`: every call checked before it runs against the 873 classified script functions: players yours,
    or any for what the game shares (age, score, name, nation, defeated); objects yours or seen now; tiles
    explored; functions that reveal the map, return others' facts or are unclassified are refused; no
    bare names, `;` or line breaks.
  - `get`, `dump`, `watch`, `set`: your own side (an allowlist of your `leaders.list` record's members and
    your `game.info.player` slot), the clock, the interface and the settings; other players' records,
    the seed, raw `va:`/`@` addresses and pointer walks refused.
  - `call`: only `Leader::can_pay`, `this` a named path of your own. `console`: an allowlist (reveal,
    explore and the object commands refused; `die`/`damage` only on the selection).
  - `trace`, `results`: calls on your own or seen objects shown, the rest counted ("N calls hidden");
    pointers masked. `log`: only named writers' lines; `log --console` refused.
  - `army --who` another seat refused; `explore` for your own units.
- **`start --online`** (MCP `start` with `online`): headless and drawing, Steam on (the online service signs
  in with Steam; the game folder's `steam_appid.txt` keeps it from relaunching through Steam), no autostart:
  the agent joins through the game's own menus and lobby. It starts on Hybrid with Matrix Vision off;
  every other start on Hybrid with it on. It refuses `--autostart`, `--solo`, `--set`, `--reveal`, `--trace`, `--unpause`, `--visible`,
  `--no-draw` and `--loud`. `run.json` records `online`.
- **Input in a multiplayer match** works only in online mode: clicks and keys become the game's own
  commands, sent to every machine like any player's (Atlas `sync.html#commands`). `order` and the
  player-command `army` work in multiplayer the same way. `console`, `eval`, `set`, `call`, the script
  orders and `camera` stay refused in multiplayer whatever the switches say.
- **The after-order wait.** Online an order runs a turn after the turn it was given in
  (`CommandManager::process_turn` sends the local package at the turn's end; each machine runs a turn's
  packages once all have arrived). So in online mode, after a click, drag, key or typed text in a match
  (no modal window open before it, not paused), the input waits until the game has run two turns' worth of
  frames (`TurnControl::turn_length`, +0x3C, read through `turn_control.turn_length`; 10 when unreadable),
  at most 2.5 s, then reports: `order wait: ran N of M frames (two turns)`, or `the match did not move`
  (waiting on another player). A solo turn is 1 frame; online the Atlas gives 6 to 15.
- **The viewer** says Online multiplayer in the status row's kind of game, hides Restart game and Start new game (End game stays), turns the
  play controls off, and
  shows the other players in the Players strip only as the game shows them to every player (above). In
  online mode, only turning Matrix Vision on needs a second click within 4 s after a warning; the
  switch then shows honey while it stays on. Play changes at once in every game: no position gives the
  agent more than Hybrid, where online games start. An online start keeps the person's Matrix Vision
  setting when the match starts.
- RON Revived's PLAY button on the loading screen counts input only while the game window is in front, which
  a headless window never is. It appears only in single player, so online games are not affected; for
  single-player runs with RON Revived set `[qol] play_button=0` in a mirror. With it on, every autostart
  (start, restart, the viewer's New battle) waits at PLAY, and neither a virtual click nor Enter reaches it.

### Tile query

`tile` (MCP `tile`; `MapOps.op_tile` in `mapops.py`, `tiles.py`, the `tile` job in `hooks/tiles.js`) answers for one tile:

- **Where**: `X Y` in tiles (as `units`, `army` and `camera` count them); `--px/--py` in game client pixels,
  turned into a world point by the game's own picking (`Console::find_cam_vec` 0x007C63A0, then
  `TerrainOut::convert_mouse_to_terrain` 0x00874840, as `Console::on_mouse_move` does); no position: the
  virtual cursor (headless runs). With a picked point it also prints the game's own cursor tile
  (`Console::cursor_x/cursor_y`, +0x320/+0x324, from its last mouse move) as a cross-check.
- **Terrain**: the tile mask (`world+0x138`, MASK_*) and the block record (`world+0x134`, WData 0x1C bytes per
  4 x 4 tiles); the land class as `WorldData::get_land(TCoord,TCoord,1)` (0x006B4C70) computes it, named by
  rules.xml's LANDS list; water is `mask & 0x30 == 0x20`.
- **Territory**: WData `+0x0F who` (leader index, -1 nobody, -2 a captured city's claim), `+0x10 who2` the
  runner-up; written by `World::compute_reg_territory` (0x006B0BB0). Players print from 1.
- **City**: the owner's live city nearest the tile whose radius (`CityData::get_radius`, 0x00738410, called in
  the job) reaches it, where the tile has MASK_CITY: `ObjectsData::find_city_at` (0x0065B870) without a
  building type, recomputed in Python from the city registry (`cities+0x10+0x1C p`, CityData `+0x0C/+0x10`,
  name `+0x90`). The game keeps no per-tile city.
- **Objects**: the block lists (WData `+0x08/+0x0A`, ObjectData `+0x2C/+0x2E`, a `-2` end naming a goods index)
  of the tile's block and its eight neighbours, as `ObjectsData::find_any_building_at` walks them; a building
  covers `x_size` x `y_size` (ObjectTypeData `+0x234/+0x238`) around its centre tile.
- **Placement** (`--build`): `BuildTypeData::blocked_site` (0x00636A50) at the tile's centre
  (`tile*192+96`, as `BuildTypeOut::draw_template` calls it for the ghost), who = P, then -1 and NULL. It
  stores nothing itself, but the city and building finds it reaches write `ObjectsData::find_dist` and
  `find_who` (`objects+0x1FC`, `+0x200`; scratch results that `Objects::walk_data` does not save, its range
  stops at `+0x1FC`); the job copies those 8 bytes before the call and writes them back after, inside the
  same main-thread job, so the game's memory ends as it was. No random numbers, no
  allocation. The cursor itself first snaps the point (`BuildTypeData::snap_center`); `tile` does not.
- It reads the whole map, seen or not, so it is a read in `rules.MODE_TABLE`: with Matrix Vision off
  filtered to what the player could see (the `tile` row of the command table), with it on whole with the
  hidden lines marked `[engine] `, refused on Play-by-LMH with Matrix Vision off. It is allowed in multiplayer: it changes no game state.

### MCP and Code Mode

`mcp_server.py` is a stdio MCP server (standard library only) over the same daemon, so CLI and agent share
one game. It lists six tools: `api_reference`, `run_code`, `plan` (the agent's turn in a match; it sleeps on a thread of its own, `planclient.py`), `look`, `reply` and `status`. Every other entry of
`mcp_tools.py`'s tools (most commands, plus `quick_match`, which has no CLI command; each tool's description
names what the two switches allow it) is a function of a TypeScript API, `<namespace>.<tool>({...})`
(`codeapi.py`: `game`, `units`, `order`, `input`, `debug`, `atlas`, plus `memory` and `sweep`), that a `run_code`
program calls. `look` returns the picture as image content (with `zoom` the PNG part). Requests from it are
logged with source `mcp`; the calls inside a program with the agent's source too.

- **`run_code`** (`code`, `timeout_ms`; CLI `run FILE.ts [--timeout MS]`): the op `run_code` (`codeops.py`) runs the
  program in the engine: `sandbox.py` transpiles it with the TypeScript compiler and runs it in a fresh V8 context
  (128 MB; `timeout_ms` default 60000, at most 600000, ops included) with only the API, `console.log` and `sleep`;
  strict mode, no `eval` or Function constructors, a guard in every loop. Calls run one at a time in call order
  (`Promise.all` too), each through the same argument checks and request path as the tool, so every switch and
  refusal holds; a refusal throws `ApiError` with the tool's line. The result is the program's return value and
  its log lines as TOON (`toon.py`), capped at 12,000 characters (`resultcap.py`, logs at most a quarter), then the
  game time that passed and the person's messages, once per program. A program past its limit returns its partial
  logs; an op it waited on finishes in the engine, and the next `run_code` is refused until it has.
- **`api_reference`** (CLI `api-reference`): one line per function and the sandbox's rules, then the sections of the guides; `name` gives one function in full (`"plan"`: that tool's whole text, with every rule's settings and the rarer verbs), `guide` one section of the guides, `find` the guide lines with a word.
- **Routines and notes** (`memory.routines.save/get/list/run/remove`, `memory.notes.get/set`; `routines.py`,
  `memoryapi.py`): plain files in `<state>\codemode\`, kept across sessions.
- **Seed sweeps** (`sweep.start/status/result/cancel`; `sweep.py`, `sweepops.py`): one battle setup on many map
  seeds in the background, one row per run, the table in `sweeps\<id>.json` beside the run folders.
- **A player's listing:** `RVDBG_TOOLS=player` lists the same six tools with the same arguments and shorter texts
  (`mcp_tools.PLAYER_TEXT`, at most 5,500 characters), and shorter server instructions, since a player re-reads them on
  every reply. `plan` leaves out its rules and rarer verbs there; `api_reference({name: "plan"})` has them. The
  stand-alone players (`play`) get it.
- **The classic tools:** `RVDBG_TOOLS=classic` lists every tool instead (`frame` among them), and the server falls
  back to them, with one line on stderr, when Code Mode's dependencies are missing (`codedeps.py`).

### Paths

`root ( .member | ->member | [index] )*`, where root is a data symbol from the map (`game`, `turn_control`,
`MiscAccess::console_win`, `player_profile`), `va:0xE37EC0[:Type]` (a stock VA, rebased on the live exe),
or `@0x12345678[:Type]` (a live address). A `.` through a pointer dereferences it.

### Safety

- The backup marker (`<state>\restore.json`) names its run and the game's pid; a run restores only
  its own marker, and nothing restores while that game still runs. Lifecycle commands run one at a time,
  and only one daemon runs at a time.
- Before the restore puts `autostart.ini` back, a run keeps the nation list the game wrote into it
  (`[OPTIONS] PLAYER#_TRIBE`, every nation it loaded, a mod's included) in `<state>\nations.json`, one list
  per game folder (`nationlist.py`). New battle, the start checks and Conquer the World's names read the nations
  from the game folder's own files first (`Data\rules.xml`'s `<TRIBES>` and each `tribes\` file's name, a
  switched-on plugin's copies ahead of the install's when the plugin loader is there), so a mod's nations are
  offered before any game has run; the kept list answers when those files cannot be read.
- Multiplayer (`game+0x820 & 4`): `console`, `eval`, `set` and `call` refuse; input too, except in online mode.
- Console commands outside a read/control list need `--allow-sim`; `eval` of anything but read-only script
  functions (`get_`, `is_`, `num_`, `population`, `score`...) needs it too; `set`/`call` need `--allow-write`.
  All of these mark the run `altered` in `run.json`, as do the script orders (`army --who`, `explore`).
  Input and `order` (with the player-command `army`) are ordinary play: they mark the run `played`.
- A game function that raises an exception is abandoned and reported; the game carries on.
- For agents: headless runs need no notification; send one before anything that shows a window, takes
  focus or plays sound (`--visible`, `--loud`, `window front`, `view` opening a browser tab). User decision,
  root `CLAUDE.md`.

## Run folders

Standalone in the RoN workspace `decomp/ron-ee-6674863f/runs/<yyyy-mm-dd>-<nnn>/` (git-ignored); elsewhere,
in the app, or with `RVDBG_STATE` set: `<state>\runs\` (`RVDBG_RUNS` overrides standalone): `run.json` (exe hash and variant, arguments,
settings written, start attempts and drawing method, what was restored, whether the run was altered or
played), `events.jsonl` (hook calls, debug output, pop-ups, agent errors), `actions.jsonl` (every action:
time, frame, source, arguments, result), `shots/`, `original-*.ini`, `game-logs/`, and `hang-<time>.txt` when
the game stopped answering the engine (every thread's stack, written once; then calls fail at once and `stop`
end-tasks the game: `rpclink.py`).

## How it works

`rondbg.py` (CLI) and `mcp_server.py` send JSON lines to `daemon.py` on 127.0.0.1. The daemon owns the
Frida session (`game.py`), resolves names (`symbols.py`, `pdbtypes.py`), formats values (`paths.py`), keeps
the rules (`rules.py`, `settings.py`), and runs the play operations (the `*ops.py` mixins of `Daemon`: frames,
input, viewer, Atlas, state, watch; `vinput.py` encodes input; `actions.py` logs actions and feeds the viewer; `atlas.py` indexes
the Engine Atlas). The Frida script (the parts in `hooks/`, joined by `game.py`) runs in the game and knows addresses only; `d3dgl.dll` addresses come from
its own map (`sbl\d3dgl.map`) as offsets from its load address.

- Main-thread work runs from hooks on `System::modal_idle` (menus) and `Game::loop` (a match).
- Frida does not fire other hooks on a thread inside a hook callback, so console replies are read from
  `ConsoleWin::text`.
- The game folder: `RON_DIR`, else `%LOCALAPPDATA%\rondbg\config.json` `{"game": ...}`, else the default
  Steam path, else any Steam library with app 287450.

## Testers

Testers get the RoN-RV-Debugger installer; rondbg has no package of its own. `ronkeys.md` (every hotkey, grouped by
what must be selected) is rebuilt with a game running: `python -P -E devtools/rondbg/make_ronkeys.py`.

## Tests

```
cd devtools/rondbg
python -P -E -m unittest discover -s tests
```

No game needed. They cover the symbol index, pdb types, paths, settings backup and crash recovery, console and
input rules, daemon replies with a fake game, start flags, the d3dgl offsets and the bytes the patch
fallback expects, the shared-memory reader against a fake writer, input encoding, the viewer's guard,
framing and stream following, the MCP protocol and tool schemas, the inbox and the viewer's POST routes,
key names, the interface-change report, zoom rectangles and the crop request, the play modes (LMH refusals in a
match, any command at the menus, the switch route), online starts and the after-order wait; app mode,
setup-check, teams, tiles, the kind of game, and Wire play and Sight: `test_modes` (the switch table, every op
classified), `test_orders`, `test_sight`, `test_sightlimits`, `test_events`, `test_can`, the Agent options and
Random Quick Match in `test_battle`; Code Mode in `test_toon`, `test_codeapi`, `test_sandbox`, `test_codeops`,
`test_routines` and `test_sweep` (those that run V8 are skipped without `vendor/`). The Orders, Sight and Events
parts of `hooks/` run in Node against fake memory (skipped without Node).
