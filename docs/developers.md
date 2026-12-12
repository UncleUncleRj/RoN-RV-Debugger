# Developers

How to build RoN-RV-Debugger, run it from the repository, test it, and bring rondbg changes into the
engine. The design is in `docs/design.md`; `README.md` is for the people who get the exe.

## The repository

| Folder | What |
|---|---|
| `src/RoNRVDebugger/` | the C# host: the window (WebView2), the loopback server, the engine process, the terminal (ConPTY), setup |
| `ui/` | the window's page (HTML, CSS, JavaScript; `vendor/xterm/`). Its game side is `ui/js/view.js` with `ui/js/viewer-app/`, on the viewer core `ui/js/viewer-core/`, which rondbg's own page (`devtools/rondbg/viewer/`) shares |
| `devtools/rondbg/` | the engine, which is rondbg: one module for the app (installed as `engine\`) and for rondbg run on its own (Python, Frida, `agent.js`, the capture DLL's source in `capture/`) |
| `devtools/unit-stress/`, `devtools/game-mirror/` | developer tools that drive rondbg: unit-ceiling stress runs, a copy of the game folder |
| `agent/` | the template for the agent's workspace (CLAUDE.md, notes, skills, agents, settings) |
| `tools/payload.py` | assembles the payload that the exe carries |
| `tools/pull_lessons.py` | pulls the lessons and tips written in the agent's workspace into `agent/ronplay.md` (below) |
| `notices/`, `NOTICE.md` | the third-party licences |
| `tests/` | host tests (`RoNRVDebugger.Tests`), UI checks (`ui`), agent pack tests (`agent`), build tests (`build`) |

The version is set in one place, `<Version>` in `src/RoNRVDebugger/RoNRVDebugger.csproj`. The payload
build writes it to `engine\version.txt`, and the host passes it to the engine as `RVDBG_VERSION`.
Every build handed to the owner gets a new version (owner, 2026-12-09): raise at least the patch number
(`0.7.0` to `0.7.1`) before building, even for a small change, so the exe's name and the host log show
which build runs.

## Tools you need

- **Windows 10 or 11, x64.**
- **.NET 10 SDK** (10.0.404 or later 10.0 SDKs).
- **Python 3.14 with pip.** Every script runs with `python -P -E`, never `-I`: `-I` hides the user-site
  packages that dev mode relies on.
- **frida 17.27.4** for dev mode, which runs the engine with the Python on PATH:
  `python -m pip install --user frida==17.27.4`. The build itself downloads its own copy.
- **zig**, through the `ziglang` package (`python -m pip install --user ziglang`), for the 32-bit capture
  DLL.
- **Microsoft Edge** and **Node 18 or later** for the UI checks (no npm packages).
- **Network** on the first build: python.org for Python's embeddable package and PyPI for the frida
  wheel. Both are kept in `.cache\` afterwards.

## Build

```
powershell -File build.ps1 [-Test] [-NoCapture] [-Python python]
```

Windows PowerShell 5.1 and PowerShell 7 both run it. Where the execution policy asks for signed scripts
(`AllSigned`), add `-ExecutionPolicy Bypass` before `-File`; that applies to this one run only.

The steps, in order; the script stops at the first failure:

1. The capture DLL: `devtools\rondbg\capture\build.ps1` writes `devtools\rondbg\capture\build\rondbg_cap.dll`.
   `-NoCapture` skips this step and uses the DLL already there (it stops if there is none).
2. With `-Test`: the test suites, in the order of the table under Tests (engine, agent, build, host,
   UI). Each writes its output to `build\logs\<suite>.log`; a failure prints the end of that log.
3. The payload: `python -P -E tools\payload.py --out build\payload --zip build\payload.zip` also writes
   the build id, `build\payload.build`. With `-Test`, `tests\build\check_payload.py` then checks the
   real payload (below).
4. `dotnet publish src\RoNRVDebugger -c Release -p:PayloadZip=build\payload.zip` into `build\publish\`
   (output in `build\logs\publish.log`): a self-contained single-file exe that carries the zip and its
   build id as the embedded resources `payload.zip` and `payload.build`. The script stops if the
   publish leaves any file besides the exe.
5. The exe is copied to `dist\RoN-RV-Debugger-<version>.exe`.
6. The exe's size, the payload's size and the build id are printed.

`-Python` names the Python that runs the scripts and the engine tests (default `python` from PATH).

Without `PayloadZip` (`dotnet build`, `dotnet run`, the tests) the exe carries no payload and starts
only with `--dev`.

After a build, check the exe itself (it opens its window for a moment and starts no game):

```
dist\RoN-RV-Debugger-<version>.exe --verify-host --home <an empty scratch folder>
```

It unpacks the payload into that home, opens the window, and exits 0 once the page has reached the
host (1 on a failure, 2 when the WebView2 Runtime is missing). Use a scratch home, so your own
`%LOCALAPPDATA%\RoN-RV-Debugger` stays as it is.

Outputs (all git-ignored):

| Path | What |
|---|---|
| `build\payload\` | the payload as a folder: `python\`, `engine\`, `ui\`, `agent\`, `notices\` |
| `build\payload.zip` | the same, zipped; the exe embeds it |
| `build\payload.build` | the build id: the first 12 hex characters of the zip's SHA-256 |
| `build\publish\` | `dotnet publish`'s output, the exe alone |
| `build\logs\` | the test suites' and the publish's output |
| `build\ui-check\` | the UI check's screenshots |
| `build\viewer-check\` | the standalone viewer check's snapshots and screenshots |
| `dist\RoN-RV-Debugger-<version>.exe` | the program |
| `.cache\` | the downloaded Python zip and frida wheel |

### Unpacking

At start, the exe (without `--dev`) unpacks its payload into `<home>\runtime\<build>\`, `<home>` being
`%LOCALAPPDATA%\RoN-RV-Debugger` or `--home`:

- once per build id: a folder that holds `.complete` is used as it is;
- `.complete` is written last, so a folder without it (an unpack that was cut off) is deleted and
  unpacked again;
- then the other builds are removed, except the newest other complete one (by the time of its
  `.complete`), so the previous version stays to go back to. Folders whose names are not build ids are
  left alone, and a folder that cannot be deleted yet (a file in use) waits for the next start.

The host log (`<home>\logs\`) records how long an unpack took.

### The payload script

```
python -P -E tools/payload.py [--root DIR] [--out DIR] [--zip FILE] [--cache DIR] [--version V]
                              [--python-zip FILE] [--frida-wheel FILE] [--no-verify]
```

- `--root`: the repository root (default: the folder above `tools\`).
- `--out`: the payload folder (default `<root>\build\payload`). It is emptied first; the script refuses
  a folder that holds anything other than an earlier payload.
- `--zip`: also writes this zip and, beside it, `<zip stem>.build`. The zip is deterministic: entries
  sorted by path, one fixed time (1980-01-01) and attribute, so the same inputs give the same bytes and
  the same build id.
- `--cache`: where the downloads are kept (default `<root>\.cache`).
- `--version`: the version for `engine\version.txt` (default: `<Version>` from the csproj).
- `--python-zip`, `--frida-wheel`: use these files instead of downloading them.
- `--no-verify`: skip the SHA-256 checks. For tests only; it prints a warning.

What goes in:

- `python\`: Python 3.14.8's Windows embeddable package, with `Lib\site-packages` added to
  `python314._pth` and frida 17.27.4 extracted there (its `.dist-info` is left out; its licence goes to
  `notices\frida-LICENSE.txt`).
- `engine\` without `tests\`, `__pycache__\` and `*.pyc`; from `capture\` only
  `build\rondbg_cap.dll` (the script stops if it is missing); plus `version.txt`.
- `ui\`, `agent\` (dot-folders included) and `notices\`.

The Python zip and the frida wheel are pinned by SHA-256 in the script, and a file that does not match
is refused, whether it was downloaded, cached or given. To move to a new version, change the version and
the pin together, and take the new hash from the published value (python.org's release page or
`https://www.python.org/api/v2/downloads/release_file/`, field `sha256_sum`; PyPI's
`https://pypi.org/pypi/frida/<version>/json`, `digests.sha256`), then check it against your download.
Update `NOTICE.md` and the pins in `tests/build/test_payload.py` too.

## Dev mode

The host can run from the repository folders instead of an unpacked payload:

```
dotnet run --project src\RoNRVDebugger -- --dev <repo> [--browser] [--home <dir>] [--port N]
```

- `--dev <repo>` uses `<repo>\engine`, `<repo>\ui` and `<repo>\agent`, and the `python` on PATH (with
  frida installed). Edits to the engine, the page or the template take effect at the next start, with
  no build.
- `--browser` serves the page without the window: the host prints the URL, and Ctrl+C stops it.
- `--home <dir>` uses another home folder instead of `%LOCALAPPDATA%\RoN-RV-Debugger`. Tests always set
  it; use a scratch folder while developing, so your own settings stay as they are.
- `--verify-host` opens the window, checks that its page reaches the host, and exits 0 (1 on a failure,
  2 when the WebView2 Runtime is missing). It starts no engine unless setup is done in that home, so
  give it a fresh `--home`. Run it on a built exe: see Build.
- `--engine-http <url>` uses an engine that already runs at that loopback URL instead of starting one;
  `--engine-secret <hex>` gives its `RVDBG_HTTP_SECRET` and `--engine-state <dir>` its state folder
  (whose `port.json` holds its TCP port and token).

For UI work without a game, `python -P -E tests\ui\fake_backend.py --port 5290` serves the host API and
the engine routes with canned data.

The UI's test parts and stylesheets are split by job. `tests\ui\fake_backend.py` is the fake backend's entry
(the HTTP handler and `main`); its canned parts are in `tests\ui\fake\` (the fake PC, the picture, game data,
a page's world, the WebSocket, the engine's and the host's routes). `tests\ui\ui-check.mjs` is the UI check's
runner; each scenario's behaviour checks are in `tests\ui\checks\<scenario>.mjs`, and `tests\ui\lib\` holds
the Edge driver (`edge.mjs`), the screens' expected regions (`screens.mjs`) and the shared probes (`probes.mjs`).
The two stylesheets are hubs of `@import` lines: `ui\styles.css` over `ui\css\*.css` and the standalone
viewer's `devtools\rondbg\viewer\view.css` over `viewer\css\*.css`. The order of the imports is the cascade
order, so `overrides.css` (the app) and `reduced-motion.css` (the viewer) stay last; `ui\fonts.css` sits in
`ui\`, not `ui\css\`, so that its `url("fonts/...")` resolves to `ui\fonts\`.

## The person's lessons

What the person teaches the agent in a match (Talk box messages starting `learn`, `correction`, `remember` or
`from now on`), and the agent's own `symptom -> fix` tips, land in the workspace's `ronplay.md`. They are dev notes
(user, 2026-12-09): pull them into `agent/ronplay.md` before a build, so the build ships them:

```
python -P -E tools/pull_lessons.py [--workspace DIR] [--check]
```

It reads the program's `workspaceDir` setting, puts each added line at the end of its section, and records what it
pulled in the workspace's `.rvdbg\pulled\`, so a line deleted or reworded in `agent/` is never pulled back (it
leaves the workspace too, logged in `.rvdbg\removed\`). Pull in a task worktree and merge it at once. `build.ps1`
warns, at its start and its end, when lines wait. At the program's start the host does the same merge the other way
(design section 8), so the template's new lines reach an existing workspace.

## Tests

`build.ps1 -Test` runs these, in this order, before it builds the payload:

| Suite | Command | What |
|---|---|---|
| engine | `cd engine; python -P -E -m unittest discover -s tests` | the copied rondbg tests plus app mode, setup-check, talk and viewer changes, and Wire play: the switches (`test_modes`: three Play positions, Matrix Vision on and off), orders, sight, the limits for Matrix Vision off, events, `can`, game text and chat, buttons (`options`, `order use`), `sites`, `cities`, groups, idle and
working counts, merged events, income per minute and `wait seconds`, You play, and debug sessions (incidents, dumps, the crash catch, `installed.txt`, `match.txt`, the message-log lines) (805 tests; some run parts of `agent.js` in Node on fake memory, and are skipped when Node is not on PATH; `test_dumpwriter` and `test_crash` start a 32-bit `SysWOW64\cmd.exe` to dump) |
| agent | `python -P -E tests\agent\test_pack.py` | the workspace template: files, sizes, tool names, no machine-specific text |
| build | `python -P -E tests\build\test_payload.py` | the payload script, with fake inputs and no downloads |
| pull | `python -P -E tests\build\test_pull_lessons.py` | the lessons pull and the shared merge cases (`notes_merge_cases.json`, which the host's `NotesMergeTests` run too) |
| host | `dotnet test tests\RoNRVDebugger.Tests` | settings, guard, single instance, runtime and unpacking, engine process, Claude Code launch, workspace writer, the mark and severe mark hot keys, the host routes (`/host/open` incident guard included) |
| UI | `node tests\ui\ui-check.mjs http://127.0.0.1:<port> build\ui-check` with `tests\ui\fake_backend.py --port <port>` running (`build.ps1` picks a free port) | headless Edge loads every screen and saves screenshots at 1600 and 1100 px; it checks where the regions sit (the panel under the game viewer, beside the setup), the panel (tabs, ``Ctrl+` ``, maximize, its top edge) and the Guide (a frame per region, no tag over another) |
| viewer | `node tests\ui\viewer-check.mjs http://127.0.0.1:<port> build\viewer-check --control http://127.0.0.1:<control port>` with `tests\ui\viewer_backend.py --port <port> --control-port <control port>` running (`build.ps1` picks free ports) | the standalone viewer page in headless Edge: the demo at `/demo` (its fakes, with the CSP bypassed) and the real page at `/` from the real `viewer.py` over a scripted fake daemon, with the page's and the server's clocks frozen; each step's DOM, feeds, controls, focus, event listeners and requests must equal `tests\ui\viewer-golden.json`. After an intended change to the viewer page, run it with `--update` to rewrite the golden and commit it with the change. `--app <fake backend url>` adds the app's page (`tests\ui\fake_backend.py`) and `--compare <earlier out dir>` compares inline styles, element boxes, screenshots and the app's page with an earlier run |

After the payload is built, `-Test` also runs `python -P -E tests\build\check_payload.py` on the real
payload: the layout the runtime needs (and no `engine\tests`, `__pycache__` or `*.pyc`),
`engine\version.txt` against the csproj, the notices, the payload's own `python.exe` (its version, frida's
version and that frida comes from the payload, and that every engine `.py` compiles), and that the zip
holds exactly the folder's files with `payload.build` as the start of its SHA-256.

None of the suites starts the game. Live checks with the game (setup against a real install, New battle,
Restart, End, CtW, picture and sound, the Claude Code panel) are done by hand on a PC with the game.

## The engine and rondbg

The engine is rondbg. It began in `engine/` as a copy of rondbg 2.5.0 (plus numbered Talk messages and
`reply --to`) and went its own way on 2026-12-02. On 2026-12-09 (owner) it replaced rondbg in
`devtools/rondbg/`, so one module serves both:

- **The app** (`RVDBG_APP=1`, set by the host): everything under the host's state folder; the window
  serves the page. The payload copies `devtools\rondbg\` to `engine\` without `tests\`, `viewer\` or `dist\`.
- **rondbg on its own** (Claude Code's `rondbg` MCP server, `rondbg.py` on the command line): its state in
  `%LOCALAPPDATA%\rondbg\state` (`RVDBG_STATE` overrides), run folders in the RoN workspace's
  `decomp\ron-ee-6674863f\runs` when rondbg sits inside one (`RVDBG_RUNS` overrides; with `RVDBG_STATE`
  they stay in that state folder), and its own viewer page from `viewer\` (`view` opens it).

Both share the daemon mutex `Local\rvdbg-daemon` (the engine slot), so only one of them drives the game at a
time. The app takes the slot back (`devtools/rondbg/slot.py`, 2026-12-09): when a standalone rondbg holds it,
the app's engine asks it to shut down at program start if it is idle, and on Restart engine
(`RVDBG_TAKE_OVER=1`) even while it runs a game. Otherwise the engine exits with code 3 and an
`error: <sentence>` line on stderr, which the host shows in its engine banner. The
app-mode differences sit in few places (`devtools/rondbg/appmode.py` and call sites marked "# app mode").
`devtools/rondbg/UPSTREAM.md` keeps the copy's history.

### Hooks inside a function

Frida's object form, `Interceptor.attach(addr, {onEnter, onLeave})`, traps the return as well, even with
`onEnter` alone: it overwrites `[esp]` with its on-leave trampoline. On a function's first byte that is the
return address; anywhere else it is whatever the code keeps there. So a hook that is not on a function's
first byte takes the probe form, `Interceptor.attach(addr, function (args) {...})`, which leaves the stack
alone (no `onLeave`, no `this.returnAddress`). `trace`, `count` and `start --trace` choose it by themselves
for an address inside a function (`Daemon._inside_fn`, `Symbols.is_func_start`) and refuse `--ret` there;
`tests/test_hook_forms.py` checks the fixed addresses. The one fixed hook inside a function is the record
test at `Game::run+0x1AA`. From 0.4.0 to 0.7.8 it had the object form and overwrote the saved EDI there,
`Game::run_solo`'s `Game *`: in every run that forced the recording, a Conquer the World campaign's second
battle ran `Game::run` on Frida's own memory and crashed (found and fixed in 0.7.9, 2026-12-09).

## Wire play and Sight: how the pieces fit

The design is `docs/wire-play.md`; the engine facts behind it are in `docs/research/orders.md` (each
order's command byte, argument layout and `issue_*` address, the group, the 0x200-byte package, where
in the loop) and `docs/research/events-sight.md` (the sight tests, the hooks behind each event, the
debug-output writers, the script-function classes). The same facts are on the Engine Atlas.

A request from the agent goes: `Daemon.handle` -> `mode_of(op, args)` (`rules.MODE_TABLE`, only during a
match) -> refused with `rules.refusal`, or the op runs with the mode in `self._tl.mode`. Then:

| Piece | Python | In the game (`agent.js`) |
|---|---|---|
| The switches (Play: `wire`, `hybrid`, `lmh`; Matrix Vision: `insight` off, `engine` on) | `rules.py` (`PLAY_MODES`, `SIGHT_MODES`, `MODE_TABLE`, `refusal`, `by_hand`, `COMBINATIONS`, `CAPTIONS`), `daemon.py` (`mode_of`, `set_play_mode`, `set_sight`, `_tell_modes`, the `why` kept for Agent actions), `viewer.py` (`/api/playmode {mode}`, `/api/knowledge {sight}`); the window's copy of `CAPTIONS` in `ui/js/viewer-app/switches.js` (the two switches, checked by `test_ui_captions`) | the engine press behind `modal --press` (Deferred calls) |
| The RoN: Revived switch | `revived.py` (`state`, `set_on`, `edit_order`, `goodbye_lines`, `GOODBYE`), `daemon.py` (`revived_status`, `set_revived`, `_say_goodbye`, `_chat_command`), `viewer.py` (status `revived`, `/api/revived`); `docs/revived-switch.md` | the `chat` job (the goodbye in a match) |
| Orders | `orders.py` (`VERBS`, `SPECS`, `plan`, the reply lines, `GameWorld`), `PlayOps.op_order` and `op_army` in `play.py` | the `order` job, section `// ---- Orders` |
| Sight | `sight.py` (`check`, `sees`, `mark`), the `_filtered()` reads in `play.py`, `tiles.insight_view` | the `sees` job, section `// ---- Sight` |
| Matrix Vision off limits | `sightlimits.py` (checks), `sightlimits_data.py` (tables), `make_sightlimits_data.py` (generator) | the hooks' `owner` record and the debug-output `caller` |
| Events | `events.py` (config, filter, lines), `Daemon._events_sync` and `op_events` | section `// ---- Events`, `evPoll()` in `pump()`, rpc `eventsOn` / `eventsDrain` |
| Game text (notices, chat) | `gametext.py` (`Notices`, `notice_lines`, `chat_text`, `SYMBOLS`), `Daemon._gametext_sync`, `_on_gametext`, `op_notices`, `op_chat`; the `chat` inbox kind in `talk.py` | section `// ---- Game text`, rpc `gametextOn`, the `chat` job |
| Buttons (`options`, `can`, `order use`) | `buttons.py` (names, matching, lines), `PlayOps.op_options` / `op_can` / `_plan_use`, `orders.plan_use` and `USE_SPECS`; design `docs/buttons.md`, engine facts `docs/research/buttons.md` | the `options` job (`optionsQuery`: the local selection slot and the Options list saved, `SelectGroup::make_options`, both written back and compared), the order job's `leader` path (Market) |
| `sites`, `cities` | `tiles.py` (`site_candidates`, `rank_sites`, `mask_box`), `cityplan.py`, `PlayOps.op_sites` / `op_cities` | the `sites` job (`sitesQuery`, in the tile query section; `first_only` for cities) |
| Tech lines and names by age | `techlines.py` (`parse`, `cached`, `Techs.label` / `next_text` / `bases`: `Data\techrules.xml` and `alternatenames.xml`, the plugins' folders first), `PlayOps.tech_label`, `tech_next`, `_tech_by_shown`, `_TypeNames.tech_label` in `daemon.py` | the `researched` check (`LeaderData::has_tech`) in `orderCheck` and `queueCheck` |
| The game's data (`info`) | `gamedata.py` (`Data`, `describe`, `wonder_lines`, `Damage`, `cached`: `Data\unitrules.xml`, `buildingrules.xml`, `techrules.xml`, `help.xml`, `rules.xml`, the plugins' folders first), `helpnumbers.py` (which rules.xml constant fills each `$NUMBERn` of a help text, generated by root `decomp\ron-ee-6674863f\scripts\help_numbers.py` from `BuildTypeOut::set_parse_data`; `--check` compares), `PlayOps.op_info` / `_damage_table` (the damage table at `0x00C06AFC`, read once per run) / `_prices` (your price now: agent.js `costsQuery`, `TypeData::get_cost` as `orderCostStock` asks it) | none (a memory read; in a match one `costs` job) |
| Idle, working, groups, income, wait | `PlayOps._idle_citizens` (`units.idle_flags`: on the map, no order), `_add_working`, `op_group` / `_expand_ids`, `income_per_minute`, `Daemon._wait_seconds` | the `working` and `income` jobs (Orders section) |
| Starts | `battle.py` (`agent_options`, `quick_match`), `daemon.op_quick_match`, `gamekind.py` (the roll in the status row) | none |

Rules that hold across them:

- **Fail closed with Matrix Vision off.** A read the sight job did not answer is not seen; an unclassified script
  function, path, console command, hook class or log writer is refused or hidden. A new op needs a row
  in `MODE_TABLE` (`test_modes` fails otherwise), and a new filtered or limited op stays refused until it
  is added to `rules.FILTER_BUILT` or `LIMITS_BUILT`.
- **The same words for hidden and missing** (`orders.HIDDEN`), so a refusal tells nothing of the fog.
- **Orders write only their own Group buffer** and call the game's `issue_*`; never a script function or
  a memory write, and never the selection or the camera.
- **Call only named functions.** The jobs call a virtual slot only when it holds the function the map
  names (`sight.allowed_functions`, the cost and pay slots), else they answer null.

### The sight-limits table

`devtools/rondbg/sightlimits_data.py` holds hand-made tables plus a generated block: the 873 script functions with
their player, object and tile argument positions and their class. The block comes from
`docs/research/script-functions-sight.tsv`:

```
python -P -E devtools/rondbg/make_sightlimits_data.py           # rewrite the block between its markers
python -P -E devtools/rondbg/make_sightlimits_data.py --check   # exit 1 when the block is not current
```

Change the classification in the `.tsv` (its header says how it was made), never in the block; the
hand tables around the block (`SEEN_OBJECT_OK`, `OWN_ROOTS`, `LEADER_MEMBERS`, the console and log
lists) are edited in place, each with its reason. `test_sightlimits` fails when the block is stale.

## You play: how the pieces fit

Design `docs/you-play.md`, plan `docs/archive/plans/2026-12-07-you-play.md`.

- **Start.** `start`, `battle`, `quick_match`, `ctw` and `menu` take `player` (`agent` | `you`) and
  `recording`. A You start (`game.py`) keeps the person's `rise2.ini` (display, sound), writes only
  `rise.ini` (`AllowLogs=1`, `RecordGameDirectory` = the run's `recording\`, in the system code page:
  `game.ini_path`), runs the game visible, in front and not muted, without `-automation`, and asks
  `agent.js` for the You hooks (`cfg.you`). Afterwards `Backup` puts back only those two `rise.ini` keys
  (`save(keys=...)`, kept in the restore marker, so the crash path does the same) and leaves `rise2.ini`
  alone unless the start wrote it.
- **The gate.** While a You game runs, `Daemon.handle` refuses the agent everything outside
  `rules.YOU_ALLOWED` (reads, talk with the person, `mark`); `chat`, `options` and `can` are out (they
  speak from the person's seat or swap their selection for a moment), and `modal` only reads
  (`you_refusal(op, args)` refuses `press`). Trusted sources: `_source` `viewer` and `host`, and `hook`
  for `agent_event` only. The CLI sends no `_source`; the MCP adapter overwrites it with `mcp`. The
  mark key sends `viewer` with `via: "key"`.
- **The hooks** (`agent.js`, You section): the forced recording (the profile's `PREFS_RECORD_GAMES` bit set
  in memory at `Game::run`'s test `0x0058473A` by a probe-form hook, see Hooks inside a
  function, put back at the first `Game::loop`, and taken out around
  every `PlayerProfile::save`, `0x005D1340`, while forced), every command of the console seat
  (`CommandPackage::process`, `0x0094A700`, on leave: length, bytes, the group's types; camera and player
  speed, `YOU_SILENT` = `commands.SILENT`, are never sent),
  `Error::report` (`0x00A2E550`; the level is the sixth argument, `args[5]`), message boxes (since 0.5.0
  answered during a match; see Debug sessions below), and a 100 ms poll for the match, pause, speed, focus and an open game window in a
  match. End, Restart and a new start run `RecordGame::close` on `record_game` first (job
  `you_record_close`), as `Game::run` does at every match end: the window's close does not end a match,
  so the game is killed and its replay would stay plain.
- **The Recorder** (`devtools/rondbg/youplay.py`) writes `timeline.txt`, takes the screenshots (the capture ring
  of small JPEGs at 4 a second, the full-size shot of the next frame; a PNG too big for its 8 MiB slot is
  retried as JPEG), and writes `summary.txt` and the run's `run.json` fields at the end. The stock game's own
  warnings and script lines (`vanilla.py`, each with its evidence) go to `debug.txt` only, as `known vanilla`;
  add one only with proof that the unmodded game gives it (`docs/debug-sessions.md`). The game's
  messages reach it through a queue and its own thread (`Daemon._you_feed_loop`). Since 0.7.20 every
  message from the game is queued first: Frida's message thread, which also delivers every RPC reply, only
  puts it on `Game`'s queue (`Game._on_message`, `_on_detached`), and the `game messages` worker handles them
  in order (`Game._message_loop`). Before, the handlers ran on Frida's thread, and one that waited there hung
  every call to the game while the game ran on (run 2026-12-10-010: a notice's handler, `Recorder.after_notice`,
  waited for the Recorder's lock, which the tick held across the status line's calls to the game). Never hold
  a lock across a call to the game when a message handler takes that lock; a reader of the events the game
  has just sent calls `Game.drain()` first. The daemon's 1 s tick also drains the event ring into the timeline (the person's events as
  Matrix Vision off shows them). The agent's `events` drains the same ring, and what it takes reaches the
  timeline as well (`Daemon._events_timeline`; before 0.7.10 an entry the agent drained first, such as an
  age-up, never reached it). The Recorder also tails the plugin logs once a second and hands each new line
  to `plugin_line`: RON Revived's `ally request:` lines go to `allyask.Book` (`docs/ally-requests.md`). That
  runs under the Recorder's lock, so a new request is only queued there; the Recorder's `after_tick`
  (`Daemon._ally_tick`, outside the lock) posts it with the facts it reads and watches the mod's request panel
  (`allypanel.py`), which `diplomacy help|refuse` press.
- **The agent session's model and tokens** (`agentuse.py`, app mode): the session's hooks (`SessionStart`,
  `Notification`) run `agent-event --stdin`, which passes the hook's `transcript_path` and `session_id`; the
  engine keeps them in `<state>\agent-session.json` and a thread reads the transcript and its
  `subagents\*.jsonl` every 1.5 s (each reply once, by `message.id`; `<synthetic>` lines left out; replies whose
  `timestamp` is before the program's start left out: the host passes it as `RVDBG_PROGRAM_STARTED`, Unix
  seconds, the same for every engine start, else the engine's own start). The viewer's
  status carries `agent_usage`; `agent.js` `setUsage` shows it in the panel's head. The hook prints nothing and
  exits 0 even with the engine down: `SessionStart` adds what it prints to the agent's context.
- **Commands** (`devtools/rondbg/commands.py`, names `devtools/rondbg/command_names.py`): the interface sends
  `process_camera` every frame and `process_player_speed` every 8 frames by itself; both are silent.
  `tests/fixtures/you-commands-2026-12-07.jsonl` is a real stream (`test_real_packages_decode`).
- **Capture cost**, measured live at 3840x2160 (2026-12-07): 3 µs per copied frame on the game's thread,
  31 ms per JPEG on the capture thread at the ring's 4 a second; a 4K ring frame is about 560 KB, so a
  trigger writes about 11 MB. A 4K PNG does not fit the 8 MiB slot: the capture DLL (version 4) answers
  such a shot with `png_size` 0 and goes on (version 3 stopped all capture).
- **Live checks** run the engine alone with the dev gate off, so the builder can drive a You game:
  `RVDBG_STATE=<scratch> RON_DIR=<game> RVDBG_YOU_DEV=1 python -P -E devtools/rondbg/rondbg.py start --autostart
  --you`. `RVDBG_YOU_DEV=1` lifts the You gate for the CLI; never set it in the app. After changing engine
  code, `shutdown` before the next start: any command (`restore` included) starts a daemon on the code
  of that moment.

## Debug sessions: how the pieces fit

Design `docs/debug-sessions.md` (its "As built" section lists where the build differs), plan
`docs/archive/plans/2026-12-08-debug-sessions.md`.

- **Every start** passes `steam` (default `True`; `--no-steam` in the CLI, `steam` on the MCP start tools,
  `body.steam` from the window) and `recording`; the online start forces Steam. `agent.js early` watches
  `SteamAPI_Init`'s return (`steamInit` in `status`), and `run.json` gets `steam_signed_in`. The You hooks
  install for every player (`cfg.you`), and `_you_begin` starts a `youplay.Recorder(player='agent'|'you')`
  after every start. The You gate (`you_playing`, `rules.YOU_ALLOWED`) still keys on `player == 'you'`.
- **New modules:**

| Module | What |
|---|---|
| `devtools/rondbg/incident.py` | `KINDS`, `key()` (kind, text without digits, where), `Book` (new or repeat, the caps: 20 incidents, 500 MB of dumps, 2 GB free), `Incident` (`files` states, `incident.txt` rewritten on each change, `report_stack`, the guess line) |
| `devtools/rondbg/installed.py` | `installed.txt`: `read_mod_status` (UTF-16 `mods\mod-status.txt`), `workshop_items` (Steam's `workshop\content\287450\`), `plugins` (each DLL, `load-order.txt` place, loaded or why not, from the loader's log), `versions`, `text`, `modlist_layout` (the `ModManager` / `ModPackage` offsets from `rise.pdb`) |
| `devtools/rondbg/matchinfo.py` | `match.txt`: Match, Setup (every option, named by `battle.RULES`) and Players (who controls each seat); `failure(reason)` |
| `devtools/rondbg/dumptext.py` | `dump.txt`: `Namer` (rise_z.map and the companion maps, `module!Func+0xN`), `find_objects`, `scan_frames` (fuzzy stack for a crashed thread), `compose` (Stack at the report, Exception, Threads, Plugin frames, Objects, Game state, Modules), `file_facts` |
| `devtools/rondbg/dumpwriter.py` | `game.dmp` from outside the game: `write(pid, path, crash=, extra=)` (`MiniDumpWriteDump`, type `0x1160`; the 32-bit exception record read and passed as a 64-bit copy with `ClientPointers=FALSE`), `native_threads`, `native_modules`, `Reader` |
| `devtools/rondbg/playcheck.py`, `playcheckops.py` | the play check (`docs/play-check.md`): `playcheck.checks(world)` (rules C1-C5, pure), `Tracker` (every `CHECK_S` = 120 game s, buildings named once, reminders in turn), `report_lines`; `PlayCheckOps` (Daemon mixin) reads the world (`_site_world`, `_own_buildings` with BuildData::city, `_units_of`, `_idle_flags`, `tiles.goods_list`), serves `op_playcheck` and adds `_play_check_lines` to agent replies after the board digest; `_caravan_max` (the HUD's Caravan maximum, a thiscall `call` job), `_play_check_feed` (each block to the viewer's feed as a `play_check` action from `engine`, `ui/js/viewer-app/messages.js` `addCheck`), `_play_check_remind` / `_play_check_answer` (the block waits for `reply --check`) |
| `devtools/rondbg/aftermatch.py` | the after-battle report (`docs/aftermatch.md`): `Collector` (score samples from `play.players` rows, event counts and moments, notices; `me` names our seat), `report`, `verdict`, `text`; written by the Recorder (`_after_report`: `aftermatch.json`/`.txt`, `on_after`), read every 3 s by `Daemon._after_read`, sent as the `aftermatch` event and `GET /api/aftermatch`, shown by `ui/js/viewer-app/after-battle.js` |

- **Severe path.** The Recorder's `_severe()` opens the incident (`Book.open`), writes the `severe` line
  and the shot, then on its worker thread: the `[Debugger]` line (`post_line`), RON Revived's crash files,
  `match.txt` (`Daemon.match_text`), `installed.txt` (`Daemon.installed_text`, which reads the game's mod
  list through rpc `modlist` at `TheModManager` `0x00ED6760`), `match-log.txt`, then
  `Daemon._on_severe` -> `_dump` (rpc `threads()` within 2 s, else threads read from outside) ->
  `_tell_severe` (the `severe` inbox kind in `talk.py`; not sent past the cap). Callbacks never run on
  Frida's message thread or under the Recorder's lock.
- **The game's link** (`devtools/rondbg/rpclink.py`, 0.7.20). `Game.rpc` is `rpclink.Calls` around the
  script's exports: every call is timed. A call still unanswered `GRACE_S` (15 s) after it was due (a job's
  deadline, else at once), while no call at all was answered for 15 s, marks the link dead
  (`Game._link_watch`, every 2 s). Then, once: `hang-<time>.txt` in the run folder (every thread's stack,
  `rpclink.dump_lines`), a `hang:` line in the host's log, a `link-dead` event and a `hang` line in the action
  feed (`Daemon._on_link`). While dead, new calls fail at once with `LinkDead` (the op's error says End
  stops the game), `status` names the game without calling it, the window keeps the last game status marked
  `link_dead` (so End game stays enabled) and its corner says "Game not answering for N s: press End game",
  and `Game.stop` end-tasks the game at once and restores the settings (the person's wish, 2026-12-10). A probe
  every 10 s (and any late reply) brings the link back. `Game.stop`'s own calls are bounded
  (`_you_close_recording` 8 s, `_detach` 5 s), so End also works in the 15 s before the link is found dead.
- **The quit guard.** `agent.js quitGuard()` replaces `SteamAuthentication::CancelSteamAuthTicket` (symbol
  `cancel_ticket`) after its first 20 bytes match the stock code, and skips the cancel when Steam's user interface
  is null (Steam did not start): the stock exit crashed there (`docs/debug-sessions.md` "The quit crash"). `status()`
  reports `quitGuard: {on, skipped}`.
- **The crash catch.** `agent.js crashCatch()` hooks `kernelbase!UnhandledExceptionFilter` and sends
  `crash-filter`; the faulting thread waits on `recv('crash-dumped-<id>')`, a type of its own per id
  (`game.crash_reply`), so concurrent crashes never take each other's reply. `Game._on_message`
  routes it to `Daemon._on_crash_filter`, which returns at once; a worker dumps, and a 10 s timer
  (`CRASH_REPLY_S`) releases the thread if the dump is late. The `detached` that follows counts into the
  same incident. Before the Recorder exists, `_crash_incident` opens the incident in the session's Book
  (`Daemon._session_book`, marked `early`); `_you_begin` makes the Recorder with that Book and calls
  `Recorder.adopt_early`. RON Revived's crash files within `REVIVED_JOIN_S` (60 s) of a crash incident are
  copied into its `revived-crash\`; `Recorder.finish` checks the crash folder once more.
- **Past the cap.** `Book.open` sets `inc.capped` (`may_dump`'s reason) on an incident opened past a cap:
  `incident.txt` only. `Recorder._severe` then takes no shot and `_incident_files` reads nothing;
  `Daemon._dump` returns at once (no `threads()`); `_tell_severe` keys on `inc.n` against `max_incidents`.
- **The stack at a report.** `youReportStack(ctx)` in the `Error::report` hook (level >= 2, once per distinct
  report per session: `youWantsStack`, a set of level, call site and text without numbers, at most
  `YOU_STACKS`) sends the registers and an ACCURATE backtrace; it lands in `inc.report_stack` and
  `dump.txt`'s first section.
- **Freeze and multiplayer.** The freeze rule needs a drawn match, the window active, no pause, no game
  window and not waiting; `youWaiting()` reads `CommandManager::message_set` (`0x00EA5148`, cfg
  `waitFlag`) in multiplayer. `Daemon.debug_mode()` gives `single` or `multiplayer`; in `multiplayer`
  `rules.debug_call_refusal` allows only `dbgline` (`MP_DEBUG_CALLS`) through `Daemon._plan_call`. Every
  player's commands are logged there (`CommandPackage::process` only reads).
- **Message-log lines.** `youplay.LineGate` (same text once per 30 s, any line once per 2 s, the rest
  folded into `(+N more, see the timeline)`, 120 characters) -> `Daemon._post_line` -> rpc `dbgline`
  (queue only, 10 lines, 10 s) -> `dbglineDrain()` in the `Game::loop` hook: an owned `String`, then
  `MessageWin::add_simple_message` (`0x007E9A50`, duration `-3`, ping `0`). `gametext.is_ours` keeps our
  lines out of `GAME NOTICE`s.
- **Message boxes.** `MessageBoxTimeoutW` and `MessageBoxIndirectW/A` are replaced once (`boxHooks`).
  `boxHidden()` (headless, or a match playing) answers `POPUP_ANSWER[type & 0xF]`; otherwise the original
  runs through a `NativeFunction` and the `popup` event says `shown`.
- **The window.** `debug_status` (op and viewer snapshot `debug`), `/api/mark` `{"severe": true}`,
  `MarkKeyService`'s second hot key (`0x5253`), `/host/open` `what: "incident"` (`IncidentFolderProblem`:
  `<run>\incidents\<name>` inside the runs folder, no reparse point).
- **New tests:** `test_incident`, `test_installed` (fixtures in `devtools/rondbg/tests/fixtures/installed/`, UTF-16,
  binary to git), `test_matchinfo`, `test_dumptext`, `test_dumpwriter`, `test_crash`, `test_gamelines`;
  additions in `test_youplay`, `test_you_start`, `test_talk` (the `severe` kind, `debug_status`),
  `test_modes` (the multiplayer gate), `test_viewer`; host `MarkKeyTests`, `HostApiTests`; `ui-check.mjs`
  (the debug status, its card, Severe mark, the Debug sessions settings); `tests/agent/test_pack.py` (the
  `guess.md` write rule, `rules/incident.md`).

### Checking a game.dmp by hand

WinDbg, or `cdbX64.exe -z <incident folder>\game.dmp`:

```
.sympath <game>\sbl
.effmach x86
.reload
~*k                                  every thread (x86 view)
.exr 0xRECORD ; .cxr 0xCONTEXT ; k   at a crash: dump.txt's header prints these addresses
```

In cdb, `.effmach` swallows a following `;`, so put each command on its own line (`-cf file`). Without
`.effmach x86` the stacks are WOW64's (`wow64cpu!CpupSyscallStub`). `.ecxr` gives the AMD64 copy of the
registers, right for the code, address and registers, but `k` from it is not the x86 stack: use `.cxr`
as above. The stack should match `dump.txt`'s faulting thread.

## Notices

Every third-party part that ships, in the exe or the payload, needs a line in `NOTICE.md` (version,
licence, where it sits, source) and its full licence text in `notices\`. The `notices\` folder ships in
the payload. When a part's version changes, check whether its licence file changed with it.

## Text files

All text files are CRLF (`.gitattributes`: `* text=auto eol=crlf`). Convert files that an editor or a
tool wrote with LF before you commit.

## Why the code is like this

Background that is longer than a comment, one subsection per area, each fact with the file and name it
explains.

### UI

- `severeKeyFor` (`ui/js/settings.js`): the page's copy of the host's `MarkKey.SevereFallback` rule. Settings
  saved before the severe mark key existed can hold Ctrl+Shift+F10, the severe key's default, as the mark key.
  That mark key stays, and the severe mark key's default moves to Ctrl+Shift+F11; a stored severe key is never
  moved. `tests/ui/checks/you-playing.mjs` checks the three cases.
