# Code Mode: the agent drives the engine with TypeScript programs

Status: design, approved approach A. Builds in 1.1.0.

## 1. Why

The agent (our Claude Code sessions through the rondbg skill, and the person's agent in the app, with its
`ron-player` subagent) drives the game through 66 MCP tools. Two costs follow:

- **The tool list.** Every turn re-sends the definitions of all 66 tools (`devtools/rondbg/mcp_tools.py`,
  about 58 KB of source; the JSON schemas are a large part of it). That is paid on every turn of every agent,
  whatever the turn does.
- **One call per step.** A burst of reads or inputs (`state`, `units`, `panel`, then three clicks and a
  `wait`) is five or six round trips, each with its own reply in the context, while the game keeps running.

Code Mode, as Star Leagues' AGDevKit has it, replaces most tools with one: `run_code`, which runs a
TypeScript program against a small API and returns only what the program returns. The goal is fewer tokens
per turn and per task, with the same features.

## 2. Goals, non-goals, anti-goals

Goals:
- The agent sees six tools instead of one for each command (section 4).
- Everything the single tools do stays possible through the API, with the same rules and refusals.
- A program can do a whole piece of work in one call: read, decide, act, wait, measure, return a few numbers.
- Results are compact (TOON) and capped, with a hint on how to return less.
- Useful programs are kept as routines and run again by name.
- Seed sweeps: one setup run on many map seeds, one row per run, run by the engine in the background.
- The person's viewer messages, play checks and game notices still reach the agent, as today.

Non-goals (this version):
- A sweep dialog in the window (the API and a results file only).
- Bug report pages (issue #52) and pair mode (issue #53).
- Changing what any op does inside the engine, apart from the fixes in section 9.

Anti-goals (a failure even if it works):
- A program that can reach files, the network, processes or the engine's internals other than through the API.
- A way around the switches: Wire / Hybrid / LMH, Matrix Vision, the multiplayer refusals, `allow_sim` /
  `allow_write`. The API must refuse exactly what the tools refuse today.
- Viewer messages lost or delayed because they arrived during a program.
- The agent spending more tokens than before on a typical match (what it holds of the API, the index, must cost
  less than the tool list it replaces).

## 3. Approaches considered

- **A. Code Mode only (chosen by the user).** A handful of tools (section 4); every other tool becomes an API function. Saves
  the whole per-turn tool list and most round trips. Cost: every agent guide is rewritten around the API, and
  the agent holds the API's index.
- **B. A core of about 12 tools plus `run_code`.** Saves about two-thirds of the definitions; two ways to do
  the same thing, and agents keep the single-call habit.
- **C. `run_code` added beside all 66 tools.** Fewer round trips, no saving on the tool list. Misses the goal.

Sandbox engine (our call, within A):
- **V8 inside the engine's Python, through `mini-racer`** (chosen): one pinned wheel, 15.5 MB for
  win_amd64, `py3-none` so it works on the app's embedded Python 3.14; a V8 context has no file system,
  network or process access unless the host gives it functions; it can call async Python functions.
- Node plus `isolated-vm`, as AGDevKit does: about 80 MB more in the payload and a second runtime to keep
  working. Rejected.
- Python programs instead of TypeScript: Python cannot be sandboxed safely in-process. Rejected.

## 4. What the agent sees: six tools

| Tool | Input | What it does |
|---|---|---|
| `api_reference` | `name`, `guide`, `find`, all optional | None: the API's index, one short line per function, then the play guides' sections. `name`: one function in full. `guide`, `find`: the play guides by section or by word (section 5, "What the agent reads"). |
| `run_code` | `code` (the body of an async function), `timeout_ms` (default 60000, at most 600000) | Runs the program; returns its value and log lines as TOON (section 7), then the person's messages and notices. |
| `plan` | rules, orders and the handshake (`docs/standing-orders.md`) | The turn of a match: applies the changes, sleeps until the next report and gives it. Also `order.plan` in a program, where the sleep counts against `timeout_ms`, and an answer the program neither returns nor logs is added to `run_code`'s reply. |
| `look` | `zoom`, `width`, `quality` as today | A fresh picture. Pictures stay a tool: a program's result is text. |
| `reply` | `text`, `to`, `check` as today | Answers the person in the viewer. Kept as a tool so the habit "answer first, then act" stays one plain call. |
| `status` | none | As today. Works with no game running. |

`screenshot` (a kept picture in the run folder) becomes an API function: it saves the file and returns its
path, with no image in the reply (the tool's extra `frame` request for the picture goes). The `frame` tool is
dropped (`look` covers it).

**Where mini-racer comes from (my call).** The payload pins the wheel by SHA-256 beside the frida wheel
(`tools/payload.py`) and installs it into the embedded Python. The standalone engine on a developer's Python
needs `pip install mini-racer`; without it, `run_code` and `api_reference` say so in one line and the MCP
server offers the classic tools instead.

A stand-alone player's server lists the same six tools with shorter texts (`RVDBG_TOOLS=player`;
`docs/developers.md`, "Code Mode and the classic tools").

The old tool list stays available for one version behind the setting `RVDBG_TOOLS=classic` (environment;
the app's settings get the same switch), for anything found that only works the old way. It is removed in
the version after.

## 5. The API

### Built from the tool table

Every tool in `mcp_tools.TOOLS` other than those above (`plan` is both) becomes one API function, generated from its
entry (name, description, `inputSchema`, `op`, `timeout`), so the API cannot drift from the engine:
- the TypeScript declaration comes from the JSON Schema (string enums as unions, optional properties as
  `?`, the description as a doc comment);
- the call runs the same checks as `mcp_server.call_tool` (its `check_args` and `_clean`, which live in the
  MCP adapter today and move to a module both share) and then the same op through the daemon's request path
  with the agent's source, so every switch and refusal applies unchanged;
- a tool added to the table later appears in the API with no other change.

Namespaces group the functions by area. The grouping (builder settles the exact names; every tool must land
in exactly one):

| Namespace | Tools |
|---|---|
| `game` | start, stop, restart, menu, ctw, quick_match, state, wait, pause, resume, unpause, step, options, playcheck, notices, events, inbox, screenshot |
| `units` | units, roster, board, cities, sites, tile, seen, info |
| `order` | plan, order, army, group, diplomacy, campaign, can |
| `input` | key, keys, click, move, drag, wheel, type, modal, panel, camera |
| `debug` | get, dump, set, call, eval, console, watch, trace, count, results, hooks, unhook, log, incident, members, find_class, sym, mark, frame data |
| `atlas` | atlas |
| `memory` | routines and notes (section 8) |
| `sweep` | seed sweeps (section 8) |
| `rule` | types only: what the code of a plan rule gets and returns (`docs/standing-orders.md`, section 7) |

### What a call returns

- Each function resolves to the op's `data` object (for example `units()` gives `{units, me, ...}`), with the
  text lines the tool prints today in `data.lines`, as the daemon returns them, so a program can use either.
- A refused or failed op rejects with an `ApiError` whose message is the line the tool prints today
  (`error: tile (185, 240) is off the map`). An uncaught one ends the program; its message is the result's
  error.
- Messages, play checks and notices that a reply carries (`messages` in the daemon's reply) are collected
  by the runner for the whole program, de-duplicated, and printed after the result, as they are after a tool
  reply today. A program can also read them with `game.inbox()`.

### What the agent reads

Every turn re-reads what the agent's context holds, so `api_reference` gives the API and the play guides in pieces:

- **The index** (`codeapi.index()`): every function in one line, `units.roster({city?, job?, id?, max?}): what it
  gives`, a block per namespace, then `memory.*`, `sweep.*` and `rule` in a line each and the rules a program must
  know. Paths and arguments come from the tool table; the few words after them from `codeapi.SHORT` (a tool without
  an entry gets the start of its description). `api_reference` without arguments gives it, and so does a player's
  `plan` handshake with `intro` (`docs/standing-orders.md`, section 4).
- **`name`** (`codeapi.declaration(name)`): the TypeScript of one function with its whole description and what each
  argument means (`"units.roster"`, or just `"roster"`); of a namespace, one line of help per function (`"units"`,
  `"memory"`, `"sweep"`, `"rule"`); or of the whole API with every sandbox rule (`"all"`). `"plan"` is the text of the
  tool `plan` with every rule, its settings and the rarer verbs (`plantool.description()`), which a player's listing
  leaves out; its declaration is `"order.plan"`. A wrong name is answered
  with the nearest functions and the namespaces.
- **`guide`** (`guides.section`): one section of the agent's knowledge files `ronplay.md`, `strategy.md`,
  `ronkeys.md`, `revived.md` and `rules/play.md`, at most 4,000 characters: the first whose heading starts with the
  words, in that order of files, else the first that contains them. `"strategy.md > defend"` names the file too, and
  the answer says so when another file has a section of the same name; `"strategy.md"` alone gives the lines above
  the file's first section. A wrong name is answered with the list of sections.
- **`find`** (`guides.find`): the lines of those files that match words or a regular expression, each with its file
  and section, at most 2,000 characters and then how many more there are.

`guides.folder()` finds the files: the folder in `RVDBG_GUIDES`, else the working folder when it holds
`ronplay.md`, else the repo's `agent\`. The MCP server runs in the agent's folder and the engine does not, so the
server sends the folder with every `api_reference` and `plan` request, as the argument `guides`; it is in no tool's
schema, so the agent cannot set it. The one write is `guides.add_lesson`, a line at the end of the person's lessons
in `ronplay.md` (`plan`'s `lesson`).

### Rules the reference states

- One program per piece of work; return small values: flat arrays of objects with the same keys.
- API calls run one at a time, in the order the program makes them (the bridge queues them); `Promise.all`
  works but gains nothing.
- `look` is outside the API: decide from state, look only when a picture is needed.
- The game keeps running during a program unless it pauses it.

## 6. The sandbox

- **Where it runs: in the engine (the daemon), as op `run_code`.** The MCP server forwards `run_code` to it.
  Reasons: the engine already owns every op, so API calls are in-process dispatches, not TCP round trips; the
  CLI gets `rondbg run <file.ts>` for free; sweeps (section 8) run programs in the engine's background.
- **One fresh V8 context per program**, with a memory limit (default 128 MB) and the wall-clock limit of
  `timeout_ms`. The context gets only the API bridge, `console.log` (captured), `sleep(ms)` and the TOON
  encoder. No `require`, no `fetch`, no timers beyond `sleep`.
- **TypeScript to JavaScript inside V8.** Types are stripped before the program runs. A syntax error is
  reported with line and column and the program does not start. The builder chooses the transpiler (the
  TypeScript compiler's `transpileModule` loaded once into a long-lived context, or a type stripper such as
  Sucrase) by start-up time and payload size; the stripper must accept what `transpileModule` accepts for
  plain program bodies (type annotations, interfaces, `as`, generics, optional chaining).
- **Concurrency.** One program at a time per engine, not counting the runs of plan rules the agent wrote
  (`docs/standing-orders.md`, section 7), which go on beside it and never block it, nor it them; a second `run_code`
  while one runs is refused with a line saying so. Sweeps hold their own slot and refuse `run_code` the way
  AGDevKit's sweeps refuse game calls, except reads that cannot change the game (`game.state`, `game.inbox`,
  `game.notices`, `atlas`) and the `memory.*` and `sweep.*` calls.
- **Ending.** The time limit counts everything, ops included (a program that restarts the game sets
  `timeout_ms` to fit), at most 600000 ms. A program past its limit is stopped and its partial logs returned at
  once; an op it was waiting on finishes inside the engine (no half-sent input), and the next `run_code` is
  refused until it has, with a line naming the op. A call the program still makes after its limit (when that
  op's answer resumes it) is answered `time limit` and never reaches the game.

How the runner sits in the daemon (builder check, my calls):
- `Daemon.handle` is split in two: the core (switches and You gate, the op, the action log, the event hooks)
  and the wrapper that adds the messages (notices, board digest, play check, inbox, reminders, handover).
  API calls inside a program go through the core only; the wrapper runs once, on the `run_code` reply, so
  messages are drained and play-check state moves once per program, not per call.
- The request source and the per-request switch state become per-thread, because `reply`, `look`, `status`
  and the viewer's own requests keep running on other threads while a program runs. Each API call runs on
  the program's thread.
- Blocking ops (`count`, `wait`, `inbox --wait`) block the program's thread as they block a tool call today.

## 7. Results

- Encoded as TOON (the format AGDevKit uses: compact for arrays of similar rows). The builder writes a
  small encoder in Python or loads the reference JavaScript encoder into V8; output must match the TOON spec
  for objects, arrays of objects with the same keys (tabular rows), and primitives.
- Capped at 12,000 characters (about 3,000 tokens), value and logs together, logs at most a quarter. A cut
  result keeps the start of each, and says how large it was and how to return less (pick fields, counts,
  `slice`).
- After the result: one line with the game time that passed during the program, and the person's messages.

## 8. Routines and seed sweeps

**Routines** (`memory.routines`): `save(name, code, description)`, `get(name)`, `list()`, `run(name, args?)`
(the routine sees `args`), `remove(name)`. **Notes** (`memory.notes`): `get(key)`, `set(key, value)`.
Stored as plain files (TOON index, one `.ts` per routine) in the engine's state folder, `codemode\`, in
both modes (my call: both modes have it, and it survives a reset of the agent's workspace). Writes are whole-file, through a
temporary file and a rename. The reference tells the agent to list routines before writing a new program.

**Seed sweeps** (`sweep`): one battle setup (the same fields as the window's New battle, `battle.py`) run on
a list of map seeds, or on N seeds counted from a number or drawn at random.
- `sweep.start({setup, seeds | count, from?, minutes, until_end?, load_only?, collect?})` returns an id at
  once; the engine runs the matches one after another in the background.
  - `minutes`: game minutes per run; `until_end`: stop a run early when the match ends; `load_only`: stop
    each run as soon as the match plays (map questions need no play).
  - `collect`: an optional program, run in the sandbox at the end of each run while the match is still up;
    its return value becomes that run's `data` column (for example the river tile count or the mountain
    vertex count the Atlas asks about).
- Each run's row: seed, the run folder, how it ended (time out, victory, defeat, crash, hang, refused),
  game time reached, score per player, incidents, and `data`.
- `sweep.status(id)`, `sweep.result(id)` (the rows, capped like any result), `sweep.cancel(id)`; one line
  is added to the next reply when a sweep ends, and the viewer's feed shows the sweep under way and its end.
- The table is kept as `sweeps\<id>.json` beside the run folders. Crash and hang runs keep their run folders
  and dumps as today.
- A sweep holds the game for its whole length. While it runs, a program may call only `game.state`,
  `game.inbox`, `game.notices`, `atlas.atlas`, `memory.*` and `sweep.*`: its start or stop is refused with
  the hold line (`sweep.cancel` first). A start or stop from the viewer (the person's Start or End), the CLI
  or an MCP tool cancels the sweep and waits until its run has stopped. A run stops only its own game: when
  another start took the game, the sweep is cancelled and that game is left running.
- Expect dozens of seeds per hour, not hundreds: each start loads the game (20 to 30 s).

## 9. Fixes in the same version

- **An engine Save press writes the save, then the match ends.** In-match Main Menu, Save Game, then
  `modal --press save` in `LoadWin` (an engine press): the match ended and the game closed in order (run
  2026-12-21-002). The save itself was written
  (`Documents\My Games\Rise of Nations\Saves\atlasprobe.SVX`, at the moment of the press): the press
  reaches `LoadWin::on_button_clicked("save")`, which runs Enter, the path a mouse click ends in too; then
  the match ends, for a reason not found in the code. Live result: a mouse Save in an autostart solo match
  started without `-automation` also ended the match: the save file was written (207,384 bytes), then the game
  closed in order (`GameInfo closing`, CrossplayNetLibSys close; detached reason process-terminated, no crash).
  So the engine press was not the cause. The likely cause is that the autostart session quits when its game
  ends (a hypothesis, not proven). So the agent presses Save only when the person asked for a save: `modal
  --press`, a left click or drag that ends on the Save button, Enter and a typed newline in the save window are
  all refused without `save=true` (`windows.SAVE_REFUSED`, `InputOps._save_guard`). The person's own input in
  the viewer is not held. A window the guard cannot read is let through.
- **A second `count` removes the first.** A `count` that was still running lost its hooks when a second
  `count` started and ended (it printed nothing). Cause: `op_count` (`hookops.py`) names its hooks `c<n>` but
  ends with `unhook('all')`. Fix: it removes only its own ids. The `count` result, `hooks` and `unhook`
  (including `unhook all`) stay as they are.
- **The skill's mirror rule.** Probes on the live install load whatever plugins it has (RON Revived there).
  The rondbg skill says to run engine probes in a stock mirror (`devtools/game-mirror/mirror.py make`), and
  how the MCP tools reach a mirror (the daemon keeps the `RON_DIR` it started with: `shutdown`, then start
  it from the CLI with `RON_DIR` set).

## 10. Documents and agents to update

- `.claude/skills/rondbg/SKILL.md` and `running-the-game.md` (the workspace's skill): rewritten around the
  six tools and the API, with three or four example programs (a start and first look; a burst of reads;
  an ordered input sequence; a count probe).
- `.claude/agents/ron-player.md`, `ron-eyes.md`, and the app's agent template in `agent/` (its `CLAUDE.md`,
  agents and settings).
- `devtools/rondbg/ronplay.md` and `ronkeys.md` where they name tools, and the play check's wording
  (`playcheck.py`): `reply(check=true)` stays a tool, the rest point at API names.
- `devtools/rondbg/README.md`, `docs/design.md` (architecture: the runner in the engine), `docs/developers.md`.
- `notes/locations/ron-rv-debugger.md` (workspace) and the memory.

## 11. Checks

- Unit tests: the TOON encoder; the API generator (every tool lands in one namespace; every declaration
  compiles; arguments reach the op unchanged); the sandbox (no `require`/`fetch`, a loop past the time
  limit stops, the memory limit, a syntax error names its line); messages collected across a program;
  routines and notes round-trip; a sweep on a fake game.
- The interface gate (`misc/dev-tools/rvdbg_surface.py --compare`) changes on purpose in `mcp` and
  `tools-help`; every other part stays the same.
- Live checks: a match played by the agent through `run_code` only; the switches refuse through the API as
  through the tools (Wire refuses `input.click`, LMH refuses `order`); a sweep of 3 seeds with `load_only`
  and a `collect` program.
- Measured: the size of the tool list before and after, and the tokens of one ron-player match of 10 game
  minutes before and after (the target is fewer per game minute).

## Measured

| What | Code Mode | Classic |
|---|---|---|
| `tools/list` | 6 tools, about 9,400 characters (about 2,350 tokens), most of it `plan` | 71 tools, about 70,100 characters (about 17,500 tokens) |

The sizes are of the tools array as the MCP server writes it on the wire (`json.dumps` with its default
separators, `ensure_ascii=False`): `len(json.dumps(mcp_tools.listing(toolset), ensure_ascii=False))` for
`code` and `classic`; the JSON-RPC envelope around it adds about 50 characters. Characters are counted at 4
characters a token. An agent that holds the tool list saves about 15,200 tokens on every turn. The
short listing of a stand-alone player (`player`) is about 5,800 characters (about 1,450 tokens).

- The API's index: 6,081 characters (about 1,500 tokens; `len(codeapi.index())`); `api_reference` without arguments,
  which adds the guides' sections: about 7,900. The whole reference (`name: "all"`): 26,634 (about 6,700 tokens;
  `len(codeapi.reference())`). One function in full: about 640 for `units.roster`, 5,075 for `order.order`, the longest.
- A start, read, order and wait in one program: one 427-character result (live, stock mirror).
- Payload: 324 files, 248.1 MB; the exe is 136.6 MB (RoN-RV-Debugger 1.1.0).
- A whole-match token comparison is not measured yet: it needs a long watched match.

## 12. Left to the builder

The exact namespace for each tool; the transpiler; the TOON encoder's home (Python or V8); how the bridge
waits on ops inside the engine's threads; the routines' file layout beyond section 8; the names of the
sweep row fields; how the reference is laid out, within the rule that it costs less than the tool list it
replaces.
