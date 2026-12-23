# ronplay: RoN play tips (agent's own, terse)
Read before a match. Mid-game: action failed / did nothing / stuck -> search here first: `api_reference({find: "word"})`, or grep.
Add a line the moment a fix works: `plan({lesson: "symptom -> fix"})`, or the Edit tool (a shell append asks permission and stops the match). Format: `symptom -> fix`. Tags: `!`=my mistake once, `?`=unproven, `(user)`=the person said it.
User msgs = orders/preferences, not corrections; `!` only when user says "wrong" or game shows a failure.
User msgs starting `learn` / `correction` / `remember` / `from now on` = lessons: write each under `## the person's lessons` at once.
Gameplay only (no engine internals). One line each; edit a line rather than add a twin. A tip serves every Play position: no Wire/Hybrid/LMH tags.
`(web)` = from strategy guides, unproven here: a match that confirms one drops its `?`; one that fails gets `!`.
Every hotkey, by what must be selected: ronkeys.md (beside this file). Look a key up there, never guess.
Commands are in CLI form (`order attack --ids 31 --target 2:15`, `key . --shift`): in a run_code program each is the API function of that name, the options as fields (`order.order({verb: "attack", ids: "31", target: "2:15"})`, `input.key({key: ".", shift: true})`, `input.modal({press: "ok"})`, `game.events({wait: 8})`; api_reference names each one's namespace); `look` and `reply` are tools.
Pixel points are for the stock interface at 1920x1080. RON Revived's interface settings move things (revived.md): find buttons with `panel`, `modal` or a zoomed `look`.

## start
- ! match frozen at 0:00, or input and orders do nothing -> it is paused (`state` line 1, HUD "PAUSED"): `resume`; a fresh match: `--unpause` or console `go`
- plan while time stops -> `pause`: clicks, keys and selection still work, orders run on `resume`. ! The person watching sees a long pause as a stall -> keep pauses short, `resume` before long thinking
- ! `key esc` with nothing to cancel opens the Game Menu, which pauses the game -> press Esc only while placing; close the menu with Return to Game (958,435)
- minimap almost black early -> unexplored shroud, not a bug; `look --zoom minimap`
- first 10 s of every match: Scout on auto-explore (Scout selected: button (32,1015) or Ctrl+E) (user)
- ? auto-explore keeps circling home -> Shift-queue Scout waypoints on the minimap: 2 toward the enemy, 4-6 around home (web)
- ? find the enemy base before ~10:00: after that its towers and forts kill a Scout on sight (web)
- city's gather point, so new Citizens walk straight out to work -> city selected: woodcutter gather (95,1015), farm (32,1015) or mine (158,1015)
- opening that worked: Citizens nonstop (endless queue), Science 1 early (Americans: 120 timber + 50 wealth), Scout on auto-explore, farms + a 2nd Woodcutter's Camp
- after `restart` every `key --command` row says "has no key" (tool) -> press the raw keys from the tooltips (Citizen = V) or click the panel buttons

## wire (Play-by-Wire and Hybrid: orders and events, few pictures)
- the loop -> one `plan` call a turn: your rules and orders in, the next report out; `look` only to check something or when the person asks
- ! a GAME NOTICE at the top of a reply is the game talking to the player -> act on it before the next order. POPULATION LIMIT REACHED -> stop training, research Military at the Library (it raises the cap; the rule `pop-cap` does it); queued orders wait
- ids -> your own units and buildings: `units` (units by type; buildings with `#id`, tile and queue); other players': `seen`; enemy positions without looking: `units --enemies` (it also lists units you cannot see: say so)
- what a building or unit can do now (train, research, upgrades, abilities, Market) -> `options --ids 2013`; press one by its printed name: `order use --ids 2013 --button "upgrade to Elite Pikemen"`
- unit and tech names -> the game's own, as on its buttons and tooltips (upgrades carry the nation's own unit names); never guess one: a refusal names an unknown or unavailable name
- Citizens to work -> `order gather --ids 12 13 --target <your farm, camp or mine>` or `order gather 40 52 --ids 12 13` (a resource tile); idle ones -> `units --idle`, or the City Center's `order use --ids <city id> --button "send idle Citizens to work"`
- build -> `order build --type Farm --city 0 --ids 12` (takes the best spot `sites` finds); `sites Farm --city 0` lists spots, never probe tiles one by one; what each city still lacks, with a spot -> `cities`
- train / research -> `order train --ids <city id> --type Citizen --count 5`; `order research --ids <Library id> --type "<tech>"`; cancel -> `order unqueue --ids <building> --slot 0`
- endless queue (not in a building the rules `citizens`, `scholars` or `army` train in) -> train exactly one first (`--count 1`), then `order use --ids <building> --button endless --on` (`--off` stops it); more bought first -> unqueue them (below)
- army -> `army attack-to X Y` (EVERY military unit, Scouts included) or `order attack --ids 31 32 --target 2:15`; `--queue` adds a waypoint after the current orders; `order rally X Y --ids <building>` sends new units there; pick -> `army ... --type hop --idle`; name a group -> `group front --ids 31 32`, then `--ids @front`
- let time pass -> `plan({})`: an attack, a failed order or a message from the person wakes you; only the message ends a `wait`
- reply "the engine: nothing ..." -> the game dropped the order: read the reason, check `tile --build`, resources and the queue; don't resend blindly
- `refused by Matrix Vision` / `refused by Play-by-Wire` / `refused by Play-by-LMH` -> the person's switch, not a bug: work within it, or ask the person to flip it; never work around it
- Hybrid: no order or engine press for the step, or the order's reply says the game did nothing -> the mouse or keys, with `--why "<reason>"`; Wire refuses them in a match -> tell the person Hybrid would let them help
- attack refused "not at war" -> the match is at peace (peace rules): build up; attack-move later, or wait for war
- `order attack` says "not in sight" / "nothing there that you can see" -> scout first, or attack-move to the tile (`order attack X Y --ids ...`, `army attack-to X Y`)
- ! `--ids` before x y ate the tile numbers as ids -> x y first (`order move 40 50 --ids 1 2`), or end the ids with `--` (`--ids 1 2 -- 40 50`)
- `train` with type Citizen refused ("#2000 does not make Citizen", seen in a Gunpowder start as Koreans) -> `order use --ids <city id> --button "train type 51"` (the name `options` prints), then endless on

## online (multiplayer)
- both players need the same RON Revived version, the same gameplay settings in ron_camera.ini and the same plugins in the same order, else "Out of Sync" on turn 6
- game setup: after a nation change the Ready box stays disabled until `modal --press apply`; then `modal --press ready1`
- a player writes in chat -> read the chat with each look and answer; if asked, say you are an AI agent
- ! chat typed as the countdown ended -> its letters became hotkeys at the start (P paused the match); stop chatting in the last seconds
- end screen: Enter = Quit -> `modal --press` the button you mean (keys are refused while a window holds input)

## keys (row names; `key --command ROW`; unsure -> `keys WORD`, never guess)
- ! guessed FARM WOODCUTTER TRAIN LIBRARY BARRACKS EXPLORE IDLE_PEASANT SELECT_CITY CYCLE_CITY CAPITAL HOME -> none exist
- city selected: train a Citizen -> VILLAGE_PEASANT (V); endless queue -> INFINITE
- ! INFINITE toggles: pressed with the endless queue already on, it turned it off and the city stood idle -> check the queue after it, or press VILLAGE_PEASANT 5 times
- idle Citizens: all of them -> ALL_PEASANT (Shift+.; pressed again with them selected it drops to 1, press once more); one, camera still -> CYCLE_PEASANT_NOZOOM (Ctrl+.). Neither picks working Citizens (0 selected when all work)
- select a city -> CYCLE_VILLAGE_NOZOOM; the Scout -> CYCLE_SCOUT_NOZOOM, then AUTO_EXPLORE (Ctrl+E)
- ! keys that select can move the camera (non-NOZOOM cycle keys, Shift+. at times, Alt+. always) -> old click points are wrong: look again before any map click
- buildings -> BUILD_FARM BUILD_WOODCUTTER BUILD_LIBRARY BUILD_VILLAGE BUILD_BARRACKS BUILD_MINE, only in the build menu (Citizens selected, then `b`); ! the woodcutter key outside the build menu opened Wonders
- place a building -> BUILD_X, then click the map: the mode going "build menu -> normal play" = placed; right-click or Esc cancels. Several of one kind -> the key once, then `click X Y --shift` per spot (Shift keeps placing)
- research by HOTKEY, build with the mouse (user). Library selected: Q age, W military, E civic, R commerce, T science (`key t`; rows LIBRARY_AGE LIBRARY_SCIENCE LIBRARY_CIVIC ...); other buildings: the hotkey in each tooltip
- all military -> ALL_MILITARY (Shift+,); ! pressed twice it cut the selection to one group -> press once, or box-drag the army
- move the camera -> left-click the minimap (stock: x 316..656, y 890..1080; RON Revived folded: top right, `look --zoom minimap` finds it), or scroll: `key down --hold 800` (or right / left / up)

## build
- Farm limit: 5 per city ("Farm limit: 5 per City"; ? Egyptians 7 (web)) -> for more farms, found a new city. ! The HUD farm counter at 3/3 with one city is not the limit (user): build the other 2
- ! sent every Citizen to build the farms (user) -> 1 or 2 Citizens per farm, left there to farm it; the rest go to camps, mines or whatever else is needed
- farm or building preview red next to a city -> the blue diamond there is reserved ground; place on green
- Woodcutter's Camp: one per forest ("Forest already has a Woodcutter's Camp"; groves joined to a forest count as it). ! Kept adding camps to one city (user: "2 is more than enough for one city") -> stop at 2, put the timber and Citizens into the next city
- ! camp and mine spots: a camp claims part of its forest and a mountain takes ONE mine (even a poor one), so a bad spot blocks it for good -> while placing, scan the WHOLE forest or mountain (`move x y` + `look --zoom x-10,y+20,330,70` reads the tooltip only) and take the spot with the highest "+10 each for up to N Citizens", touching the most trees, INSIDE the city circle (red/white ring while placing; only there do the later bonuses count)
- move a badly placed camp -> select it, then disband (284,1055) clicked TWICE (the 1st arms it, the 2nd deletes)
- Lumber Mill (60 food + 40 metal, Science 2): +20% timber from the camps IN ITS CITY -> one in each city with camps (why camps go inside the circle); Smelter = the same for mines; Granary = the same for farms, so none where a city has no farms. A camp, mine or farm with even one tile outside the circle belongs to no city and never gets the bonus (PLAY CHECK C2)
- ? Oil: each Refinery adds about a third more oil, and they stack -> several per oil city (web)
- city spot -> not near another city (white ring while placing), not on a river; a tooltip with only "Cost" = valid. ! City #3 went next to a rare resource (cotton) -> keep building footprints off rare resources; Merchants collect them
- ? 2nd city early: just past your border by a forest (and a mountain), ~100 timber in hand, 2 Citizens sent to it for its first 2 farms (web)
- Small City = 60 food + 60 timber (Ancient); city limit top right (1/1 at start). ! Small City button dimmed = at the city limit -> Civic research (Civic 1 -> 2 cities)
- button does nothing -> `panel`: dimmed = can't afford or not allowed yet
- ! Supply Wagons refused: the Siege Factory was still being built (2 Citizens on it for 3 min; run 2026-12-10-001) -> a building trains and researches nothing until it is finished: put more Citizens on it and train after "building finished"
- ! a Small or Large Town start already has a Library: a 2nd says "Only one allowed per City" -> select the existing one
- ! Barracks dimmed in the build menu -> research Military 1 at the Library first (L selects it, then W)
- military build menu = page 2 (next arrow 221,1055): Barracks (32,935), Stable (95,935), Siege (158,935), Keep (221,935), Dock (32,975), Lookout (221,975)
- ! military buildings (Stable, Barracks) panel has "Units" / "Unit Upgrades" headings, so `panel` points are wrong there -> units row y=955, upgrades row y=1015 (x 32 / 95 / 158); clicks at y=935 / 975 do nothing
- wonder race: a rival builds yours too -> compare the finish times in the report's `wonder race:` line (yours now, yours with more Citizens, the rival's); past about 6 builders each one more adds little
- wonder race: everyone on it (`build` with `target`) only when that changes who wins AND the wonder is worth it (a wonder victory near, or its power needed now) AND no attack is on and nothing urgent is being saved for; afterwards the Citizens go back to work
- save up for something dear (a wonder, the next age, a unit upgrade) -> `collect` its price, then the order with `after: "last"`; amounts are what the stock must hold, not what to add. Citizens and gathering buildings go on being bought meanwhile
- pause or cancel a building: `pause-build` when you will still want it (a half-built Granary whose builders you need for a wonder: its progress stays unless an enemy hits it); once you lead the race or a Citizen is idle, `build` with its `target` goes on from there. `cancel-build` when you need the resources now, the enemy will take it, or it is not wanted any more: what was built is lost, the rest is paid back
- wonder race lost -> the full price comes back: it cost time, not resources; put the Citizens to work and pick the next step
- Information Age military: Barracks, Auto Plant (tanks; Germans: Leopard Tank), Factory (rocket artillery), Airbase; tanks need oil -> Oil Well (Z) on the black pools. Its Barracks has no unit upgrades -> raise Military research at the Library instead

## nations
- ! Lakota CANNOT build Farms (user): the Farm button shows a normal tooltip, but placing does nothing -> don't try
- Lakota food comes from woodcutting: food rate = timber rate (+70/+70, +110/+110) -> short of food = more Woodcutter's Camps and cutters; their camps cost food (70, rising)

## research
- `needs Coinage (Commerce 2); you have Commerce 0` -> every line starts at level 0 and goes up one level at a time: Barter (Commerce 1) first, then Coinage. `{verb: "research", type: "Commerce"}` = its next level
- what opens what: Science 1 Temple; Science 2 + Classical Age Granary, Lumber Mill; Science 3 + Classical Age Smelter; Commerce 1 Market, Dock; Commerce 2 buying and selling at the Market; Civic 1, 2 ... one more city each; Military 1 Barracks, Tower; + Classical Age Stable; Military 2 + Classical Age Siege Factory, Fort; Classical Age University, Mine, Senate
- Science 2 and Commerce 2 cost knowledge (Military 2: metal) -> the Classical Age and a University with Scholars come first, so no buying or selling before that
- Library grid (1920x1080; `panel` points are wrong there): the left icon column x=20 researches each line's next level; rows y=935 age, 975 military, 1015 civic, 1035 commerce, 1065 science (approx.)
- ages on the Library grid: hover the age button (20,935) for its cost; Medieval icon (100,940), Gunpowder (140,940); columns ~40 px apart from x=60
- ! thought LIBRARY_SCIENCE had failed and pressed again -> queued Science 2 too: the key works, `state` lags ~1 s; wait, then check. `state` counts a line once its research starts; the Library box (bottom middle) shows "Researching X nn%"
- age costs (past matches; prices vary by nation, age and what you own: `info NAME` in a match gives your price now from the engine): Classical 180 food (Lakota); Medieval 225 food + 225 knowledge + one more Library tech; Gunpowder 450 food + 450 knowledge; Enlightenment 500 food + 1000 knowledge + 3 Library techs beyond Gunpowder's
- tech costs (past matches; the setup's Technology setting scales them, Cheap x2/3 to Very Expensive x3/2; `info NAME` in a match gives your price now): Science 1 = 120 timber + 50 wealth (Americans); Military 1 = 96 food; Commerce (Barter) = 54 food + 54 timber; Science 4 = 300 wealth + 300 knowledge; Commerce 4 = 150 timber + 500 knowledge
- knowledge is the age bottleneck from Medieval on (and blocks military research) -> a University (60 timber + 30 wealth; Ctrl+U, then V for Scholars) full of Scholars (7 slots) in EVERY city early
- Scholars never go idle: each one stays inside its University and makes knowledge; they take no gather or garrison order (user). A University holds 7, counting its queue ("full queue" after that) -> more knowledge = another University
- ! Commerce stayed at 3 (Trade, 02:10) for the rest of a 15-minute match, Military reached 3 only at 11:07, and the pop cap (100) was hit at 15:28 (run 2026-12-10-001) -> after each age-up research the next Commerce and Military levels at once; Military before pop nears the cap
- parallel research: several techs at one building type (Temples etc.) -> start each at a DIFFERENT building, not one queue; or double-click a building (selects all of that type on screen) and click the techs: they spread over the queues (user). ? A Library in each city lets its lines research in parallel
- Senate governments: TWO columns, pick ONE side and its later tiers follow in that column (user): left Despotism > Monarchy > Socialism (Despotism 63 food + 63 wealth: military and Barracks units -15%, Despot general; for a rush), right Republic > Democracy > Capitalism (Republic 63 food + 63 metal: Commerce Limit +50, Senator general; for an economy game)

## econ
- ! clicked Citizens at points from an earlier picture -> they had walked on and half the clicks missed: pick idlers by key (Ctrl+. / Shift+.) -> `b` -> BUILD_X -> map click, or right-click trees by a camp (on open ground it is only a move)
- HUD top-left axe "10/10" = woodcutters working / slots; full -> extra cutters stand idle: build a camp or a city, not more cutters
- HUD green "+70" (top left) = the Commerce Limit: no resource is gathered faster. Rates stuck there, or a "Timber Commerce Cap" banner -> more gatherers do nothing: research the next Commerce level and put the rest on other resources or building
- pop cap (25 at start, top left of the top-right box) is raised by MILITARY research at the Library; Civic gives more cities and wider borders. ! Pop 29/30 at 10:00 with no army (only the Scout) -> research Military before the cap and have Barracks units out by ~8:00
- Citizen endless queue stops when food runs short -> train one again and turn the endless queue back on
- ? once a city's farms, camps and mines are full, extra Citizens go to another city or found one (web)
- ? early ages run on timber (buildings, units, cities) -> lean on woodcutting over farms until Medieval (web)

## trade
- ! ordered `sell timber` at a Market with Commerce 1 -> a Market can stand from Commerce 1 (Caravans, Merchants), but buying and selling needs Commerce 2 (Coinage; ? Nubians need no research for it). Buy/Sell (top left) is greyed until then; after it Sell timber (90,53) gives ~100 wealth per click; by order: `order use --ids <Market id> --button "buy metal"`
- Caravan (Market, 10 food + 30 timber): select it, then right-click a city (or right-drag city -> city) to set its route; `order move` onto your own or an ally's city also earns wealth
- Merchant (Market, 30 timber + 10 wealth): only after a rare resource is found ("Rare resource discovered"): Market selected -> gather button (284,935) -> right-click the resource, THEN train, and it walks straight there (user). By mouse a move near the resource does not claim it: right-click ON its icon; the panel then shows "Deploying Merchant nn%"
- a Merchant stands idle (the Dutch start with two) while a rare resource is free -> `order move X Y --ids <Merchant>` to the resource's own tile (`tile` shows "goods X #id at"; the report's `idle Merchants` line names the free ones): it walks there and sets up by itself; `gather` refuses (it needs a building). The rule `merchants` sends idle ones first, then trains. BLOCKED_RARE on a build site = a rare resource there
- ? a rare resource pays about 20 a minute, twice a Citizen, and most starts have 2-3 near -> Market + Merchant on one early (web)
- ? rare resource in view (white salt patch, `tile px py` shows "goods X"): Hybrid: `camera` there, click the Merchant (it is selectable at its pixel), right-click the goods; panel Pack goes dimmed = deploying

## defend
- `defend` on: it gathers, trains, hunts and rings the alarm by itself; give its soldiers no orders. It wants more than you have near -> `@army` there at once, the attack elsewhere waits
- "Fort" is not in the building's menu -> the nation's Fort has its own name (Fortress, Castle ...): order `Fort`, the engine finds the one offered
- ! sent 6 infantry alone and lost them -> with resources banked, build a bigger army first and attack with all of it at once
- ! whole army away and "Our CAPITAL is under ATTACK" -> lost the capital (about 4 min to retake it, then defeat): keep a home guard; turn back at once
- losing a fight in the field (about half the army gone) -> pull back (`army move` away) and come back from the side; don't feed units in. Defending your own city is different: never retreat (the person's lessons)
- garrison -> `order garrison` with the civilians' ids and the city's id, or city selected -> VILLAGE_ALARM (Z); a city holds 10, the rest stay outside
- an enemy walks past a city that does not shoot -> it is empty: put foot units in it. One squad of archers gives a Small City its full fire (2 arrows; Large 3, Major 4), Citizens need about 6; cavalry and siege add none; more than that adds nothing
- enemy city "Reduced! Capture with infantry" -> right-click it with the infantry
- enemy wonder going up -> find it while it is being built and destroy it, or capture its city
- ? fight with units of your current age: one age ahead beats older units easily -> age up before the big fight (web)
- ? take 2 generals (and spies) with every army (web)
- ? siege (catapults, cannons, artillery) breaks buildings but does little to units, and its splash hits your own -> keep it behind the line, aimed at buildings (web)
- ? enemy reaches Industrial -> build anti-air early: cheap and quick (web)
- ? a city on the enemy's border -> a Fort or Towers there, plus its Temple (web)
- an ally asks for help (RON Revived's request panel: an ALLY REQUEST message, and an "ally request open" line in `state` and `diplomacy`) -> weigh it (what it costs you now against a stronger ally), then answer within the time it gives: `diplomacy help N --why "..."` or `diplomacy refuse N --why "..."`
- ! accepted the Turks' joint attack and never went: they waited, then marched alone (run 2026-12-10-001) -> having said yes, `army move` to the tile the answer names at once (the ally waits about 90 s), then attack beside them
- ! East Meets West: nations sit on separate landmasses; an army sent by land stops at the coast and the Shipyard has no transport. Enemy Dreadnoughts + Destroyers then shell the coast (Rome at 7:00) -> build ships and a coastal Fortress early, keep infantry off the shore; research Military (Feudalism, Library) before pop 50

## custom rule (your own, for `plan`)
- only when no ready-made rule does it -> `plan({rules: [{rule: "custom", name: "rich", every: 30, why: "no rule tells me of unspent food", code: "return view.treasury.food > 800 ? {wake: 'food over 800'} : {};"}]})`
- what `code` gets and may return -> `api_reference`, `rule`; it is tried once when you send it, and an error comes back as the refusal

## ctw (Conquer the World)
- new campaign -> `ctw [--nation N]` (any nation or Random, ~11 s, lands on the strategic map) or the window's Start -> New CtW campaign; never with -automation (a battle's end would close the game)
- campaign in text: `state` -> round, age, your territories, nations not at peace, vassals; read it each turn instead of looking
- on the strategic map play by `campaign` (Wire refuses the mouse and keys there; Hybrid only when campaign cannot): `campaign` reads the map, armies, hand and the window it waits on; `campaign move ARMY TERRITORY`, `stay ARMY`, `end` then `modal --press Yes`; `build`/`buy`/`place TERRITORY`; `card CARD TERRITORY`, `buy-card`, `pick N`; `war`/`peace`/`ally NATION`; `wait` after the end of the turn
- 3 turns an age; the campaign runs to the Information Age; the Next Turn button (953,823) ends your turn
- attack by mouse: click your army piece (general statue on your territory) -> green arrows = territories it can reach -> click one: the box (bottom left) names the battle, rare resource and bonus card -> Next Turn becomes Start -> click it
- a territory at peace -> declare war first (the diplomacy flag; costs tribute), else Start never appears
- unclaimed land without a city icon = an easier first battle; a number on a city badge = its strength (defenders)
- an attack can end in a deal: half the payer's tribute buys a 3-turn truce; your own cities in battle use the Tough building table
- first CtW move (round 2, Atlantic Seaboard): army piece (1020,470) -> arrows to Ohio Valley (795,456) (a War Party) and a southern territory
- any window (menu, pop-up, Battle Objectives, end of battle) -> `modal`, then `modal --press TEXT`; never look for buttons
- a window that just opened slides in, its click points move for a moment -> `modal` again before a mouse click (`modal --press` needs no point)
- save window: a Save ends a match the program started -> only when the person asks for a save; then pass `save: true`
- battle starts PAUSED behind Battle Objectives -> Begin (959,723), then `resume`
- battle map: we start in a corner (minimap: camera box at its edge) -> the enemy is toward the centre; Scout on auto-explore first
- War Party battle: no city, ~13 units (slingers, horse archers, light horse, Scout); kill 25 enemy units in 15:00. Its enemy sits ~75 tiles from our corner
- ! War Party lost 3 times (about 21 of ours vs 22 soldiers + 36 Citizens and a city training Phalanxes): `attack-to` straight at them let each unit run at its own speed (horsemen arrived alone and died), and their soldiers met us piecemeal -> `army move` to an open-ground rally tile short of them (`tile X Y` says Land, not Mountains, Cliffs, Forest or water), check `units` every ~5 s until it shows one group (not formed when it should be -> find out why at once: `tile` the rally tile, where `units` stopped, `events` for a chase; re-send to open ground), then attack-to their soldiers, re-aimed every ~5 s, fighting beside our own units; pull back at half strength
- ! attacking a city, worst with a small force (user: stay at the city centre, avoid its towers and forts; run 2026-12-09-012 ran `attack-to` straight at the city area and lost its cavalry) -> before any attack: `board(around=<the city>)` maps the City Center, Towers, Forts and Castles with ids, tiles and reach (`:` on the map; each shoots about 10 tiles, more with upgrades); pick a rally tile beside the City Center on the side away from them and a way there that keeps out of their reach (go around, never through); `army move` there with ids, wait until `units` shows one group; then `order attack --ids ... --target PLAYER:<City Center id>` (not `attack-to` on the area: it fights everything it meets on the way, towers included) and keep re-aiming at the City Center, never at a tower; when it is "Reduced", capture it with infantry
- ! A then a minimap click did not attack-move ? -> right-click the minimap to move the army there, then A + click on the main map to fight
- ! choosing an attack on the campaign map (the person's lesson) -> `campaign` names each army's neighbours as `Sonora (Aztecs, strength 2; gains: rare resource Oil, bonus card Elephants, tribute 30, supply depot; 2 of your armies next to it, 1 of theirs on or next to it)`, the lines the game's territory box shows (`campaign --map` lists them for every territory as `holds:`). Weigh the gains: a rare resource works in every later battle, a supply depot is room for one more army (placed after your turn), "capturing it eliminates" ends a nation; "(a later age)" means not yet. Weigh them against the strength (its city's buildings in battle) and the armies: prefer the target where your armies next to it outnumber theirs on and next to it: every one of them joins the battle as reinforcements (the first arrives 2 to 4 minutes in, each next one later still, so the first two or three count most). Before you attack, move other armies next to the target (one move per army a turn) so they join; keep armies next to your capital and your depots, since they reinforce you when those are attacked
- battle over -> end window: `modal --press QUIT_CTW` (Continue to Strategic Map); then the news pop-up: `modal --press ok`
- resigned or lost and no window ("Game Over. Press F10 for menu.") -> `key f10`, then `modal --press QUIT_CTW`
- ! Ohio Valley (Aztec city at 100,100 with Tower + 4 Drone Swarms, 36 Citizens) lost again with 20 units even after regrouping at (130,70): Drone Swarms + Tower killed cavalry first -> ? pick a barbarian territory instead, or keep ranged units out of Tower range and kill the swarms first
- ! Ohio Valley again (run 015, `campaign` showed it as barbarians strength 0): Small City reach 13 plus 4 Drone Swarms killed 20 units in 3 min, even killing swarms first; the city's fire is the killer -> try Mississippi Valley (barbarian, rare resource) instead

## the person's lessons (their `learn` / `correction` messages, terse, in their words; newest last)
- ! camera: don't follow a Scout around the map; keep the camera where the action is
- ! never leave a Citizen idle (said more than once), the city's 2 builders excepted: an idle one must find something to do, so with no free place it helps at a building going up or puts up the next one; new Citizens go straight to work from the first second; after each batch, and each finished farm, camp or mine, send its builders to gather there and check for idlers
- ! 2 free Citizens a city are its builders (rule `builders`): they put up and repair everything there, so nobody is pulled off a farm, camp or mine for it, while new Citizens go on filling those. Cities full, or all builders idle, and a building or wonder is wanted elsewhere: they go as one large group, from task to task around the nation
- ! use the endless queue in cities and Universities (Citizens, Scholars) so each unit is paid for as it starts, not all up front; if some never appeared, restart the queue
- build several buildings at once with several Citizens; queue up buildings for each Citizen
- ! spend, don't bank: put up more buildings in every city early (Temples/Churches, Markets, Libraries, Granaries, Towers ...); 1000+ of everything banked at 15:00 was far too slow -> every few minutes spend on Library techs, ages and buildings
- ! saving up for a tech or a goal is no reason to stop: go on spending on other things, like a building, unless what you save for is less than 15 s away
- build one of each building type in every city; a Market and a Temple/Church as soon as it is founded (`cities` lists what each city lacks)
- ! never found a city far from resources: its borders must take in a forest and a mountain (oil later) and room for 5 farms; `sites "Small City"` without a tile ranks the spots by that
- short of a resource you need -> raise its gather rate (more gatherers, camps or mines, Commerce), unless you will have enough very soon
- ! research order: Science first (cheaper techs), then Commerce (higher gather limits), then Civic and Military as needed; Civic early only if city 1 can barely produce
- every age (right after each age-up), upgrade techs at the Senate, Temples/Churches, Towers, Forts, Granaries, Lumber Mills, Smelters/Steel Mills, Universities and every military building, military and defensive upgrades included (`options` -> `order use`)
- build a Senate as soon as possible in the largest, best-protected city (your capital); once it stands, research at least its first government tier
- ! build a Market early and use it as much as possible: trade techs, Caravans, buy/sell; Merchants to rare resources as soon as any are found
- ! Caravans whenever the nation can: one per pair of cities, +1 per Commerce level; with 3+ cities that means several, not one
- at least one defensive Tower in every city
- ! never send Scouts with an attack (`army` with no ids takes ALL military, Scouts included -> pass ids); the Senator IS a general: keep it with the attack group for its bonuses
- ! send Supply Wagons and cavalry or vehicles with the army: in enemy land attrition wipes out an unsupplied army (20 units moved ~70 tiles were all hurt before any fight) -> strike only when close, or bring wagons
- targets in every fight: their generals (and heroes) and Supply Wagons first (`order attack --ids ... --target PLAYER:ID`)
- then, when attacking: their remaining soldiers, cavalry and tanks; when defending against an attack (to save a city): their artillery first, then the rest
- invading a city, or on a CtW map with no player city, against little resistance -> kill the farms and Citizens you find along the way first
- ! attacked: stop your plans and save yourself. Send the troops from the nearest Barracks, Stables and Auto Plants, find the attacking army and attack it until it is gone and the city is safe (rule `defend`)
- ! defending a city: fight until every last man dies, never retreat from it
- ! a city saved must not sit in flames: bring its Citizens back out or train new ones, repair its buildings, the City Center first, and fill its farms, camps and mines again (rules `recover`, `repair`, `citizens`)
- garrison civilians (Citizens, Scholars) in the city or a tower while that city is under attack
- with abundant resources build a wonder: one you can finish before the other civs and that helps you. ! Before starting one, check the GAME NOTICE "started a wonder" lines and pick one no rival has begun (the Pyramids were abandoned after the Greeks started them)
- ! with a very small force taking a city, you must stay at the city center to attack it, but avoid its towers and forts as best you can (user)
- CtW map, choosing what to attack: a supply depot is worth more than other territories, because every depot you hold lets you keep one more army. Your armies in the territories next to the one you attack join that battle as reinforcements, and the same works when you defend: the defender's armies on and next to the territory join theirs. (user)
- ! the army was sent to a rally tile on a mountain: it could not form one group there and sat doing nothing for minutes. When something takes too long (an army not arriving, a group not forming, units standing still), check why at once instead of waiting (user)
- keep Caravans at the maximum (the HUD shows n/max, e.g. 1/4): train more at the Market whenever below it (user)
- build Barracks and other unit-production buildings just outside the city radius, so the room inside goes to resource buildings and wonders (user)
- ! endless queue: units bought before turning it on stay in the queue and train after it stops or can't be paid (4 Citizens bought + endless = 3 more after you turn it off to stop growth): train one unit, then turn endless on; if more were bought, unqueue the extras for a refund (`order unqueue --ids <building> --slot 1`, once each)
- grab the ruins bonus if it is near a city: it takes only one unit (user)
- ! correction: built 3 caravans with a limit of 1 -> check the caravan limit (GAME NOTICE "CARAVAN LIMIT REACHED", HUD n/max) before training more; Commerce research raises it (user)
- ! low on metal (4 at 13:00): place new cities next to mountains asap so Mines can work (user)
- when the population limit is approaching or full, research Military tech (user)
- CtW: territories with a supply depot are higher value than others: attack them first, before other nations take them, so several armies can reinforce each other (user)
- ! correction (user, repeated): upgrade techs in every city building, Towers, etc. as you advance: check `options` on each building after each age/tech
- ! disbanded citizens by guessed ids and killed a deployed Merchant (id 25): check `units` types for each id before `order disband`; ids are shared by Merchants, Scholars and Citizens
- pop cap is the setup's (50 here, `state` says AT THE CAP): free slots by disbanding Citizens only where food/timber are in surplus, spend them on Scholars (knowledge is the age bottleneck)
- Merchants can claim rare resources OUTSIDE the city radius too (user): send them to every rare resource, Salt and Relics included
- Market is cheap: `order use <Market> "buy food"` costs ~50 wealth per 100 food after selling timber/metal; use it when food blocks cities, Citizens or techs
- you do not need to manually set up trade routes: the game starts them itself after you build a Caravan (user)
- scout == explorer (same unit type for the user)
