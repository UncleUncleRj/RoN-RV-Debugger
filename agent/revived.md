# RON Revived and the plugin loader: where to look

RON Revived is a mod that the RoN Plugin Loader (`shfolder.dll` in the game folder) loads (its older version is a `winmm.dll` of its own: see "The older version" below). This file says where the two keep their logs and settings, which settings change what you see, and the traps. `<game>` is the game folder: the window's Settings shows it, and the run folder's `run.json` names the exe (`argv`). `<state>` is the engine's folder: the `RVDBG_STATE` value in this folder's `.mcp.json`. It sits in `...\AppData\Local\RoN-RV-Debugger\`, so `%APPDATA%` is the `...\AppData\Roaming` folder of the same user. In a game RoN-RV-Debugger runs, the game's `%TEMP%` is `<state>\tmp`. The game folder is never written: read files there (Claude Code asks the person first, since it is outside this folder), and ask the person to change anything.

## Files
| Path | What, and what to grep for |
|---|---|
| `<game>\plugins\loader.log` | Rewritten at every start; first line `[loader] RoN Plugin Loader <version>`. Grep `failed:`, `unknown game build, no plugins loaded`, `old RON Revived winmm.dll found`, `did not reach the menu`, `both patch`. Every line also reaches `log`. |
| `<game>\plugins\load-order.txt` | The top line loads first; a leading `-` turns a plugin off. |
| `<game>\plugins\.start-marker` | There at a start = the last start never reached the menu (safe start, below). |
| `<game>\plugins\RON Revived.ini` | `Version=` (such as `2026.12.01`) and `AffectsSim=1`. |
| `<game>\plugins\RON Revived\RON_Revived_version.txt` | The version the lobby's Mod column shows. |
| `<game>\plugins\RON Revived\ron_camera.ini` | Every setting with its comment: the feature spec. Read one section at a time. |
| `<game>\plugins\RON Revived\ron_camera.log` (and `.old.log`) | New every game; only in the file, never in `log`. Grep `signature mismatch at`, `that feature is turned off`, `not installed`, `bytes differ, skipped`, `refused:`, `NO 4 GB flag`. |
| `<game>\plugins\RON Revived\crash\crash_<YYYYMMDD_HHMMSS>.txt` and `.dmp` | Module and offset, registers, stack, the log's tail. |
| `%APPDATA%\Microsoft Games\Rise of Nations\Logs\` | `SyncLog *.txt`, and `gamelog.txt` with `start` logs=true. New files are copied into the run folder's `game-logs\`. |
| `%APPDATA%\Microsoft Games\Rise of Nations\synclogger.ini` | With RON Revived's `[debug] desync_log=1` it holds `DesyncTrackingEnabled=1` and `ChecksumSync=1`. |
| Run folder, `<state>\runs\<run>` | `run.json`, `actions.jsonl`, `events.jsonl`, `shots\`, `game-logs\`, `original-*.ini`. `status` names the run. |
| `Pictures\RoN-RV-Debugger\` | The person's own pictures from the window's Save screenshot. |

## Settings that change what you see (`ron_camera.ini`)
- **Testing:** `[qol] play_button=1` (the shipped default: a match waits at a PLAY button on the loading screen). `[debug]`: `crash_reports=1`; `crash_test` (crashes the game when PLAY is pressed); `remote_control=0` (when on, it runs `%TEMP%\RON Revived\remote.txt` every frame); `desync_log=1`; `zoom_trace`, `viewport_log`, `contact_shadow_debug`, `city_builder`; `postfx_shots` (not in the file; 1 = pictures to `%TEMP%\RON Revived\shots\`, then the game quits).
- **Interface** (pixel points differ from stock): `ui_scale=auto` (follows the Windows display scale), `hud_scale=1.25`, `resource_bars=1`, `minimap_top_right=1`, `start_folded=1` (matches start with the bottom interface folded). Find buttons with `panel`, `modal` or `look` with zoom; zoom `minimap` finds the minimap wherever it is.
- **Play:** `farm_snap=1` (Shift-placed farms jump to the next plot), `army_double_press_keeps_camera=1`, `big_selection=1`, `auto_trade=1` (idle Merchants trade by themselves), `quicksave_key=Ctrl+S`, `show_hotkeys=1`, `[heal] hotkey=E`. Its keys (Ctrl+S, E) are not in `ronkeys.md`.
- **Install:** `[launcher] keep` puts RON Revived's `patriots.exe` back at the menu. RoN-RV-Debugger starts `riseofnations.exe` directly, so launcher problems cannot be tested here.

## The older version (`winmm.dll`)
Before the plugin loader, RON Revived was a `winmm.dll` in the game folder, with `ron_camera.ini` beside it: that pair in `<game>` means the older version is installed. With it there is no loader and no `plugins\` folder: its `ron_camera.ini`, `ron_camera.log` and `crash\` folder are straight in `<game>`, and with any `winmm.dll` in the game folder the loader loads no plugins (`loader.log`: `old RON Revived winmm.dll found`). Everything else here applies to it as well.

## PLAY
RoN-RV-Debugger presses RON Revived's PLAY at every single-player match start, in either version; `log` and the action feed then show `play: pressed PLAY (RON Revived)`. If the person turned that off in the window's Settings, the match waits at PLAY: press Enter yourself (`key` enter). Online games have no PLAY.

## Traps
1. **Safe start.** A start that never draws the main menu or runs a battle leaves `.start-marker`, and the next start loads no plugins (a Conquer the World start never draws the main menu, so the engine deletes the marker itself once it reaches the campaign screen); the loader's panel then says "Turn off the plugin that stopped it, then Apply and Restart." Read the end of `loader.log` first.
2. **Apply and Restart** (the Plugins panel) and **Reload Assets** end the game and start a new one outside RoN-RV-Debugger: visible, with the settings already restored. Never press them in a game the debugger runs.
3. **The crash panel** is a visible window that offers to upload the crash to the RON Revived Discord. Never press its Send: the person decides.
4. **The exe.** Only the stock exe, or stock with the 4 GB flag (RON Revived's install sets it), runs; anything else is refused.
5. **The lobby's Mod column**: orange = a different RON Revived version, a grey dash = none. A version mismatch gave "Out of Sync" on turn 6: both players need the same version, the same gameplay settings in `ron_camera.ini`, and the same plugins in the same order.
6. **Loader refusals.** An unknown game build or an old `winmm.dll` (the old RON Revived) stops it; `loader.log` says which.
7. **Conquer the World** needs a profile that has played before (otherwise the tutorial offer comes first). Never start it with `-automation`.
8. **Data mods.** Turn off rule-changing data mods (the game's Mods menu) before a test.

## Comparing with RON Revived off
This version has no stand-in game folder for that. Ask the person to turn the plugin off themselves, in a game they start normally (not from RoN-RV-Debugger): Main menu -> Tools & Extras -> Plugins (under Steam Workshop). A check box turns a plugin on or off; Move Up / Move Down sets the order, and the lower plugin wins a clash; tags read "new" or "failed"; the Description box shows version, author and status. Apply and Restart writes `load-order.txt`; Back drops the changes. Then they close the game, and you run the same setup again. Afterwards they turn it back on the same way.
