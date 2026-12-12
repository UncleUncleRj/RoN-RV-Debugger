# rondbg engine and operations (input for the RoN-RV-Debugger design)

Source: `C:\Users\minus\Projects\RoN\devtools\rondbg`, v2.5.0 (`common.VERSION`), read 2026-11-30. File names below are relative to that folder.

**Shape.** Three processes:
- the client: `rondbg.py` (CLI) or `mcp_server.py` (stdio MCP);
- the daemon: `daemon.py` = `Daemon(PlayOps)`, plus `viewer.ViewerServer` (HTTP) in the same process;
- the game: `riseofnations.exe`, 32-bit. Frida injects `agent.js`, and `agent.js` loads `capture/build/rondbg_cap.dll`.

`agent.js` exports `early, install, ctwskip, base, readabs, job(kind=console|call|input|read|write|wait), hook, unhook, hookcounts, status, watch, unwatch, selftestinput, setactivation`. Pictures and sound travel through shared memory `Local\rondbg-frame-<pid>` and `Local\rondbg-audio-<pid>` (`framebuf.py`).

## 1. Operations

The daemon dispatches `op_<name>` (`-` becomes `_`): 55 handlers, plus `dump` as an alias of `get`, for **56 ops**. The CLI exposes 51 of them, the MCP server 47 tools (the README's "42" is out of date).

Legend:
- **LMH**: Y means the op is allowed in Play-by-LMH while a match plays (`rules.LMH_OPS`). Every op works at the menus and in the lobby, and requests with `_source:'viewer'` skip the check.
- **Gate**: the opt-in flag the op needs.
- **MP**: what happens in multiplayer (`game+0x820 & 4`).

| Op | Args (defaults) | CLI | MCP | LMH | Gate | MP | Purpose |
|---|---|---|---|---|---|---|---|
| `start` | autostart F, solo F, set [K=V], switches [], steam F, loud F, logs F, reveal F, deadline 30, trace [fn], n 20, unpause F, loads F, headless T (`--visible`), draw T (`--no-draw`), activation pointer\|patch, size 1920x1080, online F, next_game (internal) | Y | Y | Y | - | `online` refuses autostart/solo/set/reveal/trace/unpause/visible/no-draw/loud/next_game; forces steam | Back up and write the test settings, spawn the exe under Frida (2 tries), check headless drawing (pointer, then patch fallback), set play_mode (lmh if online, else wire) |
| `attach` | pid None | Y | - | - | - | - | Attach to a running exe; no settings, no headless |
| `stop` | - | Y | Y | Y | - | - | WM_CLOSE, then kill; restore the settings; diff the user folder; copy `Logs\` |
| `restart` | - | Y | Y | - | - | - (viewer button refused online) | The last start with options and nations pinned (`_match_recipe`), seed and nations compared; after `ctw`, a new campaign |
| `shutdown` | - | Y | - | Y | - | - | Stop the game, exit the daemon |
| `restore` | kill F | Y | - | Y | - | - | Crash recovery from `restore.json`; `kill` ends the earlier run's game |
| `status` | - | Y | Y | Y | - | - | pid, run, exe variant, frame, drawing, capture/audio counters, window, pop-ups, mp, play mode, online |
| `unpause` | timeout 180 | Y | Y | - | - | refused (uses console `go`) | Wait for the match; `go` if paused |
| `ctw` | nation Americans, timeout 60 | Y | Y | - | - | - | Close the game; new Conquer the World campaign (next_game=9, `ctwskip`, two clicks at 1920x1080) |
| `ctw_nations` | - | - | - | - | - | - | Viewer `GET /api/ctw-nations` (called directly) |
| `battle_options` | - | - | - | - | - | - | Viewer `GET /api/battle-options`: lists, defaults, nations (`battle.catalog`) |
| `battle` | setup {options, players[{tribe,who,handicap,name}], seed} | - | - | - | - | - (refused online) | Viewer New battle: autostart + `-automation` + unpause |
| `results` | id None | Y | Y | - | - | - | Calls recorded by `start --trace` |
| `look` | zoom (minimap\|commands\|selection\|resources\|top\|play\|x,y,w,h), width, quality | Y | via tool `look` with zoom/width/quality | Y | - | - | CLI: writes `%TEMP%\rondbg\look.jpg` (or `look-zoom.png/.jpg`) and returns the path |
| `frame` | max_width 1280 (**ignored**), quality 80, look F | - | `look` (plain), `frame` | Y | - | - | Fresh picture as base64 JPEG in the reply; OLD PICTURE warning |
| `screenshot` | name, user F | Y | Y (plus a `frame` for the image) | Y | - | - | PNG + sidecar in the run's `shots\`; user=T (viewer) goes to `<Pictures>\rondbg` |
| `clean_shots` | run, keep [] | Y | - | Y | - | - | Delete a run's screenshots |
| `view` | open T | Y | Y | Y | - | - | Viewer URL; opens a Brave or default-browser tab if no SSE client is connected |
| `state` | - | Y | Y | - | - | **not refused**: every player whole (not `shared_view`) | Game time, pause, modal; per player: age, treasury, income, cities, army, techs; CtW summary |
| `panel` | - | Y | Y | Y | - | - | Interface mode, selection, command buttons with click points |
| `modal` | press, all F | Y | Y | Y | - | press refused unless online | Modal window's controls in text; press clicks one |
| `keys` | word, mode normal\|build\|script, max 40 | Y | Y | Y | - | - | Hotkey rows, nothing pressed |
| `units` | who, enemies F, max 40 | Y | Y | - | - | **not refused** (enemies shows unseen units) | Units by type, tiles, ids, hurt |
| `input_test` | - | Y | Y | Y | - | - | Only the virtual cursor and keys reach the game |
| `move` / `click` / `drag` / `wheel` / `type` | x,y / x,y,button,double,shift,ctrl / x1..y2,button,steps 12,shift,ctrl / x,y,delta / text | Y | Y | Y | - | refused unless online; refused in a visible run | Virtual input, then a 4-pass settle, then the UI-change report; online also waits two turns (≤2.5 s) |
| `key` | key \| command, ctrl, shift, alt, hold_ms 0, force F | Y | Y | Y | - | same | Also refuses a command row outside its menu, and any key but Esc while a modal holds input in a match (`force` overrides both) |
| `pause` / `resume` | - | Y | Y | - | - | refused (console) | Console `pause` / `go` |
| `step` | frames 15, timeout 60 | Y | Y | - | - | refused | Resume N frames, then pause again |
| `wait` | frame \| playing \| menu \| (pump), timeout 60 | Y | Y | Y | - | - | Wait for a game state |
| `inbox` | wait 0, peek F | Y | Y | Y | - | - | Take the user's viewer messages; `wait` blocks |
| `reply` | text, to "12,14" | Y | Y | Y | - | - | Agent text into the feed; marks messages answered |
| `say` | text, kind say | - | - | Y | - | - | Viewer `POST /api/say`; buttons post kinds end/restart/ctw/battle/pause/resume/speed/playmode |
| `army` | order move\|attack-to\|patrol\|explore, x, y, ids, who | Y | Y | - | implicit allow_sim (always "altered") | refused (eval) | Orders through `unit_*_order` script functions; starts the camera follow |
| `camera` | x, y, unit, who, follow army\|off\|ids, jump | Y | Y | - | - (view-only functions) | refused (eval) | Move the view for the watcher |
| `console` | line, allow_sim F, timeout 10 | Y | Y | - | `--allow-sim` outside `SAFE_CONSOLE` | refused | Developer-console line |
| `eval` | expr, allow_sim F, timeout 10 | Y | Y | - | `--allow-sim` unless every function is read-only (`READONLY_PREFIXES`) or view-only | refused | Script expression, checked against the Atlas function table |
| `log` | grep, tail 20, console F | Y | Y | - | - | - | OutputDebugString lines and console replies |
| `get` / `dump` | path, max 20 | Y | Y | - | - | - | Read a state path by rise.pdb names |
| `members` / `find_class` / `sym` | cls / rx / name, max | Y | Y | Y | - | - | rise.pdb and map lookups; no game needed |
| `atlas` | query, max 5 | Y | Y | Y | - | - | Engine Atlas search; may fetch the site |
| `trace` | fn, n 20, seconds 10, ret F, args T | Y | Y | - | - | - | Log calls of a function |
| `count` | fns [], seconds 5 | Y | Y | - | - | - | Count calls; **ends with `unhook('all')`**, which also removes other traces and watches |
| `watch` | path, kind write\|rw, len 1\|2\|4, seconds 10, n 20 | Y | Y | - | - | - | Hardware watchpoint |
| `hooks` / `unhook` | - / id all | Y | Y | - | - | - | List or remove hooks |
| `set` | path, value, allow_write | Y | Y | - | `--allow-write` | refused | Memory write, marks the run altered |
| `call` | fn, values [], allow_write | Y | Y | - | `--allow-write` | refused | Game function on the main thread, marks the run altered |
| `window` | front\|back\|min\|restore | Y | - | - | - | - | Place a `--visible` run's window |

The viewer also calls these daemon methods, which are not ops: `viewer_control(action)` (pause, resume, toggle, slower, faster; refused online, in mp or while busy), `viewer_button(which=end|restart|ctw|battle, nation, setup)` (runs in a background thread and sets `busy`), and `set_play_mode('wire'|'lmh')`. It calls `op_frame`, `op_screenshot(user=True)`, `op_ctw_nations` and `op_battle_options` directly, which skips `handle()`, the LMH check and message appending. The buttons go through `handle` with `_source:'viewer'`.

Lifecycle-locked (`@_lifecycle`, `self.life` RLock): `start, attach, stop, restart, ctw, battle, restore, shutdown`. `LOGGED` ops reach `actions.jsonl` and the feed through `after_op`. Input, screenshot, look, say and reply record themselves.

## 2. Client protocol and daemon lifecycle

**Transport.** TCP on `127.0.0.1`, ephemeral port, with no authentication:
- The port file `%TEMP%\rondbg\port` holds `{"port": N, "pid": P}`.
- Each request and each reply is one JSON line: `{"id":1,"op":"click","args":{...,"_source":"cli|mcp|viewer"}}\n`.
- A good reply is `{"id","ok":true,"data":{...,"lines":[...]},"messages":[...]}`. A failed one is `{"ok":false,"error":"...","trace"?}`. The trace (4 frames) comes only with unexpected exception types; `PathError/KeyError/RuntimeError/ValueError/MemoryError/TypeError` give `error` only.
- `data` also carries the structured results (`game`, `state`, `buttons`, `units`, `hits`, `jpeg_b64`...), so an app need not parse `lines`.
- `_Handler` loops over lines, so a persistent connection works; the CLI uses one connection per request.
- `ThreadingTCPServer` gives one thread per connection, so requests run concurrently and only lifecycle ops serialize.

**Timeouts.** The client sets them (`rondbg.to_request`; MCP `mcp_tools.timeout_for`):
- default 60 s;
- `start` deadline×8+180 (420);
- `restart` 640;
- `ctw` 400;
- `stop`/`shutdown`/`restore` 90;
- `members`/`find_class` 180;
- `trace`/`count` seconds+60;
- `watch` seconds+30 (MCP +60);
- `wait`/`unpause`/`console` their timeout+30;
- `inbox` wait+30;
- `step` frames/15+90;
- input 30 (`drag`/`type` 60).

On a timeout the client gives up ("the daemon may still be working"), but the daemon keeps going and later logs `ConnectionResetError` in `daemon.log` (seen there). **There is no cancel op.**

**How the MCP server reaches the daemon.** `mcp_server.py` speaks stdio JSON-RPC 2.0, one message per line (`initialize` echoes the client's protocolVersion, else `2025-06-18`; `ping`; `tools/list`; `tools/call`). It checks the arguments against `inputSchema` (`additionalProperties:false`; `one_of` for `key`), then calls `rondbg.request(op, args + {_source:'mcp'}, timeout)`. Images:
- `look` without arguments becomes op `frame` with `look:true`;
- `look` with zoom/width/quality becomes op `look`, and the server **reads the file path from the reply off disk**;
- `screenshot` runs `screenshot`, then `frame`.

**Viewer messages appended to replies** (`Daemon.handle`). When `_source` is in `AGENT_SOURCES=('cli','mcp')` and the op is not `shutdown`:
- `inbox.take()` marks every unread message read, and `talk.message_lines` formats them: `MESSAGE FROM THE USER #N (viewer, game time m:ss): ...`, `THE USER ENDED THE GAME`, `...RESTARTED THE MATCH`, `...STARTED A NEW BATTLE/CTW GAME`, `...PAUSED/RESUMED THE MATCH`, `...CHANGED THE GAME SPEED`; a playmode switch reads `FROM THE USER`.
- Unless the op is `reply`, `reminder_lines` adds `Please respond to message #N (reply --to N)` for typed messages that were read but not answered.
- These lines go in `rep['messages']`. The CLI prints them after the lines, never cut by `--max`. MCP appends them to the text and to the image caption.
- Whichever agent client calls first consumes them.
- The inbox keeps 500 messages, each at most 2000 characters.

**Lifecycle.**
- **On-demand start.** `ensure_daemon()` runs inside every `request()`: it tries to connect (2 s), else spawns `[sys.executable,'-P','-E',HERE/'daemon.py']` with `DETACHED_PROCESS|NEW_PROCESS_GROUP|CREATE_NO_WINDOW`, cwd HERE, stdout and stderr appended to `%TEMP%\rondbg\daemon.log`, and polls every 0.3 s for 60 s. So a dead daemon is respawned silently, losing its state.
- **Single instance.** The named mutex is `Local\rondbg-daemon`; a second daemon exits. If the port file is missing while a daemon lives, clients spawn one that exits at once and time out after 60 s.
- **Idle exit.** `IDLE_S=3600`, checked every 30 s. `last` is updated only by `handle()` (and when an `inbox` wait ends), so viewer streams, SSE and `/api/screenshot` do not count: a user who only watches loses the game after 1 h. The idle exit stops the game it started and restores the settings.
- **Shutdown.** It sets `exiting`, stops the game, and calls `server.shutdown()` after 0.3 s. The `serve()` finally block stops the game again if needed and deletes the port file if it names this pid. The CLI then waits up to 15 s for the pid to exit. `viewer.json` is never removed.

**Daemon state:**
- Game, symbols and types:
  - `game` (Frida session, pid, run folder, `Backup`, `info` saved as run.json, `events` deque of 50,000, `altered`);
  - `sym` (rise_z.map);
  - `_types` (rise.pdb, loaded in a background thread; `types()` waits at most 120 s).
- Session and modes:
  - `last_start` (restart; `{'ctw': nation}` after ctw);
  - `play_mode`, `online`, `busy`, `exiting`, `last`;
  - `hook_seq`, `traced`.
- Messages and feeds:
  - `inbox` (`talk.Inbox`);
  - `hub` (`actions.Hub`: SSE fan-out, a 200-event backlog);
  - `actions` (ActionLog writing to `actions.jsonl`).
- Capture and audio: the frame and audio readers per pid; `streams` and `audio_streams` counts (capture runs only while above 0 or during a look).
- Caches and threads: `_roster`, `_unit_type_names`, `_type_names`, `_keymap_cache`, `_option_names`, `_atlas`, and the camera follow thread (`_follow`, every 5 s).

## 3. Environment and location assumptions

**Module-level values** (`common.py`, computed at import, so the daemon must restart to change them):
- `GAME` comes from `RON_DIR`, else `%LOCALAPPDATA%\rondbg\config.json` `{"game":...}` (used only if it holds riseofnations.exe; **nothing writes it**), else the default Steam path, else the Steam libraries (HKCU `Software\Valve\Steam\SteamPath`, HKLM `SOFTWARE\WOW6432Node\Valve\Steam\InstallPath`, `libraryfolders.vdf`).
- Inside `GAME`:
  - `EXE`, which `start` refuses unless its SHA-256 is stock or stock+4gb;
  - `MAP=sbl\rise_z.map`, **loaded synchronously in `Daemon.__init__`, so the daemon dies at startup without it**;
  - `PDB=sbl\rise.pdb`, which **every `start` needs** (`Game.agent_cfg` reads offsets);
  - `sbl\d3dgl.map`.
- `USER_DIR=%APPDATA%\Microsoft Games\Rise of Nations`. `os.environ['APPDATA']` gives a KeyError if it is unset. `rise2.ini` **must exist**: `_start_after_backup` reads it unconditionally, so a game never launched cannot start.

**Repo-relative paths** (`HERE` = the folder holding the .py files):
- `agent.js` (read at `game.py` import), `capture/build/rondbg_cap.dll` (its path is handed to the game; without it there are no pictures or sound and `Sound Enabled=0`), `viewer/` (the standalone page: `index.html`, `view.js` and its modules, `view.css`, the demo) and `../../ui/js/viewer-core/` (`CORE_DIR`, the viewer core, read only outside app mode);
- `vendor/pdb_types.py`, else `project_root()/decomp/ron-ee-6674863f/scripts/pdb_types.py`;
- `vendor/atlas-index.json`.

**Parent walks from HERE:**
- `project_root()` looks for the first parent with `decomp/ron-ee-6674863f`. Run folders then go to `<root>/decomp/ron-ee-6674863f/runs/<date>-<nnn>`, else `%LOCALAPPDATA%\rondbg\runs`.
- `atlas_pages_dir()` looks for the first parent with `RoN-Engine-Atlas/deploy/re`.
- **An app folder inside `C:\Users\minus\Projects\RoN` would match both.**

**Environment variables:**
- `RON_DIR` (game folder);
- `RONDBG_RUNS` (run folders);
- `RONDBG_USER_SHOTS` (the user's screenshots; default `<Pictures>\rondbg` via `SHGetKnownFolderPath`);
- `RONDBG_ATLAS=online|bundled`;
- `APPDATA`, `LOCALAPPDATA`, `TEMP`/`TMP`.

**Files written** (`TMP=%TEMP%\rondbg`):
- daemon: `port`, `daemon.log`, `viewer.json`;
- settings backup: `restore.json` (+`.part`; backup marker with the run and the pid), `backup\{rise2,autostart,rise}.ini`;
- caches: `hash-cache.json`, `symbols-<size>-<mtime>.tsv` (16 MB), `pdbtypes-<size>-<mtime>.pickle` (22 MB), `atlas-index.json`. The cache key includes the mtime, so old copies pile up (two of each on this PC, never cleaned);
- pictures: `look.jpg`, `look-zoom.{jpg,png}`.

`%LOCALAPPDATA%\rondbg` holds `runs\`, `atlas-online.json` (24 h cache), and `cache\` (only package.py's Python zip). A run folder holds `run.json, events.jsonl, actions.jsonl, shots\, original-*.ini, game-logs\`.

**The game's settings folder.** `rise2.ini` gets `Fullscreen=0`, the window size, `Sound Enabled`, `SkipIntroMovies=1` and optionally `StartReveal`. `autostart.ini` gets `USEAUTOSTART` plus the overrides, and `rise.ini` gets `AllowLogs` with `--logs`. All are restored byte for byte. Nothing is written into `<game>`.

**Network and ports:**
- the engine on an ephemeral port;
- the viewer on `127.0.0.1:5185`, or the next free port up to 5194. Its guard requires Host `127.0.0.1:port`/`localhost:port`, a matching Origin when one is sent, and Sec-Fetch-Site `same-origin`/`none`. The user chose no token (2026-11-30);
- the Atlas fetch from `https://riseofnations-dev.neocities.org/` (sitemap plus `re/*.html`), User-Agent `rondbg/2.5.0`.

**Browser.** `winproc.open_in_browser` tries Brave in Program Files, Program Files (x86) and `%LOCALAPPDATA%` with `--new-tab`, else `os.startfile(url)`.

**Notifications.** There are none in the code. The rule to notify before `--visible`, `--loud` or `window front` lives only in AGENTS.md and the skill (Claude Code's PushNotification).

**Runtime:**
- Python 3.14 run with `-P -E`; flat imports through `sys.path.insert(0, HERE)`.
- Third-party: `frida` only (17.27.4); `pefile` only for `make_ronkeys.py` and tests. Windows `ctypes` throughout.
- The capture DLL is built with `python -m ziglang cc -target x86-windows-gnu` (`capture/build.ps1`).
- `package.py` already makes a portable bundle (embeddable Python with frida, `rondbg/`, `vendor/`, `.cmd` launchers, ronplay.md, ronkeys.md, licenses).

## 4. What must change for a packaged desktop app

**Process model:**
- Run `daemon.py` as a child of the app with its own embedded Python, as package.py lays it out. Avoid a PyInstaller one-file build: `HERE`-relative files are needed, the DLL path is handed to the game, and the respawn uses `sys.executable`.
- The app should own the child: pass the port through the child's stdout or an argument instead of discovering it through `%TEMP%\rondbg\port`. Add the child to a job object with kill-on-close as a backstop, but on close send `shutdown` first: a hard kill skips `finalize`, and the settings stay written until the next start's `Backup.recover`.
- Pass the full user environment (APPDATA, LOCALAPPDATA, TEMP) to the child.
- Turn off `IDLE_S`, or make it follow the app's lifetime.
- Remove the client auto-spawn (`ensure_daemon`) from the agent tool path, or point it at the app.

**Coexistence with a developer's rondbg** (same mutex `Local\rondbg-daemon`, same `%TEMP%\rondbg` port, marker and backups, viewer ports 5185+, the same settings files). Either rename all of these per app (and still refuse to start while another engine owns the settings marker), or deliberately share one engine. Two engines must never write `USER_DIR` at once.

**Repo assumptions:**
- Set `RONDBG_RUNS` (and `RONDBG_ATLAS`), or disable the parent walks, so a build inside the RoN tree does not write into `decomp/.../runs` or read the private Atlas checkout.
- Ship `vendor/pdb_types.py` and `vendor/atlas-index.json`.
- The first-run setup should:
  - write `config.json` `{"game":...}`, before the engine starts, since `GAME` is fixed at import;
  - check `sbl\rise_z.map`, `rise.pdb` and `d3dgl.map`, the exe variant, and that `rise2.ini` exists (the game has been launched once);
  - pre-warm the symbol and PDB caches with progress shown (start fails with "rise.pdb is still loading" past 120 s);
  - with RON Revived, find `[qol] play_button=1` in `<game>\plugins\RON Revived\ron_camera.ini`, which stops every autostart, and ask before setting it to 0 (a write into `<game>`);
  - note that CtW needs a profile that has played before.

**Browser and viewer:**
- Have WebView2 load `http://127.0.0.1:<viewer port>/` from `viewer.json` or the child's output: the guard accepts that.
- A WebView2 virtual-host origin (`https://app.local`) would be refused by the Origin check unless the guard learns it.
- `view` must stop launching Brave. In the app it should focus the viewer pane or return the URL; its tab count is the SSE subscribers (`hub.clients()`), and with none it waits up to 8 s.
- One WebView holds `/events`, `/stream.mjpg` and `/audio.pcm`, three of Chromium's six connections per host; a second viewer (a browser tab) is still possible.

**The user's own Claude Code:**
- **Engine access.** `mcp_server.py` is a stdio server for an external client, and `INSTRUCTIONS` is written for one. An in-app Agent SDK can either spawn the same stdio server or wrap the TCP ops as in-process SDK tools. The second is simpler: reuse `mcp_tools.TOOLS` (schemas, timeouts) and `mcp_server.call_tool` logic.
- **Request source.** Every agent request must carry `_source:'mcp'`, or a new `'app'` added to `AGENT_SOURCES`, or it gets no messages appended and is logged as `cli`.
- **Never `'viewer'`.** That bypasses Play-by-LMH and is reserved for the user's own buttons.
- **Images.** CLI `look` hands back a file for Claude Code's Read tool. In the app, return image content (`frame`, or `look` with `width`). `frame` **ignores `max_width`**: the plain `look` tool returns full 1920×1080. MCP `look` with zoom reads `%TEMP%\rondbg\look-zoom.*` from disk, which works locally but is better returned inline.
- **Workflow rules move into the app.** AGENTS.md and the skill tell the agent to: open the viewer on every start; arm `inbox --wait 3600` as a background Bash task the harness wakes it from; answer with `reply --to N`; hand long matches to the `ron-player` subagent; send PushNotification before visible or loud runs; append lines to `ronplay.md`. In the app:
  - **Direct delivery replaces `inbox --wait`.** The chat box posts `say` (for numbering, the feed and `actions.jsonl`). When the agent is idle, the app starts a turn with the message and marks it read (`inbox`). When the agent is mid-turn, the existing append-to-every-tool-result path delivers it. Drop the blocking `inbox wait` from the agent's tools (it holds a daemon thread and the agent turn).
  - **Replies and buttons.** The agent's chat text is the reply: the app calls `reply(to=ids)` or marks messages answered when the turn that got #N ends, so the reminders stop. The viewer buttons (end, restart, ctw, battle, pause, speed, playmode) already arrive as inbox kinds.
  - **One agent client per engine.** A second client (the user's Claude Code with the rondbg MCP, or a subagent) consumes the messages.
  - **Notifications become in-app confirmations.** The SDK's `can_use_tool` or permission mode should confirm `set`/`call`, `allow_sim`, `--visible`/`--loud` and `window front`.
  - **`ronplay.md` must be in a user-writable folder** (e.g. `%LOCALAPPDATA%`), not the install folder.
- **Long ops block a turn:**
  - start ≤420 s, restart ≤640 s, ctw ≤400 s, plus trace, count, watch and wait;
  - lifecycle ops queue behind one another (End game waits for a running `start`);
  - with no cancel, the app should show progress from the SSE status and the feed, and the SDK tool timeouts must be at least the table above.

**Other things to note:**
- `state` and `units --enemies` are not limited in multiplayer; only LMH (the online default) and a prompt rule keep the agent from seeing hidden information.
- `count` removes every hook.
- The engine port has no authentication: any local process can send `set`/`call`. A token is worth considering; the "no token" decision was about browser tabs.
- Antivirus: Frida injects (it probably extracts helper binaries at runtime; check), the exe is unsigned (SmartScreen), and the DLL is injected into the game.
