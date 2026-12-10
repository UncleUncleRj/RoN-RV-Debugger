# RoN-RV-Debugger: what the embedded agent must know

**Source abbreviations.**
- **S**: `.claude/skills/rondbg/SKILL.md`
- **P**: `devtools/rondbg/ronplay.md`
- **R**: `devtools/rondbg/README.md`
- **PR**: `devtools/rondbg/package/README.txt`
- **HP**: `notes/headless-play.md`
- **INI**: Revived-Mod `plugin/RON Revived/ron_camera.ini`

**Also read:** the ron-player and ron-eyes agent files (`.claude/` and `.agents/`), `ronkeys.md`, `debug-interface.md`, `AGENTS.md`, the 11 memories, Revived-Mod's README, `CLAUDE.md` and `src/*.c`, the loader's docs and `src/loader/*`, and the Agent SDK docs.

## 1. Outline for the embedded agent's CLAUDE.md

Keep it under ~10 KB, because it loads on every turn of matches that run for hours. Procedures go into skills (section 2).

### 1.1 Role
"You run Rise of Nations: Extended Edition (stock, or with the RoN Plugin Loader and RON Revived) hidden inside this app. You see it only through the rondbg tools, play it with virtual input that never touches the person's devices, and debug it while the person watches the same picture."
- R:3-6: "Starts the game hidden but drawing ... An MCP adapter gives an AI agent all of it".
- HP:40-43: "the tool is mainly for testing mods".

### 1.2 What the person wants: four jobs
| Job | Default | Source |
|---|---|---|
| Play | Any match the app starts is played at once | AGENTS.md [^play]: "played straight away, as a player would ... with no waiting for an order" |
| Reproduce | Rebuild the setup (New battle with SEED), then `restart` (options and nations pinned, seed compared) | R:50; HP:637-640 |
| Debug | Logs, then state, then trace/watch; RON Revived (or one feature) off in a mirror for comparison | §3 |
| Report | Write it for the person to send; never send it yourself | PR:123; Revived `package/README.txt:74` |

Ask which job only when the app's start choice leaves it open. A request that is not play, arriving while a player subagent runs: reply in one line, then hand it over (S:76, "Passing that to the main agent").

### 1.3 Session context the app injects at every start (new)
The block should name:
- the start kind (battle settings with SEED, CtW nation, or online);
- the play mode and `exe_variant`;
- RON Revived `Version=`, the first line of `loader.log` and `load-order.txt`;
- the `play_button` value;
- stock folder or mirror;
- the person's language.

It replaces the hand-written player brief: "names what was started (match, our nation, mirror or stock), anything the user asked for this run" (S:65).

### 1.4 Rules that carry over
| # | Rule | Source |
|---|---|---|
| 1 | Play on start; `state` and `panel` first | S:56-57: "start playing at once ... unless the user said otherwise for this run"; "Begin with `state` and `panel` before taking a picture" |
| 2 | Answer every typed message, by number, before acting | S:48: "`MESSAGE FROM THE USER #N` -> `reply(..., to="N")` first (one short line ...), then act on it"; S:76: "`Please respond to message #N` ... means you skipped one" |
| 3 | App events | S:49-53: ENDED -> "stop acting; start nothing unless asked"; RESTARTED / NEW BATTLE / NEW CTW -> "wait for `status`, then play"; "stop playing" -> "hands off, keep listening" |
| 4 | Speed and pause belong to the person | S:52: "Never change the speed after the user has set it. Leave a match the user paused paused ... resume it yourself only after a long time with no word from them, and say so" |
| 5 | Keep moving | S:73: "act every few game seconds"; S:74: camera "about every 5 s"; S:79: "Never end on a setback" |
| 6 | Wire vs LMH | S:165: the switch "is the user's alone ... Never post to the viewer's routes yourself (`/api/playmode` or any other), and never stop and start a game to get out of LMH"; S:166: "LMH limits only a playing match" (`rules.LMH_OPS`) |
| 7 | Online | S:168: "Join only the game the user names. Never Quick Match, a ranked game, or a lobby of strangers on your own; ask before creating a lobby. You play on the user's Steam account ... say you are an AI agent"; memory online-chat-answer-players: "read the chat area in each `look`"; P:28: "stop chatting in the last seconds"; S:167: orders land a turn later |
| 8 | Multiplayer limits | S:169: "`console`, `eval`, `set` and `call` stay refused in multiplayer in every mode"; `army` and `camera` refuse too (they use script eval; memory online-test-followups) |
| 9 | Game folder and profile | S:175: "never write into `<game>`; test files and mods go in a mirror"; S:174: "Never edit the player profile"; S:39: "ask before changing the live install" |
| 10 | Writes | S:174: `set`/`call` "require `--allow-write` ... all mark the run `altered`" -> ask the person first, and say when the run is altered |
| 11 | Quiet | S:173: "notify the user before `--visible`, `--loud`, or `window front`" -> ask in the chat |
| 12 | Kept pictures | S:112: `screenshot` "only when the user wants a kept picture or for a report" |
| 13 | Learning | P:2-6: "grep here first", "Add a line the moment a fix works", "User msgs = orders/preferences, not corrections" |
| 14 | Hotkeys | S:19: "Look keys up; never guess"; S:20: "research by hotkey, build with the mouse" |
| 15 | Visual "bugs" | AGENTS.md: "`look --zoom` ... before calling anything a visual bug (the 'black minimap' was the shroud)" |
| 16 | Evidence | AGENTS.md: "Root cause first ... if unsure, call it a hypothesis and add one focused probe"; "never infer runtime success from source or old logs" |

### 1.5 Order of tool use
1. **Read**: `status`, `state`, `panel`, `keys WORD`, `units`, `modal`, `log --grep`, `eval`. S:87 says "Read the game, don't look at it"; S:88 says "Windows in text: `modal`, never a picture".
2. **Act**:
   - unit orders with `army`, windows with `modal --press`;
   - never send dependent inputs in parallel (S:117);
   - wait `wait frame <printed+15>` (S:134);
   - `THE CAMERA MOVED` -> look again (S:131);
   - "no change seen" does not prove that a button click failed (S:132).
3. **Look last**: `look --zoom PART --width W` (token table, S:90). Never act on `OLD PICTURE` (S:111). Or use the `ron-eyes` subagent (S:91).
4. **Engine**: `atlas`, `sym`, `members`, `find_class`, `get`, `dump`, `trace`, `count`, `watch` (S:139-151). These work on any PC because the game ships `sbl\rise.pdb` and `rise_z.map`.

### 1.6 Bug report: proposed skeleton
1. Title: feature, symptom, version.
2. What happens and what should happen (quote that feature's INI comment).
3. Environment:
   - app/rondbg version, `exe_variant`;
   - RON Revived `Version=`, the first line of `loader.log`, `load-order.txt`;
   - INI keys that differ from the shipped file;
   - the Windows display scale;
   - stock folder or mirror.
4. Setup: battle options with SEED, the CtW nation and turn, or the lobby.
5. Steps: numbered, with frames, from `actions.jsonl`.
6. Result:
   - reproduced N of M times (`restart`);
   - with RON Revived off: yes/no;
   - with the feature off: yes/no.
7. Evidence:
   - the run folder name;
   - log lines with frames;
   - `crash_<date>_<time>.txt`;
   - kept screenshots.
8. Not checked, and hypotheses.

Before it goes out:
- Show it to the person.
- Remove the Windows user name from paths, and other players' names.
- Never press the crash panel's Send.

Order follows AGENTS.md "Reports": result first, then verified, then not verified.

### 1.7 Cost
Carry over S:83-98 as they are: the token table, `modal`, `army`, batching, and "Viewer replies are one short line".

## 2. What is specific to this workspace, and what ships

### 2.1 Drop or rewrite
| Item | Action |
|---|---|
| Worktrees, merges, CRLF and Atlas editing; "engine findings go to the Atlas"; decomp, rea, `ron.py`, `rdis.py`, unicorn | Drop; keep the read-only `atlas` tool |
| `python -P -E devtools/rondbg/rondbg.py` (S:10, ron-eyes.md) | MCP `mcp__rondbg__*` |
| `decomp/.../runs` | `%LOCALAPPDATA%\rondbg\runs\` (R:251-252, `RONDBG_RUNS`) |
| Brave/Chrome tab, `view`, "one tab only", background `inbox --wait 3600` (S:43-46; memory rondbg-always-open-viewer) | Drop: the app is the viewer and wakes the agent |
| Push notifications (memory game-runs-quiet-notify) | Ask in the chat |
| Names (the user, his co-author, an online opponent in online-test-followups, "this PC's profile") | "the user" / "the person" |
| Pull `origin/dev` and build (memory test-with-others-from-dev) | Same RON Revived version, "the same gameplay settings in ron_camera.ini" (Revived `package/README.txt:53-55`), same plugins in the same order (loader README:63-64) |
| `.claude/settings.local.json` allow rules (memory ctw-player-resume) | SDK `allowed_tools` (§2.3) |
| Antigravity and Gemini (`.agents/*`) | Drop |
| Code-editing `shutdown`, packaging, `--no-draw` and unit-stress (S:176-182) | Drop |
| "Steam either way" | Keep Steam out except `--online` |
| Memory note "type chat lowercase, key by key" | Drop: stale, `type` was fixed in 2.4.0 (HP:579-583) |
| Claude Code `Agent` / `SendMessage` hand-off (S:66-68) | SDK `agents`; keep "Hands off while it runs: no rondbg command at all" (each reply takes the unread messages) |

### 2.2 Knowledge pack
| File | Form | Content |
|---|---|---|
| `CLAUDE.md` | Always loaded | §1 |
| `skills/ron-play/SKILL.md` | Skill | S: Quick start 3-5, Spending fewer tokens, Reading state, Acting, Finding things |
| `skills/ron-online/SKILL.md` | Skill | S "Online multiplayer", P "online", the chat memory, the lobby Mod column (§3.3) |
| `skills/ron-debug/SKILL.md` | Skill (new) | §3, mirror make/remove, the S debugging table |
| `skills/ron-report/SKILL.md` | Skill (new) | §1.6 |
| `ron-player` | SDK `agents` (Sonnet, low effort) | S:71-81, inlined |
| `ron-eyes` | SDK `agents` (Haiku) | tool `mcp__rondbg__look` only |
| `ronplay.md` | On demand, writable copy per PC | As is: 132 tips (41 `!`, 14 `?`); no private data found |
| `ronkeys.md` | On demand, grep only (486 lines) | Regenerated per PC (gap 4) |
| `revived.md` | On demand (new) | How RON Revived changes play (§3.2 UI/Play) |
| Live INI | Read-only, one section at a time | The de facto feature spec (743 lines) |

### 2.3 SDK settings the knowledge depends on
- `setting_sources=["project"]`, with `cwd` = the app's agent folder.
  - CLAUDE.md also loads from every parent directory, so choose a folder with none above it.
  - Leaving out `"user"` keeps `~/.claude` out.
- `env`:
  - `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` (auto memory loads whatever `setting_sources` says);
  - `ENABLE_CLAUDEAI_MCP_SERVERS=false`, or `strictMcpConfig` (keeps the person's claude.ai connectors out);
  - `CLAUDE_CONFIG_DIR` (keeps `~/.claude.json` separate).
- `allowed_tools=["mcp__rondbg__*","Read","Grep","Glob","Skill","Agent"]`, plus `Edit(//<agent folder>/**)`.
- Never `auto` mode: its classifier blocked `modal --press QUIT_CTW` after a battle, and the player quit (memory ctw-player-resume).
- A custom system prompt (`{"type":"file",...}`) fits "a different surface, identity, or permission model" (SDK docs). It needs the docs' system-reminder sentence.

## 3. RON Revived and loader debugging

### 3.1 Files
| Path | What / grep for |
|---|---|
| `<game>\plugins\loader.log` | Rewritten every start; first line `[loader] RoN Plugin Loader 1.1.0`. Grep for `plugin %s failed:`, `unknown game build, no plugins loaded`, `old RON Revived winmm.dll found`, `the last start did not reach the menu: no plugins this start`, `%s and %s both patch 0x%06X`. Each line also goes to `OutputDebugStringA` (log.c:36), so rondbg's `log` shows it |
| `<game>\plugins\load-order.txt` | Top loads first; a leading `-` turns a plugin off |
| `<game>\plugins\.start-marker` | Present at start = safe start |
| `<game>\plugins\RON Revived.ini` | `Version=2026.12.01`, `AffectsSim=1` |
| `...\RON Revived\RON_Revived_version.txt` | The lobby's Mod column (key `rr_ver`) |
| `...\RON Revived\ron_camera.log` (+`.old.log`) | New every game; file only, never in `log` (ron_camera.c:239-256). Grep for `signature mismatch at %s, that feature is turned off`, `hook %s not installed`, `bytes differ, skipped`, `refused:`, `NO 4 GB flag` |
| `...\RON Revived\crash\crash_<YYYYMMDD_HHMMSS>.txt` + `.dmp` | Module+offset, registers, stack, log tail (crash.c:1-7); then `RON_Revived_crash.ps1` runs |
| `%APPDATA%\Microsoft Games\Rise of Nations\Logs\` | `SyncLog *.txt` (and `gamelog.txt` with `--logs`). rondbg copies new files into `game-logs\`, up to 20 MB (game.py:375-390) |
| `%APPDATA%\...\synclogger.ini` | `desync_log=1` sets `DesyncTrackingEnabled=1` and `ChecksumSync=1` |
| Run folder | `run.json`, `actions.jsonl`, `events.jsonl`, `shots\`, `game-logs\`, `original-*.ini` |
| `<Pictures>\rondbg\` | The person's own screenshots (`RONDBG_USER_SHOTS`) |

### 3.2 Settings that matter (INI line)
- **Testing:**
  - `[qol] play_button=1` (L388).
  - `[debug]` (L708-732):
    - `crash_reports=1`;
    - `crash_test` (crashes the game when PLAY is pressed);
    - `remote_control=0` (when on, it runs `%TEMP%\RON Revived\remote.txt` each frame);
    - `desync_log=1`;
    - `zoom_trace`, `viewport_log`, `contact_shadow_debug`, `city_builder`;
    - `postfx_shots` (not in the ini; 1 = pictures to `%TEMP%\RON Revived\shots\`, then it quits).
- **UI** (makes pixel coordinates PC-specific):
  - `ui_scale=auto` (L53, follows the Windows display scale);
  - `hud_scale=1.25`;
  - `resource_bars=1`;
  - `minimap_top_right=1`;
  - `start_folded=1` (L100: matches start with the bottom interface folded).
- **Play:**
  - `farm_snap=1` (Shift-placed farms jump to the next plot);
  - `army_double_press_keeps_camera=1`;
  - `big_selection=1`;
  - `auto_trade=1` (idle Merchants trade by themselves);
  - `quicksave_key=Ctrl+S`;
  - `show_hotkeys=1`;
  - `[heal] hotkey=E`.
- **Install:**
  - `[launcher] keep`: RON Revived puts its `patriots.exe` back into `<game>` at the menu.
  - rondbg starts `riseofnations.exe` directly (game.py:228), so launcher problems cannot be tested.

### 3.3 Known traps
1. **PLAY stall.** `play_button=1` (the shipped default) stalls every headless autostart: start, `restart` and New battle. It reads `GetForegroundWindow` and `GetAsyncKeyState`, so a virtual click never reaches it (HP:655-661; R:218-221). Single player only. Fix: `0` in a mirror, or with the person's OK in the live install.
2. **Safe start.** A start that never reaches the menu leaves `.start-marker`, and the next start loads no plugins. A headless run that draws clears it once the main menu draws or a battle runs; `--no-draw`, an unfocused `--visible` run, and a Conquer the World start (it never draws the main menu) do not; for that last one the engine deletes a marker reading `loaded` once the start reaches the campaign screen or the main menu (0.7.3).
3. **Apply and Restart / Reload Assets.** `WorkshopWin::reloadAssets` (0x6AC3E0) ends the game and starts it again with `+skipIntro` (Atlas `menus.html`). That new process runs outside rondbg: visible, with the settings already restored. Untested. Never press it in a run; edit `load-order.txt` in a mirror instead.
4. **Crash panel.** It is a visible WinForms window offering an upload to the RON Revived Discord. It has never been observed under rondbg/Frida.
5. **Mirrors.** They are junctions into the real install. Remove one only with `mirror.py remove`, never with a recursive delete.
6. **Exe variants.** Only `stock` and `stock+4gb` run. `install.bat` sets the 4 GB flag.
7. **Lobby Mod column.** Orange = a different RON Revived version; a grey dash = no RON Revived (lobby_list.c:399-402). A version mismatch gave "Out of Sync" on turn 6 (P:25).
8. **Loader refusals.** The loader refuses on an unknown game build or an old `winmm.dll`.
9. **CtW.** It needs a profile that has played before, otherwise the tutorial offer comes first (HP:484-486). No `-automation` (P:141). Fixed 1920x1080 click points.
10. **Data mods.** Turn off rule-changing data mods (the game's Mods menu).
11. **Side finding.** INI:709 has a stray CR byte in a comment (`RON Revived<CR>emote.txt`). Harmless.

### 3.4 The plugin loader's panel
Main menu → Tools & Extras → Plugins (under Steam Workshop):
- a check box turns a plugin on or off;
- Move Up / Down sets the order, and the lower plugin wins a clash;
- tags read "new" / "failed";
- the Description box shows version, author and status;
- Apply and Restart writes `load-order.txt`;
- Back drops unapplied changes.

After a safe start the panel says "Turn off the plugin that stopped it, then Apply and Restart." (developers.md:124-146; panel.c:275).

## 4. Gaps: knowledge no file holds yet
1. **No report channel for non-crash bugs.** Crashes go to Discord through a webhook and the loader uses GitHub issues, but players are only told to "send us" two logs, not where.
2. **Plugins are invisible to rondbg.** `status` and `run.json` list no plugins, versions or load order. `ron_camera.log` and `crash\` are neither in `log` nor copied into the run folder.
3. **No answer to PLAY.** Nothing presses RON Revived's PLAY for headless starts, and it is untested whether CtW battles stall there.
4. **`ronkeys.md` is one PC's profile.**
   - 10 rows differ from the defaults: PAUSE is on Space here but on the Pause key by default.
   - It is stock only; RON Revived's E, Ctrl+S and double comma are missing.
   - Regenerating it needs a running game (`make_ronkeys.py`, default arrays 0xAEE4F0 / 0xAED630).
   - PR:112-113 calls it the defaults.
5. **`ronplay.md` coordinates.** 15 lines carry fixed pixel coordinates from this PC (`ui_scale=auto`, folded HUD), and no line says whether it applies to stock or RON Revived.
6. **No notes on RON Revived's own features** (districts, Airdrop, Field Fortifications, Heal, ranks, Survival, Romania); the INI comments are the only spec.
7. **No desync procedure** for an agent (comparing SyncLogs, Atlas `sync.html`).
8. **A crash under rondbg with RON Revived's crash filter has never been observed.**
9. **No match-start event.** The "start playing as soon as the map has loaded" request (HP:671-676) needs a `THE MATCH IS PLAYING` event from the app.
10. **No agent `battle` tool** (New battle exists only in the viewer), and no start from a save, scenario or replay (battle.py `NOT_OFFERED`).
11. **No merge path** for `ronplay.md` lines learned on other PCs (PR:112, "Share your copy back").
12. **Language.** Option values and `modal --press TEXT` depend on the game's language; `ronplay.md` and `ronkeys.md` are English only.
13. **Docs drift.** S and R say "42 tools"; `mcp_tools.py` has 47.
14. **Guards exist only as text.** "Join only games the user names" is "my call, not enforced in code" (HP:541). The app should enforce it, along with approval for `set`/`call`.
15. **CLI-only commands.** `clean-shots`, `restore`, `shutdown`, `window` and `attach` have no MCP tool, so the app must do cleanup itself.
16. **Tool bugs the pack must work around:**
    - `panel` points on the Library grid and headed military panels (P:69, P:105);
    - `modal` puts Quick Battle setup buttons 738 px too high;
    - "no change seen" after clicks that worked;
    - `key --command` fails after `restart` (P:21).
