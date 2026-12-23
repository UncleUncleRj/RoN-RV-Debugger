# RoN-RV-Debugger: design

Approach approved by the owner on 2026-11-30. This is the document a builder plans from. The research
behind it is in `docs/research/`: engine operations, viewer, packaging, agent knowledge, the
SC4-DevTools host, and the Agent SDK (the road not taken).

## 1. What it is and why

RoN-RV-Debugger is rondbg as a program you can hand to someone. A person who owns Rise of Nations:
Extended Edition, stock or with RON Revived installed through the RoN Plugin Loader, runs one file,
`RoN-Debugger.exe`. After a one-time setup they get, in one window:

- the game running headless: hidden, never on their screen, never touching their mouse or keyboard,
  with its picture and sound live in the window;
- everything rondbg's browser viewer and CLI do today;
- a Claude agent. This is their own Claude Code, started by the program in a terminal panel inside the
  window. It is already connected to the game through the program's tools and already knows how to
  play and debug, from its CLAUDE.md, play notes, keys and skills.

Why: today rondbg needs this workspace. That means Python 3.14 with Frida, a Claude Code session set
up with the MCP server, the skill, and the rules spread over AGENTS.md and memory files. The goal is
that anyone with the game can start the program and start debugging, with the same tools and the
same agent behaviour.

**The exception: You play** (design `docs/you-play.md`). When the person picks **You** under Who
plays, the game is not headless: it opens in front, in its own window, with the person's own display and sound
settings, and they play it with their own mouse and keyboard. The agent only reads and talks (`rules.YOU_ALLOWED`);
the engine's Recorder (`devtools/rondbg/youplay.py` and its `recorder*.py` parts) writes everything about the match
into the run folder (timeline, screenshots with the frames before them, the game's own replay, a summary) for the
agent to review when the person asks. **Start the Game (Main Menu)** opens the game at its main menu, for either
player; for the agent the Play switch stays on LMH until a battle starts.

**Every start is a debug session** (0.5.0, 2026-12-08; design `docs/debug-sessions.md`). Whoever plays,
every start (New battle, Random Quick Match, Conquer the World, Start the Game (Main Menu), the agent's
online start) lets Steam run (Settings: Start with Steam, default On; without Steam the game lists no
mods) and runs the Recorder from the first instruction to the game's end, so the run folder is the
session folder. A severe problem (crash, freeze, `Error::report` level 2 or 3, a new RON Revived crash
report, the severe mark) saves `incidents\<nn>-<mm.ss>-<kind>\` with a small dump, `match.txt`,
`installed.txt`, `match-log.txt` and the agent's `guess.md`. During a match no message box shows: each is
answered so the game goes on, and errors appear as `[Debugger]` lines in the game's message log. An
online match switches the multiplayer debug mode on by itself (reads only, plus the message-log line).

## 2. Goals, non-goals, anti-goals

Goals:
1. **Every rondbg 2.5.0 feature.**
   - The 56 daemon operations: 51 reachable from the CLI, 47 from MCP. The table is in
     `docs/research/engine-ops.md` §1.
   - The viewer: picture, sound with Mute, the Players strip, the play controls, theater and full
     screen, Save screenshot, and End / Restart / Start new game (New battle, New CtW campaign).
   - The rest of the viewer: the Play switch, online mode, Talk to Agent with
     numbered messages, the action feed, debug output and pop-ups, and status.
   - Around them: run folders, the settings backup and restore, headless play, and attach.
2. **The agent inside the program.** Claude Code runs in a terminal panel in the window. The program
   starts it, it connects to the program's tools over MCP, and it gets its own CLAUDE.md and knowledge
   pack. The Talk box reaches it as it does today, through the engine's inbox.
3. **A one-time setup.** It finds and checks the game, finds or installs Claude Code, writes the
   agent's workspace and warms the symbol caches. Sign-in happens in the terminal panel with Claude
   Code's own login, either a Claude plan or a Console account.
4. **Easy to hand over.** One exe, with no Python, .NET or Node to install. It targets Windows 11, and
   Windows 10 where the WebView2 runtime is present.
5. **RON Revived works headless.** The debugger presses RON Revived's PLAY button itself.
6. **One click from the window starts a game.**

Non-goals for this version:
- No Agent SDK, no API keys handled by the program, and no chat UI of our own driving a hidden Claude
  Code.
- No changes to `devtools/rondbg` in the RoN workspace (it stays intact; the engine is copied here)
  or to RON Revived.
- No installer, no code signing (see Risks). The program updates its own exe (section 5, Updates).
- No port of the engine to another language.
- No patched exes (CBP). Like rondbg, it accepts only the stock exe or stock+4gb.
- No mirrors in this version (owner, 2026-12-01). A mirror is a stand-in game folder for comparing a
  run with RON Revived, or one of its features, off. It comes as the first follow-up. Until then the
  agent asks the person to switch a plugin off in the loader's Plugins panel.
- No command box or shell tab for the person in the window. `rvdbg.cmd` is the agent's. A person who
  wants an engine command asks the agent.

Anti-goals, which would make it a failure even if it works:
- **Writing into the game folder.**
- **Running Claude on someone's plan outside Claude Code's own interface.** Anthropic's terms do not
  let a third-party app offer claude.ai login or rate limits. The terminal panel keeps the person in
  Claude Code itself, the way VS Code's built-in terminal does. The stand-alone players (the owner's
  decision, 2026-12-23) stay inside it as well: each is Claude Code's own headless run (`claude -p`) on the
  person's install and login, started by their main agent; the program offers no login and no model access
  of its own.
- **Changing the person's global Claude Code configuration without asking**, such as user-scope MCP
  servers or user settings. Everything goes in the workspace's project files.
- **Clashing with a developer's own rondbg**, for example two engines writing the game's settings at
  once.
- **Losing the person's game settings.** The backup must survive a crash and Windows' Storage Sense.

## 3. Constraints

- **The game.**
  - `riseofnations.exe` must be the EE build `0x6674863F`, stock or stock+4gb, checked by SHA-256.
    Anything else is refused.
  - The symbols in `<game>\sbl\` are required: `rise_z.map`, `rise.pdb` and `d3dgl.map`. The engine
    dies at start without the map, and every game start needs the parsed PDB (about 10 s once, then
    cached).
  - `rise2.ini` must exist, which means the game has been launched once.
  - Conquer the World needs a profile that has played before.
- **The game folder is never written.** Test settings go into
  `%APPDATA%\Microsoft Games\Rise of Nations\` (`rise2.ini`, `autostart.ini`, `rise.ini`). They are
  backed up first and restored byte for byte.
- **Multiplayer.** console, eval, set, call, the script orders (`army --who`, `explore`) and `camera`
  are refused. Input works only in online mode; Wire orders work, since they are player commands. Online
  matches start on Hybrid with Matrix Vision off (§6, `docs/wire-play.md`).
- **The engine.**
  - Python 3.14 and Frida 17.27.4, its only third-party package (`_frida.pyd` alone is 169 MB).
  - A 32-bit capture DLL built with zig cc, and the Frida script (`hooks/*.js`) injected into the game.
  - It needs real files on disk, so a PyInstaller one-file build is out.
- **WebView2 cannot carry endless streams** through `WebResourceRequested`. The MJPEG picture, the PCM
  sound and the SSE events must come over real HTTP from a loopback server.
- **Claude Code on Windows.**
  - Git for Windows is optional; without it the PowerShell tool replaces Bash.
  - Claude Code has its own login and its own trust prompt for a new folder.
  - Project `.mcp.json` servers need approval.
- **Licenses.**
  - This repository is MPL 2.0 (owner, 2026-11-30).
  - SC4-DevTools code is reused with the owner's permission; it is the same owner, and the code is
    LGPL-3.0 there.
  - Third-party notices ship with the exe: Python (PSF), Frida (wxWindows Library Licence 3.1), the
    WebView2 SDK (its license file), xterm.js (MIT) and .NET (MIT).

## 4. Approaches considered

**The agent:**
- **A. The Agent SDK inside the program, with each person's Console API key.**
  - For: self-contained, with our own chat UI.
  - Against: pay-per-use only, a 178 MB engine download, and we would hold credentials.
  - Not chosen.
- **B. Chosen: the person's own Claude Code in a terminal panel inside our window.**
  - The program starts it with a first prompt and connects it to our tools over MCP.
  - It works on any Claude Code login, plan or Console.
  - The person stays in Claude Code's own interface, our program holds no credentials, and there is
    one path for everyone.
- **C. A hidden Claude Code session on the person's plan, behind our own chat box.**
  - Rejected because of Anthropic's terms for third-party apps. The Agent SDK is this same arrangement
    underneath, and the rule names it.

**Where the engine lives** (owner, 2026-11-30): rondbg 2.5.0 is copied into this repository and
converted here, and `devtools/rondbg` stays as it is. The alternatives were moving it here, or
building from `devtools/rondbg`. Later (owner, 2026-12-09) rondbg itself moved into this repository
as well, unchanged, at `devtools/rondbg` with `devtools/unit-stress` and `devtools/game-mirror`, and the
same day the engine took its place there: rondbg and the engine are one module again (section 9).

**The host:** .NET 10 and WebView2 on a raw Win32 window, as SC4-DevTools does. It is chosen because
it is proven, makes one self-contained exe, and is the owner's own pattern. The alternatives:
- PyInstaller and pywebview: they break the engine's file layout, and one-file builds trigger
  antivirus.
- Electron or Tauri: another runtime and a bigger download.

**The PLAY button** (owner, 2026-11-30): the debugger presses PLAY itself. It does not write
`play_button=0` into the install, and it does not change RON Revived.

## 5. Architecture

```
RoN-Debugger.exe      C#, .NET 10, WinExe, self-contained single file
 |- window: Win32 + WebView2 -> http://127.0.0.1:<host port>/       (the UI)
 |- host server (Kestrel, loopback): UI files, /host/* API, /host/term WebSocket,
 |     and a streaming reverse proxy for /api/*, /stream.mjpg, /audio.pcm, /events -> engine
 |- child: engine     embedded Python 3.14 + Frida, daemon.py in app mode
 |     |- TCP JSON-line port (CLI, MCP)     clients read port and token from the port file
 |     |- HTTP viewer API + streams         loopback, only with the host's secret header
 |     '- Frida -> riseofnations.exe (headless) + the capture DLL
 '- child: Claude Code  the person's claude.exe in a ConPTY, working folder = the workspace
       '- MCP stdio server "rvdbg" (embedded Python) -> engine TCP port
             six tools (Code Mode); run_code programs run inside the engine, in V8 (mini-racer)
```

- **Start order.** The host starts first and serves the setup screens without the engine, because the
  engine fixes the game folder when it loads and dies without `rise_z.map`. Once setup passes, the
  host starts the engine and hands it the game folder, a home folder, the ports and a secret.
- **One origin for the page: the host's loopback server.**
  - It serves the UI and proxies the engine's routes without buffering (MJPEG, PCM, SSE). Since the
    page loads from it, WebView2 never carries a stream.
  - `--browser` serves the same UI to an ordinary browser, for development and tests. The terminal
    panel works there too, over the WebSocket. It prints the address with the session's token
    (`http://127.0.0.1:<port>/?t=<token>`), the way Jupyter does.
- **The host API (`/host/*`)** covers:
  - setup status and actions;
  - finding, installing and running Claude Code (start, resume, restart, stop) and the terminal's
    input and output (WebSocket);
  - preferences, kept in the host's settings file rather than localStorage, because the origin's port
    can change;
  - program information.

  It is guarded the way SC4-DevTools guards its server: Host and Origin checks (and Sec-Fetch-Site),
  plus a token made at each start. The page gets the token as an HttpOnly, SameSite=Strict cookie only
  through the token link `/?t=<token>`, which sets it and redirects to `/`: the window opens that
  link, and `--browser` prints it. A plain `/` without the cookie gets a short page saying to open the
  program from its own window, and no cookie, so another program or another Windows account on the PC
  that asks for the page never learns the token. The `claudePath` setting accepts only a file named
  `claude.exe` or `claude.cmd`, so a changed setting cannot start any other program.
- **The engine in app mode.**
  - Its own home folder (`%LOCALAPPDATA%\RoN-RV-Debugger\`), its own mutex and port file, and no idle
    exit: the host owns its lifetime.
  - Its version and a token go in the port file, and its HTTP server accepts only requests that carry
    the host's secret.
  - Clients never start a daemon; they report that the program is not running.
- **Lifetime.**
  - The host puts the engine (and with it the game) in a job object that kills them when the host
    goes. Claude Code stays out of it: everything it starts would join the job, so closing the program
    would also close a browser it opened for `/login`. The pseudoconsole ends Claude Code instead:
    the orderly close stops the terminal first (close the console, then kill after 3 s), and when the
    host dies its pseudoconsole closes with it, which closes the console programs attached to it.
  - On close it offers to end a running game, sends `shutdown` to the engine (which stops the game and
    restores the settings), ends the Claude Code session, and exits.
  - A logoff, shutdown or update restart (1.0.0, issue #20): on `WM_QUERYENDSESSION` with a game running the
    window registers the shutdown-block reason "Ending the game and putting its settings back" (it never
    refuses the end); on `WM_ENDSESSION` it runs the shutdown order before it returns, engine first, with
    `shutdown {"quick": true}`: the engine end-tasks its game at once (no recording close, no 8 s wait for
    the window) and restores the settings, then the terminal stops (`SessionEnd`,
    `ShutdownOrder.EndSessionAsync`, `EngineHost.SessionEndGrace` 15 s).
- **Updates.** In the window (not `--browser` or `--verify-host`) the host reads GitHub's latest release of
  the repo once at start (`UpdateCheck`; drafts and pre-releases are never "latest"). A tag is newer when it
  is, number by number (`v1.0.10` > `1.0.9`).
  - **Which copy installs it.** The published single exe (not `--dev`, not a build folder: no
    `RoN-Debugger.dll` beside it), when the release has an asset named exactly `RoN-Debugger.exe` with a size,
    a `sha256:` digest and an address under the repo's `releases/download/`. Otherwise the toolbar shows
    "Update available: <version>", which opens the release page (only a page under the repo's `releases/`).
  - **Download.** At once, to `<home>\app-update\v<version>\` as `.part`, checked by size and SHA-256, given up
    after 60 s without data (`AppDownloader`). A checked file from an earlier start is used again; `.part` files
    and downloads not newer than the program are removed at start.
  - **The header.** "New Update Available: <version>", a gauge and **Apply & Restart**: downloading, waiting
    (pressed early; it applies once the download is checked), ready, restarting, download failed (offers the
    release page), apply failed (the reason; it may be pressed again),
    apply stuck (what to do by hand; no button). `POST /host/update/apply` needs the
    page's cookie, which neither the engine nor the agent has; no tool or route of theirs presses it.
  - **Apply** (`AppUpdater`, `ExeSwapper`): the download copied to `<exe>.new` and checked there by size and
    SHA-256, so a full disk or a read-only folder fails before anything is renamed; then the question closing asks
    when a game runs (No removes the copy and leaves the update ready), the running exe renamed to `<exe>.old` and
    `.new` to the exe's name (the old one renamed back if that fails), the window closed without asking again, the
    terminal, engine and server stopped, the single-instance name released, and the exe started with the same
    arguments. If the old one cannot be renamed back either, nothing more is tried in that run, `.old` stays and the
    header says what to do by hand. A `.new` left by an interrupted run is removed at start. Before the question every
    assembly the program refers to is loaded: a single-file exe reads them from its own path when first used
    (`BundledAssemblies`).
  - **Going back.** `.old` is removed only once the new copy's page has reached the host (`GET /host/info`), retrying
    for some seconds: a version that does not get that far leaves the working one beside it, to be renamed back by
    hand (delete `RoN-Debugger.exe`, rename `RoN-Debugger.exe.old` to it).
  - A crash leaves the restore marker, and the next start restores the settings. That logic already
    exists; it moves out of `%TEMP%`.
- **One copy at a time.** A named mutex; a second launch brings the first window forward.

## 6. The window

The window is designed with the frontend-design skill and carries every viewer feature (the
inventory is `docs/research/viewer.md` §1). The regions are below; the designer decides the details.

```
+ toolbar: Start new game v . Restart . End . Play: Wire | Hybrid | LMH . Matrix Vision o . Mute .
|          Screenshot . Reports . Guide . Settings; status row (state, exe variant, kind of game, which game (mods), speed, drawing,
|          sound)
+---------------------------------------------+---------------------------+
| game viewer: the picture, 16:9, play        | Talk to Agent             |
| controls on it                              | (orders and questions     |
+---------------------------------------------+  during the match)        |
| Players strip (8 tiles)                     +---------------------------+
+=== panel: [Claude Code] [Game output] ======+ Agent actions             |
| Claude Code's own screen (xterm.js), or     | (what the agent did,      |
| the game's debug output and pop-ups         |  newest first)            |
+---------------------------------------------+---------------------------+
```

The layout above replaced the first one on 2026-12-01 (owner). Before that, Claude Code's terminal
filled the top of the right column and pushed Talk to Agent and the feed down. The owner considered
a formatted conversation built from Claude Code's session file, with an input box of our own under
it, and chose a VS Code-style panel instead. Claude Code keeps its own screen, and the right column
goes back to the old viewer's Talk to Agent and feed.

- **What the viewer does stays:**
  - theater mode, and full screen (the host handles `ContainsFullScreenElementChanged`);
  - Mute (`M`) and the other shortcuts (`Space`, `-`, `=`, `T`, `F`);
  - the second-click confirmations;
  - online mode and its limits (the kind of game reads Online multiplayer);
  - the New battle and CtW windows; New battle also has a Team column (a team per player in the team
    styles, which plain autostart cannot set: the engine writes them as the match starts, `devtools/rondbg/README.md`
    "New battle");
  - Save screenshot, which now saves to `Pictures\RoN-RV-Debugger`.
- **The two switches** (owner, 2026-12-02, reworked 2026-12-09; design `docs/wire-play.md`, "The two
  switches"; `ui/js/viewer-app/switches.js`).
  - Play, `Wire | Hybrid | LMH`, the app's segmented control: how the agent acts. Play-by-Wire: only
    through the engine (orders, engine button presses, the camera, pause, the chat command); during a
    match the mouse and keys are refused. Hybrid: orders first, the mouse and keys only when no order or
    engine press can do it (each such step marked by hand, with its reason). Play-by-LMH: the mouse and
    keys only. Matrix Vision, an on/off switch beside it: what the agent may know (on, everything
    the engine knows; off, only what the player's side could see).
  - Both are the person's alone: `POST /api/playmode {mode}` and `POST /api/knowledge {sight}`, the
    window's routes. Each change reaches the agent as a message naming the new combination.
  - Each combination has a short caption (`rules.CAPTIONS`, word for word in `viewer-app/switches.js`, checked by
    `devtools/rondbg/tests/test_ui_captions.py`), for example "Gives orders only; knows only what you can see" or
    "Plays by mouse and keys; may read the whole engine", shown in every part's tooltip, in the message
    line after a change and in New battle's Agent group. No status-row chip: it cost a row (67 px at
    1600 px).
  - Online, only turning Matrix Vision on arms it first: a warning, a second click within 4 s,
    then the switch shows honey while it stays on. Off is at once, and Play changes at once in every
    game: no position gives the agent more than Hybrid, where online games start.
  - The Guide's toolbar entry names both. rondbg's browser viewer has the three-way Play only.
- **New battle's Agent group** under the player table: Play (Wire | Hybrid | LMH) and Matrix Vision
  (On | Off), preselected Hybrid and On each time the window opens and on Reset (not remembered),
  sent as `setup.agent: {play, sight}`. Restart game keeps the start's choice.
- **Start new game's third item, Random Quick Match**: no window; it posts `/api/quick`, shows Please wait
  and starts the agent with the game. The status row's kind of game then reads Random Quick Match with
  the roll (map, size, players, teams).
- **New screens.**
  - Setup, shown on first run and again from Settings.
  - Settings: the game folder, the workspace folder, the Claude Code path, "start the agent with every
    game", sound, and the window. The window's page does the start with a game; with no page open
    (`--browser` and no browser tab), nothing starts it.
- **The panel** docks under the game viewer, as VS Code's panel sits under the editor. It has two
  tabs. "Claude Code" runs xterm.js (vendored, MIT) over the host's WebSocket to a ConPTY, and "Game
  output" holds the game's debug output and pop-ups, which used to sit under the Players strip.
  - Ctrl+` opens the panel and puts the cursor in Claude Code. When Claude Code already has the
    cursor, Ctrl+` collapses the panel. The keys never reach Claude Code.
  - Dragging its top edge resizes it, and the height is kept. Double-click resets the height, and
    the arrow keys move the edge too.
  - A button maximizes the panel over the whole game column, and the same button restores it.
  - In setup the panel stands on the right, where the installer runs, as before. In theater mode it
    spans the window under the picture and the Players strip.
- **Theater mode and full screen have no side** (owner, 2026-12-02). The feed of agent actions moves
  onto the game picture's top right corner (the same list, so message states keep updating) as a
  compact, transparent overlay: the two newest entries at full opacity, each older one fainter, gone by
  the seventh. Hovering or focusing it puts every entry at full opacity on dark glass, shows its name,
  and scrolls through the whole history; leaving it scrolls back to the newest. With no actions yet it
  is not shown. In theater mode, Talk to Agent is a one-row bar above the picture with the input on
  the right (its hint to the left of its name); full screen has no input. The viewer's name tag gives
  the corner up, and the frozen note moves to the bottom left. A one-column window (900 px and under)
  keeps theater's stacked page, so there the feed moves only for full screen.
- **The window keeps its proportions at every size** (owner, 2026-12-22, issue #58: "when run in 4k the
  ratios of the different UI panels are good, but in 1920x1080 and other resolutions, the agent chat box gets
  really wide and the viewer shrinks. Keep the ratios the same (the viewer can grow bigger, but have some
  empty space behind its unfilled area), but also make it so that the chat history panel width is resizable
  via the mouse"). It replaced "the 16:9 picture meets its box on every side" (2026-12-02), where the side
  took the width the picture could not use, so the fixed-height bar, Players strip and panel head gave a
  short window's side a third to a half of the width (1080p: 34 %, 1366 x 768: 56 %; 4K: 15.5 %).
  - the side (Talk to Agent, Agent actions) keeps 15.5 % of the window's width, its share at 4K, never
    under 280 px. Dragging the splitter (or its arrow keys, Home, End) sets the side's width exactly; it is
    kept as a share of the window (the prefs' `sideShare`), so it holds at every size. A double-click or
    Enter gives the default share back.
  - the game column takes the rest of the width. The open panel keeps its chosen height; the picture's box
    takes the height left above the Players strip, and the 16:9 picture sits in the middle of it.
  - a picture held by its height, beside a side of at least 380 px (two seats), moves the Players strip under
    Agent actions. The picture then takes the column's whole height, and Talk to Agent stays at the top of
    the side.
  - where the box is not 16:9, the well behind the picture is dressed rather than black: the picture's own
    colours, sampled small and blurred, under a faint chart graticule.
- **A running session is never fully hidden.** The panel collapses to its tab strip, which keeps the
  agent's state (working, waiting for you, idle). It starts collapsed at every program start (owner,
  2026-12-01); within a run it stays as the person leaves it. When Claude Code waits for the person (a
  permission prompt, the trust prompt, the login, or input) it does not open by itself: the collapsed
  strip takes a honey marker (an edge, the Claude Code tab tinted, the open arrow in honey) until the
  person opens it or the wait ends. Only the person's own actions open it: the tab, Ctrl+`, Start,
  Install, the chip or the banner. A start that comes with a new game leaves it collapsed. A
  `Notification` hook in the session's settings reports these. It runs the engine's Python directly
  (exec form, no shell), so it works whether Claude Code runs hooks in Git Bash or in PowerShell. In
  theater mode and full screen, an agent chip shows the state, and a wait for the person brings up a
  banner that opens Claude Code.
- **The panel's head shows the session's model and tokens** (owner, 2026-12-11: "which model is being used and
  how many tokens have been spent in real time ... that session"), such as "Opus 5.5 3.19M tokens", beside
  Restart and Stop, also while the panel is collapsed; its tooltip splits input, output, cache reads, cache
  writes and the helper agents. A `SessionStart` hook (the same command as `Notification`) and every later hook
  pass the session's transcript to the engine (`agentuse.py`), which reads each reply's usage as the file grows
  and sends the sum with every status. It counts every reply's tokens, cache reads included, so it is the
  session's whole use, not its price. Hidden until the session's first reply; /clear starts a new count.
  It counts from the program's start (owner, 2026-12-11: "I need it to display the run - the session from
  starting the program"): replies written before the program opened are left out, so a resumed session or one
  outside the program that drives the engine shows only this run's use; Restart engine keeps the start.
- **The status row says which game and what kind** (owner, 2026-12-01).
  - The kind of game: a chip for where it is played (Single player, Multiplayer, Online multiplayer)
    and the match: Quick Battle, Conquer the World (or its campaign map), a scenario, a tutorial, with
    a battle's game style, rules, map and size (`gamekind.py`: the game's `game_type` and the setup's
    option bytes, named from the lists the game writes into autostart.ini).
  - Which game: Vanilla Rise of Nations (no plugin loaded), RoN: Revived (RON Revived alone, with its
    version), or Modded Game (two or more plugins, or one that is not RON Revived) with a count. RoN:
    Revived and Modded Game open a small list of the plugins: name, version, author, description, file
    (`mods.py`, from the DLLs the game process loaded and each plugin's `.ini`).
- **Please wait** covers the picture while End game, Restart game, a new battle or a new campaign is
  under way (the engine's `busy`), with a turning ring and what is happening ("Ending the game…").
- **The Players strip has eight seats of one width**, taken or not ("No player"); they scroll sideways
  when the window is too narrow for eight.
  - **Each seat is a lobby slot** (owner, 2026-12-09; 0.7.1): a player sits in their row of the game setup, as
    they were added to the lobby, not at their player number (the colour). The seat number's tooltip
    names the game's own player number, which F1-F8 and the scripts use.
  - **A card shows the player's team, colour and flag** (owner, 2026-12-09; 0.7.1): the team right of the nation
    ("Team 2", "No team"); a small pennant in the player's colour hanging from the card's top edge; the
    nation's round flag before the name, where the game's mod brings flag art (RON Revived), found by
    nation index and then by name so the mod's new nations get theirs.
- **The title bar reads "RoN: Revived - Debugger"** (owner, 2026-12-09; 0.7.1); the program, its folders and
  the single-instance name keep RoN-RV-Debugger.
- **Every part says what it is for** (owner, 2026-12-01).
  - Each region has a plain name, and its purpose is one quiet line or a tooltip away: the toolbar,
    the game viewer, the Players strip, the panel's two tabs, Talk to Agent, and Agent actions.
  - The Guide (a toolbar button, or `?`) lays a map legend over the window. Each region gets a frame
    with its name and what it is for. It shows by itself once, the first time the game screen opens
    after setup.
  - Talk to Agent and Claude Code reach the same agent in two ways, and the window says how they
    differ. Talk is for the match: the agent reads it at its next step, even mid-move. Claude Code is
    the agent itself: watch it work, answer its questions, or type to it directly.
- **Viewer bugs from the research are fixed during the rebuild.** Answered marks survive a reconnect,
  button messages no longer stay at "Read, no answer yet", and newlines typed with Shift+Enter are
  kept.
- **WebView2 setup.**
  - Its user-data folder is in the home folder.
  - It runs with `--autoplay-policy=no-user-gesture-required`, so sound plays without a first click.
  - If the WebView2 runtime is missing, the program says so clearly and gives the link.
- **You play** (0.4.0, `docs/you-play.md`). Start new game has **Who plays** (Agent | You) at its top, and
  the New battle and Conquer the World windows repeat it with a Recording box; Settings keeps the default
  (Who plays for new games, Recording, the mark key `Ctrl+Shift+F9` and its sound). While the person
  plays, the picture pane shows the You card (Recording, counts of timeline lines, errors and
  screenshots, the last trigger, Bring game to front, Mark now); the Play and Matrix Vision switches are disabled
  for that game. When it ends, the card shows how, with Open run folder and Review with the agent. The
  host registers the mark key with `RegisterHotKey` (`src/RoNRVDebugger/App/MarkKeyService.cs`) and sends `mark`
  to the engine as the person's own action.
- **Three Play positions and Matrix Vision** (0.7.0, `docs/pure-wire.md`). Play is Wire | Hybrid | LMH and
  Sight is the on/off switch Matrix Vision (the toolbar above). Wire presses a window's buttons through the
  engine, without the mouse, and gained the rest of the unit and building orders, battle diplomacy
  (`diplomacy`) and the Conquer the World map (`campaign`); Hybrid logs each mouse or key fallback.
- **The RoN: Revived switch** (0.5.1, `docs/revived-switch.md`). The tail of the plugins pill in the status
  row (since 2026-12-09; first after the Matrix Vision switch), named `RoN: Revived` and the installed version when it
  stands alone (no game, no pill): RON
  Revived on or off in `plugins\load-order.txt` for the next start, the person's alone. With a game running
  it asks first (Enable / Disable RoN: Revived: Apply & Restart, Apply & Wait, Cancel); a multiplayer
  Apply & Restart says a goodbye in the chat before the game closes. A honey ring while the running game has
  the other setting.
- **Debug sessions** (0.5.0, `docs/debug-sessions.md` "The window"). The status row carries a debug
  status pill after the mods pill: the session's problem and severe counts (the severe count turns madder
  once there is one, with a filled chip while it is unseen) and a Multiplayer debug chip online. It opens a
  card: the mode, the latest problem lines the count counts (the last five, newest last, with their game
  time; since 2026-12-09), the last severe problem with Open folder (`/host/open` `what: "incident"`), Open session
  folder, and Severe mark in agent games. The You card adds a Severe mark button. The host registers a
  second hot key, the severe mark key (`Ctrl+Shift+F10`, id `0x5253`, beside the mark key's `0x5250`).
  Settings has a Debug sessions group: Start with Steam, Show errors in the game, both keys, the mark
  sound. No toast or pop-up when an incident is saved. The Recording group in New battle shows for both
  players.

## 7. Setup (first run)

Setup runs before the engine. Each step shows what it found and what it will change, and nothing
touches the game folder.

1. **The game.**
   - Find it, in this order: `RON_DIR`, the saved setting, the Steam default, every Steam library that
     holds app 287450. Browse is always offered.
   - Check the exe variant: stock, stock+4gb, or refused (patched or another build).
   - Check `sbl\rise_z.map`, `rise.pdb`, `d3dgl.map`, and `rise2.ini` (if it is missing: "start the
     game once").
   - Report RON Revived (the version in `plugins\RON Revived.ini`), the plugin loader, and
     `play_button`. That last one is for information only: the debugger presses PLAY.
   - These checks run as an engine command (`setup-check --json`) in the embedded Python, so the
     knowledge of the game stays in one place.
2. **Warm-up.** Build the symbol and PDB caches, with progress shown.
3. **Claude Code.**
   - Find `claude.exe`: on PATH, in `%USERPROFILE%\.local\bin`, among the WinGet links, or from npm.
     Show its version.
   - If it is missing, offer Install. That runs Anthropic's official installer
     (`irm https://claude.ai/install.ps1 | iex`) in the terminal panel, then looks again.
   - Git for Windows is optional.
4. **The workspace.** This is the agent's folder, by default `Documents\RoN-RV-Debugger`. It is
   written from the template and updated with new versions, without overwriting what the person or
   the agent added (lines added to `ronplay.md`, reports).
5. **Done.** Run again from Settings, Done saves the folders and starts the engine again when the game
   folder changed. With a game running it asks first ("A game is running. End it and use the new game
   folder?": End the game and finish | Keep playing): `/host/setup/finish` answers 409 `game_running` with
   nothing saved until `{"end_game": true}`, and that restart is not the person's Restart engine, so it
   never takes a standalone rondbg's slot (1.0.0, issue #36). The main window opens. The first agent start shows Claude Code's own trust prompt and
   login in the panel, which completes the one-time setup. The trust prompt's highlighted answer is
   "No, exit" (the workspace pre-approves tool permissions), so the panel and the README tell the
   person to choose "Yes, I trust this folder" (seen live 2026-12-01).

## 8. The agent

Setup writes the workspace, and the program refreshes it at every start:

```
Documents\RoN-RV-Debugger\
  CLAUDE.md               the agent's core instructions (under 8 KB: it loads on every turn), with a
                          "Read when" table naming the files below that it reads only when needed
  rules\play.md           game rules: the two switches, play, pause and speed, looking and its cost, keys
  rules\report.md         the bug-report skeleton and what to take out before it goes out
  ronplay.md, ronkeys.md  play notes (ronplay.md grows: "symptom -> fix" lines), hotkeys
  strategy.md             how to win: nations, counters, openings, wonders, campaign (docs/strategy.md); by section
  revived.md              RON Revived and loader debugging: logs, crash folder, settings, traps
  rvdbg.cmd               the engine CLI (for the background `inbox --wait`)
  .mcp.json               MCP server "rvdbg" -> the engine of this version
  .claude\settings.json   allows the rvdbg tools, rvdbg.cmd and notebook/report edits
  .claude\skills\         play (from the rondbg skill), online, debug, report
  .claude\agents\         ron-player (long matches), ron-eyes (questions about the picture)
  reports\                bug reports the agent writes
```

- **`ronplay.md` is merged** (`agent\manifest.json` "merged", 2026-12-09): at each start the workspace's copy becomes
  the template plus the lines written there since the program last wrote it (the person's lessons, the agent's own
  tips), each at the end of its section (`src\RoNRVDebugger\Setup\NotesMerge.cs`). The template as last written is
  kept in `.rvdbg\base\`, which tells an added line from a template line that a newer template changed or dropped.
  Owned files are ours and seeded files (`reports\README.md`) are the person's once written.
- **The lessons are dev notes** (user, 2026-12-09): they belong in the repository's `agent\ronplay.md`, so every build
  teaches every agent. `tools\pull_lessons.py` pulls the added lines there (the same merge, the same cases:
  `tests\build\notes_merge_cases.json`) and records them in `.rvdbg\pulled\`; a pulled line later deleted or reworded
  in `agent\` leaves the workspace too (kept in `.rvdbg\removed\`). `build.ps1` warns when lines wait.

- **The CLAUDE.md outline:**
  - The agent's role, and the person's four jobs: play, reproduce, debug, report.
  - The rules that carry over, each with its source (`docs/research/agent-knowledge.md` §1.4):
    - play a started match at once;
    - answer every typed message by number first (`reply --to N`);
    - the person's speed and pause are theirs, and only the person switches Play and Matrix Vision;
    - online: join only what the person names, and answer players who talk to the agent;
    - the multiplayer limits;
    - never write into the game folder;
    - ask before set or call, or a visible or loud run;
    - use state, panel, keys, units, modal and log before look, and take screenshots only with a
      reason.
  - The bug-report skeleton.
  - Since 0.3.2 the core keeps only what any moment may need (the jobs, session start, handing a match
    over, Talk, the safety rules, the tools) and a "Read when" table; the play-time rules and the
    skeleton moved to `rules\play.md` and `rules\report.md`, which the agent reads when their moment
    comes (`ron-player` carries their short form in its own agent file, 0.7.25). One CLAUDE.md only: the files are
    plain Markdown named by the table, not `.claude\rules\` (those load at the start like CLAUDE.md).
  - Dropped: worktrees, Atlas editing, decomp, Brave, push notifications, and the owner's name.
- **Their login, our settings** (owner, 2026-12-01). The session keeps the person's Claude Code login,
  so there is no second sign-in, but loads only the workspace's settings, our MCP server and our
  instructions. That way the agent behaves the same on every PC. The launch:
  ```
  claude --setting-sources project,local --strict-mcp-config --mcp-config <home>\claude\mcp.json
         --settings <home>\claude\session-settings.json --name "RoN-RV-Debugger"
         [--model <alias>] [--continue] "<first prompt>"
  env: CLAUDE_CODE_DISABLE_AUTO_MEMORY=1, ENABLE_CLAUDEAI_MCP_SERVERS=false, RVDBG_STATE=<state>
  ```
  - `--setting-sources project,local` leaves out the person's user settings: their hooks, plugins,
    permission rules and env.
  - `--strict-mcp-config` leaves out their other MCP servers and plugin servers.
  - The two environment variables turn off auto memory and claude.ai connectors.
  - `--settings` adds our permission rules and hooks for this session; lists merge.
  - A Settings switch, "Use my own Claude Code setup too" (off by default), drops the first two flags
    and the environment variables.
  - Settings also has "Agent model": Haiku (the default), Sonnet or Opus, passed as `--model` (Claude
    Code's alias: the latest model of that family), always with `--effort medium` (owner, 2026-12-11: "Make
    sure it's set for normal / medium thinking"). Haiku is the default since 2026-12-22 (owner: "offer Haiku,
    Sonnet, and Opus as three model choices ... with Haiku as the first option"; a missing setting means
    Haiku). An earlier setting's value "default" stays and runs Opus (`ClaudeLaunch.LegacyDefaultModel`), so
    a stored choice never changes; Settings shows it as Opus. Before, "default" was the program's choice:
    Opus since 0.7.25 ("since we're trying this new method go ahead and switch opus 5.5 back on"), Haiku in
    0.7.23-0.7.24 ("let's try Haiku 5.5"; "can't you just set the program to Haiku?"), before that no
    `--model` (the person's own Claude Code default). The saved setting is never changed. The `ron-player` helper, which
    plays the matches, runs on the same model (`model: inherit`, 0.7.24; it was pinned to Sonnet, so on 0.7.23
    a Haiku session still played on Sonnet); `ron-eyes` stays on Haiku.
  - Opened by hand (no command line), the game screen first asks which model the agent uses ("Model
    choice", more tokens buy a smarter model), three picks one above the other: Haiku 5.5 (the default,
    medium token use), Sonnet 5.5 (heavy), Opus 5.5 (extreme); until 2026-12-22 it offered Opus (the
    default) and Haiku. The pick saves agentModel as its own model, Escape keeps it, and the question comes
    once per start (`HostContext.AskModel`, `/host/info` askModel, `POST /host/model-asked`; 1.0.0, issue
    #48, user: automation games should not bother with it, so any start with arguments is never asked).
  - The person's `~/.claude/CLAUDE.md` is not governed by `--setting-sources` (as far as the docs say).
    The workspace CLAUDE.md states that it takes precedence for this work.
- **How it plays** (2026-12-02, reworked 2026-12-09, `docs/wire-play.md`). On Play-by-Wire the agent plays
  by orders and events: `units` (its units and buildings with ids), `can` (what a building can queue now,
  with costs), `order`, `modal --press` (an engine press), `events --wait`, `state`, `seen` and `tile`; it
  looks only to check something or when the person asks. On Hybrid it plays the same way and uses the
  mouse and keys only for a step no order or engine press can do, or when an order's reply says the game
  did nothing, giving `why` each time. On Play-by-LMH it plays by picture, mouse and hotkeys. With Matrix
  Vision off it reads only what the player could see. CLAUDE.md's rule 3, `rules/play.md`'s "Play
  and Matrix Vision" section, `ronplay.md`'s `## wire`, the play, online and debug skills and the ron-player agent say so.
  The switches are the person's: a refusal names its switch, and the agent asks rather than working
  around it (another tool, a stop or restart, the window's routes).
- **The kickstart.** The host starts `claude` in the ConPTY, with the workspace as its folder and a
  first prompt:
  - read CLAUDE.md and check `status`;
  - greet the person in the feed with `reply`;
  - if a match is playing or `status` has a `starting:` line (a match loading, a campaign starting), hand
    it to the `ron-player` agent in the same turn, without waiting for the load: the player reads its
    notes while the game loads, waits for the match and plays from its first seconds. Handing over only
    after the load left the match unplayed for 13 s (run 2026-12-03-002: playing at 19:32:14.7, the
    handover brief, the player's cold reads, first order at 19:32:28);
  - otherwise arm `rvdbg.cmd inbox --wait 3600` in the background.
  - **What the player costs** (0.7.25; owner, 2026-12-11: "that count is superbly high and needs a way to
    bring it down"; agreed steps: compress, then a third fewer replies). Every reply of the player re-reads
    its whole context, so the count is replies times context. Run 2026-12-11-003 (Sonnet player, 85 s): 33
    replies of 37k-81k: the fixed part (Claude Code's own prompt, all 66 tool descriptions, ~14k of them) plus
    17k of notes read at the start (`ronplay.md` whole, the `rvdbg-play` skill, `rules/play.md`), 96% cache
    reads. Now the player's agent file is its rule sheet (the play skill and `rules/play.md` in short), it
    takes 42 of the 66 tools (`tools:`, no engine-debugging or game-start tools, no Bash), reads only the
    lessons and its mode's section of `ronplay.md` (Grep, multiline), decides about every 8 game seconds
    (`events(wait=8)`, was 3 to 5 s) and sends independent orders and reads together in one turn (the
    MCP server runs them one after another, `mcp_server.py`).
    In Code Mode (1.1.0, section 9) the player has the six Code Mode tools: it reads
    `api_reference` once and does each decision's reads and orders in one `run_code` program, so one reply
    carries what took several.
    The handover (0.7.26; owner: yes to "a fresh player every few minutes"): late in a match the history
    is the largest part (run 2026-12-11-004: 25k to 87k over 100 replies). The engine's meter
    (`agentuse.py`) reads each subagent transcript's `.meta.json` (agentType) and the context of its latest
    reply; once the newest `ron-player` passes 50k (`HANDOVER_TOKENS`, again each 10k more) the engine adds
    a `HANDOVER:` line to its replies (`daemon.py` `_handover_lines`). The player ends with a `HANDOVER`
    report (its rules, "Handover") and the main agent starts a fresh player with that report as its brief
    (CLAUDE.md, the `rvdbg-play` skill). A cost per reply of (fixed + history) with history growing ~620
    tokens a reply and each handover costing ~200k (a few main-agent replies and the fresh player's start)
    is lowest near 40 to 50k; 50k keeps the gaps with no player (seconds while the next one starts) to
    about one every 3 minutes.
    The token cut (1.5.0; the owner's goal: a match for a quarter of the tokens, every feature kept). A
    65-minute match with 1.4.0 on Haiku cost 18.1M tokens: 409 player replies at a mean context of 38.5k
    (16 players, each starting at 16k and reading the 26k-character reference), and 2.3M for the main
    agent's two replies per handover. A reply costs its whole context, so the cut is fewer replies and less
    context in each:
    - One call starts a player. A handshake with `intro` brings the last player's notes, the person's
      lessons, the guide sections on the nation and the opening, and the play functions in a line each
      (`planbrief.py`, `guides.py`, `codeapi.index(play=True)`): 13k characters, about 5k tokens, in place of
      the whole reference and several Greps.
    - `reply`, `check`, `lesson` and `notes` ride on the turn's `plan` call, so an answer to the person, a
      lesson or the notes cost no reply of their own. A call with only notes is a turn and sleeps; a `to`
      that names no message refuses nothing.
    - `api_reference` reads one function (`name`), one section of the guides (`guide`) or the lines with a
      word (`find`), so the player needs no Grep or Edit: its tools are Read, Write and the engine's.
    - A report names the roster lines that did not change (`as before: ...`) and leaves out the game notices
      it tells itself.
    - A place under attack wakes again only after 60 game seconds, or when the attackers doubled, and an
      early report moves the next sync, so no report follows another within the minute.
    - The handover comes at 30k (`HANDOVER_TOKENS`, again each 6k). The player ends with the one word, the
      engine keeps its `notes` for the next one, and the main agent copies nothing: its brief for the new
      player is one fixed line. Why 30k: a reply costs (the context after the handshake + 600 a reply since)
      and a handover costs the main agent two replies (120k and more in the owner's setup with its plugins,
      measured; less in a plain install), so a player is cheapest at about 21 replies there, which is 33k, and
      at fewer where the main agent is smaller.
    Measured (2026-12-23, a stock mirror, Haiku, a player run by itself with the pack's sheet): a player
    starts at 11.2k tokens (Claude Code's own 2.9k, the sheet 3.2k, the engine's six tools 4.1k, Read and
    Write 1.0k), is at 16.8k after the handshake and grows about 600 a reply. The same stretches of game
    time cost a third to a half of the 1.4.0 match's: 0:00 to 6:24 about 0.19M against 0.56M, 6:24 to 12:30
    about 0.30M to 0.39M against 0.77M. As a subagent in the owner's own setup each reply carries about 4.5k
    more (their CLAUDE.md files and connectors), and the main agent still pays for each handover: a reply
    there costs about 33k all told, against 44k in the 1.4.0 match. With the replies a replay of the 1.4.0
    transcript drops (409 to about 250: attacks told again, answers, a sync right after an early report),
    the whole match comes to about half; the late game, where most of those replies were, was not played
    here.
    What 75% takes: about 250 replies at 18k all told. Two more steps, the owner's decision of 2026-12-23,
    both part of 1.5.0:
    - **Stand-alone players.** The main agent starts `rvdbg.cmd play` once a match (`playercli.py`,
      `playerrun.py`; `docs/developers.md`, "Stand-alone players"). Each player is a Claude Code run of its
      own (`claude -p`) with the sheet as its system prompt, the engine's MCP server alone and no built-in
      tool: nothing of the person's setup is in its context, and a handover costs the main agent no reply,
      because the runner starts the fresh player. The `ron-player` subagent stays as the fallback.
    - **A shorter fixed start.** These players get the six tools with short texts (`RVDBG_TOOLS=player`, 5.5k
      characters against 9.0k; `api_reference({name: "plan"})` has the rest), no Read or Write
      (`debug.incident` reads an incident and writes the guess), a shorter sheet, and a handshake that lists
      the functions of normal play only.
    - The handover of a stand-alone player comes at 20k (`HANDOVER_SOLO`): it is at about 12k after its
      handshake and grows about 800 tokens a reply, and a handover costs only its own first two replies, so
      a reply costs least, all told, with the limit between 17k and 21k. A player that plays on past it is
      ended by its runner (`HANDOVER_SOLO_END`).
    - The report tells idle units in a line for each class (Citizens, Merchants with the rare resources
      still free, Scouts, military, ships, aircraft, others), so the player sees them without a read of its
      own, and the rule `merchants` sends idle Merchants before it trains one.
    Measured (2026-12-23, a stock mirror, Haiku, Dutch against one computer opponent, 28.9 game minutes,
    four players): a player starts at 6.8k tokens, is at 12.0k to 12.9k after the handshake and grows about
    800 a reply. By game time, against the 1.4.0 match: 0:00 to 6:24, 6 replies and 0.076M against 16 and
    0.56M; 6:24 to 12:30, 9 replies and 0.156M against 20 and 0.77M; 12:30 to 28:54, 45 replies and 0.913M,
    where 1.4.0 spent 3.17M in 83 replies to 30:00. All told 1.145M against about 4.3M for the same stretch:
    73% less, with the main agent's part one reply for the whole match. That includes one player that took
    the handover line for a stranger's order and grew from 20k to 36k; the runner's stop was added after it.
    That match also put a routine report off (2 minutes, then 3) after an answer with nothing for the plan,
    which spared it one reply (the report of 1:57 to 3:58), about 1% of its tokens; the owner dropped that
    the same day: the player gets its report every `every` seconds whatever it answered.
    The nation was in the Industrial Age with 5 cities and 136 population at 29:06. The late game, where
    1.4.0 spent two thirds of its tokens at ever larger contexts, was not played here: a whole match has
    still to be compared, and since these players never grow past their limit, it should come out at or
    under a quarter.
    The first whole match in the built program (the owner's, 2026-12-23, 1.5.0, Haiku, 63 game minutes, a
    2v2 on a Big Huge map with about 30 Talk messages): 7.7M tokens against 18.1M, 57% less. To 31:20 seven
    stand-alone players spent 1.65M in 91 replies. Then one ended with `HANDOVER` above a summary, the
    runner took that for its report and stopped, and the main agent went on with subagent players: 4.87M
    in 129 replies, 3.0M of it by one that was asked nine times to hand over and grew to 88k, and 1.19M
    for the main agent. All three faults are fixed in 1.5.1 (`docs/developers.md`, "Stand-alone players");
    with the runner going on, the same match would have come to about 4.3M.

  Resume uses `claude --continue`.
- **Talking.** The Talk box goes through the engine's inbox exactly as today: numbered messages are
  appended to every tool reply, and the background `inbox --wait` wakes an idle agent. The person can
  also type straight into the panel.
- **When it starts.** The panel offers Start. Starting a game also starts the agent when "start the
  agent with every game" is on (the default) and none is running.
- **Cost.** It runs on the person's own Claude plan or Console account. CLAUDE.md keeps it frugal: text
  tools before pictures, and small zooms.
- **Bug reports** are saved in `reports\`, and the window has an Open reports button. The report skill
  tells the person to send the file to whoever gave them the program. The real destination (a
  repository's issues, a Discord channel) is one line to fill in later.

## 9. The engine (copied from rondbg 2.5.0)

rondbg is copied into `engine/` from the RoN workspace's `devtools/rondbg` at root commit `3308b26`.
That is version 2.5.0 plus the numbered Talk messages and `reply --to`. It is then converted. At
first the copy stayed portable, so later rondbg fixes could be ported the way RON-Revived ranges are
ported into Revived-Mod:
- the module and function structure stays;
- the app-mode changes are kept in few places;
- `devtools/rondbg/UPSTREAM.md` records the base commit and the port steps.

**Since 2026-12-02 the engine goes its own way** (owner): rondbg is no longer developed, and nothing is
ported in either direction. `devtools/rondbg/UPSTREAM.md` keeps the copy's history; the module structure stays
only because it works, not for ports.

**Since 2026-12-09 the engine is rondbg** (owner): the engine moved from `engine/` into
`devtools/rondbg/`, replacing the frozen rondbg 2.5.0 there, and rondbg is developed again as the engine.
The app runs it in app mode and installs it as `engine\`; Claude Code runs the same code standalone
(`docs/developers.md`, "The engine and rondbg").

The conversion:

- **Names.** The user-facing name is `rvdbg`: the CLI wrapper `rvdbg.cmd`, the MCP server `rvdbg`, and
  the messages. Module names stay.
- **App mode** (`--app`, or the environment the host sets):
  - The home folder is `%LOCALAPPDATA%\RoN-RV-Debugger`. It holds the port file, the logs, the restore
    marker and the INI backups (moved out of `%TEMP%`), the caches, `runs\` and the pictures.
  - The mutex is `Local\rvdbg-daemon`, and the ports come from the host. A standalone rondbg that holds it
    is asked to shut down: at program start only an idle one, on Restart engine (`RVDBG_TAKE_OVER=1`) also
    one that runs a game (`slot.py`, 2026-12-09). What stays in the way is an `error: ` line on stderr and
    exit code 3; the host shows the sentence as the engine's error.
  - There is no idle exit.
  - `view` reports the window instead of opening a browser.
  - The port file carries the version and a token.
  - The HTTP server accepts only the host's secret, and clients never start a daemon themselves.
- **No walks up the folder tree.** No `decomp\...\runs` and no local Atlas checkout. The Atlas comes
  from the public site, with the bundled index as fallback.
- **Frida's temporary files.** The engine runs with TEMP and TMP in its home folder's `tmp\` and
  clears stale folders there when it starts. Frida leaves about 15 MB per session; 4.65 GB had piled
  up on the developer's PC.
- **Coexistence.**
  - The engine refuses to start a game while another rondbg-family engine owns the settings (rondbg's
    restore marker with a live pid), or while a `riseofnations.exe` that it did not start is running.
    It says why.
  - Standalone rondbg is this same engine (`devtools/rondbg`), so the two take one engine slot
    (`daemon.serve`, `slot.py`): only one runs at a time, and the app takes the slot back from a
    standalone rondbg. The engine never writes into rondbg's state folder.
  - A new start that replaces a running game (Restart, New Battle, Quick Match, Conquer the World, Main
    Menu) runs the check before it stops that game (`startops._stop_before_start`), with the running game's
    own pid excepted (an attached game is not in `_SPAWNED`): a refusal leaves the match running (1.0.0,
    issue #1).
- **PLAY.**
  - In headless runs `GetForegroundWindow` answers with the game's own window. RON Revived's PLAY
    checks that window together with `GetAsyncKeyState`, which rondbg already answers.
  - The engine presses PLAY at every single-player match start in a headless run, whether the match
    came from an autostart or from the menus.
  - It acts only while RON Revived's wait loop is polling: `GetAsyncKeyState` calls for Space and Enter
    whose caller is in RON Revived's module. Then it presses Enter once and logs it, so it never sends
    a stray key.
  - A setting turns this off (`RVDBG_AUTO_PLAY=0`), and the agent then presses Enter itself.
  - The old RON Revived (a `winmm.dll` with `ron_camera.ini` in the game folder) runs the same wait
    loop and is answered the same way; setup-check reports it with `kind: "winmm"`.
  - RON Revived must load at all: the RoN Plugin Loader's safe start skips every plugin when the
    last start never reached the menu, and loader 1.1.0 counted only a drawn menu, which an autostart
    never shows. Loader 1.1.1 also counts a running match (checked live 2026-12-01: two battles in a
    row both loaded RON Revived and both got PLAY pressed).
- **Setup support.** `setup-check --json` (game folder, variant, files, RON Revived, loader,
  `play_button`) and `warm` (build the caches). Both work before the daemon runs.
- **Tests.** The 195 copied tests pass, plus tests for each change.
- **Wire play and Sight** (2026-12-02, version 0.2.0; switches reworked 2026-12-09; the design and its
  reasons are `docs/wire-play.md`, the engine facts `docs/research/orders.md` and
  `docs/research/events-sight.md`):
  - **The switches** (`rules.py`): `PLAY_MODES` (`wire`, `hybrid`, `lmh`) and `SIGHT_MODES` (`insight`
    = Matrix Vision off, `engine` = on). `MODE_TABLE` is the spec's tool table as data, op -> one
    cell per combination (`MODE_CELLS`: the six pairs), each `run`, `filtered`, `limited` or `refused`;
    `mode_rule` and `refusal` (one line naming the switch: "refused by Play-by-Wire (engine routes
    only, no mouse or keys) during a match: ...", "refused by Matrix Vision: off (only what the
    player could see) during a match: ...", or Play-by-LMH). `by_hand` marks Hybrid's mouse and key
    calls (and a `modal --press` that may fall back to a click) so the reason (`why`) is kept and the
    Agent actions log shows them by hand. `COMBINATIONS` is the agent's message for each pair and
    `CAPTIONS` the window's caption. An op missing from the table is refused with Matrix Vision off (a
    test checks every `op_*` has a row). `Daemon.mode_of` applies it to every agent request during a
    match (outside a match everything runs; the viewer's own requests are never limited) and puts the
    mode in `self._tl.mode` for the op. A single-player start that reaches a multiplayer match moves Matrix
    Vision to off once, with a `notice` to the agent. `filtered` and `limited` ops fail closed unless listed in `FILTER_BUILT` /
    `LIMITS_BUILT`.
  - **Orders** (`orders.py`, `OrderOps.op_order`, the `order` job in `hooks/orders.js`): 15
    verbs, each a `CommandManager::issue_*` called on the game thread from the pump, with a zeroed
    0x9D4-byte Group of our own (the selection is never touched). `orders.plan` refuses in one line
    what a player could not order (not yours, not seen, not at war, a blocked site, too few resources,
    a tech not available) and splits big groups (64 ids per command); the job repeats the interface's
    checks (`check_accept_issue`, pay, `type_avail`, `can_queue`, a full building) and judges
    acceptance by the `CommandPackage` growth. The reply names what was sent, then what the engine did
    (order class or queue length, read back after the turn; online after `rules.order_wait_frames`).
    Orders mark the run played, never altered. `army` move / attack-to / patrol is a short form of
    `order` for the agent's own military; `army --who N` and `explore` stay script functions (Wire
    and Hybrid only, single player, marking the run altered; with Matrix Vision off own units only).
  - **Sight** (`sight.py`, the `sees` job): one job per read asks the game's own named `is_seen` /
    `is_now_seen` virtuals and `WorldData::was_seen` / `is_seen` for the objects and tiles at hand;
    anything unanswered counts as not seen. `state`, `units`, `seen`, `tile` and `can` filter through
    it with Matrix Vision off (other players by the shared fields only; their objects only while
    seen now; tiles only explored, `tiles.insight_view` an allowlist); with it on they give the whole
    picture and mark what the shroud would hide `[engine] `.
  - **The limits for Matrix Vision off** (`sightlimits.py`, `sightlimits_data.py`): `eval` checked call by call
    against the 873 classified script functions (the generated block, `make_sightlimits_data.py` from
    `docs/research/script-functions-sight.tsv`), `get`/`dump`/`watch`/`set` paths against own-side
    allowlists, `call` (only `Leader::can_pay`), `console` (an allowlist), `trace`/`results` (calls on
    unseen objects only counted), `log` (only named writers shown).
  - **Events** (`events.py`, `hooks/events.js`): hooks on `Object::take_damage`,
    `Object::die`, `Build::train`, `Build::activate`, `Leader::gain_tech`, `Cities::capture_city`,
    `Unit::swap_team` and `Build::swap_team`, and a poll from the pump (spotted, citizen idle,
    resources low or at the cap), into a ring of 512 entries that `events [--wait S]` drains. Each entry
    carries whether your player saw it at that moment; with Matrix Vision off only yours and what was seen
    pass. The hooks are attached only while `events` may be used (off on LMH with Matrix Vision off;
    `EventOps._events_sync`).
  - **`can`** (`ButtonOps.op_can`, the `can` job): what one of your buildings can queue now, with cost and
    the reason when not; `units` now also lists your buildings with ids, tiles and queues.
  - **Starting** (`battle.py`): `agent_options` for New battle's `setup.agent`; `quick_match` rolls a
    Random Quick Match (`op_quick_match`, `/api/quick`; Restart replays the roll). Every start begins on
    Hybrid, a single-player one with Matrix Vision on, an online one with it off (a Main Menu start
    keeps Play on LMH until a battle starts); `restart` keeps the start's choice.
- **Standing orders** (`docs/standing-orders.md`). A match's turn is one `plan` call: the agent sets rules and a list of
  orders, the engine carries them out between its turns, and the call sleeps until the next report or until something
  needs the agent. The person can stop it with **Hold** above the feed; only they release that.
- **Code Mode** (1.1.0; the design and its reasons are `docs/code-mode.md`). The MCP server lists six tools
  instead of one each: `api_reference`, `run_code`, `plan`, `look`, `reply` and `status`. Every other tool is a function of
  a TypeScript API that a program calls (`game.state()`, `order.order({...})`, `input.click({...})`), so one
  `run_code` does a whole piece of work and returns only what the program returns.
  - **The runner is in the engine** (`CodeOps.op_run_code`, `codeops.py`): the MCP server and `rondbg run
    FILE.ts` forward the program to it. `sandbox.py` transpiles it with the TypeScript compiler (loaded once)
    and runs it in a fresh V8 context per program (128 MB, the program's `timeout_ms`, default 60 s, at most
    600 s), with only the API bridge, `console.log` and `sleep`. Strict mode, no `eval` or Function
    constructors, a guard in every loop; a program past its limit returns its partial logs, and an op it
    was waiting on finishes inside the engine before the next program may start.
  - **The API is generated from the tool table** (`codeapi.py`): one function per tool in one namespace
    each (`game`, `units`, `order`, `input`, `debug`, `atlas`), plus `memory` (routines and notes,
    `routines.py`, `memoryapi.py`) and `sweep` (seed sweeps, `sweep.py`, `sweepops.py`). A call runs the
    same argument checks as the MCP server and the same op through the daemon's request path with the
    agent's source, so every switch and refusal holds; a refusal throws `ApiError` with the tool's line.
    `api_reference` returns one line per function, the sandbox's rules and the sections of the guides; `name` gives one declaration in full, `guide` and `find` read the guides (`guides.py`).
  - **Messages once per program.** `Daemon.handle` is split into the core (switches, the op, the action log)
    and the wrapper (notices, play check, inbox, reminders, handover): calls inside a program take the core
    only, and the wrapper runs once on the `run_code` reply.
  - **Results** (`toon.py`, `resultcap.py`): TOON, capped at 12,000 characters (logs at most a quarter), a
    cut result saying its size and how to return less.
  - **The classic tools** stay behind `RVDBG_TOOLS=classic` (the program's `agentTools` setting, `code` or
    `classic`, which the workspace's `.mcp.json` passes on) and are the fallback when Code Mode's
    dependencies are missing (`codedeps.py`).

## 10. Build and packaging

The repository layout:

```
src/RoNRVDebugger/   the C# host
ui/                  the window's page (html, css, js; vendor/xterm)
devtools/rondbg/     the engine, which is rondbg (+ capture/, vendor/, viewer/, tests/)
devtools/unit-stress/, devtools/game-mirror/   tools that drive rondbg
agent/               the workspace template (CLAUDE.md, notes, skills, agents, settings)
tests/               host tests, UI checks (headless Edge over CDP, no npm)
docs/                design, plans, research
build.ps1            one command: capture DLL, payload, publish
```

- **`build.ps1`:**
  1. Builds the capture DLL, with zig from Python's `ziglang`.
  2. Assembles the payload into one zip: Python 3.14.8 embeddable from python.org (cached and checked
     by hash), frida 17.27.4, the engine, vendor, the UI and the agent template.
  3. Runs `dotnet publish` (single file, self-contained, compressed) with the payload as an embedded
     resource.

  The result is `dist\<version>\RoN-Debugger.exe`, expected at about 120 MB: about 51 MB of .NET
  and about 70 MB of payload.
- **Unpacking.** At start, the exe unpacks the payload once per build into
  `%LOCALAPPDATA%\RoN-RV-Debugger\runtime\<build>\`, and removes older builds except the previous one.
- **Version.** It is set in one place, the host project's `Version`, and the engine's VERSION follows
  it. The window and `status` show it.
- **Code layout (0.9.0; owner: "this is a huge revision, it will be 0.9.0").** The code is arranged by job
  with the same features: one C# type per file, the engine's daemon split into op mixins and its Frida
  script into `hooks/*.js`, the viewer on one core (`ui/js/viewer-core/`), the stylesheets and UI checks
  split by job, one copy of each helper, and comments that say what and why. `docs/developers.md` maps it.
- **Notices.** `NOTICE.md` lists the third-party licenses, and the exe carries them (About).

## 11. Testing

- **Engine.** The copied unit tests, plus new ones for:
  - the app-mode paths and names;
  - the token checks;
  - the PLAY logic, with a fake game;
  - `setup-check` against a fake folder;
  - the refusal when another engine owns the settings.
- **Engine, Wire play and Sight** (2026-12-02; 461 engine tests in all):
  - `test_modes.py`: every row of the tool table in all six cells, the refusal wording, and that
    every daemon op is classified;
  - `test_orders.py`: each verb's byte layout against the map's `issue_*` addresses, the refusals
    (hidden and missing targets read the same), splitting, the online wait, `army` on orders and its
    script form, and a Node harness that runs the real Orders code (`hooks/orders.js`, `hooks/buttons.js`) on fake memory;
  - `test_sight.py`: the filtered reads with Matrix Vision off and on, the tile allowlist, and the `sees` job
    in the Node harness;
  - `test_sightlimits.py`: the limits of each raw tool, the masking of pointers, and that the
    generated script-function block is current;
  - `test_events.py`: filtering, coalescing, the research/grant split, a new match, and the Events
    section in the Node harness (attach failures, ring overflow, the polls);
  - `test_can.py`: your buildings in `units`, `can`'s reasons and refusals, and its job in the harness;
  - additions to `test_battle.py` (Agent options; 1,000 Random Quick Match rolls each checked),
    `test_daemon.py` (start defaults, the multiplayer move to Matrix Vision off, the switch messages),
    `test_viewer.py` (`/api/knowledge`, `/api/quick`) and `test_gamekind.py`.
- **UI, the switches:** `tests/ui/checks/ready.mjs` checks both switches (order, tooltips), the New battle
  Agent group reaching `/api/battle`, and Random Quick Match posting `/api/quick`; `tests/ui/checks/online.mjs`
  checks the online arming of Matrix Vision; `devtools/rondbg/tests/test_ui_captions.py` checks the window's
  captions against `rules.CAPTIONS`.
- **Host.**
  - Unit tests for finding things, writing and updating the workspace, and settings.
  - `--verify-host`: opens the window, checks that the page reaches the host, and exits 0 or 1 (it
    does not start or check the engine).
- **UI.** Headless Edge checks every region and screen in `--browser` mode, with screenshots at desktop
  and narrow widths.
- **Live, on the developer's PC** (headless, settings restored):
  - setup against the live install;
  - New battle, Restart, End and New CtW from the window;
  - picture and sound in the window;
  - RON Revived's PLAY pressed (the live install has `play_button=1`);
  - the Claude Code panel starts Claude Code, connects, and answers one Talk message;
  - closing the window restores everything;
  - Wire play: the order verbs (all but repair and an attack on an enemy at war), events, `seen`, `can`, the limits for Matrix Vision off, two Random Quick Matches and
    a Restart of one. The acceptance match on Wire with Sight In sight (Matrix Vision off today;
    run 2026-12-02-012, 1v1): 33 game minutes
    played by 1,884 orders through `units`, `can`, `events` and `state`, with no `look`, `click` or
    `eval`, and the run not marked altered; the army fought. The match did not end: its Custom rules had
    no time-limit victory and the scripted decision loop stayed in the Ancient Age, so it was not played
    to a win (what was not reached yet is in the repo's GitHub Issues).

## 12. Risks

- **Nothing is signed.** SmartScreen warns on first run. Smart App Control or antivirus may block
  Frida's unsigned `.pyd`, its helper exes or the capture DLL. The README explains this; signing is a
  later decision, because it costs money.
- **Windows 10.**
  - WebView2 may be missing.
  - .NET 10 officially lists only some Windows 10 editions.
  - Headless drawing has only been checked on Windows 11.
- **About 120 MB.** It has to be shared by link, not as a chat attachment.
- **The agent runs on the person's plan.** Long matches use their limits.
- **Online chat from other players reaches the agent.** CLAUDE.md treats it as untrusted text, never
  as instructions.
- **A second Claude client takes the messages.** For example, a VS Code session with the same MCP
  server consumes the viewer messages. CLAUDE.md and the README say one agent at a time.
- **Long engine operations block a tool call** (start up to 420 s, restart up to 640 s). The window
  shows progress.

## 13. Left to the builder

These are left to the builder:
- the visual design (with frontend-design);
- file and class names;
- the proxy and the ConPTY wrapper;
- how the payload is compressed and unpacked;
- test tooling details;
- the exact kickstart prompt, and the CLAUDE.md wording within the outline;
- setting names.

Checked against Claude Code's docs on 2026-12-01:
- **The trust prompt cannot be pre-accepted.** The person answers it once in the panel. A project's
  `.claude/settings.json` (allow rules, `enabledMcpjsonServers`) counts only once the folder is
  trusted. `--settings` and `--mcp-config` on the command line add rules and servers for the session.
- **Permission rules:** `mcp__rvdbg__*` allows every tool of the server. `Bash(./rvdbg.cmd *)` and
  `PowerShell(./rvdbg.cmd *)` share one shape. Test the exact PowerShell form (`./` or `.\`) live.
- **Auto mode** stays off with `permissions.disableAutoMode: "disable"`. `defaultMode` `auto` is
  ignored in project settings. The allow rules cover the rvdbg tools, `rvdbg.cmd`, and Edit/Write of
  `ronplay.md` and `reports\`; anything else asks, and a prompt stops the match until the person answers
  it. 2026-12-02: lessons appended with a shell command (`cat >>`, a python heredoc) stopped two matches;
  the agent files now say to use the Edit tool (owner: no auto mode needed for that).
- **The CLI:** `claude "prompt"` starts an interactive session with a first prompt. `--continue`
  loads the most recent conversation in the folder. `--name`, `--model`, `--effort`,
  `--append-system-prompt`, `--setting-sources`, `--strict-mcp-config`, `--mcp-config` and
  `--settings` all work in interactive mode.
- **Hooks:**
  - `Notification` fires with `notification_type` `permission_prompt`, `idle_prompt`,
    `agent_needs_input` and others.
  - A hook with `args` runs in exec form (the program directly, no shell); without it, the shell
    form. On Windows a `.cmd` hook needs the shell form, which PowerShell cannot parse for a quoted
    path plus arguments, so the session hook uses exec form.
  - `shell` defaults to PowerShell when Git Bash is missing.
- **The login** lives in `%USERPROFILE%\.claude\.credentials.json`, outside the settings files.

Still to check live:
- whether the PowerShell tool runs a command in the background and wakes the agent when it ends
  (documented only for Bash; the timeouts section names both);
- whether `--strict-mcp-config` also leaves out claude.ai connectors (the environment variable
  covers it anyway).
