# Open items after 0.1.0

The final review of 0.1.0 (2026-12-01) found no Critical issues; its eight Important findings were fixed before the merge. These Minor findings were left for later, most likely to matter first.

## Host (`src/`)
- **Workspace in a chosen folder as it is.** Picking Documents, Desktop or an existing project writes the template straight into it and makes the whole folder the agent's working folder. Write into `<dir>\RoN-RV-Debugger` when the folder is not empty and has no `.rvdbg\written.json`.
- **Logoff or shutdown with a game running** leaves the game's settings files changed until the next program start (no `WM_ENDSESSION` handling). Run the shutdown order on `WM_ENDSESSION`.
- **Closing can take up to about 33 s with no sign**, and a relaunch meanwhile does nothing. Show that it is closing.
- **A file a newer template no longer owns** stays in the workspace (a dropped skill stays active). Remove it when its hash still matches `written.json`, else rename it `.old`.
- **`setup_check.py` and `claude --version` run outside the job object**: closing during the warm-up leaves Python building caches for up to 10 minutes.
- **An unpacked runtime is trusted forever**: one damaged by antivirus is never repaired.
- **No Content-Security-Policy** on the page (rondbg's viewer had one).
- **`--browser` mode**: the cookie reaches every 127.0.0.1 port in the person's browser.
- **`PUT /host/settings`** changes `gameDir` and `workspaceDir` without the checks setup runs.
- **Settings are saved without a flush.**

## Engine and agent pack (`engine/`, `agent/`)
- **ctw, battle and restart stop the running game before the coexistence refusal**, so the person loses the match and nothing starts. Run the check before the stop.
- **Coexistence is one-way**: rondbg cannot see this program. A developer who starts a rondbg game while one runs here gets the test settings saved as the "originals".
- **The `agent-event` hook exits 1 while the engine is down**, which shows as a hook error in the pane on every notification.
- **`RVDBG_ATLAS=bundled` can never work** (no bundled index ships).
- **`GetForegroundWindow` answers with the game's window for every caller** in a headless game, not only RON Revived.
- **The PLAY module check is not a guarantee** with RON Revived's `[debug] remote_control=1`.
- **The old `winmm.dll` RON Revived shows "Version ?"** in the window.
- **`tools/payload.py` copies the working tree**, not `git ls-files`.
- **`NOTICE.md` covers Frida only through its wheel's `COPYING`.**
- **The README's uninstall** leaves Claude Code's own traces of the workspace (its project entry and history).
- `engine/UPSTREAM.md` gives an old test count; `engine/README.md` still describes the `config.json` game lookup (nothing writes it; the host always passes `RON_DIR`).

## UI (`ui/`)
- **Links in the terminal do nothing** in the window, after a dialog.
- **`idle_prompt` reopens a panel the person collapsed** every time the agent sits idle.
- **Settings Save writes back stale folder values.**
- **Minimising stops the game sound.**
- **Under 900 px with theater remembered**, the chip and banner show over the picture while the panel is also open.
- **`battle-options` is requested once a second** until it succeeds.
- **Prefs are saved 300 ms after a change**: closing inside that time loses the change.
- **Browser mode: a restarted host leaves the tab dead** (the per-start cookie changes).
- **Running setup again can end a running game** without a word.
- **The UI is dark-only** (rondbg followed the system light or dark).

## Not yet seen live
- The WebView2 window with a real game and the Claude Code panel (the window's start was checked with `--verify-host`; everything else ran in `--browser` mode). The panel under the game, its tabs, Ctrl+` and the Guide (2026-12-01) were checked on the built exe's page in headless Edge.
- Ctrl+` in the WebView2 window itself: headless Edge hands it to the page, but WebView2's own accelerator-key handling was not seen.
- The native folder dialog (Browse).
- Claude Code being closed by the pseudoconsole after the program crashes.
- Ending an orphaned game at engine start, after an engine crash.
- RON Revived's PLAY for the old `winmm.dll` build.
