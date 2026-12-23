# Debug sessions: every game the debugger starts is debugged

Design, 2026-12-07. Status: approved by the user 2026-12-08. Applies to RoN-RV-Debugger only (`devtools/rondbg/`, `ui/`, `src/`,
`agent/`). Builds on You play (0.4.0, `docs/you-play.md`, branch `claude/you-play`, not merged yet): its Recorder,
timeline, screenshots and run folder are the base. rondbg, RON Revived and the plugin loader are not changed.

## Intent

The user develops RON Revived and wants to debug it while it is played the way players play it: Steam on, RON
Revived loaded, computer opponents, the person or the agent playing, online games included (user: "add debug
support while playing Revived"; "start the game with steam & revived loaded, load up a battle with myself
playing, receive info as I play the mod").

When something goes wrong, the debugger marks it in the log with the time and a screenshot. When it is severe, it
also collects everything needed to fix it later: a memory dump, the match's log, the plugins and mods installed,
the match's details and players, and the agent's guess of what happened. Errors that are not severe are shown to
the player in the game's own on-screen messages, so they are seen while playing, not only afterwards.

## Decisions taken with the user (2026-12-07)

1. **Steam and RON Revived on** for the games the debugger starts.
2. **Every debug session has its own folder** for logs, screenshots and other files.
3. **Any problem:** a timeline line with when it happened, and a screenshot.
4. **What is severe** (the user confirmed the proposed list): a crash; a freeze; the game's own FATAL and ERROR
   reports (`Error::report` levels 3 and 2); a new RON Revived crash report; and a second key the person presses,
   the **severe mark**, for what only they can see. Each distinct severe problem is saved once per session.
5. **A severe problem gets:** a memory dump, a separate log file of the match, a list of all plugins and mods
   installed including Workshop mods, a file with the match's details (map, type of battle, custom settings),
   who was playing, and the agent's guess of what happened, if possible.
6. **Coverage:** not only the person playing alone. Games the agent plays, computer opponents, and multiplayer
   games the person is in (user: "agents and cpu opponents as well as multiplayer games that I am in").
7. **A separate debug mode switches on by itself for online multiplayer games** (user: "a separate debug mode
   that kicks on for multiplayer online games").
8. **Errors on screen:** any other error during play, and any error message the engine raises, is shown in the
   game's own on-screen messages (user: "reroute that error into the game's messaging system onscreen to the
   player").
9. **The debugger starts every game** (approach 1 below; the user: "yes do that"). Attaching to a game started
   from Steam is for later.
10. **Small dumps only** (2026-12-08; user: "do small dumps of the most important things that an agent could use
    to help debug the mod and game errors"). No full memory dumps.
11. **No pop-ups during a match** (2026-12-08; user: "no popups - just use the messaging system in game that shows
    chats and other messages"): every error message box during a match, the severe ones included, goes to the
    game's message log, where the chat lines appear.

## Found while designing

- **With Steam kept out, the game lists no mods at all.** `ModManager::buildModPackages` does nothing unless
  Steam's user interface is up and reports the user logged on (Atlas `mods.html#finding-mods`). Every start so far
  kept Steam out (the `nosteam` hook on `SteamAPI_Init`, `devtools/rondbg/hooks/rpc-exports.js`), so local mods and Workshop items were
  never loaded in a debugger game. Steam on is needed both for "as players play it" and for the mod list to mean
  anything.
- **RON Revived writes its own crash report and a small minidump** into `<game>\plugins\RON Revived\crash\` when
  the game dies on an unhandled exception, then starts its own crash panel (Revived-Mod `src/crash.c`). The
  Recorder already copies that folder's new files into the run.
- **Plugin loader 1.1.1 is installed** in the live game (2026-12-07), so an autostart no longer leaves the plugins
  off on the next start.
- **Online starts are the agent's only** today: `op_start` refuses You with `online`, and an online start opens
  headless at the main menu (`devtools/rondbg/startops.py`).
- **One agent at a time:** while `ron-player` plays, it holds the inbox; the main agent uses no rvdbg tool
  (`agent/CLAUDE.md`).

## Goals

- Every start (New battle, Random Quick Match, New Conquer the World campaign, Start the Game (Main Menu), the
  agent's online start; with Who plays Agent or You) is a debug session: its own folder, the Recorder on from
  the first instruction to the game's end.
- Steam on.
- A severe problem saves an incident folder (decision 5) and tells the agent, which writes its guess there.
- Errors that are not severe, and error boxes during a match, appear in the game's on-screen messages.
- Online multiplayer matches run in the multiplayer debug mode, switched on and off by itself.

## Non-goals

- An agent seat in the person's match (You play decision 1 stands; the user's "agents" here means games the agent
  plays, not a shared match).
- Attaching to a game started from Steam outside the debugger (later, if needed).
- Replay in the debugger (You play's next step, unchanged).
- Sending reports anywhere. Incidents are files in the session folder. RON Revived's own crash panel (Discord)
  works as before.
- Full memory dumps (decision 10).

## Anti-goals (a failure even if it works)

- **The person feels the debugger:** stutter, focus stolen, a window or pop-up over the game. A severe problem's
  dump may hold the game still for well under a second; nothing else may.
- **An online match is put out of sync, slowed for the other players, or the person is dropped.** In the
  multiplayer debug mode nothing writes game memory or changes the match, and no pause is longer than about 1 s.
- **The same problem again and again:** a repeating error must not dump again, flood the screen with lines, or
  fill the disk.
- **The agent acts in the person's game** (unchanged from You play). The on-screen lines are the debugger's
  display, not the agent's action.
- **Writing into the game folder.** Reading the plugins' logs and crash folder there is fine.

## Approaches considered

1. **The debugger starts every game (chosen by the user).** Steam and RON Revived on, attached from the first
   instruction: crashes while loading and plugin start-up are caught, and the match's setup is known exactly. For
   online the person uses Start the Game (Main Menu) and goes to the lobby as usual. Builds on You play's Recorder.
2. Attach to a game the person launches from Steam. Closest to how players play, but late: it misses loading,
   plugin start-up and the start's settings, so the match details must be pieced together from memory. Later, if
   the person often launches from Steam.
3. Build the incident capture into RON Revived or the plugin loader, so every player has it without the debugger.
   Dropped: it cannot see the agent, has no frame ring or command timeline, cannot ask the agent for a guess, and
   Revived-Mod carries no debugger material.

## Debug sessions

- **A session is one game launch by the debugger**, from the start until the game closes: today's run. Its folder
  is the run folder, `runs\<date>-<nnn>\` under the app's home. A session that opens at a menu (Main Menu, Conquer
  the World, online) may hold several matches; each gets start and end lines in the timeline.
- **The Recorder runs for every start**, Who plays Agent or You. What it records is You play's list ("The
  timeline: what goes in") plus the severe problems below. In an agent game the screenshots come from the headless
  capture as they do now; the agent's own orders appear as `cmd` lines like the person's.
- **The game's recording** (`.rcx`): the Recording switch applies to every start, default On (You play forced it
  only for You). Not in Conquer the World (the game never records it) and not forced in the multiplayer debug
  mode.
- Everything else You play decided for You games stays: the game in front with the person's settings and input,
  the agent's refusals while the person plays, the You card, the mark key.

The session folder (new items in bold):

| Item | What |
|---|---|
| `timeline.txt`, `debug.txt`, `summary.txt`, `run.json` | As You play. Severe problems get their own line kind, `severe`, naming the incident folder. `run.json` adds the Steam state and the incidents. |
| `shots\`, `recording\`, `game-logs\`, `plugins\` | As You play. |
| **`installed.txt`** | The plugins and mods installed, written once at the start of the session (format below). |
| **`incidents\<nn>-<mm.ss>-<kind>\`** | One folder per severe problem: `nn` its number in the session, `mm.ss` the game time, `kind` crash, freeze, fatal, error, revived-crash or mark. |

## Steam

- Every start lets `SteamAPI_Init` run (the existing `steam` argument of `op_start`). A Settings switch **Start
  with Steam** (default On) turns it off for every start except the online one, which always needs Steam. **Our
  call** that the default covers agent games too: the user asked for normal conditions, and without Steam no mod
  loads.
- If Steam is not running or not signed in, the game starts without it (as the game does on its own); the
  session's `installed.txt` and `run.json` say so, since then no mod is loaded.
- Agent games with Steam on show on the person's Steam profile as "playing" and may count toward Steam stats.
  **Our call** that this is acceptable; the Settings switch is the way out.

## Severe problems

**Triggers (decision 4):**
- **Crash:** the game process meets an unhandled exception, or ends without the game closing normally. Since
  0.7.13 the exit while the debugger itself closes the game (End, Stop: `Game.stop` marks it `stopping`) closes the
  match as "End pressed" and is no crash; before, the race between Frida's `detached` message and the stop made
  run 2026-12-10-003 save a false "process-terminated" incident. An unhandled exception during the stop still is one.
- **Freeze:** You play's freeze rule (no new frame for 5 s while a match plays, the window active, not paused),
  now for every start. In a multiplayer match, not while the game is waiting for another player (the builder finds
  the game's own waiting state).
- **The game's FATAL and ERROR reports:** `Error::report` at level 3 or 2 (Atlas `base-library.html`).
- **A new RON Revived crash report:** a new file in RON Revived's `crash\` folder.
- **The severe mark:** a second key (beside You play's mark key, which stays an ordinary mark) and a **Severe
  mark** button on the You card. In agent games the person can press the button in the window, and the agent can
  call a tool for it when the person asks in the Talk box.

**Once per distinct problem per session.** A problem's identity is its kind, its text with numbers stripped, and
the calling function (for `Error::report`). A repeat writes a timeline line and raises a "seen N times, last at
mm:ss" count in its `incident.txt`; it makes no new folder, dump or agent message. Marks are always new incidents.
A cap per session (our numbers: 20 incidents and 500 MB of dumps; nothing more when the drive would drop below
2 GB free); past it a new problem's folder holds `incident.txt` only, saying why: no shot, `match.txt`,
`installed.txt`, `match-log.txt`, `dump.txt` or `game.dmp`, and no game call for them.

**What happens, in order:**
1. The timeline line (`severe`), naming the incident folder.
2. The screenshot and the frames before, as You play takes them, written into the incident folder. A crash or
   freeze has the frames before only.
3. The memory dump.
4. The text files.
5. The line in the game's message log, the window's debug status, and the agent's message.

## The memory dump

**Small, and chosen for what an agent can use** (decision 10), the same in every mode. Two files:
- **`dump.txt`, the agent's view, read first.** Written by the engine from the dump and the live game: the
  exception (code, address, the module and function it is in); every thread with its registers and its call
  stack, each frame named (the game's functions from `rise_z.map`, the companion DLLs from their maps in
  `<game>\sbl\`, a plugin's frames as `module+offset`, plus a name where the plugin ships a map); which frames are
  in RON Revived or another plugin; the modules loaded (name, version, time stamp, address); and a short readout of
  the game's key state, read through the names in `rise.pdb` as the engine's reads already do (which game objects
  and fields: the builder's, with the Atlas, aiming at what explains mod and game errors: the match, the local
  player, the current command, the selection, the object or data the failing frame was using).
- **`game.dmp`, a small minidump** for a developer's debugger (WinDbg or Visual Studio with `<game>\sbl\rise.pdb`):
  threads and their stacks, the memory the stacks and registers point at, the modules (unloaded ones too), and the
  memory of the objects `dump.txt` reads. A few MB to a few tens of MB; the game is held still for well under a
  second, so other players in a multiplayer match do not wait.
- **Written from outside the game** (the engine opens the process): a hung or dying game cannot write its own.
  Whether a 64-bit writer is acceptable for the 32-bit game (the dump then needs `.effmach x86` in WinDbg) or a
  32-bit helper writes it is the builder's call; the check is that WinDbg opens the dump with `rise.pdb` and shows
  the game thread's stack with names, and that `dump.txt` names the same frames.
- **At a crash** the dump must be taken while the faulting thread still waits, and carry the exception record. The
  builder works out the order with RON Revived's unhandled-exception filter and Frida's own exception handling;
  RON Revived's own minidump is copied in as well. If the process is gone before the dump, `incident.txt` says so.
- **RON Revived's crash panel** still opens at a crash, also after a hidden agent game. **Our call:** the game has
  ended by then, the panel is RON Revived's own behaviour that players see, and closing it would need the
  debugger to kill a process of RON Revived's.
- **At a freeze** the dump is the most useful file (where every thread is stuck), so the freeze rule's 5 s may need
  care so that a long load or a slow first frame is not called a freeze (You play already exempts a game window
  open in a match). A hung game cannot run the engine's reads, so a freeze's `dump.txt` reads the key state from
  the dumped memory where it can and says what it could not read.

## The incident folder

| File | What |
|---|---|
| `incident.txt` | Read first. Kind, trigger text, level, the calling function's name (from the map), game time, frame, wall-clock time, the mode (single player or multiplayer debug), who played, the times seen, and each file below with its state (dump full, small or skipped, and why). |
| `match.txt` | The match: the type of game (Quick Battle, Conquer the World battle, scenario, online; as the toolbar shows it), the map (style, size, terrain and the other map options), the rules and every setting of the start (New battle's settings, the lobby's, or what the game holds: read from the game's own setup at match start, so a game set up in the game's menus is covered too), and each player: name, nation, colour, team, who controls it (the person, the agent, a computer with its difficulty, another human online), whether still in, and the score. |
| `installed.txt` | As the session's, plus what was actually loaded in this game. Plugins: each DLL in `<game>\plugins\`, its `.ini` name, version and author, its place in `load-order.txt`, loaded or not and why (the loader's log; `devtools/rondbg/mods.py`). Mods: the game's own mod list (`TheModManager`: name, local or Workshop with its id, enabled, priority), checked against `mods\mod-status.txt` and Steam's `workshop\content\287450\` folder. The game exe (stock, stock+4gb or another, by hash), the loader's and RON Revived's versions, the debugger's version, Steam on and signed in or not. |
| `match-log.txt` | The match's own log, from its start up to the incident: the timeline lines, the debug output, the game's log (`gamelog.txt` with `AllowLogs`) and the plugins' log lines of that time, in sections. |
| `shot.png`, `before\` | The screenshot and the frames before. |
| `dump.txt`, `game.dmp` | The debugger's dump, as text for the agent and as a minidump (above); `revived-crash\` holds RON Revived's report and dump when it wrote one. |
| `guess.md` | The agent's guess (below). |

## The agent's guess

- The engine tells whoever holds the inbox (the main agent, or `ron-player` while it plays) one line, a new inbox
  kind that wakes the wait: `SEVERE PROBLEM #n: <kind>: <text> at mm:ss; folder <path>; read it with
  debug.incident({n: n}), write your guess with debug.incident({n: n, guess: "..."}) (or as guess.md there)`.
- The agent reads `incident.txt`, `dump.txt`, `match-log.txt` and the timeline around the time, opens a picture only when the
  text does not answer, may use the documentation tools (symbols, the Atlas), and writes `guess.md`: what happened,
  the most likely cause (the game itself, RON Revived, another plugin, a mod, the agent's own orders), how sure it
  is, and what to check next. Rules in a new `agent/rules/incident.md`, named in the core `CLAUDE.md`'s Read-when
  table (core stays under its 8 KB cap).
- `debug.incident` (op `incident`) reads those text files and writes `guess.md`, so an agent without file tools, such
  as a stand-alone player, does the same.
- In a You game, writing `guess.md` is allowed: it is a file, not an action in the game; the agent says nothing in
  the game and tells the person in the Talk pane in one line. In an agent game, `ron-player` writes a short guess
  and plays on. **Our call.**
- After a crash the agent still gets the message (the session folder is complete) and writes the guess.
- With no agent session running, the message waits in the inbox; `incident.txt` says "no agent guess yet".

## Errors on screen

- **What is shown (decision 8):** every problem that is not severe: `Error::report` level 1 (warnings), script
  errors, the plugins' log errors and warnings, and error message boxes during a match. Severe problems also get a
  line ("[Debugger] severe problem saved: ..."), so the person knows one was caught.
- **How:** the engine adds a line to the game's message log, the one that shows the chat and the game's other
  messages (`MessageWin::add_message`; Atlas `interface.html#message-entries`; decision 11), on the game thread at
  the next frame, never from inside the error's own call. The text starts with `[Debugger]`, the kind, and the
  message cut to one line. Colour and length are the builder's and designer's, chosen for legibility.
- **No pop-ups during a match (decision 11):** while a battle plays, no Win32 message box the game raises
  (`MessageBoxTimeoutW`, `MessageBoxIndirect*`) is shown, whatever its level: `Error::report` levels 1 to 3 and any
  other error. Each is answered with the choice that lets the game go on, as headless runs answer it (the ignore or
  OK answer, `POPUP_ANSWER` in `devtools/rondbg/hooks/headless.js`), and its text goes to the message log and the timeline. A severe
  one's incident (screenshot, dump, files) is taken before the answer. After a FATAL report the game may go on in a
  bad state; that is what the person sees, the timeline says so, and a crash after it is its own incident. At the
  menus there is no message log, so boxes there show as always. The same rule holds in the multiplayer debug mode.
- **No flood:** the same text at most once per 30 s, at most one line per 2 s, and the rest folded into "(+N
  more, see the timeline)".
- Our own lines are not reported back to the agent as `GAME NOTICE` lines.
- They show in agent games too, on the picture the person watches.
- A Settings switch **Show errors in the game** (default On).

## The stock game's own messages (0.7.13)

User, 2026-12-10: "whitelist those vanilla game errors and don't let them appear anymore", unless they are real
bugs. Every warning and script line of the debug sessions from 2026-12-08 to 12-10 came from the stock game itself:
each appears with RON Revived not loaded too, and each has its cause in the stock files or the exe.

- `devtools/rondbg/vanilla.py` lists them (kind, message pattern, the reporting function, the evidence): the
  selection circles (`CircleRender::init` wants 10), `NUM_OPTIONS` (`OptionInfo::init` wants 331, stock
  `Data\options.xml` has 330), the missing `art\armsuplytruck_attackwalk.bha` (named by stock `anim_graphics.xml`)
  and `tropical_mountain_plain` art (stock `tilesets.xml`), "Script expects a return value, default return added"
  (stock AI, CtW and `general_powers` scripts), `new_world_rules` (stock `ctw_lib.bhs` declares it with a parameter
  and defines it without), and "Can't find script "links"" (`ConquestGame::find_available_links` runs a script no
  stock file defines). A warning matches only from the function it names.
- Such a line is no problem: no timeline line, no count, no message on the game's screen. It goes to `debug.txt`
  as `K  known vanilla: ...`, and `summary.txt` counts them ("Known vanilla messages left out: N").
- The compiler's progress lines ("Compiling X...", "N Script(s) Compiled Successfully", "[Skipping, Already
  Compiled]") are no problem either. A real compile problem names its script: `... [compiling <file>]`.
- Add a line to the list only with evidence that the stock game gives it alone. The match is by text (and
  function), so the same text from a mod's own file is left out too; `debug.txt` still has it.

## The quit crash (0.7.14)

Run 2026-12-10-004 ended in a crash after the match was over: Musical Chairs took the agent out at 2:00, the
`-automation` switch made the game quit at once, and on its way out the stock game read address 0.

- Cause (the stock exe): `Main::main` calls `SteamAuthentication::CancelSteamAuthTicket` (`0x00A2C440`) on every
  exit. It takes Steam's user interface from `SteamInternal_ContextInit` (`+4`) and calls through it without a check;
  when `SteamAPI_Init` failed (Steam not running or not signed in, `steam_signed_in` false in `run.json`) that
  pointer is null.
- The guard (`hooks/quit-guard.js`, symbol `cancel_ticket` in `common.AGENT_SYMBOLS`): the function is
  replaced only after its first bytes match the stock code; the new one asks Steam's context the same way and skips
  the cancel when the interface is null, else runs the original. A skip writes `quit guard: Steam did not start, so
  the sign-in ticket cancel was skipped` to `debug.txt` (an `H` line, no problem). With Steam signed in nothing
  changes.
- What a match was like before the quit: the after-battle report (`docs/aftermatch.md`).

## The multiplayer debug mode

- **Switches on by itself** when a multiplayer match starts (the engine's existing `mp` check), off when it ends,
  in any start (the agent's online start, a You Main Menu start the person takes to a lobby). The window shows it
  (a toolbar badge) and the timeline has a line each way.
- **Reads only, for what this design adds:** no memory writes, no forced recording, no game calls except the
  on-screen line. What the debugger already does in an online game (the agent's online start: hidden window, the
  drawing flag held, its hooks and rules) is unchanged. The on-screen line is local to the person's own screen (the
  message window draws; it sends nothing; the builder confirms that no part of it reaches the network). Commands
  of every player are logged (the `CommandPackage::process` hook only reads), which changes You play's choice to
  leave that hook off in multiplayer. **Our call.**
- **Freeze** is not called while the game waits for another player.
- The agent keeps the existing online rules (since 2026-12-09 Hybrid with Matrix Vision off; nothing the
  other players cannot see).
- **The person's way into online games:** Start the Game (Main Menu) as You, with Steam on; the person goes to
  the lobby themselves. The agent's own online start is unchanged.

## The window

- A **debug status** in the toolbar: the session's counts (problems, severe), the mode (single player or
  Multiplayer debug), and **Open session folder**. Its look is the designer's (frontend-design skill), in the
  window's style.
- No toast or pop-up when an incident is saved (decision 11): the debug status shows the last severe problem with
  **Open folder**.
- **What the count counts:** "problems" is every problem line of the timeline (kinds `severe`, `warning`,
  `script`, `plugin`: `recordertimeline.TRIGGER_KINDS`, `Recorder.card()['warnings']`), severe ones included;
  each repeat of a folded line counts once. Since 2026-12-09 the card lists the latest of those lines (`debug_status`
  `recent`: at most 5, `{at, kind, text, n}`, oldest first, a repeat counted on its line), newest last, names
  the earlier ones by count ("N earlier problems are in timeline.txt"), and says when none is severe (user: "it
  shows 1 problem, but when clicked it shows no problems"). Before, the card showed only the last severe problem,
  so "1 problem 0 severe" opened on "No severe problem so far".
- **Severe mark** on the You card and in the debug status (agent games).
- **Settings:** Start with Steam (On), Show errors in the game (On), the mark key and the severe mark key (defaults
  the builder's, not keys the game uses, not F12).

## What changes from You play's decisions

- Its non-goal "online matches; every start keeps Steam out" is replaced: Steam on, multiplayer covered.
- Its non-goal "the agent commenting live" is narrowed: the agent writes its guess during the match, into a file;
  it still says nothing in the game.
- Its decision 5 (message boxes shown and logged): during a match, every message box now goes to the game's
  message log instead (decision 11); a box still takes no screenshot of its own (its `Error::report` levels 2 and
  3 are severe anyway).
- Its "multiplayer match inside a You run" constraint becomes the multiplayer debug mode.

## Constraints

- Built on the You play branch (`claude/you-play`), which is not merged yet: this branch carries You play's
  commits, so merging it merges You play too. The plan orders its tasks around the parts both touch (the Recorder,
  `op_start`, the message-box hooks). **Our call.**
- One game at a time; the coexistence rule with rondbg is unchanged.
- Settings files are put back as You play does.
- The agent's core `CLAUDE.md` stays under its 8 KB test cap.
- The disk: the caps above.

## Testing

- Engine unit tests: the incident identity and once-per-session rule, the caps, the folder layout, `match.txt` and
  `installed.txt` from fixtures, the on-screen throttle and folding, the multiplayer mode switching, the dump kind
  chosen per mode.
- UI checks in `build.ps1 -Test` for the debug status and Settings.
- Live checks the builder can run alone: an agent battle with Steam on (the hidden picture and capture still work
  with Steam's overlay); a You battle with Steam and RON Revived, and a Workshop or local mod shown in
  `installed.txt`; a forced level-2 report (the dev mode You play uses) makes an incident whose `dump.txt` names
  the stack and whose `game.dmp` opens in WinDbg with names, with no box on screen; the severe mark; a line in the
  person's game's message log; RON Revived's crash test
  (`src/crash.c`'s test switch) makes a crash incident with both dumps; a freeze. Tell the user before a run that
  takes focus or plays sound.
- Not soloable: an online match against another person. Acceptance by the user: a real match with RON Revived
  and, when a second player is around, an online one.

## Risks

- **Steam's overlay in a hidden game:** it hooks the game's drawing; the hidden picture or the capture may break.
  The fallback is Steam off for headless agent starts by default, said in Settings.
- **Answering a FATAL box with "go on"** may leave the game in a bad state or crash it later (decision 11): both
  are recorded.
- **Catching a crash before the process ends**, together with RON Revived's filter and Frida.
- **Calling the message window during error handling** (an error inside drawing): queue the line, post it at the
  next frame.
- **Level-1 warnings may be frequent** in real play: if they flood even with the throttle, show a per-minute
  digest line instead.

## Left to the builder

- The dump writer (64-bit or a 32-bit helper), the crash ordering, the multiplayer waiting state.
- Which game objects and fields `dump.txt` reads and the dump keeps; the message line's colour and length; the
  throttle numbers; the caps after measuring.
- File details within the layouts above; the keys' defaults.
- The window's look (frontend-design skill).

## As built (2026-12-08)

Where the build differs from the design above, or adds to it. Live checks: the repo's GitHub Issues (label `needs-live-test`).

- **The dump writer is the engine's own 64-bit Python** (`devtools/rondbg/dumpwriter.py`, dbghelp's
  `MiniDumpWriteDump`, type `0x1160`). The 64-bit dbghelp misreads the game's 32-bit `EXCEPTION_POINTERS`
  with `ClientPointers=TRUE` (error 998), so the writer reads the 32-bit pointers, record and context itself
  and passes a 64-bit copy with `ClientPointers=FALSE`; the x86 structures and the faulting thread's stack
  are added to the dump as memory. Open `game.dmp` in WinDbg with `.sympath <game>\sbl`, `.effmach x86`,
  then `.exr` / `.cxr` at the addresses `dump.txt`'s header prints, then `k` (`docs/developers.md`).
- **The crash catch** is a hook on `kernelbase!UnhandledExceptionFilter` (kernel32 as fallback): the
  faulting thread waits for the engine's reply, at most 10 s, then goes on to RON Revived's filter. Each
  reply has a message type of its own (`crash-dumped-<id>`), so two threads crashing at once never take each
  other's reply. Crashes that never reach the filter (a stack overflow, fail-fast: `__fastfail`, CFG, `/GS`)
  still make a crash incident from the game's end, without a dump.
- **A crash before the session's Recorder exists** (loading, a plugin's start-up) gets its incident and dump
  all the same: it opens in the session's incident book in the run folder, which the Recorder takes over when
  it starts (a timeline line "before the session's recording started"; the summary lists it). Its folder has
  no shot, `match.txt`, `installed.txt` or `match-log.txt`. If the start fails, the folder is all there is.
- **RON Revived's crash files at a crash** (its report and its own minidump), written within 60 s of a crash
  incident, are copied into that incident's `revived-crash\` folder, not a `revived-crash` incident of their
  own; the Recorder looks at RON Revived's crash folder once more when it finishes.
- **"Stack at the report"**: for an `Error::report` at level 2 or 3 the stack is taken inside the
  `Error::report` hook (`Thread.backtrace`, ACCURATE, FUZZY as fallback; at most 48 frames, once per distinct
  report per session: its level, call site and text without numbers; later repeats send no stack), because
  the dump comes after the box was answered and the game thread has moved on. It is `dump.txt`'s first
  section, before Exception and Threads.
- **Objects in `dump.txt`** come from each thread's registers and its first 32 stack dwords (at most 8 per
  thread, 48 in all, 64 bytes each); a frame's `ecx` cannot be recovered from a stack walk.
- **The game log** in `match-log.txt` is `%APPDATA%\Microsoft Games\Rise of Nations\Logs\gamelog.txt`,
  not a file in the game folder.
- **Workshop item names** come from `mods\mod-status.txt` (or the loaded mod with the same Workshop id).
  The game's `_publishinfo.txt` holds only `Visibility=` and `Description=`
  (`PublishWorkshopWin::writePublishInfo`, `0x00563B40`). Workshop items reach the game's mod list late (a
  Steam callback), so the session's `installed.txt` may lack them; an incident's copy has them.
- **The multiplayer waiting state** is `CommandManager::message_set` (`0x00EA5148`, `command_manager` +
  `0x151E8`): `CommandManager::process_turn` sets it after 1 s without another player's commands ("Waiting
  on <player>") and clears it when the turn goes on. The freeze rule is off while it is set.
- **The message-log line** goes through `MessageWin::add_simple_message` (`0x007E9A50`) with duration `-3`
  and ping `0`, as a chat line: light grey, shown twice the profile's message time, no minimap event, no
  network call, not checksummed. The text must be an owned `String` (`String::operator=` keeps a borrowed
  pointer). Lines are queued and posted from the `Game::loop` hook, at most 2 per frame; at most 120
  characters.
- **Keys:** the mark key (`Ctrl+Shift+F9`) and the severe mark key (`Ctrl+Shift+F10`) are kept in the UI
  prefs (`markKey`, `severeKey`), not in the host's settings; the host registers both. A 0.4.0 mark key of
  `Ctrl+Shift+F10` is kept: the severe mark key's default then becomes `Ctrl+Shift+F11`.
- **The agent pack** gets one narrow write rule: `guess.md` inside an incident folder
  (`Write(~/AppData/Local/RoN-RV-Debugger/state/runs/*/incidents/*/guess.md)`); the runs folder otherwise
  stays read-only.
- **Past the cap** (20 incidents, 500 MB of dumps, or under 2 GB free) a new problem's folder holds
  `incident.txt` only, with a `Limit:` line saying why and every other file "skipped"; the timeline line names
  the folder and the message-log line still shows. The agent is told about every incident up to the 20th,
  even when the dump-size or disk limit left it with `incident.txt` only; past the 20th it is not messaged,
  and `incident.txt` says "no agent guess (limit)".
- **`match.txt` in the multiplayer debug mode** makes no game call: income per minute appears only when its
  terms were already read (the Players strip's `income` job), else it is left out.

## Documentation to update in the same task

`README.md` (players: debug sessions, the severe mark, Steam, the session folder), `docs/design.md`,
`docs/you-play.md` (point here for what changed), `docs/developers.md`, `docs/open-items.md`, the agent pack, the
Atlas (engine facts found: the waiting state, the message window call, crash ordering), the workspace notes
(`notes/locations/ron-rv-debugger.md`) and memory. Version 0.5.0.
