# rondbg: runtime dependencies and packaging (for RoN-RV-Debugger)

Sources: `package.py`, `package/README.txt`, `common.py`, `paths.py`, `settings.py`, `symbols.py`, `pdbtypes.py`, `game.py`, `framebuf.py`, `capture/`, `atlas.py`, `tests/`, `dist/rondbg-2.0.0`. Measured by script, without the game or the daemon: PE imports and signatures, and first-run cache times. PyPI metadata was fetched for frida, claude-agent-sdk and mcp.

## 1. Runtime bill of materials

| Part | Version / origin | Size | Notes |
|---|---|---|---|
| Embeddable Python | 3.14.8 amd64 (`python-3.14.8-embed-amd64.zip`, 12.6 MB, from python.org, cached in `%LOCALAPPDATA%\rondbg\cache`) | ~24 MB | `python.exe`, `pythonw.exe`, `python314.dll`, `python314.zip` (stdlib), 20 `.pyd`, `libssl`/`libcrypto` (7.3 MB, needed for the HTTPS Atlas), `vcruntime140(_1).dll`. Signed by the PSF. |
| `frida` | 17.27.4, `cp37-abi3-win_amd64` (61.3 MB wheel). Copied from the build PC's user site, not pinned. Latest is 17.30.0. | 169.4 MB | `_frida.pyd`: x64, **unsigned**, still carries DWARF debug sections. It imports only `python3.dll` and system DLLs, so it is abi3. The only third-party package. |
| Frida payload | extracted each session | ~15 MB | `%TEMP%\frida-<hex>\frida-helper-x86.exe` (6.66 MB), `-x86_64.exe` (8.68 MB) and an empty `-arm64.exe`. Unsigned. The x86 helper injects into the 32-bit game. |
| `rondbg_cap.dll` | `capture/build.ps1`: `python -m ziglang cc -target x86-windows-gnu -shared -O2 -msse2 -mstackrealign -s ... -ld3d11 -ldxgi -lwindowscodecs -lole32 -luuid` (ziglang 0.17.1). Output is git-ignored. | 95,232 B | x86, unsigned. Imports only `kernel32`, `ole32` and UCRT `api-ms-win-crt-{heap,runtime,stdio}`. It reaches D3D11, WIC and WASAPI through COM and the game's swap chain. Exports `cap_init`, `cap_init_ex(pid, mute_host, audio_hooks)`, `cap_header`, `cap_audio_header`, `cap_on_flip`, `cap_error`. |
| Tool | 24 `.py` (`TOOL_FILES`) + `agent.js` (42.6 KB, read when `game.py` is imported) | ~0.4 MB | Uses only the standard library besides frida. ctypes calls `dbghelp` (`UnDecorateSymbolName`), `kernel32`, `user32`, `shell32`, `ole32`; the agent calls `dwmapi`, `bcrypt`. |
| Viewer | `viewer/index.html`, `view.js` and the page's modules (`viewer/*.js`), `view.css`, and the viewer core `ui/js/viewer-core/` | ~173 KB (page with the demo 119 KB, core 54 KB) | An open tab reloads itself when these files change. |
| `vendor/` | `pdb_types.py` (13 KB), `atlas-index.json` (1.65 MB, built by `build_index()` from the local Atlas checkout) | | The index is used only offline. |
| Agent docs | `ronplay.md` 18.6 KB (agents add to it), `ronkeys.md` 23.4 KB (from `make_ronkeys.py`, which needs a running game and `pefile`) | | |

**Game files read at runtime** (never shipped): `riseofnations.exe` (hashed), `sbl\rise_z.map` (13.5 MB), `sbl\rise.pdb` (57.3 MB; only the type stream is read), `sbl\d3dgl.map` (1.4 MB).

**First-run caches** (measured): the map index takes 0.5 s (16.0 MB `.tsv`), the d3dgl index 0.1 s, and the pdb types **9.7 s** (22.5 MB `.pickle`). Once cached, each loads in 0.1–0.2 s. The cache names carry the source file's size and mtime and are never pruned.

**Names, ports and environment variables:**
- Mutex: `Local\rondbg-daemon`.
- Shared memory: `Local\rondbg-frame-<pid>` (128 B header + 3 × 8 MiB, `RDBF` v3), the event `Local\rondbg-frame-<pid>-ready`, and `Local\rondbg-audio-<pid>` (64 B header + 1 MiB ring).
- Daemon RPC: JSON lines on `127.0.0.1:<random port>`, recorded in `%TEMP%\rondbg\port` as `{port, pid}`.
- Viewer: HTTP on `127.0.0.1:5185..5194`. Being loopback only, it triggers no firewall prompt.
- Environment variables: `RON_DIR`, `RONDBG_RUNS`, `RONDBG_ATLAS=online|bundled`, `RONDBG_USER_SHOTS`. Nothing can move `%TEMP%\rondbg`.

**Package 2.0.0:** 79 files, 196.1 MB unpacked, 74.0 MB zipped. `_frida.pyd` is 86% of the bytes.

**What the exe adds** (from PyPI metadata): `claude-agent-sdk` 0.2.189 needs Python ≥3.10.
- Its `win_amd64` wheel is **178.2 MB** because it bundles Claude Code CLI 2.1.332 in `claude_agent_sdk/_bundled/`.
- It depends on `anyio`, `jsonschema`, `sniffio` and `mcp<3`. `mcp` 2.3.0 in turn pulls `pydantic`, `pyjwt[crypto]`, `pywin32>=311`, `uvicorn`, `starlette` and `opentelemetry-api`.
- For comparison, `SC4DevTools.exe` (.NET 10, self-contained, compressed) is 50.9 MB.
- **Expect about 300 MB compressed unless setup downloads the SDK.**

## 2. The tester zip

**Build:**
1. `pwsh -File devtools/rondbg/capture/build.ps1`
2. `python -P -E devtools/rondbg/package.py [--out] [--python-zip]`

`build()` stops if the DLL has not been built or if there is no Atlas checkout above the tool. It downloads the embeddable zip matching its own Python version and adds `Lib\site-packages` to `python314._pth`. It copies `frida` and writes `rondbg.cmd` (`"%~dp0python\python.exe" -P -E "%~dp0rondbg\rondbg.py" %*`) and `rondbg-mcp.cmd`. Then it zips everything and prints the SHA-256.

**Contents:** `python/`, `rondbg/` (the tool, `viewer/`, `capture/build/rondbg_cap.dll`, `vendor/`), the two `.cmd` files, `README.txt`, `ronplay.md`, `ronkeys.md`, `licenses/`.

**The built package is stale.** It is still `rondbg-2.0.0` (2026-11-29), but `VERSION` is now 2.5.0.
- It lacks `battle.py`, `ctw.py`, `talk.py`, `units.py`, `windows.py`, `ronplay.md` and `ronkeys.md`.
- Its DLL has 4 exports and no audio.

**How a tester runs it:**
1. Unzip to a short path. A `%`, `&` or `^` in a folder name can break the `.cmd` files.
2. `rondbg start --autostart "--switch=-automation" --unpause` (20–60 s).
3. `rondbg view` opens Brave, or else the default browser.
4. `rondbg stop`.

An agent needs the tester's own Claude Code and `claude mcp add rondbg -- "%CD%\rondbg-mcp.cmd"`.

**Process model:**
- The CLI starts `python.exe -P -E daemon.py` detached and without a window (log: `%TEMP%\rondbg\daemon.log`).
- It waits up to 60 s for the port file.
- After `IDLE_S` (3600 s) without requests, the daemon stops its game, restores the settings and exits.

One run from a copy outside the project exists on this PC: `%LOCALAPPDATA%\rondbg\runs\2026-11-29-001` (stock+4gb, drew, ended by `stop`). It started at 17:16, the same minute the embeddable zip was downloaded, which fits a test of the package.

**What the README promises:** Windows 10/11 64-bit and Steam RoN EE, and nothing else.
- No writes into the game folder.
- Settings backed up and restored, even after a crash; the profile is never edited.
- Steam's overlay kept out.
- Only the stock exe and stock+4gb accepted.
- Plugin-loader mods work.
- `RON_DIR`/`config.json`; MCP; online mode with a Steam-account warning.
- Atlas online (cached a day), bundled copy offline.
- A warning that antivirus may object to Frida.

**What it changes on the PC:**
- Settings in `%APPDATA%\Microsoft Games\Rise of Nations\`:
  - `rise2.ini`: `Fullscreen=0`, window size, `Sound Enabled`, `SkipIntroMovies=1`.
  - `autostart.ini`: `USEAUTOSTART` and the overrides.
  - `rise.ini`: `AllowLogs`, with `--logs`.
  - They are backed up in `%TEMP%\rondbg\backup` with the marker `restore.json`, and restored at `stop`, at daemon exit, or at the next `start`.
  - Other files the game writes there stay; they are diffed into `run.json` and `Logs\` is copied.
- `%TEMP%\rondbg\`: port, log, caches.
- `%LOCALAPPDATA%\rondbg\`:
  - `runs\<date>-NNN\`, holding `run.json`, `actions.jsonl`, `events.jsonl`, `shots\` and `original-*.ini`;
  - `atlas-online.json`;
  - `config.json`.
- `<Pictures>\rondbg\`.
- Leftover `%TEMP%\frida-*` folders.
- No registry writes and no admin rights.

**Gaps in the README:**
- Nothing about RON Revived's PLAY button.
- The game and its plugins still write into the game folder (`loader.log`, `ron_camera.log`, `plugins\.start-marker`).

## 3. Game folder, exe check, RON Revived, symbols

**`find_game()`** tries in this order:
1. `RON_DIR`, not checked.
2. `config.json` `{"game"}`, only if `riseofnations.exe` is there.
3. The default Steam path.
4. Every Steam library, from `HKCU\Software\Valve\Steam\SteamPath`, `HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath` and `libraryfolders.vdf`.
5. Otherwise the default path, even if it is missing.

`GAME`, `MAP` and `PDB` are fixed when the module is imported. Changing the folder therefore needs a daemon restart. If the map is missing, `Daemon()` raises and the CLI waits its full 60 s. Setup should check the exe and the three `sbl` files first.

**Exe check** (every `start`):
- `current_variant()` compares the cached SHA-256 with `STOCK_SHA256`: a match means `stock`.
- Otherwise the LAA bit `0x20` at PE+22 must be set. Clearing it and the CheckSum at PE+88 must then give the stock hash: `stock+4gb`.
- Anything else raises `refusing <exe>: ... neither the stock exe nor the stock exe with the 4 GB flag`.
- `attach` only records the variant, and it hashes the file on disk.
- CBP's patched exe is refused. After Steam's Verify, the exe is `stock`.

**Start sequence:**
1. Recover an old marker (refused if its game still runs).
2. Check the variant, back up the settings, write the INIs.
3. Frida spawns the exe suspended in the game folder and loads `agent.js`.
4. `rpc.early()`: a `BCryptGenRandom` warm-up; `SteamAPI_Init` stubbed to 0 (unless `--steam`/`--online`); no focus or activation when quiet; the window cloaked with `DWMWA_CLOAK`.
5. `rpc.install(cfg)` hands over the DLL's absolute path. The agent loads it with `Module.load` on entry to `System::init`.
6. Resume; watch the start (30 s, 2 attempts); check that it draws, falling back from pointer to patch.

Online mode needs Steam running. The game folder's `steam_appid.txt`, which is present, stops a relaunch through Steam.

**Symbols:**
- 15 `AGENT_SYMBOLS` by mangled name, plus field offsets from the pdb.
- `d3dgl` offsets from 0x10000000: `is_active` 0xFB36C, `dont_minimize_on_tab` 0xF50E4, `on_activate` 0x12650, `is_window_active` 0xC530, `flip` 0x23290. `D3DGL_ORIGINAL` holds the expected byte patterns.
- Hard-coded: `AUTOMATION_FLAG_VA` 0xE38B70 and `MP_FLAG` (game+0x820 & 4).
- Neither the `sbl` files nor caches made from them may be shipped.

**RON Revived:**
- rondbg spawns the exe in its own folder, so `shfolder.dll` and the plugins load, and RON Revived passes the exe check.
- The live install (2026.12.01) has `play_button=1` (`ron_camera.ini` line 388).
  - Every headless autostart (`start`, `restart`, New battle) then waits at PLAY, which neither a virtual click nor Enter reaches.
  - These are the exe's own users. Offer to set it to 0 (a write into `<game>`, so ask first), or have rondbg press PLAY.
- `<game>\plugins\.start-marker` is written while plugins load and removed at the main menu.
  - If a start finds it, that start loads **no plugins**.
  - rondbg never checks for it, and a run killed before the menu leaves it behind.
  - One is present now (21:50; a game may be running).

## 4. Risks for a single-file desktop app

**Antivirus and signing**
- The program behaves like a dropper and an injector:
  - it unpacks executables;
  - it spawns a game suspended;
  - Frida runs unsigned helpers from `%TEMP%`, injects code and hooks APIs;
  - an unsigned DLL loads into the game.
- Defender allowed all of this here across hundreds of runs. ASR "prevalence" rules and other antivirus products may not.
- Signed: `python.exe`, `python314.dll`, `libcrypto-3.dll` (PSF) and `vcruntime140.dll` (Microsoft). Unsigned: `_frida.pyd`, the Frida helpers, `rondbg_cap.dll`.
- **Smart App Control** (Windows 11 22H2+, when enforcing) blocks "unknown, unsigned code", DLLs included. The Frida helpers are generated at runtime, so our own signature cannot cover them. Untested.
- SmartScreen warns on the first run of any downloaded unsigned exe.
- Signing (Microsoft Learn):
  - Azure Artifact Signing, about $9.99/month (organisations in US/CA/EU/UK, individuals in US/CA);
  - or an OV certificate, $150–300/year.
- Avoid PyInstaller/Nuitka onefile:
  - their bootloaders are frequent false positives;
  - they unpack ~200 MB on every launch;
  - when frozen, `sys.executable -P -E daemon.py` breaks.

**`%TEMP%` litter and state**
- Frida does not clean up after itself here: 335 `%TEMP%\frida-*` folders, **4.65 GB**, over 2026-11-24..30. rondbg never closes Frida's device manager.
- 46 of those folders also hold a 7.2 MB unsigned `idund.exe` of unverified origin.
- The INI backups and `restore.json` live in `%TEMP%`. If Storage Sense runs between a crash and the next start, the user's original settings are gone.
- The pdb cache is a pickle loaded from a user-writable folder.
- Recommendations:
  - Keep the runtime and all state in `%LOCALAPPDATA%\RoN-RV-Debugger\` (`engine\<ver>\`, `state\`, `runs\`, `WebView2\`, as SC4-DevTools does).
  - Prune stale `frida-*` folders at start.
  - Setting `TEMP` for the engine probably moves Frida's extraction too (verify).
- .NET unpacks its native libraries to `%TEMP%\.net\` unless `DOTNET_BUNDLE_EXTRACT_BASE_DIR` is set.

**Path length**
- The deepest packaged path is 78 characters relative to the package root.
- Under `C:\Users\<name>\AppData\Local\RoN-RV-Debugger\engine\<ver>\` it stays below 260. Keep version folder names short; `LongPathsEnabled` is off by default.

**Embeddable Python quirks**
- The `._pth` file switches Python to isolated mode:
  - `PYTHONPATH` and the user site are ignored;
  - **`.pth` files are not processed**, because `import site` is commented out;
  - the script folder is not put on `sys.path`, so every entry script inserts itself, and a new agent host must too.
- `package.py` writes `\r\r\n` line endings into the `._pth` (a text-mode write of `'\r\n'`). It seems harmless in practice, but should be fixed.
- There is no pip, so packages are copied in at build time.
- `mcp` needs `pywin32`, whose `.pth` and `pywin32_system32` folder are ignored. Uncomment `import site`, or list pywin32's folders in the `._pth`.
- Native wheels (`pydantic-core`, `rpds-py`, `cryptography`) must be `cp314-win_amd64`.
- Precompile `.pyc` files, and start Python windowless (`pythonw.exe` or `CREATE_NO_WINDOW`).

**Updating the engine**
- The daemon runs the code of the folder it started from. An update is: replace the files, then `shutdown`.
- The mutex, `port` and `restore.json` are shared with a developer's CLI, and the first daemon to start wins. `port` and `status` report no version or code path; add both, so the host can spot a stale daemon.
- Swap engine folders only while no game runs. Sign or hash the updates.
- Keep the user's `ronplay.md` outside the engine and merge new tips into it rather than overwriting it.

**Windows 10**
- **WebView2.** It is built into Windows 11, but "may be missing on clean Windows 10 installs … or LTSC editions".
  - Detect it with `GetAvailableBrowserVersionString()` or the `pv` value under `HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}` (or HKCU).
  - If missing, offer `MicrosoftEdgeWebview2Setup.exe /silent /install`, or a `--browser` fallback.
  - Load `http://127.0.0.1:5185/` directly: `viewer.guard()` refuses an origin such as `https://app.local`.
- **.NET 10** officially supports Windows 10 only in its LTSC/Enterprise editions. Home and Pro 22H2 will probably work, but unsupported.
- Python 3.14, Frida and the UCRT DLL are fine. Check before moving past Python 3.14.
- Headless drawing (with `DWMWA_CLOAK`, available since Windows 8) was measured only on Windows 11 build 26200.

## 5. Tests and a packaged smoke test

`cd devtools/rondbg; python -P -E -m unittest discover -s tests`: 18 files and **195** test methods (the README says 180). No game process is needed.

The suite is not self-contained:
- Seven files load the real map and pdb at import.
- `test_d3dgl` needs `pefile` (not packaged) and imports `frida`.
- `test_talk` starts a real `ViewerServer` on port 5300.
- The caches are shared with the live `%TEMP%\rondbg`.
- None of it ships in the zip.

It covers symbols, pdb types, paths, INI backup and recovery, the rules, and daemon replies (with `FakeGame`/`FakeRpc`). It also covers start flags, d3dgl offsets, shared memory (read against fake writers), input encoding, the viewer's guard and streams, and the MCP protocol and schemas. The rest: the inbox and POST routes, zoom/crop, play modes and online starts.

Nothing tests Frida injection or a real start. Those were checked in runs 2026-11-29-072..099 and 2026-11-30-045..048.

**Smoke test for the packaged app:**
1. Import every module and `frida` under the embedded Python.
2. Run `test_mcp` (`mcp_server.handle` with `FakeDaemon`).
3. Run `test_framebuf`.
4. Run `test_exe`, then a real `current_variant()`.
5. Run `Symbols.load`, `PdbTypes.load` and `d3dgl_offsets()` against the pinned offsets. This proves the user's `sbl` files match and warms the caches.
6. Run `test_settings`.
7. Live: `start --autostart --switch=-automation --unpause`, then `status` (drawing, DLL, audio), `look` (no OLD PICTURE), `state`, `stop`. Check `run.json` `end.restored` and that `restore.json` is gone.

Side finding: in `notes/headless-play.md` (~line 377), the `\r` in `%LOCALAPPDATA%\rondbg\runs` became line breaks. Fixed 2026-12-09, when that section moved to `notes/archive/headless-play-history.md`.
