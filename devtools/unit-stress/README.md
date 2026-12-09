# unit-stress: masses of units, measured

Spawns armies in an unattended match through `devtools/rondbg` and measures how the game keeps up:
simulation steps a second, pictures a second (window in front only), private memory and address space.
`stress.py`'s docstring has the details.

```
set RON_DIR=<stand-in folder>        (devtools/game-mirror; `make --laa` for 4 GB)
python -P -E devtools/unit-stress/stress.py run --players 4 --per-player 1000 [--fight] [--front]
python -P -E devtools/unit-stress/stress.py matrix
python -P -E devtools/unit-stress/stress.py census --players 4      (a running game)
python -P -E devtools/unit-stress/stress.py check-room | check-uid | check-big
python -P -E devtools/unit-stress/checks_big.py [part ...]          (the bigger list's checks)
python -P -E devtools/unit-stress/test_stress.py                    (tests, no game)
```

Each `run` prints one JSON line and leaves `stress.json` in its rondbg run folder
(`decomp/ron-ee-6674863f/runs/<run>/`). The `band` is the pass mark of `notes/unit-ceiling.md`.
The `check-*` commands and `checks_big.py` need the plugin in the stand-in folder; each prints PASS/FAIL
lines and exits with the number of failures. `checks_big.py`'s parts are listed in its docstring
(`shortlist`, `starttown`, `layouts`, `roundtrip`, `cross`, `size`, `broken`, `editor`, `fullroom`,
`sync`); saves go through the game's own `auto_save_load` round trip, never the user's save folder.

What the runs taught:

- Script functions number players from 1: `who` 1 is the object table's player 0.
- Units made on a player's starting spot cost that player a building or its city (`Leader::lost_a_city`,
  then `Leader::defeat` under the Capital rule; run 2026-11-28-005), and autostart then quits the
  program. The driver spawns 30% of the way to the map's centre and plays Conquest rules.
- Left open for minutes, a computer player's spawned army can conquer the idle human, which also ends
  the match; measure in the first minutes. On the smaller maps this happened within a minute for 2 and
  4 players (runs 2026-11-28-010..015, -020, -021), so every run plays the Huge map.
- `--front` takes focus: send the user a notification first.
- A `start` right after `shutdown` can reach the old daemon on its way out ("run the command again"):
  `launch()` shuts down, starts and reads the status, and tries again only in that case, never when the
  game died while starting.
- A load replaces lists 0..8 from the save: a list with length 0 comes back without a buffer, so a
  stale list for a test needs its length set too (`checks_big.py`'s `make_stale`, through Frida).
