# SC4-DevTools desktop host: the template for RoN-RV-Debugger

Source: `C:\Users\minus\Projects\SC4-DevTools\repo\SC4-DevTools` at `0b3c183` (2026-11-14; all 48 commits by the RoN repos' author). Host code: `src\SC4DevTools\`.

## 1. Architecture

**Startup (`Program.Main`, `[STAThread]`).** First call: `SetProcessDpiAwarenessContext(-4)` (per-monitor v2, so window and capture sizes are physical pixels). Args: `--browser`, `--port N` (1024-65535, else `ArgumentException`), `--research <folder>`, `--verify-host`. Order: `HostLog.Write("Starting ... from <exe>")`, then `UiFiles.Unpack()`, then `new GameLink(new GameSession(<data>\sessions), <data>)` and `link.Start()` (resumes an old session and starts a 1 Hz watcher), then `AppServer.StartAsync(browser ? port : 0, ui, link, research)`, then either the browser host or `new DesktopWindow(server, verify).Run()`. `finally`: `link.WhenCommandsDoneAsync()` (never exit with a command at the game: the game hangs), then `server.DisposeAsync()`, then `link.StopAsync()`. `catch`: host log, then `MessageBoxW(..., 0x10)` (skipped in `--browser`/`--verify-host`), exit code 1.

**Window (`DesktopWindow.cs`): raw Win32 plus `CoreWebView2Controller` on its HWND. No WinForms, no WPF.**
- `RegisterClassExW("SC4DevToolsWindow")`, icon resource 32512 (the SDK's `ApplicationIcon`, `mark.ico`), `CreateWindowExW(WS_OVERLAPPEDWINDOW 0x00CF0000, CW_USEDEFAULT, 1500x960 physical px)`, `ShowWindow`, then a `GetMessageW` pump. The WndProc delegate is kept in a field (`procedure`) so the GC can't collect it.
- `WindowContext : SynchronizationContext` queues callbacks and wakes the pump with private message `0x8001`, so every `await` continuation returns to the STA thread (WebView2 calls must stay on the thread that created it).
- WndProc: `WM_SIZE` sets `controller.Bounds` to the client rect; `WM_CLOSE` calls `RequestClose()`; `0x8002` (CloseNow) calls `DestroyWindow`; `WM_SETFOCUS` calls `MoveFocus(Programmatic)`; `WM_DPICHANGED` applies the suggested rect; `WM_DESTROY` sets `closed`, then `controller.Close()`, then `PostQuitMessage`.
- `CoreWebView2Environment.CreateAsync(userDataFolder: %LOCALAPPDATA%\SC4-DevTools\WebView2)`, or `%TEMP%\SC4DevTools-hostcheck-<guid>` for `--verify-host`. No `CoreWebView2EnvironmentOptions`. `DefaultBackgroundColor = (219,230,236)`, the page's `--chrome`, so nothing flashes.
- Hardening: `AreDefaultContextMenusEnabled`, `IsStatusBarEnabled`, `AreHostObjectsAllowed`, `IsZoomControlEnabled`, `AreBrowserAcceleratorKeysEnabled` all false. `NavigationStarting` cancels anything but `https://app.local` (default port). `NewWindowRequested` sets Handled; `PermissionRequested` denies; `DownloadStarting` cancels. `NavigationCompleted` is logged.

**How UI files are served.** `Ui\**` is embedded as managed resources (`LogicalName="Ui/<path>"`). `UiFiles.Unpack()` writes them once per build to `%LOCALAPPDATA%\SC4-DevTools\ui\<ModuleVersionId:N>\`: into `<folder>-<pid>` first, then `Directory.Move` (the loser of a race deletes its copy), then deletes the other builds' folders. The comment says why: "WebView2 maps a virtual host to a real folder". Then `SetVirtualHostNameToFolderMapping("app.local", folder, DenyCors)` and `Navigate("https://app.local/index.html")`. No Kestrel is involved for files in desktop mode.

**How JS talks to the host.** Over a fetch bridge, not host objects:
- The script is injected before any page script: `AddScriptToExecuteOnDocumentCreatedAsync("window.sc4Session=<token>; window.sc4Desktop=true; window.sc4ApiBase='https://api.app.local';")`.
- `Ui\api.js` prefixes every call with `sc4ApiBase` and sends header `X-SC4-Session`.
- `https://api.app.local/*` is an unmapped origin caught by `AddWebResourceRequestedFilter(..., All, All)` and handled by `ForwardApiRequest`. That handler allows only GET/POST/OPTIONS under `/api/`, requires `Origin: https://app.local` and the token (403 otherwise), and answers OPTIONS with 204. Everything else it replays to Kestrel (`server.Address + PathAndQuery`) with an `HttpClient` that has an infinite timeout ("a command's reply waits for as long as a dialog is open"). It **buffers** the reply (`ReadAsByteArrayAsync`) and returns `Environment.CreateWebResourceResponse(new MemoryStream(bytes), status, ..., headers)` with CORS headers, the htmx `HX-*` headers among them. If Kestrel fails, the page gets 503.
- Why a separate origin, in the code's comment: "Mapped virtual hosts bypass WebResourceRequested, so the API needs a separate unmapped origin."
- `postMessage` is used once: the page sends `{type:'shell-ready', api:<HTTP status of the first /api/state>}`, which the host logs and which drives `--verify-host`. Host to JS: `ExecuteScriptAsync("window.sc4AskClose && window.sc4AskClose()")`.

**Local server (`AppServer.cs`).** `WebApplication.CreateSlimBuilder`, providers cleared, Kestrel `Listen(IPAddress.Loopback, port)` with port 0 (ephemeral) unless `--browser --port`. The token is `Convert.ToHexString(RandomNumberGenerator.GetBytes(32))`, new on every start.
- Guard middleware: `Host` must be exactly `127.0.0.1:<own port>` (so `localhost` is refused); `Origin` must be empty, the server's own address or `https://app.local`; `Sec-Fetch-Site: cross-site` gets 403. Sets `nosniff`, `no-referrer`, `no-store`. `/api*` without the token gets 401.
- Routes: `GET /session.js` (dynamic token; beats the static `Ui/session.js`), `/api/state`, `/api/game/frame.png` (503 with no window), `POST /api/game/*` (input, command, start, quit, load, save, speed, press, window, end-process), `POST /api/app/close`, `GET /api/ui/{panel}` (htmx HTML fragments from `Views\Panels.cs`, every value `HtmlEncode`d). Static files: `PhysicalFileProvider` over the unpacked folder.
- `Act()` turns `InvalidOperation/Argument/IO/Timeout/Socket` exceptions into `409 {error:"<plain sentence>"}`, which the UI shows as a toast.

**`--browser` mode.** The same Kestrel serves the UI and API at `http://127.0.0.1:<port>`. The page reads its token from `/session.js`, and `api.js`'s base is `''`. There is no window and the process runs until killed. It is the debug path (devtools are off in the window) and the test target.

**`--verify-host`.** Opens the real window with a throwaway profile. When the page posts `shell-ready` with `api==200`, the window is destroyed and the exit code is 0. Any other status, or no ready message within 20 s (`VerifyWithinDeadline`), gives exit 1 with no message box. It is an end-to-end smoke test of the runtime, mapping, bridge and token.

**Single instance: none.** There is no mutex. Two instances share the WebView2 profile and the `sessions\` records, and each gets its own port and token.

**Closing.** `RequestClose`: if `State.Phase=="ready" && OffScreen` (a hidden game would be stranded) or `CommandBusy`, the page's modal asks "Stay open / Close and leave it hidden / Put it on-screen and close" (or "Close when it answers"). The choice comes back as `POST /api/app/close {showGame}`, which raises `CloseConfirmed`, which posts `0x8002`, which runs `DestroyWindow`. Otherwise the window is destroyed at once.

**Logs (`HostLog.cs`).** `%LOCALAPPDATA%\SC4-DevTools\logs\yyyy-MM-dd-nnn-host.log`, one per start, next free number, never overwritten. Lines are `<ISO time> [<pid>] <text>`. IO errors are swallowed. Real lines on disk: start path, `WebView2 navigation completed.`, `Interface ready; local API HTTP 200.` The game-side Output lines (`GameLink.Say`) are in memory only, in an unbounded list.

**Crash recovery of the game's settings (`GameSession.cs`).** `Begin()` writes `sessions\<date>-<nnn>-session\session.json` (`Record(Plugins, Config, Apps, ProbePlaced)`) **before** touching anything, then backs up `SimCity 4.cfg`, the config logs and any same-named `play_probe.dll`, and places the probe. `Finish()` restores each through `Attempt()`, reporting a failure as a sentence ("Copy it back by hand from ..."), then renames the record to `finished.json`. On start, `session.Resume()` picks the newest folder still holding `session.json`; the 1 Hz watcher finishes it once no game process exists. City saves are copied to `<date>-<nnn>-city\` before a load and never restored automatically.

**Where its files are.** `%LOCALAPPDATA%\SC4-DevTools\` holds `logs\` (20 files), `sessions\` (69 folders), `ui\d49a4112...\`, `WebView2\EBWebView`, `last-city.txt` and a stale `DesignPrototype\`. Nothing is written next to the exe.

## 2. Reuse for a RoN app

| File | Verdict |
|---|---|
| `DesktopWindow.cs` | Nearly verbatim after renames. **But its buffered bridge can't carry rondbg's streams** (§5.1). |
| `WindowContext`, Win32 P/Invokes, DPI and focus handling | Verbatim. |
| `HostLog.cs` | Verbatim; already follows the project's `yyyy-mm-dd-nnn-name` rule. |
| `UiFiles.cs` | Verbatim if the window keeps a virtual-host mapping. |
| `Program.cs` | Skeleton verbatim (args, error box with fallback hint, `finally` order); replace `GameLink`. |
| `AppServer.cs` | Keep the guard, token, `Act()` 409 pattern and `/session.js` trick; replace every route. rondbg's viewer already has the same guard minus the token (user choice 2026-11-30). |
| `GameSession.cs` | Reuse the pattern for RoN's files: `rise2.ini`, `autostart.ini`, anything placed in `<game>`. |
| `Ui\api.js`, `session.js` | Verbatim after renames. |
| `tests\shell\*.mjs` | Reuse the approach: raw CDP, no npm dependencies. |
| `build.cmd`, csproj | Reuse, with the payload adapted (§3). |

**SC4-specific:** everything under `Game\` (Steam `-applaunch 24780`, off-screen window at x=-6000, `PrintWindow` capture, posted `WM_*` input, command port 50020, probe port 50021, version 1.1.641), `Views\Panels.cs`, `Research\ResearchFolder.cs`, and most of `app.js`, `map.js` and `charts.js`. rondbg's engine differs in kind: Python plus Frida (`game.py`: `spawn`/`attach`) with `capture\build\rondbg_cap.dll`. SC4 has no injector; the game loads its 32-bit probe from Plugins.

## 3. Build and publish

- **csproj:** `Sdk="Microsoft.NET.Sdk.Web"`, `WinExe`, `net10.0-windows`, `win-x64`, `Nullable`, `ImplicitUsings`, `EnableDefaultContentItems=false`, `Version 0.1.0`, `ApplicationIcon mark.ico`, `PackageReference Microsoft.Web.WebView2 1.0.4314.35`.
- **Release only:** `SelfContained`, `PublishSingleFile`, `IncludeNativeLibrariesForSelfExtract`, `EnableCompressionInSingleFile`, `DebugType none`. No trimming, no ReadyToRun.
- **Target `RemoveUnusedWebViewControls`** drops the package's `Microsoft.Web.WebView2.Wpf`/`.WinForms` references before `ResolveAssemblyReferences`, since the host uses only Core.
- **build.cmd:** builds the probe (`tests\probes\play-probe\build.cmd`: vswhere, then `vcvarsamd64_x86.bat`, then `cl /O2 /MT /EHa /LD ... /MACHINE:X86`) unless `noprobe`. Then `dotnet publish ... -c Release -p:EmbedProbe=%EMBED% -o bin\SC4DevTools`, then `del web.config *.xml *.json`, because the Web SDK leaves those beside the single file.
- **Native payload:** `play_probe.dll` is an `EmbeddedResource` (`LogicalName="probe/play_probe.dll"`, only when `EmbedProbe=='true'`); `GameSession.HasProbe` checks `GetManifestResourceInfo`. On Start with "probe" ticked it is written into the game's Plugins and removed after the run.
- **Size:** `bin\SC4DevTools\SC4DevTools.exe` = 50,887,981 bytes (48.5 MiB, 2026-10-31). The app's own parts total about 1 MB; the rest is the bundled .NET plus ASP.NET Core runtime.
- **Native DLLs in the bundle** (`WebView2Loader.dll`) are extracted under `%TEMP%\.net\...` before start (Microsoft single-file docs; `DOTNET_BUNDLE_EXTRACT_BASE_DIR` overrides). There is no such folder on this PC now. Since .NET 10, a single-file app no longer searches its own folder for native DLLs unless the import's search path includes `AssemblyDirectory`.
- **GC:** the Web SDK defaults to Server GC. The prototype's runtimeconfig shows `"System.GC.Server": true`, and the csproj doesn't override it.
- **WebView2 runtime check: none.** Without the runtime, `CreateAsync` throws, the already-shown window is destroyed, and the box says "WebView2 initialization failed", that the WebView2 Runtime is needed, and suggests `--browser --port 5184`. Exit 1. Microsoft advises calling `CoreWebView2Environment.GetAvailableBrowserVersionString()` first and offering the Evergreen bootstrapper (`MicrosoftEdgeWebview2Setup.exe /silent /install`); the runtime ships with Windows 11 but can be missing on clean Windows 10, Server or LTSC.
- **Design prototype** (`bin\design-prototype`, git tag `design-prototype`, 2026-10-25): a framework-dependent build of loose files (162 KB apphost, `SC4DevTools.dll`, WebView2 Core, `WebView2Loader.dll`, an editor-oriented `Ui\`; mock endpoints `/api/mock/check|build`).

## 4. UI style

- **Layout** (`.app-shell` grid rows `36px 52px 1fr 26px`):
  - Menu bar: brand mark and File/Game/View/Help popovers (`role=menu`, kbd hints).
  - Workspace bar: city tag (name and state) and a toolbar (Start game (primary), Load city, Save city, Quit game).
  - Workspace: grid `var(--left) 5px minmax(320px,1fr) 5px var(--right)`. Sidebar panel tree; centre tabs and panels; right column with the game view on a dark bezel (canvas, click ripple), an amber dialog bar ("The game is asking" plus its buttons), and controls (connection dot, Pause/Slow/Medium/Fast). Under a splitter, the console: tabs Terminal/Output/Logfile and a prompt with a target `select` (Game/Probe).
  - Status bar in teal.
- **Behaviour:** splitters are `role=separator`, keyboard-movable and saved with the open tabs in `localStorage['sc4devtools.layout']` (try/catch). `.game-expanded` fills the workspace with the game; Esc shrinks it; Ctrl+` focuses the terminal. Modals are native `<dialog>`; toasts sit bottom right (4 s, errors 9 s). Below 1040 px the layout collapses into one column; `prefers-reduced-motion` is respected. Light only (`<meta name="color-scheme" content="light">`).
- **Tokens:**
  - `--ink #263f50`, `--muted #516b7c`, `--teal #176279`, `--teal-soft #dfedf0`, `--chrome #dbe6ec`, `--sidebar #eef3f6`, `--paper #fbfdfe`, `--rule #c9d7df`.
  - `--bezel #12303f`, `--bezel-ink #dcebf1`, `--good #387f6e`, `--warn #a16a20`, `--bad #b54b56`.
  - Zone colours: `--res #2f8f4e`, `--com #2b6cb8`, `--ind #b9861a`.
- **Fonts:** system only. `--sign` Bahnschrift / "DIN Alternate" / Segoe UI Variable Display; `--prose` Segoe UI Variable Text; `--mono` Cascadia Mono / Consolas. Body `13px/1.45`.
- **Icons:** own line icons in `icons.js` (about 37, stroke 1.7, round caps), filled in via `data-icon`.
- **Panels:** htmx (0BSD) fragments with `allowEval:false`; `selfRequestsOnly=false` when `sc4ApiBase` is set. A swap is skipped when the HTML is unchanged, so scroll and hover survive.
- **CSP:** `default-src 'self'; connect-src 'self' https://api.app.local; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'`.
- **Polling:** `/api/state` 1 s, active panel 3 s, PNG frames 400 ms. **Input** (`game.js`): pointer mapped through the canvas letterbox; under 6 px is a click, more a drag; `keydown` sends `keyCode`.
- **Mockup** (`misc\ide-mockup1.png`, 1920x1080): a VS Code-like IDE in the same blue-grey. Left, a mod project's explorer; centre, a C++ editor. Right, the game picture on a dark-teal bezel, then "✓ Connected to game....", stop/step buttons, "Pause on breakpoints" and an expand icon; below, trapezoid tabs `Terminal | Output | Logfile(1)` over a `>` prompt. The shipped shell kept the right column and replaced the editor with data panels.

## 5. Pitfalls a new app should avoid

1. **Streams can't go through WebResourceRequested.** Microsoft's docs for `CoreWebView2WebResourceResponse.Content` say the "Stream must have all the content data available by the time the WebResourceRequested event deferral ... is completed", and SC4's bridge buffers too. rondbg's viewer depends on three endless streams: `<img src=stream.mjpg>` (`multipart/x-mixed-replace`), `fetch('audio.pcm').body.getReader()` into an `AudioContext`, and `EventSource('events')` (`text/event-stream`). Its other routes are `/api/battle|battle-options|control|ctw|ctw-nations|end|playmode|restart|say|screenshot` and `/frame.jpg`. Choose one:
   - (a) Navigate WebView2 straight to the loopback origin, as `--browser` does, and widen `IsAppUri` to it. This is simplest; the existing viewer works unchanged.
   - (b) Keep `app.local` for files and point only the streams at `http://127.0.0.1:<port>`. Untested: check mixed content and Private Network Access.

   Separately, the viewer calls `AudioContext.resume()`. WebView2's autoplay policy may need a gesture or `AdditionalBrowserArguments="--autoplay-policy=no-user-gesture-required"` (to test).
2. **Mapped virtual hosts bypass WebResourceRequested**, so any intercepted API needs its own unmapped origin. **Virtual-host mapping needs a real folder**, hence `UiFiles.Unpack`.
3. **Keep WebView2 on its STA thread** (`WindowContext`) and keep the WndProc delegate rooted. Set DPI awareness before any window. Handle `WM_DPICHANGED`.
4. **No exit while a command is at the game** (`WhenCommandsDoneAsync`). **Ask before stranding a hidden game on close.** RoN's headless (cloaked) runs have the same problem, so they need the same question.
5. **Write the session record before changing user files.** Restore on the next start; report failures with the manual fix; never auto-restore saves. `Resume()` only picks the newest open session, so older stranded ones are ignored.
6. **No single-instance guard.** Add a named mutex and bring the existing window forward.
7. **No runtime pre-check, and the window is shown before WebView2 starts.** Check the runtime first and say what to install.
8. **`--verify-host` never deletes its temp profile** (none are present now). Clean it up.
9. **`AreBrowserAcceleratorKeysEnabled=false` also removes F5, zoom and F12.** Debug the UI in `--browser` mode (that is how `ui-check.mjs` works).
10. **Web SDK side effects:** stray `web.config`/`*.json`/`*.xml` beside the exe, Server GC, and WPF/WinForms references (all handled in §3).
11. **`Host` must be `127.0.0.1`** (`localhost` gets 403). **`localStorage` is per origin**, so desktop and browser layouts differ.
12. **The bridge has an infinite timeout** on purpose (dialog-held replies), so the UI must show a pending state.
13. **From `Game\README.txt` and `GameCommandPort`:** a client that leaves (or half-closes) before its reply hangs the game for good. Send one command at a time; refuse, unsent, one that would wait over `BlockAfter` = 5 s behind a held reply. Check for a hung window before `PrintWindow` (it blocks); one capture at a time, 3 s cap. Hand the foreground back after launch.

**Tests.**
- `tests\shell\host.test.mjs` (`node --test` against `--browser --port 5184`): `/` is 200; no token gives 401; a foreign `Origin` 403; `phase` is `absent|starting|ready|hung|closing`; 10 panels 200, unknown 404; a guarded command 409 with its reason; no game gives `frame.png` 503.
- `tests\shell\ui-check.mjs`: headless Edge (`--remote-debugging-port=9333`, fresh profile) driven over raw CDP with real pointer and keys; screenshots `01-live` to `10-narrow` (390x844); collects console and network errors; with a game open, clicks a dialog button mapped through the canvas fit.
- `tests\game-link` (`dotnet run`): fake ports for the never-abandon and held-reply rules, plus parsers.

**License:** LGPL-3.0 (LGPL text only; the GPL-3.0 text it supplements is missing). Vendor: htmx 0BSD, WebView2 SDK license and notice. The RoN repos use MPL 2.0; the same owner must choose the license for copied host code.
