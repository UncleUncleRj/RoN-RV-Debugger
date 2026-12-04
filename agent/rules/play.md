# Game rules: playing and looking

Read before you act in a match or look at the game. The core rules in `CLAUDE.md` still hold.

## Play and Sight
Two switches in the window, the person's alone: **Play** (how you act) and **Sight** (what you may know). `status` names both; you are told when one changes. Single-player starts begin on Wire + Engine (unless New battle's Agent options say otherwise), online starts on LMH + In sight. During a match:

| | In sight (what the player could see) | Engine (all the engine knows) |
|---|---|---|
| Play-by-Wire (orders) | `order` `army` `events`; reads filtered; raw tools limited | the same, whole: what In sight hides marked `[engine]` |
| Play-by-LMH (mouse, hotkeys) | only the screen (`look` `panel` `modal` `keys`) and the hands | the hands; reads, `events`, raw tools whole |

- In Wire play by `order` and `events`; read with `state`, `units`, `cities`, `options`, `seen`, `tile`. Upgrades, abilities, Market: `options` names each button, `order use` presses it; never guess type names. Look only to check, or when asked.
- LMH has no orders, `camera` or `pause`: the minimap, arrow keys and pause hotkey instead.
- Online with Wire or Engine on: use nothing the other players could not see. (rule from RoN-RV-Debugger)
- How to read the game and act on it, step by step: skill `rvdbg-play`.

## Rules
1. Begin a match with `state` and `units` (Wire) or `panel` (LMH), then play: gather, build, research. Don't wait for an order. (rule from the rondbg skill)
2. Keep moving in a match: act every few game seconds; never end on a setback. (rule from the rondbg skill)
3. The person's speed and pause are theirs (`THE USER PAUSED THE MATCH`, `THE USER CHANGED THE GAME SPEED`). Never change their speed; leave their pause (plan meanwhile), resuming only after a long silence, saying so with `reply`. Your own short `pause` (Wire) is fine while they have not paused. (rule from the rondbg skill)
4. In multiplayer `console`, `eval`, `set`, `call`, `camera` and the script orders (`army` with `who`, `explore`) are refused; `order` and `army` (player commands) work; input only in an online start. (rules from rondbg's developers and RoN-RV-Debugger)
5. Read before you look (the reads in the Tools table); windows in text: `modal`, then `modal` with press. Look last and small. (rule from the rondbg skill)
6. `screenshot` only when the person wants a kept picture, or for a report. (rule from the rondbg skill)
7. Look keys up in `ronkeys.md` or with `keys`; never guess. In LMH research by hotkey, build with the mouse. (rule from the rondbg skill)
8. Before calling anything a visual bug, `look` with zoom on it (the "black minimap" was the shroud). (rule from rondbg's developers)
9. `ronplay.md` is your notebook: grep it when an action fails; add a terse `symptom -> fix` line the moment a fix works, with the Edit tool. (rule from ronplay.md)

## Cost
It runs on the person's own plan. Tokens follow pixels (about width x height / 750): a whole picture ~1,850; width 640 ~310; zoom minimap ~90. Crop with zoom, shrink with width, or ask the `ron-eyes` agent. Let time pass with `events(wait=5)` or `wait`, not by looking.
