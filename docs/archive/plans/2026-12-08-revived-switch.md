# The RoN: Revived switch Implementation Plan

> Archived 2026-12-09: built as v0.5.1, the RoN: Revived switch (2026-12-08); `docs/revived-switch.md`. Its checkboxes were never ticked, so they do not show what was done.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a switch in the window that turns RON Revived on or off in `<game>\plugins\load-order.txt`, with Apply &
Restart / Apply & Wait / Cancel while a game runs, and a goodbye in the chat before a multiplayer game is closed.

**Architecture:** a new engine module `engine/revived.py` owns the file (read, edit, write) and the goodbye's
split; the daemon adds `revived_status` and `set_revived` (the restart work in a background thread, as
`viewer_button`); the viewer adds a status field and `POST /api/revived`; the window adds the switch and a small
dialog.

**Tech Stack:** Python 3 standard library (engine, `unittest`), plain ES modules (ui), the fake backend and
headless Edge UI check.

**Spec:** `docs/revived-switch.md`

## Global Constraints

- Only the line of RON Revived's plugin id changes in `load-order.txt`; comments, other lines, order, BOM and line
  endings stay; written through a temporary file and `os.replace`.
- The goodbye default, verbatim: `RoN: Revived Debugger - Sorry! I had to force exit the game. This could be to
  change a setting, to fix a bug, or some other reason. A human likely chose to do this. Take care!`
- Chat lines at most `gametext.CHAT_MAX` (128) characters.
- Popup texts verbatim: title `Enable RoN: Revived` / `Disable RoN: Revived`; body `The game must be restarted for
  changes to be applied.`; buttons, left to right, `Apply & Restart`, `Apply & Wait`, `Cancel`.
- Person-only: a viewer route, no MCP tool, no `rvdbg` command.
- Live checks only on a mirror copy (`devtools/game-mirror`), never `<game>`.
- Every text file CRLF (`crlf-convert`); version 0.5.1 (`src/RoNRVDebugger/RoNRVDebugger.csproj`).

## Review Focus

1. A `load-order.txt` with a BOM, LF endings, no final newline, a differently cased `ron revived` line, or a
   duplicate line: only the first matching line changes, the rest byte-identical (Task 1 tests).
2. No `load-order.txt` at all (a fresh loader install): turning off creates it with the loader's header; turning on
   writes nothing (Task 1 test).
3. The goodbye typed at the main menu would press menu hotkeys: outside a match it is typed only while the modal
   window is `SetupWin`, else skipped with a line (Task 2 test).
4. A second click while a restart runs: refused as busy, the file not written twice (Task 2 test).
5. A failed restart or a refused goodbye line: the file stays written, the agent and the window are told, busy is
   cleared (Task 2 test).

---

### Task 1: `engine/revived.py`, the file and the goodbye

**Files:**
- Create: `engine/revived.py`
- Test: `engine/tests/test_revived.py`

**Interfaces:**
- Consumes: `gamefind.REVIVED`, `gamefind.LOADER_DLL`, `gamefind.revived_winmm(game)`, `gamefind._ini(path)`,
  `installed._load_order(plugins_dir)`, `gametext.CHAT_MAX`.
- Produces:
  - `GOODBYE: str` (the constraint's text); `HEADER = '# Load order: top loads first; the lowest plugin wins. A
    leading - turns a plugin off.'`
  - `plugin_id(game_dir) -> str | None`: the stem of the `plugins\*.dll` whose same-name `.ini` `[Plugin] Name` is
    RON Revived (case-insensitive), else `'RON Revived'` when `plugins\RON Revived.dll` exists, else None.
  - `edit_order(text: str, plugin: str, on: bool) -> str` (pure).
  - `state(game_dir) -> {'installed': bool, 'available': bool, 'reason': str | None, 'plugin': str | None,
    'on': bool | None}`.
  - `set_on(game_dir, on: bool) -> {'plugin': str, 'on': bool, 'changed': bool}`; RuntimeError(reason) when not
    available.
  - `goodbye_lines(text: str, limit: int = CHAT_MAX) -> list[str]`.

- [ ] **Step 1: Write the failing tests** (`unittest`, temp folders as `test_installed.py` builds them)

```python
def test_edit_off_keeps_the_rest(self):
    t = '﻿# Load order\r\nOther\r\nron revived\r\n-Spare'
    self.assertEqual(revived.edit_order(t, 'RON Revived', False), '﻿# Load order\r\nOther\r\n-ron revived\r\n-Spare')
def test_edit_on_and_duplicates(self):
    self.assertEqual(revived.edit_order('-RON Revived\n-RON Revived\n', 'RON Revived', True), 'RON Revived\n-RON Revived\n')
def test_edit_missing_line(self):
    self.assertEqual(revived.edit_order('# h\r\nOther', 'RON Revived', False), '# h\r\nOther\r\n-RON Revived\r\n')
    self.assertEqual(revived.edit_order('# h\r\nOther', 'RON Revived', True), '# h\r\nOther')
def test_set_on_without_file(self):     # off: header + '-RON Revived', CRLF, no BOM; on: no file written
def test_set_on_unchanged(self):        # changed False and the file's mtime/bytes untouched
def test_state(self):                   # installed/available/reason for: nothing; plugin + no shfolder.dll
                                        # ('The plugin loader (shfolder.dll) is not installed'); winmm.dll +
                                        # ron_camera.ini ('The older RON Revived build (winmm.dll) has no on/off
                                        # switch'); plugin + loader (available, on from load-order.txt)
def test_plugin_id_by_ini_name(self):   # 'Revived2.dll' + 'Revived2.ini' Name=RON Revived -> 'Revived2'
def test_goodbye_default(self):
    self.assertEqual(revived.goodbye_lines(revived.GOODBYE), [
        'RoN: Revived Debugger - Sorry! I had to force exit the game.',
        'This could be to change a setting, to fix a bug, or some other reason. A human likely chose to do this. Take care!'])
def test_goodbye_long_sentence_and_blank(self):   # a 300-char sentence -> lines <= 128 cut at spaces; '  ' -> []
```

- [ ] **Step 2: Run** `cd engine; python -P -E -m unittest tests.test_revived -v`. Expected: FAIL (no module).
- [ ] **Step 3: Implement `engine/revived.py`.** `edit_order`: the line ending is the text's first `\r\n` or `\n`
  (CRLF when none); the first non-comment line whose `strip().lstrip('-').strip()` equals the plugin
  case-insensitively gets `'-'` added or removed, keeping its own spelling; when none and `on` is False, append
  `-<plugin>` (adding a line ending first when the text lacks a final one). `set_on` reads bytes as
  `utf-8` (keeping a BOM via `utf-8-sig` detection), writes `load-order.txt.tmp` then `os.replace`. A new file is
  `HEADER` + line + CRLF. `goodbye_lines`: collapse whitespace, split after `[.!?]` + space, pack sentences
  greedily up to `limit`, a longer sentence packed by words, a longer word cut.
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `engine/revived.py engine/tests/test_revived.py`: "revived.py: RON Revived on/off in
  load-order.txt, the goodbye's lines".

### Task 2: the daemon and the viewer

**Files:**
- Modify: `engine/daemon.py` (`op_chat` split, new `revived_status`, `set_revived`, `BUTTON_NAMES`)
- Modify: `engine/viewer.py` (`POSTS`, status field `revived`, route `/api/revived`)
- Test: `engine/tests/test_revived.py` (daemon class), `engine/tests/test_viewer.py` (`FakeDaemon`, route)

**Interfaces:**
- Consumes: Task 1's `revived.state`, `revived.set_on`, `revived.goodbye_lines`, `revived.GOODBYE`;
  `ctw.modal_window(g)`; `gamekind.describe`; `op_restart`, `op_menu`, `op_stop`, `_stop_before_start`.
- Produces:
  - `Daemon._chat_command(g, text, to) -> dict` and `Daemon._chat_keys(text, to, playing) -> dict`: `op_chat`'s two
    branches moved out unchanged; `op_chat` calls them.
  - `Daemon.revived_status(st=None, mods_info=None) -> dict`: `revived.state(...)` plus `loaded` (True/False when
    a game runs: RON Revived among `mods_info['plugins']`; None without a game), `pending` (game runs and
    `on != loaded`), `multiplayer` (`self.online` or `gamekind.describe(st)['where'] != 'single'`), `goodbye`
    (`revived.GOODBYE`).
  - `Daemon.set_revived(on: bool, action: str, goodbye: str | None = None) -> dict`: action `'write'` (no game, or
    Apply & Wait) or `'restart'` (Apply & Restart; ValueError without a running game). Refuses while `self.busy`.
    Writes the file first (both actions). `'write'` returns `{'on', 'changed', 'action'}`; `'restart'` sets
    `self.busy = 'revived'` and returns `{'on', 'changed', 'action', 'started': 'revived'}` while a thread does:
    multiplayer → each `goodbye_lines(goodbye)` line (in a match `_chat_command`, retrying a flood refusal every
    1 s for up to `GOODBYE_RETRY_S = 10`; outside a match `_chat_keys` only when `ctw.modal_window(g)[0] ==
    'SetupWin'`, else skipped), then `GOODBYE_GAP_S = 2.0`; then `op_restart` when `self.last_start`, else
    `_stop_before_start` + `op_menu(player=self.player)`. Busy cleared in `finally`.
  - Agent messages (`op_say`, `_source` viewer, kind `'revived'`): on write, `'The person turned RoN: Revived
    {on|off} for the next start (plugins\load-order.txt).'` plus `' The running game keeps it {on|off} until it
    restarts.'` when a game runs; on restart, `'Pressed Apply & Restart: RoN: Revived is turned {on|off} and the
    game restarts{, after a goodbye in the chat}. Wait for it (rvdbg status), then carry on.'`; on a refused line
    or failed restart, `'Apply & Restart: ' + reason`.
  - Viewer: status gains `'revived': d.revived_status(g, mods_info)` (None on error).
    `POST /api/revived` `{"on": bool, "action": "write" | "restart", "goodbye": str (optional)}` → 200 with the
    result or `{"error"}`; 400 for bad JSON or types.

- [ ] **Step 1: Write the failing tests.** Daemon (`Daemon(sym=S, types=P)` as `test_talk.py`; patch
  `revived.state`/`set_on` or point a temp game folder in; a fake game whose `needs_stop()` is True):
  `test_write_without_game` (file written, one `'revived'` inbox message), `test_restart_needs_game`
  (ValueError), `test_restart_busy_refused` (busy set → RuntimeError, `set_on` not called),
  `test_restart_multiplayer_says_goodbye_then_restarts` (two `_chat_command` calls with the default lines, in
  order, then `op_restart`), `test_goodbye_outside_room_skipped` (`modal_window` → `('TopMenu', 1)`: no
  `_chat_keys` call, restart still runs), `test_restart_failure_clears_busy` (`op_restart` raises → busy None,
  failure message posted). Viewer: `test_revived_route` (200 with the FakeDaemon's result; `{"on": "yes"}` and
  `{"action": "later"}` → 400; `b'not json'` → 400), and the status carries `revived`.
- [ ] **Step 2: Run** `cd engine; python -P -E -m unittest tests.test_revived tests.test_viewer -v`. Expected: the
  new tests FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Wait for the thread in tests with a join on `threading.enumerate()`
  thread named `viewer-revived`.
- [ ] **Step 4: Run** the full engine suite `cd engine; python -P -E -m unittest discover -s tests`. Expected: all
  pass (`op_chat`'s existing tests unchanged).
- [ ] **Step 5: Commit** "Revived switch: daemon and viewer route".

### Task 3: the window

Invoke the `frontend-design` skill first; the look follows the Play and Sight switches and the `ctwDlg` dialog.

**Files:**
- Modify: `ui/index.html` (switch after `#mods` in `.bar-status`; `<dialog class="dlg dlg-small" id="rvDlg">`),
  `ui/js/view.js`, `ui/styles.css`, `ui/js/guide.js` (an entry for the switch)
- Modify: `tests/ui/fake_backend.py` (status `revived`, `POST /api/revived`), `tests/ui/ui-check.mjs`

**Interfaces:**
- Consumes: status `revived` and `busy`; `POST api/revived` (Task 2).
- Produces: ids `#revived` (group), `#rvSwitch` (role switch), `#rvNote` (`applies at next start`), `#rvDlg`,
  `#rvTitle`, `#rvByeRow`, `#rvBye` (textarea), `#rvRestart`, `#rvWait`, `#rvCancel`, `#rvMsg`.

- [ ] **Step 1: UI check cases (failing)** in `ui-check.mjs` against the fake backend: no game → a click posts
  `{on: false, action: 'write'}` without opening `#rvDlg`; a running single-player game → the click opens `#rvDlg`
  titled `Disable RoN: Revived`, `#rvByeRow` hidden, Apply & Wait posts `{action: 'write'}`, Cancel posts nothing
  and the switch stays On; a multiplayer status → `#rvByeRow` shown with the default text, Apply & Restart posts
  `{action: 'restart', goodbye: <text>}`; `installed: false` → `#revived` hidden; `available: false` → disabled
  with the reason as its title; `pending: true` → `#rvNote` shown.
- [ ] **Step 2: Run** `pwsh -File build.ps1 -Test` up to the UI check (or the UI check alone per
  `docs/developers.md` "Tests"). Expected: the new cases FAIL.
- [ ] **Step 3: Implement** the switch (shows `revived.on`; disabled while busy, disconnected or not available),
  the dialog (`openDialog`/`closeDialog` as `ctwDlg`; the textarea refilled from `revived.goodbye` each time it
  opens) and the result line through `say`.
- [ ] **Step 4: Run** the UI check; look at its screenshots at 1600 and 1100 px (switch in the status row, the
  dialog in both states). Expected: pass, nothing overlapping.
- [ ] **Step 5: Commit** "Revived switch: the window".

### Task 4: docs and version

**Files:** `src/RoNRVDebugger/RoNRVDebugger.csproj` (0.5.1), `README.md` (players: the switch, Apply & Restart,
Apply & Wait, the goodbye, that Steam's Play follows it), `docs/design.md` (version line), `docs/developers.md`
(module table: `revived.py`, the route), `docs/research/viewer.md` (route table), `docs/revived-switch.md`
(status: built; what the live checks saw), `docs/open-items.md` (anything not checked live).

- [ ] **Step 1:** edit, CRLF, `pwsh -File build.ps1 -Test` (all suites + build). Expected: all pass,
  `dist\RoN-RV-Debugger-0.5.1.exe`.
- [ ] **Step 2: Commit** "Revived switch: docs, version 0.5.1".

### Task 5: live checks on a mirror

- [ ] **Step 1:** `python -P -E devtools/game-mirror/mirror.py make <scratch>\mirror`; copy loader 1.2.0's
  `shfolder.dll` and RON Revived's plugin (`RON Revived.dll`, `.ini`, folder) from `<game>\plugins` (read only).
- [ ] **Step 2:** engine alone (`RVDBG_STATE=<scratch>\state RON_DIR=<scratch>\mirror python -P -E
  engine/rondbg.py ...`), the switch through `POST /api/revived` on the engine's viewer: off and on with no game
  (file, then the loader's script at the next start: `<mirror>\patriots.exe` swapped, `loader.log`); a battle
  with Revived on → Apply & Restart off (the game restarts without the DLL; note what Restart reports for a
  Revived-only nation); Apply & Wait (file written, game untouched, `pending` true until a restart).
- [ ] **Step 3:** an online start with Steam (host a lobby alone): Apply & Restart → the two goodbye lines echo in
  the room (`SetupWin::add_chat`), the gap before the second, then the restart. Set `GOODBYE_GAP_S` /
  `GOODBYE_RETRY_S` from what is seen.
- [ ] **Step 4:** `mirror.py remove <scratch>\mirror`; record results in `docs/revived-switch.md`; commit.
