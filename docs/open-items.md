# Open items

Wire play and Sight (0.2.0, 2026-12-02, `docs/wire-play.md`) left the items in the first section. The final review of 0.1.0 (2026-12-01) found no Critical issues; its eight Important findings were fixed before the merge. The Minor findings it left are in the sections after that, most likely to matter first.

## Debug sessions (0.5.0, 2026-12-08)

Design `docs/debug-sessions.md` ("As built" for the differences). Engine, host and UI tests pass (engine 805,
host 269, UI 103); nothing below has been seen live yet.

Not yet seen live:
- **Steam:** `SteamAPI_Init`'s return read by the hook (1 signed in, 0 with Steam not running), and
  `steam_signed_in` in `run.json`; an agent battle with Steam on, the hidden picture and the capture working with
  Steam's overlay.
- **Agent games recorded:** the headless message-box replacement and the You hooks together in an agent game;
  the CPU cost of the ring's 4 a second JPEGs when no viewer stream is open.
- **`installed.txt`:** rpc `modlist()` against the real `TheModManager`; a local and a Workshop mod listed; whether
  Workshop items arrive too late for the session's copy.
- **`match.txt`:** the setup and players of a real battle, a CtW battle and an online match (online it makes no
  game call: income per minute only when the Players strip had read its terms).
- **Crash** (RON Revived's crash test switch): `crash-filter` arrives; the incident has `game.dmp` (a few MB) and a
  `dump.txt` whose game thread is named from `rise_z.map`; RON Revived's filter still runs afterwards (its panel,
  its own `.dmp`, copied as `revived-crash\`); the `detached` only counts into the same incident (`seen 2 times`);
  how long the game is held (under 1 s); that RON Revived has no vectored handler that ends the process before the
  filter.
- **`game.dmp` in WinDbg** with `.sympath <game>\sbl`, `.effmach x86`, `.exr` / `.cxr` / `k`: named from
  `rise.pdb`, the same frames as `dump.txt`.
- **`threads()`** on the live game: the thread count, the `main` flag, an answer within 2 s during a match.
- **A level-2 report:** `dump.txt` starts with "Stack at the report"; ACCURATE works in the `Error::report` hook
  (else the frames are FUZZY's; the first should be `Error::report`, then its caller); the backtrace's cost. You
  play's open item stands: a forced level-2 report once closed the fullscreen game.
- **Message-log lines:** a level-1 report, a script error and a plugin error each show a `[Debugger]` line, light
  grey, readable; `game lines: N posted` counts them; an ERROR in a loop gives one line per 30 s with the count;
  Show errors in the game off gives none; the lines never reach the agent as `GAME NOTICE`.
- **Message boxes:** none shows during a match, visible or headless; at the menus of a visible You game a box shows
  (the original called through `NativeFunction`, other hooks running meanwhile) and the timeline says `(shown)`.
- **Freeze:** a real freeze makes an incident with a dump; a long load or a game window does not.
- **Severe mark:** both hot keys register (`0x5250`, `0x5253`); `Ctrl+Shift+F10` in a You game makes an incident
  with a dump and plays the sound when on; the button on the You card and in the debug status; Open folder and
  Open session folder open Explorer.
- **The agent's guess:** the agent wakes on `SEVERE PROBLEM`, reads `rules/incident.md`, writes `guess.md` without
  a permission prompt (the `Write` glob against the real `%LOCALAPPDATA%` path), and `incident.txt` then says
  `written (guess.md)`; past the cap no message and `no agent guess (limit)`.
- **Online, against a second machine** (not soloable): the debug status shows Multiplayer debug and the counts
  track; the timeline's mode lines each way; every player's commands logged, and their cost in a 4 to 8 player
  game; `waiting for another player` when the other player stalls over 1 s, and no freeze incident; a
  `[Debugger]` line only on this machine; no desync.

Known limits:
- A stack overflow or a fail-fast crash (`__fastfail`, CFG, `/GS`) never reaches `UnhandledExceptionFilter`: the
  crash incident comes from the game's end, without a dump.
- `game.dmp` is written by a 64-bit writer: WinDbg needs `.effmach x86` and `.cxr`, not `.ecxr`, for the x86
  stack. A 32-bit helper would give a native dump but means one more binary.
- For a level-2/3 report the box is answered at once; the shot and the dump come a moment later, so after a FATAL
  the game survives the shot may show the state after the answer (the report's stack is taken in the hook).
- Past the cap (20 incidents, 500 MB of dumps, under 2 GB free) a new problem's folder holds `incident.txt` only;
  past 20 incidents the agent is not messaged.
- While `process_turn` waits for another player, `Game::loop` is not re-entered, so `[Debugger]` lines wait; a
  line older than 10 s is dropped.
- Steam sign-in is often not known yet when the session's `installed.txt` is written.
- A new match whose frame counter starts below the last match's only delays freeze detection until the old
  number is passed.
- A player's colour in `match.txt` is the leader index + 1 (the game's list names colours only by number).
- Level-1 warnings that flood even with the throttle would need a per-minute digest line (not built).
- Agent games with Steam on show on the person's Steam profile as playing; Start with Steam is the way out.
- The status row's kind pill is cut to 34 characters (full text in its tooltip) to keep the toolbar's height.
- The UI check's "ready: the Claude Code banner" timed out once and did not repeat.

## You play (0.4.0, 2026-12-07, `docs/you-play.md`)

- **Next step (user's choice, 2026-12-07):** replay in the debugger: open a run's `recording\*.rcx` and
  step through it beside its timeline.
- **Conquer the World with You:** the hand-over at the campaign screen was not confirmed live. In the one
  run, the game's window was behind another window for the whole 60 s wait (an inactive game neither
  pumps nor draws), and the person's own settings play the intro movies; once in front, the game showed
  the person's saved Alexander campaign. Decide whether the wait should count only while the window is
  active, and check what the game opens when the profile has a campaign in progress.
- **Error reports at level 2 or 3** were not seen in a real game. A forced level-2 `Error::report` through
  `call` closed the fullscreen game about half a second after its box appeared, with no crash report;
  cause not found. Level-1 reports from the game were logged as warnings.
- Not seen live: Start the Game (Main Menu) for either player; a multiplayer match in a You run; the
  game-window rule against false freezes (added after a CtW battle logged one); the Play and Sight
  switches disabled during a You game (UI tests only).
- The agent's rule for reading run folders covers the default home only, not a `--home` run.
- At 3840x2160 a trigger writes about 11 MB (20 ring frames of ~560 KB plus the shot), so the 500 MB cap
  is reached after about 45 triggers.

## Notices and chat (2026-12-02, `docs/notices-and-chat.md`)

Seen live (a headless single-player battle): the log, red warnings and their folding (POPULATION LIMIT REACHED,
the 30 s "You are at your population limit!" reminder, "Citizen created." x4), the `train` reply's cap line, and
`chat` on Wire to everyone and to allies (the lines show in the game's log, accented letters included; no echo to
the agent). Not yet seen live:
- **Other players' chat arriving** (`Leader::receive_chat` for your leader; a computer player's taunts may come the
  same way) and its `to you` / `to N players` audience: needs a second human or an online match.
- **The setup room**: its lines (`SetupWin::add_chat`, the sender's name by `NetPlayer::get_name`), its system
  lines as notices, and `chat` there by typing (is the room's chat line focused for `type`? Does the room echo your
  own line, which is dropped for 15 s by its text?).
- **`chat` on Play-by-LMH** (the CHAT_ALL / CHAT_ALLIES / CHAT_ENEMIES hotkey, `type`, Enter): unit-tested only;
  the Play switch is the person's to flip.
- **Centre notices** (`IFaceMainBase::do_notice`) and scenario / instruction lines: hooked, not yet seen.
- Lines the agent's own jobs cause on the pump thread (an order's immediate refusal) are not seen by the hooks; the
  order replies carry those.

## Buttons, cities and the wishlist (0.3.0, 2026-12-03, `docs/buttons.md`)

Seen live (headless single player, Greeks): `options` on a City, Library, Barracks, Market, Castle, Citizens (main and
build pages), a Scout and a General; the person's panel unchanged after each; `order use` training, research, a line
upgrade (Elite Pikemen), Market sell and buy (one lot of 100), the endless queue on (with a unit queued), the City
Center's idle-Citizen button, a General's Create Decoys (a cast order taken); `sites` and `order build --city`; `cities`;
`units --idle`, working counts, `group` and `@NAME`; income per minute against the resource panel; `wait seconds`.
Not yet seen live:
- **An ability that aims** (a unit or a tile): sent with `target` or x, y as `Options::target_spell` passes them, after
  `GroupOut::validate_spell` on the group as the click does; only no-target casts were seen (Create Decoys left a cast
  order; Forced March acted at once and left none, so its reply says to check the notices).
- **Market `_500` and `_ALL`**: their flags (1, 2) come from the code order in `Options::exec`; the panel shows only
  the plain buttons, so `use` presses those.
- **`options` on a mixed or large unit group** (Generals first, `Options::purge`), and on another player's object (it
  is refused before any read).
- **`events` merging in a real fight**: unit-tested only.
- **`cities` with several cities** and a city with no room for a building.
- **`order use` online**: the commands are the same player commands as `order`; not run in a multiplayer match.

Known gaps:
- **Buttons with no Wire press yet**: disband, rename city, alarm, auto explore, transport, assimilate and the other
  codes `options` lists as "not by wire yet".
- **`cities` counts a building under construction as present**, and many-per-city buildings show as missing until the
  first one.
- **`step` over 900 frames** hits its 60 s wall-clock limit (older than this work); `wait seconds` slices its wait.
- The seeded `ronplay.md` reaches only a new workspace: an existing one keeps its notes (see below).

Deferred minors from the 0.3.0 review:
- `options`' `restored` flag compares the bytes it has just written, so it cannot catch a field outside the saved
  ranges; and only `options` reports it (`can`, `use`, `cities` ignore it).
- `queue_fail` (the global `can_queue` writes) is read but not put back by the options job.
- More than 64 units in `options` or `use` are cut to 64 without a word.
- `@NAME` is not expanded on `army`'s script path (`explore`, `who`): a raw error; `--type`/`--idle` are ignored there.
- A merged hit line takes its `[engine]` mark from its first hit only.
- `cities` and `sites` run long placement loops on the game thread (a full radius per type with no room); online that
  holds every player's frame for that time.
- `sites`' type is the bare building name; the MCP text's "as options page build names it" reads like "build Granary".
- `units --idle` ignores `who` and `enemies` without saying so.

## Wire play and Sight (0.2.0)

Not yet seen live:
- **The acceptance match was not played to a win.** Run 2026-12-02-012 played 33 game minutes on Wire + In sight by orders and events alone, but the match did not end: its Custom rules had no time-limit victory, and the scripted decision loop stayed in the Ancient Age.
- **City captured or lost events** (`Cities::capture_city`, its argument order from its messages only). They also carry no tile or name yet (the `Cities` list layout was not read).
- **Resources at the cap** (the leader block's `^ 0x8932` flag decoding). Resources low was seen.
- **The research/grant split.** `Leader::gain_tech` is "research done" only when called from `Build::finished` or `Build::queue_up` (`events.RESEARCH_SITES`, return addresses from the disassembly); everything else is "techs granted". Static only. The addresses are the stock exe's: a patched exe (CBP) may differ.
- **An attack order on an enemy at war** (command 0x04), and **repair** (sent as swarm-around with order 13, as the interface does). Attack on a player at peace is refused, as the interface refuses it.
- **`can`'s cost per call:** about 600 `can_make` calls per building in one job on the game thread, unmeasured. There is no cap on the ids per call.
- **Orders arriving on another machine** online, with no desync: needs a second player.
- **An enemy at the edge of sight** walking in and out of `seen` on In sight, compared with the picture.

Fixed from the logs of match 2026-12-02-003 (not yet seen live): the city-limit check, the cost and stock on
a "too few resources" refusal, the population line in `state`, dead ids left out of an order, the before/after
read of what units took, the squad note, `army explore` no longer moving the camera, a game closed under a
call answered in one line, and the person's `learn` / `correction` messages kept in `ronplay.md`.

Known gaps and bugs:
- **Garrison into a building that holds no such units** (citizens into a University or Temple) is sent and
  dropped by the game; no pre-check reads the building's garrison room or the units it takes.
- **Explore is a script order** (`unit_explore_order`, the run marked altered); the Scout's own auto-explore
  (`Options::do_auto_explore`) has no player-command path here yet.
- **Attacker attribution.** Two early hits reported own units as the attacker of an own citizen and an own farm (run 2026-12-02-012, 6:03); later lines named real attackers. Check `take_damage`'s attacker arguments (stack args 7 and 8, the attacker's id and player).
- **`count`, `trace` and `hooks` hidden-call totals reveal other players' activity on In sight.** The spec's table allows these ops on In sight, but their totals (and `trace`'s "calls seen" and hidden-call count) count every player's calls, against its anti-goal of knowing nothing the player could not. Decide: hide the totals, or accept them.
- **Fogged enemy buildings are hidden on In sight.** The game draws a building seen once in its last known state; In sight shows another player's building only while it is in sight now (`is_now_seen`), so the agent forgets what it scouted. Stricter than the game, never looser. A per-run "last seen" memory would fix it without a leak.
- **`ronplay.md` is seeded, not owned:** an existing workspace keeps its old copy, so it never gets the new `## wire` section. Only a new workspace has it.
- **No `rvdbg quick` CLI command**: Random Quick Match is reachable from MCP (`quick_match`) and the window only.
- On In sight, explored ground that is not in sight now still shows the land class (Forest included, from the block flag) and the territory owner as they are now, and a shown city its current owner, name and radius; `tile --build`'s verdict can name a building the player does not see. Whether the game keeps these from the player is not checked.
- On In sight, `trace` lines of your own objects' calls keep integer arguments, such as `take_damage`'s attacker id (possibly unseen); `watch --rw` names the AI's readers; `get` on your own record prints its `@0x` address. CtW rivals' tribute and strength are hidden by our call.
- **Re-probe: `damage_object` made no events in one live test though it calls `take_damage`** (`ScenarioFuncSet::damage_object` calls vtable +0x16C at `0x009F5C94`, `Object::take_damage` in all 13 vtables; the live "0 calls" was run 2026-12-02-009).
- With the unit-ceiling plugin (ids past 32767, or past 2000 units) the events' fixed per-player arrays and the units/buildings split by id are wrong, as in `units.py`.

Deferred minors (from the reviews):
- `rules._ROWS` has an `explore` row that names no op (explore is an `army` argument; `mode_rule` handles it).
- `mode_of` asks the game's status once per agent request, in every mode.
- `window` is in the Always row, so on LMH the agent may bring the game window forward or minimise it.
- After a single-player start reaches a multiplayer match, the window shows Engine until the agent's next request moves Sight to In sight.
- `op_start` sets `online` before it validates the Agent options.
- The toolbar's Random Quick Match label can stay on a later Quick Battle started from the game's menus.
- `orders`: `order_type_index` duplicates a name resolver; `gather_max` is read as a signed byte; `orderSizeVerdict` can be ambiguous online when 2n is near the command length; `--ids` before `x y` needs `--`; `takes()` swallows read errors; the outcome check matches the substring ": nothing"; an unreadable `is_enemy` reads "not at war".
- Granted techs coalesce into one line only when their entries are adjacent in the ring.
- `can`: the "already researched" reason can come before a more useful one.
- UI: no test for the switch's arming running out, and the Random Quick Match check does not see the agent start (`/host/agent/start`). Below about 1090 px the toolbar's tools wrap to a second line.
- Agent pack: `agent/CLAUDE.md` lost its short CLI-form note (size); `mcp_tools._raw()` wording and some long lines; `look`'s description could name `events` and `seen` and say Wire looks only to check.

## Host (`src/`)
- **Workspace in a chosen folder as it is.** Picking Documents, Desktop or an existing project writes the template straight into it and makes the whole folder the agent's working folder. Write into `<dir>\RoN-RV-Debugger` when the folder is not empty and has no `.rvdbg\written.json`.
- **Logoff or shutdown with a game running** leaves the game's settings files changed until the next program start (no `WM_ENDSESSION` handling). Run the shutdown order on `WM_ENDSESSION`.
- **Closing can take up to about 33 s with no sign**, and a relaunch meanwhile does nothing. Show that it is closing.
- **A file a newer template no longer owns** stays in the workspace (a dropped skill stays active). Remove it when its hash still matches `written.json`, else rename it `.old`.
- **`setup_check.py` and `claude --version` run outside the job object**: closing during the warm-up leaves Python building caches for up to 10 minutes.
- **An unpacked runtime is trusted forever**: one damaged by antivirus is never repaired.
- **No Content-Security-Policy** on the page (rondbg's viewer had one).
- **`--browser` mode**: the cookie reaches every 127.0.0.1 port in the person's browser.
- **`PUT /host/settings`** changes `gameDir` and `workspaceDir` without the checks setup runs.
- **Settings are saved without a flush.**

## Engine and agent pack (`engine/`, `agent/`)
- **ctw, battle and restart stop the running game before the coexistence refusal**, so the person loses the match and nothing starts. Run the check before the stop.
- **Coexistence is one-way**: rondbg cannot see this program. A developer who starts a rondbg game while one runs here gets the test settings saved as the "originals".
- **The `agent-event` hook exits 1 while the engine is down**, which shows as a hook error in the pane on every notification.
- **`RVDBG_ATLAS=bundled` can never work** (no bundled index ships).
- **`GetForegroundWindow` answers with the game's window for every caller** in a headless game, not only RON Revived.
- **The PLAY module check is not a guarantee** with RON Revived's `[debug] remote_control=1`.
- **The old `winmm.dll` RON Revived shows "Version ?"** in the window.
- **`tools/payload.py` copies the working tree**, not `git ls-files`.
- **`NOTICE.md` covers Frida only through its wheel's `COPYING`.**
- **The README's uninstall** leaves Claude Code's own traces of the workspace (its project entry and history).
- `engine/README.md` still describes the `config.json` game lookup (nothing writes it; the host always passes `RON_DIR`).

## UI (`ui/`)
- **Links in the terminal do nothing** in the window, after a dialog.
- **Settings Save writes back stale folder values.**
- **Minimising stops the game sound.**
- **Under 900 px with theater remembered**, the chip and banner show over the picture while the panel is also open.
- **`battle-options` is requested once a second** until it succeeds.
- **Prefs are saved 300 ms after a change**: closing inside that time loses the change.
- **Browser mode: a restarted host leaves the tab dead** (the per-start cookie changes).
- **Running setup again can end a running game** without a word.
- **The UI is dark-only** (rondbg followed the system light or dark).

## Not yet seen live
- The WebView2 window with a real game and the Claude Code panel (the window's start was checked with `--verify-host`; everything else ran in `--browser` mode). The panel under the game, its tabs, Ctrl+` and the Guide (2026-12-01) were checked on the built exe's page in headless Edge.
- Ctrl+` in the WebView2 window itself: headless Edge hands it to the page, but WebView2's own accelerator-key handling was not seen.
- The native folder dialog (Browse).
- Claude Code being closed by the pseudoconsole after the program crashes.
- Ending an orphaned game at engine start, after an engine crash.
- RON Revived's PLAY for the old `winmm.dll` build.
