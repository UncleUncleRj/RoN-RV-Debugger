# RON Revived's ally requests: what the agent sees and how it answers

## Why

In run 2026-12-10-001 (0.7.9) a computer ally, the Turks, asked us to join an attack. The agent saw the request
only in a picture, after the person asked "can you not detect this popup?". It accepted at 05:53 and never
went: the Turks waited at their signal and marched alone at 07:24. The panel is RON Revived's, not the
game's (Revived-Mod `src/allyreq.c`). It is a button the mod draws at the top of the screen, not a game
window, so `modal` and `state` never saw it.

## What the mod does

A computer ally asks the human player for one of three things:

- **resources**: an amount of one resource;
- **to join an attack**: the ally gathers its army at a point, the centre of a 4-tile cell;
- **to defend a city**: enemy units are near one of the ally's cities.

The panel offers Accept and Decline, and the mod writes every step to
`<game>\plugins\RON Revived\ron_camera.log` as an `ally request: ...` line. The answers go out the same way
whoever gives them:

- attack and defence: a taunt said to the allies (78 "On my way." accepts an attack, 80 "Gotcha covered." a
  defence, 2 "No." declines either); every machine reads it;
- resources: Accept is a tribute of the amount asked; Decline sends nothing.

A taunt answers the oldest open request of its kind. An unanswered request closes after
`[gameplay] ally_request_answer` seconds of game time (60 by default). After an accepted attack the ally's army
waits at its gathering point until 8 of your fighting units are within 18 tiles of it, or for
`[gameplay] ally_attack_wait` seconds (90 by default), then marches. The mod numbers players from 0, and the
debugger's "player N" is that number + 1.

## How it reaches the agent

- The session's Recorder (`youplay.py`) already tails the plugin logs once a second, whoever plays. It hands
  each new line to `Daemon._plugin_line`, which passes `ron_camera.log`'s `ally request:` lines to an
  `allyask.Book` (`devtools/rondbg/allyask.py`, pure: no game reads).
- A new request to you becomes an inbox message of kind `ally` ("ALLY REQUEST from player N (name): ... Answer
  within S s: diplomacy help N, or refuse N ... If you help, march there: army move X Y"). The book's other
  lines (closed, the ally army marches, the ally attacks) go to the inbox too. Each message is also recorded
  in the action feed (`ally_request`). While the person plays (You play), none of this reaches the agent.
- `state`, `diplomacy` and `modal` (when no game window is open) list what is still open: "ally request open
  (RON Revived panel): ..." and "ally army waits for yours at tile (x, y): ...".
- `diplomacy help P` / `diplomacy refuse P` answer player P's oldest open request: the taunt for an attack or a
  defence, the tribute for resources. After an accepted attack the reply ends with the order to give next:
  "now march: army move X Y".
- The time limits come from the game folder's `ron_camera.ini` when it can be read, else the mod's defaults.

## Checked

- Unit tests: `tests/test_allyask.py` (every log line, numbering, the book's timing), `test_youplay`
  (`plugin_line`), `test_diplomacy` (help and refuse).
- Not run in a live game yet: an answer sent by `diplomacy help` and the ally's march after it.
