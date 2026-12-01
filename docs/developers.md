# Developers

How to build RoN-RV-Debugger, run it from the repository, test it, and bring rondbg changes into the
engine. The design is in `docs/design.md`; `README.md` is for the people who get the exe.

Lines marked *(to confirm after the merge)* describe parts that are still being built in parallel and
may change when they come together.

## The repository

| Folder | What |
|---|---|
| `src/RoNRVDebugger/` | the C# host: the window (WebView2), the loopback server, the engine process, the terminal pane, setup |
| `ui/` | the window's page (HTML, CSS, JavaScript; `vendor/xterm/`) |
| `engine/` | the engine, copied from rondbg (Python, Frida, `agent.js`, the capture DLL's source in `capture/`) |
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
powershell -File build.ps1 [-Test] [-NoCapture]
```

The steps, in order:

1. The capture DLL: `engine\capture\build.ps1` writes `engine\capture\build\rondbg_cap.dll`.
   `-NoCapture` skips this step and uses the DLL already there *(to confirm after the merge)*.
2. The payload: `python -P -E tools\payload.py --out build\payload --zip build\payload.zip`.
3. The zip and its build id: `build\payload.zip` and `build\payload.build` (written by step 2).
4. `dotnet publish -c Release -p:PayloadZip=...`: a self-contained single-file exe that carries the
   zip as an embedded resource *(the property name: to confirm after the merge)*.
5. The exe is copied to `dist\RoN-RV-Debugger-<version>.exe`.
6. The size is printed (about 120 MB).

`-Test` also runs the test suites below *(where in the order: to confirm after the merge)*.

Outputs (all git-ignored):

| Path | What |
|---|---|
| `build\payload\` | the payload as a folder: `python\`, `engine\`, `ui\`, `agent\`, `notices\` |
| `build\payload.zip` | the same, zipped; the exe embeds it |
| `build\payload.build` | the build id: the first 12 hex characters of the zip's SHA-256 |
| `dist\RoN-RV-Debugger-<version>.exe` | the program |
| `.cache\` | the downloaded Python zip and frida wheel |

At start, the exe unpacks the payload once per build id into
`%LOCALAPPDATA%\RoN-RV-Debugger\runtime\<build>\` and keeps the newest two builds.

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
- `--verify-host` opens the window, checks that the page reaches the host and the engine, and exits 0 or
  1. Run it on a built exe: `dist\RoN-RV-Debugger-<version>.exe --verify-host --home <dir>`.
- `--engine-http <url>` points the host at an engine that is already running *(to confirm after the
  merge)*.

For UI work without a game, `python -P -E tests\ui\fake_backend.py --port 5290` serves the host API and
the engine routes with canned data.

## Tests

| Folder | Command | What |
|---|---|---|
| `engine` | `cd engine; python -P -E -m unittest discover -s tests` | the copied rondbg tests plus app mode, setup-check, talk and viewer changes |
| `agent` | `python -P -E tests\agent\test_pack.py` | the workspace template: files, sizes, tool names, no machine-specific text |
| host | `dotnet test tests\RoNRVDebugger.Tests` | settings, guard, single instance, runtime, engine process, Claude Code launch, workspace writer |
| `ui` | `node tests\ui\ui-check.mjs http://127.0.0.1:5290 tests\ui\out` (with the fake backend running) | headless Edge loads every screen and saves screenshots at 1600 and 1100 px |
| `build` | `python -P -E tests\build\test_payload.py` | the payload script, with fake inputs and no downloads |

The exact commands `build.ps1 -Test` runs are *to confirm after the merge*. None of the suites starts the
game. Live checks with the game (setup against a real install, New battle, Restart, End, CtW, picture
and sound, the agent pane) are done by hand on a PC with the game.

## Bringing rondbg changes into the engine

`engine/` is a copy of rondbg 2.5.0 (plus numbered Talk messages and `reply --to`). It keeps rondbg's
module and function structure, and the app-mode changes sit in few places (`engine/appmode.py` and
marked call sites), so later rondbg fixes can be ported. `engine/UPSTREAM.md` records the base commit,
the commit it is synced to, and the steps:

1. list rondbg's commits since the synced one;
2. apply each commit's diff with the paths mapped from rondbg's folder to `engine/`;
3. keep the app-mode lines;
4. run the engine tests;
5. update "synced to".

## Notices

Every third-party part that ships, in the exe or the payload, needs a line in `NOTICE.md` (version,
licence, where it sits, source) and its full licence text in `notices\`. The `notices\` folder ships in
the payload. When a part's version changes, check whether its licence file changed with it.

## Text files

All text files are CRLF (`.gitattributes`: `* text=auto eol=crlf`). Convert files that an editor or a
tool wrote with LF before you commit.
