# ronkeys: every RoN hotkey (EE, stock game)
Line: `KEY | ROW | what the hotkey screen calls it`. A key works only in its section's menu and with its
section's selection (a Temple, units, a Citizen): the same key means other things elsewhere.
Press with `input.key({key: "KEY"})` in a run_code program (plus `ctrl`, `shift`, `alt`), or by row with `input.key({command: "ROW"})` when its table works.
Build-menu keys need the build menu open (Citizen selected, then B).
Read from one player's profile: "(default X)" marks a key that profile had changed, and X is the game's default. Your profile may differ: `input.keys({word: "WORD"})` lists the running game's own rows, and `input.key({command: "ROW"})` presses whatever key your profile has.
415 rows with a key; 46 rows have none (not listed); 10 differ from the game's defaults.
Unbound in that profile: DIPLO (default F9); ZOOM_IN2 (default Num3); ZOOM_OUT2 (default Num9); CYCLE_PATRIOT (default ]); CYCLE_SENATE (default [).
Stock keys only; RON Revived's own keys are in revived.md.

## normal play, any selection (203)
- Grave | SYSTEM_TOGGLE_DEBUG_CONSOLE | Toggle Debug Console
- Shift+Grave | SYSTEM_TOGGLE_DEBUG_CONSOLE_2 | Toggle Debug Console
- Alt+F1 | SYSTEM_TOGGLE_DEBUG_CONSOLE_3 | Toggle Debug Console
- Alt+Shift+N | SYSTEM_TOGGLE_MP_STAT_WIN | Toggle MP Stat Win
- Ctrl+Alt+Insert | SYSTEM_TOGGLE_BUILDING_ALPHABLEND | Toggle Building Alphablend
- Ctrl+Alt+F | SYSTEM_SHOW_FRAME_STATS | Show Frame Stats
- Alt+Shift+F | SYSTEM_TOGGLE_FPS_STATS | Toggle FPS Stats
- Ctrl+Alt+S | SYSTEM_SCREENSHOT | Take Screenshot
- Alt+Shift+W | SYSTEM_TOGGLE_WIREFRAME | Toggle Wireframe
- Alt+Pageup | SYSTEM_INCREASE_TERRAIN_DETAIL | Increase Terrain Detail
- Alt+Pagedown | SYSTEM_DECREASE_TERRAIN_DETAIL | Decrease Terrain Detail
- Ctrl+Alt+Pageup | SYSTEM_NEXT_PRIM
- Ctrl+Alt+Pagedown | SYSTEM_PREV_PRIM
- Ctrl+Alt+Home | SYSTEM_NORM_RENDER
- Ctrl+Alt+End | SYSTEM_TOGGLE_TEXTURES
- Ctrl+Alt+L | SYSTEM_TOGGLE_MP_LOG | Toggle MP Log
- Alt+P | SYSTEM_TOGGLE_PATH_SHOW_DEBUG | Toggle Show Path
- Ctrl+Alt+P | SYSTEM_STEP_FRAME | Step Frame
- Ctrl+Alt+D | SYSTEM_TOGGLE_DEBUG_MESSAGES | Toggle Debug Messages
- Alt+K | SYSTEM_TOGGLE_SCENE_PATH | Toggle Scene Path
- Alt+Shift+J | SYSTEM_DEBUG_JUMP_TO_ACTION | Debug Jump To Action
- Alt+J | SYSTEM_DEBUG_JUMP_TO_WAYPOINT | Debug Jump To Waypoint
- Alt+F2 | SYSTEM_DISPLAY_PROFILE | Display Profile
- Alt+F3 | SYSTEM_TOGGLE_PROFILE_RUNNING | Toggle Profile Running
- Ctrl+Alt+M | SYSTEM_TOGGLE_MEM_WINDOW
- Ctrl+Alt+Shift+M | SYSTEM_MEM_PRINT
- Ctrl+Alt+Backspace | SYSTEM_TOGGLE_PARAM_CONSOLE | Toggle Param Console
- Ctrl+Alt+G | SYSTEM_TOGGLE_GAME_CONSOLE | Toggle Game Console
- Ctrl+Alt+Q | SYSTEM_TOGGLE_SCENE_DEBUG | Toggle Scene Debug
- Alt+Q | SYSTEM_TOGGLE_SEE_ALL | Toggle See All
- Alt+Shift+H | SYSTEM_TOGGLE_SCENE_HOT | Toggle Scene Hot
- Alt+O | SYSTEM_TOGGLE_SCENE_BLOCKED | Toggle Scene Blocked
- Alt+Shift+O | SYSTEM_TOGGLE_SCENE_ROADS | Toggle Scene Roads
- Alt+Shift+B | SYSTEM_TOGGLE_SCENE_BEHIND
- Alt+G | SYSTEM_TOGGLE_SCENE_ARMIES | Toggle Scene Armies
- Alt+Shift+D | SYSTEM_CHEAT_ZERO_TECHS | Cheat Zero Techs
- Alt+D | SYSTEM_CHEAT_GIVE_TECHS | Cheat Give Techs
- Ctrl+Alt+= | SYSTEM_INCREASE_NET_RATIO | Increase Net Ratio
- Alt+= | SYSTEM_INCREASE_AI_SPEED | Increase AI Speed
- Ctrl+Alt+- | SYSTEM_DECREASE_NET_RATIO | Decrease Net Ratio
- Alt+- | SYSTEM_DECREASE_AI_SPEED | Decrease AI Speed
- Alt+A | SYSTEM_TOGGLE_AI | Toggle AI
- Alt+Shift+A | SYSTEM_TOGGLE_WATCH_AI | View AI Build Priorities
- Alt+Delete | SYSTEM_DUMP_MEM_PROFILE | Dump Mem Profile
- Ctrl+Alt+F2 | SYSTEM_BUILD_NEW_WORLD | Build New World
- Alt+F3 | SYSTEM_TOGGLE_SCENE_REGIONS | Toggle Scene Regions
- Ctrl+Alt+F5 | SYSTEM_ZERO_RESOURCES | Zero Resources
- Alt+F5 | SYSTEM_INCREASE_RESOURCES | Increase Resources
- Alt+F6 | SYSTEM_SWITCH_POINT_OF_VIEW | Switch Point of View
- Alt+F7 | SYSTEM_INCREASE_POP | Increase Pop
- Ctrl+Alt+F7 | SYSTEM_DECREASE_POP | Decrease Pop
- Alt+F10 | SYSTEM_PLACE_NEW_BUILD | Place New Build
- Alt+F8 | SYSTEM_PLACE_NEW_UNIT | Place New Unit
- Alt+F9 | SYSTEM_HURRY_ACTION | Hurry Action
- Ctrl+Alt+F11 | SYSTEM_DAMAGE_OBJECT | Damage Object
- Alt+F11 | SYSTEM_DAMAGE_OBJECT_REALLY | Damage Object Really
- Alt+Shift+S | SYSTEM_TOGGLE_SCORE_DETAIL | Toggle Score Detail
- Ctrl+Alt+F12 | SYSTEM_END_SCENARIO_TEST | End Scenario Test
- Ctrl+Alt+Z | SYSTEM_SCRIPT_EDITOR | Script Editor
- Ctrl+Alt+X | SYSTEM_SCRIPT_LOG
- Ctrl+Alt+Shift+D | SYSTEM_TOGGLE_DEPTH_COMPLEXITY | Toggle Depth Complexity
- Ctrl+Alt+F10 | SYSTEM_TEST_XML_WINDOW
- Ctrl+Alt+F9 | SYSTEM_RELOAD_XML_WINDOW
- Ctrl+Alt+E | SYSTEM_SCRIPT_EDITOR_EDIT_MODE
- Alt+Shift+E | SYSTEM_SHOW_SCENE_EVENTS
- Ctrl+Alt+A | SYSTEM_DUMP_FRAMERATE | Dump Framerate
- Alt+Up | SYSTEM_HILITE_UP
- Alt+Down | SYSTEM_HILITE_DOWN
- Ctrl+Alt+T | TERRAINDEBUG | Terrain Debug
- F10 | MENU | Game Menu
- F11 | OPTIONS | Game Options
- Ctrl+F10 | OBJECTIVES | Show Objectives
- Space (default Pause) | PAUSE | Pause Game
- P | PAUSE2 | Pause Game
- - | SLOWER | Game Speed Slower
- Subtract | SLOWER2 | Game Speed Slower (2)
- = | FASTER | Game Speed Faster
- Add | FASTER2 | Game Speed Faster (2)
- Backspace | CANNON_TIME | Activate Cannon Time
- Enter | CHAT | Chat
- Shift+Enter | CHAT_ALL | Chat All
- Ctrl+Enter | CHAT_ALLIES | Chat Allies
- Alt+Enter | CHAT_ENEMIES | Chat Enemies
- Insert | PING | Send Signal
- Extra 2 | PING2 | Send Signal (2)
- F5 (default Alt+S) | SYSTEM_SAVE_GAME | Save Game
- F9 (default Alt+L) | SYSTEM_LOAD_GAME | Load Game
- Shift+Q | RESIGN | Resign
- Ctrl+Q | QUIT | Quit
- Esc | CANCEL | Cancel Action
- ] (default Space) | NEXT_MESSAGE | Next Message
- Shift+] (default Shift+Space) | PREV_MESSAGE | Previous Message
- [ (default none) | NEXT_MESSAGE2 | Next Message2
- Shift+[ (default -) | PREV_MESSAGE2 | Previous Message2
- Ctrl+Pageup | MESSAGE_UP | Scroll Message List UP
- Ctrl+Pagedown | MESSAGE_DOWN | Scroll Message List DOWN
- Ctrl+Z | TOGGLE_HELP | Increase Help Text
- Ctrl+Shift+Z | PREV_HELP | Decrease Help Text
- Ctrl+Alt+1 | OPTIONS_HELP_LOW | Set Help Detail to LOW
- Ctrl+Alt+2 | OPTIONS_HELP_MEDIUM | Set Help Detail to MEDIUM
- Ctrl+Alt+3 | OPTIONS_HELP_HIGH | Set Help Detail to HIGH
- F12 | NEXT_DATA | Next Data Display
- Shift+F12 | PREV_DATA | Previous Data
- Alt+Shift+1 | STAT_NORMAL | Data Display: POLITICAL
- Alt+Shift+2 | STAT_ECONOMY | Data Display: ECONOMY
- Alt+Shift+3 | STAT_MARKET | Data Display: MARKET
- Alt+Shift+4 | STAT_MILITARY | Data Display: MILITARY
- Alt+Shift+5 | STAT_LIBRARY | Data Display: CITIES
- Alt+Shift+6 | STAT_TECHNOLOGY | Data Display: UPGRADES
- Alt+Shift+7 | STAT_GROUPS | Data Display: GROUPS
- Alt+Shift+8 | STAT_DIPLOMACY | Data Display: DIPLOMACY
- Alt+Shift+9 | STAT_WONDERS | Data Display: WONDERS
- Alt+Shift+0 | STAT_OFF | Turn off Data Display
- Alt+I | TOGGLE_IFACE_MAIN | Toggle Main Interface
- Alt+R | TOGGLE_IFACE_RESOURCES | Toggle Resources Interface
- Alt+E | TOGGLE_IFACE_INFRA | Toggle Infrastructure Interface
- Alt+M | TOGGLE_IFACE_MARKET | Toggle Market Interface
- Shift+Y | TOGGLE_ADVANCED | Toggle Advanced Menu
- Alt+C | TOGGLE_FF_COLORS | Toggle Friend/Foe Colors
- Ctrl+Y | TOGGLE_CITY_NAMES | Toggle City Names
- Alt+U | TOGGLE_BEHIND | Toggle Units Behind Buildings
- Alt+T | TOGGLE_TAUNTS | Toggle Audio Taunts
- Pagedown | ZOOM_IN | Zoom In
- Pageup | ZOOM_OUT | Zoom Out
- Wheel Up | ZOOM_IN3 | Zoom In (3)
- Wheel Down | ZOOM_OUT3 | Zoom Out (3)
- Delete | DISBAND | Unit/Building: Disband/Raze
- Ctrl+Delete | DISBAND_ALL | Unit: Disband ALL
- Ctrl+Left | LEFT | Unit: Rotate Formation Left
- Ctrl+Right | RIGHT | Unit: Rotate Formation Right
- Ctrl+Down | DOWN | Unit: Formation Step Back
- J | EJECT_ALL | Unit/Building: Eject All
- Shift+J | BACK_TO_WORK | Building: Back to Work
- \ | QUEUE | Building: Unqueue
- Ctrl+T (default Home) | ALL_CURRENT | Select All of Currently Selected Types
- Tab | CYCLE_RESEARCH | Find Research Building
- C | CYCLE_VILLAGE | Find City
- Ctrl+C | CYCLE_VILLAGE_NOZOOM | Select City, No Zoom
- Shift+C | CYCLE_VILLAGE_ALL | Select All Cities
- L | CYCLE_LIBRARY | Find Library
- Ctrl+L | CYCLE_LIBRARY_NOZOOM | Select Library, No Zoom
- Shift+L | CYCLE_LIBRARY_ALL | Select All Libraries
- N | CYCLE_MARKET | Find Market
- Ctrl+N | CYCLE_MARKET_NOZOOM | Select Market, No Zoom
- Shift+N | CYCLE_MARKET_ALL | Select All Markets
- K | CYCLE_BARRACKS | Find Barracks
- Ctrl+K | CYCLE_BARRACKS_NOZOOM | Select Barracks, No Zoom
- Shift+K | CYCLE_BARRACKS_ALL | Select All Barracks
- S | CYCLE_STABLE | Find Stable or Auto Plant
- Ctrl+S | CYCLE_STABLE_NOZOOM | Select Stable, No Zoom
- Shift+S | CYCLE_STABLE_ALL | Select All Stables
- O | CYCLE_SIEGEFACTORY | Find Siege Factory
- Ctrl+O | CYCLE_SIEGEFACTORY_NOZOOM | Select Siege Factory, No Zoom
- Shift+O | CYCLE_SIEGEFACTORY_ALL | Select All Siege Factories
- D | CYCLE_DOCK | Find Dock/Shipyard
- Ctrl+D | CYCLE_DOCK_NOZOOM | Select Dock, No Zoom
- Shift+D | CYCLE_DOCK_ALL | Select All Docks
- I | CYCLE_AIRBASE | Find Airbase
- Ctrl+I | CYCLE_AIRBASE_NOZOOM | Select Airbase, No Zoom
- Shift+I | CYCLE_AIRBASE_ALL | Select All Airbases
- X | CYCLE_SILO | Find Missile Silo
- Ctrl+X | CYCLE_SILO_NOZOOM | Select Missile Silo, No Zoom
- Shift+X | CYCLE_SILO_ALL | Select All Missile Silos
- U | CYCLE_UNIVERSITY | Find University
- Ctrl+U | CYCLE_UNIVERSITY_NOZOOM | Select University, No Zoom
- Shift+U | CYCLE_UNIVERSITY_ALL | Select All Universities
- , | CYCLE_MILITARY | Find Military Unit/Group
- Ctrl+, | CYCLE_MILITARY_NOZOOM | Select Military Unit, No Zoom
- Shift+, | ALL_MILITARY | Select All Military Units
- . | CYCLE_PEASANT | Find Idle Citizen
- Ctrl+. | CYCLE_PEASANT_NOZOOM | Select Idle Citizen, No Zoom
- Shift+. | ALL_PEASANT | Select All Idle Citizens
- / | CYCLE_GENERAL | Find General
- Ctrl+/ | CYCLE_GENERAL_NOZOOM | Select General, No Zoom
- Shift+/ | ALL_GENERAL | Select All Generals
- ' | CYCLE_SCOUT | Find Scout
- Ctrl+' | CYCLE_SCOUT_NOZOOM | Select Scout, No Zoom
- Shift+' | ALL_SCOUT | Select All Scouts
- ; | CYCLE_SPY | Find Spy
- Ctrl+; | CYCLE_SPY_NOZOOM | Select Spy, No Zoom
- Shift+; | ALL_SPY | Select All Spies
- - | CYCLE_SUPPLY_NOZOOM | Select Supply Wagon, No Zoom
- - | ALL_SUPPLY | Select All Supply Wagons
- Alt+. | CYCLE_NONIDLE_PEASANT | Find Any Citizen
- Shift+. | ALL_NONIDLE_PEASANT | Select All Citizens
- Ctrl+. | NOZOOM_NONIDLE_PEASANT | Select Any Citizen, No Zoom
- - (default Ctrl+]) | CYCLE_PATRIOT_NOZOOM | Select Patriot, No Zoom
- - | CYCLE_FORT_NOZOOM | Select Fort, No Zoom
- - | CYCLE_FORT_ALL | Select All Forts
- - | CYCLE_TOWER_NOZOOM | Select Tower, No Zoom
- - | CYCLE_TOWER_ALL | Select All Towers
- - (default Ctrl+[) | CYCLE_SENATE_NOZOOM | Select Senate, No Zoom
- - | CYCLE_TEMPLE_NOZOOM | Select Temple, No Zoom
- - | CYCLE_TEMPLE_ALL | Select All Temples
- - | CYCLE_MERCHANT_NOZOOM | Select Idle Merchant, No Zoom
- - | ALL_MERCHANT | Select All Idle Merchants
- - | CYCLE_FISHERMAN_NOZOOM | Select Idle Fisherman, No Zoom
- - | ALL_FISHERMAN | Select All Idle Fishermen
- Ctrl+Home | SELECT_DAMAGED | Select All Damaged Units
- Shift+Home | FILTER_DAMAGED | Filter Selection for Damaged Units
- Alt+Home | FILTER_ONSCREEN | Filter Selection for Units on Screen
- Ctrl+Alt+[ | SYSTEM_MARWAN_START
- Ctrl+Alt+] | SYSTEM_MARWAN_STOP

## normal play, with Airbase selected (12)
- F | AIRBASE_FIGHTER | Airbase: Create Fighter
- Ctrl+F | AIRBASE_FIGHTER_UPGRADE | Airbase: Upgrade Fighter
- B | AIRBASE_BOMBER | Airbase: Create Bomber
- Ctrl+B | AIRBASE_BOMBER_UPGRADE | Airbase: Upgrade Bomber
- H | AIRBASE_HELICOPTER | Airbase: Create Helicopter
- Ctrl+H | AIRBASE_HELICOPTER_UPGRADE | Airbase: Upgrade Helicopter
- Y | AIRBASE_RECALL | Airbase: Recall All Aircraft
- E | AIRBASE_REPEAT | Airbase: Toggle Repeat Orders
- Alt+F | AIRBASE_FIGHTERS | Airbase: Select All Fighters
- Alt+B | AIRBASE_BOMBERS | Airbase: Select All Bombers
- Alt+H | AIRBASE_HELIS | Airbase: Select All Helicopters
- G | AIRBASE_SCRAMBLE | Airbase: Scramble All Aircraft

## normal play, with aircraft selected (3)
- A | AIRSTRIKE | Air Unit: Airstrike
- T | TRANSFER | Air Unit: Transfer
- Y | RETURN | Air Unit: Return to Base

## normal play, with Aircraft Carrier selected (4)
- Ctrl+A | CARRIER_AIRSTRIKE | Aircraft Carrier: Air Mission
- Alt+F | CARRIER_ALLAIR | Aircraft Carrier: Select All Aircraft
- Y | CARRIER_RECALL | Aircraft Carrier: Recall All Aircraft
- E | CARRIER_REPEAT | Aircraft Carrier: Toggle Repeat Orders

## normal play, with Barracks selected (11)
- G | ARMORY_LIGHT | Barracks: Create Light Infantry
- Ctrl+G | ARMORY_LIGHT_UPGRADE | Barracks: Upgrade Light Infantry
- H | ARMORY_HEAVY | Barracks: Create Heavy Infantry
- Ctrl+H | ARMORY_HEAVY_UPGRADE | Barracks: Upgrade Heavy Infantry
- A | ARMORY_ARCHER | Barracks: Create Archer
- Ctrl+A | ARMORY_ARCHER_UPGRADE | Barracks: Upgrade Archer
- F | ARMORY_SPECIAL | Barracks: Create Scout
- Ctrl+F | ARMORY_SPECIAL_UPGRADE | Barracks: Upgrade Scout
- M | ARMORY_FLAME | Barracks: Create Flamethrower
- E | SIEGEFACTORY_GATLING | Barracks: Create Machine Gun
- Ctrl+E | SIEGEFACTORY_GATLING_UPGRADE | Barracks: Upgrade Machine Gun

## normal play, with building selected (3)
- R | GATHER | Building: Set Rally Point
- Shift+R | CLEAR_GATHER | Building: Clear Rally Point
- Q | INFINITE | Building: Toggle Infinite Queue

## normal play, with Citizen selected (8)
- B | BUILD | Citizen: Create Building
- Y | BUILD_MILITARY | Citizen: Create Military Building
- Shift+B | BUILD_MILITARY2 | Citizen: Create Military Building (2)
- W | BUILD_WONDER | Citizen: Create Wonder
- Ctrl+B | BUILD_WONDER2 | Citizen: Create Wonder (2)
- V | REPAIR | Citizen: Repair
- Alt+Z | PEASANT_ALARM | Citizen: Alarm
- Q | PEASANT_TO_ARMS | Citizen: To Arms

## normal play, with Commando selected (2)
- B | SPECIAL_FORCES_SABOTAGE | Special Forces: Sabotage
- V | SPECIAL_FORCES_SNIPER | Special Forces: Sniper

## normal play, with Dock selected (11)
- B | DOCK_SIEGE | Dock: Create Bombardment Ship
- Ctrl+B | DOCK_SIEGE_UPGRADE | Dock: Upgrade Bombardment Ship
- H | DOCK_STANDARD | Dock: Create Heavy Ship
- Ctrl+H | DOCK_STANDARD_UPGRADE | Dock: Upgrade Heavy Ship
- F | DOCK_FIRESHIP | Dock: Create Fireship/Sub
- Ctrl+F | DOCK_FIRESHIP_UPGRADE | Dock: Upgrade Fireship/Sub
- E | DOCK_SCOUT | Dock: Create Light Ship
- Ctrl+E | DOCK_SCOUT_UPGRADE | Dock: Upgrade Light Ship
- A | DOCK_CARRIER | Dock: Create Carrier
- Ctrl+A | DOCK_CARRIER_UPGRADE | Dock: Upgrade Carrier
- T | DOCK_FISHERMEN | Dock: Create Fishermen

## normal play, with Fort selected (4)
- A | UPGRADE_FORT | Fort: Upgrade
- B | UPGRADE_FORT2 | Fort: Upgrade Spy/General Bonus
- F | FORT_GENERAL | Fort: Create General
- H | FORT_SPY | Fort: Create Spy

## normal play, with General selected (4)
- Q | GENERAL_FORCED_MARCH | General: Forced March
- V | GENERAL_AMBUSH | General: Ambush
- Y | GENERAL_DECOY | General: Create Decoy
- B | GENERAL_ENTRENCH | General: Entrench

## normal play, with Granary selected (2)
- A | UPGRADE_FOOD | Granary: Upgrade Food Production
- B | UPGRADE_GRANARY2 | Granary: Upgrade Foot Troops Bonus

## normal play, with land or sea units selected (4)
- G | GARRISON | Unit: Garrison
- T | TRANSPORT | Unit: Toggle Auto Transport
- R | GUARD | Unit: Guard
- A | ATTACK_TO | Unit: Attack To

## normal play, with Library selected (5)
- Q | LIBRARY_AGE | Library: Research Age Advance
- W | LIBRARY_MILITARY | Library: Research Military
- E | LIBRARY_CIVIC | Library: Research Civic
- R | LIBRARY_COMMERCE | Library: Research Commerce
- T | LIBRARY_SCIENCE | Library: Research Science

## normal play, with Lumber Mill selected (2)
- A | UPGRADE_TIMBER | Lumber Mill: Upgrade Timber Production
- B | UPGRADE_LUMBER2 | Lumber Mill: Upgrade Buildings Bonus

## normal play, with Market selected (10)
- V | MARKET_CARAVAN | Market: Create Caravan
- B | MARKET_MERCHANT | Market: Create Merchant
- F | SELL_FOOD | Market: Sell 100 Food
- Shift+F | BUY_FOOD | Market: Buy 100 Food
- T | SELL_TIMBER | Market: Sell 100 Timber
- Shift+T | BUY_TIMBER | Market: Buy 100 Timber
- M | SELL_METAL | Market: Sell 100 Metal
- Shift+M | BUY_METAL | Market: Buy 100 Metal
- G | SELL_OIL | Market: Sell 100 Oil
- Shift+G | BUY_OIL | Market: Buy 100 Oil

## normal play, with Militia selected (1)
- Q | MILITIA_CIVILIAN | Militia: Civilian

## normal play, with Missile Silo selected (5)
- B | SILO_GROUND | Missile Silo: Attack Ground
- H | SILO_NUKE | Silo: Create Nuke
- Ctrl+H | SILO_NUKE_UPGRADE | Silo: Upgrade Nuke
- G | SILO_ROCKET | Silo: Create Rocket/Cruise
- Ctrl+G | SILO_ROCKET_UPGRADE | Silo: Upgrade Rocket/Cruise

## normal play, with Scholar selected (1)
- Q | SCHOLAR_TO_ARMS | Scholar: To Arms

## normal play, with Scout selected (1)
- W | SPECIAL_FORCES_COUNTERINTEL | Scout: Counterintelligence

## normal play, with Senate selected (2)
- A | UPGRADE_SENATE | Senate: Research Totalitarian Government
- B | UPGRADE_SENATE_2 | Senate: Research Consensus Government

## normal play, with Siege Factory selected (5)
- B | SIEGEFACTORY_SIEGE | Siege Factory:  Create Siege/Cannon
- Ctrl+B | SIEGEFACTORY_SIEGE_UPGRADE | Siege Factory:  Upgrade Siege/Cannon
- W | SIEGEFACTORY_WAGON | Siege Factory:  Create Supply Wagon
- A | SIEGEFACTORY_AA | Factory: Create Anti-Aircraft Gun
- Ctrl+A | SIEGEFACTORY_AA_UPGRADE | Factory: Upgrade Anti-Aircraft Gun

## normal play, with Small City selected (8)
- V | VILLAGE_PEASANT | City: Create Citizen
- Y | VILLAGE_ALL_CLEAR | City: All Clear
- Z | VILLAGE_ALARM | City: Alarm
- E | VILLAGE_RENAME | City: Rename
- F | VILLAGE_GATHER_FARM | City: Rally point on farm(s)
- W | VILLAGE_GATHER_WOOD | City: Rally point on woodcutter(s)
- M | VILLAGE_GATHER_MINE | City: Rally point on mine(s)
- A | VILLAGE_GATHER_ALL | City: Rally point on resource buildings

## normal play, with Smelter selected (2)
- A | UPGRADE_METAL | Smelter: Upgrade Metal Production
- B | UPGRADE_SMELTER2 | Smelter: Upgrade Supply Bonus

## normal play, with Spy selected (3)
- B | SPY_BRIBE | Spy: Bribe Enemy
- W | SPY_COUNTERINTEL | Spy: Counterintelligence
- Y | SPY_INFORMER | Spy: Informer

## normal play, with Stable selected (8)
- G | STABLE_LIGHT | Stable: Create Light Cavalry
- Ctrl+G | STABLE_LIGHT_UPGRADE | Stable: Upgrade Light Cavalry
- H | STABLE_HEAVY | Stable: Create Heavy Cavalry
- Ctrl+H | STABLE_HEAVY_UPGRADE | Stable: Upgrade Heavy Cavalry
- A | STABLE_ARCHER | Stable: Create Horse Archer
- Ctrl+A | STABLE_ARCHER_UPGRADE | Stable: Upgrade Horse Archer
- M | STABLE_ELEPHANT | Stable: Create War Elephant
- Ctrl+M | STABLE_ELEPHANT_UPGRADE | Stable: Upgrade War Elephant

## normal play, with Temple selected (2)
- A | UPGRADE_TEMPLE | Temple: Upgrade Religion
- B | UPGRADE_TEMPLE_2 | Temple: Upgrade Taxation

## normal play, with Tower selected (2)
- A | TOWER_MILITIA_UPGRADE | Tower: Upgrade Militia
- B | TOWER_ALLEGIANCE | Tower: Upgrade Allegiance

## normal play, with units selected (20)
- Ctrl+E | AUTO_EXPLORE | Unit: Auto Explore
- Z | PATROL | Unit: Patrol
- M | MOVE_TO | Unit: Move To
- F | FORWARD | Unit: Forward
- Ctrl+Up | FORWARD2 | Unit: Forward (2)
- H | HALT | Unit: Halt
- B | ATTACK_GROUND | Unit: Bombard
- Alt+F | FORM | Unit: Change Formation
- Alt+N | FORM_LINE | Unit: Line Formation
- Alt+V | FORM_REFUSED | Unit: Refused Formation
- Alt+W | FORM_ENVELOP | Unit: Envelop Formation
- Alt+Shift+R | FORM_E_RIGHT | Unit: Echelon Right Formation
- Alt+Shift+L | FORM_E_LEFT | Unit: Echelon Left Formation
- Shift+T | STANCE | Unit: Next Stance
- Shift+A | STANCE_AGGRESSIVE | Unit: Aggressive Stance
- Shift+R | STANCE_RAID | Unit: Raid Stance
- Shift+Z | STANCE_RAZE | Unit: Raze Stance
- Shift+E | STANCE_DEFENSIVE | Unit: Defensive Stance
- Shift+G | STANCE_STANDGROUND | Unit: Stand Ground
- Shift+H | STANCE_HOLDFIRE | Unit: Hold Fire Stance

## normal play, with University selected (2)
- A | UPGRADE_KNOWLEDGE | University: Upgrade Knowledge Production
- V | UNIVERSITY_SCHOLAR | University: Create Scholar

## build menu, any selection (25)
- A | BUILD_AIRDEFENSE | Build Air Defense
- F | BUILD_FARM | Build Farm
- G | BUILD_GRANARY | Build Granary
- M | BUILD_MINE | Build Mine
- H | BUILD_SMELTER | Build Smelter
- U | BUILD_UNIVERSITY | Build University
- W | BUILD_WOODCUTTER | Build Woodcutter's Camp
- J | BUILD_SAWMILL | Build Lumber Mill
- Z | BUILD_OILWELL | Build Oil Well
- Q | BUILD_REFINERY | Build Refinery
- N | BUILD_MARKET | Build Market
- K | BUILD_BARRACKS | Build Barracks
- S | BUILD_STABLE | Build Stable
- O | BUILD_SIEGEFACTORY | Build Siege Factory
- C | BUILD_VILLAGE | Build City
- E | BUILD_TEMPLE | Build Temple
- L | BUILD_LIBRARY | Build Library
- R | BUILD_FORT | Build Fort/Castle/Fortress/Redoubt
- T | BUILD_TOWER | Build Tower/Keep/Stockade/Bunker
- I | BUILD_AIRBASE | Build Airbase
- D | BUILD_DOCK | Build Dock
- X | BUILD_SILO | Build Missile Silo
- [ | BUILD_SENATE | Build Senate
- B | NEXT | Next Buildings Screen
- Shift+B | BACK | Previous Buildings Screen

## script editor, any selection (40)
- Ctrl+L | MENU_SELECT_FILE | Script Editor: Loaded Scripts
- Ctrl+N | MENU_NEW | Script Editor: New (Blank File)
- Ctrl+Shift+N | MENU_NEW_TEMP | Script Editor: New Scenario Script
- Ctrl+O | MENU_LOAD | Script Editor: Open
- Ctrl+S | MENU_SAVE | Script Editor: Save
- Ctrl+Shift+S | MENU_SAVE_AS | Script Editor: Save As...
- Ctrl+W | MENU_CLOSE | Script Editor: Close Script
- Esc | MENU_EXIT | Script Editor: Exit Editor
- Ctrl+Z | MENU_UNDO | Script Editor: Undo
- Ctrl+Y | MENU_REDO | Script Editor: Redo
- Ctrl+C | MENU_COPY | Script Editor: Copy
- Ctrl+X | MENU_CUT | Script Editor: Cut
- Ctrl+V | MENU_PASTE | Script Editor: Paste
- Ctrl+A | MENU_SELECT_ALL | Script Editor: Select All
- Ctrl+G | MENU_SCROLL_TO_LINE | Script Editor: Go To Line...
- Ctrl+T | MENU_SCROLL_TO_TRIGGER | Script Editor: Scroll to trigger
- Ctrl+R | MENU_SCROLL_TO_SCRIPT | Script Editor: Scroll to script
- Ctrl+F9 | MENU_BREAKPOINTS | Script Editor: Breakpoints
- F9 | MENU_TOGGLE_BREAK | Script Editor: Toggle Break
- Shift+F9 | MENU_REMOVE_BREAKS | Script Editor: Remove All Breaks
- Ctrl+F | MENU_FIND | Script Editor: Find...
- F3 | MENU_FIND_NEXT | Script Editor: Find Next
- Ctrl+H | MENU_REPLACE | Script Editor: Replace...
- Ctrl+Shift+O | MENU_TOGGLE_OUTPUT | Script Editor: Output Log
- Ctrl+Alt+X | MENU_SHOW_LOG | Script Editor: Game Script Log
- F1 | MENU_INSERT_FUNC | Script Editor: Add Function...
- F2 | MENU_INSERT_TRIGGER | Script Editor: Add Trigger...
- Ctrl+1 | MENU_WATCH_STATICS | Script Editor: Watch Static Variables
- Ctrl+2 | MENU_WATCH_LOCALS | Script Editor: Watch Local Variables
- Ctrl+3 | MENU_WATCH_TRIGGERS | Script Editor: Watch Triggers
- Ctrl+4 | MENU_WATCH_CUSTOM | Script Editor: Custom Watch
- Ctrl+5 | MENU_WATCH_RETURNS | Script Editor: Watch Return Values
- F4 | MENU_COMPILE | Script Editor: Compile
- F5 | MENU_RUN | Script Editor: Run
- F11 | MENU_STEP_INTO | Script Editor: Step Into
- F10 | MENU_STEP_OVER | Script Editor: Step Over
- Shift+F11 | MENU_STEP_OUT | Script Editor: Step Out
- F8 | MENU_STEP_TO_TRIGGER | Script Editor: Step To Trigger
- Ctrl+F10 | MENU_STEP_TO_LINE | Script Editor: Run To Line
- Ctrl+F5 | MENU_STOP | Script Editor: Stop
