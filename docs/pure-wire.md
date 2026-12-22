# Pure Wire and Hybrid: three Play positions and Matrix Vision

Design, 2026-12-09. Status: built 2026-12-09 (0.7.0; engine, app and viewer; "As built" at the end). Applies to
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
2. **Sight is one toggle, "Matrix Vision"** (the user's name). On (`engine`) = the agent may know everything
   the engine knows; off (`insight`) = only what the player's side could see. It works with every Play position,
   Hybrid included (the user chose that over leaving it out of Hybrid). Row 31.
3. **Defaults:** every start is Hybrid; single player with Matrix Vision on, online with it off. Row 32.
4. **Pure Wire first, then Hybrid:** battle diplomacy and tribute, the unit and building commands Wire lacked,
   pressing a window's button without a click, and the whole Conquer the World map. Left out (our call): game speed
   (the person's), resign and quit (`stop` covers them), cheats, control-group hotkeys. Row 33.
5. **The online guard** (row 34): only turning Matrix Vision on in an online game takes a second click
   within 4 s after a warning. Play changes at once everywhere: no position gives the agent more than Hybrid, where
   online games start. The old rule (LMH online, a second click to leave it) is gone.

## The switches

| Position | During a match the agent acts by | Refused during a match |
|---|---|---|
| Play-by-Wire | engine routes: `order`, `order use`, `army`, engine button presses (`modal --press`), `camera`, `pause`/`step`/`resume`, `chat` (the game's chat command) | the mouse and keys (`move`, `click`, `drag`, `wheel`, `key`, `type`, `input_test`), and a `modal --press` on a control the engine cannot press |
| Hybrid | everything Wire has, plus the mouse and keys when no order or engine press can do it, or an order's reply says the game did nothing | nothing more than Matrix Vision refuses |
| Play-by-LMH | the screen, mouse and keys: `look`, `panel`, `modal`, `keys`, `click`, `drag`, `key`, `type` (`modal --press` clicks) | orders, `camera` and the clock (the minimap, arrow keys and pause hotkey do those) |

- **Matrix Vision off** limits what the agent may read, in every position: `state`, `units`, `seen`, `tile`,
  `events`, `can`, `options`, `sites`, `cities` answer only what the player could see; the raw engine tools and
  script orders run within the limits of `docs/wire-play.md`. On Play-by-LMH with the toggle off the agent has the
  screen only.
- **Outside a match** (menus, the lobby, the end screens) neither switch limits anything. The multiplayer refusals
  (no input in a multiplayer game unless started `--online`) apply on top in every combination. A Main Menu start
  keeps Play on LMH until a battle starts (`docs/you-play.md`).
- **Only the person switches**, in the app's toolbar or the New battle window. The agent reads the pair in `status`
  ("play: Hybrid, Matrix Vision on") and in each refusal, which names the switch that refused and what the
  person could change.
- A match found to be multiplayer moves the toggle to off ("This match is multiplayer: Matrix Vision moved
  to off.").

### Hybrid's fallbacks

Each mouse or key call on Hybrid during a match takes a reason: MCP `why`, CLI `--why` (`daemon.py` takes it off
before the op runs). The Agent actions log marks the action "by hand" with that reason, or "no reason given"
without one (`rules.by_hand`). The switch stays on Hybrid: the agent picks the tool per step and goes back to
orders by itself. An engine button press is not "by hand"; a `modal --press` that falls back to a click is.

## Tool by tool, during a match

`rules.MODE_TABLE`, one row per group of ops; cells in the order Wire+off, Wire+on, Hybrid+off, Hybrid+on,
LMH+off, LMH+on. `run` runs; `filtered` runs with its answer limited to what the player could see; `limited` runs
within the limits for Matrix Vision off; `refused` is refused with one line naming the switch (`rules.refusal`).

| Ops | Wire off | Wire on | Hybrid off | Hybrid on | LMH off | LMH on |
|---|---|---|---|---|---|---|
| the screen: `look`, `frame`, `modal`, `panel`, `keys`, `screenshot` | run | run | run | run | run | run |
| the hands: `move`, `click`, `drag`, `wheel`, `key`, `type`, `input_test` | refused | refused | run | run | run | run |
| orders: `order`, `army`, `diplomacy` with a verb | run | run | run | run | refused | refused |
| the Conquer the World map: `campaign` | filtered | run | filtered | run | refused | refused |
| reads and events: `state`, `units`, `seen`, `tile`, `events`, `can`, `options`, `sites`, `cities`, `diplomacy` (show) | filtered | run | filtered | run | refused | run |
| the view and clock: `camera`, `pause`, `resume`, `step`, `unpause` | run | run | run | run | refused | refused |
| script orders: `army` for another seat, `army explore` | limited | run | limited | run | refused | refused |
| the raw engine: `eval`, `get`, `dump`, `watch`, `trace`, `log`, `set`, `call`, `console`, ... | limited | run | limited | run | refused | run |
| always: lifecycle, windows, talk, `wait`, `chat`, `group`, the documentation | run | run | run | run | run | run |

`modal --press` runs in all six cells: on Wire and Hybrid the engine presses the control (below); a control with
no engine press is clicked on Hybrid and LMH and refused on Wire during a match. An op not in the table is refused
with the toggle off and runs with it on (fail closed). `tests/test_modes.py` holds every cell.

## In the window

- **Toolbar:** "Play" with a three-way segmented control (Wire | Hybrid | LMH), then the "Matrix Vision"
  switch (on = verdigris, knob right). On in an online game it shows honey; the first click toward on in an online
  game arms it (honey outline) and says why; a second click within 4 s turns it on.
- **What the pair means** (`rules.CAPTIONS`, shown in the switches' tooltips, the message after a change and the
  New battle window; `tests/test_ui_captions.py` keeps `ui/js/viewer-app/switches.js` in step):

| | Matrix Vision off | on |
|---|---|---|
| Play-by-Wire | Gives orders only; knows only what you can see | Gives orders only; sees everything |
| Hybrid | Gives orders, uses the mouse when it must; knows only what you can see | Gives orders, uses the mouse when it must; sees everything |
| Play-by-LMH | Plays by mouse and keys; knows only the screen | Plays by mouse and keys; may read the whole engine |

- **New battle window, Agent group:** Play (Wire | Hybrid | LMH, Hybrid preselected) and Matrix Vision
  (On | Off, On preselected), with the caption below.
- **rondbg's browser viewer** has the three-way Play only (`viewer/controls.js`).
- Routes and values are unchanged: `/api/playmode {mode}` takes `wire`, `hybrid`, `lmh`; `/api/knowledge {sight}`
  takes `insight`, `engine`.

## Pressing a window's button by the engine

`modal --press` on Wire and Hybrid presses a button without the mouse (`modalops.py` `_press`,
`hooks/deferred-calls.js`).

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
- **The game's own exceptions:** every game function a deferred call runs (the press, the campaign clicks) is
  made with Frida's `exceptions: 'propagate'` (`gameFn`). Frida's default, `steal`, takes every exception raised
  during the call, even one the game throws and catches itself, and turns it into "system error": campaign
  ally/peace (`Compiler::compile` behind the diplomacy response script) and the end window's `QUIT_CTW` stopped
  half way with "the game raised an exception inside the ctw_click" while the mouse route worked (issue #54;
  A/B in the same campaign 2026-12-22: steal fails, propagate works). An exception the game does not catch ends
  the game, as the same click would.
- **The answer:** `pressed 'OK' by the engine (no mouse); modal window now: <name>`. When the press opened a window
  that waits (a confirm), the reply says the press waits inside it until it closes: answer it with `modal --press`.
  A press that does not run in 3 s is cancelled and reported.
- Live-checked 2026-12-09: the Main Menu's Exit popup (press opens it, a nested press answers it) and Resign in a
  battle.

## New Wire commands

Built 2026-12-09 from the research in `docs/research/wire-units.md`, `wire-diplomacy.md` and `wire-ctw.md`
("Built" sections there). Each is the game's own player command or the window's own call, sent without the mouse,
the selection or the camera; each refusal is one line, before anything is sent.

### Unit and building orders (`order VERB --ids ...`)

| Acts on | Verbs |
|---|---|
| units | `follow --target P:ID`, `explore-to X Y`, `attack-ground X Y`, `air-patrol X Y`, `flee-to --target BLDG` (a move, then a garrison), `formation --type T` (line, refused, envelop, echelon-right, echelon-left, next, previous), `rotate --angle DEG` (negative = left), `about-face`, `advance` (Citizens are left out), `auto-explore`, `transport` and `repeat` with `--on`/`--off`, `come-out`, `disembark X Y`, `trade --target CITY` (or a market), `air-strike --target ENEMY`, `transfer --target AIRBASE` (or a carrier) |
| units or buildings | `disband` (cancels a construction, razes a finished building), `cancel [--slot N]`, `alarm`, `scramble`, `recall` |
| buildings | `all-clear`, `back-to-work`, `clear-rally` |
| the leader | `signal X Y` (a map signal), `rename --ids B --name TEXT` (the city building B stands in; never the rename window) |

- Each verb also has its `order use` button. Commands that flip a state (auto-explore, repeat, the alarm) go only
  to the members whose state differs; the reply reads the field before and after the turn.
- Option code 166 (`QUEUE`) is a cancel, not a queue-up (`Options::exec` `0x007188C0`): `cancel` unqueues a
  building's slot or a unit's own queue (a Carrier's Fighter Bombers), and stops a casting unit.
- The click's own checks run first, in the job: `validate_disband`, `Console::verify_trade`, `is_peace`,
  `is_map_unit`, the garrison room (`WallData::get_garrison_limit`), `can_carry`. The click clears a unit group's
  AI control first; so does every order now, on the click's two conditions.

### Battle diplomacy (`diplomacy`)

- `diplomacy` (or `show`): what the player's own Diplomacy panel shows: each listed player's stance with you (or
  "not met"), your chat setting toward them, and the deals on the table (who proposes, the amounts, what to
  answer). With Matrix Vision on it adds the other pairs' stances, marked `[engine]`.
- `diplomacy war P`, `cancel-alliance P`: sent as the declare command, never the confirm window.
- `diplomacy propose P [--peace|--alliance] [--give food=100 ...] [--ask wealth=200] [--attack Q ...]`: the terms
  and Propose in one job, one package, one turn; a gift alone runs at once.
- `diplomacy accept|reject|withdraw P`.
- `diplomacy help|refuse P --why TEXT` (0.7.10; on the mod's panel and with a reason since 0.7.21): answers player
  P's oldest open RON Revived ally request (resources, join an attack, defend a city) by pressing Accept or Decline
  on the mod's panel; after an accepted attack the reply names the `army move` to the ally's gathering point
  (`docs/ally-requests.md`).
- New `events` lines: `diplomacy` (another player proposes, accepts, rejects, gives, withdraws; a computer's demand
  reads "demands tribute"), and `stance` when your stance with a player changes.
- The read is a read in the mode rules; every verb runs on Wire and Hybrid and is refused on LMH. While You play,
  only the read.

### The Conquer the World map (`campaign`)

- Reads: `campaign [show]` (phase, armies, territories, hand, the window the game waits on), `campaign map
  [--max N]`, `campaign wait [--timeout S]` (up to 120 s). With Matrix Vision off only what the player's side sees.
- Armies and the turn: `move ARMY TERRITORY`, `stay ARMY`, `end` (then `modal --press Yes`), `fight` (the start
  button). Territory: `place`, `remove`, `build`, `buy`, `click TERRITORY`. Diplomacy: `vassal`, `peace`, `ally`,
  `war`, `negotiate NATION`. Cards: `card CARD TERRITORY`, `buy-card`, `pick N` (a pick-a-card, the Wonder choice,
  the card window). `cancel` backs out.
- Every act is a deferred engine call; a refusal by the game comes back with the game's own text.
- On the map (no battle playing), Play-by-Wire refuses the mouse and keys ("on the Conquer the World map");
  Hybrid allows them, logged "by hand"; `campaign` is refused on Play-by-LMH (`rules.map_rule`).

### Live checks (2026-12-09, stock game with RON Revived loaded)

- **Orders, all worked:** `signal`, `rename` (the city read back renamed), `alarm` and `all-clear`, `back-to-work`,
  `auto-explore --on`, `train` then `cancel --slot 0` (queue 2 -> 1), `flee-to` (move, then garrison), `come-out`
  (once the Citizen was inside), `follow`, `advance`, `about-face`, `formation --type line`, `clear-rally`,
  `disband` of a building under construction (cancelled at once). The click's AI-control clear goes out with
  them (the package grew 16 bytes). `rotate` on a lone Scout was dropped by the game (it turns a group in
  formation).
- **Diplomacy** (Teams & Allies "Diplomacy"; the default autostart style locks teams, and Wire refuses as the game
  would): `show`, the not-met refusal, a food gift (ran at once), `withdraw`, `war` (the `stance` event came),
  `propose --peace` (the computer accepted; the `diplomacy` and `stance` events came). An alliance offer reached
  the computer, which asked in chat for 200 more Wealth and left nothing agreed: its counter, as far as we can
  tell.
- **The campaign map:** `campaign` (show), `move`, `stay`, `card` (the Wonder window opened), `end` then
  `modal --press Yes`, `wait` (the next round), `buy-card` then `pick 0` (tribute 50 -> 20, the card in hand),
  `war` (the game answered with a popup and no war: too little tribute, presumably), and the engine presses of
  Cancel, Yes and Ok on the map's windows. Fixed live: a plain `campaign` on the CLI failed (its `--max` hid the
  global one), and `pick` on a Wonder window with no wonder available now says so.
- Not yet run: `accept`/`reject` of a computer's offer, the aircraft, ships and trade verbs, `campaign build`,
  `buy`, `place`, `negotiate`, a campaign battle started by `fight`, and anything online.

## Still open

- Hybrid's choice is the agent's: nothing checks that an order really could not do what it did by hand.
- Every engine press needs a modal window: a button on the main game screen (outside a modal window) is pressed by
  an order or, on Hybrid and LMH, by the mouse.
- `modal` lists a popup's text box without its text, so the reason for a refusal shown in a Popup (the
  campaign's war without the tribute) is not read.
- A `ctw` start crashed in the game's own setup (`Tribes::init`, frame 0; run 2026-12-09-005, incident 01).
  Corrected the same day: not a one-off and not caused by `stop`. Every new CtW campaign crashed with RON
  Revived 2026.12.08 (its 25th nation enlarged only the global nation array, not Conquer the World's own);
  the retry worked only because it was a safe start with no plugins (run 2026-12-09-006, `installed.txt`).
  Fixed in RON Revived 2026.12.09.
- Not built: the Negotiate window's trade lists and tribute box, nuke targeting on the map (click mode 10),
  `air-strike` on a tile (use `air-patrol`), the missile-shield refusal of attack ground, the click's army-centre
  facing for `about-face` and `advance` (ours takes the first non-Citizen unit), a team-lock check before `diplomacy
  accept|reject`.

## As built

Engine: `rules.py` (switch names, `MODE_TABLE`, `by_hand`, `CAPTIONS`, `COMBINATIONS`, `refusal`), `daemon.py`
(`why`), `modalops.py` (`_press`, `PressNotButton`), `hooks/deferred-calls.js`, `windows.py` (`engine_pressable`),
`common.py` (the three `on_left_click` symbols); `orders.py` and `buttons.py` (the unit and building verbs),
`diplomacy.py`, `campaign.py`, `events.py`, and `hooks/diplomacy.js` and `hooks/campaign.js`. Tests:
`test_modes.py`, `test_press.py`, `test_ui_captions.py`, `test_wire_units.py`, `test_diplomacy.py`,
`test_campaign.py`.
App: `ui/index.html`, `ui/css/header.css` (the switches' rules; `ui/styles.css` imports it), `ui/js/view.js`
with `ui/js/viewer-app/` and the viewer core `ui/js/viewer-core/`, `ui/js/guide.js`; checks in `tests/ui/`.
