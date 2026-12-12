# The board: what is where, always in front of the agent

Design, 2026-12-09. Status: approved by the person ("make it so", 2026-12-09); built in 0.7.6; plan in `archive/plans/2026-12-09-board.md`.

## Why

In run 2026-12-09-012 (Conquer the World, Hybrid, Matrix Vision on) the agent sent its whole army with
`attack-to` at an enemy city and lost its cavalry to a Tower and Drone Swarms. The person's lesson ("stay at
the city centre, avoid its towers and forts") was in `ronplay.md`; the agent never called `seen`, so it never
knew where the towers stood. The person: "if the agent has matrix vision and especially play by wire (or
hybrid) it should constantly keep in memory of what is where. Maybe we need a new tool keep a literal matrix
of details of everything happening on the board (the battle field) during a match."

The engine already reads every object live on each call (`units`, `seen`, `tile`); nothing is lost. What is
missing is the agent having the picture in front of it when it decides: a model knows only what its replies
carry. So the board has two parts (the person chose both): a **push** part that reaches the agent with every
reply without being asked, and a **pull** part, a full map on demand.

## Goals

- The agent never walks into what it could have known: towers, forts and cities in reach of its army, an
  enemy army closing in, a newly found defence.
- A literal map of the battlefield in text, with a key of what is where and what changed.
- Few tokens: the push part says nothing when nothing matters.

## Non-goals

- No new picture, no viewer panel (a later version may draw the board in the window).
- No path planning: the engine warns; the agent decides the way round.
- Not the Conquer the World strategic map (`campaign` covers it).

## Anti-goals (a failure even if it works)

- Breaking Matrix Vision off: the board must never show what the player could not know.
- Noise: a digest that repeats the same lines every reply until the agent ignores it.
- Refusing orders on strategy: the switches decide what is refused, not the board.
- Slowing every reply: the push part must not make each call wait on a full scan.

## Constraints

- The switches (`rules.py`): the board and its digest follow `seen`'s row: allowed on Wire and Hybrid with
  either Matrix Vision; on LMH only with Matrix Vision on; refused on LMH with Matrix Vision off during a match.
  Multiplayer: as `seen` (reads are allowed; with Matrix Vision off, the In sight filter).
- Matrix Vision off: what `seen` shows now (`sight.check_all`, the game's own sight tests), plus what the
  player saw before (below). Matrix Vision on: everything, the lines the player would not see marked
  `[engine]`, as `seen` does.
- Reads are Python memory reads over the Frida RPC (`units.player_units` / `player_buildings`, a few reads per
  object). A full scan of hundreds of objects is too slow to run inside every reply.
- Map width: 4W tiles, W from 40 (Tiny) to 100 (Big Huge) (Atlas objects.html, "Map size"); run 012's map was
  about 200 tiles across.
- Shooting buildings: the rules file gives Small City, Tower and Fort `<RANGE>0-10rng` (attack 8, 12, 18);
  the type holds the maximum at `+0x1FC`; the game's range with bonuses is the virtual `+0x130` (Atlas
  combat.html, "Range circles").
- The game keeps eight per-player danger grids (`GameDaemon::calc_danger`, every 200th tick, W²/4 cells;
  Atlas game-loop.html): coarse, but the game's own idea of danger; optional input (left to the builder).
- Engine house rules: CRLF, unit tests per module (`devtools/rondbg/tests`), agent pack test caps
  (`agent/CLAUDE.md` under 8 KB), bump the version for each build handed over.

## Approaches

| | What | Trade-off |
|---|---|---|
| A. Pull only | a `board` tool: map, key, changes | rich, but one more tool the agent can forget to call, which is how `seen` was skipped |
| B. Push only | a short digest on every reply; orders warn | cannot be missed; no full picture for planning; every reply a little longer |
| **C. Both (chosen)** | B always on, A for planning | the most work; the two share one board, so the cost is mostly once |

The person picked C (2026-12-09). For the forces, three containers were weighed: clusters by distance (no
memory of which units have which task), the game's own Ctrl+number groups (the person would see them in the
game, but storing one is a new player command: 0x22, `CommandManager::issue_hotkey` `0x00941FD0`, Atlas
hotkeys.html), and the engine's named groups, which the agent already has (`group`, `@NAME`). The person chose
the named groups (2026-12-09: "if the debugger already has control groups, then we can use those"); the
game's Ctrl+number groups stay a possible later addition.

## Design

### 1. The board (engine)

One snapshot of the match, kept by the engine:

- every live object of every player: owner, id, type, unit or building, military or not, tile, hp and max hp;
- for each building that shoots: its reach in tiles (see "left to the builder" for which range);
- groups: each player's military units clustered by distance (a group = units within a few tiles of each
  other), with count, centre tile and types; generals and Supply Wagons named on their own;
- **your forces are the agent's named groups** (the engine's `group` tool, `@NAME`; section 1b). The person,
  2026-12-09: "'Your army' is whatever force you're currently attacking with. You may be attacking two different
  cities at once with two different armies of two different sizes"; "Generally an agent creates a force for a
  task - they can assign a control group per task, and as they produce more units for that task they can add
  those forces to that group. If they want to move another army (different control group) to reinforce, should
  keep it easier to manipulate with these control group containers." Each named group with living units is a
  force, shown by its name (`@attack-blue`), its members, centre and types, and the last order it was given
  (`@attack-blue: attack Small City 2:2031`). Your military units in no group are `your other units`, clustered by distance.
  The camera follow is not changed: it follows the units of the last order (0.7.4).

Kept by a background scanner while a match plays and the agent plays it (my call: every 3 s of wall time, and
at once after each order and on each `board` call), so a reply never waits on a full scan; the digest reads the
last snapshot. The scanner stops with the match and when the board is refused by the switches, and never runs
while the person plays (You play: `board` still answers when asked, one scan per call). Online it runs only if
one scan's time on the game thread (the sight job, any range calls) measures under 5 ms; otherwise online the
board scans only when `board` is called and the digest is off (my call: a hitch on one machine holds up every
player). The state is per daemon, like `GAME NOTICE` lines: whichever caller asks first gets a one-time line.

**Matrix Vision off, the player's memory (my call):** a person remembers what they saw. Enemy buildings once
seen stay on the board until the player sees them gone, marked `last seen mm:ss`; enemy units seen within the
last 60 s of game time stay as `last seen` at their last tile. Nothing the player never saw is ever on it.
Matrix Vision on needs no memory: the game is the memory.

### 1b. Named groups: the agent's containers

The agent keeps its forces as a person keeps control groups: one group per task, new units added to it as they
come out, a whole group sent to reinforce another. The engine already has the containers (`group`, groupops.py):
`group NAME --ids ...` saves or replaces a group, `group NAME --drop` removes it, `group` alone lists them, and
`@NAME` stands for a group's units wherever ids are taken (`order`, `army`, `options`, `camera`). They are kept
per match, by the engine only (not the game's Ctrl+number groups), and `group` runs in every Play mode.

What they gain:

- **Names, the person's scheme (2026-12-09):** a group starts with a name for its make-up and a number,
  `@infantry-1`, `@cavalry-1`, `@support-1`, `@artillery-1`, `@mixed-army-1`, `@mixed-navy-1`, the number raised
  when there is more than one; when the agent gives it a task it is renamed for the task, `@defend-city`,
  `@attack-blue`, `@reinforce-cavalry-3`. The make-up word follows the game's own rule for naming control groups
  (`HotKeyGroupOut::update_name`, `0x007152F0`; Atlas hotkeys.html, "Group names and upkeep"): the unit category
  most members share (`CAT` in unitrules.xml, type `+0x14`) gives infantry, cavalry, armor, artillery, support,
  a ship category gives mixed-navy, aircraft give air, and the game's mixed groups give mixed-army ("Army") or
  mixed-expedition ("Expeditionary Force", land units with a ship). Armor, air and mixed-expedition are the
  game's words the person's list did not name (my call to add them).
- `group --ids ...` with no name saves a new group under its make-up name with the next free number
  (`group infantry-2: 6 units`), so the scheme needs no counting by the agent. A name the agent gives is kept.
  Names never change by themselves: a group that gains other units keeps its name (the list shows its make-up).
- `group NAME --rename NEW` renames a group (`group infantry-2 --rename defend-city`).
- A unit is in one group at a time (my call, so the board never counts a unit twice): `group NAME --add --ids
  ...` adds units and takes them out of their old groups, and a group left empty is removed. So merging is an
  add: `group attack-blue --add --ids @reinforce-cavalry-3` folds the reinforcements in when they arrive.
- Task names hold letters, digits and `-` only. The person wrote `@reinforce-@calvary-3`; my call is
  `@reinforce-cavalry-3`, because a second `@` inside a name would read as another group, and the name would go
  stale anyway once `@cavalry-3` is renamed for its own task.
- Dead units leave: `@NAME` gives the group's living units only, and `group` drops the dead from the group
  (saying how many were lost since the last list).
- `group` alone lists each group as the board's key shows it: name, living members by type, centre tile, the
  last order and its destination.
- The engine remembers each group's last order (from `order` or `army` whose ids are one `@NAME`) for the
  board's key and the list; the game itself keeps no task per group.

### 2. `board` (pull)

`board` (MCP and CLI), arguments: `around` (a group `@NAME`, a unit or building id, or `x,y`),
`radius` (tiles).

- With no `around`: the whole map scaled to at most 48 columns (about 1 character per 4 to 5 tiles on a
  200-tile map). With `around`: 1 character per tile, at most 48 x 48.
- One character per cell, the most important thing in it (my order): your groups (each by its number in the key), enemy soldiers, enemy
  defence building, enemy city, your city or building, enemy civilian or other building, inside an enemy
  defence's reach (shaded), explored ground, unexplored (Matrix Vision off only).
- A key under the map (at most 25 lines): cities, defence buildings with reach, armies (count, types, centre),
  generals and Supply Wagons; your groups, each with its last order and destination; each enemy entry with owner,
  id, tile, hp when hurt, and its distance from the nearest of your forces (named).
- `changes since your last board`: new sightings, buildings gone, groups that moved more than a few tiles.
- Size: about 2,500 characters by default.

A sketch (around @attack-blue, radius 12; legend in the reply):

```
board around @attack-blue (105,94), 1 char = 1 tile; you: 1 2 your groups (key), a other units, C city; enemy: S soldiers, T tower, F fort,
X city centre, c civilians, b building, : in reach of an enemy defence
  ...........:::::::::....
  ..........::::T::::::...
  ...111....:::::::::X:::.
  ...111.....::::::::::::.
  ..........SSS:::::::::..
key: T Tower 2:2010 (101,98) reach 10, 9 tiles from @attack-blue | X Small City 2:2000 (100,100)
     S 4 Drone Swarm around (99,103), 11 tiles from @attack-blue | 1 @attack-blue: 17 (6 Slingers, 6
     Bowmen, 4 Horse Archer, 1 ...), attack-to (104,100) | 2 @infantry-2 (off the map shown): 8 Hoplites, at
     your Barracks 2004 (40,145)
changes since 0:54 ago: spotted Tower 2:2010; your Light Horse x4 lost
```

### 3. The digest (push)

During a match, every reply to the agent (the same sources and place as `GAME NOTICE` lines) may carry up to
3 `BOARD:` lines, only when one of these holds:

1. **In reach:** one of your groups (or a cluster of your other units) is inside, or within 3 tiles of, an
   enemy defence building's reach: `BOARD: @attack-blue (12 units around (105,94)) is inside the reach of Tower
   2:2010 (101,98), reach 10`.
2. **Closing in:** an enemy group of soldiers within 15 tiles of one of your groups or cities, nearer than at
   the last digest: `BOARD: 8 enemy soldiers (Hoplites, Slingers) around (90,80), 12 tiles from your city 2000`.
3. **Found:** an enemy city or defence building the player sees for the first time (the game's sight test,
   with either Matrix Vision). With Matrix Vision on, the first scan of a match (or of a daemon that attaches
   mid-match) instead gives one summary line, `BOARD: enemy defences: 2 cities, 3 Towers, 1 Fort (board shows
   where)`, and later "Found" lines cover what the player first sees after that.
4. **Ungrouped:** soldiers of yours in no group for more than 30 s of game time (new recruits, survivors of
   a dropped group): `BOARD: 6 soldiers in no group (4 Hoplites at your Barracks 2004, 2 Slingers ...):
   group --ids ... makes @infantry-N, or group NAME --add --ids ...`. Not when you have no group at all yet (the
   match's first minute).

A line repeats only when its key changes or after 60 s of game time (my call on the key, so a moving group
does not come back every scan): the rule, the group or building it names (by id), the unit count rounded to
the nearest 5, in reach or not, and the distance band (more than 15, 10 to 15, 5 to 10, under 5 tiles). Tiles
and exact distances are shown but are not part of the key. A calm board says nothing. The digest reads the last
snapshot only (no scan inside a reply).

### 4. Order warnings

`order` and `army` with move, attack-to, patrol, advance, or attack on a target, for military units: the
engine checks the straight line from the ordered units' centre to the destination against each enemy
defence's reach (the target building itself excepted). If it crosses, the order is **sent as asked** and the
reply adds one line:
`WARNING: the way from (130,70) to (104,100) passes through the reach of Tower 2:2010 (101,98), reach 10;
board around=104,100 shows the ground`.
The line is straight, not the game's path; the warning says "the way" and stays a warning (my call: never a
refusal, anti-goal above).

### 5. Agent instructions

- `ron-player.md`: `BOARD:` and `WARNING:` lines are the engine's view of the battlefield: act on them before
  the next order; before planning an attack, `board(around=<target>)`. Keep the army in named groups as a
  person keeps control groups: new soldiers grouped by make-up (`group --ids ...` names them
  `@infantry-2`), a group renamed for its task when it gets one (`--rename attack-blue`), more soldiers added to
  a task's group as they come out (the `BOARD: ... in no group` line names them), reinforcements sent as a whole
  group and folded in on arrival (`--add --ids @reinforce-cavalry-3`), orders by `@NAME`.
- `rvdbg-play` SKILL tool table and `rules/play.md` switch tables gain `board`; `agent/CLAUDE.md`'s tool table
  gains `board` (it is 7,955 bytes against the 8,000 cap: trim a word elsewhere if needed); `ronplay.md`'s city-attack line points at `board` instead of `seen`.
- The MCP descriptions of `board`, `order`, `army` name the warning and the digest; `group`'s names `--add`.

## Testing

- Unit tests with fake objects: the scaled and the around grid (scale, cell priority, legend, the 48-column
  cap), clustering, the reach shading, the segment-against-circle check, digest rules and repeats, Matrix Vision
  off memory (seen now, remembered building, unit forgotten after 60 s, never-seen object absent), the switch
  rows (`rules.py`), the scanner's start and stop; `group --add` (moving units, removing the emptied group), `--rename`, the make-up names against the game's
  rule (mixed groups, ships, the next free number), the dead leaving a group, the last order kept.
- Agent pack test for the instruction files.
- Live: one battle, checked by the person (as for the camera follow).

## Left to the builder

- Which range: the game's range with bonuses (virtual `+0x130`, through a job) if one call per shooting building
  per scan is affordable; else the type's `+0x1FC` plus 2 tiles, said so in the key (`reach 10+`).
- Cluster distance, scan period (3 s suggested), the characters, the key's order, CLI flag names, and whether the
  game's danger grid is shown.
- Module layout (a `board.py` beside `units.py`/`sight.py`, ops in `boardops.py`, the digest hook in `daemon.handle`
  where `GAME NOTICE` lines are added).
