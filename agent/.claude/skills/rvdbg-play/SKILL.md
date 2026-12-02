---
name: rvdbg-play
description: Use when playing Rise of Nations in RoN-RV-Debugger or driving its menus - starting a match or a Conquer the World campaign, reading state, panel, keys, units, tile or modal, looking with zoom, clicking, pressing keys, ordering the army, moving the camera, pausing, and handing a long match to the ron-player agent.
---

# Playing Rise of Nations through rvdbg

Tool calls below are written as `tool(argument=value)`.

## Before a match
- Read `ronplay.md` (play tips). Mid-game, when an action fails or does nothing, grep it before retrying.
- Look keys up in `ronkeys.md` or with `keys(word="farm")`; never guess. Research by hotkey, build with the mouse. (rule from the rondbg skill)
- When you work out a mechanic or a fix, add one terse `symptom -> fix` line to `ronplay.md` (gameplay only; no names, no paths). Mark it `!` only when the person says outright that you did something wrong, or the game shows a failure.

## Starting (only when the person asks; the window's Start does the same)
- Random match: `start(autostart=true, switches=["-automation"], unpause=true)`.
- Solo match (no opponent, nothing attacks): `solo=true` instead of `autostart`.
- Conquer the World: `ctw(nation="Americans")`, any nation or Random; about 11 s to the strategic map. Never with `-automation`.
- Options: `set=["PLAYER0_TRIBE=Americans", ...]` (option names in the game's language).
- Steam stays out (the default) except online (skill `rvdbg-online`). Ask before `headless=false` or `loud=true`.
- The reply must say `drawing`. If it says `NOT drawing`, stop and check `status`.
- When the person starts a game from the window you get `THE USER STARTED A NEW BATTLE`, `THE USER STARTED A NEW CTW GAME` or `THE USER RESTARTED THE MATCH`: wait for `status`, then play.

## Play at once (rules from the rondbg skill)
- Begin with `state` and `panel`, then play: gather, build, research. Don't wait for an order.
- Keep moving: act every few game seconds. Between steps wait only `wait(frame=<printed frame + 45 to 75>)` (3 to 5 s); never a long wait while something can be done (gather, build, train, research, scout, regroup). Think briefly; pause the game for anything longer, unless the person paused it.
- Move the camera for the person about every 5 s; it needs no picture. `army` orders make the camera follow the units they send. Otherwise `camera(x=, y=)` (tiles) or `camera(unit=ID)` to where the action is: a fight, an alert, what you just built or sent. `camera(follow="army")` watches the whole army; a manual `camera` pauses the follow until the next `army` order.
- Never end on a setback: a lost battle, a stall, or a refused or failed command is not the end. `reply` one line about it, try another route (`modal` then `modal(press=...)`, `key(key="f10")`), and keep listening. In Conquer the World a lost battle only returns you to the strategic map.

## Read the game, don't look at it
- `state`: frame and game time, paused or playing, a modal window, and each player's age, treasury, income, cities, military units and Library lines. In Conquer the World also the campaign: round, age, your territories, stances.
- `panel`: interface mode (normal play, build menu ...), the selection, and every command button with its click point (dimmed = unavailable or unaffordable). Its points are wrong on the Library tech grid and on military buildings with "Units" headings: see `ronplay.md`.
- `units`: every unit as text (type, tile, id, hurt). `units(enemies=true)` adds every other player, seen or not: knowledge a player would not have, so say so when you use it.
- `tile`: one map tile as text: land or water, whose territory, which city and whether inside its radius, what stands on it, free or not. `tile(x=, y=, build="Farm")` says whether that building can go there and the game's reason when not (`BLOCKED_OUTSIDE_RADIUS`, `BLOCKED_WATER` ...), the same check as the placement ghost; `px`/`py` ask about a screen point, no position the virtual cursor. It reads the whole map, seen or not: say so when it tells you something you have not seen.
- `modal`: the window that holds the input (a menu, dialog, pop-up, Battle Objectives, a battle's end), with its buttons' text and click points. `modal(press="OK")` clicks one by number, name or text and says which window is next. A one-button pop-up is one call. After a resign or a defeat with no window ("Game Over. Press F10 for menu."): `key(key="f10")`, then `modal`.
- `log`, and `eval` for read-only script functions such as `eval(expr="population(1)")`.

## Looking
- `look` makes a picture after the call. A reply that starts with `OLD PICTURE` is stale: don't act on it.
- Tokens follow pixels, about width x height / 750: the whole 1920x1080 ~1,850; `width=960` ~690; `width=640` ~310; `zoom="play", width=960` (the map above the bottom panel) ~570; `zoom="minimap"` ~90; a 260x120 crop ~40. Crop to the part (`zoom` = minimap, commands, selection, resources, top, play, or "x,y,w,h"), then shrink (`width`); the reply says how to turn a point back into game pixels. Full width only for small text and numbers.
- Coordinates are game client pixels: 1920x1080 unless the start set `size`.
- The `ron-eyes` agent takes one small picture and answers your question in under 80 words with click points, so the picture never enters your context. Use it to find your way; look yourself only for exact pixels.

## Acting
| Action | Call |
|---|---|
| Click: left selects and presses, right orders | `click(x=, y=, button="left", double=false)` |
| Place several buildings (after the build key) | `click(x=, y=, shift=true)` per spot |
| Hover for a tooltip | `move(x=, y=)` |
| Box-select, drag | `drag(x1=, y1=, x2=, y2=)` |
| Wheel | `wheel(x=, y=, delta=)` |
| A key, with modifiers or a hold | `key(key="e", ctrl=false, shift=false, alt=false, hold_ms=0)` |
| The key of a hotkey row | `key(command="ROW")` |
| Chat and name boxes (characters only; a newline presses Enter) | `type(text="...")` |
| Army orders by tile: move, attack-to, patrol, explore | `army(order="move", x=, y=)` |
| Wait for a frame, a playing match or the menu | `wait(frame=N)`, `wait(playing=true)`, `wait(menu=true)` |

- Never send dependent inputs in parallel: one after another.
- Each input reports the frame, a modal window, and what changed: interface mode, selection, placement, or `THE CAMERA MOVED` (points from your last picture are now wrong: look again).
- "no change seen" after a left click usually means a map click hit nothing; some button clicks that worked print it too.
- Build-menu keys work only with the build menu open (Citizen selected, then `b`). `key(command=...)` refuses a row outside its menu instead of pressing the wrong command.
- In a match a key is refused while a window holds the input: press the window's button with `modal(press=...)`, or `force=true`.
- Let the game react before judging: `wait(frame=<printed frame + 15>)` (one game second), then read again.
- `army` and script functions through `eval` with `allow_sim=true` (`train_unit_with_cost`, `research_tech_with_cost`, `place_building_with_cost`, `unit_stance_order`, `unit_garrison_order`; `atlas` finds more) mark the run altered; ask the person before `eval` with `allow_sim`.

## Pausing
`pause`, read and queue actions (clicks, keys, selection, menus and the camera work while paused; orders run on `resume`), then `resume`; or `step(frames=15)`, one game second at a time. Keep pauses short while the person watches. A match the person paused is theirs: leave it paused.

## Conquer the World
`state` shows the campaign each turn; read it instead of looking. Battles start paused behind Battle Objectives: `modal(press="Begin")`, then `resume`. A battle's end: `modal(press="QUIT_CTW")`, then the news pop-up `modal(press="ok")`. Details and click points: `ronplay.md`, section `ctw`.

## Long matches: the ron-player agent
Every `state`, `panel`, picture and wake-up stays in your context. For a match that will run long (the person watches it or plays against it), hand play to the `ron-player` agent; play a short check of a few inputs yourself.
1. Stop your background `inbox --wait` first: it would take the person's messages away from the player.
2. Start `ron-player` in the background with a brief: what was started (match or campaign, our nation, stock or RON Revived), what the person asked for this run, and what to watch for.
3. Hands off while it runs: no rvdbg tool and no `rvdbg.cmd` at all, since every reply takes the person's unread messages. Pass on what the person tells you here if you can message the running agent; otherwise ask them to write it in the Talk box.
4. When it ends, start the background `./rvdbg.cmd inbox --wait 3600` again, then act on its report: it handed over a request -> do it, then start a new player if the game is still on; it stopped with the game still running (an error, a full context) -> a new player with "continue the running match"; the person ended the game -> start nothing unless asked.
