# Developers

How to build RoN-RV-Debugger, run it from the repository, test it, and bring rondbg changes into the
engine. The design is in `docs/design.md`; `README.md` is for the people who get the exe.

## The repository

| Folder | What |
|---|---|
| `src/RoNRVDebugger/` | the C# host: the window (WebView2), the loopback server, the engine process, the terminal (ConPTY), setup |
| `ui/` | the window's page (HTML, CSS, JavaScript; `vendor/xterm/`) |
| `engine/` | the engine, begun as a copy of rondbg and now its own (Python, Frida, `agent.js`, the capture DLL's source in `capture/`) |
| `agent/` | the template for the agent's workspace (CLAUDE.md, notes, skills, agents, settings) |
| `tools/payload.py` | assembles the payload that the exe carries |
| `notices/`, `NOTICE.md` | the third-party licences |
| `tests/` | host tests (`RoNRVDebugger.Tests`), UI checks (`ui`), agent pack tests (`agent`), build tests (`build`) |

The version is set in one place, `<Version>` in `src/RoNRVDebugger/RoNRVDebugger.csproj`. The payload
build writes it to `engine\version.txt`, and the host passes it to the engine as `RVDBG_VERSION`.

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

1. The capture DLL: `engine\capture\build.ps1` writes `engine\capture\build\rondbg_cap.dll`.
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

## Tests

`build.ps1 -Test` runs these, in this order, before it builds the payload:

| Suite | Command | What |
|---|---|---|
| engine | `cd engine; python -P -E -m unittest discover -s tests` | the copied rondbg tests plus app mode, setup-check, talk and viewer changes, and Wire play: the switches (`test_modes`), orders, sight, the In sight limits, events, `can`, game text and chat, buttons (`options`, `order use`), `sites`, `cities`, groups, idle and
working counts, merged events, income per minute and `wait seconds` (599 tests; some run parts of `agent.js` in Node on fake memory, and are skipped when Node is not on PATH) |
| agent | `python -P -E tests\agent\test_pack.py` | the workspace template: files, sizes, tool names, no machine-specific text |
| build | `python -P -E tests\build\test_payload.py` | the payload script, with fake inputs and no downloads |
| host | `dotnet test tests\RoNRVDebugger.Tests` | settings, guard, single instance, runtime and unpacking, engine process, Claude Code launch, workspace writer |
| UI | `node tests\ui\ui-check.mjs http://127.0.0.1:<port> build\ui-check` with `tests\ui\fake_backend.py --port <port>` running (`build.ps1` picks a free port) | headless Edge loads every screen and saves screenshots at 1600 and 1100 px; it checks where the regions sit (the panel under the game viewer, beside the setup), the panel (tabs, ``Ctrl+` ``, maximize, its top edge) and the Guide (a frame per region, no tag over another) |

After the payload is built, `-Test` also runs `python -P -E tests\build\check_payload.py` on the real
payload: the layout the runtime needs (and no `engine\tests`, `__pycache__` or `*.pyc`),
`engine\version.txt` against the csproj, the notices, the payload's own `python.exe` (its version, frida's
version and that frida comes from the payload, and that every engine `.py` compiles), and that the zip
holds exactly the folder's files with `payload.build` as the start of its SHA-256.

None of the suites starts the game. Live checks with the game (setup against a real install, New battle,
Restart, End, CtW, picture and sound, the Claude Code panel) are done by hand on a PC with the game.

## The engine and rondbg

`engine/` began as a copy of rondbg 2.5.0 (plus numbered Talk messages and `reply --to`), and the
app-mode changes sit in few places (`engine/appmode.py` and marked call sites). Since 2026-12-02 it
goes its own way: rondbg is no longer developed, and nothing is ported in either direction. Change the
engine here directly. `engine/UPSTREAM.md` keeps the copy's history and what differs from rondbg.

## Wire play and Sight: how the pieces fit

The design is `docs/wire-play.md`; the engine facts behind it are in `docs/research/orders.md` (each
order's command byte, argument layout and `issue_*` address, the group, the 0x200-byte package, where
in the loop) and `docs/research/events-sight.md` (the sight tests, the hooks behind each event, the
debug-output writers, the script-function classes). The same facts are on the Engine Atlas.

A request from the agent goes: `Daemon.handle` -> `mode_of(op, args)` (`rules.MODE_TABLE`, only during a
match) -> refused with `rules.refusal`, or the op runs with the mode in `self._tl.mode`. Then:

| Piece | Python | In the game (`agent.js`) |
|---|---|---|
| The switches | `rules.py` (`MODE_TABLE`, `COMBINATIONS`), `daemon.py` (`mode_of`, `set_play_mode`, `set_sight`, `_tell_modes`), `viewer.py` (`/api/playmode`, `/api/knowledge`) | none |
| Orders | `orders.py` (`VERBS`, `SPECS`, `plan`, the reply lines, `GameWorld`), `PlayOps.op_order` and `op_army` in `play.py` | the `order` job, section `// ---- Orders` |
| Sight | `sight.py` (`check`, `sees`, `mark`), the `_filtered()` reads in `play.py`, `tiles.insight_view` | the `sees` job, section `// ---- Sight` |
| In sight limits | `sightlimits.py` (checks), `sightlimits_data.py` (tables), `make_sightlimits_data.py` (generator) | the hooks' `owner` record and the debug-output `caller` |
| Events | `events.py` (config, filter, lines), `Daemon._events_sync` and `op_events` | section `// ---- Events`, `evPoll()` in `pump()`, rpc `eventsOn` / `eventsDrain` |
| Game text (notices, chat) | `gametext.py` (`Notices`, `notice_lines`, `chat_text`, `SYMBOLS`), `Daemon._gametext_sync`, `_on_gametext`, `op_notices`, `op_chat`; the `chat` inbox kind in `talk.py` | section `// ---- Game text`, rpc `gametextOn`, the `chat` job |
| Buttons (`options`, `can`, `order use`) | `buttons.py` (names, matching, lines), `PlayOps.op_options` / `op_can` / `_plan_use`, `orders.plan_use` and `USE_SPECS`; design `docs/buttons.md`, engine facts `docs/research/buttons.md` | the `options` job (`optionsQuery`: the local selection slot and the Options list saved, `SelectGroup::make_options`, both written back and compared), the order job's `leader` path (Market) |
| `sites`, `cities` | `tiles.py` (`site_candidates`, `rank_sites`, `mask_box`), `cityplan.py`, `PlayOps.op_sites` / `op_cities` | the `sites` job (`sitesQuery`, in the tile query section; `first_only` for cities) |
| Idle, working, groups, income, wait | `PlayOps._idle_citizens`, `_add_working`, `op_group` / `_expand_ids`, `income_per_minute`, `Daemon._wait_seconds` | the `working` and `income` jobs (Orders section) |
| Starts | `battle.py` (`agent_options`, `quick_match`), `daemon.op_quick_match`, `gamekind.py` (the roll in the status row) | none |

Rules that hold across them:

- **Fail closed on In sight.** A read the sight job did not answer is not seen; an unclassified script
  function, path, console command, hook class or log writer is refused or hidden. A new op needs a row
  in `MODE_TABLE` (`test_modes` fails otherwise), and a new filtered or limited op stays refused until it
  is added to `rules.FILTER_BUILT` or `LIMITS_BUILT`.
- **The same words for hidden and missing** (`orders.HIDDEN`), so a refusal tells nothing of the fog.
- **Orders write only their own Group buffer** and call the game's `issue_*`; never a script function or
  a memory write, and never the selection or the camera.
- **Call only named functions.** The jobs call a virtual slot only when it holds the function the map
  names (`sight.allowed_functions`, the cost and pay slots), else they answer null.

### The sight-limits table

`engine/sightlimits_data.py` holds hand-made tables plus a generated block: the 873 script functions with
their player, object and tile argument positions and their class. The block comes from
`docs/research/script-functions-sight.tsv`:

```
python -P -E engine/make_sightlimits_data.py           # rewrite the block between its markers
python -P -E engine/make_sightlimits_data.py --check   # exit 1 when the block is not current
```

Change the classification in the `.tsv` (its header says how it was made), never in the block; the
hand tables around the block (`SEEN_OBJECT_OK`, `OWN_ROOTS`, `LEADER_MEMBERS`, the console and log
lists) are edited in place, each with its reason. `test_sightlimits` fails when the block is stale.

## You play: how the pieces fit

Design `docs/you-play.md`, plan `docs/plans/2026-12-07-you-play.md`.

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
  in memory at `Game::run`'s test `0x0058473A`, put back at the first `Game::loop`, and taken out around
  every `PlayerProfile::save`, `0x005D1340`, while forced), every command of the console seat
  (`CommandPackage::process`, `0x0094A700`, on leave: length, bytes, the group's types; camera and player
  speed, `YOU_SILENT` = `commands.SILENT`, are never sent),
  `Error::report` (`0x00A2E550`; the level is the sixth argument, `args[5]`), message boxes (logged,
  never answered), and a 100 ms poll for the match, pause, speed, focus and an open game window in a
  match. End, Restart and a new start run `RecordGame::close` on `record_game` first (job
  `you_record_close`), as `Game::run` does at every match end: the window's close does not end a match,
  so the game is killed and its replay would stay plain.
- **The Recorder** (`engine/youplay.py`) writes `timeline.txt`, takes the screenshots (the capture ring
  of small JPEGs at 4 a second, the full-size shot of the next frame; a PNG too big for its 8 MiB slot is
  retried as JPEG), and writes `summary.txt` and the run's `run.json` fields at the end. The game's
  messages reach it through a queue and its own thread (`Daemon._you_feed_loop`): `Game.on_you` runs on
  Frida's message thread, which also delivers every RPC reply, so an RPC made there (the command
  decoder's type names) waits forever and stops the whole engine. Never call the game from a message
  callback. The daemon's 1 s tick also drains the event ring into the timeline (the person's events as
  In sight shows them); the raw entries wait for the agent's `events`, so neither loses any.
- **Commands** (`engine/commands.py`, names `engine/command_names.py`): the interface sends
  `process_camera` every frame and `process_player_speed` every 8 frames by itself; both are silent.
  `tests/fixtures/you-commands-2026-12-07.jsonl` is a real stream (`test_real_packages_decode`).
- **Capture cost**, measured live at 3840x2160 (2026-12-07): 3 µs per copied frame on the game's thread,
  31 ms per JPEG on the capture thread at the ring's 4 a second; a 4K ring frame is about 560 KB, so a
  trigger writes about 11 MB. A 4K PNG does not fit the 8 MiB slot: the capture DLL (version 4) answers
  such a shot with `png_size` 0 and goes on (version 3 stopped all capture).
- **Live checks** run the engine alone with the dev gate off, so the builder can drive a You game:
  `RVDBG_STATE=<scratch> RON_DIR=<game> RVDBG_YOU_DEV=1 python -P -E engine/rondbg.py start --autostart
  --you`. `RVDBG_YOU_DEV=1` lifts the You gate for the CLI; never set it in the app. After changing engine
  code, `shutdown` before the next start: any command (`restore` included) starts a daemon on the code
  of that moment.

## Notices

Every third-party part that ships, in the exe or the payload, needs a line in `NOTICE.md` (version,
licence, where it sits, source) and its full licence text in `notices\`. The `notices\` folder ships in
the payload. When a part's version changes, check whether its licence file changed with it.

## Text files

All text files are CRLF (`.gitattributes`: `* text=auto eol=crlf`). Convert files that an editor or a
tool wrote with LF before you commit.
