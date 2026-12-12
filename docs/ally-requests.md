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

- The session's Recorder (`youplay.py`; the tail in `recorderinput.py`) already tails the plugin logs once a second,
  whoever plays. It hands each new line to `AllyOps._plugin_line`, which passes `ron_camera.log`'s `ally request:`
  lines to an `allyask.Book` (`devtools/rondbg/allyask.py`, pure: no game reads). The tail runs under the Recorder's
  lock, where no game call may be made, so a new request is queued there and posted by `AllyOps._ally_tick` (the
  Recorder's `after_tick`, right after the tail, outside the lock).
- A new request to you becomes an inbox message of kind `ally`, with the facts to weigh it by (0.7.21,
  `AllyOps._ally_facts`, memory reads; with Matrix Vision off only what every player sees): what the ally saves for
  (the mod's line names the type and its price since it logs `wants type 0x.., has H of C`), your stock and income of
  the resource asked and what you keep after giving, your fighting units, both scores and military. Then: "Weigh
  it, then answer within S s with your reason: diplomacy help N --why "...", or diplomacy refuse N --why "..."".
  The book's other lines (closed, the ally army marches, the ally attacks) go to the inbox too. Each message is
  also recorded in the action feed (`ally_request`). While the person plays (You play), none of this reaches the
  agent.
- `state`, `diplomacy` and `modal` (when no game window is open) list what is still open: "ally request open
  (RON Revived panel): ..." and "ally army waits for yours at tile (x, y): ...". The request the panel shows ends
  with its buttons' click points.

## The panel, and why the answer goes there (0.7.21)

Run 2026-12-10-011 (0.7.20) answered two requests by order, a tribute sent as a gift. The mod counts only an
answer on its own panel (`allyreq_panel_click` sets `ui_done`), so the panel stayed up for 60 s and the log said
both requests "ran out unanswered". So `diplomacy help|refuse` now press the panel's own Accept or Decline.

- **Finding it** (`allypanel.py`): the panel is one native IFaceButton of 460 x 178 pixels, a child of the
  Console window (`MiscAccess::console`, 0x00C06210). The engine walks the Console's `children_order` for a child
  of that size whose class is an IFaceButton, and caches the address per game process (the mod keeps the panel in
  its static memory); without one it searches again every 10 s. Shown is Window flags bit 0; its place is
  `rect_screen_clip` when whole on screen, else the Console's place plus `rect_client`. Accept and Decline are
  drawn, not windows: their centres come from the mod's layout (buttons 132 x 30, 18 px from the bottom and right
  edges, 12 px apart).
- **Watching it**: `AllyOps._ally_panel_tick` reads it once a second (two small reads). Showing and hiding go to the
  action feed (`ally_panel`) and the session's timeline. Up for 2.5 s with no request read from the log (a log line
  lost), the agent is told to look and answer it by hand, with both click points.
- **Pressing it**: a virtual click at the button's centre (`input` job; the mod reads the pointer through
  `Window::get_mouse_pos`, which rondbg's GetCursorPos hook feeds), after the mod's 400 ms guard. The press counts
  only when the mod's own answer line reaches its log within 2 s (`allyask.answered_in_log`: "accepted, P sends"
  or "declined" for resources, "answers ... with taunt" for an attack or a defence). Not confirmed: an error, and
  nothing else is sent (a second answer could give twice). The panel shows the oldest open request; a later one
  is refused until that one is answered.
- **No panel** (an older RON Revived, a visible run, multiplayer outside online mode, or the panel still showing a
  request already answered by order): the answer goes by order as before, the taunt or the gift, and the reply says
  the mod keeps the panel up until the request runs out. The book keeps such a request as a "ghost" until then, so
  it still knows which request the panel shows.

## Weighing (0.7.21)

The agent's rule 13 (`agent/rules/play.md`): a request is a choice, not an order. Help when it can spare it without
stalling its next step (an age, a wonder, its own defence), since a stronger ally holds the line for the team;
refuse when it would stall it, or the army is busy or far. `help` and `refuse` need `why` (CLI `--why`), the reason
in one line, and the action feed shows it with the answer.

## Checked

- Unit tests: `tests/test_allyask.py` (every log line, numbering, the book's timing, the facts in the message, which
  request the panel shows, the log confirmation), `tests/test_allypanel.py` (finding, reading and pressing the
  panel in a fake game's memory), `test_recorder_timeline` (`plugin_line`), `test_diplomacy` (help and refuse: the
  reason, the panel press, a press the mod did not take, the fallback by order).
- Found live (0.7.21, run 2026-12-11-001): the panel among the Console's children, hidden, 460x178; no request came
  before the match ended, so it was never shown.
- The press checked against the mod's source (`src/allyreq.c`, `qol.c`, `ron_camera.c`): the panel sits at
  `((console width - 460) / 2, 190)` in the Console's full-screen client coordinates, so Accept and Decline are at
  (962, 335) and (1106, 335) on 1920x1080; clicks reach `allyreq_panel_click` through qol's Console click patch; the
  mod reads the point from the renderer's cursor cache, which the game fills from `GetCursorPos`, the call rondbg's
  virtual input answers; the 400 ms guard is waited out; the answer line is written (file closed) before the panel
  hides; its player numbers are `Console::who`, the engine's leader index. The mod shows it with `Window::show`,
  which sets bit 0 of the window's flags (live: 4 hidden, so 5 shown), and `Window::hide` clears it: the bit the
  watch reads each second. With `[camera] log=0` the mod logs nothing; the watch still sees the panel, and after
  2.5 s the agent is told it is up, without who asks or what.
- Detection seen live (0.7.21, run 2026-12-11-002): with no request, the panel forced up through the game's own
  `Window::move` (730, 190) and `Window::show(1)` (`call --allow-write`; flags 4 -> 5): within a second the action
  log had `ally_panel shown` with Accept (962, 335) and Decline (1106, 335), and 2.5 s later the agent got the
  panel-on-screen ALLY REQUEST message; `Window::hide` (flags back to 4) logged `ally_panel shown false`.
- Pressed live (0.7.25, run 2026-12-11-004, Opus player): two resource requests (players 2 and 8, 50 timber
  each). Each time the panel was logged up, the agent answered with `diplomacy help` and a reason ("50 timber is
  cheap; we have 258 and timber is not our bottleneck"; "timber is plentiful for us; a stronger ally helps the
  team") within 4 s, the engine pressed Accept at (962, 335), the mod's answer line confirmed it ("the mod took
  it") and the panel closed within half a second.
- Not seen in a live game yet: a Decline, an attack or defence request, and the ally's march after an accepted
  attack.
