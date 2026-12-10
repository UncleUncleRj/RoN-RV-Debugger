# The board: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the agent always has the battlefield in front of it: a `board` tool (a text map with a key), up to 3 `BOARD:` lines pushed on replies, a `WARNING:` line on orders that cross a defence's reach, and the named groups as its forces (make-up names, task names, merge, rename).

**Architecture:** a pure module `board.py` (categories and names, memory, forces, the grid, the digest rules, the way check) fed by a mixin `boardops.py` (`BoardOps`, beside `PlayOps` and `CampaignOps`) that scans the game every 3 s on a background thread while the agent plays, keeps the last snapshot, answers `board`, adds the digest in `Daemon.handle` and the warning in `op_order`. The group tool stays in `play.py`.

**Tech Stack:** Python 3 (standard library), the Frida agent (`agent.js`, one line), unittest.

**Spec:** `docs/board.md` (approved 2026-12-09).

## Global Constraints

- CRLF on every text file (the `crlf-convert` skill's script); tests: `python -P -E -m unittest discover -s tests -p <file>` from `devtools/rondbg`.
- Matrix Vision off never shows what the player could not know: board, digest and warnings read the In sight view (own objects, objects seen now, the memory), never the engine view.
- The switches: `board` is in the reads row `('filtered', 'run', 'filtered', 'run', 'refused', 'run')` and in `FILTER_BUILT`; the digest and the scanner follow the same rule; nothing runs while the person plays (`you_playing()`).
- Never refuse an order for strategy: the warning is a line added to a sent order.
- Online: the scanner runs only while the sight job's own time on the game thread is under 5 ms; otherwise the board scans only on `board` calls and the digest is off.
- Game time = frame / 15 s. Scan period 3 s wall time; unit memory 60 s game time; digest repeat 60 s game time; "ungrouped" after 30 s game time; at most 3 `BOARD:` lines per reply; at most 25 key lines; grid at most 48 columns.
- `agent/CLAUDE.md` stays under 8,000 bytes (it is 7,955).
- Raise RoN-RV-Debugger's version (csproj `Version`) before the build: 0.7.6. Run `tools/pull_lessons.py` before the build.

## Review Focus

1. Matrix Vision switched on then off mid-match: an enemy tower seen only through the engine must vanish from `board`, the digest and the warning at once (the snapshot keeps both views; the reader picks by the current switch). Test in Task 2 and Task 5.
2. A new battle in the same game process and run (Conquer the World): groups, memory, digest state and the snapshot of the last battle must not carry over (state keyed by `(pid, run, epoch)`, the epoch raised when the frame goes back). Test in Task 1 and Task 5.
3. `@NAME` whose units all died: the order is refused in one line naming the group, not sent empty. Test in Task 1.
4. The same situation on every reply: one line, then silence until its key changes or 60 s pass. Test in Task 4.
5. A snapshot older than 15 s, or from a match that ended: no digest, no warning. Test in Task 5.

---

### Task 1: Groups: make-up names, add, rename, the dead leave, last order

**Files:**
- Modify: `devtools/rondbg/units.py` (`_objects` adds `'ptype'`; new `type_info`)
- Create: `devtools/rondbg/board.py` (only the naming part in this task)
- Modify: `devtools/rondbg/play.py:1367-1430` (`_group_store`, `_expand_ids`, `op_group`), `play.py:1997` (`op_order` remembers a group's order)
- Modify: `devtools/rondbg/rondbg.py:206-209,492-496` (CLI `--add`, `--rename`), `devtools/rondbg/mcp_tools.py:160-166`
- Test: `devtools/rondbg/tests/test_board_groups.py`

**Interfaces:**
- Produces: `units.type_info(g, ptype) -> {'cat': int, 'range': int, 'xs': int, 'ys': int}` (int32 reads: `TypeData::cat` +0x14, `ObjectTypeData::max_range` +0x1FC, `x_size` +0x234, `y_size` +0x238; rise.pdb); unit and building dicts gain `'ptype'`.
- Produces: `board.CAT_WORDS = {0: 'infantry', 1: 'cavalry', 2: 'armor', 3: 'artillery', 4: 'support', 5: 'support', 6: 'mixed-navy', 7: 'mixed-navy', 8: 'air'}`; `board.makeup_word(cats: list[int]) -> str`; `board.next_name(word: str, taken) -> str`.
- Produces: `PlayOps._type_cat(g, ptype) -> int` (cached per pid via `type_info`); `PlayOps._match_key(g) -> tuple` = `(pid, str(run), epoch)`, the epoch raised when `rpc.status()['frame']` is below the last frame seen; `_group_store` keys on it. `self._group_orders: {name: {'verb', 'x', 'y', 'target', 'frame'}}` (same key).
- Produces: `op_group(self, name=None, ids=None, drop=False, add=False, rename=None)`.

- [ ] **Step 1: Write the failing tests** (`test_board_groups.py`, fakes from `test_orders`: `daemon`, `FakeGame`, `ME`; patch `_units_of` to own units with `ptype`, `_type_cat` to a dict)
  - `test_makeup_word_follows_the_game`: `makeup_word([0,0,0,0])=='infantry'`; `[0,0,0,0,1,1]=='mixed-army'` (second has half); `[0,0,0,0,0,1]=='infantry'`; `[2,2,6]=='mixed-expedition'`; `[0,0,1,1,6]=='mixed-expedition'`; `[6,7]=='mixed-navy'`; `[8]=='air'`; `[4,5]=='support'`; `[]=='mixed-army'`.
  - `test_next_name`: `next_name('infantry', {'infantry-1','infantry-3'})=='infantry-2'`.
  - `test_nameless_save_takes_the_makeup_name`: `group --ids 1 2` (both cat 0) -> store has `infantry-1`, line starts `group infantry-1: 2 units`.
  - `test_a_unit_is_in_one_group`: `group a --ids 1 2`, `group b --ids 2 3` -> `a == [1]`, `b == [2, 3]`; `group b --add --ids @a` -> `a` removed, `b == [2, 3, 1]`, a line says `a` was merged in.
  - `test_rename_keeps_units_and_order`: rename `infantry-1` to `attack-blue`; the old name is gone, `_group_orders` moved; renaming onto a taken name raises `ValueError` naming it; a name with `@` raises.
  - `test_dead_leave`: store `a=[1,2,9]`, unit 9 not alive -> `@a` expands to `1 2`; `group` lists `a: 2 alive ...; 1 lost since the last list` and the store becomes `[1, 2]`; all dead -> `order move --ids @a` raises `group a has no living units`.
  - `test_order_by_group_is_remembered`: `order move --ids @a --x 10 --y 12` -> `_group_orders['a']` has verb `move`, `x` 10; `group` lists `last order move to (10,12)`.
  - `test_new_battle_resets_groups`: frame 900 then 30 on the same pid and run -> `group` lists none.
- [ ] **Step 2: Run** `python -P -E -m unittest discover -s tests -p test_board_groups.py`; expected: errors (no `board`, no `add`).
- [ ] **Step 3: Implement** the Interfaces above. `makeup_word`: count categories; lead = the most common (ties: the lower category); ship = any of 6, 7; lead in (0, 1) and the second count x 2 >= the lead count -> `mixed-expedition` if ship else `mixed-army`; lead in (2, 3) and ship -> `mixed-expedition`; else `CAT_WORDS.get(lead, 'mixed-army')` (the game's rule: Atlas hotkeys.html, "Group names and upkeep", `HotKeyGroupOut::update_name` 0x007152F0). Groups hold your living units only; `_expand_ids` drops the dead and raises on a group left with none. Name check: letters, digits, `-`, `_`. `op_order`: when the raw `ids` is one `@NAME` word and a command was sent, store the order under that name.
- [ ] **Step 4: Run** the test file, then `test_orders.py` and `test_wait_map_follow.py`; expected: all pass.
- [ ] **Step 5: Commit** `group: make-up names, --add moves, --rename, the dead leave, last order`.

### Task 2: The snapshot: memory, views, forces

**Files:**
- Modify: `devtools/rondbg/board.py`
- Test: `devtools/rondbg/tests/test_board.py`

**Interfaces:**
- Consumes: `CAT_WORDS`, `makeup_word` (Task 1).
- Produces: object dicts `{'who', 'id', 'kind': 'unit'|'building', 'type', 'cat', 'military', 'x', 'y', 'hp', 'max_hp', 'reach': float, 'city': bool, 'seen': bool, 'last_seen': float|None}`.
- Produces: `board.reach(info) -> float` = `range + (xs + ys) / 4` when `range > 0`, else 0 (the range circle's footprint term, Atlas combat.html "Range circles").
- Produces: `class Memory` with `update(others: list, seen: dict, in_sight: dict, t: float)`, `known(t) -> list` (remembered objects with `last_seen`), `tiles() -> list[(x, y)]` (remembered buildings' tiles); rules: a building seen stays until its tile is in sight and it is not seen; a unit stays 60 s of game time after it was last seen.
- Produces: `board.make_snapshot(me, t, frame, bounds, own: list, others: list, seen: dict, memory: Memory, enemies: set, cities: set) -> dict` with `'engine'` (every object, unseen ones `'seen': False`) and `'insight'` (own + seen now + `memory.known(t)`), plus `me, t, frame, bounds, enemies`; `board.view(snap, sight: str) -> list` (`'engine'` or `'insight'`, anything else -> `'insight'`).
- Produces: `board.clusters(units, gap=4.0) -> list[list]` (single link, tile distance); `board.centre(units) -> (x, y)`; `board.forces(objs, me, groups: dict, orders: dict) -> list[{'name', 'units', 'centre', 'order'}]` (each named group with living military members, then clusters of your other military units named `other units`); `board.SCOUTS` = the scout line names, left out of forces.

- [ ] **Step 1: Write the failing tests** (`test_board.py`, hand-made dicts)
  - `test_insight_view_never_holds_the_unseen`: enemy tower not seen -> absent from `view(snap, 'insight')`, present with `seen False` in `view(snap, 'engine')`; `view(snap, 'nonsense')` equals the insight view.
  - `test_memory_keeps_buildings_until_seen_gone`: tower seen at t=10, unseen at t=20 with its tile not in sight -> known with `last_seen` 10; at t=30 tile in sight and tower not seen -> gone.
  - `test_memory_forgets_units_after_60_s`: unit seen at t=0 -> known at t=59, gone at t=61.
  - `test_never_seen_is_never_known`.
  - `test_reach`: `reach({'range': 10, 'xs': 2, 'ys': 2}) == 11.0`; range 0 -> 0.
  - `test_forces_groups_then_clusters`: group `attack-blue=[1,2]`, units 3 and 4 near each other, 5 far -> forces `attack-blue`, `other units` (3, 4), `other units` (5); a Scout is in no force.
- [ ] **Step 2: Run** `python -P -E -m unittest discover -s tests -p test_board.py`; expected: failures.
- [ ] **Step 3: Implement** in `board.py`.
- [ ] **Step 4: Run** it; expected: pass.
- [ ] **Step 5: Commit** `board: the snapshot, the player's memory, forces`.

### Task 3: The map and its key

**Files:** Modify `devtools/rondbg/board.py`; Test `devtools/rondbg/tests/test_board.py`

**Interfaces:**
- Consumes: Task 2's view, `forces`, `reach`.
- Produces: `board.render(objs, me, enemies, forces, bounds, around=None, radius=12, explored=None, prev=None) -> {'lines': list[str], 'state': dict}`. `around`: `(x, y)`; `None` = the whole map scaled to at most 48 columns. `explored(x, y) -> bool` or `None` (Matrix Vision on: no fog). `prev`: the last call's `state` for the `changes since` line.
- Cell priority (first wins): your force (its number in the key, 1..9), enemy soldiers `S`, enemy defence `T` (Tower and Fort types both, the key names them), enemy city `X`, your city `C`, your other units `a`, your building `B`, enemy civilian `c` or building `b`, in an enemy defence's reach `:`, explored `.`, unexplored ` `.
- Head line: `board around <name or tile> (x,y), 1 char = N tile(s)` and the legend line; key lines (at most 25): defences with reach and distance from the nearest force (named), cities, enemy armies (count, types, centre), your forces with last order; a last line `changes since m:ss ago: ...` (new sightings, buildings gone, forces that moved more than 5 tiles) when `prev` is given.

- [ ] **Step 1: Write the failing tests**: `test_whole_map_scales_to_48_columns` (bounds 200x200 -> every map row <= 48 chars + margin); `test_around_is_one_tile_per_char` (radius 12 -> 25 rows); `test_cell_priority` (a force on a reach cell shows its number); `test_reach_is_shaded` (a cell 5 tiles from a reach-10 tower is `:`); `test_unexplored_is_blank_only_with_fog`; `test_key_names_distances` (`9 tiles from attack-blue`); `test_key_is_capped_at_25`; `test_changes_line` (a tower new since `prev` -> `spotted Tower 2:2010`).
- [ ] **Step 2: Run**; expected: failures.
- [ ] **Step 3: Implement** `render`.
- [ ] **Step 4: Run**; expected: pass.
- [ ] **Step 5: Commit** `board: the map and its key`.

### Task 4: The digest rules and the way warning

**Files:** Modify `devtools/rondbg/board.py`; Test `devtools/rondbg/tests/test_board.py`

**Interfaces:**
- Produces: `board.band(d) -> int` (0: over 15, 1: 10 to 15, 2: 5 to 10, 3: under 5 tiles).
- Produces: `class Digest` with `lines(objs, me, enemies, forces, t, first=False) -> list[str]` (at most 3, each starting `BOARD: `), rules in this order: In reach (a force member within reach + 3 of an enemy defence), Closing in (an enemy cluster of soldiers within 15 tiles of a force or your city, nearer than at the last digest), Found (an enemy city or defence seen for the first time; with `first=True` and Matrix Vision on one summary line `BOARD: enemy defences: N cities, N Towers, ... (board shows where)`), Ungrouped (soldiers of yours in no group for over 30 s while any group exists: names them and suggests `group --ids ...`). Repeat key: `(rule, force or object id, round(count / 5), inside reach, band)`; a key comes back only when it changes or after 60 s.
- Produces: `board.seg_hits_circle(p0, p1, c, r) -> bool`; `board.way_warning(objs, enemies, start, dest, skip_id=None) -> str | None`: `WARNING: the way from (x0,y0) to (x1,y1) passes through the reach of <Type> P:ID (x,y), reach N; board around=x1,y1 shows the ground` (the nearest crossing defence; the target building itself skipped).

- [ ] **Step 1: Write the failing tests**: `test_in_reach_line`; `test_calm_board_says_nothing`; `test_same_situation_once_then_after_60_s` (t=0 line, t=3 none, t=61 line again); `test_key_change_repeats` (count 12 -> 20 repeats); `test_closing_in_only_when_nearer`; `test_found_once`; `test_found_summary_first_scan`; `test_ungrouped_after_30_s_only_with_groups`; `test_at_most_3_lines`; `test_seg_hits_circle` (through, tangent-miss, ends inside); `test_way_warning_skips_the_target`.
- [ ] **Step 2: Run**; expected: failures.
- [ ] **Step 3: Implement**.
- [ ] **Step 4: Run**; expected: pass.
- [ ] **Step 5: Commit** `board: the digest rules and the way warning`.

### Task 5: BoardOps: the scan, the tool, the digest and the warning in replies

**Files:**
- Create: `devtools/rondbg/boardops.py` (`class BoardOps`)
- Modify: `devtools/rondbg/daemon.py:115` (bases `PlayOps, CampaignOps, BoardOps`), `daemon.py:310-321` (digest lines), `devtools/rondbg/play.py` `op_order` (warning line, scan kick), `devtools/rondbg/rules.py:124-125,191` (`board` in the reads row and `FILTER_BUILT`), `tests/test_sight.py:458` (the `FILTER_BUILT` set), `devtools/rondbg/agent.js:157` (`sees` job returns `ms`), `devtools/rondbg/sight.py:check_all` (optional `timing` list gets the job's `ms`), `devtools/rondbg/mcp_tools.py` (`board` tool; `order`/`army`/`group` descriptions), `devtools/rondbg/rondbg.py` (CLI `board --around --radius`)
- Test: `devtools/rondbg/tests/test_board_ops.py`

**Interfaces:**
- Consumes: Tasks 1 to 4; `PlayOps._units_of`, `_buildings_of`, `_me`, `_site_world` (cities: `c['o']` object id, `c['who']` leader from 0), `_order_world(g, me, insight).is_enemy(who)`, `players(g)`, `_match_key(g)`, `_group_store`, `_group_orders`, `sight.check_all`.
- Produces: `BoardOps._board_scan(g) -> dict` (snapshot plus `'key': _match_key(g)`, `'wall': time.time()`, `'job_ms'`); cities refreshed at most every 30 s; `_board_kick()` (starts or wakes the thread `board-scan`); `_board_loop()` (every 3 s while `_board_on()`); `_board_on() -> bool` (game alive, a match plays, not `you_playing()`, `mode_rule('board', {}, play_mode, sight) != 'refused'`, and not online unless the last `job_ms < 5`); `op_board(around=None, radius=12)` (a fresh scan, then `board.render` with the view for `self.sight`; `around` = `@NAME`, an id, `P:ID` or `x,y`; Matrix Vision off: one sight job on the cell centres for `explored`); `_board_digest() -> list[str]` (empty unless the snapshot is under 15 s old, of this match, and `_board_on()`); `_board_warning(g, me, verb, ids, x, y, target) -> str | None` (verbs `move`, `attack`, `patrol`, `advance`; start = the centre of the ordered units in the view; dest = `(x, y)` or the target's tile).
- The digest goes into `rep['messages']` before the user's messages, for `AGENT_SOURCES`, every op but `board`, `shutdown`, `notices`.

- [ ] **Step 1: Write the failing tests** (`test_board_ops.py`; a `FakeGame` from `test_orders` with `_board_scan` inputs patched: `_units_of`, `_buildings_of`, `_site_world`, `sight.check_all`, `type_info`)
  - `test_board_tool_renders` (Matrix Vision on, around `@attack-blue`): head line names it; the tower is in the key.
  - `test_insight_switch_hides_engine_objects` (scan with sight `engine`, then `d.sight = 'insight'`): `board`, `_board_digest()` and the warning never name the unseen tower.
  - `test_digest_rides_on_replies` (a `state` reply carries `BOARD: ` in `messages`; a second reply does not repeat it).
  - `test_no_digest_when_stale_or_other_match` (snapshot 16 s old; frame back to 30).
  - `test_no_scan_on_lmh_without_matrix_vision_or_you_play`.
  - `test_online_slow_sight_turns_the_digest_off` (`job_ms` 9, `mp` True -> `_board_on()` False; `board` still answers).
  - `test_order_through_reach_is_sent_with_a_warning` (the order job is sent; last line starts `WARNING: the way`).
  - `test_rules_row` (`mode_rule('board', {}, p, s)` for the six cells; `'board' in FILTER_BUILT`).
- [ ] **Step 2: Run**; expected: failures.
- [ ] **Step 3: Implement**. The thread is a daemon thread like `_follow_loop`; every read in it is wrapped so one failure skips one scan. `op_order` calls `_board_warning` before sending (the snapshot of the ground before the move) and appends its line after the outcome; it calls `_board_kick()` after a send.
- [ ] **Step 4: Run** the new file, then the whole suite `python -P -E -m unittest discover -s tests` (log to `misc`-style dated file in the scratchpad); expected: all pass.
- [ ] **Step 5: Commit** `board: the scanner, the board tool, the digest and the order warning`.

### Task 6: The agent's instructions, the Atlas side finding, docs, build

**Files:**
- Modify: `agent/.claude/agents/ron-player.md`, `agent/.claude/skills/rvdbg-play/SKILL.md`, `agent/rules/play.md`, `agent/CLAUDE.md` (tool table row: add `board`), `agent/ronplay.md` (the city-attack line points at `board(around=...)`), `docs/board.md` (status: built), `src/RoNRVDebugger/RoNRVDebugger.csproj` (0.7.6)
- Atlas (separate repo, `RoN-Engine-Atlas` worktree): `deploy/re/combat.html` and `deploy/re/hud.html` (rise.pdb names `ObjectTypeData +0x200` `splash_area`, while the pages call it the minimum range: check the writer with `ron.py` and correct or mark Open), `deploy/updates.html`, `deploy/index.html`
- Root: `notes/locations/ron-rv-debugger.md` (0.7.6), `notes/decisions.tsv` (rows to `in force`), memory `ron-rv-debugger.md`

- [ ] **Step 1:** Agent files: `BOARD:` and `WARNING:` lines are the engine's view: act on them before the next order; before an attack `board(around=<target>)`; the group scheme (make-up names from `group --ids`, `--rename` for the task, `--add` to fold in, orders by `@NAME`). Run `python -P -E -m unittest discover -s tests/agent` (from the repo root's `tests`) and check `agent/CLAUDE.md` < 8,000 bytes.
- [ ] **Step 2:** Atlas side finding (the `ron-re` skill; `frontend-design` before the HTML edit; `atlas_finish.py`).
- [ ] **Step 3:** `tools/pull_lessons.py`; version 0.7.6; build as for 0.7.5 (`docs/developers.md`); `--verify-host` on the new exe with no other instance running.
- [ ] **Step 4:** Notes, decisions, memory; CRLF check on every changed file; merge each repo's `claude/board` into `main`; `rondbg shutdown` so the daemon reloads.
