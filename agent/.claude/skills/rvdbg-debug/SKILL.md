---
name: rvdbg-debug
description: Use when something in Rise of Nations or RON Revived looks wrong and you need evidence - logs and events, run folders, RON Revived and plugin loader files, reading game memory by rise.pdb names, tracing, counting or watching game functions and fields, the Engine Atlas, and reproducing a bug with restart.
---

# Debugging with rvdbg

The game's own behaviour outranks any note, source or guess. Name a root cause only when a run showed it; otherwise call it a hypothesis and add one focused probe. Never claim a runtime result from source or an old log. (rule from rondbg's developers)

## Order
1. `log(grep="...", tail=20)`: the captured debug output (script errors, compiler output), answered pop-ups, the plugin loader's lines and `play:` lines. `log(console=true)` shows console replies instead. More logging needs a new run, so ask the person first: `start(logs=true)` turns on the game's own log (copied into the run's `game-logs\`), and `start(loads=true)` logs every library load attempt from the first instruction (`log(grep="^load")`: a plugin that never loads). `console(line="loglevel <CATEGORY> x")` raises one game-log category in a running game; each of its lines also floods `log`.
2. Files: the run folder (below) and, for RON Revived and the loader, `revived.md` (logs, the crash folder, settings, traps).
3. State: `state`, `panel`, `units`, `tile`, `modal`, `get`.
4. Hooks: `trace`, `count`, `watch` (below).
5. A picture last. Before calling anything a visual bug, `look` with zoom on it: the "black minimap" was the shroud.

## Run folders
Each start makes one: `<state>\runs\<run>`, where `<state>` is the `RVDBG_STATE` value in this folder's `.mcp.json` and `status` names the run. Reading there asks the person once, since it is outside this folder.
- `run.json`: the exe's hash and variant, the arguments, the settings written, start attempts and the drawing method, what was restored, and whether the run was altered or played.
- `actions.jsonl`: every action with time, frame, source, arguments and result; the person's Talk messages and your replies too.
- `events.jsonl`: hook calls, debug output, pop-ups, agent errors.
- `shots\` (kept screenshots), `original-*.ini` (the person's settings before the run), `game-logs\` (with `start(logs=true)`: the new `Logs\` files, `gamelog.txt` and `SyncLog *.txt`).
The settings files RoN-RV-Debugger writes (`rise2.ini`, `autostart.ini`, `rise.ini`) are restored byte for byte after the game.

## Engine tools
They read the game by the names in the game's own symbol files (`sbl\rise.pdb`, `sbl\rise_z.map`).
| Need | Tool |
|---|---|
| How a subsystem works, addresses, fields | `atlas(query="...")` (the Engine Atlas) |
| A script value, a function's signature checked | `eval(expr="population(1)")` |
| A hotkey row, without pressing | `keys(word="...")` |
| What a button does, why it won't work | `panel` (dimmed = unavailable or unaffordable) |
| The same match again (options and nations pinned, map seed compared) | `restart` |
| Memory, class layouts, symbols | `get(path=)`, `dump(path=)`, `members(cls=)`, `find_class(rx=)`, `sym(name=)` |
| Calls of a function: log them, count them | `trace(fn=, n=20, seconds=10, ret=false)`, `count(fns=[...], seconds=5)`, then `results`, `hooks`, `unhook` |
| Who writes (or reads) a field | `watch(path="game.frame", kind="write", seconds=3)` (a hardware watchpoint) |
| A developer-console line | `console(line="...")` |
| Change memory or call a game function (ask first) | `set(path=, value=, allow_write=true)`, `call(fn=, values=[...], allow_write=true)` |

Paths: `root ( .member | ->member | [index] )*`, where root is a data symbol from the map (`game`, `turn_control`, `MiscAccess::console_win`, `player_profile`), `va:0xE37EC0[:Type]` (an address in the stock exe, rebased on the running one) or `@0x12345678[:Type]` (a live address). A `.` through a pointer follows it. `members`, `find_class`, `sym` and `atlas` need no game.

## Reproduce
1. Rebuild the setup: ask the person to start it from the window's New battle with a map seed (or `start` with `set` options, when they ask you to).
2. `restart` replays the same match from the beginning; its reply says whether the map seed, the nations and every option came out equal.
3. Count: reproduced N of M. Then the same with the feature off (its key in `ron_camera.ini`) and with RON Revived off (`revived.md`), each switched by the person.

## Changing the game
`set`, `call`, and `eval` or `console` with `allow_sim=true` change the game: ask the person first, and say that the run is now marked altered. All of them are refused in multiplayer.

## Write it up
Skill `rvdbg-report`.
