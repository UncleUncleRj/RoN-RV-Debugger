# You play: the person plays, the debugger records

Design, 2026-12-04. Status: approach chosen by the user 2026-12-04 (logs and pictures now; replay in the
debugger as the next step). Applies to RoN-RV-Debugger only (`devtools/rondbg/`, `ui/`, `src/`, `agent/`); rondbg is
not changed.

**Changed in 0.5.0 (2026-12-08):** debug sessions (`docs/debug-sessions.md`) changed several decisions below:
Steam is on for every start, online games are covered, message boxes during a match go to the game's message
log, and the Recorder runs for the agent's games too. See "What changes from You play's decisions" there.

## Intent

The person wants to jump into a new game from the app and play it themselves: the game's own window front
and center, their own mouse and keyboard, the agent hands off. Meanwhile the debugger stays attached and
records everything about the match, so the agent can review it later and find bugs (user: "have it generate
logs that it can review later"). When an error or an important warning appears, the debugger keeps a
screenshot of that moment, so the review also sees what was on screen (user: "all of the rendering that the
game is doing as I'm playing is still being fed into the debugger somehow").

Today every game the app starts is headless: hidden, never on the person's screen, never touching their mouse
or keyboard (`docs/design.md` §1). A You match is the one exception.

## Decisions taken with the user (2026-12-04)

1. **No agent seat.** The user first asked for an agent in a second slot; it was dropped. Why: the engine
   builds a command's group only for the seat of the machine that sends it (`process_group`,
   `docs/research/orders.md` "The engine's own guard"), and computer players send no commands at all
   (Atlas `sync.html#commands`), so the agent's Wire orders cannot play a second seat.
2. **The game opens in its own window, in front, and takes the person's own input.** Not input forwarded
   through the app's picture.
3. **The logs are for the agent to review later**, when the person asks.
4. **A screenshot at an error or important warning**, from the game's own drawing.
5. **Message boxes are logged but never trigger a screenshot** (user: a shot on every message box "seems
   excessive").
6. **Recording is On by default when the person plays** (user: "switch recording to On by default when a
   Player is playing").
7. **Build order:** logs and pictures first (this design); replaying the recording inside the debugger comes
   right after as its own step (Next step, below).
8. **The person can choose themselves as the player before any game start** (user: "let me choose myself as
   the player before any game start").
9. **Conquer the World as You: the game opens at the Conquer the World campaign screen and the person takes
   complete control there** (user: "just let it load the game into the menu and hand over complete control to
   me at the CtW Campaign screen - that way you have no other setup to do"). No nation window, no setup by
   the engine past that screen.
10. **A new start, "Start the Game (Main Menu)":** the game opens at its main menu. For the agent it is LMH
    only until a battle starts; then the Play switch can be used (user: "LMH only until battle starts, then
    the switch can activate"). With You, the person has the game from the main menu on.

## Goals

- One choice before every start: **Who plays: Agent | You.** Agent is today's behaviour. Every start item
  offers it: New battle, Random Quick Match, New Conquer the World campaign, and the new **Start the Game
  (Main Menu)**.
- A You match runs in the game's own window, in front, with the person's own display and sound settings;
  their mouse and keyboard drive it; the debugger stays attached from the first instruction to the end.
- Everything about the match lands in its run folder: the game's recording, a timeline, the game's logs, the
  plugins' logs, screenshots, and a summary written for the agent.
- Screenshots at errors and important warnings, a few seconds of frames before each, and a **mark key** the
  person presses for things that look wrong but raise no error.
- When the match ends, the agent is told where the logs are; it reviews them when the person asks.

## Non-goals (this version)

- An agent in another seat (decision 1).
- Online matches. Every start here keeps Steam out, as single-player starts do today, so the game's
  multiplayer menus cannot sign in; online play stays the engine's own online start (`start --online`), with
  its rules. **Our call.**
- Recording Conquer the World battles: the game never records them (`game+0x822 & 0xA`, Atlas
  `sync.html#replays`), and forcing it there is out of scope. The summary says so.
- Replaying the recording in the debugger (Next step).
- Video of the whole match.
- The agent commenting live while the person plays.
- Any change to rondbg (`devtools/rondbg`) or RON Revived.

## Anti-goals (a failure even if it works)

- **The person feels the debugger:** lower frame rate or stutter they notice, their mouse or keys taken, focus
  stolen mid-match, a window of ours over the game.
- **The agent acts in the person's match:** input, orders, pause, speed, camera, memory writes.
- **The person's profile is edited** (the Record games option stays as they set it), or a changed setting is
  left behind after the run.
- **The disk fills:** a warning that repeats every frame must not make hundreds of screenshots.
- **Writing into the game folder.** Reading RON Revived's and the loader's logs there is fine.

## Approaches considered

For running the game, one sensible way, chosen: **the debugger starts the game as it does today, in a You
mode** (attached, autostarted from the start windows), but shown in front with the person's settings and
input. The others do not fit:
- Starting the game without the debugger attached gives no way into the game's drawing or its error reports:
  no screenshots, no error triggers, no command timeline.
- Attaching to a game the person starts themselves loses New battle's setup and misses the loading.

For how far "review later" goes, the user chose:
1. **Logs and pictures (chosen, this design).** The agent can tell what happened, when, and what was on
   screen; not what was in memory at that moment.
2. Logs and pictures plus replay in the debugger: play the recording back hidden, fast-forward to a moment,
   pause, read memory. Finds causes, not only symptoms, but it is a separate piece of engine work (driving the
   game's playback) and the replay cannot jump, only fast-forward. **Next step**, using the recordings this
   design makes.

## Starting a You match

**In the window.**
- **Who plays** is one setting, visible before every start and remembered between sessions (host settings).
  Where it sits (the Start new game menu, each start's window, or both) is the designer's call, made with
  the frontend-design skill in the window's style. What each start does:

| Start | Who plays: Agent | Who plays: You |
|---|---|---|
| New battle | As today. | The battle from the window's settings starts (autostart) and is the person's. |
| Random Quick Match | As today. | The rolled match starts and is the person's. |
| New Conquer the World campaign | As today (nation window, the engine sets up the campaign headless). | No nation window. The game opens, the engine gets it to the Conquer the World campaign screen (the one the main menu's Conquer the World button opens), and hands over there; the person chooses the campaign and everything after. |
| Start the Game (Main Menu), new | Headless at the main menu. The agent plays the menus by LMH; the Play switch is locked on LMH until a battle starts, then unlocked (it stays on LMH until the person flips it). Matrix Vision as for any single-player start (on). | The game opens at the main menu (RON Revived's PLAY pressed by the engine, as for every start) and is the person's from there. |

- Restart game replays the same start with the same Who plays (for CtW You and Main Menu You: the game opens
  at the same screen again).
- With You, New battle's Agent options group (Play, Matrix Vision) does not apply and is hidden or disabled; a
  **Recording** switch (On by default) takes its place.
- Restart game replays the same match, You again, with Recording as it was.

**In the engine.** The start operations (`op_battle`, `op_quick_match`, `op_ctw`, a main-menu start, and
`op_start` under them) take a who-plays argument (name is the builder's). A You start is built on the existing `loud` and `logs`
paths (`devtools/rondbg/game.py` `start`):
- Not headless: no cloak, on the taskbar, drawing normally.
- The person's own `rise2.ini` display and sound settings: none of `QUIET_RISE2` (fullscreen stays fullscreen,
  sound stays on, intro movies as they have them); sound to their speakers, not muted in-process.
- `logs`: `AllowLogs=1` in `rise.ini` for the run, the game's logs copied into the run folder afterwards (as
  today).
- Brought to the front once its window exists, with focus (the host grants foreground rights, e.g.
  `AllowSetForegroundWindow`, since the person just clicked in the app).
- **Off for You** (check what the `loud` path already turns off; anything still on must go): the hooks that
  keep the person's devices away from the game ("hands off the person's devices", `devtools/rondbg/hooks/headless.js`), and the
  message-box replacement (`MessageBoxTimeoutW` / `MessageBoxIndirect*`). Message boxes show normally and are
  logged (caption, text, time).
- **Kept:** RON Revived's PLAY button is still pressed by the engine (an autostart waits for it otherwise);
  Steam kept out as in other single-player starts (our call); the capture DLL loads, at a low rate (below).
- The person's profile option "Start Game Paused (solo only)" is respected: no `unpause`/`go`. The match is
  theirs.
- `PLAYER0_NAME`: not the agent's name (`AGENT_NAME`, `op_start`); the builder checks what the game uses
  without the key (expected: the profile's name) and keeps that.
- `run.json` records who played (`you`), Recording on or off, and how the run ended.

**Conquer the World as You: reaching the campaign screen.** Today's `op_ctw` cannot be reused: it clicks
fixed points of a 1920x1080 window with virtual input, and virtual input needs a hidden window
(`devtools/rondbg/inputops.py`: "virtual input needs a headless run"), while a You game has the person's own display
settings (perhaps fullscreen, another size) and real input. One step is needed, the main menu's Conquer the
World button, done in a way that:
- works at any window size and in fullscreen (no fixed points: either call what the button calls, on the
  game thread, or press the button found in the window tree, `devtools/rondbg/windows.py`);
- does not move the person's cursor or fight their mouse (if it is a press, the person's input is held off
  for that moment only and given back at once);
- stops there: the `ctwskip` nation preselection and the New Campaign step are not used for You.
Which of the two ways is the builder's, after checking the Atlas (`menus.html`, `conquest.html`) first. The
handover happens once the campaign screen is up; if it does not come up within the start deadline, the
person gets the game at the main menu and the timeline and the window say so.

**Start the Game (Main Menu) for the agent.** A headless start without autostart (as `op_start` does without
`--autostart`), Steam kept out. The Play switch shows LMH and is locked while no battle runs; the window says
why ("LMH until a battle starts"). When a battle starts the switch unlocks and stays on LMH; the agent is
told, as for any switch change, and the person may flip it. If the agent returns to the menus, the switch
locks on LMH again. Matrix Vision follows the single-player rule (on); a multiplayer match follows the
multiplayer rules. The agent hand-over (`ron-player`) works as for other agent starts, with the brief saying
the game is at the main menu.

**The agent.** No hand-over to `ron-player` (`ui/js/app.js` `onGameStarting` starts the agent with every
game; a You start must not hand the match to it). The engine sends the agent one line as the match starts:
the person is playing it themselves, hands off, recording to `<run folder>`. The agent's `CLAUDE.md`
"Handing a match over" says the same.

## While the person plays

**What the agent may do.** For the whole You run, menus included. Refused, with one line naming the reason
("the person is playing this game"):
the hands (`move`, `click`, `drag`, `wheel`, `key`, `type`), orders (`order`, `army`, `explore`), the clock and
view (`pause`, `resume`, `step`, `unpause`, `camera`), engine writes (`set`, `call`, `console`, `eval` with game
effects), and `restart`/`stop` (those are the person's buttons). Allowed: reads (`state`, `units`, `events`,
`tile`, `seen`, `get`, `log`, `look`, `frame`), `status`, `incident` (a severe problem's files and the agent's guess), talk (`inbox`, `reply`, `say`) and the documentation
tools. Matrix Vision is on. The toolbar's Play and Matrix Vision switches are disabled for the match (they describe how the
agent plays). The agent's instructions say: do nothing during a You match unless the person asks in the Talk
box. **Our call** that reads stay allowed: the person may ask "what's my food income?". Not allowed even as
reads (review 2026-12-07): `options` and `can` (they put objects in the person's selection for a moment),
`modal --press` (a click), and `chat` (the game's chat speaks from the person's seat). **Our call** (review
2026-12-07, kept): the agent may itself start a You game (`menu`, `battle`, `ctw` with player `you`) when the
person asks for one in the Talk box; it starts no game unasked.

**The window.** While the match runs, the picture pane shows a You card instead of the live picture: that the
person is playing in the game window, Recording on or off, running counts (timeline lines, warnings,
screenshots), the last trigger, and buttons **Bring game to front**, **Mark now** (the same as the mark key)
and **End**. Whether it also shows the last captured frame as a small, slowly refreshed thumbnail is the
designer's call; no live MJPEG stream (it costs the person frame rate for a picture nobody watches). Designed
with the frontend-design skill.

## The run folder

In the existing run folder (`runs\<date>-<nnn>\` under the app's home):

| Item | What |
|---|---|
| `summary.txt` | Written at the end, for the agent to read first: the match setup (map, size, nations, teams, rules), duration, how it ended, counts per trigger kind, and each screenshot with its timeline line. |
| `timeline.txt` | One line per item (below), in time order, readable and parseable: game time (mm:ss), frame, kind, text. A screenshot's file name is on the line that triggered it. |
| `recording\` | The game's own recording of the match (`Playback - <date and time>.rcx`). |
| `shots\` | Per trigger: the full-size PNG of the next drawn frame, and the frames from just before it. |
| `debug.txt` | Every line of the game's debug output (`OutputDebugString`), with the frame. |
| `game-logs\` | `gamelog.txt`, `gamelog_aux`, the `SyncLog` files (the existing copy after the run). |
| `plugins\` | What RON Revived's `ron_camera.log` and the loader's `loader.log` gained during the run, and any new files in RON Revived's `crash\` folder. |
| `run.json` | As today, plus who played, Recording, and the end. |

## The timeline: what goes in

- **Match start and end:** the setup, and how it ended (victory, defeat, quit to menu, game closed, End
  pressed, crash).
- **Each command the person gave.** Hook `CommandPackage::process` (`0x0094A700`), which every command passes
  through on its way to its `Group::action_*` handler. The first byte is the command code: name it from the
  jump table at `0x0094B5F4` (0x52 entries) and the handlers' names in `rise_z.map`. Add the group (the
  package's current group `+0x0C`: count and unit types) and the arguments the builder can decode (target tile
  or object, the type to train, research or build). A command not decoded prints its code, handler name and
  bytes. Only the person's commands appear (computer players send none).
- **The person's events:** the existing event hooks (attacked, died, trained, finished; `devtools/rondbg/events.py`),
  merged the way `events` merges them.
- **A status line every 60 s of game time:** stock, income per minute, population and cap, age, score, unit
  counts; for the other players, what the Players strip shows.
- **Pause and speed changes, focus lost and regained** (when the game is not active it draws nothing, so a gap
  in the pictures is explained).
- **Hitches:** a draw or sim frame far slower than normal (threshold the builder's, from measurement), logged
  only.
- **Error reports:** every `Error::report` (`0x00A2E550`) call, with its level (1 WARNING, 2 ERROR, 3 FATAL;
  Atlas `base-library.html`), its message, and the calling function's name from the map.
- **Message boxes:** caption and text (no screenshot, decision 5).
- **Script errors** from the debug output (classified by the writer's caller, as `op_log` does with Matrix Vision off).
- **RON Revived and loader log lines** that are errors or warnings, as they appear (tail the two logs about
  once a second).
- **Marks:** "marked by you".

## Screenshots

**Triggers:**
- `Error::report` at level 2 (ERROR) or 3 (FATAL). Level 1 (WARNING, "Safe to Ignore: PROBABLY", 442 call
  sites) is logged only. **Our call.**
- Script errors in the debug output.
- Errors and warnings in RON Revived's and the loader's logs (the patterns from each log's own format).
- A crash (the process ends unexpectedly) or a freeze (no sim frame for about 5 s while not paused, not
  minimised and not at a menu): frames from before only, as there is no next frame.
- The mark key, and Mark now on the You card.
- Not: message boxes (decision 5), level-1 warnings, hitches.

**What a screenshot holds:**
- The next drawn frame as a full-size PNG, through the capture DLL's existing shot request
  (`devtools/rondbg/framebuf.py`: `shot_req` / `shot_done`). The DLL copies each finished frame inside
  `D3D11GLSys::flip` before Present, so a visible or fullscreen window works as a hidden one does.
- The frames before: the daemon keeps a ring of the last ~5 s at ~4 frames/s as small JPEGs (reduced size)
  from the DLL's JPEG slots. The ring lives in the daemon, so it survives a game crash.

**Limits (our numbers; tune after measuring):**
- The same trigger text (numbers stripped) at most once per 30 s; any trigger at most once per 2 s.
- A cap per run (about 200 screenshots or 500 MB); past it, the timeline says "screenshot skipped (limit)".
- The capture's cost to the person's frame rate is measured with the ring on and off on this PC before the
  feature is called done. The target is no hitch the person notices; if the copy itself stalls the frame,
  copy less often (the DLL's `rate` field) or smaller.

## The mark key

- Active only while a You match runs. Registered system-wide (`RegisterHotKey`, by the host or the engine), so
  it must be a key the game does not use: checked against the game's hotkey table (`keys`), not F12 (Steam's
  screenshot key), changeable in Settings. The default key is the builder's.
- It makes a screenshot as above (not limited by the throttle, still by the cap) and a "marked by you" line.
- A quiet confirmation the person can notice without leaving the game (a short sound), switchable off in
  Settings. **Our call.**

## When it ends

- The match ends (victory or defeat screen) or the person quits to the menu: a timeline line. The run goes on
  while the game runs; if the person starts another match from the game's own menus, it gets its own start
  and end lines (and its own recording, from the game).
- The person closes the game, presses End, or the game crashes: the engine copies the game's logs (as today),
  the plugins' log additions and new crash files, writes `summary.txt`, restores the settings, and tells the
  agent one line: how it ended, the run folder, "read summary.txt first; review only when the person asks".
- The You card shows the end: how it ended, the counts, **Open run folder**, and **Review with the agent**,
  which puts "Review my last match" in the Talk box for the person to send. **Our call.**
- A crashed game may leave its recording unfinished (the game writes it plain while running and gzips it at
  close, `RecordGame::finalize`). The builder checks whether such a file is complete enough to keep, and the
  summary says what state it is in.

## Recording

- `rise.ini` `RecordGameDirectory` = the run's `recording\` folder for the run (Atlas `sync.html#replays`),
  put back afterwards like `AllowLogs`. With Recording Off it is not set. The game reads `rise.ini` in the
  system's ANSI code page, so the path is written in that code page; when it cannot hold the run folder's name
  (a user name in another script), its 8.3 short form is written; when neither can, the key is left out, the
  game records into its own Recorded Games folder, and `run.json` says so (`record_dir_note`). (Review
  2026-12-07.)
- If the person's profile option "Record games" is off and Recording is On, the debugger makes the start of
  each match in the run record anyway, **in memory only, never written to the profile**: `Game::run` starts a recording
  when that option is on (Atlas `sync.html#replays`). How (hook the read, or set the bit in memory only around
  the check and put it back) is the builder's, after checking when the game saves the profile, so a flipped bit
  can never reach the file.
- With Recording Off nothing is forced; if the person's own option is on, the game records into its usual
  folder as always.
- The engine facts found here (the exact check, how the profile is saved) go on the Atlas (`sync.html#replays`)
  in the same task.

## In the agent pack

- `agent/CLAUDE.md` (core, under its 8 KB test cap; 7,357 bytes now): "Handing a match over" gets "not a You
  match: the person plays it; hands off"; the Read-when table names `rules/review.md` for reviewing a run.
- `agent/rules/review.md` (new): the run folder layout, the timeline's line format, read `summary.txt` first,
  then the lines around each screenshot, open a picture only when the text does not answer, and turn findings
  into reports with `rules/report.md`.
- `ron-player` and the play skill are not started for You matches.

## Settings window

Who plays (remembered), Recording default (On), the mark key, the mark sound.

## Constraints

- Single-player starts only (Steam kept out); a You run that opens at a menu (Conquer the World, Main Menu)
  may hold several matches, each logged with its own start and end.
- **A multiplayer match inside a You run** (the person starts one from the game's own menus; Steam is kept
  out, so online cannot sign in, but a LAN game could start): the existing multiplayer rules apply as in any
  game (`rules.MODE_TABLE`: Matrix Vision goes to off, the multiplayer refusals on top), and the debugger records
  only what does not touch the match: no forced recording and no command hook while it runs; the timeline says
  "multiplayer match: commands not logged". It watches for this with the engine's existing multiplayer check.
  **Our call.**
- Settings files changed for the run are put back afterwards (existing `Backup`), but only what the start
  wrote: `autostart.ini` byte for byte; `rise2.ini` byte for byte only when the start writes it (reveal),
  else not touched at all; in `rise.ini` only `AllowLogs` and `RecordGameDirectory` (their old values, or
  removed if they were not there). Options the person changes in their own game, which the game writes into
  these files, stay. (Review 2026-12-07: a whole-file restore undid them.)
- The forced "Record games" bit never reaches the profile file: `hooks/you-play.js` takes it out around every
  `PlayerProfile::save` (31 callers: setup screens, options pages, saves) while it is forced, and puts it
  back after.
- The game draws only while its window is active: when the person switches away, no frames and no
  screenshots until they return (logged as focus changes).
- The live install's plugin loader 1.1.0 leaves its safe-start marker after an autostart that never draws the
  menu, and the next start then loads no plugins; 1.1.1 clears it once a match runs. A You start is an
  autostart, so it meets the same issue until 1.1.1 is installed (existing; the app's handling, if any,
  applies unchanged). Conquer the World and Main Menu starts draw the menu, so they do not leave it.
- The coexistence rule with rondbg is unchanged.

## Testing

- Engine unit tests: the command decoder against real package bytes (a recording holds every package; the
  Atlas parsed a solo one into 1,585 packages), the timeline format, the trigger throttle and cap, the frame
  ring, the `rise.ini` writes and their restore, the agent's refusals during a You match.
- UI checks in `build.ps1 -Test` as for the other windows.
- Live checks the builder can run alone: a You start opens a window in front with the person's settings and
  restores them after; a forced `Error::report` (through `call`, in a dev-only mode that lifts the You
  refusals for the builder's checks) makes a screenshot with frames before; the mark key makes one; the
  recording lands in the run folder and plays in the game; frame time with the ring on and off; a CtW You
  start reaches the campaign screen in a window of another size than 1920x1080 and in fullscreen, without
  moving the cursor; a Main Menu start for the agent keeps the Play switch locked on LMH at the menus and
  unlocks it when a battle starts; a Main Menu You start hands over at the main menu. Tell the user before a
  run that takes focus or plays sound.
- Acceptance by the user: a real match of a few minutes, then "review my last match".

## Risks

- **Frida attached while a person plays:** the hooks' cost on hot paths (`CommandPackage::process` runs per
  command and is cheap; the frame hook and the event hooks already run in Wire games). Measure.
- **The frame copy's cost:** a GPU-to-CPU copy can stall a frame; the rate and size are the levers.
- **Foreground:** Windows may refuse to bring the game forward; the host's foreground rights are the fix.
- **Reaching the Conquer the World screen** in a visible window may need engine work (the button's function
  and its state); the fallback is the main menu, said in the window and the timeline.
- **Forcing the recording** may prove harder than expected; the fallback is to tell the person in the summary
  that the match was not recorded and that switching on "Record games" in the game's options does it.

## Left to the builder

- The window's look: the Who plays control, the You card, the end state, Settings (frontend-design skill).
- Thresholds (hitch, freeze, throttle, cap), the ring's rate and size, the mark key's default.
- The decoder's coverage beyond the common orders (move, attack, gather, build, train, research).
- File details within the layout above.

## Documentation to update in the same task

`README.md` (players: Who plays, the mark key, where the logs are), `docs/design.md` (§1's "never touching
their mouse or keyboard" now has the You exception; §6 the window), `docs/developers.md`, `docs/open-items.md`,
the agent pack, the Atlas (recording facts), the workspace `AGENTS.md` row for RoN-RV-Debugger, and memory.
Version 0.4.0.

## Next step (not in this design)

Replay in the debugger: play a run's recording back hidden, fast-forward to a frame, pause, and let the agent
read the game's memory there with its usual tools.
