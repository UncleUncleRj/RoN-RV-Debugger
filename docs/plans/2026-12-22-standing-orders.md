# Standing Orders Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The agent sets rules and a list of orders through one tool, `plan`; the engine carries them out and hands over a report at sync times told once, or early in an emergency. Released as 1.3.0.

**Architecture:** A pure core (the order list, the rules, the claims, the report, the sync desk) that knows no game, fed by one read of the match a second (`planview`) and drained by a daemon mixin (`planops`) whose runner thread sends through `Daemon.dispatch`. The MCP server waits for a report in short slices, so a silent engine is noticed.

**Tech Stack:** Python 3.14 standard library, the existing Frida jobs, mini-racer (custom rules), C#/.NET (the launch text), plain JavaScript (the window), unittest.

**Spec:** `docs/standing-orders.md` (approved 2026-12-22). Read the sections a task names; this plan does not repeat its reasons.

## Global Constraints

- Engine code is flat in `devtools/rondbg/`, one job per file; daemon ops are mixins `*ops.py` with `op_<name>`; shared addresses live in `addrs.py`. Search before adding a helper.
- Comments and docstrings say what and why, never history (no versions, dates, run ids, or who asked).
- Every text file is CRLF: `python C:\Users\minus\.claude\skills\crlf-convert\scripts\crlf.py <files>` on new and edited files before each commit.
- Engine tests: from `devtools\rondbg\`, `python -P -E -m unittest tests.test_<name>`. A task runs its own test files; the full suite (`python -P -E tools\ptest.py .` from the repo root) runs only in Task 12.
- Commit messages end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Never push.
- No task before Task 13 starts a game.
- Values from the spec: sync every 60 game s (10 to 300); report at most 1,500 characters, full report 6,000; `within` 120 game s; stopped short after 30 game s without coming closer; arrived = within 5 tiles; a rule is stuck after 30 game s; rules queue at most 2 units a building; at most 5 custom rules, `every` 10 (at least 5) game s, 2 s and 64 MB a run, off after 3 failed runs; units ordered directly are left alone by rules for 30 game s; attack wakes: after 30 s of quiet, then at most every 10 s; soon-wakes gather for up to 10 s and are at least 15 s apart; stamp stale after 5 s wall; report late after 3 game s; the last 20 reports kept.
- Game time is `frame / 15.0` seconds. The handshake waits at most 180 s of wall time for a loading match.
- The runner's request source is `'plan'`: never in the trusted set of `Daemon._dispatch`, never in `AGENT_SOURCES`.

## Review Focus

- The match is paused for minutes while the agent sleeps: no false `OUT OF SYNC`, nothing sent, and a person's message still wakes it. Task 2 `test_pause_is_not_out_of_sync`, Task 6 `test_message_wakes_while_paused`.
- The person switches to LMH, or takes over (You play), in the middle: the runner sends nothing, says why once, and goes on when the switch comes back. Task 6 `test_switch_refusal_holds_and_recovers`.
- Two rules and the list all want the last food: only the first in line spends, the rest say what they wait for, and nobody waits forever for the population limit. Task 3 `test_claims_in_line_order`, `test_population_wait_claims_nothing`.
- A match is restarted while a `plan` call sleeps: the call returns at once and says the rules and orders are gone. Task 6 `test_new_match_ends_the_sleep`.
- A unit id is reused or gone between the read and the send: that order fails with its reason and the runner goes on. Task 3 `test_gone_ids_fail_the_order_only`.

## Files

| File | Job |
|---|---|
| `plansync.py` | the desk: sync times, published reports, the runner's stamp, the out-of-sync test |
| `plan.py` | the book: rules set, order list and its states, claims, what to send now |
| `planreport.py` | report and full-report text within their limits |
| `planview.py` | one read of the match into a `View`; `Ask`, the questions a rule may put to the game |
| `planrules.py`, `planrules_build.py`, `planrules_army.py` | the pack |
| `plancustom.py` | the agent's own rules in the sandbox |
| `planops.py` | the Daemon mixin: op `plan`, the runner, the wakes |

---

### Task 1: The player runs on the model the person picked

**Files:**
- Modify: `agent/templates/kickstart.txt`, `agent/templates/resume.txt`, `agent/CLAUDE.md` ("Handing a match over", step 2), `src/RoNRVDebugger/Agent/SessionFiles.cs` and the `RenderValues` type (new placeholder `{{MODEL}}`), its caller in `Agent/`
- Modify: `devtools/rondbg/agentuse.py`, and where its summary reaches the window (grep `agent_use.summary`)
- Test: `tests/RoNRVDebugger.Tests` (the SessionFiles tests), `devtools/rondbg/tests/test_agentuse.py`

**Interfaces:**
- Produces: `RenderValues.Model` (the picked model's alias as `--model` gets it, `"default"` already resolved as `ClaudeLaunch` does); `AgentUse.model_mismatch() -> tuple[str, str] | None`: (the player's model name, the main session's model name) when the newest `ron-player`'s last reply ran on another family than the main session's, told once per player transcript.

- [ ] **Step 1: Failing tests.** C#: the rendered kickstart and resume text contain `with model haiku` for model `haiku`, and no `{{`. Python: `test_mismatch_told_once` (main `claude-haiku-5-5`, player `claude-sonnet-5-6` → `('Sonnet 5.6', 'Haiku 5.5')`, then `None`); `test_same_family_is_fine`; `test_other_helpers_do_not_count` (a `ron-eyes` on another model → `None`).
- [ ] **Step 2: Run them, expect FAIL.**
- [ ] **Step 3: Implement.** Both prompts gain: `Start ron-player with model {{MODEL}}, always naming it.` CLAUDE.md step 2 says: start it with the model named in the first prompt, "this is the person's choice for this program and outranks any rule about picking models for agents".
- [ ] **Step 4: The feed line**, when `model_mismatch()` gives a pair: `The player runs on Sonnet 5.6, not the Haiku 5.5 picked here`.
- [ ] **Step 5: Run both test files, expect PASS. Commit** `fix(agent): the player runs on the model picked in the window`.

### Task 2: The sync desk

**Files:** Create `devtools/rondbg/plansync.py`; Test `tests/test_plansync.py`. Spec section 4, "Sync times".

**Interfaces:**
- Produces: `class Desk(clock=time.time)`, thread-safe (one `Condition`):
  - `set_every(seconds: float, t: float)`: ValueError outside 10..300; the next due time is the next multiple of `every` after `t`
  - `due(t: float) -> bool`; `next_due: float`; `number: int` (last published)
  - `publish(text: str, t: float, early: bool) -> int`: numbers from 1; an on-time publish moves `next_due` to the next multiple after `t`; an early one leaves it
  - `stamp(t: float, paused: bool, trouble: str | None = None)`
  - `collect(wait_s: float, stop: Callable[[], bool]) -> dict`: `{'kind': 'report', 'numbers': [int], 'texts': [str]}` for all not handed over; `{'kind': 'late', 'line': str}`; `{'kind': 'pending'}` after `wait_s`
  - `now(text, t) -> dict` publishes early and collects; `reset(reason: str)` for a new match: the next collect gives `{'kind': 'reset', 'line': reason}` once
  - `KEEP = 20`, `STALE_S = 5.0`, `LATE_S = 3.0`

- [ ] **Step 1: Failing tests** with a fake clock: `test_times_are_multiples` (every 60 set at t=7 → due 60, publish at 61 → next 120); `test_early_keeps_the_times`; `test_two_missed_come_together` (numbers `[1, 2]`, then nothing twice); `test_late_report` (stamp fresh at t=64, due 60, none published → line `OUT OF SYNC: report 1 was due at 1:00; none yet`); `test_stale_stamp` (last stamp 6 s old → `OUT OF SYNC: report 2 was due at 2:00; the last is 1, from 1:00 (the runner stopped)`; with `trouble='the game does not answer'` that text in the brackets); `test_pause_is_not_out_of_sync` (stamps go on with `paused=True`, t standing still, 10 minutes of clock → `pending`); `test_reset_ends_a_sleeping_collect` (a thread in `collect(30)` returns within 1 s); `test_bounds`.
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement. Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat(engine): the sync desk for reports to the agent`.

### Task 3: The book: order list, claims, what to send

**Files:** Create `devtools/rondbg/plan.py`; Test `tests/test_plan.py`. Spec sections 5 and 6 ("How rules, the list and direct orders share the match").

**Interfaces:**
- Produces:
```python
@dataclass
class View:                      # one read of the match; planview.py fills it
    t: float; frame: int; paused: bool; me: int
    age: str; age_index: int
    treasury: dict; per_min: dict          # food timber wealth knowledge metal oil
    pop: int; pop_cap: int; techs: dict    # line name -> level
    units: list       # {id, type, type_index, x, y, military, hurt, idle, orders}
    buildings: list   # {id, type, type_index, x, y, city, built, queued, hp}
    cities: list      # {index, name, tx, ty, radius}
    goods: list; caravan_max: int | None
    enemies: list     # what the player may see: {who, id, type, x, y, military}
    events: list      # new since the last view, as dicts by events.FIELDS plus 'name'

@dataclass
class Want:                      # one order a rule or the list would send
    args: dict                   # op_order's arguments, or op_army's with army=True
    cost: dict                   # resource -> amount, {} when free
    text: str                    # 'Farm in Washington'

@dataclass
class Said:                      # what a rule answers each tick
    wants: list = field(default_factory=list)
    word: str = ''               # its state for the report, '' when nothing to say
    stuck: str = ''              # why it cannot act
    saves: bool = False
```
  - `class Ask` (protocol, faked in tests): `queueable(building_id) -> list[dict]` ({name, type, kind, ok, why, cost}), `menu() -> list[dict]` (what Citizens can build: {name, type, ok, why, cost}), `site(name, city_index, outside=False, skip=()) -> tuple | None`, `price(name) -> dict`
  - `class Book(rules: dict[str, Callable])`:
    - `change(rules=None, orders=None, drop=None, undo=False, first=None, hold=None, by_person=False) -> list[str]` (one line a refusal; good entries still go in)
    - `tick(view, ask) -> list[Send]`; `Send(owner: str | int, want: Want, undo: bool = False)`
    - `answered(send, reply: dict, view)` with the dispatch reply `{ok, data|error}`
    - `direct(ids: list[int], t: float, number: int | None = None)`: units taken by a direct order or a later one
    - `resync(view) -> list[str]` (what changed)
    - `orders: list[Order]`, `rules_on: dict`, `claims: list[tuple[str, dict]]`, `held: bool`, `held_by_person: bool`
  - `Order.state` in `'waiting' 'under way' 'done' 'failed' 'dropped'`, `Order.why: str`, `Order.number: int`, `Order.text`
  - `RETRY = {'pay', 'can_queue', 'package_full', 'unfinished', 'pop_cap'}`: refusals that wait. `classify(error: str) -> str` maps the texts of `orderwords.py` to these, `'blocked'`, `'nothing'` or `'final'`.

- [ ] **Step 1: Failing tests**, each on small hand-made views and a fake Ask:
  - states: `test_waits_for_resources_then_sends`; `test_after_waits_for_done` (`after: "last"` too; a failed predecessor fails it: `order 1 failed`); `test_within_counts_waiting_only` (120 s waiting → failed `not started in 120 s: short 6 timber`; time under `after` or on hold not counted; under way never expires); `test_blocked_tries_three_sites` (then `site blocked (3 spots tried)`); `test_nothing_twice_fails` (`the game did nothing, reason not known`)
  - done: one test a row of the spec's "Done means" table; `test_builders_dead_fails`; `test_stopped_short` (30 s without coming closer → `stopped short at (x, y)`)
  - sharing: `test_claims_in_line_order`; `test_population_wait_claims_nothing`; `test_saving_rule_claims_others_do_not`; `test_budget_binds_rules_not_list`; `test_expired_order_frees_claim`
  - taking units: `test_direct_order_replaces` (`replaced by a direct order`, never sent again); `test_partly_taken_goes_on`; `test_rule_leaves_direct_units_30s`
  - change: `test_bad_entry_good_ones_stay`; `test_same_rule_replaces_settings`; `test_drop_keeps_game`, `test_drop_undo_unqueues_and_halts`; `test_first_moves_to_front`; `test_agent_cannot_undo_persons_hold`
  - `test_gone_ids_fail_the_order_only`; `test_resync_marks_done_and_lost`; `test_rule_error_switches_it_off_only`
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement** (split a second file `planstates.py` for the done tests if `plan.py` passes about 500 lines). **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat(engine): the plan book: order list, claims and sharing`.

### Task 4: The report

**Files:** Create `devtools/rondbg/planreport.py`; Test `tests/test_planreport.py`. Spec section 4, "The report" and "Resynchronizing".

**Interfaces:**
- Consumes: `View`, `Book` (Task 3).
- Produces: `class Reporter`: `note(view, book)` each tick (gathers built, trained, researched, lost, order and rule changes); `text(number: int, view, book, why: str = '') -> str` (clears what it told); `full(number, view, book, changed: list[str]) -> str`; `LIMIT = 1500`, `FULL_LIMIT = 6000`.

- [ ] **Step 1: Failing tests:** `test_the_spec_example` (builds the spec's example state and expects its seven lines word for word); `test_reports_join` (an event at each tick across three reports is told exactly once); `test_quiet_report_is_short` (nothing happened: the first two lines and `nothing new`); `test_limit_counts_what_it_cuts` (80 losses → at most 1,500 characters, ends with a count of what was left out, and the first two lines and every failed order are kept); `test_idle_lists` (Citizens, military outside a group's task, production buildings with an empty queue, ids shown); `test_full_has_everything` (rules with settings, open orders, cities, buildings and units by type with ids, the changes).
- [ ] **Steps 2-4: FAIL, implement, PASS. Step 5: Commit** `feat(engine): the agent's report`.

### Task 5: Reading the match

**Files:** Create `devtools/rondbg/planview.py`; Modify `devtools/rondbg/eventops.py` (a tap); Test `tests/test_planview.py`, `tests/test_events.py`.

**Interfaces:**
- Consumes: `View`, `Ask` (Task 3); the Daemon's `_units_of`, `_own_buildings`, `_site_world`, `_idle_flags`, `_play_check_goods`, `_caravan_max`, `players(g, calls=False)`, `op_can`, `op_cities`' menu reading, `op_sites`, `_prices`, `sight.check_all`.
- Produces: `class ViewReader(daemon)`: `read() -> View`; `class GameAsk(daemon)` with a cache of 5 s (dropped for a building after an order to it); `EventOps._event_taps: list[Callable[[list], None]]`, called with each drained raw batch in `_events_take` and `_you_events`.

- [ ] **Step 1: Failing tests** on `tests/_game_fixtures.py`: `test_view_fields`; `test_filtered_enemies_only_seen` (Matrix Vision off: an unseen enemy is absent); `test_events_reach_tap_and_agent` (both get the same events, once each); `test_ask_caches_five_seconds`; `test_site_outside_circle` (outside=True gives a spot past the radius, as `playcheck.outside_spot` measures it); `test_read_failure_raises_one_error` (`ViewError` with a short reason).
- [ ] **Step 2: FAIL. Step 3: Implement**; hp comes from the `hurt` fields `units.py` already reads, or its member (name it from `rise.pdb`). Slow reads (sites, goods, cities) refresh at most every 5 s, own units and buildings each time. **Step 4: PASS. Step 5: Commit** `feat(engine): one read of the match for the plan`.

### Task 5b: The engine finds the building

**Files:** Modify `devtools/rondbg/plan.py`, `planstates.py`, `planwords.py`; Test `tests/test_plan.py`. Spec section 5, "Which building".

**Interfaces:**
- Consumes: `View.buildings`, `Ask.queueable`, `Ask.resolve(name, verb)`, `Ask.price(name, verb)`.
- Produces: `train` and `research` entries without `ids`; `Order.chosen: bool` (the engine picked the building).

- [ ] **Step 1: Failing tests:** `test_research_finds_its_building`; `test_shortest_queue_wins` (also over a full one, and lowest id on a tie); `test_unfinished_building_is_not_taken`; `test_waits_for_a_building_that_offers_it` (none offers it: waits with `no building offers it yet`, starts when one is finished; claims nothing while it waits); `test_lost_building_moves_the_order_on` (chosen building lost while under way: waiting again, the next one takes it, for a `train` only the units still missing); `test_named_building_lost_fails`; `test_one_building_queues_the_whole_count` (cost = price x count); `test_two_orders_spread_over_two_buildings` (in one tick); `test_already_researched_fails_at_once`; `test_drop_with_undo_uses_the_chosen_building`; `test_an_upgrade_name_is_found` (a `research` of an entry of kind `upgrade`).
- [ ] **Step 2: FAIL. Step 3: Implement.** Ask each building at most once a tick (the ask caches for 5 s). **Step 4: PASS. Step 5: Commit** `feat(engine): the plan finds the building for training and research`.

### Task 5c: Wonders, and Citizens for a site

**Files:** Modify `planview.py`, `plan.py`, `planstates.py`, `planwords.py`, `planreport.py`, `orders.py` with its tables and words, `mcp_tools.py` (`build` with `target`), `docs/research/orders.md`; Test `tests/test_orders.py`, `test_planview.py`, `test_plan.py`, `test_planreport.py`. Spec section 5, "A wonder race" and "Adding Citizens to a site, and cancelling it".

**Interfaces:**
- Produces: `View.wonders: list` of `{who, name, type_index, id, percent}` for every player's started wonder, and `View.built_wonders` `{type_index: who}`; `order build` with `target` and no `type`, `x`, `y`; `planrace.py`: `class Race`: `note(view)`, `line(view) -> str`, `overtaken() -> list[str]` (the wake's text, told once), pure.

- [ ] **Step 1: Failing tests, orders:** `test_build_at_a_site_sends_order_6` (swarm around, `q` 2, `ord` 6); `test_repair_on_an_unfinished_site_does_the_same`; `test_repair_on_a_finished_building_stays_13`; `test_build_target_finished_is_refused` (says to use `repair`).
- [ ] **Step 2: Failing tests, plan:** `test_count_more_citizens` (idle first, then nearest; none taken that already build there); `test_joined_site_done_when_finished`; `test_builders_of_both_orders_count` (the first builders die, the joined ones go on: neither order fails); `test_undo_cancels_an_unfinished_site` (sends `disband` for the site) and `test_undo_leaves_a_finished_building`; `test_lost_race_names_the_winner` (`the Greeks finished Pyramids first; its price came back`, not sent again); `test_waiting_wonder_completed_by_another_fails`; `test_destroyed_wonder_is_a_lost_building`.
- [ ] **Step 3: Failing tests, view and report:** `test_wonders_of_all_players_with_the_honest_view` (an unseen site gives owner, name and percent, never its place); `test_unstarted_foundation_of_another_is_absent`; `test_race_line` (the spec's line word for word from two readings); `test_no_line_without_a_rival`; `test_more_citizens_estimate` (1 + 1/2 + 1/3 ...); `test_overtaken_once`; `test_paused_gives_no_pace`.
- [ ] **Step 4: FAIL, implement, PASS. Step 5: Commit** `feat(engine): wonder races, more Citizens for a site, cancelling one`.

### Task 5d: Who does what: reading and showing it

**Files:** Create `devtools/rondbg/roster.py` (pure: jobs, groups, lines); Modify `units.py` / `orderworld.py` (the order read), `planview.py`, `unitops.py` (op `roster`), `codeapi.py`, `mcp_tools.py`, `rondbg.py` (CLI), `planreport.py`; Test `tests/test_roster.py`, `test_units.py`, `test_planview.py`, `test_planreport.py`, `test_codeapi.py`. Spec section 5, "Who does what".

**Interfaces:**
- Produces: View units carry `job` (`idle gather build repair move attack guard inside other`), `at` (a building's id or None), `target` (who, id), `goal` (tile), `since` (game seconds), `born` (a number of its own for each unit the engine has seen, so a reused id differs), and `gathers`; `roster.groups(view)`, `roster.lines(view, ids=True, city=None, job=None, id=None) -> list[str]`; op `roster(city, job, id)`, `units.roster(...)` in the API.

- [ ] **Step 1: Failing tests:** `test_job_of_each_order` (every OrderIndex value maps); `test_gatherer_has_building_city_and_resource`; `test_walking_to_a_farm_counts_there` (walking to it is still its job); `test_inside_a_building`; `test_the_spec_example` (the five lines word for word); `test_counts_without_ids_in_the_report`; `test_nearest_free_work` (room from gather_max, own city's circle first; none: said so); `test_one_line_each_for_a_city`; `test_reused_id_is_a_new_unit`; `test_unreadable_order_raises_view_error`; `test_army_by_place_and_task`.
- [ ] **Steps 2-4: FAIL, implement, PASS. Step 5: Commit** `feat(engine): the roster: what every unit does, and where`.

### Task 5e: Orders by description

**Files:** Create `devtools/rondbg/planpickunits.py` (pure: who is taken); Modify `plan.py`, `planstates.py`, `planwords.py`, `orderops.py` (`take` in `op_order`, `op_army`), `codeapi.py`, `mcp_tools.py`; Test `tests/test_planpickunits.py`, `test_plan.py`, `test_order_op.py`. Spec section 5, "Orders by description".

**Interfaces:**
- Consumes: Task 5d's unit fields.
- Produces: `pick(view, near, count, take, held, short) -> (ids, words)`; one chooser for `build` without `ids`, `count` at a site, `take`, and later the rules.

- [ ] **Step 1: Failing tests:** `test_nearest_idle_first`, `test_then_any_other_idle`, `test_then_the_most_plentiful_resource` (skipping one an order is short of), `test_then_other_gatherers`, `test_builders_stay_unless_named`, `test_held_and_commanded_units_stay`, `test_job_and_city_narrow_it`, `test_fewer_than_asked`, `test_none_waits`, `test_says_what_it_leaves` (the spec's words), `test_army_take_by_type_and_place`, `test_reused_id_does_not_inherit_an_order`, `test_direct_order_with_take`, `test_ids_and_take_together_are_refused`.
- [ ] **Steps 2-4: FAIL, implement, PASS. Step 5: Commit** `feat(engine): orders by description: the engine picks the units`.

### Task 6: The runner, the handshake and the wakes

**Files:** Create `devtools/rondbg/planops.py` (the daemon's side: op `plan`, the runner thread), `devtools/rondbg/planwakes.py` (pure); Modify `daemon.py` (mixin, source `plan`, no messages on a pending reply), `orderops.py` / `takeops.py` (sent ids to the book, `_plan_holds`), `sweepops.py` (refused during a sweep), `planrace.py`, `recordertimeline.py` or its caller; Test `tests/test_planops.py`, `test_planwakes.py`, `test_planrace` cases. Spec sections 4, 8, 9.

**Interfaces:**
- Consumes: Tasks 2 to 5e.
- Produces: `op_plan(rules=None, orders=None, drop=None, undo=False, first=None, hold=None, handshake=None, sync=None, now=False, resync=False, cont=False, slice_s=None)` -> `{'lines': [...]}` or `{'pending': True}`; `PlanOps._plan` (the match's state: book, desk, reporter); `class Wakes` in `planwakes.py`: `add(kind, text, t)`, `ready(t) -> str | None`; the runner thread `plan-run`; `planops.plan_rules()` returning the pack's dict (empty until Tasks 7 and 8).

- [ ] **Step 1: Failing tests:** the wakes on a fake clock (attack after 30 s quiet at once, then 10 s apart; soon-wakes gathered 10 s and 15 s apart; an empty list wakes once); `test_message_wakes_while_paused`; `test_lost_health_is_an_attack` (no event; not for a building under construction); `test_rival_starts_your_wonder_wakes` (by name, once); `test_overtaken_wakes_with_margin` (also against your own stalled site; no flip-flop); `test_switch_refusal_holds_and_recovers`; `test_you_play_refuses`; `test_runner_source_is_not_trusted`; `test_new_match_ends_the_sleep` (the line `HANDSHAKE ENDED: a new match started; the rules and orders are gone`); `test_nothing_before_the_handshake` (rules, orders and `now` are refused with the `NO HANDSHAKE` line and change nothing); `test_handshake_answer` (the spec's three lines, then the full report); `test_handshake_waits_for_the_match` (loading: pending slices, then the answer); `test_handshake_says_why_not` (no match, You play, LMH, the person's Hold, a sweep); `test_second_handshake_keeps_rules_and_orders` (only `every` changes); `test_engine_restart_asks_for_a_handshake`; `test_pending_reply_keeps_messages`; `test_report_in_timeline`; `test_direct_order_reaches_book`; `test_direct_take_leaves_the_plans_units`; `test_runner_survives_view_error`; `test_every_send_is_answered` (a failed or refused dispatch too).
- [ ] **Step 2: FAIL. Step 3: Implement.** The runner ticks every 1.0 s of wall time: stamp, read, note, tick, dispatch each `Send`, publish when due or woken. Online it doubles its interval (up to 4 s) while a read's jobs take over `ONLINE_JOB_MS`. **Step 4: PASS**, plus `tests.test_daemon tests.test_modes tests.test_order_op tests.test_sweep`. **Step 5: Commit** `feat(engine): plan: the runner, the handshake and the wakes`.

### Task 6b: The tool the agent sees

**Files:** Modify `mcp_tools.py` (tool `plan`; `CODE_VISIBLE`), `mcp_server.py` (slices), `codeapi.py` (`plan` in `order`), `rules.py` (mode table, `FILTER_BUILT`), `rondbg.py` (CLI `plan --json`), the agent's tool list; Test `test_mcp.py`, `test_codeapi.py`, `test_modes.py`. Spec sections 4 and 9.

**Interfaces:**
- Consumes: Task 6's `op_plan`.
- Produces: the tool schema: `rules` array of objects, `orders` array of objects, `drop` and `first` arrays, `undo` `now` `resync` `hold` booleans, `handshake` and `sync` objects. The description names each rule of `plan_rules()` with its settings in one line each and the order fields, at most 3,500 characters: it is all an agent reads before playing.

- [ ] **Step 1: Failing tests:** `test_slices_until_report`; `test_engine_silent_gives_out_of_sync` (no answer in 10 s -> the `OUT OF SYNC` line, `isError` false); `test_ends_after_300_wall_seconds`; `test_plan_in_both_toolsets`; `test_plan_description_within_3500`; `test_plan_in_code_mode`; `test_plan_cli_json`.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS**, plus `tests.test_modes`. **Step 5: Commit** `feat(engine): plan: rules, orders and reports for the agent`.

### Task 7: The pack, economy

**Files:** Create `devtools/rondbg/planrules.py`; Test `tests/test_planrules.py`. Spec section 6, "The pack": `citizens work scholars caravans merchants trade budget`.

**Interfaces:**
- Consumes: `View`, `Ask`, `Want`, `Said`.
- Produces: each rule `def <name>(view, ask, cfg: dict, memo: dict) -> Said`; `RULES: dict[str, Rule]` where `Rule(fn, settings: dict[str, default], required: tuple, saves: bool)`; `check(name, settings) -> dict` (defaults filled, ValueError naming the unknown setting and the allowed ones). `UNKNOWN_BUILD`: a type the game ignored once is in `memo['dead']` for the match.

- [ ] **Step 1: Failing tests**, for each rule: acts when it should; silent when there is nothing to do; its stuck reason; its default. And: `citizens` spreads over City Centers, never queues past 2, stops at the population limit without wanting; `work` fills free places by share, then builds the next gatherer (5 farms, 2 camps a city), never touches a working Citizen, drops Farm for the match when the game ignores it; `caravans` never passes `caravan_max`; `trade` refuses to start without its settings.
- [ ] **Steps 2-4. Step 5: Commit** `feat(engine): plan rules for the economy`.

### Task 8: The pack, building, research, army and scout

**Files:** Create `devtools/rondbg/planrules_build.py` (`buildings towers repair research upgrades pop-cap`), `devtools/rondbg/planrules_army.py` (`army scout`); Test `tests/test_planrules_build.py`, `tests/test_planrules_army.py`.

**Interfaces:** Consumes Task 7's `Rule`; Produces `planrules.all_rules()` joining the three files, used by `planops.plan_rules()`.

- [ ] **Step 1: Failing tests** as in Task 7, and: `buildings` puts unit-production buildings outside the circle, skips a Granary, Lumber Mill or Smelter with nothing to serve, one at a time a city; `research` takes science, commerce, civic, military in turn, goes for an age as soon as it is offered, and saves; `upgrades` never picks a government and wakes instead; `pop-cap` acts within the margin only; `army` keeps the mix's proportions, sets the rally and joins new units to the group; `scout` trains one only when none is alive.
- [ ] **Steps 2-4. Step 5: Commit** `feat(engine): plan rules for building, research and the army`.

### Task 9: Rules the agent writes

**Files:** Create `devtools/rondbg/plancustom.py`; Modify `sandbox.py` (`pending` per owner; `run(..., owner='code')`), `codeops.py`; Test `tests/test_plancustom.py`, `tests/test_sandbox.py`. Spec section 7.

**Interfaces:**
- Produces: `class CustomRule(name, code, every, why, bridge)` with `dry_run(view) -> list[str]` and `__call__(view, ask, cfg, memo) -> Said`; `READ_ONLY: frozenset[str]` of API paths a rule may call (state, units, cities, sites, tile, seen, board, options, info, can); `sandbox.pending(owner='code')`.

- [ ] **Step 1: Failing tests:** `test_returns_orders_not_sends`; `test_send_call_refused` (`order.order` → the run fails with the refusal); `test_loop_stops_at_2s`; `test_three_failures_switch_off_and_wake`; `test_dry_run_shows_orders`; `test_bad_code_not_kept` (line and column); `test_sixth_refused`; `test_why_required`; `test_memo_kept`; `test_routine_by_name`; `test_run_code_not_blocked_by_rule`; `test_view_has_no_unseen_enemy`.
- [ ] **Steps 2-4** (also `tests.test_codeops`). **Step 5: Commit** `feat(engine): plan rules written by the agent`.

### Task 10: The camera and the play check

**Files:** Create `devtools/rondbg/plancamera.py`; Modify `cameraops.py`, `planops.py`, `playcheckops.py`; Test `tests/test_plancamera.py`, `tests/test_playcheck.py`. Spec sections 8 (play check) and 9 ("The camera").

**Interfaces:** Produces `pick(view, last: dict) -> tuple | None` (a fight, then the moving army, then the newest building or unit; never the scout line), `Daemon._camera_touched(by: str)`.

- [ ] **Step 1: Failing tests:** `test_fight_beats_army_beats_building`; `test_never_a_scout`; `test_quiet_20s_after_agent_or_person`; `test_not_online`; `test_rule_orders_do_not_follow`; `test_check_skips_what_a_rule_handles` (rule `caravans` on: no C5; `merchants`: no C3; `work`: no C4).
- [ ] **Steps 2-4. Step 5: Commit** `feat(engine): the camera shows the action while the agent sleeps`.

### Task 11: What the person sees

**Files:** Modify the status the viewer gets (grep `viewer-status`), `ui/js/viewer-app/` (new `standing-orders.js`), `ui/js/viewer-core/action-feed.js`, the matching stylesheet; Test the UI check the repo has (`tests/ui`). Spec section 10. Use the `frontend-design` skill.

**Interfaces:** Consumes `status.plan = {rules: int, orders: int, held: bool, by_person: bool}`; Produces the route or op the button calls, `plan_hold(hold: bool)` from the viewer source only.

- [ ] **Step 1: Failing tests:** engine: `test_person_hold_beats_agent`, `test_feed_merges_repeats` (`rule citizens: 4 Citizens`); UI: the line hides with no plan, reads `Standing orders: 8 rules, 3 orders`, the button turns to `Go on` when held.
- [ ] **Steps 2-4. Step 5: Commit** `feat(ui): standing orders line with Hold`.

### Task 12: Guides, documents, version

**Files:** as spec section 12 lists for this repo; `src/RoNRVDebugger/RoNRVDebugger.csproj` `<Version>` 1.3.0; `README.md` where it lists features.

- [ ] **Step 1: Rewrite `agent/.claude/agents/ron-player.md`** around `plan`, shorter than now (12,375 characters; aim under 8,000): the handshake first, one example set of rules, the turn, what to do for each wake, `OUT OF SYNC` and `resync`, direct orders in a fight, custom rules last, the switches, Talk, handover. Drop the unused `mcp__rvdbg__*` names only if the classic toolset no longer needs them.
- [ ] **Step 2: The other guides and docs.** `docs/code-mode.md`: six tools.
- [ ] **Step 3: Full checks:** `python -P -E tools\ptest.py .`; the C# tests; the UI check; `make_* --check`.
- [ ] **Step 4: Commit** `docs: guides around plan; 1.3.0`.

### Task 13: Review, build and hand-over (main session)

The person runs the live matches and the token comparison themselves.

- [ ] **Step 1:** whole-branch review on Opus, fixes, the build, workspace skill, notes and memory, merges.
- [ ] **Step 2:** hand over the build with one short checklist: what was only read from the game's code or tested with fakes, what to do in a match to see it, and what should happen; the Merchant by gather point decides whether `merchants` stays.
