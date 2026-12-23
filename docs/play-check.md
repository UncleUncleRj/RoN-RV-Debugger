# The play check (0.7.15; 0.7.16: in the viewer, answered, the Caravan maximum; 0.7.18: from 1:00)

User, 2026-12-10: "it still doesn't seem to take a lot of the play rules into regard. It wasn't sending out
merchants, it wasn't building unit production buildings outside of city boundaries, it wasn't keeping resource
production within city boundaries, etc etc. I think we may need a new tool that goes through a set of gameplay
rules and delivers them to the agent to be checked/followed every 2 minutes or so."

The rules were in `agent/ronplay.md` all along; the agent read them once at the start of a match and then lost them
under everything else. The engine now checks the rules it can check against the running match, and hands the agent
what is broken, by name, every 2 game minutes. Approach chosen by the user: engine checks, not a plain list.
The first check comes at 1:00 game time, then 3:00, 5:00 ... (user, 2026-12-10: "instead of sending the
first notice to the agent at 2 mins then again at 4, we should start the cycle at 1, then 3 etc.").

## What the agent gets

At 1:00 game time and every 2 game minutes after (3:00, 5:00, ...) of a match the agent plays, its next reply
carries a block like this. The times are fixed: a block that comes late (the first reply after 3:00 came at 3:40)
does not push the next one back from 5:00.

```
PLAY CHECK at 3:00 (every 2 game minutes; playcheck shows it all): 2 rules broken. Answer it in the viewer
  first, in one line (reply --check "what you will do"; the person watches for it), then fix each:
- C1 Barracks #2014 at (55, 48) stands inside Delhi's circle (radius 20): build the next one just outside, e.g.
  order build --type "Barracks" 73 41 --ids CITIZENS (tile 73 41 --build "Barracks" checks the spot)
- C3 1 rare resource in your territory with no Merchant: Silk (60, 61); 0 Merchants. Send an idle Merchant
  (units.roster({job: "idle"}) lists them): order.order({verb: "move", ids: "ID", x: 60, y: 61}); it sets itself up there.
  None idle: set the rule `merchants`, or train one at Market #2040
- remember R3: one of each building in every city (cities lists what each lacks); ...
- remember R4: after each age-up press the upgrades at every building: ...
```

When nothing is broken the block says the checked rules hold and still gives two reminders. The `playcheck` tool
(MCP and CLI) gives the whole check at any time: every checked rule, holding or broken, then every reminder.

## In the viewer, and the agent's answer (0.7.16)

User, 2026-12-10, after the first match with 0.7.15: "I didn't see any specific replies at 2 or 4 minutes." The logs
of that match (Spanish, a Random Quick Match to 15:00) showed all seven blocks reached the playing agent on time
(2:00, 4:02, 6:03, 8:11, 10:24, 12:42, 14:42). It acted on some (idle Citizens to work at 4:02, two Caravans at
8:11), never sent a Merchant to the Sulphur C3 named in every block, and never said a word about any block in the
viewer: the block went only into its tool replies, so the person saw nothing.

- **The engine posts each block to the feed** itself (a `play_check` action from source `engine`;
  `ui/js/viewer-app/messages.js` `addCheck`): "Play check" with each broken rule in a short form ("Sulphur with no Merchant", "3 idle Citizens",
  "Barracks #2016 stands inside Madrid's circle"), or "The checked rules hold".
- **A block that names broken rules waits for the agent's answer**: one line, `reply(text, check=true)` (CLI
  `reply "..." --check`), shown as "Agent on the play check at 4:02". Until then each of its replies ends with
  `Please answer the play check at 4:02 ...`, as an unanswered message does; the next block, the end of the match
  or another match drops the ask. The check's entry in the feed says "Waiting for the agent's answer", then
  "Answered", in the messages' own states. `--check` answers no message unless `--to` names it.
- The agent's rules (rules/play.md rule 11, the rvdbg-play skill, the ron-player agent) say to answer first, then
  fix each rule, C3's Merchants by a `move` order to the resource's tile.

## The checked rules

| Id | Rule | Broken when |
|---|---|---|
| C1 | unit-production buildings outside the city circles | a Barracks, Stable, Siege Factory, Factory, Auto Plant, Airbase or Missile Silo stands with its centre inside one of your cities' circles (vector_dist, as the game measures it). Docks are left out: they need the coast |
| C2 | camps, mines and farms in a city | a Woodcutter's Camp, Mine or Farm belongs to no city (BuildData::city is -1) |
| C3 | Merchants on rare resources | a rare resource in your territory (goods types 7 to 0x31, not on water; an oil patch is a goods object too, and Fish and Whales are fishing boats' work) has no Merchant of yours within 3 tiles. The fix: a `move` order sends an idle Merchant to the resource's tile, where it sets itself up; with none idle, the rule `merchants` or one trained at a Market (build or finish it first). On LMH, which has no orders, a right-click on the resource sends it |
| C4 | no idle Citizens | any Citizen is idle (the same test as `units --idle`) |
| C5 | Caravans at the maximum | your Caravans are fewer than the HUD's maximum (n/max) and a Market is finished, or more than that maximum (0.7.16; before, only none at all with two cities) |

C1 and C2 name each building once a match: a building cannot be moved, so the lesson is the next one. Later blocks
only count them ("and 1 misplaced building named before"). C3, C4 and C5 come back in every block while they last.

Why C5 reads the HUD's maximum (user, 2026-12-10, in the same match: "You've built 3 caravans but can only have a
maximum of 1 right now. Keep an eye on your caravan limit"): LeaderData::get_caravan_limit asked with its second
argument set caps the limit at the pairs of your cities, n(n - 1)/2, and that is the HUD's max. The build queue and
Build::finished ask without it, so a Market goes on training Caravans past the HUD's max while you have few cities
(Atlas trade-and-transport.html, "How many caravans"). The script function max_caravan_routes also asks without it,
so the check calls the function itself (one `call` job, thiscall on your LeaderData, argument 1), and when that read
fails it falls back to the plain case (no Caravan with two cities: train one, then only while the HUD shows room).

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

## While a plan runs

The agent sends standing orders (docs/standing-orders.md) and sleeps, so the plan's runner makes the check at the
same times. A check with something broken wakes the agent within seconds, as one line in its report; the feed and the
answer are as above, and replies carry no block of their own meanwhile. Without a plan, or when the switches bar the
plan from giving orders, the block comes on the replies as before.

A rule at work deals with its part, which the check then leaves out. A rule that is stuck or switched off, or orders
that are held, leave it in. `game.playcheck()` always shows everything.

| Rule of the plan | Left out |
|---|---|
| `buildings` | C1, R3, R7 |
| `work` | C2, C4 |
| `merchants` | C3 |
| `caravans` | C5, R8 |
| `research` | R2 |
| `upgrades` | R4 |
| `scholars` | R5 |

R1 (spend), R6 (which asks for new cities too) and R9 (a government is the agent's choice) stay.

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
  time (a lock); a failed read waits a whole period. `_caravan_max` reads the HUD's Caravan maximum;
  `_play_check_feed` records the block for the viewer; `_play_check_remind` adds the answer reminder after the
  message reminders; `_play_check_answer` serves `reply --check` (`Daemon.op_reply`).
- The reads cost a few memory reads, the tile job for the cities, one idle job and, with Matrix Vision off, one
  sight job: once every 2 game minutes.

## Not done

- 0.7.17: C3 and C5 count the armed kinds (Armed Caravan 0x3C, Armed Merchant 0x3E) and the Fur Trapper (0x190), a
  nation's Merchant: a Dutch match (app run 2026-12-10-007) got "Caravans 0 of a maximum 4" with four Armed
  Caravans out. The maximum's read was checked live: 0 with one city.
- Whether Caravans past the HUD's maximum still earn is not known; C5 says to train no more, as the user taught.
- Caravans already queued at a Market are not counted: C5's text says to count them.
- Missing buildings per city (`cities`) are not checked: that needs the build menu read, a heavier job.
- Research progress and spending are reminders only.
