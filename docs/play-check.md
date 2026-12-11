# The play check (0.7.15)

User, 2026-12-10: "it still doesn't seem to take a lot of the play rules into regard. It wasn't sending out
merchants, it wasn't building unit production buildings outside of city boundaries, it wasn't keeping resource
production within city boundaries, etc etc. I think we may need a new tool that goes through a set of gameplay
rules and delivers them to the agent to be checked/followed every 2 minutes or so."

The rules were in `agent/ronplay.md` all along; the agent read them once at the start of a match and then lost them
under everything else. The engine now checks the rules it can check against the running match, and hands the agent
what is broken, by name, every 2 game minutes. Approach chosen by the user: engine checks, not a plain list.

## What the agent gets

Every 2 game minutes of a match the agent plays (2:00, 4:00, ...), its next reply carries a block like this:

```
PLAY CHECK at 4:00 (every 2 game minutes; playcheck shows it all): 2 rules broken:
- C1 Barracks #2014 at (55, 48) stands inside Delhi's circle (radius 20): build the next one just outside, e.g.
  order build --type "Barracks" 73 41 --ids CITIZENS (tile 73 41 --build "Barracks" checks the spot)
- C3 1 rare resource in your territory with no Merchant: Silk (60, 61); 0 Merchants. by mouse (Hybrid: --why):
  Market #2040 selected -> its gather button -> right-click the resource, then train a Merchant; ...
- remember R3: one of each building in every city (cities lists what each lacks); ...
- remember R4: after each age-up press the upgrades at every building: ...
```

When nothing is broken the block says the checked rules hold and still gives two reminders. The `playcheck` tool
(MCP and CLI) gives the whole check at any time: every checked rule, holding or broken, then every reminder.

## The checked rules

| Id | Rule | Broken when |
|---|---|---|
| C1 | unit-production buildings outside the city circles | a Barracks, Stable, Siege Factory, Factory, Auto Plant, Airbase or Missile Silo stands with its centre inside one of your cities' circles (vector_dist, as the game measures it). Docks are left out: they need the coast |
| C2 | camps, mines and farms in a city | a Woodcutter's Camp, Mine or Farm belongs to no city (BuildData::city is -1) |
| C3 | Merchants on rare resources | a rare resource in your territory (goods types 7 to 0x31, not on water; an oil patch is a goods object too, and Fish and Whales are fishing boats' work) has no Merchant of yours within 3 tiles. The fix depends on what you have (no Market, a Market still building) and on the Play switch (Wire: ask the person; Hybrid and LMH: the mouse route) |
| C4 | no idle Citizens | any Citizen is idle (the same test as `units --idle`) |
| C5 | Caravans between cities | you have two or more cities, a finished Market and no Caravan |

C1 and C2 name each building once a match: a building cannot be moved, so the lesson is the next one. Later blocks
only count them ("and 1 misplaced building named before"). C3, C4 and C5 come back in every block while they last.

Why C2 uses the building's city and not its distance: the game decides a building's city once, when it is laid,
and only where every tile of its footprint is inside a city's circle (BuildTypeData::get_town). A camp that
sticks out by one tile has no city. And a gathering building takes its bonus from its own city:
BuildData::calc_gather passes BuildData::city (+0x72) to BuildTypeData::calc_gather, which multiplies by that city's
CityData::enhancer_amount, the Granary, Lumber Mill and Smelter bonus City::calc_gather sets. With no city the
bonus is never applied (Atlas players.html, "Which city a tile belongs to").

## The reminders

Rules the engine cannot check come two at a time, in turn: spend instead of banking (R1), research order after an
age-up (R2), one of each building per city (R3), the upgrades after each age-up (R4), Universities full of Scholars
(R5), Military research before the population cap and more cities when Civic allows (R6), a Lumber Mill, Smelter
and Granary where they help (R7), Caravans at the maximum (R8), a Senate (R9). They are short forms of lines in
`agent/ronplay.md`.

## The switches

- **Matrix Vision off**: your own buildings, units and cities are always yours to read; rare resources count only
  on explored ground (one sight job), as `tile` shows them.
- **Play-by-LMH with Matrix Vision off** refuses every read, so the block has the reminders only.
- **The person plays** (a You game): no block.
- The tool is `playcheck` in the reads row of the mode table (filtered with Matrix Vision off, refused on LMH with
  it off).

## How it is built

- `devtools/rondbg/playcheck.py`: the rules, the reminders, `checks(world)` (pure), `Tracker` (when the next block
  is due, the buildings already named, the next reminder) and the text.
- `devtools/rondbg/playcheckops.py`: `PlayCheckOps` (a Daemon mixin) reads the world (`_site_world` for the
  cities, `_own_buildings` with BuildData::city, `_units_of`, `_idle_flags`, `tiles.goods_list` for the rare
  resources with their block's owner and the tile's water bit), serves `op_playcheck`, and makes the block in
  `_play_check_lines`, which `Daemon.handle` adds to every agent reply after the board digest. One block per due
  time (a lock); a failed read waits a whole period.
- The reads cost a few memory reads, the tile job for the cities, one idle job and, with Matrix Vision off, one
  sight job: once every 2 game minutes.

## Not done

- How many Caravans the HUD allows (n/max) is not read, so C5 only catches none at all; R8 reminds the rest.
- Missing buildings per city (`cities`) are not checked: that needs the build menu read, a heavier job.
- Research progress and spending are reminders only.
