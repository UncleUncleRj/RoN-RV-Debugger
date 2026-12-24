# Developers

How to build RoN-RV-Debugger, run it from the repository, test it, and bring rondbg changes into the
engine. The design is in `docs/design.md`; `README.md` is the short start for the people who
get the exe, and `docs/manual.md` is their full manual: a new feature's details go in the manual, and the
README stays short.

## The repository

| Folder | What |
|---|---|
| `src/RoNRVDebugger/` | the C# host: the window (WebView2), the loopback server, the engine process, the terminal (ConPTY), setup |
| `ui/` | the window's page (HTML, CSS, JavaScript; `vendor/xterm/`). Its game side is `ui/js/view.js` with `ui/js/viewer-app/`, on the viewer core `ui/js/viewer-core/`. `rondbg view` shows the same page in a browser ("The page in a browser" below) |
| `devtools/rondbg/` | the engine, which is rondbg: one module for the app (installed as `engine\`) and for rondbg run on its own (Python, Frida with its script in `hooks/`, the capture DLL's source in `capture/`) |
| `devtools/unit-stress/`, `devtools/game-mirror/` | developer tools that drive rondbg: unit-ceiling stress runs, a copy of the game folder |
| `agent/` | the template for the agent's workspace (CLAUDE.md, notes, skills, agents, settings) |
| `tools/payload.py` | assembles the payload that the exe carries |
| `tools/pull_lessons.py` | pulls the lessons and tips written in the agent's workspace into `agent/ronplay.md` (below) |
| `notices/`, `NOTICE.md` | the third-party licences |
| `tests/` | host tests (`RoNRVDebugger.Tests`), UI checks (`ui`), agent pack tests (`agent`), build tests (`build`) |

The version is set in one place, `<Version>` in `src/RoNRVDebugger/RoNRVDebugger.csproj`. The payload
build writes it to `engine\version.txt`, and the host passes it to the engine as `RVDBG_VERSION`.
Every build handed out gets a new version: raise at least the patch number
(`0.7.0` to `0.7.1`) before building, even for a small change, so the exe's folder in `dist\` and the host log
show which build runs.

## Tools you need

- **Windows 10 or 11, x64.**
- **.NET 10 SDK** (10.0.404 or later 10.0 SDKs).
- **Python 3.14 with pip.** Every script runs with `python -P -E`, never `-I`: `-I` hides the user-site
  packages that dev mode relies on.
- **frida 17.27.4** for dev mode, which runs the engine with the Python on PATH:
  `python -m pip install --user frida==17.27.4`. The build itself downloads its own copy.
- **Code Mode's dependencies** for dev mode and the engine's tests: `python -P -E tools\codemode_deps.py` puts
  mini-racer 0.14.1 (V8) into `devtools\rondbg\vendor\site\` and the TypeScript 5.9.3 compiler at
  `devtools\rondbg\vendor\typescript.js` (git-ignored; the same pinned files as the payload, nothing installed
  into your Python). `codedeps.py` finds them there. Without them `run_code` and `api_reference` say so in one
  line, the MCP server lists the classic tools, and the sandbox tests are skipped.
- **zig**, through the `ziglang` package (`python -m pip install --user ziglang`), for the 32-bit capture
  DLL.
- **Microsoft Edge** and **Node 18 or later** for the UI checks (no npm packages).
- **Network** on the first build: python.org for Python's embeddable package, PyPI for the frida and
  mini-racer wheels and the npm registry for TypeScript. All are kept in `.cache\` afterwards.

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
5. The exe is copied to `dist\<version>\RoN-Debugger.exe`.
6. The exe's size, the payload's size and the build id are printed.

`-Python` names the Python that runs the scripts and the engine tests (default `python` from PATH).

Without `PayloadZip` (`dotnet build`, `dotnet run`, the tests) the exe carries no payload and starts
only with `--dev`.

After a build, check the exe itself (it opens its window for a moment and starts no game):

```
dist\<version>\RoN-Debugger.exe --verify-host --home <an empty scratch folder>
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
| `build\viewer-check\` | the browser page check's screenshots |
| `dist\<version>\RoN-Debugger.exe` | the program |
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
                              [--python-zip FILE] [--frida-wheel FILE]
                              [--mini-racer-wheel FILE] [--typescript-tgz FILE] [--no-verify]
```

- `--root`: the repository root (default: the folder above `tools\`).
- `--out`: the payload folder (default `<root>\build\payload`). It is emptied first; the script refuses
  a folder that holds anything other than an earlier payload.
- `--zip`: also writes this zip and, beside it, `<zip stem>.build`. The zip is deterministic: entries
  sorted by path, one fixed time (1980-01-01) and attribute, so the same inputs give the same bytes and
  the same build id.
- `--cache`: where the downloads are kept (default `<root>\.cache`).
- `--version`: the version for `engine\version.txt` (default: `<Version>` from the csproj).
- `--python-zip`, `--frida-wheel`, `--mini-racer-wheel`, `--typescript-tgz`: use these files instead of
  downloading them.
- `--no-verify`: skip the SHA-256 checks. For tests only; it prints a warning.

What goes in:

- `python\`: Python 3.14.8's Windows embeddable package, with `Lib\site-packages` added to
  `python314._pth` and frida 17.27.4 and mini-racer 0.14.1 extracted there (their `.dist-info` is left out;
  their licences go to `notices\`).
- `engine\` without `tests\`, `__pycache__\` and `*.pyc`; from `capture\` only
  `build\rondbg_cap.dll` (the script stops if it is missing); plus `version.txt` and
  `vendor\typescript.js`, the TypeScript compiler from the npm package (its licence to `notices\`), and
  `vendor\atlas-index.json`, the Engine Atlas's index that `atlas.py` reads when the public Atlas cannot be
  reached. The script builds it with `atlas.py` itself: from `--atlas-pages DIR`, else a sibling checkout
  (`<root>\..\RoN-Engine-Atlas\deploy\re`), else the public Atlas (fetched, kept in `--cache` for a day);
  `--atlas-index FILE` ships a ready one. It holds only what the engine reads (no fetch time or page stamps).
  It is generated, never committed (`devtools\rondbg\vendor\` is git-ignored): the Atlas changes between
  builds, and a committed copy would go stale without anything noticing.
- `ui\`, `agent\` (dot-folders included) and `notices\`.

The Python zip, the two wheels and the TypeScript tarball are pinned by SHA-256 in the script, and a file that does not match
is refused, whether it was downloaded, cached or given. To move to a new version, change the version and
the pin together, and take the new hash from the published value (python.org's release page or
`https://www.python.org/api/v2/downloads/release_file/`, field `sha256_sum`; PyPI's
`https://pypi.org/pypi/frida/<version>/json`, `digests.sha256`, and the same for `mini-racer`; for TypeScript, which npm publishes only as
`dist.integrity` (SHA-512) at `https://registry.npmjs.org/typescript/<version>`, the SHA-256 of the tarball
once it matches that), then check it against your download.
Update `NOTICE.md` and the pins in `tests/build/test_payload.py` too.

## Releasing

A release is tagged `v<version>` (the csproj's `<Version>`) and has the one asset `RoN-Debugger.exe`, the file
from `dist\<version>\`. Without that exact name no copy updates itself: the program only links to the release
page. A draft or pre-release is never offered. GitHub computes the asset's SHA-256, which the program checks.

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
The stylesheet `ui\styles.css` is a hub of `@import` lines over `ui\css\*.css`. The order of the imports is the
cascade order, so `overrides.css` and `standalone.css` stay last; `ui\fonts.css` sits in
`ui\`, not `ui\css\`, so that its `url("fonts/...")` resolves to `ui\fonts\`.

### The page in a browser

`rondbg view` opens the app's own interface in a browser: there is one interface, so a change to `ui/` reaches
both. The engine serves the files of `ui/` (`devtools/rondbg/apppage.py`), with `index.html` in the mode
`standalone`, and answers the few host routes the page needs without the program
(`devtools/rondbg/hostroutes.py`: what it is, the page's choices, opening its folders). What needs the program
carries `data-app-only` in `index.html` and is hidden there (`ui/css/standalone.css`): Claude Code's terminal, the
setup, updates, the mark keys and the program's settings. What only the browser has carries `data-browser-only`. An
open tab reloads by itself when a file of `ui/` changes. A new control that calls a `/host/*` route needs one of the
two: the route in `hostroutes.py`, or `data-app-only`.

## The person's lessons

What the person teaches the agent in a match (Talk box messages starting `learn`, `correction`, `remember` or
`from now on`), and the agent's own `symptom -> fix` tips, land in the workspace's `ronplay.md`. They are dev notes:
pull them into `agent/ronplay.md` before a build, so the build ships them:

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
| engine | `python -P -E tools\ptest.py .` | the copied rondbg tests plus app mode, setup-check, talk and viewer changes, and Wire play: the switches (`test_modes`: three Play positions, Matrix Vision on and off), orders, sight, the limits for Matrix Vision off, events, `can`, game text and chat, buttons (`options`, `order use`), `sites`, `cities`, groups, idle and
working counts, merged events, income per minute and `wait seconds`, You play, and debug sessions (incidents, dumps, the crash catch, `installed.txt`, `match.txt`, the message-log lines) (1248 tests; some run parts of `hooks/` in Node on fake memory, and are skipped when Node is not on PATH; `test_dumpwriter` and `test_crash` start a 32-bit `SysWOW64\cmd.exe` to dump) |
| agent | `python -P -E tests\agent\test_pack.py` | the workspace template: files, sizes, tool names, no machine-specific text |
| handbook | `python -P -E tests\agent\test_strategy.py` | `agent/strategy.md`: every nation, one Grep = one whole section, the sections the guides name |
| build | `python -P -E tests\build\test_payload.py` | the payload script, with fake inputs and no downloads |
| pull | `python -P -E tests\build\test_pull_lessons.py` | the lessons pull and the shared merge cases (`notes_merge_cases.json`, which the host's `NotesMergeTests` run too) |
| host | `dotnet test tests\RoNRVDebugger.Tests` | settings, guard, single instance, runtime and unpacking, engine process, Claude Code launch, workspace writer, the mark and severe mark hot keys, the host routes (`/host/open` incident guard included) |
| UI | `node tests\ui\ui-check.mjs http://127.0.0.1:<port> build\ui-check` with `tests\ui\fake_backend.py --port <port>` running (`build.ps1` picks a free port) | headless Edge loads every screen and saves screenshots at 1600 and 1100 px; it checks where the regions sit (the panel under the game viewer, beside the setup; the side's share of the width; the picture in the middle of its box), the panel (tabs, ``Ctrl+` ``, maximize, its top edge) and the Guide (a frame per region, no tag over another) |
| viewer | `node tests\ui\viewer-check.mjs http://127.0.0.1:<port> build\viewer-check --control http://127.0.0.1:<control port>` with `tests\ui\viewer_backend.py --port <port> --control-port <control port>` running (`build.ps1` picks free ports) | the page in a browser, in headless Edge, from the real `viewer.py` over a scripted fake daemon: the program's parts are gone, everything else is there and works (a match, Talk to Agent, Game output, Settings, New battle, theater mode), the choices are kept, an open tab reloads, and no console error |

`tools\ptest.py` runs the engine suite in six worker processes, in about 1.5 minutes instead of 3.5: each process
pays the first symbol load (about 12 s) once, and the five start tests that wait out timeouts run beside the rest.
`-p PATTERN` narrows it to some test files and `--expect N` fails unless exactly N tests ran. The serial run is
`cd devtools\rondbg; python -P -E -m unittest discover -s tests`.

After the payload is built, `-Test` also runs `python -P -E tests\build\check_payload.py` on the real
payload: the layout the runtime needs (and no `engine\tests`, `__pycache__` or `*.pyc`),
`engine\version.txt` against the csproj, the notices, the payload's own `python.exe` (its version, frida's
version and that frida comes from the payload, and that every engine `.py` compiles), that
`engine\vendor\atlas-index.json` parses with more than 800 script functions, and that the zip
holds exactly the folder's files with `payload.build` as the start of its SHA-256.

None of the suites starts the game. Live checks with the game (setup against a real install, New battle,
Restart, End, CtW, picture and sound, the Claude Code panel) are done by hand on a PC with the game.

## The engine and rondbg

The engine is rondbg: one module in `devtools/rondbg/` serves both:

- **The app** (`RVDBG_APP=1`, set by the host): everything under the host's state folder; the window
  serves the page. The payload copies `devtools\rondbg\` to `engine\` without `tests\` or `dist\`.
- **rondbg on its own** (Claude Code's `rondbg` MCP server, `rondbg.py` on the command line): its state in
  `%LOCALAPPDATA%\rondbg\state` (`RVDBG_STATE` overrides), run folders in the RoN workspace's
  `decomp\ron-ee-6674863f\runs` when rondbg sits inside one (`RVDBG_RUNS` overrides; with `RVDBG_STATE`
  they stay in that state folder), and the page from `ui\` (`view` opens it in a browser).

Both share the daemon mutex `Local\rvdbg-daemon` (the engine slot), so only one of them drives the game at a
time. The app takes the slot back (`devtools/rondbg/slot.py`): when a standalone rondbg holds it,
the app's engine asks it to shut down at program start if it is idle, and on Restart engine
(`RVDBG_TAKE_OVER=1`) even while it runs a game. Otherwise the engine exits with code 3 and an
`error: <sentence>` line on stderr, which the host shows in its engine banner. The
app-mode differences sit in few places (`devtools/rondbg/appmode.py` and call sites marked "# app mode").
`devtools/rondbg/UPSTREAM.md` keeps the copy's history.

### Code Mode and the classic tools

The MCP server lists six tools (`api_reference`, `run_code`, `plan`, `look`, `reply`, `status`); every other tool of
`mcp_tools.TOOLS` is a function of the TypeScript API (`codeapi.py`), and a tool added to the table appears there
with no other change, in the namespace `codeapi.NAMESPACES` gives it (a test fails until it has one).
`run_code` is the engine's op (`codeops.py`, the sandbox `sandbox.py`); `rondbg run FILE.ts [--timeout MS]` runs a
program from the command line and `rondbg api-reference` prints the reference (`--name` one function in full, `--guide` and `--find` read the guides). The design is
`docs/code-mode.md`.

`RVDBG_TOOLS=player` lists the same six tools, with the same arguments, in fewer words: a player reads its listing again
on every reply. `mcp_tools.PLAYER_TEXT` holds the short texts beside the tools' own, `plantool.description(short=True)`
that of `plan`, whose rules and rarer verbs `api_reference({name: "plan"})` gives in every toolset;
`mcp_server.PLAYER_INSTRUCTIONS` is the server's short introduction. `test_mcp.PlayerListingTest` holds the caps (5,500 and
300 characters). Without Code Mode's dependencies the classic tools are listed here too.

`RVDBG_TOOLS=classic` makes the MCP server list every tool by itself instead. The app sets it from the `agentTools`
setting (`code` or `classic`) through the workspace's `.mcp.json`; the server also falls back to the classic
tools, with one line on stderr, when Code Mode's dependencies are missing (`codedeps.status()`).

### Hooks inside a function

Frida's object form, `Interceptor.attach(addr, {onEnter, onLeave})`, traps the return as well, even with
`onEnter` alone: it overwrites `[esp]` with its on-leave trampoline. On a function's first byte that is the
return address; anywhere else it is whatever the code keeps there. So a hook that is not on a function's
first byte takes the probe form, `Interceptor.attach(addr, function (args) {...})`, which leaves the stack
alone (no `onLeave`, no `this.returnAddress`). `trace`, `count` and `start --trace` choose it by themselves
for an address inside a function (`HookOps._inside_fn`, `Symbols.is_func_start`) and refuse `--ret` there;
`tests/test_hook_forms.py` checks the fixed addresses. `probe` always takes the probe form; `--time` needs the
object form's `onLeave`, so it is refused inside a function.

### Timed hooks and probes

`count` / `trace` with `time` start the clock (`hooks/probes.js` `clock`: QueryPerformanceCounter through a
NativeFunction with `scheduling: 'exclusive'`, so no other thread's callback runs between its write and the read)
as the last thing in `onEnter` and read it first in `onLeave`; the start sits on Frida's per-call `this`, so nested
and recursive calls each get their own. `addTime` keeps calls, total, min, max, the slowest k (with frame, caller,
the ecx and arguments read at the call) and up to 20,000 durations (then a uniform sample) for the median;
`rpc hooktimes(id)` hands them out and `hooktimes.py` summarizes. A clock stub written with X86Writer into
allocated memory crashed the game at its first timed call, so the clock is a plain NativeFunction. `probe` sends the
reads `probereads.py` parsed as a small tree (`{reg}` or `{mem, off, size}`) that `readExpr` evaluates on the
probe's CPU context; an unreadable address gives null. `tests/test_hook_timing.py` runs `addTime` and `readExpr`
under node. The one fixed hook inside a function is the record
test at `Game::run+0x1AA`, and it takes the probe form: the object form would overwrite the saved EDI there,
`Game::run_solo`'s `Game *`, and in a run that forces the recording a Conquer the World campaign's second battle
would then run `Game::run` on Frida's own memory and crash.

## Wire play and Sight: how the pieces fit

The design is `docs/wire-play.md`; the engine facts behind it are in `docs/research/orders.md` (each
order's command byte, argument layout and `issue_*` address, the group, the 0x200-byte package, where
in the loop) and `docs/research/events-sight.md` (the sight tests, the hooks behind each event, the
debug-output writers, the script-function classes). The same facts are on the Engine Atlas.

A request from the agent goes: `Daemon.handle` -> `mode_of(op, args)` (`rules.MODE_TABLE`, only during a
match) -> refused with `rules.refusal`, or the op runs with the mode in `self._tl.mode`. Then:

| Piece | Python | In the game (`hooks/`) |
|---|---|---|
| The switches (Play: `wire`, `hybrid`, `lmh`; Matrix Vision: `insight` off, `engine` on) | `rules.py` (`PLAY_MODES`, `SIGHT_MODES`, `MODE_TABLE`, `refusal`, `by_hand`, `COMBINATIONS`, `CAPTIONS`), `switchops.py` (`mode_of`, `set_play_mode`, `set_sight`, `_tell_modes`), `daemon.py` (`handle`: the `why` kept for Agent actions), `viewer.py` (`/api/playmode {mode}`, `/api/knowledge {sight}`); the window's copy of `CAPTIONS` in `ui/js/viewer-app/switches.js` (the two switches, checked by `test_ui_captions`) | the engine press behind `modal --press` (`deferred-calls.js`) |
| The RoN: Revived switch | `revived.py` (`state`, `set_on`, `edit_order`, `goodbye_lines`, `GOODBYE`), `controlops.py` (`revived_status`, `set_revived`, `_say_goodbye`), `talkops.py` (`_chat_command`), `viewer.py` (status `revived`, `/api/revived`); `docs/revived-switch.md` | the `chat` job (the goodbye in a match) |
| Orders | `orders.py` (`plan`, `plan_use`, `plan_endless`; the tool's public module) and its parts: `ordertables.py` (addresses, offsets, enums, `VERBS`, `SPECS`, `USE_SPECS`, `job_args`), `orderwords.py` (`refusal`, `queue_why`, costs in text), `ordertargets.py` (ids, tiles, targets and types checked as a click checks them), `orderoutcome.py` (the reply lines: `sent_line`, `outcome_line`, `state_outcome`), `orderworld.py` (`GameWorld`); `OrderOps.op_order` and `op_army` in `orderops.py` | the `order` job, `orders.js` |
| The Conquer the World map (`campaign`) | `campaign.py` (`CampaignOps.op_campaign`, `FUNCS`, `find_control`; the public module) and its parts: `campaignmap.py` (the map's layout, `read_view`, `map_up`, `phase`), `campaignplan.py` (`plan`, `VERBS`, the `find_*` lookups), `campaigntext.py` (`view_lines`, `map_lines`, `result_lines`, `filtered_view`) | the deferred calls, `campaign.js`, `deferred-calls.js` |
| Sight | `sight.py` (`check`, `sees`, `mark`), `SightOps._filtered()` (`sightops.py`) and its reads in the op mixins, `tiles.insight_view` | the `sees` job, `sight.js` |
| Matrix Vision off limits | `sightlimits.py` (checks), `sightlimits_data.py` (tables), `make_sightlimits_data.py` (generator) | the hooks' `owner` record and the debug-output `caller` |
| Events | `events.py` (config, filter, lines), `EventOps._events_sync` and `op_events` | `events.js`, `evPoll()` in `pump()`, rpc `eventsOn` / `eventsDrain` |
| Game text (notices, chat) | `gametext.py` (`Notices`, `notice_lines`, `chat_text`, `SYMBOLS`), `TalkOps._gametext_sync`, `_on_gametext`, `op_notices`, `op_chat`; the `chat` inbox kind in `talk.py` | `game-text.js`, rpc `gametextOn`, the `chat` job |
| Buttons (`options`, `can`, `order use`) | `buttons.py` (names, matching, lines), `ButtonOps.op_options` / `op_can` (`buttonops.py`), `OrderOps._plan_use`, `orders.plan_use` and `USE_SPECS` (`ordertables.py`); design `docs/buttons.md`, engine facts `docs/research/buttons.md` | the `options` job (`buttons.js` `optionsQuery`: the local selection slot and the Options list saved, `SelectGroup::make_options`, both written back and compared), the order job's `leader` path (Market) |
| `sites`, `cities` | `tiles.py` (`site_candidates`, `rank_sites`, `mask_box`), `cityplan.py`, `MapOps.op_sites` / `op_cities` (`mapops.py`); for a new city `CitySiteOps` (`citysiteops.py`) and `cityspots.py` | the `sites` job (`sitesQuery`, in `tiles.js`; `first_only` for cities) |
| Tech lines and names by age | `techlines.py` (`parse`, `cached`, `Techs.label` / `next_text` / `bases`: `Data\techrules.xml` and `alternatenames.xml`, the plugins' folders first), `TypeOps.tech_label`, `tech_next`, `_tech_by_shown`, `line_level` (`typeops.py`), what a player lacks for a type: `NeedOps` (`needops.py`: `LeaderData::has_preq`, `TypeData::get_preq`), `_TypeNames.tech_label` in `eventops.py` | the `researched` check (`LeaderData::has_tech`) in `orderCheck` and `queueCheck` |
| The game's data (`info`) | `gamedata.py` (`Data`, `describe`, `wonder_lines`, `Damage`, `cached`: `Data\unitrules.xml`, `buildingrules.xml`, `techrules.xml`, `help.xml`, `rules.xml`, the plugins' folders first), `helpnumbers.py` (which rules.xml constant fills each `$NUMBERn` of a help text, generated by root `decomp\ron-ee-6674863f\scripts\help_numbers.py` from `BuildTypeOut::set_parse_data`; `--check` compares), `InfoOps.op_info` / `_damage_table` (the damage table at `0x00C06AFC`, read once per run) / `_prices` (your price now: `orders.js` `costsQuery`, `TypeData::get_cost` as `orderCostStock` asks it) | none (a memory read; in a match one `costs` job) |
| Idle, working, groups, income, wait | `UnitOps._idle_citizens` (`units.idle_flags`: on the map, no order), `_add_working`, `GroupOps.op_group` / `_expand_ids`, `leaderdata.income_per_minute`, `WaitOps._wait_seconds` | the `working` and `income` jobs (`orders.js`) |
| Starts | `battle.py` (`agent_options`, `quick_match`), `NewGameOps.op_quick_match` (`newgameops.py`), `gamekind.py` (the roll in the status row) | none |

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

Design `docs/you-play.md`.

- **Start.** `start`, `battle`, `quick_match`, `ctw` and `menu` take `player` (`agent` | `you`) and
  `recording`. A You start (`game.py`) keeps the person's `rise2.ini` (display, sound), writes only
  `rise.ini` (`AllowLogs=1`, `RecordGameDirectory` = the run's `recording\`, in the system code page:
  `game.ini_path`), runs the game visible, in front and not muted, without `-automation`, and asks
  the Frida script for the You hooks (`cfg.you`, `hooks/you-play.js`). Afterwards `Backup` puts back only those two `rise.ini` keys
  (`save(keys=...)`, kept in the restore marker, so the crash path does the same) and leaves `rise2.ini`
  alone unless the start wrote it.
- **The gate.** While a You game runs, `Daemon.handle` refuses the agent everything outside
  `rules.YOU_ALLOWED` (reads, talk with the person, `mark`); `chat`, `options` and `can` are out (they
  speak from the person's seat or swap their selection for a moment), and `modal` only reads
  (`you_refusal(op, args)` refuses `press`). Trusted sources: `_source` `viewer` and `host`, and `hook`
  for `rules.HOOK_OPS` (`agent_event`, `player_event`) only. The CLI sends no `_source` for any other op; the MCP
  adapter overwrites it with `mcp`. The
  mark key sends `viewer` with `via: "key"`.
- **The hooks** (`hooks/you-play.js`): the forced recording (the profile's `PREFS_RECORD_GAMES` bit set
  in memory at `Game::run`'s test `0x0058473A` by a probe-form hook, see Hooks inside a
  function, put back at the first `Game::loop`, and taken out around
  every `PlayerProfile::save`, `0x005D1340`, while forced), every command of the console seat
  (`CommandPackage::process`, `0x0094A700`, on leave: length, bytes, the group's types; camera and player
  speed, `YOU_SILENT` = `commands.SILENT`, are never sent),
  `Error::report` (`0x00A2E550`; the level is the sixth argument, `args[5]`), message boxes (answered during a
  match; see Debug sessions below), and a 100 ms poll for the match, pause, speed, focus and an open game window in a
  match. End, Restart and a new start run `RecordGame::close` on `record_game` first (job
  `you_record_close`), as `Game::run` does at every match end: the window's close does not end a match,
  so the game is killed and its replay would stay plain.
- **The Recorder** (`devtools/rondbg/youplay.py` and its parts `recordertimeline.py`, `recordershots.py`,
  `recorderincidents.py`, `recorderinput.py`) writes `timeline.txt`, takes the screenshots (the capture ring of
  small JPEGs at 4 a second, the full-size shot of the next frame; a PNG too big for its 8 MiB slot is retried
  as JPEG), and writes `summary.txt` and the run's `run.json` fields at the end. The stock game's own warnings
  and script lines (`vanilla.py`, each with its evidence) go to `debug.txt` only, as `known vanilla`; add one
  only with proof that the unmodded game gives it (`docs/debug-sessions.md`). The game's messages reach it
  through a queue and its own thread (`RecorderOps._you_feed_loop`). Every message from the game is queued
  first: Frida's message thread, which also delivers every RPC reply, only puts it on `Game`'s queue
  (`Game._on_message`, `_on_detached`), and the `game messages` worker handles them in order
  (`Game._message_loop`). A handler that waited on Frida's thread would hang every call to the game while the
  game ran on (for example a notice's handler, `Recorder.after_notice`, waiting for the Recorder's lock while the
  tick held it across the status line's calls to the game). Never hold a lock across a call to the game when a
  message handler takes that lock; a reader of the events the game has just sent calls `Game.drain()` first.
  The daemon's 1 s tick also drains the event ring into the timeline (the person's events as Matrix Vision off
  shows them). The agent's `events` drains the same ring, and what it takes reaches the timeline as well
  (`EventOps._events_timeline`), so an entry the agent drains first, such as an age-up, is not lost to it. The
  Recorder also tails the plugin logs once a second and hands each new line to
  `plugin_line`: RON Revived's `ally request:` lines go to `allyask.Book` (`docs/ally-requests.md`). That runs
  under the Recorder's lock, so a new request is only queued there; the Recorder's `after_tick`
  (`AllyOps._ally_tick`, outside the lock) posts it with the facts it reads and watches the mod's request panel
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
- **Capture cost**, measured live at 3840x2160: 3 µs per copied frame on the game's thread,
  31 ms per JPEG on the capture thread at the ring's 4 a second; a 4K ring frame is about 560 KB, so a
  trigger writes about 11 MB. A 4K PNG does not fit the 8 MiB slot: the capture DLL (version 4) answers
  such a shot with `png_size` 0 and goes on capturing.
- **Live checks** run the engine alone with the dev gate off, so the builder can drive a You game:
  `RVDBG_STATE=<scratch> RON_DIR=<game> RVDBG_YOU_DEV=1 python -P -E devtools/rondbg/rondbg.py start --autostart
  --you`. `RVDBG_YOU_DEV=1` lifts the You gate for the CLI; never set it in the app. After changing engine
  code, `shutdown` before the next start: any command (`restore` included) starts a daemon on the code
  of that moment.

## Stand-alone players

`rvdbg.cmd play --model M --brief "..."` plays a match with players that are Claude Code runs of their own instead of
subagents of the main session: nothing of the main session's context (CLAUDE.md files, auto-memory, connectors) is in
theirs, and a handover costs the main agent no reply. The main agent starts it once a match as a background command and
reads the line it prints at the end. The `ron-player` subagent is the fallback.

What runs: `claude -p` (`RVDBG_CLAUDE`, else the one on PATH) in the agent pack's folder, with the `ron-player` sheet as
its system prompt, only the built-in tools the sheet names (`--tools ""` when it names none), the engine's MCP server
alone, and the brief on stdin. The server's entry is the one in the pack's `.mcp.json`, else one that starts this
engine's; it gets `RVDBG_TOOLS=player`, the short tool listing, unless the entry or the environment names something else
than the default `code` (`classic`). An npm
`claude.cmd` goes through `cmd.exe`; an argument that quotes do not protect there means no stand-alone player.

| File | Job |
|---|---|
| `playercli.py` | the command: arguments in, the last line out |
| `playerfiles.py` | what a run needs: the files below, the command line, the environment |
| `playerrun.py` | one run (`Runner`), what ends it from outside (`Watch`), the loop over the runs (`play`) |
| `playerslot.py` | one runner at a time, `--stop`, a killed runner's player ended |
| `soloplayerops.py` | the op `player_event`: `started` names the run's session to the token meter (`agentuse.py`), `overdue` asks it whether that player ignores its handover, `tell` posts a message for the player |

In `<state>\player\`:

| File | What |
|---|---|
| `sheet.md`, `settings.json`, `mcp.json` | written before the first run |
| `run.json` | `{pid, child, session, n, started}` while a runner lives |
| `runs.log` | a line a run: time, number, session id, how it ended, turns |
| `last.err` | the last run's stderr |

When it ends, with the exit code:

- **0**: a player's last words are anything but `HANDOVER`: its report, printed. After `HANDOVER`, alone or as the
  first line above a summary, the next player starts at once.
- **1**: a later run failed twice in a row (5 s between the tries); three runs in a row handed over in fewer than 4
  turns; the engine was away for 30 s; or a player runs already.
- **2**: the first run failed, or there is nothing to run with (no Claude Code, no sheet).
- **3**, nothing printed: one of the shells above the command is gone, so nobody would read the report. All of them are
  watched, not the nearest alone: that one is `rvdbg.cmd`'s own `cmd.exe`, which goes on when its caller is killed.

The player's process tree ends with the runner in each case. A stand-alone player is asked to hand over at
`HANDOVER_SOLO`, earlier than a subagent (`agentuse.py` says why). The engine's line states the meter's reading and
names the sheet's rule; a model may still take it for a stranger's order in a tool reply and play on (one of four
Haiku players did in a live match). The runner asks the engine every 10 s (`player_event` `overdue`): a player that
has grown `HANDOVER_SOLO_END` since it was first asked is ended, `runs.log` says `handover, ended by the runner`, and
the next player starts as after the word itself. The engine has that player's rules, orders and last notes.

Two more rules keep the handover with the right player, for subagent players as well (`daemon._handover_refusal`):

- A handshake tells the meter that a new player begins (`agentuse.new_player`). The players before it count no
  longer, and the new one counts from its next reply on, by the timestamps of the transcript lines. Without this
  the new player's first call got the line meant for the one before.
- A player that was asked and has grown `HANDOVER_END` (a stand-alone one: `HANDOVER_SOLO_END`) more gets no more
  turns: `plan` and `run_code` are refused with a `HANDOVER:` line while a match plays, except a `plan` call that
  only brings notes, a call that already sleeps, and a handshake. Nothing else ends a subagent of the main session;
  one grew to 88k in a live match. The refusal takes none of the person's messages.

## Debug sessions: how the pieces fit

Design `docs/debug-sessions.md` (its "As built" section lists where the build differs).

- **Every start** passes `steam` (default `True`; `--no-steam` in the CLI, `steam` on the MCP start tools,
  `body.steam` from the window) and `recording`; the online start forces Steam. `early` in `hooks/rpc-exports.js` watches
  `SteamAPI_Init`'s return (`steamInit` in `status`), and `run.json` gets `steam_signed_in`. The You hooks
  install for every player (`cfg.you`), and `_you_begin` starts a `youplay.Recorder(player='agent'|'you')`
  after every start. The You gate (`you_playing`, `rules.YOU_ALLOWED`) still keys on `player == 'you'`.
- **New modules:**

| Module | What |
|---|---|
| `devtools/rondbg/incident.py` | `KINDS`, `key()` (kind, text without digits, where), `Book` (new or repeat, the caps: 20 incidents, 500 MB of dumps, 2 GB free), `Incident` (`files` states, `incident.txt` rewritten on each change, `report_stack`, the guess line) |
| `devtools/rondbg/incidentfiles.py` | the folder as the agent uses it, through `debug.incident` (op and command `incident`): `pick` (by number, else the newest), `read` (`FILES` only, cut at a line end), `write_guess` (`guess.md`, then `incident.txt`'s guess line) |
| `devtools/rondbg/installed.py` | `installed.txt`: `read_mod_status` (UTF-16 `mods\mod-status.txt`), `workshop_items` (Steam's `workshop\content\287450\`), `plugins` (each DLL, `load-order.txt` place, loaded or why not, from the loader's log), `versions`, `text`, `modlist_layout` (the `ModManager` / `ModPackage` offsets from `rise.pdb`) |
| `devtools/rondbg/matchinfo.py` | `match.txt`: Match, Setup (every option, named by `battle.RULES`) and Players (who controls each seat); `failure(reason)` |
| `devtools/rondbg/dumptext.py` | `dump.txt`: `Namer` (rise_z.map and the companion maps, `module!Func+0xN`), `find_objects`, `scan_frames` (fuzzy stack for a crashed thread), `compose` (Stack at the report, Exception, Threads, Plugin frames, Objects, Game state, Modules), `file_facts` |
| `devtools/rondbg/dumpwriter.py` | `game.dmp` from outside the game: `write(pid, path, crash=, extra=)` (`MiniDumpWriteDump`, type `0x1160`; the 32-bit exception record read and passed as a 64-bit copy with `ClientPointers=FALSE`), `native_threads`, `native_modules`, `Reader` |
| `devtools/rondbg/daemon.py` and its op mixins | `daemon.py` is the engine process: `Daemon` (its state, `handle`, what every reply to the agent carries, `_handover_lines`, `_recover_settings`) and the TCP server, port file, engine slot and idle watch. `Daemon` is built from one mixin per job (plain classes, no `__init__`, each op name defined once): `switchops.py` (the Play and Matrix Vision switches, `mode_of`), `statusops.py` (`status`, `debug_status`, the multiplayer debug mode), `startops.py` (start, attach, stop, restart, restore, shutdown, window), `newgameops.py` (Conquer the World, New Battle, Random Quick Match, Main Menu), `controlops.py` (the window's pause, speed and start buttons, the RoN: Revived switch), `eventops.py` (the event hooks, `events`), `talkops.py` (Game text, chat, inbox, reply, say), `allyops.py` (RON Revived's ally requests), `recorderops.py` (the session's Recorder, the after-battle report, marks, errors on screen), `sessioninfoops.py` (installed.txt, match.txt, the status line), `incidentops.py` (severe problems, dumps, caught crashes, the op `incident`), `waitops.py` (`wait`), `hookops.py` (trace, count, hooks, unhook, results), `inspectops.py` (get, members, find_class, sym, console, log, set, call); then the play ops, one job each: `viewerops.py` (the request's thread-local `_tl` and `source`, the action log, the frame and audio readers, `view`), `lookops.py` (frame, look, screenshot), `inputops.py` (mouse and key input, pause, resume, step), `interfaceops.py` (panel, keys, the interface state), `modalops.py` (`modal` and the engine press), `sightops.py` (the In sight request limits, eval, watch), `infoops.py` (atlas, info), `typeops.py` (type and tech names), `needops.py` (the technologies a player lacks for a type, for trading or for one more city), `playerops.py` (`_seat`, `players`, state), `unitops.py` (units, seen), `groupops.py` (group, the match key), `mapops.py` (tile, sites, cities), `orderops.py` (order, army), `diplomacyops.py` (diplomacy, the ally requests, the leader commands), `buttonops.py` (options, can) and `cameraops.py` (camera and its follow), with `leaderdata.py` (the leader record's offsets and the pure arithmetic over it); then `CampaignOps`, `BoardOps`, `PlayCheckOps`. `daemonutil.py` holds `_log` and the `_lifecycle` lock decorator: no module imports `daemon`, which runs as `__main__` |
| `devtools/rondbg/playcheck.py`, `playcheckops.py` | the play check (`docs/play-check.md`): `playcheck.checks(world)` (rules C1-C5, pure), `Tracker` (every `CHECK_S` = 120 game s, buildings named once, reminders in turn), `report_lines`; `PlayCheckOps` (Daemon mixin) reads the world (`_site_world`, `_own_buildings` with BuildData::city, `_units_of`, `_idle_flags`, `tiles.goods_list`), serves `op_playcheck` and adds `_play_check_lines` to agent replies after the board digest; `_caravan_max` (the HUD's Caravan maximum, a thiscall `call` job), `_play_check_feed` (each block to the viewer's feed as a `play_check` action from `engine`, `ui/js/viewer-app/messages.js` `addCheck`), `_play_check_remind` / `_play_check_answer` (the block waits for `reply --check`) |
| `devtools/rondbg/planops.py` and the other `plan*.py` | standing orders (`docs/standing-orders.md`). `PlanOps` (Daemon mixin): `op_plan` (the agent's turn: handshake, changes, the sleep until the report) and `op_plan_hold` (the person's Hold and Go on, `POST /api/plan {"hold": true \| false}`, source `viewer` only). The caller's side is `planclient.py` (it asks in slices, so an engine that does not answer is told too) and the tool's text is `plantool.py`, made from the rules and verbs in the code. `planrun.py`: the `Runner` of one match and its thread; it reads a `View` a second (`planview.py`, with `planpercent.py` for how far a site is; `planask.py` answers what a View does not hold), moves the camera (`plancamera.py`) and publishes reports (`planreport.py`) to `plansync.py`, which keeps them, holds the sync times and finds out of sync. Pure, tested without a game: `plan.py` (`Book`: the list, the rules, the claims, what to send) with `planwords.py` (reading an order, sorting refusals), `planpick.py` (which building), `planpickunits.py` (which units, `take`), `plansites.py`, `planpause.py` (`pause-build`, `cancel-build`, the report's `unfinished` line), `planstray.py` (a paused site stays paused), `planstates.py` (done or failed), `planborn.py` (a reused id is another unit), `planrace.py` (wonders); goals, which collect what an order lacks: `plangoals.py` and `plangoal.py` (what is sought), `planmeans.py` (Market, technologies, gatherers), `planhands.py` (Citizens moved and sent back), `planways.py` (nothing can bring it), `planreserve.py` (what a `collect` saved stays with the order after it); `planwatch.py` finds what wakes the agent and `planwakes.py` decides when to tell it. The pack of rules, pure too: `planrule.py` (`Rule`, its settings' check, and what all rules share), `planrules.py` (the pack's list and the economy rules), `planwork.py` (`work`), `planrules_build.py` (`buildings`, `towers`, `repair`), `planrules_city.py` (`cities`), `planrules_tech.py` (`research`, `upgrades`, `pop-cap`), `planrules_army.py` (`army`, `scout`), `planrules_fight.py` (`defend`, `focus`) with `planfight.py` (who is a soldier, whom to attack first), `plancrews.py` (`builders`), `planrules_recover.py` (`recover`), `planclaims.py` (what the list and other rules already have on the way) and `planshared.py` (what the building, technology and unit rules share) |
| `devtools/rondbg/tests/test_plan_guides.py` | the agent's guides against the engine: each example `plan` call, order and rule in `agent/` goes through the real op; functions, arguments and wake texts named there exist |
| `devtools/rondbg/aftermatch.py` | the after-battle report (`docs/aftermatch.md`): `Collector` (score samples from `PlayerOps.players` rows, event counts and moments, notices; `me` names our seat), `report`, `verdict`, `text`; written by the Recorder (`_after_report`: `aftermatch.json`/`.txt`, `on_after`), read every 3 s by `RecorderOps._after_read`, sent as the `aftermatch` event and `GET /api/aftermatch`, shown by `ui/js/viewer-app/after-battle.js` |

- **Severe path.** The Recorder's `_severe()` opens the incident (`Book.open`), writes the `severe` line
  and the shot, then on its worker thread: the `[Debugger]` line (`post_line`), RON Revived's crash files,
  `match.txt` (`Daemon.match_text`), `installed.txt` (`Daemon.installed_text`, which reads the game's mod
  list through rpc `modlist` at `TheModManager` `0x00ED6760`), `match-log.txt`, then
  `IncidentOps._on_severe` -> `_dump` (rpc `threads()` within 2 s, else threads read from outside) ->
  `_tell_severe` (the `severe` inbox kind in `talk.py`; not sent past the cap). Callbacks never run on
  Frida's message thread or under the Recorder's lock.
- **The game's link** (`devtools/rondbg/rpclink.py`). `Game.rpc` is `rpclink.Calls` around the
  script's exports: every call is timed. A call still unanswered `GRACE_S` (15 s) after it was due (a job's
  deadline, else at once), while no call at all was answered for 15 s, marks the link dead
  (`Game._link_watch`, every 2 s). Then, once: `hang-<time>.txt` in the run folder (every thread's stack,
  `rpclink.dump_lines`), a `hang:` line in the host's log, a `link-dead` event and a `hang` line in the action
  feed (`Daemon._on_link`). While dead, new calls fail at once with `LinkDead` (the op's error says End
  stops the game), `status` names the game without calling it, the window keeps the last game status marked
  `link_dead` (so End game stays enabled) and its corner says "Game not answering for N s: press End game",
  and `Game.stop` end-tasks the game at once and restores the settings. A probe
  every 10 s (and any late reply) brings the link back. `Game.stop`'s own calls are bounded
  (`_you_close_recording` 8 s, `_detach` 5 s), so End also works in the 15 s before the link is found dead.
- **The quit guard.** `quitGuard()` (`hooks/quit-guard.js`) replaces `SteamAuthentication::CancelSteamAuthTicket` (symbol
  `cancel_ticket`) after its first 20 bytes match the stock code, and skips the cancel when Steam's user interface
  is null (Steam did not start): the stock exit crashed there (`docs/debug-sessions.md` "The quit crash"). `status()`
  reports `quitGuard: {on, skipped}`.
- **The crash catch.** `crashCatch()` (`hooks/probes.js`) hooks `kernelbase!UnhandledExceptionFilter` and sends
  `crash-filter`; the faulting thread waits on `recv('crash-dumped-<id>')`, a type of its own per id
  (`game.crash_reply`), so concurrent crashes never take each other's reply. `Game._on_message`
  routes it to `IncidentOps._on_crash_filter`, which returns at once; a worker dumps, and a 10 s timer
  (`CRASH_REPLY_S`) releases the thread if the dump is late. The `detached` that follows counts into the
  same incident. Before the Recorder exists, `_crash_incident` opens the incident in the session's Book
  (`IncidentOps._session_book`, marked `early`); `_you_begin` makes the Recorder with that Book and calls
  `Recorder.adopt_early`. RON Revived's crash files within `REVIVED_JOIN_S` (60 s) of a crash incident are
  copied into its `revived-crash\`; `Recorder.finish` checks the crash folder once more.
- **Past the cap.** `Book.open` sets `inc.capped` (`may_dump`'s reason) on an incident opened past a cap:
  `incident.txt` only. `Recorder._severe` then takes no shot and `_incident_files` reads nothing;
  `IncidentOps._dump` returns at once (no `threads()`); `_tell_severe` keys on `inc.n` against `max_incidents`.
- **The stack at a report.** `youReportStack(ctx)` in the `Error::report` hook (level >= 2, once per distinct
  report per session: `youWantsStack`, a set of level, call site and text without numbers, at most
  `YOU_STACKS`) sends the registers and an ACCURATE backtrace; it lands in `inc.report_stack` and
  `dump.txt`'s first section.
- **Freeze and multiplayer.** The freeze rule needs a drawn match, the window active, no pause, no game
  window and not waiting; `youWaiting()` reads `CommandManager::message_set` (`0x00EA5148`, cfg
  `waitFlag`) in multiplayer. `Daemon.debug_mode()` gives `single` or `multiplayer`; in `multiplayer`
  `rules.debug_call_refusal` allows only `dbgline` (`MP_DEBUG_CALLS`) through `StatusOps._plan_call`. Every
  player's commands are logged there (`CommandPackage::process` only reads).
- **Message-log lines.** `gamelines.LineGate` (same text once per 30 s, any line once per 2 s, the rest
  folded into `(+N more, see the timeline)`, 120 characters) -> `RecorderOps._post_line` -> rpc `dbgline`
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
  additions in the `test_recorder_*` files (timeline, freezes, incidents, end), `test_recorder_wiring`, `test_talk`
  (the `severe` kind, `debug_status`),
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

### Host (C#)

- `MarkKey.SevereFallback` (`src/RoNRVDebugger/App/MarkKey.cs`, used in `MarkKeyService.SetAsync`): the
  severe mark key's default is Ctrl+Shift+F10, but settings saved before the severe mark key existed can
  hold that chord as the mark key itself. Such a person keeps their mark key, and the severe mark key they
  never picked moves to Ctrl+Shift+F11 instead of both keys failing. A severe mark key the person named
  is never moved.

### Engine

#### Hooks

- **One script in parts** (`devtools/rondbg/hooks/*.js`; `game.py` `AGENT_PARTS`, `agent_source`, `AGENT_SRC`).
  The Frida script is the files of `hooks/`, joined in the order of `AGENT_PARTS`, each after a
  `// file: hooks/<name>.js` line (built by concatenation, not a `%s.js` template), and loaded with one
  `create_script`. The parts are one classic script, not modules: they share one scope, a part may use what any
  other part declares, and none has an `import` or `export` line. `state.js` comes first because its
  `'use strict'` applies to the whole script only as its first statement. The order matters at load time:
  function declarations hoist, `const` and `let` do not; the one forward use, `rpc.exports` (`rpc-exports.js`)
  naming `dl` (`errors-on-screen.js`), sits inside methods Python calls after the script has loaded.
  `tests/test_agent_parts.py` checks the folder against the tuple, the markers and their order, `'use strict'`,
  the 22 `rpc.exports` keys and that the joined script parses (Node); `tests/build/check_payload.py` reads
  `AGENT_PARTS` from the payload's own `engine/game.py` with `ast`, so `AGENT_PARTS` stays a literal tuple at
  the top level of `game.py`.
- **Parts that hold more than one job.** Each part is one contiguous piece of the script. `headless.js` also
  holds the message-box replacement of every start (`boxHooks`, between `cloakWindow` and
  `headlessWindowHooks`); `probes.js` holds the watchpoints, the crash catch and the helpers of rpc
  `hook`/`unhook`; `rpc-exports.js` is one statement, so the setup inside `early`, `install` and `hook` stays
  in it.
- **Section lines are test anchors.** The node tests cut blocks out of `AGENT_SRC` at the parts' section lines
  (`// ---- Orders` ... `// ---- end of Orders`, `// ---- Sight`, `// ---- Events`, `// ---- Diplomacy`,
  `// ---- Mod list`, `// ---- Battle teams`, `// ---- end of You play`, `// == tile query`,
  `// -- RON Revived's PLAY`, `// ---- end of Errors on screen`) and at one comment, the
  `// Error::report(int, String const &msg` line in `you-play.js`: keep those lines when editing a part. The
  Orders block runs from `orders.js` through `buttons.js`, whose last line closes it.
- **Frida error line numbers** count lines of the joined script; the `// file:` line above a line names its
  part.

#### Daemon

- **One mixin per job, one core** (`devtools/rondbg/daemon.py` and the `*ops.py` files it imports). `Daemon`
  inherits its ops from plain mixin classes. None has an `__init__` (`Daemon.__init__`, with `ViewerOps._play_init`,
  sets up the state), so the base order cannot change what a name means. Each method and class attribute
  is defined in exactly one class of `Daemon`'s bases, and no mixin defines `source` (`ViewerOps.source` is a
  property the mixins' methods use). `handle` finds an op by its name (`getattr(self, 'op_' + op)`), so an
  `op_<name>` method keeps its name wherever it lives.
- **`daemonutil.py` holds `_log` and `_lifecycle`.** `daemon.py` runs as `__main__`. A mixin that imported
  `daemon` would load the file a second time as the module `daemon`, with a second `Daemon` class and a second
  `_log`, so no module imports `daemon` (only the tests do, and they never run it as `__main__`). The
  `_lifecycle` decorator makes every start, stop, restart, restore and shutdown, and the named starts, take the
  one lock `self.life`, because requests arrive on several threads.
- **The `_you_*` names serve every session.** The Recorder (`youplay.Recorder`) runs after every start, whoever
  plays; its methods (`_you_begin`, `_you_end`, `_you_tick_loop`, `_you_feed_loop`, `_you_how`,
  `_you_status_line`, ...) keep the `_you_` prefix because the tests and docs name them.
- **Test patches follow the module that reads a name.** A constant is read by the methods of the module that
  defines it (`incidentops.CRASH_REPLY_S`, `recorderops.YOU_TICK_S`, `eventops.YOU_EVENTS_KEEP`, ...), so a test
  patches it there; a patch of `daemon.<name>` reaches only the code in `daemon.py`.

#### Play ops

- **The income per minute is the tooltip's own arithmetic** (`leaderdata.income_per_minute`,
  `PlayerOps._income_terms`). The resource tooltip says "+N every S seconds"; the engine turns that into a number
  per minute in the game's integer arithmetic: N = (word + 8) >> 4 (rounded sixteenths of the leader's income
  word), S = GATHER_RATE / 15 * 100 / (gather handicap + 100), two thirds of that under turbo resources, and for
  knowledge 4/3 of it at game speeds 5 and 6 or twice it at 7 and above. The terms that need a game call (the
  handicap of each leader, turbo resources) are asked once per run by the `income` job.
- **The interface is read after a few more message-pump passes** (`InputOps._settle`). A click's selection is
  applied after the input job returns, so a read at once misses a deselect. A solo order waits the same way: its
  package runs in that pass's `CommandManager::process_turn`.
- **Online, input and orders wait two turns** (`InputOps._order_wait`, `rules.ORDER_WAIT_S`). An order given online
  is sent at the end of its turn and runs on every machine a turn later, so the reply reads the game after two
  turns (at most `ORDER_WAIT_S`), and says so when the match did not move.
- **In sight fails closed** (`SightOps._filtered`; the `insight` test in `OrderOps.op_order` and
  `DiplomacyOps.op_diplomacy`). A request with no mode set is answered as filtered, and a Matrix Vision setting
  that is not known counts as off.
- **A control with no engine press** (`modalops.PressNotButton`). A control whose class's `on_left_click` reads
  the mouse point has no engine press, so `hooks/deferred-calls.js` refuses it; `op_modal` then clicks it, except
  on Play-by-Wire during a match, where it refuses.
- **The camera follow** (`cameraops.FOLLOW_VERBS`, `SCOUT_TYPES`, `CameraOps._follow_order`). An order that sends
  military units somewhere starts the follow, because without it the camera stands still through a whole battle.
  It never follows the scout line (Scout, Explorer, Commando, Special Forces): the person does not want a scout
  followed around the map.
- **The key map is cached only when filled** (`InterfaceOps._keymap`). Read before the game builds it, every key
  is 0; a cached empty map would make every row "has no key" for the rest of the run.
- **A look waits for a picture made after it asked** (`LookOps.op_frame`). Without a viewer stream the capture
  DLL encodes nothing, and its slot still holds the last look's picture however old, so a look waits up to
  `FRESH_WAIT_S` for a new one and marks an old one OLD PICTURE.
- **A unit's order list is compared, not only counted** (`OrderOps.op_order`). After the turn, a unit still on
  the same first order did not take the new one: a Citizen that keeps gathering after the game dropped its build
  is not counted as having taken it.

#### Game and Recorder

- **No lock is held across a call to the game when a message handler takes it** (`gamemessages.py`
  `GameMessages._on_message`; `youplay.py` `Recorder.tick`). Frida's message thread also delivers every RPC reply,
  so it only queues each message; the `game messages` worker handles them. A handler that waited on that thread for
  a lock held across a call to the game would hang every call to the game while the game runs on: a notice's
  handler (`Recorder.after_notice`) waiting for the Recorder's lock while the tick holds it across the status line's
  calls is such a case. So `tick` reads the status line outside the lock.
- **The detach handler never raises** (`gamemessages.py` `GameMessages._handle_detached`). Frida's Python binding
  (17.x) can pass a `Session` object where the reason text is expected, so the handler takes the reason text
  wherever it is and the crash report as text. A detach event that cannot be written would kill the daemon, and
  the daemon's exit takes the game down.
- **`_stopping` is set before the window closes** (`game.py` `Game.stop`). The game's exit (the `detached`
  message, on Frida's thread) can reach the Recorder before `finalize` does; with `_stopping` set it carries
  `stopping` and reads as our own close, not as a crash incident.
- **The close of a recording is bounded** (`game.py` `Game._you_close_recording`, `RECORD_CLOSE_WAIT_S`;
  `gamecalls.py` `GameCalls._bounded`). The window's close does not end a match, so End, Restart and a new start
  ask the game to close its replay first (`RecordGame::close`); a game that stopped answering never replies, and
  End must still end it, so the wait is at most `RECORD_CLOSE_WAIT_S` (8 s). `_detach` is bounded the same way
  (`DETACH_WAIT_S`).
- **A game with no working connection is end-tasked** (`game.py` `Game.stop`, `gamecalls.py` `GameCalls.link_dead`).
  When the link watch has found the link dead, `stop` kills the game at once instead of asking its window to close;
  `finalize` then restores the settings.
- **Headless drawing falls back to the patch** (`game.py` `Game._check_drawing`). A headless run must draw: when
  holding the renderer's flag by pointer gives no frames within 15 s, the engine patches the flag's readers
  (`setactivation('patch')`); the pointer stays the first choice.

#### Split modules and their re-exports

- **`youplay.py` and `game.py` keep the names other modules read** (`youplay.py`, `game.py`, the import block under
  "Names other modules and the tests read as ..."). The Recorder and Game are built from mixin parts in their own
  files (`recordertimeline.py`, `recordershots.py`, `recorderincidents.py`, `recorderinput.py`; `gamemessages.py`,
  `gamecalls.py`; `gamelines.py` holds the message-log lines). Each of the two imports the parts' names that others
  read as `youplay.<name>` or `game.<name>` (`LineGate`, `LINE_MAX`, `line_text`, `REVIVED_JOIN_S`, `AFTER_DELAY_S`,
  `reader_shots`; `crash_reply`), so the daemon's methods and the tests read them through the module they import. A
  from-import binds the same object and none of these names is rebound or patched, so both names stay one value; a
  test that patches one of them patches it in the module that reads it.
- **`orders.py` and `campaign.py` do the same for their parts.** The order tool is `orders.py` (planning) with
  `ordertables.py`, `orderwords.py`, `ordertargets.py`, `orderoutcome.py` and `orderworld.py`; the campaign op is
  `campaign.py` (the op, `FUNCS`, `find_control`) with `campaignmap.py`, `campaignplan.py` and `campaigntext.py`.
  The daemon's op mixins, `buttons.py`, `diplomacy.py`, `mcp_tools.py`, `rondbg.py` and the tests read the tools'
  names as `orders.<name>` and `campaign.<name>`, so each old module imports the names it uses and, under "Names
  other modules and the tests read as ...", the ones only others read (production: `orders.refs`, the job's
  addresses, `outcome_line` and the other reply lines, `GameWorld`; `campaign.map_up`). Of those blocks the tests
  alone read ten `orders` names (`AI_CLEAR`, `CONSOLE_REF`, `FN_MORE`, `GAMEC_REF`, `GARRISON_FNS`, `LEADERSC_REF`,
  `STATE_READS`, `GROUP_VTABLE`, `REFUSED`, `nearest_gathering`) and every `campaign` name but `map_up` (the fake
  map's offsets, `phase`, `rewards`, the `find_*` lookups, `IMAGE_BASE`); each module's docstring lists them. The
  campaign tests patch `read_view`, `view_lines` and `find_control` on `campaign`, which reaches the code because
  `op_campaign` looks those names up in `campaign.py`.

#### Engine files: entry points and plumbing

- **The game's link is watched** (`devtools/rondbg/rpclink.py`, `Watch`, `Calls`). Every reply from the game
  arrives on Frida's message thread. A game notice's handler, running on that thread, once waited for a lock that
  the Recorder's tick held across a call to the game, and every reply stopped while the game ran on: the agent's
  calls, the window's status and End all hung, the window said only "Disconnected", and nothing showed what the
  engine waited on. The watch finds such a hang, writes every thread's stack (`dump_lines`), refuses new calls at once
  (`LinkDead`) so status and End answer, and probes until the link answers again. `tests/test_rpclink.py` holds
  that lock cycle's shape.
- **Standalone rondbg's run folders** (`devtools/rondbg/common.py`, `runs_root`, `WORKSPACE_RUNS`). With its
  default state (no `RVDBG_STATE`), standalone rondbg keeps its run folders where it kept them before it became
  this engine: `RVDBG_RUNS`, else the `decomp\ron-ee-6674863f\runs` folder of the RoN workspace above it. In app
  mode, or with a state folder given, run folders go to `<state>\runs` and nothing looks for a workspace.
- **No local Atlas checkout** (`devtools/rondbg/atlas.py`, `AtlasIndex.load`). Standalone rondbg once read the
  Atlas pages from a RoN-Engine-Atlas checkout it found above its own folder. The engine reads the online Atlas,
  else the bundled index, and a folder of pages only when the caller passes one.
- **The setup report is read by the host** (`devtools/rondbg/setup_check.py`, `gamefind.check_game`). The host's
  setup (`src/RoNRVDebugger/Setup/SetupService.cs`) runs `setup_check.py` and reads its JSON report and the
  `--warm` step lines, so their keys and codes stay as they are.

#### Engine files: game data and the board

- **The `info` tool reads the game's own data** (`devtools/rondbg/gamedata.py`). The agent once guessed what the
  Colosseum does; the data files hold the answer, so `info` gives the game's own text, numbers and costs. The tech
  cost rules there were checked against what the game charged in matches: Written Word's 12t/5g cost 80t/33g at
  Cheap and Fast, 120t/50g at Normal and 180t/75g at Very Expensive technology costs.
- **A Random Quick Match is won by elimination only, at Normal speed** (`devtools/rondbg/battle.py`,
  `quick_match`, `QUICK_VICTORY`, `QUICK_SPEED`). Under the other victories, quick matches were decided or upset by such goals: Musical Chairs at 2:00, an
  instant territory win at 2:59. The victory and the speed are still drawn from the random sequence and then
  dropped, and the `QUICK_SHORT_TIMES` shortest time limits are still left out though they decide nothing under
  Conquest, so each roll number keeps giving the same setup as before the victory was fixed.
- **The board's make-up words are its own** (`devtools/rondbg/board.py`, `CAT_WORDS`, `MIXED`,
  `EXPEDITION`). The game's own control-group names give the rule; the words themselves (`infantry`,
  `mixed-navy`, `mixed-army`, `mixed-expedition`, ...) are not the game's names.
- **The board scans every 3 s of wall time** (`devtools/rondbg/boardops.py`, `BOARD_SCAN_S`). The pace was chosen
  when the board was designed (docs/board.md, "1. The board (engine)"), not measured; orders and `board` calls scan
  at once besides.

#### Engine files: talk, events, input

- **Typed messages are reminded by number** (`devtools/rondbg/talk.py`, `Inbox.remind`, `reminder_lines`). Typed
  messages went unanswered, so every reply ends with a reminder until a `reply` answers them. The reminder names
  the message's number rather than repeating its text. The first reminder still carries
  the text: a reader stopped while it waited can take a message and print it to nobody, and a lesson lost that way
  got an answer written without it.
- **Ally requests are answered on the mod's panel** (`devtools/rondbg/allypanel.py`, `press`). In a match, a
  tribute sent as an order left the mod's panel up until the request ran out, and the mod's log said "ran out
  unanswered": only an answer on the panel marks the request answered. So the engine clicks Accept or Decline on
  the panel, as a person would.
- **Bought units behind an endless queue** (`devtools/rondbg/buttons.py`, `endless_extra_line`). The person found
  in a match that units bought into a queue before its endless queue turns on are still trained after it stops,
  so a stop to growth comes that many units late; the line says so and how to cancel them.

#### Engine files: debug sessions and reports

- **The exception goes to dbghelp as a 64-bit copy** (`devtools/rondbg/dumpwriter.py`, `write`,
  `_exception_copy`). A probe showed that MiniDumpWriteDump with ClientPointers=TRUE and the game's own 32-bit
  EXCEPTION_POINTERS fails with ERROR_NOACCESS: the 64-bit dbghelp reads client pointers in its own layout. So the
  engine reads the 32-bit record and context itself and passes a 64-bit copy (ClientPointers=FALSE).
- **The known vanilla messages were seen with and without the mod** (`devtools/rondbg/vanilla.py`, `KNOWN`). Each
  entry was seen in debug sessions with RON Revived loaded and not loaded; the stock data files in the game folder
  were Steam's, dated 2026-11-26.
- **The play check runs about every 2 game minutes** (`devtools/rondbg/playcheck.py`, `CHECK_S`, `FIRST_S`):
  the first at 1:00 game time, then 3:00, 5:00 and so on.
- **C5 flags Caravans over the maximum too** (`devtools/rondbg/playcheck.py`, `_caravans`). The person saw 3
  Caravans out with a HUD maximum of 1 in a match, so a count over the maximum is a broken rule, as one under it
  is. Armed Caravans count as Caravans for C5 (`CARAVAN`) because a Dutch match read "Caravans 0 of a maximum 4"
  with four Armed Caravans out. Separately, Armed Merchants and the Fur Trapper (a nation's Merchant) count as
  Merchants for C3 (`MERCHANT`).

### UI

- `severeKeyFor` (`ui/js/settings.js`): the page's copy of the host's `MarkKey.SevereFallback` rule. Settings
  saved before the severe mark key existed can hold Ctrl+Shift+F10, the severe key's default, as the mark key.
  That mark key stays, and the severe mark key's default moves to Ctrl+Shift+F11; a stored severe key is never
  moved. `tests/ui/checks/you-playing.mjs` checks the three cases.
