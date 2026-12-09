# Pure Wire and Hybrid: three Play positions and Sees Through Shroud

Design, 2026-12-09. Status: built 2026-12-09 (engine, app and viewer; "As built" at the end). Applies to
RoN-RV-Debugger (`devtools/rondbg/`, `ui/`). Engine facts behind it: `docs/research/wire-units.md`,
`wire-diplomacy.md`, `wire-ctw.md`. Sight's filter and limits are unchanged: `docs/wire-play.md`.

## Intent

The person found the two switches unclear, above all together (Play: Wire | LMH; Sight: In sight | Engine). They
asked for a plainer sight switch, and for a third Play position where the agent gives orders and falls back to the
mouse and keys only when no order can do it. Their order: "Let's tackle what pure wire is missing and then add
hybrid mode in", and on the Conquer the World map "moving, using or buying cards and building wonders, or trading
and diplomacy".

## Decisions taken with the user (2026-12-09)

1. **Play has three positions** (`rules.PLAY_MODES`): Play-by-Wire (`wire`), Hybrid (`hybrid`), Play-by-LMH
   (`lmh`). Decisions row 30.
2. **Sight is one toggle, "Sees Through Shroud"** (the user's name). On (`engine`) = the agent may know everything
   the engine knows; off (`insight`) = only what the player's side could see. It works with every Play position,
   Hybrid included (the user chose that over leaving it out of Hybrid). Row 31.
3. **Defaults:** every start is Hybrid; single player with the shroud toggle on, online with it off. Row 32.
4. **Pure Wire first, then Hybrid:** battle diplomacy and tribute, the unit and building commands Wire lacked,
   pressing a window's button without a click, and the whole Conquer the World map. Left out (our call): game speed
   (the person's), resign and quit (`stop` covers them), cheats, control-group hotkeys. Row 33.
5. **The online guard** (row 34): only turning Sees Through Shroud on in an online game takes a second click
   within 4 s after a warning. Play changes at once everywhere: no position gives the agent more than Hybrid, where
   online games start. The old rule (LMH online, a second click to leave it) is gone.

## The switches

| Position | During a match the agent acts by | Refused during a match |
|---|---|---|
| Play-by-Wire | engine routes: `order`, `order use`, `army`, engine button presses (`modal --press`), `camera`, `pause`/`step`/`resume`, `chat` (the game's chat command) | the mouse and keys (`move`, `click`, `drag`, `wheel`, `key`, `type`, `input_test`), and a `modal --press` on a control the engine cannot press |
| Hybrid | everything Wire has, plus the mouse and keys when no order or engine press can do it, or an order's reply says the game did nothing | nothing more than the shroud toggle refuses |
| Play-by-LMH | the screen, mouse and keys: `look`, `panel`, `modal`, `keys`, `click`, `drag`, `key`, `type` (`modal --press` clicks) | orders, `camera` and the clock (the minimap, arrow keys and pause hotkey do those) |

- **Sees Through Shroud off** limits what the agent may read, in every position: `state`, `units`, `seen`, `tile`,
  `events`, `can`, `options`, `sites`, `cities` answer only what the player could see; the raw engine tools and
  script orders run within the limits of `docs/wire-play.md`. On Play-by-LMH with the toggle off the agent has the
  screen only.
- **Outside a match** (menus, the lobby, the end screens) neither switch limits anything. The multiplayer refusals
  (no input in a multiplayer game unless started `--online`) apply on top in every combination. A Main Menu start
  keeps Play on LMH until a battle starts (`docs/you-play.md`).
- **Only the person switches**, in the app's toolbar or the New battle window. The agent reads the pair in `status`
  ("play: Hybrid, Sees Through Shroud on") and in each refusal, which names the switch that refused and what the
  person could change.
- A match found to be multiplayer moves the toggle to off ("This match is multiplayer: Sees Through Shroud moved
  to off.").

### Hybrid's fallbacks

Each mouse or key call on Hybrid during a match takes a reason: MCP `why`, CLI `--why` (`daemon.py` takes it off
before the op runs). The Agent actions log marks the action "by hand" with that reason, or "no reason given"
without one (`rules.by_hand`). The switch stays on Hybrid: the agent picks the tool per step and goes back to
orders by itself. An engine button press is not "by hand"; a `modal --press` that falls back to a click is.

## Tool by tool, during a match

`rules.MODE_TABLE`, one row per group of ops; cells in the order Wire+off, Wire+on, Hybrid+off, Hybrid+on,
LMH+off, LMH+on. `run` runs; `filtered` runs with its answer limited to what the player could see; `limited` runs
within the shroud-off limits; `refused` is refused with one line naming the switch (`rules.refusal`).

| Ops | Wire off | Wire on | Hybrid off | Hybrid on | LMH off | LMH on |
|---|---|---|---|---|---|---|
| the screen: `look`, `frame`, `modal`, `panel`, `keys`, `screenshot` | run | run | run | run | run | run |
| the hands: `move`, `click`, `drag`, `wheel`, `key`, `type`, `input_test` | refused | refused | run | run | run | run |
| orders: `order`, `army` | run | run | run | run | refused | refused |
| reads and events: `state`, `units`, `seen`, `tile`, `events`, `can`, `options`, `sites`, `cities` | filtered | run | filtered | run | refused | run |
| the view and clock: `camera`, `pause`, `resume`, `step`, `unpause` | run | run | run | run | refused | refused |
| script orders: `army` for another seat, `army explore` | limited | run | limited | run | refused | refused |
| the raw engine: `eval`, `get`, `dump`, `watch`, `trace`, `log`, `set`, `call`, `console`, ... | limited | run | limited | run | refused | run |
| always: lifecycle, windows, talk, `wait`, `chat`, `group`, the documentation | run | run | run | run | run | run |

`modal --press` runs in all six cells: on Wire and Hybrid the engine presses the control (below); a control with
no engine press is clicked on Hybrid and LMH and refused on Wire during a match. An op not in the table is refused
with the toggle off and runs with it on (fail closed). `tests/test_modes.py` holds every cell.

## In the window

- **Toolbar:** "Play" with a three-way segmented control (Wire | Hybrid | LMH), then the "Sees Through Shroud"
  switch (on = verdigris, knob right). On in an online game it shows honey; the first click toward on in an online
  game arms it (honey outline) and says why; a second click within 4 s turns it on.
- **What the pair means** (`rules.CAPTIONS`, shown in the switches' tooltips, the message after a change and the
  New battle window; `tests/test_ui_captions.py` keeps `ui/js/view.js` in step):

| | Sees Through Shroud off | on |
|---|---|---|
| Play-by-Wire | Gives orders only; knows only what you can see | Gives orders only; sees everything |
| Hybrid | Gives orders, uses the mouse when it must; knows only what you can see | Gives orders, uses the mouse when it must; sees everything |
| Play-by-LMH | Plays by mouse and keys; knows only the screen | Plays by mouse and keys; may read the whole engine |

- **New battle window, Agent group:** Play (Wire | Hybrid | LMH, Hybrid preselected) and Sees Through Shroud
  (On | Off, On preselected), with the caption below.
- **rondbg's browser viewer** has the three-way Play only (`viewer/view.js`).
- Routes and values are unchanged: `/api/playmode {mode}` takes `wire`, `hybrid`, `lmh`; `/api/knowledge {sight}`
  takes `insight`, `engine`.

## Pressing a window's button by the engine

`modal --press` on Wire and Hybrid presses a button without the mouse (`play.py` `_press`, `agent.js` "Deferred
calls").

- **The call:** the control's own `on_left_click(x, y)` (vtable `+0xD8`, thiscall), only for the three classes
  whose override never reads the point: `Button::on_left_click` `0x00525B70`, `CheckBox::on_left_click`
  `0x0052B4B0`, `DropButton::on_left_click` `0x005460D0`. List boxes, scroll bars and other controls read the point
  and are refused ("not a button").
- **Checks before the press:** the window is still the modal one; the control is under it; it and every parent up
  to the window are visible (flags bit 0, `+0x08`; parent `+0x74`) and enabled (`flags & 0x18 == 0` on the whole
  chain, the same test as `Window::is_enabled` `0x0042A390`).
- **Why deferred:** Frida fires no hooks inside a hook callback, so a press made from the pump (System::modal_idle
  or Game::loop) that opens a window would get no pump and hang. A press is queued, and the next pump arms a
  one-shot thread timer (`SetTimer(NULL, NULL, 0, TIMERPROC)`); the game's own message loop (`d3dgl.dll`
  `PeekMessageW`/`DispatchMessageW`) runs it outside every hook. A window it opens then pumps normally, and a
  second press (nested, up to 4 deep) can answer it.
- **The answer:** `pressed 'OK' by the engine (no mouse); modal window now: <name>`. When the press opened a window
  that waits (a confirm), the reply says the press waits inside it until it closes: answer it with `modal --press`.
  A press that does not run in 3 s is cancelled and reported.
- Live-checked 2026-12-09: the Main Menu's Exit popup (press opens it, a nested press answers it) and Resign in a
  battle.

## New Wire commands

Filled in as the three lanes land (units and buildings, battle diplomacy, the Conquer the World map).

## Still open

- Hybrid's choice is the agent's: nothing checks that an order really could not do what it did by hand.
- Every engine press needs a modal window: a button on the main game screen (outside a modal window) is pressed by
  an order or, on Hybrid and LMH, by the mouse.

## As built

Engine: `rules.py` (switch names, `MODE_TABLE`, `by_hand`, `CAPTIONS`, `COMBINATIONS`, `refusal`), `daemon.py`
(`why`), `play.py` (`_press`, `PressNotButton`), `agent.js` (deferred calls), `windows.py` (`engine_pressable`),
`common.py` (the three `on_left_click` symbols). Tests: `test_modes.py`, `test_press.py`, `test_ui_captions.py`.
App: `ui/index.html`, `ui/styles.css`, `ui/js/view.js`, `ui/js/guide.js`; checks in `tests/ui/`.
