# RoN-RV-Debugger Desktop App Implementation Plan

> Archived 2026-12-09: built as v0.1.0, the desktop app (2026-12-01). Its checkboxes were never ticked, so they do not show what was done.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `RoN-RV-Debugger.exe`: rondbg's engine plus a native window with the person's own Claude Code in a terminal pane, all in one exe someone can be handed.

**Architecture:**
- A .NET 10 host owns one Win32 + WebView2 window and a loopback Kestrel server. The server holds the UI files, the host API, the terminal WebSocket, and a streaming proxy to the engine.
- The engine is rondbg, copied into `engine/` and converted to an app mode. It runs as a child process on an embedded Python with Frida.
- Claude Code runs in a ConPTY with the workspace as its folder. It reaches the engine over the MCP stdio server `rvdbg`.

**Tech Stack:** C# / .NET 10 (`Microsoft.NET.Sdk.Web`, `Microsoft.Web.WebView2`), xUnit; Python 3.14 + Frida 17.27.4 + unittest; zig cc (capture DLL); plain HTML/CSS/ES modules + vendored xterm.js; headless Edge over CDP for UI checks.

**Spec:** `docs/design.md`. Research it cites: `docs/research/*.md`.

## Global Constraints

- **Names and version.**
  - Product: `RoN-RV-Debugger`; exe: `RoN-RV-Debugger.exe`; version `0.1.0`, set only in `src/RoNRVDebugger/RoNRVDebugger.csproj` `<Version>`. The engine reads it from the env var `RVDBG_VERSION` (set by the host), falling back to `engine/version.txt`, which `build.ps1` writes.
  - User-facing engine name `rvdbg`: CLI wrapper `rvdbg.cmd`, MCP server `rvdbg`, User-Agent `rvdbg/<version>`, mutex `Local\rvdbg-daemon`.
- **The game.** Never write into the game folder. The settings in `%APPDATA%\Microsoft Games\Rise of Nations\` are backed up and restored byte for byte. The exe is accepted only when stock or stock+4gb (SHA-256).
- **Folders.**
  - Home `%LOCALAPPDATA%\RoN-RV-Debugger`; engine state `<home>\state` (`RVDBG_STATE`).
  - Workspace default `<Documents>\RoN-RV-Debugger`; screenshots `<Pictures>\RoN-RV-Debugger`.
- **The engine copy.** It comes from `C:\Users\minus\Projects\RoN\devtools\rondbg` at root commit `3308b26`. That folder is never modified.
- **Claude Code launch.** Default flags `--setting-sources project,local --strict-mcp-config --mcp-config <home>\claude\mcp.json --settings <home>\claude\session-settings.json --name "RoN-RV-Debugger"`, with env `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` and `ENABLE_CLAUDEAI_MCP_SERVERS=false`. "Use my own Claude Code setup too" drops `--setting-sources`, `--strict-mcp-config` and both env vars.
- **Policy.** The program never stores or asks for an API key or a Claude login. Claude Code's own interface is never hidden while a session runs.
- **Text files.** All are CRLF (`.gitattributes` `* text=auto eol=crlf`). Run the crlf-convert skill on every batch.
- **Licence.** MPL 2.0 (`LICENSE`). Third-party notices go in `NOTICE.md` and `notices/`.
- **Runtime targets.** Windows 10 1809+ / 11 x64; WebView2 Evergreen runtime; .NET SDK 10.0.404 (installed) for building only.
- **Python.** Run with `-P -E` (never `-I` in the engine: `-I` hides the developer's user-site Frida in dev mode).

## Review Focus

1. **The program is killed or crashes while a game runs.** The next start of the program, not of a game, must restore the person's three INI files: the engine runs `restore` at daemon start when `<state>\restore.json` names a dead pid. Test: `engine/tests/test_appmode.py::test_daemon_start_restores_dead_marker` (Task 3).
2. **Paths with spaces and non-ASCII.** For example `D:\Spiele\Rise of Nations`, a user named `Zoë`, a OneDrive-redirected Documents folder. They must survive in `rvdbg.cmd`, `.mcp.json`, `session-settings.json` and the ConPTY command line. Tests: `WorkspaceWriterTests.Renders_paths_with_spaces_and_unicode` (Task 9) and `ClaudeLaunchTests.Quotes_paths_with_spaces_and_unicode` (Task 8).
3. **A second copy is opened while the first runs.** No second engine starts; the first window comes forward. Test: `SingleInstanceTests.Second_acquire_fails_while_first_holds` (Task 6).
4. **Claude Code is installed only as an npm `.cmd` shim, or not at all.** Detection finds the shim, the launch goes through `cmd.exe /d /s /c`, and "not found" offers Install. Tests: `ClaudeCodeTests.Detects_npm_cmd_shim` and `ClaudeLaunchTests.Cmd_shim_runs_through_cmd_exe` (Task 8).
5. **The engine dies mid-session** (Frida crash or game crash). The host notices within 2 s, emits `{"type":"engine","state":"failed"}`, the UI shows a banner with Restart engine, and agent tools answer "RoN-RV-Debugger's engine is not running". Tests: `EngineProcessTests.Reports_failed_when_child_exits` (Task 7); `test_client_without_port_file_says_not_running` (Task 3).

---

## File Structure

```
RoN-RV-Debugger/
  build.ps1                         one command: capture DLL, payload, publish, tests (-Test)
  tools/payload.py                  assembles build\payload\ and build\payload.zip (Python embeddable, Frida, engine, ui, agent, notices)
  NOTICE.md, notices/               third-party licences shipped in the payload
  README.md                         for the people who get the exe
  docs/design.md, docs/plans/, docs/research/, docs/developers.md
  engine/                           the copied rondbg engine (module names unchanged)
    UPSTREAM.md                     base commit 3308b26 and the port procedure
    appmode.py                      NEW: app-mode switches and paths (the one place app mode lives)
    gamefind.py                     NEW: find and check a game folder (no import-time state)
    setup_check.py                  NEW: setup-check / warm CLI (C5)
    common.py, daemon.py, rondbg.py, mcp_server.py, mcp_tools.py, viewer.py, talk.py, play.py, game.py, agent.js, ...
    capture/  vendor/  tests/
  src/RoNRVDebugger/
    RoNRVDebugger.csproj            WinExe, net10.0-windows, AssemblyName RoN-RV-Debugger, payload resource
    Program.cs                      args, single instance, startup order
    App/HostLog.cs, App/AppSettings.cs, App/SingleInstance.cs, App/Runtime.cs (dev folders or unpacked payload)
    Window/DesktopWindow.cs         from SC4-DevTools: Win32 + WebView2
    Server/HostServer.cs            Kestrel, guard, static UI, /host/info|settings|prefs|events|open
    Server/HostEvents.cs            the host's SSE fan-out
    Engine/EngineProcess.cs, Engine/EngineClient.cs, Engine/EngineProxy.cs, Engine/JobObject.cs
    Agent/ConPty.cs, Agent/TerminalSession.cs, Agent/TerminalHub.cs, Agent/ClaudeCode.cs, Agent/ClaudeLaunch.cs, Agent/AgentEndpoints.cs
    Setup/SetupService.cs, Setup/WorkspaceWriter.cs, Setup/SetupEndpoints.cs
  tests/RoNRVDebugger.Tests/        xUnit tests for the host
  tests/ui/fake_backend.py          serves the C7 host API + engine routes with canned data (UI work without a game)
  tests/ui/ui-check.mjs             headless Edge over CDP: screenshots of every screen
  ui/
    index.html, styles.css
    js/app.js, js/api.js, js/picture.js, js/sound.js, js/players.js, js/feed.js, js/talk.js,
    js/dialogs.js (New battle, CtW, confirms), js/agent.js (terminal pane), js/setup.js, js/settings.js
    vendor/xterm/ (xterm.js, xterm.css, addon-fit.js, LICENSE)
  agent/                            the workspace template (C9)
    manifest.json, CLAUDE.md, ronplay.md, ronkeys.md, revived.md, reports/README.md
    .claude/settings.json, .claude/skills/rvdbg-{play,online,debug,report}/SKILL.md, .claude/agents/{ron-player,ron-eyes}.md
    templates/rvdbg.cmd.tmpl, templates/mcp.json.tmpl, templates/session-settings.json.tmpl, templates/kickstart.txt, templates/resume.txt
```

## Shared Contracts

Tasks name these in their Interfaces blocks. A change to one means updating every task that consumes it.

**C1 Folders.**
- `<home>` is `%LOCALAPPDATA%\RoN-RV-Debugger`; `--home <dir>` overrides it, and tests always do.
- Contents of `<home>`:
  - `settings.json` (C6)
  - `logs\<yyyy-mm-dd>-<nnn>-host.log`
  - `runtime\<build>\{python,engine,ui,agent,notices}` with a `.complete` file
  - `webview\`
  - `claude\{mcp.json,session-settings.json,kickstart.txt}`
  - `state\`
- `<state>` holds `port.json`, `daemon.log`, `restore.json`, `backup\`, `cache\`, `runs\`, `tmp\`, `look.jpg` and `look-zoom.*`.

**C2 Engine environment (app mode).** Daemon command: `<python> -P -E <engine>\daemon.py`, working folder `<engine>`.

| Variable | Value |
|---|---|
| `RVDBG_APP` | `1` (app mode) |
| `RVDBG_STATE` | `<state>`. Required in app mode; outside it, the default is `%LOCALAPPDATA%\RoN-RV-Debugger\state` |
| `RON_DIR` | the game folder |
| `RVDBG_HTTP_PORT` | viewer HTTP port; `0` picks a free one |
| `RVDBG_HTTP_SECRET` | 32 hex chars. In app mode, every HTTP request must carry the header `X-Rvdbg-Secret` |
| `RVDBG_AUTO_PLAY` | `1` (default) or `0` |
| `RVDBG_ATLAS` | `online` (default) or `bundled` |
| `RVDBG_USER_SHOTS` | default `<Pictures>\RoN-RV-Debugger` |
| `RVDBG_VERSION` | the host's version |
| `TEMP`, `TMP` | `<state>\tmp` |

**C3 Port file and TCP.**
- `<state>\port.json` is `{"port": int, "http_port": int, "pid": int, "version": "0.1.0", "token": "<32 hex>"}`. It is written once both servers listen and deleted at exit when it names this pid.
- A request is one JSON line, `{"id": n, "op": "...", "args": {...}, "token": "..."}`.
- In app mode, a missing or wrong token gets `{"id": n, "ok": false, "error": "bad token"}`.
- Clients (`rondbg.py` request(), `mcp_server.py`) read the port and token from `<state>\port.json`.
- In app mode they never start a daemon. With no port file, or no answer, they return exactly: `RoN-RV-Debugger's engine is not running. Open RoN-RV-Debugger (or press Restart engine), then try again.`

**C4 Engine additions.**
- Op `agent_event`: args `{"kind": str, "message": str}`, `_source` `"hook"`, not an agent source. It pushes the hub event `{"type": "agent", "kind": kind, "message": message, "t": <epoch s>}` and returns `{"ok": true}`.
  - CLI: `rvdbg agent-event --kind K --message M`, or `--stdin`, which reads a Claude Code hook JSON from stdin and uses `notification_type`/`hook_event_name` as kind and `message` as message.
- SSE `/events`: after the backlog replay on connect, send `{"type": "talk-state", "messages": [{"n": int, "kind": str, "state": "unread|read|answered|no-answer-needed"}]}`.
- The talk fixes:
  - `say` keeps newlines (CRLF → LF, at most 2000 characters).
  - Messages of kinds other than a typed message get `no-answer-needed` and never "Read, no answer yet".
- `view` in app mode returns `The RoN-RV-Debugger window shows the game (N viewer connection(s)).` and never opens a browser.

**C5 setup_check.py.**
- `python -P -E <engine>\setup_check.py [--game DIR] [--json] [--warm]`, working folder anywhere. Exit 0 = ok, 1 = problems found, 2 = bad arguments.
- `--json` prints one object:
  ```json
  {"ok": true, "game_dir": "C:\\...", "found_by": "argument|RON_DIR|steam-default|steam-library|none",
   "exe": {"present": true, "variant": "stock|stock+4gb|unsupported", "sha256": "..."},
   "sbl": {"rise_z.map": true, "rise.pdb": true, "d3dgl.map": true},
   "user_dir": "C:\\Users\\...\\AppData\\Roaming\\Microsoft Games\\Rise of Nations", "rise2_ini": true,
   "revived": {"version": "2026.11.30", "folder": "RON Revived", "play_button": 1} ,
   "loader": {"version": "1.1.0"},
   "problems": [{"code": "no-sbl-map", "text": "..."}]}
  ```
  - `revived` and `loader` are `null` when absent.
  - Problem codes: `no-game`, `no-exe`, `exe-unsupported`, `no-sbl-map`, `no-sbl-pdb`, `no-d3dgl-map`, `no-rise2-ini`.
- `--warm` (with `RVDBG_STATE` set) builds the symbol and PDB caches in `<state>\cache`. It prints one JSON line per step: `{"step": "symbols"|"types", "state": "start"|"done"|"failed", "ms": int, "error"?: str}`, then `{"done": true}`.

**C6 Host settings** `<home>\settings.json`:
```json
{"schema": 1, "gameDir": null, "workspaceDir": null, "claudePath": null, "setupDone": false,
 "startAgentWithGame": true, "agentModel": "default", "useOwnClaudeSetup": false, "autoPlay": true,
 "window": null, "prefs": {}}
```
- `agentModel` is one of `default`, `sonnet`, `opus`, `haiku`.
- `window` is `{"x","y","w","h","maximized"}` or null.
- `prefs` is the UI's own object, at most 64 KB. It takes the place of the old viewer's localStorage keys.

**C7 Host HTTP.**
- Kestrel listens on `127.0.0.1:<port>`. The default port is `5280`; if busy it tries the next free port up to `5299`, and `--port` sets it.
- The guard, on every request:
  - The Host header must be `127.0.0.1:<port>` or `localhost:<port>`.
  - Every request except `GET /` and `GET /index.html` needs the cookie `rvdbg_host=<per-start token>`. Serving the index sets that cookie (HttpOnly, SameSite=Strict, Path=/).
  - POST and PUT need Origin absent or equal to the page's origin.
  - A failure gets 403 with JSON `{"error": "..."}`.
- Routes:

| Route | Body → reply |
|---|---|
| `GET /host/info` | → `{"version","build","mode":"window|browser","engine":{"state":"stopped|starting|running|failed","error":null},"setupDone":bool,"agent":<C8 state>}` |
| `GET/PUT /host/settings` | C6 without `window`, `prefs` |
| `GET/PUT /host/prefs` | the `prefs` object |
| `GET /host/events` | SSE `data: {"type":"engine"|"setup"|"agent"|"notice", ...}` |
| `GET /host/setup` | → `{"game":<C5>|null,"warm":{"state":"idle|running|done|failed","step":null},"claude":{"path","version","foundBy"}|null,"workspace":{"dir","state":"missing|ok|outdated"},"done":bool}` |
| `POST /host/setup/game` | `{"dir":str|null}` → C5 |
| `POST /host/setup/warm` | → 202; progress as `setup` events |
| `POST /host/setup/claude` | `{"action":"detect"|"install"}` → claude info, or 202 (the installer runs in the terminal) |
| `POST /host/setup/workspace` | `{"dir":str|null}` → workspace info |
| `POST /host/setup/finish` | → `{"ok":true}`, then the engine starts |
| `POST /host/engine/restart` | → 202 |
| `GET /host/agent`, `POST /host/agent/start {"resume":bool}`, `POST /host/agent/stop` | → C8 state |
| `WS /host/term` | C8 |
| `POST /host/open` | `{"what":"workspace|reports|logs|shots|notices"}` → 204 (Explorer opens) |
| proxied with `X-Rvdbg-Secret` | `/api/*`, `/stream.mjpg`, `/audio.pcm`, `/events` → the engine's `http_port` |

**C8 Agent session and terminal.**
- State: `{"state":"none|starting|running|exited","pid":int|null,"startedAt":str|null,"exitCode":int|null,"kind":"agent|installer"|null,"mode":"isolated|own","claude":{"path","version"}|null}`.
- At most one terminal session at a time: the agent, or the Claude Code installer. The scrollback ring holds 256 KiB.
- The WebSocket:
  - The server sends `{"type":"hello","state":<C8>}`, then the scrollback as `{"type":"output","data":"<text>"}`, then live output frames, and `{"type":"exit","code":n}` when the session ends.
  - The client sends `{"type":"input","data":"..."}` and `{"type":"resize","cols":n,"rows":n}`.

**C9 Workspace template.**
- `agent/manifest.json` is `{"version":"0.1.0","owned":[...],"seeded":[...],"rendered":{"rvdbg.cmd":"templates/rvdbg.cmd.tmpl",".mcp.json":"templates/mcp.json.tmpl"}}`.
  - Owned: `CLAUDE.md`, `ronkeys.md`, `revived.md`, `.claude/settings.json`, every `.claude/skills/**` and `.claude/agents/**` file, `rvdbg.cmd`, `.mcp.json`.
  - Seeded: `ronplay.md`, `reports/README.md`.
- Placeholders are `{{PYTHON}} {{ENGINE}} {{STATE}} {{WORKSPACE}} {{VERSION}}`. They are JSON-escaped in `.json` files and placed inside double quotes in `.cmd` files.
- `<workspace>\.rvdbg\written.json` is `{"version":"0.1.0","files":{"<path>":"<sha256 of what we wrote>"}}`.
- Update rules:
  - An owned file is overwritten when it is missing or its hash equals the recorded one. Otherwise ours goes to `<path>.new` and the person's file is kept.
  - A seeded file is written only when missing.
- Session files are rendered into `<home>\claude\`:
  - `mcp.json`: same content as `.mcp.json`.
  - `session-settings.json`: from `templates/session-settings.json.tmpl`.
  - `kickstart.txt`: from `templates/kickstart.txt`, or `templates/resume.txt` for resume.

**C10 Claude launch.** `ClaudeLaunch.Build(LaunchOptions o)` returns `LaunchSpec(string FileName, IReadOnlyList<string> Args, IReadOnlyDictionary<string,string> Env, string WorkingDirectory)` plus `string CommandLine` (quoted per `CommandLineToArgvW`). The Args, in order:
- `--setting-sources project,local --strict-mcp-config` (unless OwnSetup);
- `--mcp-config <home>\claude\mcp.json --settings <home>\claude\session-settings.json --name RoN-RV-Debugger`;
- `--model <m>` when not default;
- `--continue` when Resume;
- the prompt text read from `kickstart.txt`.

Env adds `RVDBG_STATE`, plus `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` and `ENABLE_CLAUDEAI_MCP_SERVERS=false` unless OwnSetup. A path ending in `.cmd` or `.bat` becomes `FileName = %ComSpec%` (or `cmd.exe`) with `Args = ["/d", "/s", "/c", <whole quoted command>]`.

## Lanes and order

- **Four lanes in parallel.** Each lane has its own branch and worktree off `claude/rv-debugger`, and the lanes never share a folder. Inside a lane the tasks run one after another.
  - Engine (`engine/`): Tasks 1, 2, 3, 4, 5.
  - Host (`src/`, `tests/RoNRVDebugger.Tests/`): Tasks 6, 7, 8, 9. Task 6 leaves the stubs `MapEngineProxy`, `MapAgentEndpoints` and `MapSetupEndpoints`; Tasks 7, 8 and 9 replace them.
  - Agent pack (`agent/`, `tests/agent/`): Task 10.
  - UI (`ui/`, `tests/ui/`): Task 11, against `tests/ui/fake_backend.py`.
- **Then:**
  1. The lanes merge into `claude/rv-debugger`.
  2. Task 12 (build and package).
  3. Task 13 (live checks, main session only: it runs the game).
  4. Task 14 (docs, review, merge).

---

### Task 1: Copy the engine and pin its origin

**Files:**
- Create: `engine/**` copied from `C:\Users\minus\Projects\RoN\devtools\rondbg\` (tracked files only, from `git -C C:\Users\minus\Projects\RoN show 3308b26:devtools/rondbg/...`, or a copy checked against `git ls-files`). Leave out `dist/`, `package/`, `package.py`, `viewer/index.html`, `viewer/view.js`, `viewer/view.css`, `viewer/demo.html`.
- Create: `engine/UPSTREAM.md`

**Interfaces:**
- Produces: `engine/` at the rondbg layout. Every later engine task edits these files.

- [ ] **Step 1:** Copy the files. Record the list (`git ls-files devtools/rondbg` at `3308b26`) and the copied count in `UPSTREAM.md`.
- [ ] **Step 2:** Remove what serves the old static viewer page: viewer.py's `/`, `/view.js`, `/view.css` and `/demo` routes now answer 404 `{"error":"the RoN-RV-Debugger window serves the page"}`. Delete the tests that check those files.
- [ ] **Step 3:** Run `cd engine; python -P -E -m unittest discover -s tests`. Expected: all pass (≈195, fewer the deleted static-page tests). Note the count in `UPSTREAM.md`.
- [ ] **Step 4:** In `UPSTREAM.md`, write the port procedure:
  1. `git -C <RoN> log --oneline 3308b26..main -- devtools/rondbg`;
  2. apply each commit's diff with paths mapped `devtools/rondbg/` → `engine/`;
  3. keep the app-mode lines (`appmode.py` and the marked call sites);
  4. run the tests;
  5. update "synced to".
- [ ] **Step 5:** Run crlf-convert, then commit: `engine: copy of rondbg at RoN 3308b26 (2.5.0 + numbered messages)`.

### Task 2: App mode, folders and names

**Files:**
- Create: `engine/appmode.py`, `engine/tests/test_appmode.py`
- Modify: `engine/common.py` (TMP, project_root, atlas_pages_dir, VERSION), `engine/paths.py` if it holds folders, `engine/daemon.py` (mutex, port file), `engine/atlas.py` (no local checkout), `engine/rondbg.py` (usage strings), `engine/mcp_server.py` (server name, INSTRUCTIONS), `engine/winproc.py` (screenshot folder), every user-facing `rondbg` string.

**Interfaces:**
- Consumes: C1, C2.
- Produces:
  - `appmode.APP: bool`, `appmode.STATE: pathlib.Path` (created on import), `appmode.state_path(*parts) -> Path`.
  - `appmode.VERSION: str`, `appmode.MUTEX = "Local\\rvdbg-daemon"`, `appmode.PORT_FILE = STATE / "port.json"`, `appmode.USER_SHOTS: Path`.

- [ ] **Step 1: Write the failing tests** in `test_appmode.py`. Each sets the env and reloads `appmode` and `common` with `importlib.reload`:
  - `test_state_from_env`: `RVDBG_STATE=<tmp>` makes `appmode.STATE == Path(tmp)`, and `common.TMP` lies under it.
  - `test_no_project_walk`: put the engine inside a temp folder tree that contains `decomp/ron-ee-6674863f` and `RoN-Engine-Atlas/deploy/re`.
    - A new run folder is created under `STATE/'runs'`.
    - `common.project_root()` and `common.atlas_pages_dir()` return `None`, so the Atlas uses the online site or the bundled index.
    - Removing both walks entirely is also fine; then the test asserts on the run folder and on what the Atlas search reads.
  - `test_version_from_env`: `RVDBG_VERSION=9.9.9` makes `appmode.VERSION == '9.9.9'`; without it, the content of `version.txt`; without that, `'0.0.0-dev'`.
  - `test_user_facing_names`: `mcp_server` server name `== 'rvdbg'`; the CLI usage text contains `rvdbg` and not `rondbg`; `atlas` User-Agent starts with `rvdbg/`.
  - `test_shots_default`: without `RVDBG_USER_SHOTS`, `USER_SHOTS` ends with `RoN-RV-Debugger`.
- [ ] **Step 2: Run and see them fail.** `python -P -E -m unittest tests.test_appmode -v`. Expected: ImportError / AssertionError.
- [ ] **Step 3: Implement `appmode.py`, and route common/daemon/atlas/mcp_server/winproc through it.**
  - Mark each call site that differs from upstream with the comment `# app mode`, so ports stay easy.
  - Mutex `Local\rvdbg-daemon`; port file `appmode.PORT_FILE` in C3 format (without the token yet).
- [ ] **Step 4: Frida's temporary folder.** At daemon start, set `os.environ['TEMP'] = os.environ['TMP'] = str(STATE/'tmp')` unless the host already did. Delete subfolders of `STATE/'tmp'` older than 1 hour; skip and log the ones in use (PermissionError). Test: `test_tmp_cleanup_skips_locked`, which holds a file open in one folder and checks that only the other folder goes.
- [ ] **Step 5: Run all engine tests.** Expected: all pass.
- [ ] **Step 6:** Run crlf-convert, then commit `engine: app mode folders and rvdbg names`.

### Task 3: Lifetime, auth, clients and the talk fixes

**Files:**
- Modify: `engine/daemon.py`, `engine/viewer.py`, `engine/rondbg.py`, `engine/mcp_server.py`, `engine/talk.py`, `engine/actions.py`, `engine/play.py` (view)
- Test: `engine/tests/test_appmode.py` (add), `engine/tests/test_talk.py` (add), `engine/tests/test_viewer.py` (add)

**Interfaces:**
- Consumes: Task 2's `appmode`.
- Produces: C3 (token, client errors), C4 (`agent_event`, `talk-state`, the talk fixes, `view`), and the dead-marker restore at daemon start.

- [ ] **Step 1: Write the failing tests:**
  - `test_tcp_requires_token_in_app_mode`: a daemon with a fake game answers `{"ok":false,"error":"bad token"}` without the token and `ok:true` with it.
  - `test_http_requires_secret_in_app_mode`: `/events` without `X-Rvdbg-Secret` gives 403; with it gives 200, and the Origin and Sec-Fetch-Site checks are skipped when the secret matches.
  - `test_no_idle_exit_in_app_mode`: after `IDLE_S` the daemon still runs; check the predicate `Daemon.should_idle_exit(now)`, not a real hour.
  - `test_client_never_spawns_in_app_mode`: `rondbg.request('status', {})` with no port file returns the exact C3 not-running sentence and starts no process (patch `subprocess.Popen`, assert not called).
  - `test_client_without_port_file_says_not_running`: the MCP `tools/call` for `status` returns text equal to the C3 sentence with `isError: true`.
  - `test_daemon_start_restores_dead_marker`: a `restore.json` naming a dead pid, with backup files, gets restored at `Daemon.__init__` in app mode. The INI bytes equal the backup, and the marker is gone.
  - `test_agent_event_pushes_hub_event`: op `agent_event` with `_source:'hook'` returns ok, the hub gets `type == 'agent'`, and the unread Talk messages stay unread.
  - `test_say_keeps_newlines`: `say` of `"a\r\nb"` is stored as `"a\nb"`.
  - `test_button_messages_need_no_answer`: add an "ended" button message through the same `talk.Inbox` call that viewer.py's `/api/end` uses, then take the unread messages. Its state is `no-answer-needed`, and the reminder lines are empty.
  - `test_sse_talk_state_after_replay`: a new `/events` connection receives `talk-state` after the backlog. A message answered by `reply --to` shows `answered`.
  - `test_view_in_app_mode`: `view` returns the C4 sentence, and `winproc.open_in_browser` is not called.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The token is made at daemon start (`secrets.token_hex(16)`). Write `port.json` with `port`, `http_port`, `pid`, `version` and `token`.
  - `rondbg.request()` reads the port file. In app mode it never calls `ensure_daemon()`.
  - The HTTP port comes from `RVDBG_HTTP_PORT`, and `0` picks a free one. The secret check happens in viewer's guard.
  - `Daemon.__init__` in app mode calls the existing `Backup.recover` path when the marker's pid is dead.
- [ ] **Step 4: Run all engine tests.** Expected: all pass.
- [ ] **Step 5:** Run crlf-convert, then commit `engine: token, secret, no idle exit, not-running replies, agent_event, talk fixes`.

### Task 4: Coexistence and RON Revived's PLAY

**Files:**
- Modify: `engine/game.py` (start guard, agent cfg), `engine/agent.js` (headless hooks), `engine/settings.py` if the guard lives there
- Test: `engine/tests/test_appmode.py` (add)

**Interfaces:**
- Consumes: `appmode` (Task 2) and the env `RVDBG_AUTO_PLAY` (C2).
- Produces:
  - The start refusals, with exact texts:
    - `Another rondbg engine owns the game's settings (its marker names a running game). Stop it first.`
    - `Rise of Nations is already running (pid N) and this program did not start it. Close it first, or use Attach.`
  - The agent cfg key `autoPlay: bool`.
  - The event line `play: pressed PLAY (RON Revived)` in `log` and the action feed.

- [ ] **Step 1: Write the failing tests:**
  - `test_refuses_when_rondbg_marker_live`: a `%TEMP%\rondbg\restore.json` (patched TEMP) with the pid of a live process (`os.getpid()`) makes `start` refuse with the first text.
  - `test_ignores_rondbg_marker_dead`: a dead pid lets the start proceed past the guard. Use a fake game that stops right after.
  - `test_refuses_foreign_game_process`: a patched process lister returns a `riseofnations.exe` pid that is not ours, and the start refuses with the second text.
  - `test_auto_play_cfg`: `RVDBG_AUTO_PLAY=0` puts `autoPlay: false` in the agent cfg; unset gives true.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement the guard in `start`/`restart`/`ctw`/`battle`.** It runs before `Backup`. `attach` skips the foreign-process check.
- [ ] **Step 4: Implement PLAY in `agent.js` `headlessInputHooks`.**
  - Replace `GetForegroundWindow` with a function returning `hl.hwnd` when it is set; otherwise call the original.
  - In the `GetAsyncKeyState` replacement, when `cfg.autoPlay`, a call for `0x20` (VK_SPACE) whose return address lies in the module `RON Revived.dll` means the PLAY wait. Process.findModuleByAddress(this.returnAddress).name is compared case-insensitively.
  - On the first such call in a wait: set `vi.keys[0x0D] |= 0x80` until a following `0x0D` query from that module has returned "down". Then clear it, so the loop sees the press and then the release.
  - Send one `play` event per wait; the Python side logs it as above.
  - Re-arm when `Game::loop` starts running, so every later match start is covered.
- [ ] **Step 5: Run the engine tests.** Expected: all pass. The JS path is checked live in Task 13 (the live install has `play_button=1`).
- [ ] **Step 6:** Run crlf-convert, then commit `engine: one-way coexistence guard; press RON Revived's PLAY in headless runs`.

### Task 5: setup-check and warm

**Files:**
- Create: `engine/gamefind.py`, `engine/setup_check.py`, `engine/tests/test_setup_check.py`
- Modify: `engine/common.py` (use `gamefind.find_game()` and `gamefind.EXE_HASHES` instead of inline logic)

**Interfaces:**
- Consumes: the hash table and Steam library logic that `common.py` has today.
- Produces:
  - C5;
  - `gamefind.find_game(arg: str|None) -> tuple[Path|None, str]`;
  - `gamefind.check_game(dir: Path) -> dict` (the C5 object);
  - `gamefind.EXE_HASHES: dict[str, str]`, sha256 → variant.

- [ ] **Step 1: Write the failing tests.** Each builds a fake game folder in a temp dir, and the exe hash comes from patching `EXE_HASHES` with the fake exe's hash:
  - `test_ok_stock`: all `sbl` files present, `rise2.ini` present under a patched APPDATA. Gives `ok` true, `variant == 'stock'`, `problems == []`.
  - `test_missing_map_and_ini`: problem codes are exactly `['no-sbl-map', 'no-rise2-ini']` and `ok` is false; exit code 1 through the CLI (`subprocess.run([sys.executable, '-P', '-E', 'setup_check.py', '--game', d, '--json'])`).
  - `test_unsupported_exe`: an unknown hash gives `variant == 'unsupported'` and the code `exe-unsupported`.
  - `test_revived_detected`: `plugins\RON Revived.ini` holds `Version=2026.11.30` and `Folder=RON Revived`, and `plugins\RON Revived\ron_camera.ini` holds `[qol] play_button=1`. Gives `revived == {"version":"2026.11.30","folder":"RON Revived","play_button":1}`.
  - `test_loader_version`: `shfolder.dll` absent gives `loader is None`. Present, its version comes from the file version resource (patch the reader in the test).
  - `test_found_by_argument_and_env`: `--game` gives `found_by == 'argument'`; `RON_DIR` gives `'RON_DIR'`.
  - `test_warm_lines`: `--warm` with patched loaders prints the `symbols` start/done, `types` start/done and `{"done": true}` lines, in that order.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `setup_check.py` must not import `common` before it decides the folder: `common` fixes GAME at import. `--warm` sets `RON_DIR`, then imports `symbols`/`pdbtypes` to build the caches.
- [ ] **Step 4: Run all engine tests**, plus `python -P -E setup_check.py --json` against the live install (read-only). Expected: `ok: true`, `variant` `stock+4gb` or `stock`, `revived.play_button == 1`.
- [ ] **Step 5:** Run crlf-convert, then commit `engine: setup-check and warm`.

### Task 6: Host skeleton, window, server and settings

**Files:**
- Create: `src/RoNRVDebugger/RoNRVDebugger.csproj`, `Program.cs`, `App/HostLog.cs`, `App/AppSettings.cs`, `App/SingleInstance.cs`, `App/Runtime.cs`, `Window/DesktopWindow.cs` (adapted from `C:\Users\minus\Projects\SC4-DevTools\repo\SC4-DevTools\src\SC4DevTools\DesktopWindow.cs`), `Server/HostServer.cs`, `Server/HostEvents.cs`, `Server/StubEndpoints.cs` (`MapEngineProxy`, `MapAgentEndpoints`, `MapSetupEndpoints`, each returning 501 for its routes), `mark.ico`
- Create: `tests/RoNRVDebugger.Tests/RoNRVDebugger.Tests.csproj`, `AppSettingsTests.cs`, `GuardTests.cs`, `SingleInstanceTests.cs`, `RuntimeTests.cs`

**Interfaces:**
- Consumes: C1, C6, C7 (the guard, `/host/info|settings|prefs|events|open`).
- Produces:
  - `AppSettings.Load(string home) -> AppSettings` and `.Save()`;
  - `HostEvents.Publish(object evt)`;
  - `Runtime.Resolve(Options o) -> RuntimePaths(string Python, string Engine, string Ui, string Agent, string Notices, string Build)`;
  - `HostServer.Start(Options o, ...) -> (int Port, string Token)`;
  - the `static void Map*(this WebApplication app, HostContext ctx)` extension points;
  - `HostContext` (settings, events, runtime paths, home).
- Command line:
  - `RoN-RV-Debugger.exe [--home DIR] [--browser] [--port N] [--dev REPO] [--engine-http URL] [--verify-host]`.
  - `--dev REPO` uses `REPO\engine`, `REPO\ui`, `REPO\agent`, and `python` from PATH.
  - Without it, the embedded payload is unpacked (Task 12 adds the payload; until then, `--dev` is required).

- [ ] **Step 1: Write the failing tests:**
  - `AppSettingsTests.Roundtrips_and_defaults`: a missing file gives the C6 defaults. Save then Load gives equal values. Unknown fields survive a round trip.
  - `AppSettingsTests.Rejects_prefs_over_64k`: `SetPrefs` of 70 KB throws `ArgumentException`.
  - `GuardTests.Host_header_must_be_loopback_port`: a request with `Host: evil.example` gives 403.
  - `GuardTests.Cookie_required_except_index`: `GET /` gives 200 and sets the `rvdbg_host` cookie. `GET /host/info` without the cookie gives 403, and with it gives 200.
  - `GuardTests.Cross_origin_post_refused`: `PUT /host/prefs` with `Origin: http://evil.example` gives 403.
  - `SingleInstanceTests.Second_acquire_fails_while_first_holds`: two `SingleInstance.TryAcquire("test-<guid>")`; the second returns false until the first is disposed.
  - `RuntimeTests.Dev_mode_paths`: `--dev <tmp repo>` resolves `Engine == <repo>\engine` and similar.
- [ ] **Step 2: Run them.** `dotnet test tests\RoNRVDebugger.Tests`. Expected: FAIL (types missing).
- [ ] **Step 3: Implement.**
  - The csproj, copied from SC4-DevTools' settings: Web SDK, `net10.0-windows`, `win-x64`, `WinExe`, `AssemblyName=RoN-RV-Debugger`, Release single-file self-contained with compression, WebView2 package without the WPF/WinForms references, and `ServerGarbageCollector=false`.
  - `Program`: single instance (mutex `Local\RoN-RV-Debugger`; a second launch finds the first window by class name and brings it forward, then exits 0) → HostLog → AppSettings → Runtime → HostServer → window (or `--browser`: print the URL and wait for Ctrl+C).
  - DesktopWindow:
    - user data in `<home>\webview`;
    - `AdditionalBrowserArguments = "--autoplay-policy=no-user-gesture-required"`;
    - `ContainsFullScreenElementChanged` switches between borderless full screen and the saved placement;
    - the placement is saved to `settings.window`;
    - when `CoreWebView2Environment.GetAvailableBrowserVersionString()` throws, show a message box with `https://go.microsoft.com/fwlink/p/?LinkId=2124703` and exit 2.
  - Static files are served from `RuntimePaths.Ui` with no caching. The index has the cookie and a `<meta name="rvdbg-mode" content="window|browser">`.
- [ ] **Step 4: Run the tests.** Expected: PASS. Then `dotnet run --project src\RoNRVDebugger -- --dev <repo> --browser --home <tmp>` serves the UI folder (an empty `ui/index.html` is fine until Task 11).
- [ ] **Step 5:** Run crlf-convert, then commit `host: skeleton, window, guarded server, settings`.

### Task 7: Engine process and streaming proxy

**Files:**
- Create: `src/RoNRVDebugger/Engine/EngineProcess.cs`, `Engine/EngineClient.cs`, `Engine/EngineProxy.cs`, `Engine/JobObject.cs`
- Replace: the `MapEngineProxy` stub
- Test: `tests/RoNRVDebugger.Tests/EngineProcessTests.cs`, `EngineProxyTests.cs`, `EngineClientTests.cs`, `tests/RoNRVDebugger.Tests/fixtures/fake_engine.py` (writes C3 `port.json`, answers TCP `status`/`shutdown` with the token, serves an endless chunked `/stream.mjpg` and `/events`)

**Interfaces:**
- Consumes: C2, C3, C7 proxy rows, and `HostContext` (Task 6).
- Produces:
  - `EngineProcess.Start(EngineStartInfo i)`, `.State` (`stopped|starting|running|failed`), `.StopAsync(TimeSpan grace)`, the event `StateChanged`;
  - `EngineClient.RequestAsync(string op, object args, TimeSpan timeout) -> JsonElement`;
  - the host events `{"type":"engine","state":...,"error":...}`;
  - `POST /host/engine/restart`.

- [ ] **Step 1: Write the failing tests:**
  - `EngineClientTests.Sends_token_and_parses_reply`: against `fake_engine.py`, `status` returns `ok`. A wrong token gives `bad token` as `EngineException`.
  - `EngineProcessTests.Starts_waits_for_port_file_and_reports_running`: with `fake_engine.py` as the daemon script (`EngineStartInfo.DaemonScript` override), the state goes `starting` then `running` within 10 s. The child env holds every C2 variable.
  - `EngineProcessTests.Reports_failed_when_child_exits`: after killing the child, `failed` comes within 2 s, with error `engine exited (code N)`.
  - `EngineProcessTests.Stop_sends_shutdown_then_kills_after_grace`: the fake ignores shutdown, and the process is gone 1 s after a 1 s grace.
  - `EngineProxyTests.Streams_without_buffering`: the fake sends one MJPEG part every 200 ms. The proxied client reads the first part in under 500 ms, and the request carries `X-Rvdbg-Secret`.
  - `EngineProxyTests.Sse_passes_through`: the first SSE event reaches the client in under 500 ms, and the `Content-Type` is `text/event-stream`.
  - `EngineProxyTests.Engine_down_gives_503_json`: `{"error":"engine not running"}`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The children go in a job object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
  - The proxy uses `HttpClient` with `HttpCompletionOption.ResponseHeadersRead`, copies headers except hop-by-hop, turns response buffering off (`IHttpResponseBodyFeature.DisableBuffering`), and flushes after every read. Client disconnect cancels the upstream.
  - `--engine-http URL` proxies to a running engine and spawns nothing. The secret comes from `--engine-secret`, or from the `port.json` next to the URL's state folder given by `--engine-state DIR`.
  - Shut down the program in this order, on window close or Ctrl+C in `--browser`:
    1. When the engine's `status` reports a game, show a native Yes/No box: `A game is running. End it and close RoN-RV-Debugger?`. No cancels the close.
    2. Stop the terminal session.
    3. `EngineProcess.StopAsync(TimeSpan.FromSeconds(30))`; its `shutdown` restores the settings.
    4. Exit.
  - At program start, once `setupDone`, start the engine with the saved settings.
  - Test `EngineProcessTests.Shutdown_order_stops_terminal_before_engine`: with fakes, the recorded call order is terminal stop, then engine shutdown.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5:** Run crlf-convert, then commit `host: engine process, client and streaming proxy`.

### Task 8: Terminal pane and Claude Code

**Files:**
- Create: `src/RoNRVDebugger/Agent/ConPty.cs`, `Agent/TerminalSession.cs`, `Agent/TerminalHub.cs`, `Agent/ClaudeCode.cs`, `Agent/ClaudeLaunch.cs`, `Agent/AgentEndpoints.cs`, `Agent/SessionFiles.cs`, `Agent/RenderValues.cs`
- Replace: the `MapAgentEndpoints` stub
- Test: `tests/RoNRVDebugger.Tests/ClaudeCodeTests.cs`, `ClaudeLaunchTests.cs`, `TerminalSessionTests.cs`, `SessionFilesTests.cs`

**Interfaces:**
- Consumes: C6 (`claudePath`, `agentModel`, `useOwnClaudeSetup`), C8, C9 (the `templates/` files and placeholders), C10, and `JobObject` from Task 7.
  - To start a session, call `SessionFiles.Render(...)` first, then `ClaudeLaunch.Build`.
  - Moved here from Task 9 by the preflight ruling: the launch owns its session files.
- Produces:
  - `RenderValues(string Python, string Engine, string State, string Workspace, string Version)`, the placeholder values that Task 9's `WorkspaceWriter` also consumes.
  - `SessionFiles.Render(string templateDir, string home, RenderValues v, bool resume)`, which writes `<home>\claude\mcp.json`, `session-settings.json` and `kickstart.txt` (C9).
  - `ClaudeCode.Detect(DetectEnv env) -> ClaudeInfo?` (`Path`, `Version`, `FoundBy`: `setting|path|local-bin|winget|npm`);
  - `ClaudeCode.InstallCommand() -> LaunchSpec` (PowerShell `-NoProfile -ExecutionPolicy Bypass -Command "irm https://claude.ai/install.ps1 | iex"`);
  - `ClaudeLaunch.Build(LaunchOptions) -> LaunchSpec`;
  - `TerminalHub.StartAsync(LaunchSpec spec, string kind)`;
  - C8 routes and host events `{"type":"agent", ...state}`.

- [ ] **Step 1: Write the failing tests:**
  - `ClaudeCodeTests.Detects_in_order`: a fake `DetectEnv` (PATH dirs, `%USERPROFILE%`, `%LOCALAPPDATA%`, `%APPDATA%`) with `claude.exe` in both `.local\bin` and a PATH dir gives `FoundBy == "path"`. With only `.local\bin`, `"local-bin"`.
  - `ClaudeCodeTests.Detects_npm_cmd_shim`: only `%APPDATA%\npm\claude.cmd` gives `FoundBy == "npm"` and the `.cmd` path.
  - `ClaudeCodeTests.Setting_path_wins_when_it_exists`.
  - `ClaudeCodeTests.Version_parses`: the process output `2.1.333 (Claude Code)` gives `"2.1.333"`. Inject the runner.
  - `ClaudeLaunchTests.Isolated_default`: the args are exactly the C10 order with `--setting-sources project,local --strict-mcp-config`. Env has `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `ENABLE_CLAUDEAI_MCP_SERVERS=false` and `RVDBG_STATE`.
  - `ClaudeLaunchTests.Own_setup_drops_isolation`: no `--setting-sources`, no `--strict-mcp-config`, and neither env var.
  - `ClaudeLaunchTests.Model_and_resume`: `agentModel=sonnet` and Resume add `--model sonnet` and `--continue`. The prompt comes from the resume file.
  - `ClaudeLaunchTests.Quotes_paths_with_spaces_and_unicode`: `CommandLine` parsed back with `CommandLineToArgvW` (P/Invoke in the test) equals the args, for `C:\Users\Zoë\My Docs\x.json`.
  - `ClaudeLaunchTests.Cmd_shim_runs_through_cmd_exe`: a `.cmd` path gives FileName `cmd.exe` with `/d /s /c`.
  - `TerminalSessionTests.Echo_round_trip`: start `cmd.exe /c echo rvdbg-ok`, and the output contains `rvdbg-ok`, then exit code 0 within 10 s.
  - `TerminalSessionTests.Scrollback_caps_at_256k`.
  - `TerminalSessionTests.Resize_does_not_throw`.
  - `SessionFilesTests.Session_files_rendered`:
    - `<home>\claude\mcp.json` parses as JSON, with `mcpServers.rvdbg.command` equal to the python path.
    - `session-settings.json` contains `"mcp__rvdbg__*"`, `"disableAutoMode": "disable"`, and a `Notification` hook whose command ends with `rvdbg.cmd" agent-event --stdin`.
    - `kickstart.txt` equals the rendered `templates/kickstart.txt`, or `templates/resume.txt` when resuming.
    - Use a minimal template folder made by the test.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - ConPTY: `CreatePseudoConsole`, `ResizePseudoConsole`, `ClosePseudoConsole`, pipes, and `STARTUPINFOEX` with `PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE` (see Microsoft's MiniTerm sample). The process is assigned to the job object (Task 7).
  - Output is decoded as UTF-8 with a streaming decoder.
  - One session at a time. Starting while one runs returns 409 `{"error":"a terminal session is running"}`.
  - `POST /host/agent/start` renders the session files (Task 9) and builds the launch. When none is found, it returns 404 `{"error":"Claude Code not found","install":true}`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5:** Run crlf-convert, then commit `host: ConPTY terminal, Claude Code detection, install and launch`.

### Task 9: Setup service and workspace writer

**Files:**
- Create: `src/RoNRVDebugger/Setup/SetupService.cs`, `Setup/WorkspaceWriter.cs`, `Setup/SetupEndpoints.cs`
- Replace: the `MapSetupEndpoints` stub
- Test: `tests/RoNRVDebugger.Tests/WorkspaceWriterTests.cs`, `SetupServiceTests.cs`, `tests/RoNRVDebugger.Tests/fixtures/fake_setup_check.py` (prints canned C5 JSON and warm lines)

**Interfaces:**
- Consumes: C5, C6, C9, `EngineProcess.Start` (Task 7; called by `finish`, and at every program start once `setupDone`), `ClaudeCode.Detect` and `ClaudeCode.InstallCommand` plus `TerminalHub.StartAsync` (Task 8, for the Claude Code step), and `RenderValues` (Task 8).
- Produces:
  - `WorkspaceWriter.Write(string templateDir, string workspaceDir, RenderValues v) -> WorkspaceReport` (files written, kept, `.new` written);
  - `SetupService.CheckGameAsync(string? dir) -> JsonElement`;
  - `SetupService.WarmAsync()`;
  - C7 `/host/setup*` routes and `setup` host events;
  - the default workspace `Environment.GetFolderPath(SpecialFolder.MyDocuments) + "\RoN-RV-Debugger"`.

- [ ] **Step 1: Write the failing tests:**
  - `WorkspaceWriterTests.Fresh_write`: every owned and seeded file exists. `rvdbg.cmd` contains the quoted python and engine paths. `.mcp.json` parses as JSON, with `mcpServers.rvdbg.command == python` and `args == ["-P","-E","<engine>\\mcp_server.py"]`. `written.json` is present.
  - `WorkspaceWriterTests.Update_keeps_edited_owned_file`: edit `CLAUDE.md`, then write again with a new template version. `CLAUDE.md` is unchanged, and `CLAUDE.md.new` holds the new template.
  - `WorkspaceWriterTests.Seeded_file_never_overwritten`: an edited `ronplay.md` is unchanged after an update.
  - `WorkspaceWriterTests.Renders_paths_with_spaces_and_unicode`: workspace `C:\Users\Zoë\My Docs\RoN-RV-Debugger` and the paths in `.mcp.json` and `session-settings.json` round-trip through a JSON parse. `rvdbg.cmd` runs (`cmd /c rvdbg.cmd --help` against a fake engine script prints usage).
  - `SetupServiceTests.Check_game_parses_setup_check`: against the fake script, the problem codes come through.
  - `SetupServiceTests.Warm_publishes_progress`: the host events seen are `setup` with `warm.state` `running`, then `done`.
  - `SetupServiceTests.Finish_requires_game_ok_and_workspace`: `finish` before them gives 409 `{"error":"..."}`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Setup runs `<python> -P -E <engine>\setup_check.py ...` with `RVDBG_STATE` set, and reads stdout lines. Workspace writes are atomic (temp file + move).
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5:** Run crlf-convert, then commit `host: setup service and workspace writer`.

### Task 10: The agent's workspace template

**Files:**
- Create: everything under `agent/` (C9), and `tests/agent/test_pack.py`.

**Interfaces:**
- Consumes:
  - the tool names from `engine/mcp_tools.py` (Task 2 names);
  - the knowledge sources: `C:\Users\minus\Projects\RoN\.claude\skills\rondbg\SKILL.md`, `.claude\agents\ron-player.md` and `ron-eyes.md`, `devtools\rondbg\ronplay.md` and `ronkeys.md`, `docs/research/agent-knowledge.md` (outline §1, drop list §2.1, RON Revived §3), and the root AGENTS.md "Running and observing the game" section.
- Produces: C9 files and placeholders. Also `templates/session-settings.json.tmpl`:
  - `permissions.allow` has `mcp__rvdbg__*`, `Bash(./rvdbg.cmd *)`, `PowerShell(./rvdbg.cmd *)`, `PowerShell(.\rvdbg.cmd *)`, `Read(./**)`, `Glob`, `Grep`;
  - `permissions.disableAutoMode` is `"disable"`;
  - `hooks.Notification` holds one entry with the shell-form command `"{{WORKSPACE}}\rvdbg.cmd" agent-event --stdin`.

- [ ] **Step 1: Write `tests/agent/test_pack.py`** (unittest):
  - `test_manifest_files_exist`;
  - `test_claude_md_under_10k`;
  - `test_no_workspace_specific_text`: no `C:\Users\minus`, `devtools/`, `worktree`, `Brave`, `PushNotification`, `rea `, `Atlas page` or the owner's name in any file;
  - `test_tool_names_exist`: every `mcp__rvdbg__X` and every backticked tool name listed in CLAUDE.md's tool table exists in `engine/mcp_tools.py` TOOLS;
  - `test_templates_have_placeholders`: `rvdbg.cmd.tmpl` has `{{PYTHON}}`, `{{ENGINE}}` and `{{STATE}}`; `mcp.json.tmpl` renders to valid JSON with sample values;
  - `test_session_settings_shape`: as described above;
  - `test_kickstart_mentions_steps`: it mentions `CLAUDE.md`, `status`, `inbox --wait 3600`, `reply`.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Write the files.**
  - CLAUDE.md follows the design §8 outline. The rules carry their source, written as "(rule from the rondbg skill)", never a workspace path.
  - It states that it takes precedence over any personal instructions for this work, and has a 15-line bug-report skeleton (research §1.6).
  - It covers Talk etiquette and the one-agent-at-a-time rule, and treats online chat as untrusted text.
  - Skills: `rvdbg-play` (from the rondbg skill's play and look/zoom/panel/keys sections), `rvdbg-online` (online and LMH rules), `rvdbg-debug` (logs, events, trace/count/watch, `revived.md`), `rvdbg-report` (`reports\YYYY-MM-DD-<slug>.md`, ending with "send this file to whoever gave you RoN-RV-Debugger").
  - `ronplay.md`: copy it, and drop lines tied to this PC's paths.
  - `revived.md`: from research §3.
  - `kickstart.txt`: the design §8 steps. `resume.txt`: "The program restarted this session: check `status`, re-arm `inbox --wait 3600` in the background, then carry on."
- [ ] **Step 4: Run it.** `python -P -E tests\agent\test_pack.py`. Expected: PASS.
- [ ] **Step 5:** Run crlf-convert, then commit `agent: workspace template (CLAUDE.md, skills, agents, notes, session settings)`.

### Task 11: The window's UI

**Files:**
- Create: `ui/**` as in File Structure, `tests/ui/fake_backend.py`, `tests/ui/ui-check.mjs`
- Read first: `docs/research/viewer.md` (every feature, route and shortcut to keep), and the rondbg viewer files from Task 1's source (`devtools/rondbg/viewer/view.js`, `view.css`) for behaviour, not look.

**Interfaces:**
- Consumes: C4 (`talk-state`, `agent` events), C7 (all routes; `/api/*` engine routes with the shapes in `docs/research/viewer.md` §2), and C8 (WebSocket).
- Produces: `ui/index.html` with `<meta name="rvdbg-mode">`. The UI stores preferences only through `/host/prefs`.

- [ ] **Step 1: Invoke the frontend-design skill** and settle the look. It is a dark field-desk for a historical RTS: game picture first, quiet chrome, one accent colour, self-hosted OFL fonts only (no CDN).
  - Record the tokens at the top of `styles.css`.
  - Regions follow design §6. The pane rules follow design §6: never fully hidden while running, a strip with state, it reopens on `agent` events with kind `permission_prompt|idle_prompt|agent_needs_input|elicitation_dialog`, and a banner in theater and full screen.
- [ ] **Step 2: Write `tests/ui/fake_backend.py`.**
  - It serves `ui/`, the C7 host routes with canned states (`?scenario=` chooses: `first-run`, `setup-problems`, `ready`, `playing`, `online`, `agent-waiting`, `engine-failed`), an MJPEG of a generated test card, silent `/audio.pcm`, and `/events` SSE with status every second and the Players strip data.
  - It has a WebSocket echo for `/host/term` that prints a fake Claude Code banner.
- [ ] **Step 3: Write `tests/ui/ui-check.mjs`.** It uses raw CDP over the WebSocket to `msedge --headless=new --remote-debugging-port`, with no npm. For each scenario it loads the page, waits for `document.body.dataset.ready == "1"`, and saves `out/<scenario>-<width>.png` at widths 1600 and 1100.
  - It asserts that the region elements exist: `#picture`, `#players`, `#talk`, `#feed`, `#agent-pane`, `#setup` (first-run only), and `#engine-banner` (engine-failed only).
  - It exits 1 on any missing element or console error.
- [ ] **Step 4: Build the UI.** The modules:
  - `api.js`: fetch wrappers, SSE with reconnect;
  - `picture.js`: MJPEG `img`, 16:9 frame, play controls, theater, full screen, the frozen warning;
  - `sound.js`: PCM over fetch streaming into AudioWorklet or ScriptProcessor as rondbg's viewer does, and Mute;
  - `players.js`;
  - `feed.js`: actions, debug output, pop-ups;
  - `talk.js`: numbered messages and states from `talk-state`, Shift+Enter newline;
  - `dialogs.js`: New battle from `/api/battle-options`, CtW from `/api/ctw-nations`, and the second-click confirmations;
  - `agent.js`: xterm with the fit addon over `/host/term`, plus the Start, Resume, Restart and Install buttons;
  - `setup.js`: the C7 setup flow, steps 1 to 5 of design §7;
  - `settings.js`: C6 fields;
  - `app.js`: wiring and the keyboard shortcuts `Space - = T F M`.
    - After a New battle or New CtW start succeeds, it calls `POST /host/agent/start {"resume":false}` when `startAgentWithGame` is on and the agent state is `none` or `exited`.
    - It has an "Open reports" button that calls `POST /host/open {"what":"reports"}`.

  Vendor xterm: download the latest stable `@xterm/xterm` and `@xterm/addon-fit` tarballs from the npm registry with `curl` into a temp folder. Copy `lib/xterm.js`, `css/xterm.css`, `lib/addon-fit.js` and the LICENSE. Record the versions in `ui/vendor/xterm/VERSION`.
- [ ] **Step 5: Run the check.** `python -P -E tests\ui\fake_backend.py --port 5290` in the background, then `node tests\ui\ui-check.mjs http://127.0.0.1:5290 tests\ui\out`. Expected: exit 0. Look at every PNG and fix what looks wrong.
- [ ] **Step 6:** Run crlf-convert on `ui/` and `tests/ui/` (the vendored xterm files included), then commit `ui: the window (picture, players, talk, feeds, agent pane, setup, settings)`.

### Task 12: Build, payload, publish, notices

**Files:**
- Create: `build.ps1`, `tools/payload.py`, `NOTICE.md`, `notices/` (Python PSF, Frida wxWindows 3.1, WebView2 licence, xterm MIT, .NET MIT), `docs/developers.md`
- Modify: `src/RoNRVDebugger/RoNRVDebugger.csproj` (payload resource), `App/Runtime.cs` (unpack), `README.md`

**Interfaces:**
- Consumes: every earlier task's folders.
- Produces:
  - `build\payload.zip` + `build\payload.build` (12 hex of its SHA-256);
  - `dist\RoN-RV-Debugger-0.1.0.exe`;
  - `Runtime.Unpack(home)` → `<home>\runtime\<build>\` with `.complete`, keeping the newest two builds.

- [ ] **Step 1: Write the failing tests:**
  - `RuntimeTests.Unpacks_once_and_marks_complete`: a small test zip resource. A second call does not rewrite (the mtime is unchanged).
  - `RuntimeTests.Keeps_two_newest_builds`.
  - `tests/build/test_payload.py::test_payload_layout`: after `payload.py --out <tmp>`, these exist: `python\python.exe`, `python\Lib\site-packages\frida\__init__.py`, `engine\daemon.py`, `engine\capture\build\rondbg_cap.dll`, `engine\version.txt == "0.1.0"`, `ui\index.html`, `agent\manifest.json`, `notices\`. `engine\tests` and `__pycache__` are absent.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `payload.py` downloads `https://www.python.org/ftp/python/3.14.8/python-3.14.8-embed-amd64.zip` into `.cache\`. Its SHA-256 is pinned in the script; compute it once and compare with python.org's published value.
  - It runs `pip download frida==17.27.4 --only-binary=:all: --platform win_amd64 --python-version 3.14 -d .cache` and pins that wheel's SHA-256 too.
  - It extracts the wheel into `Lib\site-packages` and adds `Lib\site-packages` to the `python314._pth`, the way rondbg's package.py did.
  - It copies the engine (without tests), ui, agent and notices, and writes `engine\version.txt` from the csproj version.
  - `build.ps1 [-Test] [-NoCapture]`, in order:
    1. capture DLL (`engine\capture\build.ps1`);
    2. `python -P -E tools\payload.py --out build\payload`;
    3. zip;
    4. `dotnet publish -c Release -p:PayloadZip=...`;
    5. copy to `dist\`;
    6. print the size.

    `-Test` also runs the engine, agent, host and UI checks.
- [ ] **Step 4: Verify.** `powershell -File build.ps1 -Test`. Expected: all tests pass and `dist\RoN-RV-Debugger-0.1.0.exe` exists (≈120 MB). Then `dist\RoN-RV-Debugger-0.1.0.exe --verify-host --home <tmp>` exits 0.
- [ ] **Step 5:** Write `README.md` for the people who get the exe:
  - what it is and what it needs (the game, launched once; Claude Code with a Claude plan or Console account; WebView2);
  - first run, step by step (setup, trust prompt, login);
  - what it changes on the PC;
  - the SmartScreen "More info → Run anyway" note;
  - one agent at a time;
  - where reports go.

  Write `docs/developers.md` (build, dev mode `--dev`, tests, the upstream port). Run crlf-convert, then commit `build: payload, single-file exe, notices, README`.

### Task 13: Live checks (main session; runs the game headless)

- [ ] **Step 1:** `dist\RoN-RV-Debugger-0.1.0.exe --home <fresh tmp home>`. Setup finds the live install, shows `stock+4gb` (or `stock`), RON Revived with `play_button=1`, and the loader. Warm-up ends. Claude Code is found. The workspace is written to a test folder (not the real Documents during tests: choose `<tmp>\workspace` in setup).
- [ ] **Step 2:** New battle from the window. The picture and sound arrive within 60 s, PLAY is pressed by itself (`log` shows `play: pressed PLAY`), and the Players strip fills. Then Restart, End, and New CtW (Americans).
- [ ] **Step 3:** Start agent. Claude Code opens in the pane, answer the trust prompt, and `/mcp` lists `rvdbg` connected.
  - Send a Talk message ("say hi").
  - The agent answers with `reply --to 1` in the feed.
  - Check that the background `inbox --wait` ran: note whether it went through PowerShell or Bash.
- [ ] **Step 4:** Close the window during a match. The game ends, the three INI files are byte-equal to before the run (compare hashes taken in Step 1), and no engine or claude processes are left.
- [ ] **Step 5:** Fix what failed, rerun, and record the results in `docs/plans/2026-12-01-desktop-app.md` under a "Live results" heading.

### Task 14: Documentation, review, merge

- [ ] **Step 1:** Run a whole-branch code review (superpowers:requesting-code-review). Fix what is confirmed.
- [ ] **Step 2:** In the RoN workspace (main tree):
  - AGENTS.md: a Locations row for RoN-RV-Debugger, and the one-way coexistence rule ("don't use rondbg while RoN-RV-Debugger has a game running"). Use the claude-md-improver skill first.
  - A memory file for the project.
- [ ] **Step 3:** Merge `claude/rv-debugger` into `main` in both repos (`git merge --no-ff`). Remove the worktrees per AGENTS.md.

---

## Changes during the build (2026-12-01)

The plan above is as approved. These decisions changed it while it ran; each line says what it costs if it was wrong.

- **R1** The agent pack's tool-name test is skipped where `engine/` is absent (the agent lane ran before the engine merged). Cost: a stale tool name until a full `build.ps1 -Test`; after the merge it runs and passes.
- **R2, R10** The shutdown order takes an injected terminal stop; Task 8 ran beside Task 7, with the terminal's process handed to the job object by callback, wired at the merge. The final review then took the terminal out of the job (it would also kill a browser Claude Code opened for login); the pseudoconsole still ends console programs. Cost: after a program crash, Claude Code relies on conhost closing it.
- **R3** Session files (`SessionFiles`, `RenderValues`) moved from Task 9 to Task 8. Cost: none seen.
- **R4, R9, R11, R13** Lanes ran in parallel worktrees; Task 12 split (payload, notices and README early; the exe after the merge); Task 5 ran beside Tasks 3-4; Task 9 ran on the integration branch to match the real UI. Cost: hand merges (three small conflicts, resolved).
- **R6 (owner)** The UI is rondbg's viewer page restyled, plus agent, setup and settings modules, not a rebuild. Cost: `view.js` stays one large file.
- **R7, R12 (owner)** No per-task reviews; one whole-branch review at the end (three reviewers, one per area, the diff was too large for one); implementers on Opus 5.5 at high effort. Cost: bugs found late (the final review found 8 Important, all fixed).
- **R8** The `Notification` hook runs the engine's Python in exec form (no shell); the launch always sets `RVDBG_APP`, `RVDBG_STATE`, `RVDBG_VERSION`. The shell form failed in PowerShell, which Claude Code uses without Git Bash. Cost: if exec form misbehaves in a future Claude Code, the pane stops reopening by itself.
- **R8b** `%` is doubled in values written into `rvdbg.cmd`.
- **R14** One fix wave after the final review: every Important finding (session cookie only through the token link and `claudePath` only `claude.exe`/`claude.cmd`; terminal out of the job; an orphaned game ended at engine start; UTF-8 for the CLI and MCP server; the old `winmm.dll` RON Revived answered; terminal fit; message marks cleared on engine restart; the trust-prompt hint). Every Minor finding is parked in the review files. Cost: a parked Minor may bite a tester.

Contract changes: C5 `revived` gains `kind` (`"plugin"` or `"winmm"`); C7 gains `POST /host/pick-folder` (`{"title","start"}` -> `{"path"|null}`, 409 without a window) and `GET /?t=<token>` (sets the cookie, 303 to `/`; a plain `/` without the cookie gets 403 and no cookie); C8's terminal process is not in the job object.
