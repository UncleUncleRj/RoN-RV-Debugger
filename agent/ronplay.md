# ronplay: RoN play tips (agent's own, terse)
Read before a match. Mid-game: action failed / did nothing / stuck -> grep here first.
Add a line the moment a fix works, with the Edit tool (a shell append asks permission and stops the match). Format: `symptom -> fix`. Tags: `!`=my mistake once, `?`=unproven.
User msgs = orders/preferences, not corrections; `!` only when user says "wrong" or game shows a failure.
User msgs starting `learn` / `correction` / `remember` / `from now on` = lessons: write each under `## the person's lessons` at once.
Gameplay only (no engine internals). One line each; edit a line rather than add a twin. A tip serves every Play position: no Wire/Hybrid/LMH tags.
`(web)` = from strategy guides, unproven here: a match that confirms one drops its `?`; one that fails gets `!`.
Every hotkey, by what must be selected: ronkeys.md (beside this file). Look a key up there, never guess.
Commands are in CLI form (`key . --shift`, `look --zoom minimap`): with the rvdbg tools, pass the same as arguments.
Pixel points are for the stock interface at 1920x1080. RON Revived's interface settings move things (revived.md): find buttons with `panel`, `modal` or a zoomed `look`.

## start
- match frozen at 0:00 -> starts paused; `--unpause` or console `go`
- ! game not reacting to input/orders -> check paused first (`state` line 1, HUD "PAUSED"); `resume`
- ! user watching: my own planning `pause` looks like a stall to them -> keep pauses short, `resume` before long thinking
- minimap almost black early -> shroud, not a bug; `look --zoom minimap`
- plan while time stops -> `pause`; clicks/keys/selection work paused, orders run on `resume`

- ! `key esc` with nothing to cancel opens the Game Menu = PAUSE -> only Esc while placing; close menu: Return to Game (958,435)

- first 10 s, every match: Scout auto-explore (Scout selected: button 32,1015 or Ctrl+E; user rule)
- ? auto-explore circling home -> Shift-queue Scout waypoints on the minimap: 2 toward the enemy, 4-6 around home (web)
- ? find the enemy base before ~10:00: after that its towers and forts kill a Scout on sight (web)
- after `restart` all `key --command` rows say "has no key" (tool) -> press raw keys from tooltips (Citizen = V) or click panel buttons
- ! Citizens from the first second, each straight to work (user): city selected -> city_woodcutter_gather (95,1015) / farm (32,1015) / mine (158,1015), so they leave the city centre gathering

## wire (Play-by-Wire and Hybrid: orders and events, few pictures)
- the loop -> `events --wait 5` (what happened) -> `state` / `units` / `seen` when deciding -> `order ...` -> again; `look` only to check something or when the person asks
- ! a GAME NOTICE at the top of a reply is the game talking to the player -> act on it before the next order; POPULATION LIMIT REACHED -> stop training, research Military at the Library (or build), the queued orders wait
- ids: own units and buildings -> `units` (units grouped by type; your buildings with `#id`, tile and queue); other players' -> `seen`
- what a building or unit can do now (train, research, upgrades, abilities, Market) -> `options --ids 2013`; press one by its printed name -> `order use --ids 2013 --button "upgrade to Elite Pikemen"`; never guess a type name (upgrades carry the nation's own unit names)
- Citizens to work -> `order gather --ids 12 13 --target <your farm, camp or mine>` or `order gather 40 52 --ids 12 13` (a resource tile); idle ones -> `units --idle`, then the City Center's `order use --ids <city id> --button "send idle Citizens to work"`
- build -> `order build --type Farm --city 0 --ids 12` (the best spot `sites` finds); `sites Farm --city 0` lists spots; never probe tiles one by one
- one of each building in every city -> `cities` (what each city lacks, with a spot), then `order build --type X --city N --ids ...` for each
- endless queue -> train one first, then `order use --ids <building> --button endless --on` (`--off` stops it)
- train / research -> `order train --ids <city id> --type Citizen --count 5`; `order research --ids <Library id> --type "<tech>"`; cancel -> `order unqueue --ids <building> --slot 0`
- unit and tech names -> the game's own, as its buttons and tooltips name them; a refusal names an unknown or unavailable one
- army -> `army attack-to X Y` (every military unit) or `order attack --ids 31 32 --target 2:15`; `--queue` adds a waypoint after the current orders; `order rally X Y --ids <building>` sends new units there; pick -> `army ... --type hop --idle`; name -> `group front --ids 31 32`, then `--ids @front`
- let time pass -> `wait seconds 30` (game events don't end it; a message does)
- reply "the engine: nothing ..." -> the game dropped it: read the reason, check `tile --build`, resources, the queue; don't resend blindly
- `refused by Matrix Vision` / `refused by Play-by-Wire` / `refused by Play-by-LMH` -> the person's switch, not a bug: work within it, or ask the person to flip it; never work around it
- Hybrid: no order or engine press for the step, or the order's reply says the game did nothing -> the mouse or keys, with `--why "<reason>"`; Wire refuses them in a match -> tell the person Hybrid would let them help
- attack refused: not at war -> the match is at peace (peace rules): build up; attack-move later, or wait for war
- `order attack` "not in sight" / "nothing there that you can see" -> scout first, or attack-move to the tile (`order attack X Y --ids ...`, `army attack-to X Y`)
- ! `--ids` before x y ate the tile numbers as ids -> x y first (`order move 40 50 --ids 1 2`), or end the ids with `--` (`--ids 1 2 -- 40 50`)

## online (multiplayer)
- both players need the same RON Revived version, the same gameplay settings in ron_camera.ini and the same plugins in the same order, else "Out of Sync" on turn 6
- setup: nation changed -> the Ready box stays disabled until `modal --press apply`, then `modal --press ready1`
- a player talks in chat -> read the chat with each look and answer; say you are an AI agent if asked
- ! chat typed as the countdown ended -> its letters became hotkeys at the start (P paused); stop chatting in the last seconds
- end screen: Enter = Quit -> `modal --press` the button you mean (keys are refused while a window holds input)

## keys (row names; `key --command ROW`; unsure -> `keys WORD`, never guess)
- ! guessed FARM WOODCUTTER TRAIN LIBRARY BARRACKS EXPLORE IDLE_PEASANT SELECT_CITY CYCLE_CITY CAPITAL HOME -> none exist
- train Citizen (city selected) -> VILLAGE_PEASANT; endless queue -> INFINITE
- ! INFINITE toggles: pressed with the endless queue already on, it turned it off and the city stood idle -> check the queue after it, or queue Citizens with 5 presses of VILLAGE_PEASANT
- select all Citizens -> ALL_PEASANT; idle one -> CYCLE_PEASANT_NOZOOM
- select city -> CYCLE_VILLAGE_NOZOOM
- buildings -> BUILD_FARM BUILD_WOODCUTTER BUILD_LIBRARY BUILD_VILLAGE BUILD_BARRACKS BUILD_MINE (build menu only: Citizens selected, then `b`)
- research (Library selected) -> LIBRARY_SCIENCE LIBRARY_CIVIC LIBRARY_AGE ...
- Scout explore -> select it (CYCLE_SCOUT_NOZOOM), AUTO_EXPLORE
- ! non-NOZOOM cycle keys move the camera -> old click points wrong; look again

## build
- ! more than 5 farms at one city -> "Farm limit: 5 per City"; found a new city for more
- ! HUD farm counter at 3/3 with one city (user) -> not the limit: a city takes 5 farms, build the other 2
- several farms/buildings -> build key once, then `click X Y --shift` per spot (Shift keeps placing)
- ! all Citizens sent to build the farms (user) -> 1 or 2 Citizens per farm, leave them there (they farm it), send the rest to woodcutter camps or whatever else is needed
- ! builders idle after a farm/camp/mine is finished (user) -> after each resource building, send its builders to gather (right-click the resource) and check for idlers
- farm/building preview red next to a city -> the blue diamond there is reserved ground; place on green
- ! Barracks dimmed in the build menu -> needs Military 1 at the Library first (L selects it, W)
- Information Age military page: Barracks, Auto Plant (tanks; Germans: Leopard Tank), Factory (rocket artillery), Airbase; tanks need oil -> Oil Well (Z) on the black pools
- ! new city placed on bare ground -> its borders must take in a forest and a mountain (wood, metal) plus room for 5 farms
- ? 2nd city early: just past your border by a forest (and a mountain), ~100 timber in hand, 2 Citizens to it for its 2 first farms (web)
- ! kept adding woodcutter camps to one city (user: "2 is more than enough for one city") -> stop at 2 camps, put the timber and Citizens into the next city
- one Woodcutter's Camp per forest ("Forest already has a Woodcutter's Camp"); groves joined to a forest count as it. Preview tooltip: "+10 each for up to N Citizens", cost (Lakota camp: 70 food, rising)
- ! settled for "up to 3" at a big forest's edge -> scan the WHOLE forest (scroll along it, deeper spots); big forests give more slots. One camp per forest, so a bad spot blocks it
- ! a placed camp claims part of its forest, and a mountain takes ONE mine (even a poor one) -> get the spot right the first time; scan before every camp/mine
- ! chose a camp spot by tooltip count alone, landed outside the city circle -> scan only spots INSIDE the circle (red/white ring while placing; `look` the whole screen first, then scan)
- Lumber Mill (60f+40m, Science 2): +20% timber from camps IN ITS CITY -> one per city with camps; that's why camps go inside circles (Smelter = same for mines; ? Granary = same for farms, so none where the city has no farms (web))
- ? Oil: each Refinery adds about a third more oil, and they stack -> several per oil city (web)
- move a bad camp: select it -> disband (284,1055) clicked TWICE (1st arms, 2nd deletes)
- scan spots fast: while placing, `move x y` + `look --zoom x-10,y+20,330,70` reads the tooltip only
- ! camps dropped at a forest edge -> Woodcutter's Camp/Mine: while placing, the preview says how many Citizens it takes; move the pointer (`move` + `look --zoom`) to the spot with the highest count, touching the most trees, INSIDE the city-limit circle on the ground (later bonuses). Same for mines
- place: BUILD_X -> click map; "build menu -> normal play" = placed; right click/Esc cancels
- ! woodcutter key outside build menu opened Wonders -> open build menu first
- button won't work -> `panel`; dimmed = can't afford or not allowed (city: also city limit? Civic raises it)

- ! Small/Large Town start already has a Library -> 2nd one: "Only one allowed per City"; select the existing one
- ! research by HOTKEY, build with the mouse (user rule). Library selected: Q age, W military, E civic, R commerce, T science (`key t`); other buildings: hotkey in each tooltip
- Library grid (1920x1080): left icon column x=20 researches the line's next level; rows y=935 age, 975 mil, 1015 civic, 1035 commerce, 1065 science (approx) ; `panel` points are wrong there
- ! thought LIBRARY_SCIENCE failed, clicked again -> queued Science 2 too; key works, `state` lags ~1 s: wait, then check
- `state` techs count a line once its research starts; Library box (bottom middle) shows "Researching X nn%"

## nations
- ! Lakota CANNOT build Farms (user; Farm button shows a normal tooltip, but placing does nothing) -> don't try
- Lakota food comes from woodcutting: food rate = timber rate (+70/+70, +110/+110) -> food short = more Woodcutter's Camps + cutters
- ! Shift+. can MOVE the camera to the idlers -> after it, look before any map click
- raw keys: Shift+. = select all idle Citizens (`key . --shift`; pressed again with them selected it drops to 1, press once more); Alt+. jumps the camera
- jump the camera: left-click the minimap (stock 316..656, 890..1080; RON Revived folded: top right, `look --zoom minimap` finds it)
- ALL_PEASANT selects all IDLE Citizens (0 when all work); then right-click trees by a camp (not open ground = just a move)

## econ
- ! 11 Citizens stood idle for minutes -> `key . --shift` (all idle) after every batch; farm/camp/mine at once
- military research blocked by knowledge -> Scholars at the University (Ctrl+U, V; 7 slots)
- spare metal or timber -> Market buy/sell needs Commerce 2 (Library, R)
- rush game -> Senate Despotism (left column): troops cheaper
- ! clicked Citizens at points from an earlier picture -> they had walked, half the clicks missed. Assign idlers by CYCLE_PEASANT_NOZOOM -> `b` -> BUILD_X -> map click
- ! left new Citizens idle by the city (user, again 2026-11-30) -> never idle: every Citizen farms/chops/mines/builds; check CYCLE_PEASANT_NOZOOM after each batch and each finished building (infinite queue makes idlers)
- opening that worked: Citizens nonstop (INFINITE), Science 1 early, Scout on auto, farms + 2nd woodcutter
- Science 1 = 120 timber + 50 wealth (Americans, start)

- HUD top-left axe "10/10" = woodcutters working/slots; full -> extra cutters stand idle: build a camp or city, not more cutters
- ? a city holds about 5 farms (Egyptians 7), 5 woodcutters, 6-8 miners -> once full, extra Citizens go to another city or found one (web)
- ? early ages run on timber (buildings, units, cities) -> lean woodcutting over farms until Medieval (web)
- ? a rare resource pays about 20 a minute, twice a Citizen, and most starts have 2-3 near -> Market + Merchant on one early (web)
- ! research order: Science (cheaper techs) + Commerce (raises gather/income caps) FIRST; Civic only early if city 1 is barely producing (city #2 can't produce more until the pop cap rises)
- "Timber Commerce Cap" banner = rate at cap -> extra cutters useless; next Commerce level, park the rest on Market/mines/building
- HUD green "+70" (top-left) = Commerce Limit: no resource gathers faster than it -> rates stuck at it = research Commerce (Barter 54f+54t)
- pop cap (top-left of top-right box, 25 at start) is raised by MILITARY research (Mil 1 = 96 food); Civic = more cities + borders
- ! pop 29/30 at 10:00 with no army (only the Scout) -> research Military before the cap and have Barracks units out by about 8:00
- Medieval Age: 225 food + 225 knowledge + one more Library research; knowledge = University Scholars (Univ 60t+30w, 7 slots)
- Library grid ages: Medieval icon at (100,940), Gunpowder (140,940) (columns ~40 px apart from x=60); Gunpowder = 450 food + 450 knowledge
- Enlightenment: 500 food + 1000 knowledge + 3 Library techs beyond Gunpowder's; Science 4 = 300w+300k, Commerce 4 = 150t+500k
- knowledge is the age bottleneck from Medieval on -> a University (full of Scholars) in EVERY city early
- Small City = 60 food + 60 timber (Ancient); city limit top-right (1/1 at start), Civic 1 -> 2
- ! military buildings (Stable/Barracks) panel has "Units"/"Unit Upgrades" headings: `panel` y is wrong -> units row y=955, upgrades row y=1015 (x 32/95/158); clicks at 935/975 do nothing
- build menu page 2 (next arrow 221,1055) = military: Barracks 32,935, Stable 95,935, Siege 158,935, Keep 221,935, Dock 32,975, Lookout 221,975
- ! Small City button dimmed = at city limit -> Civic research
- ! put city #3 over/next to a rare resource (cotton) -> keep building footprints off rare resources; Merchants (from Market) collect them
- city spot: not near another city (white ring while placing), not on rivers; tooltip with only "Cost" = valid. Scroll camera: `key down --hold 800` / right/left/up
- Buy/Sell (top-left) greyed until Market + Commerce 2 (Coinage); then Sell timber (90,53) per click ~100 -> wealth
- every city: a Market and a Temple/Church (user rule); build them as soon as a city is founded
- trade (user order: always if the nation can): Market -> Caravan (10f+30t), one per city pair, +1 per Commerce level; caravan selected + right-click a city (or right-drag city->city) sets the route
- ! built Merchants with no target -> only after spotting a rare resource ("Rare resource discovered" msg); then Market selected -> gather button (284,935) -> right-click the resource, THEN train: it walks straight there (user rule)
- Merchant (Market, 30t+10w): claims a rare resource; ! right-click ON the resource icon (a move near it never claims); panel shows "Deploying Merchant nn%"
- Classical Age = 180 food (Ancient, Lakota); hover the age button (x=20,y=935, Library) for cost

- one Library per city -> a Library in each city lets Library lines research in parallel ?
- Senate: build it in the city you want as your capital; as soon as it stands, select it and research at least the first government tier (user rules)
- Senate tier 1: Despotism (63f+63w: military + Barracks units -15%, Despot general) vs Republic (63f+63m: Commerce Limit +50, Senator general) -> economy game = Republic. ! Senate = TWO columns: left (Despotism > Monarchy > Socialism) or right (Republic > Democracy > Capitalism); you pick ONE side, its next tiers follow in that column (user correction)
- routine (esp. after each age-up): click Senate, Temples, Universities, Lumber Mills, Granaries, Smelters, Towers, Forts, Barracks/Stable -> research any new upgrade (user rule)
- banked 1000+ of everything at 15:00 = too slow spending -> every few minutes: Library techs, age up, buildings; resources in the bank do nothing
- parallel research: several techs at one building type (Temples, etc.) -> start each at a DIFFERENT building, not one queue; or double-click a building (selects all of that type on screen) and click the techs: they spread over the queues (user tip)
- many Scholars (or any unit): set the building to the endless queue instead of clicking N times (pays as it goes, not all wealth at once); if some never appeared, restart the queue (user tip)
- Merchant can't claim a rare resource (gather needs a building; `tile` shows "goods X #id at"; BLOCKED_RARE on a build site = rare there) -> on Hybrid or LMH do it by mouse (Hybrid: with `--why`); on Wire ask the person
- Scholars show "idle" when universities are full (7 slots each) -> don't keep endless Scholars on; caravans: `order move` onto an ally/own city gives wealth
- Citizen endless queue stops when food is short -> re-train + endless on; Market buy/sell via `order use <market> "buy metal"`

## defend
- ? fight with units of your current age: one age ahead beats the older units easily -> age up before the big fight (web)
- ? take 2 generals (and spies) with every army (web)
- ? siege (catapults, cannons, artillery) breaks buildings but does little to units, and its splash hits your own -> keep it behind the line, aim it at buildings (web)
- ? units deep in enemy land lose health to attrition -> strike fast, bring a Supply Wagon, or take a city to stand in (web)
- ? enemy reaches Industrial -> build anti-air early: cheap and quick (web)
- ? city on the enemy's border -> a Fort or Towers there, plus its Temple (web)
- ! sent 6 infantry alone -> lost them; with resources banked build a bigger army first, attack with all of it at once
- enemy wonder going up -> find it while it is being built and destroy it, or capture its city
- ! whole army away and "Our CAPITAL is under ATTACK" -> lost the capital (about 4 min to retake, then defeat); keep a home guard, turn back at once
- enemy city "Reduced! Capture with infantry" -> right-click it with the infantry
- Information Age Barracks has no unit upgrades -> Military research levels at the Library instead
- garrison Citizens -> city selected, VILLAGE_ALARM; a city holds 10, the rest stay outside
- ? more units inside a city or tower do not make it shoot harder -> garrison to save units, not to add damage (web)

## ctw (Conquer the World)
- new campaign -> `ctw [--nation N]` (any nation or Random, ~11 s, lands on the strategic map) or the window's Start -> New CtW campaign; never with -automation (a battle's end would close the game)
- campaign in text: `state` -> round, age, your territories, nations not at peace, vassals; read it each turn instead of looking
- on the strategic map play by `campaign` (Wire refuses the mouse and keys there; Hybrid only when campaign cannot): `campaign` reads the map, armies, hand and the window it waits on; `campaign move ARMY TERRITORY`, `stay ARMY`, `end` then `modal --press Yes`; `build`/`buy`/`place TERRITORY`; `card CARD TERRITORY`, `buy-card`, `pick N`; `war`/`peace`/`ally NATION`; `wait` after the end of the turn
- 3 turns an age, campaign runs to the Information Age; the Next Turn button (953,823) ends your turn
- attack: click your army piece (general statue on your territory) -> green arrows = territories it can reach -> click one: the box (bottom left) names the battle, rare resource and bonus card -> Next Turn becomes Start -> click it
- unclaimed land without a city icon = an easier first battle; a number on a city badge = its strength (defenders)
- battle starts PAUSED behind Battle Objectives -> Begin (959,723), then `resume`
- War Party battle: no city, ~13 units (slingers, horse archers, light horse, scout); kill 25 enemy units in 15:00
- battle map: we start in a corner (minimap: camera box at its edge) -> the enemy is toward the centre; scout on auto-explore first
- ! A then a minimap click did not attack-move ? -> right-click the minimap to move the army there, then A + click on the main map to fight
- ! ALL_MILITARY (Shift+,) twice cut the selection to one group -> press once, or box-drag the army
- an attack can end in a deal: half the payer's tribute buys a 3-turn truce; your own cities in battle use the Tough building table
- ! `army attack-to` straight at the enemy: each unit runs at its own speed, horsemen arrived alone and died, then the foot; lost War Party at 11/25 -> `army move` to a rally tile short of them, wait until `units` shows one group, then `attack-to` the soldiers (Barbarian ...) before the Citizens
- find the enemy without looking -> `units --enemies` (tiles; it also shows unseen units: say so)
- any window (menu, pop-up, Battle Objectives, end of battle) -> `modal`, then `modal --press TEXT`; never look for buttons
- battle over -> end window: `modal --press QUIT_CTW` (Continue to Strategic Map); then the news pop-up: `modal --press ok`
- resigned or lost and no window, "Game Over. Press F10 for menu." -> `key f10`, then `modal --press QUIT_CTW`
- first CtW move (round 2, Atlantic Seaboard): army piece (1020,470) -> arrows to Ohio Valley (795,456) and a southern territory; Ohio Valley = War Party; enemy ~75 tiles away from our corner start, rally at (128,128) takes ~900 frames
- ! War Party (21 units vs 22 soldiers + 36 Citizens) lost again after the rally: the enemy soldiers moved off and met us piecemeal -> keep the army one group, re-aim attack-to at their soldiers each ~5 s, fight beside our own units; peace territories need the diplomacy flag (declare war, costs tribute) before Start appears
- user rule (focus fire): kill their farms and builders (Citizens) first, then generals and artillery; losing a fight -> retreat or flank (`army move` away, come back from the side), don't feed units in
- ! War Party again lost (20 vs 22 soldiers + city training Phalanx): army fought on at 50% losses -> retreat (army move back) at half strength; kill their city's trained units near it only with a full group

## the person's lessons (their `learn` / `correction` messages, terse, in their words; newest last)
- ! camera: don't follow a scout around the map; put the camera where the action is
- ! Market early, then Merchants to rare resources as soon as any are found
- use the Market to your benefit as much as possible (trade techs, caravans, buy/sell)
- one defensive Tower per city at least
- ! research order: science first, then commerce, then civic and military as needed
- upgrade military and defensive techs
- build several buildings at once with several citizens; queue up buildings with citizens
- ! correction: use the build queue / endless queue in cities and Universities (Citizens, Scholars) so units are paid as they start, not all up front
- ! correction: never send Scouts with attacking forces (`army` with no ids takes ALL military incl. Scout -> pass ids); the Senator IS a general: keep it with the attack group for bonuses (user)
- send civilians (Citizens, Scholars) into the city/tower to garrison while that city is under attack (`order garrison` ids -> city id)
- ! send Supply Wagons with the army into enemy land or attrition wipes it (user); moving 20 units ~70 tiles unsupplied hurt all of them before any fight; strike only when close, or bring wagons
- fight target priority (user): generals/heroes first, then Supply Wagons, then artillery (`order attack target PLAYER:ID`)
- ! correction: when defending a city fight until every last man dies, never retreat from it
- build one of each building type in each city (user)
- build a Senate in the most protected and largest city asap
- learn: upgrade techs every age at temples/churches, towers, forts, granaries, lumber mills, smelters/steel mills, universities and all military buildings (options -> order use)
- ! correction: with 3+ cities build several Caravans (one per city pair, more per Commerce level), not just one
- ! correction: use Supply Wagons and cavalry/vehicles with the army
- ! correction: never build a city far away from resources (check forest, mountain, oil near it with `sites` before founding)
- learn: short of a resource you need -> raise its collection rate (more gatherers/camps/mines, Commerce) unless you will have enough very soon
- ! correction: place more buildings in every city early (Temples/Churches, Markets, Libraries, Granaries, Towers, etc.), don't leave Citizens idle and resources banked
- learn: with abundant resources build a wonder; pick one you can finish before other civs and that benefits you
- ! correction: started Pyramids after the Greeks had; abandoned. Before a wonder check GAME NOTICE "started a wonder" lines and pick one no rival has begun
