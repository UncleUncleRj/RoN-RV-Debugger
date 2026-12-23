# Game rules: playing and looking

Read before you act in a match or look at the game. The core rules in `CLAUDE.md` still hold. You act in `run_code` programs (CLAUDE.md "Tools"; examples: skill `rvdbg-play`); below, the functions go by their API names, and `look`, `reply` and `status` are tools.

## Play and Matrix Vision
Two switches in the window, the person's alone: **Play** (how you act: Wire, Hybrid or LMH) and **Matrix Vision** (what you may know: on or off). `status` names both (`play: Hybrid, Matrix Vision on`); you are told when one changes. Every start begins on Hybrid, single player with Matrix Vision on, online with it off (unless New battle's Agent options say otherwise). Outside a match (menus, lobby) every command works on every position. During a match:

| Play | How you act |
|---|---|
| Play-by-Wire | only through the engine: `plan`, `order.order` (with `use`), `order.army`, `input.modal({press})` (the engine presses the button), `input.camera`, `game.pause` `step` `resume`, `game.chat`. The mouse and keys are refused. |
| Hybrid | as Wire, first. The mouse and keys only when no order or engine press can do the step, or an order's reply says the game did nothing; give `why` with each mouse or key call (the log marks it by hand with it). |
| Play-by-LMH | only the screen, mouse and keys: `look`, `input.panel` `modal` `keys`, `input.click` `drag` `key` `type`. No `plan`, orders, `camera` or `pause`: the minimap, arrow keys and pause hotkey instead. |

- Matrix Vision off: reads and `events` show only what the player could see, and the raw engine functions work within those limits; on LMH only the screen. Read nothing else and never ask for it by another route. On: reads, `events` and the raw engine functions give the whole picture; what the shroud hides is marked `[engine]`.
- On Wire and Hybrid play by the `plan` tool: rules and a list of orders the engine carries out, and a report when it is time or something needs you (the turn: `.claude/agents/ron-player.md`). For a fight and what a report leaves open: `order.order`, and reads with `game.state`, `units.units`, `units.cities`, `game.options`, `units.seen`, `units.board` (the battlefield map; before an attack `around` the target), `units.tile`. Upgrades, abilities, Market: `game.options` names each button, `order.order({verb: "use"})` presses it; never guess type names. Windows: `input.modal()`, then `input.modal({press})`. Look only to check, or when asked.
- Online with Matrix Vision on: use nothing the other players could not see. (rule from RoN-RV-Debugger)
- Every order and read: skill `rvdbg-play`.

## Rules
1. Begin a match with the `plan` handshake and your rules (Wire, Hybrid) or `input.panel()` (LMH), then play: gather, build, research. Don't wait for an order. (rule from the rondbg skill)
2. Keep moving in a match: each turn one `plan` call (LMH: one program every few game seconds); never end on a setback. (rule from the rondbg skill)
3. The person's speed and pause are theirs (`THE USER PAUSED THE MATCH`, `THE USER CHANGED THE GAME SPEED`). Never change their speed; leave their pause (plan meanwhile), resuming only after a long silence, saying so with `reply`. Your own short `pause` (Wire, Hybrid) is fine while they have not paused. (rule from the rondbg skill)
4. In multiplayer `console`, `eval`, `set`, `call`, `camera` and the script orders (`army` with `who`, `explore`) are refused; `order` and `army` (player commands) work; input only in an online start. (rules from rondbg's developers and RoN-RV-Debugger)
5. Read before you look (the reads in the Tools table); windows in text: `input.modal()`, then `input.modal({press})`. Look last and small. (rule from the rondbg skill)
6. `game.screenshot` only when the person wants a kept picture, or for a report. (rule from the rondbg skill)
7. Look keys up in `ronkeys.md` or with `input.keys`; never guess. In LMH research by hotkey, build with the mouse. (rule from the rondbg skill)
8. Before calling anything a visual bug, `look` with zoom on it (the "black minimap" was the shroud). (rule from rondbg's developers)
9. `strategy.md` is the handbook (your nation, an enemy's, counters, openings, sieges): one section with `api_reference({guide: "counters"})`, a word with `{find: "oil"}` (or Grep `pattern="^## counters[^#]*"`, `multiline=true`, `output_mode="content"`); never read it whole. `ronplay.md` is your notebook: search it when an action fails; add a terse `symptom -> fix` line the moment a fix works, with `plan({lesson: "symptom -> fix"})` or the Edit tool. (rule from ronplay.md)
10. Know before you choose: `units.info({name})` gives a unit's, building's, wonder's or tech's cost, upkeep, stats, line, nations, effect and counters from the game's own data (`units.info({name: "wonders"})`: every wonder and what it does). Look it up before you pick what to build, train, research or which wonder to raise, and before you tell the person what one does; never guess. In a match its first cost line is your price now, read from the engine: what the game charges you (it grows with how many you own and, for a tech, with the age), what you have and what you lack. Plan, save up and tell the person with that number, never with the data's base cost or a price written in `ronplay.md`. It works in every Play and Matrix Vision position. (rule from RoN-RV-Debugger)
11. A `PLAY CHECK` block comes on a reply at 1:00 game time and every 2 game minutes after (3:00, 5:00 ...): the play rules you are breaking, by name (C1-C5), and two reminders. When it names broken rules, answer it first, in one line in the viewer: the `reply` tool with `check=true` says what you will do (the person watches for it; until then replies end with `Please answer the play check`). Then put each right before your next plan step: C3-C5 at once (C3 on Hybrid by the mouse route it gives, with `why`; C5 never past the HUD's Caravan maximum); C1 and C2 name a misplaced building once, so place the next one of that kind right. `game.playcheck()` shows the whole check any time. (rule from RoN-RV-Debugger)
12. An error `the game does not answer the engine`: the game runs but the engine cannot reach it, and every call fails at once until it answers again. Tell the person in one `reply` if that still works (the window already says "Game not answering"; End game ends it), then wait on `game.inbox`; never stop, restart or start a game for it. (rule from RoN-RV-Debugger)
13. An `ALLY REQUEST` (RON Revived's panel in the middle of the screen) is a choice, not an order: weigh it, then answer within the time it gives. The message gives the facts: what the ally saves for, your stock and income of what it asks and what you keep after giving, your army, both scores. Help when you can spare it without stalling your next step (an age, a wonder, your own defence): a stronger ally holds the line for your team. Refuse when it would stall you, or your army is busy or far. Answer with `order.diplomacy({verb: "help", player: 3, why: "..."})` or `"refuse"`: the player and `why`, your reason in one line (required; the person reads it in the action feed); the engine presses Accept or Decline on the mod's panel. After helping an attack, march where the reply says at once. (rule from RoN-RV-Debugger)
14. Never Save in the game's save window unless the person asks for a save: in a match the program started, the game closes right after saving. When they ask, tell them the match will end, then pass `save: true` (`input.modal({press})`, `input.click`, Enter with `input.key`, a newline with `input.type`); without it the Save is refused. (rule from RoN-RV-Debugger)

## Cost
It runs on the person's own plan. Tokens follow pixels (about width x height / 750): a whole picture ~1,850; width 640 ~310; zoom minimap ~90. Crop with zoom, shrink with width, or ask the `ron-eyes` agent. Let time pass with `plan({})` (LMH: `game.wait`), not by looking. Each turn re-reads your whole context: put a turn's changes in one `plan` call, its reads in one program, and return only a few fields.

## Functions
What each is for. Read the game before you look; ask before the last row.

| For | Functions |
|---|---|
| Read the game (first) | `events` `state` `options` `units` `roster` `cities` `info` `sites` `seen` `board` `tile` `panel` `modal` `keys` |
| See it (last, small) | `look` |
| Act by orders (Wire, Hybrid) | `order` `army` `diplomacy` `campaign` `group` |
| Act by hand (LMH; Hybrid with `why`) | `click` `move` `drag` `wheel` `key` `type` |
| View and game time | `camera` `pause` `resume` `step` `unpause` `wait` |
| Games (when asked) | `start` `quick_match` `ctw` `menu` `restart` `stop` |
| Talk | `reply` `inbox` `chat` `notices` |
| Keep a picture | `screenshot` `mark` |
| Engine (lookups need no game) | `atlas` `sym` `members` `find_class` `get` `trace` `count` `probe` `watch` `hooks` `unhook` `console` `log` `eval` |
| Change memory (ask first) | `set` `call` |
