# Debug sessions: implementation plan

> Archived 2026-12-09: built as v0.5.0, debug sessions (2026-12-08); `docs/debug-sessions.md`. Its checkboxes were never ticked, so they do not show what was done.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every game the debugger starts is a debug session (Steam and RON Revived on, the Recorder on for the agent's
games too); a severe problem saves an incident folder with a small dump made for the agent and the agent's guess;
every other error, and every message box during a match, becomes a `[Debugger]` line in the game's message log; an
online match switches the session into a read-only multiplayer debug mode by itself.

**Architecture:** You play's Recorder (`engine/youplay.py`) becomes the session recorder for every start; a new
`engine/incident.py` decides what is severe and writes the incident folder; `engine/installed.py`,
`engine/matchinfo.py` and `engine/dumptext.py` + `engine/dumpwriter.py` make its files; `agent.js` gains a thread
census, an unhandled-exception catch, the message-log line and the match-time message-box reroute. The agent is told
through a new inbox kind; the host gets a second hotkey; the window gets a debug status and three settings.

**Tech Stack:** Python 3.14 64-bit + Frida 17 (engine), ctypes + dbghelp (`MiniDumpWriteDump`), JavaScript (Frida
agent, UI), C# .NET 10 (host), unittest, `dotnet test`, `tests/ui/ui-check.mjs`.

**Spec:** `docs/debug-sessions.md` (read it first; this plan does not repeat its reasons). Base: `docs/you-play.md`.

## Global Constraints

- Never write into the game folder. Reading `<game>\plugins\...`, `<game>\mods\mod-status.txt`, `<game>\Logs\`,
  `<game>\sbl\*.map` and Steam's `workshop\content\287450\` is fine.
- The agent must not act in a You game (`rules.you_refusal`, unchanged); the person's sources (`viewer`, `host`) are
  not the agent.
- In the multiplayer debug mode nothing this plan adds writes game memory or calls the game, except the message-log
  line; no hold of the game longer than about 1 s.
- Severe: crash, freeze, `Error::report` level 3 (`fatal`) and 2 (`error`), a new RON Revived crash file
  (`revived-crash`), the severe mark (`mark`). Once per distinct problem per session.
- Caps: 20 incidents per session; 500 MB of dumps per session; no dump when the run folder's drive would drop below
  2 GB free. On-screen lines: the same text at most once per 30 s, at most one line per 2 s, the rest folded into
  `(+N more, see the timeline)`.
- No pop-up during a match, at any level; at the menus boxes show as always. No toast in the window.
- Small dumps only. Version 0.5.0 (csproj `Version`, `agent/manifest.json`, `tests/agent/test_pack.py`).
- `agent/CLAUDE.md` stays under its 8 KB test cap; new agent material goes in `agent/rules/incident.md`.
- Text files CRLF (crlf-convert skill); Python run as `python -P -E`. UI and Atlas edits: invoke the frontend-design
  skill first; Atlas edits also `topics.txt`, Updates, `atlas_finish.py` (ron-re skill).
- Tests: `pwsh -File build.ps1 -Test` passes (engine unittest, agent pack, build, host, UI check). Long logs go to
  `build\logs\` as the build does; read tails.
- Live game runs: the live install, rondbg not running a game; tell the user before a run that takes focus or plays
  sound; ask before closing a game the user is playing.

## Review Focus

1. **An ERROR report in a loop** (every frame for minutes): one incident folder and one dump only, the timeline folded,
   one message-log line per 30 s. Task 5 `test_repeat_makes_one_incident`, Task 9 `test_line_throttle_and_fold`.
2. **A freeze that is really a long load, a game window, or waiting for another player online:** no incident. Task 8
   `test_no_freeze_while_waiting_or_window`.
3. **The game crashes while the engine is busy or the dump fails:** the faulting thread is released within 10 s, the
   incident folder still has `incident.txt` saying what is missing. Task 7 `test_crash_reply_always_sent`, Task 5
   `test_incident_without_dump`.
4. **No Steam running, or Steam running but signed out:** the game starts; `installed.txt` says no mods were loaded
   and why. Task 3 `test_no_steam_says_no_mods`.
5. **A user name with non-ASCII letters or a run folder on a nearly full drive:** incident files written with the
   folder's real name; dump skipped with "less than 2 GB free". Task 5 `test_low_disk_skips_dump`, Task 6
   `test_unicode_path`.

---

### Task 1: Steam on for every start

**Files:** Modify `engine/daemon.py` (`op_start`, `op_battle`, `op_quick_match`, `op_ctw`, `op_menu`, `op_restart`,
`op_status`), `engine/mcp_tools.py` (the start tools' schemas), `ui/js/view.js` (every start body),
`ui/js/settings.js` + `ui/index.html` (the switch); Test `engine/tests/test_you_start.py` (extend),
`tests/ui/ui-check.mjs`.

**Interfaces:**
- Produces: `steam: bool = True` on `op_battle`, `op_quick_match`, `op_ctw`, `op_menu`; `op_start(steam=...)` keeps
  its name, default now `True`. The agent's online start forces `True` as today. `op_restart` replays the start's
  `steam`. `run.json` `steam` already exists; add `steam_signed_in: bool | None` (from the `early` RPC's result, Task 1
  adds `out.steamInit` = what `SteamAPI_Init` returned, read by attaching onLeave when not `nosteam`).
- Produces: UI pref `startWithSteam` (default `true`), sent as `body.steam` by every start; Settings row "Start with
  Steam" with a one-line note "Off: no mods load (the game lists mods only with Steam signed in)".
- `op_status` adds `steam: on (signed in) | on (not signed in) | off`.

- [ ] Tests: `test_starts_default_steam_on` (each start op with a fake game: `Game.start` got `steam=True`),
  `test_steam_off_passes_through`, `test_online_forces_steam`, `test_restart_keeps_steam`, UI check: the setting is
  stored and sent in New battle's body.
- [ ] Implement; run `python -P -E -m unittest tests.test_you_start -v` from `engine/` (PASS) and the UI check.
- [ ] Commit `Debug sessions: Steam on for every start`.

### Task 2: The session recorder for every start

**Files:** Modify `engine/game.py` (`start`, `_install_cfg` area that sets `cfg['you']`, `_tell_you`),
`engine/agent.js` (`youInstall`), `engine/daemon.py` (`_on_you`, `_you_begin` call sites, `op_mark`),
`engine/youplay.py` (constructor, `start` note, summary header); Test `engine/tests/test_youplay.py`,
`engine/tests/test_you_start.py`.

**Interfaces:**
- `Game.start`: `self.recording = bool(recording)` for every player; `logs = True` for every start (AllowLogs, put back
  as You play does); `cfg['you'] = self.you_cfg()` for every start, plus `you_cfg()['player'] = self.player` and
  `['headless'] = self.headless['on']`.
- `agent.js youInstall(c)`: with `c.headless` the message-box attach is skipped (the headless replacement answers and
  sends `popup` as today); everything else installs for every player.
- `Recorder.__init__` gains `player: str = 'you'` (`'agent'` or `'you'`); the first note reads
  `Debug session: the person plays` or `Debug session: the agent plays`.
- Daemon: `_on_you` keeps messages for any player; `_you_begin(setup_text)` runs after every start (agent starts
  included); `self.recorder` exists for every game. The You card stays You-only (`player == 'you'`); the agent's
  refusals stay You-only.
- `op_mark` works for any recorded game (the error text changes to `no game is being recorded`).
- The Recording switch applies to every start (spec "Debug sessions"): `ui/js/view.js` sends `body.recording` for
  agent starts too (New battle's Recording group shown for both players; the other starts use the Settings default);
  the start ops pass `recording` through for `player='agent'`.
- Steady names: keep `you_*` identifiers (renaming is churn); new code calls it "the session".

- [ ] Tests: `test_agent_start_gets_recorder` (fake daemon, `op_battle(player='agent')` -> `recorder` not None,
  `player == 'agent'`), `test_agent_start_logs_on` (rise.ini AllowLogs written and restored), `test_headless_skips_msgbox_attach`
  (`you_cfg()['headless']` True for an agent start), `test_mark_in_agent_game`, `test_you_refusals_unchanged_for_agent_player`.
- [ ] Implement; run `engine` unittest for `test_youplay test_you_start test_you_rules` (PASS).
- [ ] Commit `Debug sessions: the recorder runs for every start`.

### Task 3: `installed.txt` (plugins, mods, Workshop, versions)

**Files:** Create `engine/installed.py`; Modify `engine/agent.js` (rpc `modlist()`), `engine/daemon.py` (write it at
session start, `_you_begin`); Test `engine/tests/test_installed.py`, fixtures in `engine/tests/fixtures/installed/`.

**Interfaces:**
- Produces: `installed.read_mod_status(path: Path) -> list[dict]` (UTF-16 with BOM; one line per mod: `id`, `name`,
  `priority`, `enabled`, `local`, two stamps, `author`, `workshop_id`; Atlas `mods.html#state`).
- Produces: `installed.workshop_items(steam_library: Path, app=287450) -> list[dict]` (`id`, `folder`, `title` from
  the item's `_publishinfo.txt` when there).
- Produces: `installed.text(*, plugins: list[dict], game_mods: list[dict] | None, mod_status: list[dict],
  workshop: list[dict], exe: dict, versions: dict, steam: dict) -> str`. Sections `Plugins`, `Game mods (loaded)`,
  `Mods known to the game (mod-status.txt)`, `Workshop items on disk`, `Game`, `Versions`, `Steam`. `game_mods` None
  -> the line `not read (the game was not running)`. Steam not signed in -> `No mods were loaded: the game lists mods
  only with Steam signed in.`
- `agent.js rpc modlist()` -> `[{name, local, workshopId, enabled, priority, path}]` read from `TheModManager`
  (`0x00ED6760`), its list and `ModPackage` fields named from `rise.pdb` (`pdbtypes`), never by guessed offsets.
- Plugins from `mods.describe(GAME, paths)` (loaded or not) plus `load-order.txt` order; versions: the debugger's,
  the loader's (`loader.log` first line `RoN Plugin Loader x.y.z`), RON Revived's (its `.ini`).
- Written to the session folder at the start (`installed.txt`), again into each incident (Task 5 calls
  `installed_text()` on the daemon).

- [ ] Tests: `test_mod_status_utf16` (fixture with 2 mods: one local, one Workshop id 123), `test_workshop_items`,
  `test_text_sections`, `test_no_steam_says_no_mods`, `test_modlist_not_read`.
- [ ] Implement the reader and text; then `modlist()` with a live check (Task 12 records it).
- [ ] Run `python -P -E -m unittest tests.test_installed -v` (PASS); commit `Debug sessions: installed.txt`.

### Task 4: `match.txt` (the match and its players)

**Files:** Create `engine/matchinfo.py`; Modify `engine/daemon.py` (a `match_text()` method); Test
`engine/tests/test_matchinfo.py`.

**Interfaces:**
- Produces: `matchinfo.text(kind: dict, options: dict[str, str], players: list[dict], *, online: bool) -> str`.
  `kind` = `gamekind.describe(...)`; `options` = every setup option by its name in the game's language (from the
  setup's option bytes, `gamekind.option_lists`); `players` rows: `name`, `nation`, `colour`, `team`, `controller`
  (`the person`, `the agent`, `computer (<difficulty>)`, `another human`), `alive`, `score`.
- Daemon `match_text() -> str`: reads the live game once (kind, options, players via the same readers as the Players
  strip, `play.shared_view` in multiplayer so nothing hidden is read); on failure returns the line
  `match details not read: <reason>`.
- The controller of each seat: the agent's seat = `game.info.player[console.play].who + 1` in agent games; the
  person's seat in You games; other humans from the multiplayer flag per player; the rest computers.

- [ ] Tests: `test_text_lists_options_and_players` (fixture kind + 3 players), `test_controller_names`,
  `test_online_marks_humans`, `test_read_failure_line`.
- [ ] Implement; run `python -P -E -m unittest tests.test_matchinfo -v` (PASS); commit `Debug sessions: match.txt`.

### Task 5: Incidents in the recorder

**Files:** Create `engine/incident.py`; Modify `engine/youplay.py` (`_you` error branch, `_detached`, `tick` freeze,
`_tail_plugins` crash listing, `mark`, `finish`/summary, `TRIGGER_KINDS`); Test `engine/tests/test_incident.py`,
`engine/tests/test_youplay.py`.

**Interfaces:**
- Produces: `incident.KINDS = ('crash', 'freeze', 'fatal', 'error', 'revived-crash', 'mark')`;
  `incident.key(kind: str, text: str, where: str | None) -> str` = kind, text with digits stripped, where.
- Produces: `class incident.Book(run: Path, *, clock, free_bytes: Callable[[Path], int], max_incidents=20,
  max_dump_bytes=500*2**20, min_free=2*2**30)` with
  `open(kind, text, *, frame, game_time, where=None, mode='single') -> Incident | None` (None = a repeat: its count
  and last time go up and `incident.txt` is rewritten), `may_dump(inc) -> str | None` (None = yes, else the reason
  `limit` / `less than 2 GB free`), `add_dump_bytes(n)`.
- `Incident`: `n`, `kind`, `folder` (`incidents\{n:02d}-{mm}.{ss}-{kind}`), `text`, `where`, `frame`, `game_time`,
  `wall`, `mode`, `seen`, `last`, `files: dict[str, str]` (file -> state), `write_incident_txt()`.
- Recorder gains keyword arguments: `on_severe: Callable[[Incident], None] | None` (the daemon: dump, files, agent),
  `post_line: Callable[[str], None] | None` (Task 9), `match_text`, `installed_text: Callable[[], str] | None`.
- Severe triggers in the Recorder: level 3 -> `fatal`, level 2 -> `error`, `_detached` crash -> `crash`, the freeze
  -> `freeze`, a new file in RON Revived's `crash\` -> `revived-crash` (copied into the incident's
  `revived-crash\`), `mark(severe=True)` -> `mark`. Each writes a `severe` timeline line
  `<text> -> incidents\<folder>`, moves the trigger's screenshot stem into the folder as `shot.png` and `before\`
  (the existing `_trigger` path writes there when given the folder), writes `match.txt`, `installed.txt`,
  `match-log.txt`, then calls `on_severe` on the worker thread (never on Frida's message thread).
- `match-log.txt`: sections `Timeline` (from the current match's start line), `Debug output` (debug.txt lines since
  the match's start frame), `Game log` (`<game>\Logs\gamelog.txt` bytes written since the session start),
  `Plugin logs` (the Recorder's tails since the session start).
- `summary.txt` lists the incidents (number, kind, time, folder, guess written or not); `run_info()` adds
  `incidents: [{n, kind, folder}]` to `run.json`.

- [ ] Tests (`test_incident.py`): `test_repeat_makes_one_incident` (the same level-2 text 100 times -> 1 folder,
  `seen 100`), `test_numbers_stripped_in_key`, `test_marks_always_new`, `test_cap_20`, `test_dump_byte_cap`,
  `test_low_disk_skips_dump`, `test_folder_name` (`01-03.07-error` for frame 15*187), `test_incident_without_dump`.
- [ ] Tests (`test_youplay.py`): `test_level2_is_severe_level1_is_line`, `test_crash_folder_new_file_is_severe`,
  `test_severe_line_names_folder`, `test_match_log_sections`, `test_summary_lists_incidents`.
- [ ] Implement; run `python -P -E -m unittest tests.test_incident tests.test_youplay -v` (PASS).
- [ ] Commit `Debug sessions: severe problems make incident folders`.

### Task 6: The small dump (`dump.txt` + `game.dmp`)

**Files:** Create `engine/dumpwriter.py`, `engine/dumptext.py`; Modify `engine/agent.js` (rpc `threads()`),
`engine/symbols.py` (load the companion maps), `engine/daemon.py` (`_dump(incident, crash=None)`); Test
`engine/tests/test_dumpwriter.py`, `engine/tests/test_dumptext.py`.

**Interfaces:**
- Produces: `dumpwriter.write(pid: int, path: Path, *, crash: dict | None = None, extra: list[tuple[int, int]] = ())
  -> int` (bytes). `MiniDumpWriteDump` from the 64-bit engine with `MiniDumpNormal | WithIndirectlyReferencedMemory
  (0x40) | WithUnloadedModules (0x20) | WithProcessThreadData (0x100) | WithThreadInfo (0x1000)`; `extra` regions
  through the callback's `MemoryCallback`; `crash` = `{thread_id, exception_ptrs}` passed as
  `MINIDUMP_EXCEPTION_INFORMATION` with `ClientPointers=TRUE`. Raises `OSError` with the Win32 error.
- `agent.js rpc threads(maxFrames=48)` -> `{threads: [{id, pc, sp, regs: {eax..edi, eip, esp, ebp}, frames: [va]}],
  modules: [{name, base, size, path}]}` from `Process.enumerateThreads()` and `Thread.backtrace(ctx,
  Backtracer.FUZZY)`; the RPC's own thread left out.
- Produces: `class dumptext.Namer(symbols, maps: dict[str, symbols.Symbols], modules: list[dict])` with
  `name(va: int) -> str` = `module!Function+0xN` (exe and companion DLLs by their `sbl\*.map`; other modules
  `module+0xOFFSET`) and `owner(va) -> 'game' | 'companion' | 'plugin' | 'system' | '?'` (plugin = a module under
  `<game>\plugins\`).
- Produces: `dumptext.compose(*, exception: dict | None, threads: list, modules: list, namer, state_lines: list[str],
  objects: list[str], note: str | None) -> str`. Sections: header (how to open `game.dmp`: WinDbg with
  `.sympath <game>\sbl`, `.effmach x86`), `Exception`, `Threads` (the faulting or game thread first; each frame
  named, plugin frames marked `[plugin]`), `Plugin frames` (a summary of which threads have them), `Objects`,
  `Game state`, `Modules`.
- `objects`: for each thread's registers and its first 8 frames' `ecx`, a value that points at a readable dword
  equal to a known vtable is named with `Symbols.vtable_class` (`ECX 0x0A1B2C30 -> Unit`). `state_lines`: the
  daemon's status line (`_you_status_line`) and the last 20 timeline lines.
- Daemon `_dump(inc, crash=None)`: `threads()` RPC with a 2 s timeout (on timeout: `note` says the game did not
  answer and the threads come from `Wow64GetThreadContext` with unnamed `eip` only); `write()` into
  `<folder>\game.dmp` with the objects' 64-byte regions as `extra`; `dump.txt`; `Book.add_dump_bytes`; the
  incident's `files` states. In the multiplayer debug mode the same (the dump is small by design).

- [ ] Tests (`test_dumpwriter.py`): `test_dumps_a_32bit_process` (start `C:\Windows\SysWOW64\cmd.exe /c pause`
  hidden, `write()` -> file starts `MDMP`, stream directory has ThreadListStream (3) and ModuleListStream (4),
  size < 50 MB), `test_extra_region_included` (a region of the child read back from MemoryListStream or
  Memory64ListStream), `test_unicode_path`, `test_bad_pid_raises`.
- [ ] Tests (`test_dumptext.py`): `test_names_exe_and_plugin_frames` (fake Symbols + a module under `plugins\`),
  `test_header_tells_effmach`, `test_vtable_objects`, `test_no_threads_note`.
- [ ] Implement; run both test files (PASS). Commit `Debug sessions: small dumps for the agent`.

### Task 7: Catching a crash before the game dies

**Files:** Modify `engine/agent.js` (an attach on `kernelbase!UnhandledExceptionFilter`; the `watch` handler kept),
`engine/game.py` (`_on_message` routes `crash-filter`), `engine/daemon.py` (`_on_crash_filter`); Test
`engine/tests/test_youplay.py` or a new `engine/tests/test_crash.py`.

**Interfaces:**
- agent.js: `UnhandledExceptionFilter` onEnter (only reached for an exception nobody handled, before RON Revived's
  own filter runs inside it): read `EXCEPTION_POINTERS` (code, address, the faulting thread id), `send({type:
  'crash-filter', code, address, threadId, ptrs})`, then `recv('crash-dumped', ...).wait()`; the engine always
  answers. Then return to the game's normal path (RON Revived's filter, the game's end).
- Daemon `_on_crash_filter(ev)`: on a worker thread (never Frida's message thread): the Recorder's `crash` incident
  (`open('crash', ...)`), `_dump(inc, crash={'thread_id', 'exception_ptrs'})`, then `post('crash-dumped')`. A timer
  posts it after 10 s whatever happened; the incident says `dump not finished (10 s)` then.
- The later `detached` (crash) message finds the same incident (its key: `crash` + the exception code and module) and
  only counts it.

- [ ] Tests: `test_crash_reply_always_sent` (a fake `_dump` that raises, another that sleeps 20 s: the reply is sent,
  the second within 10 s), `test_detached_after_filter_is_same_incident`.
- [ ] Implement; live check in Task 12 (RON Revived's crash test). Commit `Debug sessions: a crash is dumped before the game ends`.

### Task 8: Freeze and the multiplayer debug mode

**Files:** Modify `engine/youplay.py` (freeze rule, `mp` branch), `engine/agent.js` (a `waiting` you-event),
`engine/daemon.py` (`debug_mode`, `op_status`, the toolbar state), `engine/rules.py` (MP mode allows only the line
call); Test `engine/tests/test_youplay.py`, `engine/tests/test_modes.py`.

**Interfaces:**
- agent.js sends `{kind: 'waiting', on}` when the game waits for another player in a multiplayer match (the builder
  finds the game's own waiting state with the ron-re skill and puts it on the Atlas `sync.html`).
- Recorder: no freeze while `waiting`, a game window open, paused, inactive, or before the match's first frame; the
  `mp` branch now logs commands (remove the early `return`) and writes `multiplayer debug mode on` / `off`.
- Daemon: `debug_mode() -> 'single' | 'multiplayer'` from the Recorder's `mp` and the status `mp`; in
  `multiplayer`: no forced recording request, `call`/`set` from this plan's code refused except `dbgline`; status
  line `debug mode: multiplayer (reads only)`.

- [ ] Tests: `test_no_freeze_while_waiting_or_window`, `test_freeze_after_5s_is_severe`, `test_mp_logs_commands`,
  `test_mp_mode_lines_each_way`, `test_mp_mode_refuses_writes_but_line`.
- [ ] Implement; run the two test files (PASS). Commit `Debug sessions: freeze rule and multiplayer debug mode`.

### Task 9: Errors in the game's message log; no pop-ups during a match

**Files:** Modify `engine/agent.js` (rpc `dbgline(text)`, its queue drained in the game-loop hook; the message-box
handling), `engine/gametext.py` (our lines are not notices), `engine/youplay.py` (`post_line` calls),
`engine/daemon.py` (`_post_line` with the throttle; `game_lines` start option); Test `engine/tests/test_youplay.py`,
`engine/tests/test_gametext.py`, new `engine/tests/test_gamelines.py`.

**Interfaces:**
- Produces: `class youplay.LineGate(clock, same_s=30, any_s=2)` with `offer(text) -> str | None` (the line to post now,
  possibly with `(+N more, see the timeline)` appended for lines folded since the last one) and `flush() -> str | None`.
- The line: `[Debugger] <kind>: <message>` cut to 120 characters; kinds `warning`, `error`, `fatal`, `script`,
  `plugin`, `box`, and for severe ones `severe problem saved (<kind>)`.
- agent.js `dbgline(text)`: queued; posted at the next `Game::loop` onEnter with
  `MessageWin::add_simple_message(String const &, int, int)` (`0x007E9A50`, thiscall) on the global `message_win`
  (`0x00E8F820`); the `String` built as `chat` builds an owned one (`dup_string`); the two `int`s from its pseudocode
  (ron-re skill; Atlas `hud.html#message-entries`). Dropped when the window's tell flag (`+0x604`) is clear.
- Message boxes, every player: `MessageBoxTimeoutW` and `MessageBoxIndirectW/A` replaced; while a match plays the box
  is not shown: it returns `POPUP_ANSWER[type & 0xF]`, sends `popup`; at the menus the replacement calls the original
  (`NativeFunction` on the target) and still sends `popup`. A severe report's incident is opened by the `Error::report`
  hook before its box is reached (already the order: the report hook runs first).
- `gametext.py`: lines starting `[Debugger]` are not passed to the agent as `GAME NOTICE`.
- UI pref `gameLines` (default `true`), sent as `body.game_lines` with every start; `False` -> no `dbgline` calls.

- [ ] Tests: `test_line_throttle_and_fold` (31 identical lines in 1 s -> 1 posted, the next distinct one after 2 s
  carries `(+30 more, see the timeline)`), `test_line_cut_120`, `test_severe_line_text`, `test_debugger_lines_not_notices`,
  `test_game_lines_off`.
- [ ] Implement; run the test files (PASS); live check in Task 12. Commit `Debug sessions: errors in the game's message log, no pop-ups in a match`.

### Task 10: The agent's guess and the severe mark tool

**Files:** Modify `engine/talk.py` (kind `severe`), `engine/daemon.py` (`_tell_severe(inc)`, `op_mark(severe=...)`),
`engine/mcp_tools.py` (`mark` gains `severe`), `engine/rules.py` (`mark` stays allowed in You games);
Create `agent/rules/incident.md`; Modify `agent/CLAUDE.md` (Read-when row, one line), `agent/.claude/agents/ron-player.md`
(one line), `agent/manifest.json`; Test `engine/tests/test_talk.py`, `tests/agent/test_pack.py`.

**Interfaces:**
- Inbox kind `severe`: wakes `inbox --wait`, asks no answer; text `SEVERE PROBLEM #<n>: <kind>: <text> at <mm:ss>;
  folder <path>; write your guess to guess.md there`. Posted after the incident's files and dump are written.
- `op_mark(via=None, severe=False)`; MCP `mark` schema `{"severe": boolean}`.
- `agent/rules/incident.md`: read `incident.txt`, `dump.txt`, `match-log.txt`, the timeline around the time; a picture
  only when the text does not answer; `sym`/`atlas` allowed; write `guess.md` with sections What happened, Most likely
  cause (the game, RON Revived, another plugin, a mod, the agent's own orders), How sure, What to check next; use the
  Write tool; in a You game say one line in Talk and nothing in the game; `ron-player` writes a short guess and plays
  on.
- `incident.txt` shows `guess: written` once `guess.md` exists (the Recorder's tick checks).

- [ ] Tests: `test_severe_kind_wakes_and_needs_no_answer`, `test_mark_severe_opens_incident`, pack test: the
  Read-when table names `rules/incident.md`, core under 8 KB.
- [ ] Implement; run `tests.test_talk` and `tests/agent/test_pack.py` (PASS). Commit `Debug sessions: the agent's guess and the severe mark`.

### Task 11: The window and the host (severe key, Settings, debug status)

Invoke the frontend-design skill first.

**Files:** Modify `src/RoNRVDebugger/App/MarkKey.cs` (a second key), `src/RoNRVDebugger/App/AppSettings.cs`,
`src/RoNRVDebugger/Server/HostServer.cs` (the key's settings route), `ui/index.html`, `ui/styles.css`,
`ui/js/settings.js`, `ui/js/view.js` (debug status, You card's Severe mark), `engine/daemon.py` (`op_debug_status`);
Test `tests/RoNRVDebugger.Tests/` (MarkKey), `tests/ui/ui-check.mjs`, `tests/ui/fake_backend.py`.

**Interfaces:**
- Host: `MarkKeyService` registers a second hotkey id (`"RS"`) for the severe mark; `SetAsync` gains the severe key;
  the engine call is `mark` with `{via: 'key', severe: true}`. Default severe key `Ctrl+Shift+F10` (checked against
  the game's hotkeys with `keys`, as the mark key was); conflicts with the mark key refused.
- Engine `op_debug_status() -> {mode: 'single'|'multiplayer', problems: int, severe: int, last: {kind, text, folder}
  | None, folder: str}`; the UI polls it with the existing status poll.
- UI: a debug status in the toolbar (counts, mode badge, Open session folder, last severe with Open folder, Severe
  mark in agent games); Severe mark on the You card; Settings: Start with Steam (Task 1), Show errors in the game
  (Task 9), the severe mark key. No toast.

- [ ] Tests: host `SevereKeyRegistersSecondId`, `SameKeyRefused`; UI check: the debug status renders counts and the
  multiplayer badge from the fake backend, Settings rows stored.
- [ ] Implement; `pwsh -File build.ps1 -Test` (PASS). Commit `Debug sessions: window and severe key`.

### Task 12: Live checks, docs, version 0.5.0

**Files:** Modify `README.md`, `docs/design.md`, `docs/you-play.md` (a pointer to what changed), `docs/developers.md`,
`docs/open-items.md`, csproj `Version`, `agent/manifest.json`, `tests/agent/test_pack.py`; the Atlas
(`RoN-Engine-Atlas`: the waiting state, `add_simple_message`'s arguments, the mod list fields, crash order facts);
workspace `notes/locations/ron-rv-debugger.md`; memory.

- [ ] Live checks (engine alone, `RVDBG_STATE=<scratch> RON_DIR=<game> python -P -E engine/rondbg.py ...`, and the
  app): an agent battle with Steam on (hidden picture and capture work with Steam's overlay; `installed.txt` lists
  RON Revived and the game's mods); a forced level-2 report (`RVDBG_YOU_DEV=1`) -> one incident, no box, a
  `[Debugger]` line in the message log, `dump.txt` names the stack, `game.dmp` opens in WinDbg (`cdb -z`) with
  `.effmach x86`; the same report again -> no second incident; the severe mark key; a freeze (a `call` that sleeps the
  game thread 7 s) -> incident with threads; RON Revived's crash test -> crash incident with both dumps and the
  thread released; a You battle with the user (ask first) for the message log lines in fullscreen.
- [ ] Record what was and was not seen live in `docs/open-items.md` (online needs a second person).
- [ ] Docs, version, Atlas (`atlas_finish.py`), notes, memory; `pwsh -File build.ps1 -Test` (PASS).
- [ ] Whole-branch review (one, at the end), fixes, then merge `claude/you-play` and `claude/debug-sessions` into
  `main` (RoN-RV-Debugger) and the root branch; remove the worktrees.
