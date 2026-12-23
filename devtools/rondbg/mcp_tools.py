"""The rondbg MCP tool table: one entry per tool, mapped to a daemon op (see mcp_server.py).

Each entry: name, description (for the agent), inputSchema (JSON Schema object), op (daemon op name),
timeout (seconds for the daemon reply, or a callable args -> seconds). Not exposed: shutdown, restore,
window (they act on the daemon or the person's screen, not on the game the agent is driving).
"""
from diplomacy import VERBS as DIPLOMACY_VERBS
from rules import SIGHT_TOGGLE
from campaign import VERBS as CAMPAIGN_VERBS, WAIT_MAX_S as CAMPAIGN_WAIT_MAX_S
from orders import VERBS_ALL as ORDER_VERBS
from incidentfiles import (FILES as INCIDENT_FILES, GUESS_MAX as INCIDENT_GUESS_MAX, READ as INCIDENT_READ,
                           READ_MAX as INCIDENT_READ_MAX)
import planclient
import plantool

DEFAULT_TIMEOUT = 60


def _schema(props=None, required=()):
    """A tool's inputSchema: an object with these properties and no others."""
    return {'type': 'object', 'properties': props or {}, 'required': list(required), 'additionalProperties': False}


# One property of each JSON Schema type, with its description (kw: enum, default, ...).
def _s(desc, **kw):
    return dict(kw, type='string', description=desc)


def _i(desc, **kw):
    return dict(kw, type='integer', description=desc)


def _n(desc, **kw):
    return dict(kw, type='number', description=desc)


def _b(desc, **kw):
    return dict(kw, type='boolean', description=desc)


def _strs(desc):
    return {'type': 'array', 'items': {'type': 'string'}, 'description': desc}


XY = 'Game client pixels, as in the screenshot (0,0 = top left).'
INPUT = (' Input goes to the game window only; refused in multiplayer unless online. During a match: refused on '
         'Play-by-Wire (orders only); on Hybrid only when no order or button press can do it, with why.')
WHY = _s('Hybrid, during a match: which order could not do it, in a few words (kept in the Agent actions log as '
         '"by hand").')
SAVE = _b('Allow a Save in the game\'s save window, only when the person asked for one in a message: a Save in a '
         'match the engine started ends the match.', default=False)
BUTTON = _s('Mouse button.', enum=['left', 'right'], default='left')
WRITE = _b('Must be true: confirms you mean to change game memory.')
MAX = _i('Most lines to return.', default=20)
_TAKE = {'type': 'object', 'description': 'Instead of ids, the engine picks your units: {count, job (as roster shows '
         'it), city, type, near (a city name)}, all optional. No count: all that fit; gather fills the target\'s free room '
         '(1 if unknown), repair takes 1, build up to 2. The reply\'s took names them.'}
# What the two switches (Play: Wire | Hybrid | LMH; Matrix Vision: off | on) do to a tool during a match; outside a match
# neither limits anything (rules.MODE_TABLE).
WIRE_ONLY = ' Refused on Play-by-LMH during a match (LMH acts by mouse and hotkeys).'
READS = ' Refused on Play-by-LMH with Matrix Vision off during a match.'


def _raw(limit):
    """The switch sentence of a raw engine tool: in full with Matrix Vision on, limited with it off, refused on LMH with it
    off."""
    return ' During a match: in full with Matrix Vision on; with Matrix Vision off %s; refused on Play-by-LMH with Matrix Vision off.' % limit


PATHS = ('named paths of your own side, the clock, the interface and the settings only (another player\'s records, '
         'objects not seen now and raw addresses refused)')
CALLS = 'calls about your own or seen objects shown, the rest only counted as hidden'


# every start lets SteamAPI_Init run unless steam=false (docs/debug-sessions.md "Steam"); online always has it
STEAM = _b('Let SteamAPI_Init run (Steam on; without it no mod loads). false keeps Steam out; an online start '
           'always has it.', default=True)


# start's reply timeout: eight times its hang deadline plus 180 s (the same as the CLI's).
def _start_timeout(a):
    return int(a.get('deadline', 30)) * 8 + 180


TOOLS = [
    # -- lifecycle -------------------------------------------------------------------------------
    {'name': 'status', 'op': 'status', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Daemon and game state: running or not, pid, exe variant, run folder, game frame.',
     'inputSchema': _schema()},
    {'name': 'start', 'op': 'start', 'timeout': _start_timeout,
     'description': 'Start the stock game with test settings (headless and drawing by default; settings files '
                    'backed up and restored by stop). autostart=true goes straight into a match. Returns when '
                    'the game window is up or the start fails. A single-player start plays on Hybrid with '
                    'Matrix Vision on; only the user flips the switches.',
     'inputSchema': _schema({
         'autostart': _b('autostart.ini USEAUTOSTART=1: start a match directly, no menus.', default=False),
         'solo': _b('A match with no opponent, the player alone on the map (numberofplayers=0; implies '
                    'autostart).', default=False),
         'set': _strs('Autostart option overrides, each "KEY=VALUE" (option names in the game\'s language).'),
         'switches': _strs('Command-line words for the game, e.g. "-automation" (removes blocking pop-ups).'),
         'steam': STEAM,
         'online': _b('Online multiplayer: Steam on, starts at the main menu, on Hybrid with Matrix Vision off (in a '
                      'match orders first, the mouse and keys when no order can do it, until the user flips a switch). Join only '
                      'a game the user names.', default=False),
         'loud': _b('No quiet settings: own window mode, sound, focus. Avoid unless asked.', default=False),
         'logs': _b('rise.ini AllowLogs=1 and copy Logs\\ into the run folder.', default=False),
         'reveal': _b('rise2.ini StartReveal=1 (whole map visible).', default=False),
         'deadline': _i('Seconds before a windowless, idle start counts as a hang.', default=30),
         'trace': _strs('Functions to trace from the first instruction (names from the symbols).'),
         'n': _i('Calls to record per trace function.', default=20),
         'unpause': _b('Once the match plays, unpause it if it starts paused.', default=False),
         'loads': _b('Log every library load attempt from the first instruction.', default=False),
         'headless': _b('Hidden (cloaked) window that still draws. false = a normal quiet window.', default=True),
         'draw': _b('false = headless without drawing (speed measurements; screenshots stay blank).',
                    default=True),
         'size': _s('Window and picture size, WxH.', default='1920x1080'),
         'activation': _s('How the game is kept active while hidden.', enum=['pointer', 'patch'],
                          default='pointer'),
     })},
    {'name': 'stop', 'op': 'stop', 'timeout': 90,
     'description': 'Stop the game and restore the settings files.',
     'inputSchema': _schema()},
    {'name': 'restart', 'op': 'restart', 'timeout': 640,
     'description': "Stop the game and start the same match again from the beginning: the last start's settings "
                    'with every setup option and nation pinned to what the running match drew, and the map seed '
                    'compared afterwards.',
     'inputSchema': _schema()},
    {'name': 'quick_match', 'op': 'quick_match', 'timeout': 640,
     'description': 'Close any running game and start a Random Quick Match: 2 to 8 players (you and 1 to 7 computer '
                    'players) on random nations, every player on a fixed team (at least two teams), a random map, '
                    "map size and rules from the game's own lists, the victory always Conquest (the match ends "
                    "only when one alliance is left) and the speed Normal (never an ending age at or below the starting "
                    'age, the shortest time limits or a map too small for the players); you play on Hybrid with '
                    "Matrix Vision on (only the user flips the switches). The reply names the roll; restart replays the same match. The viewer's Random Quick "
                    'Match does the same.',
     'inputSchema': _schema({'seed': _i('The roll: the same roll starts the same match. Default: a new roll.'),
                             'steam': STEAM})},
    {'name': 'ctw', 'op': 'ctw', 'timeout': 400,
     'description': 'Close any running game and start a new Conquer the World campaign (The Entire World) through '
                    "the game's menus, up to the strategic map; each screen is checked. state then shows the "
                    "campaign (round, age, territories, every nation's stance). The viewer's Start a New CtW Game "
                    'button does the same as the Americans.',
     'inputSchema': _schema({'nation': _s('The nation to play: a row the nation list shows without scrolling '
                                          '(Americans to Germans).', default='Americans'),
                             'steam': STEAM})},
    {'name': 'menu', 'op': 'menu', 'timeout': 30 * 8 + 180,
     'description': "Close any running game and start the game at its main menu (the window's Start the Game (Main "
                    'Menu)). For you: headless, on Play-by-LMH, the Play switch locked there until a battle starts '
                    '(then the user may flip it); play the menus by look, mouse and hotkeys. player "you" opens it '
                    'for the person to play themselves (You play: you then only read and talk).',
     'inputSchema': _schema({'player': _s('Who plays it.', enum=['agent', 'you'], default='agent'),
                             'steam': STEAM})},
    {'name': 'mark', 'op': 'mark', 'timeout': DEFAULT_TIMEOUT,
     'description': 'While a game runs (every start is recorded, whoever plays): mark this moment in its session, a '
                    'screenshot with the frames before it and a line in the timeline. Use it when the person asks '
                    'you to note something; in their own game (You play) never act. severe=true: the severe mark, '
                    'only when the person asks for it: an incident folder of its own with a dump, and a SEVERE '
                    'PROBLEM message to you (rules/incident.md).',
     'inputSchema': _schema({'severe': _b('The severe mark: an incident folder with a dump, not just a shot.',
                                          default=False)})},
    {'name': 'units', 'op': 'units', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Units in text instead of a picture: the units of a player grouped by type, with tile '
                    'positions, ids and how many are hurt; for you also your buildings (type, id, tile, queue '
                    'length): the ids order train / research / rally / eject and can take. enemies=true adds every '
                    'other player (their buildings: seen). With Matrix Vision off '
                    'another player\'s units only when your player sees them now; with Matrix Vision on all of them: the seen '
                    'ones as they show with Matrix Vision off, the rest under a line marked [engine] (each of their lines '
                    'marked).' + READS,
     'inputSchema': _schema({'who': _i('Player number (default yours).'),
                             'enemies': _b('Every other player too.', default=False),
                             'idle': _b('Only your idle Citizens, and the City Center button that sends them to '
                                        'work.', default=False)})},
    {'name': 'roster', 'op': 'roster', 'timeout': DEFAULT_TIMEOUT,
     'description': 'What every unit of yours does and where, grouped with ids: Citizens by city and work, the army by '
                    'place and task, and the idle by class: Citizens with the nearest free work, Merchants with the '
                    'free rare resources, Scouts, military, ships, aircraft, others. With city, job or id: a line for '
                    'each unit. Job idle alone: the idle lines.' + READS,
     'inputSchema': _schema({'city': _s('Your city, by name.'),
                             'job': _s('gather, build, repair, move, attack, guard, inside, other or idle; or food, '
                                       'timber, metal, knowledge, oil; or farms, wood, mine.'),
                             'id': _i('One unit of yours.'),
                             'max': _i('With a filter: the units listed.', default=40)})},
    {'name': 'group', 'op': 'group', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Your forces as named groups, one per task, as a person keeps control groups. ids alone saves a '
                    'new group named for its make-up (infantry-1, cavalry-1, support-1, artillery-1, mixed-army-1, '
                    "mixed-navy-1 ...: the game's own rule); name + ids saves or replaces that group; add=true adds "
                    'the units to it (they leave their old groups, a group left empty is removed: that is how groups '
                    'merge); rename gives it a task name (attack-blue, defend-city, reinforce-cavalry-3); drop removes '
                    'it; nothing lists them with members by type, centre and last order. A unit is in one group at a '
                    'time; the dead leave. Then @NAME works wherever ids are taken (order, army, options, camera, '
                    "board). For this match only; not the game's Ctrl+number groups.",
     'inputSchema': _schema({'name': _s('The group name (letters, digits, - and _); leave it out with ids to name '
                                        'the group for its make-up.'),
                             'ids': _s('Unit ids (or @OTHER), space-separated.'),
                             'add': _b('Add the units to the group instead of replacing it.', default=False),
                             'rename': _s('A new name for the group (its task).'),
                             'drop': _b('Remove the group.', default=False)})},
    {'name': 'can', 'op': 'can', 'timeout': DEFAULT_TIMEOUT,
     'description': "What your buildings can queue now, without selecting them: for each building (ids from units) "
                    "the unit types and techs it makes, each with its cost and yes, or why not (not available to you "
                    "yet, already researched or being researched, too few resources, the building's queue full), "
                    "from the game's own checks. Names exactly as order train / research --type takes them. Your "
                    "own buildings only." + READS,
     'inputSchema': _schema({'ids': _s('Your building ids, space-separated (as units lists them).')},
                            required=['ids'])},
    {'name': 'cities', 'op': 'cities', 'timeout': 120,
     'description': "Each of your cities in one call: the buildings in it, and what it can still have, one of each "
                    "building: the types your Citizens' build menu offers now that the city has none of, each with "
                    "the nearest free spot to the city centre (or no room); buildings not available yet and the "
                    "Wonders you can build listed apart. Build one with order build (type, city, ids)." + READS,
     'inputSchema': _schema({})},
    {'name': 'playcheck', 'op': 'playcheck', 'timeout': DEFAULT_TIMEOUT,
     'description': "The play rules checked against your match now: unit-production buildings outside the city "
                    "circles, camps, mines and farms inside one (only there does the city's Lumber Mill, Smelter "
                    "or Granary help them), a Merchant on every rare resource in your territory, no idle "
                    "Citizens, Caravans once you have two cities. Each rule holds or is broken, with the building, "
                    "unit or rare resource and the fix; then the rules the engine cannot check. The same check "
                    "comes by itself at 1:00 game time and every 2 game minutes after (3:00, 5:00 ...) as a PLAY "
                    "CHECK block on your replies." + READS,
     'inputSchema': _schema({})},
    {'name': 'sites', 'op': 'sites', 'timeout': DEFAULT_TIMEOUT,
     'description': "Where a building of yours can stand, in one call instead of probing tiles: every tile in your "
                    "city's radius asked with the game's own placement check, the free spots best first (camps and "
                    "mills by the trees near, mines and smelters by the mountains near, the rest nearest the centre), "
                    "each with its tile. A city itself (Small City, no tile): the ground round your cities, by the "
                    "forest, mountain and open ground its circle would hold. Or near a tile (x, y). order build with city (and no tile) takes the first "
                    "spot itself." + READS,
     'inputSchema': _schema({'type': _s('The building, as options page build names it.'),
                             'city': _s('Your city: its index or part of its name (default your first city).'),
                             'x': _i('Instead of a city: near this tile x.'), 'y': _i('... and tile y.'),
                             'max': _i('How many spots.', default=5)}, required=['type'])},
    {'name': 'options', 'op': 'options', 'timeout': DEFAULT_TIMEOUT,
     'description': "The buttons the game shows for your objects, as if you had selected them, without touching the "
                    "person's selection or panel: upgrades (under your nation's own unit names), training, research, "
                    "abilities, Market buy/sell, the City Center's 'send idle Citizens' buttons, the endless queue. "
                    "Each button by the exact name `order use` presses, with yes and its cost, or why not. Ask this "
                    "instead of guessing type names. ids: one or more buildings (each on its own) or units (one group). "
                    "page: build, military or wonders for a Citizen's build menu." + READS,
     'inputSchema': _schema({'ids': _s('Your building ids, or unit ids, space-separated (as units lists them).'),
                             'page': _s("main (default), or a Citizen's build menu page: build, military, wonders.")},
                            required=['ids'])},
    {'name': 'board', 'op': 'board', 'timeout': DEFAULT_TIMEOUT,
     'description': 'The battlefield in text: a map (the whole map in at most 48 columns, or around a group, an '
                    'object or a tile at one character per tile) and a key: enemy defences with their reach in '
                    'tiles, cities, enemy armies, your groups (group) with their last orders, each with its '
                    'distance from your nearest force, and what changed since your last board. Call it before '
                    'an attack (around=the target). With Matrix Vision off only what your player sees or '
                    'remembers (buildings as last seen, units for 60 s); on, all of it, the unseen marked [engine]. '
                    'The same board sends BOARD: lines with your replies when something matters (a group in a '
                    "defence's reach, enemies closing in, a defence found, soldiers in no group)." + READS,
     'inputSchema': _schema({'around': _s('A group @NAME, an id, PLAYER:ID, or x,y (default: the whole map).'),
                             'radius': _i('Tiles around (with around).', default=12)})},
    {'name': 'seen', 'op': 'seen', 'timeout': DEFAULT_TIMEOUT,
     'description': 'The other players\' units and buildings in text, with ids and tiles. With Matrix Vision off only what '
                    'your player sees now (the game\'s own sight tests: units in sight, buildings in sight now, '
                    'allies\' when their sight is shared); with Matrix Vision on all of them, each line your player would not '
                    'see marked [engine].' + READS,
     'inputSchema': _schema({'who': _i('One player (default every other player still in the game).'),
                             'max': _i('Most lines per player.', default=40)})},
    {'name': 'events', 'op': 'events', 'timeout': lambda a: float(a.get('wait', 0) or 0) + 30,
     'description': 'What happened in the match, one line each (frame, kind, ids, tile), oldest first, each handed '
                    'out once: under attack, unit trained, building finished, research done, techs granted, age '
                    'reached, unit or '
                    'building lost, converted or captured, city captured or lost, spotted, citizen idle, resources '
                    'low or at the cap. Hits on your side within 10 s and 4 tiles are one line (near, what, by whom, '
                    "how many hits); your attrition one line per 30 s; other players' attrition is left out (raw=true: "
                    'every hit). With Matrix Vision off only your events and what your player saw of others; with Matrix Vision on '
                    "every player's, each line your player would not have seen marked [engine]. wait blocks until "
                    'the first event comes (run it in the background, like inbox). Refused on Play-by-LMH with Matrix Vision off '
                    'during a match (its hooks are off there). Script damage (damage_object) goes through '
                    'take_damage, so it should make under attack events (one live test saw none: unexplained).',
     'inputSchema': _schema({'wait': _n('Seconds to wait for the first event.', default=0),
                             'max': _i('Most lines (the newest are kept).', default=50),
                             'raw': _b('One line per hit, as recorded: no merging of hits on your side and other '
                                       "players' attrition kept.", default=False)})},
    {'name': 'order', 'op': 'order', 'timeout': 60,
     'description': "Order your units or buildings by the game's own player commands (the bytes a click sends; "
                    'Play-by-Wire and Hybrid, solo and online; the run is not marked altered; your selection, camera and '
                    'interface are not touched). Verbs: move (ids, x, y); attack (ids, target, or x, y to '
                    'attack-move; siege=true for a siege attack); patrol (ids, x, y); guard (ids, target); halt (ids); '
                    'stance (ids, stance: aggressive, defensive, stand-ground, raid, raze, hold-fire; citizens: '
                    'gather, build-and-gather, build, stand); gather (citizens, target = your farm, camp, mine..., or '
                    'x, y); build (citizens, type, x, y; or citizens and target = an unfinished building of yours or an '
                    'ally\'s, no type: they join it); repair (citizens, target = your building; on an unfinished '
                    'one the same as build); train (buildings, '
                    'type, count); research (building, type = a tech); unqueue (one building, slot); rally '
                    '(buildings, x, y); garrison (ids, target = your building); eject (buildings). '
                    'Units: follow (target = a unit you see); explore-to, attack-ground, air-patrol (x, y); flee-to '
                    '(target = your building that holds units); formation (type: line, refused, envelop, '
                    'echelon-right, echelon-left, next, previous); rotate (angle in degrees, negative = left); '
                    'about-face, advance; auto-explore, transport (on or off); come-out (units inside your '
                    'buildings); disembark (ships, x, y); trade (caravans or merchant ships, target = a city or '
                    'Market); air-strike (aircraft, target = an enemy); transfer (aircraft, target = your Airbase or '
                    'carrier). Units or buildings: disband (cancels a construction; razes a finished building); '
                    'cancel (a building: slot; a carrier: one queued aircraft; other units: stop casting); alarm; '
                    'scramble; recall; repeat (on or off). Buildings: all-clear, back-to-work, clear-rally. ids as units '
                    'prints them; a target is an id of yours or PLAYER:ID; types by name. Refused in one line when a '
                    'player could not give it (not yours, a target not there or not seen with Matrix Vision off, a blocked '
                    'site, too few resources, not available, already researching, queue or building full). attack on '
                    'a target needs an enemy at war that your player sees now (otherwise attack-move to its tile). '
                    'order use (ids, button): press a button by the name `options` printed for those ids: upgrades, '
                    'training, research, abilities (target or x, y when the ability aims), Market sell/buy, the City '
                    "Center's 'send idle Citizens' buttons; button 'endless' with on=true or off=true for the "
                    'endless queue. Several buildings: each pressed on its own. signal (x, y): a map signal at the '
                    'tile, as the ping button sends it. rename (ids = one of your buildings, name): its city takes '
                    'the name (at most 20 characters), without the rename pop-up. '
                    'The reply says what was sent and what the engine did after the turn ran.' + WIRE_ONLY,
     'inputSchema': _schema({'verb': _s('What to do.', enum=list(ORDER_VERBS)),
                             'ids': _s('Your unit or building ids, space-separated (as units prints them).'),
                             'x': _i('Tile x.'), 'y': _i('Tile y.'),
                             'target': _s('The target object: an id of yours, or PLAYER:ID (e.g. 2:15).'),
                             'type': _s('A unit type (train), building type (build) or tech (research) name or '
                                        'type index; the formation (formation).'),
                             'count': _i('How many to train (1 to 20).', default=1),
                             'stance': _s('The stance (verb stance).'),
                             'slot': _i('The queue position to cancel (verbs unqueue, cancel), from 0.'),
                             'angle': _n('rotate: degrees to turn, -180 to 180 (negative = left; the buttons turn '
                                         '15).'),
                             'queue': _b("Add to the end of the units' orders (shift) instead of replacing them.",
                                         default=False),
                             'siege': _b('attack: a siege attack on the target.', default=False),
                             'city': _s('build: no x, y: the best spot sites finds in this city of yours '
                                        '(index or name).'),
                             'button': _s('use: the button, as options prints it (e.g. "upgrade Phalanx", '
                                          '"sell timber", "ability Forced March", "endless").'),
                             'on': _b('endless (use), auto-explore, transport, repeat: turn it on.', default=False),
                             'off': _b('endless (use), auto-explore, transport, repeat: turn it off.',
                                       default=False),
                             'name': _s("rename: the city's new name (at most 20 characters)."),
                             'take': _TAKE},
                            required=['verb'])},
    {'name': 'diplomacy', 'op': 'diplomacy', 'timeout': 60,
     'description': ("Battle diplomacy without the mouse, by the game's own player commands (the bytes the Diplomacy "
                    'panel sends; never its pop-up). verb show (default): what your Diplomacy panel shows: each '
                    "player's stance with you (war, peace, alliance; not met), the deals on the table (who proposes "
                    'what, the amounts) and what to answer; with %s on also the stances between the '
                    'other players. Verbs, each with player: war; cancel-alliance; propose (peace=true or alliance=true, '
                    "give 'food=100 timber=50', ask 'wealth=200', attack '3' for a joint attack; the terms then "
                    'Propose, one turn; gifts alone run at once); accept and reject (answer their proposal); withdraw '
                    "(clear the table with them); help and refuse answer a RON Revived ally request from player (its "
                    "ALLY REQUEST message: resources, a joint attack, a defence): weigh it, then give why, your "
                    "reason; the engine presses Accept or Decline on the mod's panel, and the mod sends the gift or "
                    "says the taunt itself. A computer answers on its next strategy pass: events shows "
                    '"diplomacy" lines for proposals and answers to you and "stance" lines when a stance changes. '
                    'Refused in one line when the player could not do it (not met, already at war, an ally, too '
                    'soon after a broken alliance, teams locked, too few resources, a deal already on the table). '
                    'The reply says what was sent and what the engine did after the turn ran.' + WIRE_ONLY +
                    ' Its show is' + READS.replace(' Refused', ' refused')) % SIGHT_TOGGLE,
     'inputSchema': _schema({'verb': _s('What to do.', enum=list(DIPLOMACY_VERBS), default='show'),
                             'player': _i('The other player (a number, as state lists them).'),
                             'peace': _b('propose: peace (you must be at war).', default=False),
                             'alliance': _b('propose: an alliance.', default=False),
                             'give': _s("propose: goods you give, 'food=100 wealth=50' (not knowledge)."),
                             'ask': _s("propose: goods you ask for, 'wealth=200'."),
                             'attack': _s("propose: a joint attack on these players, '3 4'."),
                             'why': _s('help and refuse: your reason, required (what it costs you now against '
                                       'what a stronger ally is worth); shown in the action feed.')})},
    {'name': 'army', 'op': 'army', 'timeout': 90,
     'description': 'Your units to tile (x, y): move, attack-to (attack-move) or patrol, as player commands (a short '
                    'form of order; the run is not altered, the camera not moved). Default: all your military '
                    "units. who (another seat's units; your own seat is the same as none) and explore go through "
                    "the game's script functions instead: single player only, they mark the run altered, and on "
                    'with Matrix Vision off only your own units (another seat refused).' + WIRE_ONLY,
     'inputSchema': _schema({'order': _s('move, attack-to, patrol or explore.',
                                         enum=['move', 'attack-to', 'patrol', 'explore']),
                             'x': _i('Tile x.'), 'y': _i('Tile y.'),
                             'ids': _s('Unit ids or @GROUP, space-separated (default all your military units).'),
                             'type': _s('Only units whose type contains this (e.g. hop for Hoplites; default all '
                                        'military).'),
                             'idle': _b('Only units with no order.', default=False),
                             'who': _i("Another player's units, by script (Wire or Hybrid with Matrix Vision on, single player)."),
                             'take': _TAKE},
                            required=['order', 'x', 'y'])},
    {'name': 'campaign', 'op': 'campaign',
     'timeout': lambda a: CAMPAIGN_WAIT_MAX_S + 30 if a.get('verb') == 'wait' else DEFAULT_TIMEOUT,
     'description': 'The Conquer the World strategic map by the engine, no mouse (Play-by-Wire; each act is the click '
                    "the person would make, with its own checks, and a refusal comes back as the game's line). "
                    'Verbs: show (default: the phase, your armies with their neighbours, cards, territories, the other '
                    'nations); map (every territory with its owner, level and neighbours); wait (until the other '
                    "nations' turns end or a window needs you, timeout s); move (what = army number or the territory "
                    'it stands on, to = territory: a move, or an attack on an enemy; the game may ask, e.g. to declare '
                    'war); stay (what = army: take its move or attack back); end (Next Turn: the game asks "Are you '
                    'sure"); fight (Start: the chosen battle); place / remove (to = territory, when the game asks for '
                    'new armies or one less); build (to = your territory: one level up); buy (to = a territory to '
                    'buy); vassal, peace, ally, war, negotiate (to = a nation); card (what = card in your hand, to = '
                    'territory: a strategic card); buy-card (a bonus card for tribute, then pick); pick (what = the '
                    'choice in the card, wonder or battle-cards window); click (to = territory, in the picking mode '
                    'on); cancel (the right click). A window the act opens (a question, the news) is answered with '
                    'modal / modal --press.' + WIRE_ONLY,
     'inputSchema': _schema({'verb': _s('What to do.', enum=list(CAMPAIGN_VERBS), default='show'),
                             'what': _s('The army (number or territory), card (number or name) or choice (number or '
                                        'name), by verb.'),
                             'to': _s('The territory (name or number) or nation, by verb.'),
                             'max': _i('map: most territories to list.', default=200),
                             'timeout': _n('wait: most seconds to wait.', default=30)})},
    {'name': 'modal', 'op': 'modal', 'timeout': DEFAULT_TIMEOUT,
     'description': 'The window that holds the input now (a menu, dialog, pop-up, the end of a battle) in text: '
                    'its controls with their text and click points, no picture. press clicks one by its number, '
                    'name or text: on Wire and Hybrid the engine presses a button, check box or drop button (no mouse); '
                    'another control is clicked (during a match refused on Play-by-Wire, on Hybrid with why).',
     'inputSchema': _schema({'press': _s('A control to click: its number in the list, or its name or text.'),
                             'why': WHY,
                             'all': _b('List every visible control, not only buttons and text.', default=False),
                             'save': SAVE})},
    {'name': 'tile', 'op': 'tile', 'timeout': DEFAULT_TIMEOUT,
     'description': 'One map tile in text, read from the game\'s own grids (read-only, no picture): land class '
                    'and water, the territory owner, the city it belongs to and whether it is inside a city '
                    'radius, the objects on it (units, buildings, resources) with type and owner, free or not. '
                    'build=NAME adds whether that building could be placed there and the game\'s reason when not '
                    '(the placement ghost\'s own check, BlockIndex names such as BLOCKED_OUTSIDE_RADIUS). The tile: '
                    'x, y in tiles; or px, py in game client pixels (the game\'s own mouse picking); default the '
                    'virtual cursor. With Matrix Vision off: an unexplored tile says only "unexplored", others\' objects '
                    'only in sight now, the build check for your own player; with Matrix Vision on the whole tile, the lines '
                    'Matrix Vision off would hide marked [engine].' + READS,
     'inputSchema': _schema({'x': _i('Tile x.'), 'y': _i('Tile y.'),
                             'px': _i('Client pixel x (instead of a tile). ' + XY), 'py': _i('Client pixel y.'),
                             'build': _s('A building type name (shown or internal) or type index: can it be '
                                         'placed here?'),
                             'who': _i('Player number for build and the city (default yours).')})},
    {'name': 'camera', 'op': 'camera', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Move the view for the user watching the viewer (not the game): to tile (x, y), onto a unit '
                    'of yours, or follow units every 5 s (follow: army, off, or unit ids). In single player, orders that '
                    'send military units somewhere (order move/attack/patrol/advance, army) start following them; '
                    'explore and the scout line do not; a manual camera pauses it, follow off stops it. No '
                    'picture needed.' + WIRE_ONLY,
     'inputSchema': _schema({'x': _i('Tile x.'), 'y': _i('Tile y.'), 'unit': _i('Centre on this unit id.'),
                             'follow': _s('army (your military units), off, or space-separated unit ids.'),
                             'jump': _b('Jump instead of panning.', default=False)})},
    {'name': 'pause', 'op': 'pause', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Pause the match so no game time passes while you read and decide. Clicks, keys, the '
                    'selection, menus and the camera still work while paused; orders are carried out after resume.'
                    + WIRE_ONLY,
     'inputSchema': _schema()},
    {'name': 'resume', 'op': 'resume', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Let a paused match run again.' + WIRE_ONLY,
     'inputSchema': _schema()},
    {'name': 'step', 'op': 'step', 'timeout': lambda a: int(a.get('frames', 15)) / 15.0 + 90,
     'description': 'Run a paused match for some game frames (15 = one second of game time), then pause it again.'
                    + WIRE_ONLY,
     'inputSchema': _schema({'frames': _i('Game frames to run.', default=15)})},
    {'name': 'inbox', 'op': 'inbox', 'timeout': lambda a: float(a.get('wait', 0)) + 30,
     'description': "Messages the user wrote in the viewer's Talk to Agent box, and the End game / Restart game "
                    "buttons they pressed. They also arrive at the end of any other tool's reply. wait blocks "
                    'until one comes.',
     'inputSchema': _schema({'wait': _n('Seconds to wait for a message.', default=0),
                             'peek': _b('Leave the messages unread.', default=False)})},
    {'name': 'reply', 'op': 'reply', 'timeout': DEFAULT_TIMEOUT,
     'description': "Answer the user: the text appears in the viewer's feed (keep it short). Every message the "
                    "user types has a number (MESSAGE FROM THE USER #12); until it is answered, replies end with "
                    "'Please respond to message #12'. check=true answers the last PLAY CHECK block instead (one "
                    'line: what you are doing about it); it waits for that answer the same way.',
     'inputSchema': _schema({'text': _s('What to tell the user.'),
                             'to': _s('The message number(s) this answers, such as "12" or "12,14"; empty: every '
                                      'message read so far (with check: none).'),
                             'check': _b('This answers the last PLAY CHECK block.', default=False)}, ['text'])},
    {'name': 'chat', 'op': 'chat', 'timeout': DEFAULT_TIMEOUT,
     'description': "Say a line in the game's chat, to answer a CHAT FROM line. Play-by-Wire or Hybrid in a match: the game's "
                    'own chat command; Play-by-LMH: the chat hotkey, the text typed, Enter; the setup room: typed '
                    'into its chat line. At most 128 characters.',
     'inputSchema': _schema({'text': _s('The line to say.'),
                             'to': _s('all, allies or enemies (a match; the setup room goes to everyone).',
                                      default='all')}, ['text'])},
    {'name': 'notices', 'op': 'notices', 'timeout': DEFAULT_TIMEOUT,
     'description': "The game's latest lines for the player again (red warnings such as POPULATION LIMIT REACHED, "
                    'the message log, instructions, centre notices), repeats folded. New ones arrive at the top of '
                    'every reply as GAME NOTICE lines.',
     'inputSchema': _schema({'max': _i('How many.', default=20)})},
    {'name': 'unpause', 'op': 'unpause', 'timeout': lambda a: float(a.get('timeout', 180)) + 30,
     'description': 'Wait for the match to play, then unpause it if it started paused.' + WIRE_ONLY,
     'inputSchema': _schema({'timeout': _n('Seconds to wait for the match.', default=180)})},
    {'name': 'wait', 'op': 'wait',
     'timeout': lambda a: (float(a['seconds']) * 2 + 60) if a.get('seconds') else float(a.get('timeout', 60)) + 30,
     'description': 'seconds: let that much game time pass (at most 120), no game event ending it, then one status '
                    'line (time, treasury with income per minute, population); a message from the person ends it '
                    'at once; when paused it returns at once, and within 5 s when a game window holds the match '
                    '(modal reads it). Or wait until game frame N (frame), a running match (playing; it also returns '
                    'when the Conquer the World map waits for you), or the main menu (menu); with none of them, one '
                    'pass of the game\'s message pump.',
     'inputSchema': _schema({
         'seconds': _n('Game seconds to let pass (at most 120).'),
         'frame': _i('Game frame to reach (the sim runs 15 frames per second).'),
         'playing': _b('Wait for a running match (or the Conquer the World map waiting for you).'),
         'menu': _b('Wait for the main menu.'),
         'timeout': _n('Seconds to wait.', default=60),
     })},
    {'name': 'results', 'op': 'results', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Calls recorded by start\'s trace list (all, or one trace id).' + _raw(CALLS),
     'inputSchema': _schema({'id': _s('Trace id (omit for all).')})},

    # -- seeing the game ---------------------------------------------------------------------------
    {'name': 'screenshot', 'op': 'screenshot', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Keep a picture: save the current frame as a PNG in the run folder (and show it). Only when '
                    'the user wants it kept or for a report; to see the game, use look, which saves nothing.',
     'inputSchema': _schema({'name': _s('File name for the PNG (optional).')})},
    {'name': 'look', 'op': 'frame', 'timeout': 30,
     'description': 'See the game now: a picture made after this call, nothing saved (it says so when only an '
                    'older one could be had). Read state/panel/log/eval first and look only when the answer is visual. Coordinates for click/move/drag are pixels of the game\'s '
                    'picture (1920x1080 by default; the text gives its size).',
     'inputSchema': _schema({'zoom': _s('A part of the screen only: minimap, commands, selection, resources, '
                                       'top, play (the map above the bottom panel), or "x,y,w,h" in picture '
                                       'pixels. Small details (the minimap, numbers) are lost in the '
                                       'scaled-down whole picture.'),
                             'width': _i('Resize the picture (or the zoomed part) to this many pixels wide. '
                                         'Tokens follow pixels: 1920 wide ~1,850, 960 ~690, 640 ~310. The text '
                                         'says how to turn a point in it back into game pixels.'),
                             'quality': _i('JPEG quality 1..100 (default 80 when width shrinks the picture).')})},
    {'name': 'frame', 'op': 'frame', 'timeout': 30,
     'description': 'Like look, with the JPEG size and quality chosen.',
     'inputSchema': _schema({'max_width': _i('Widest image in pixels (scaled down to fit).', default=1280),
                             'quality': _i('JPEG quality 1-100.', default=80)})},
    {'name': 'view', 'op': 'view', 'timeout': 30,
     'description': 'Where the user watches the game. In RoN-RV-Debugger that is its window: nothing opens, and '
                    'the answer says how many viewer connections there are. Elsewhere: opens the live viewer page '
                    'in the browser and returns its URL.',     # app mode
     'inputSchema': _schema({'open': _b('Outside RoN-RV-Debugger: open the browser (false: only return the URL).',
                                        default=True)})},
    {'name': 'state', 'op': 'state', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Game-terms summary: game frame and game time, paused or playing, a modal window, and per '
                    'player (numbered as the game shows them) the name, nation, age, treasury and income of each '
                    'resource, cities, military units and the four Library lines (techs 0-7). With Matrix Vision off the '
                    'other players (allies too) show only what the game shows everyone: name, nation, age, score; '
                    'with Matrix Vision on everything, those lines marked [engine].' + READS,
     'inputSchema': _schema()},
    {'name': 'panel', 'op': 'panel', 'timeout': DEFAULT_TIMEOUT,
     'description': 'The command panel without a picture: the interface mode (normal play, build menu ...), what '
                    'is selected, and each command button with the unit, building or technology it is for and '
                    'whether it is dimmed.',
     'inputSchema': _schema()},
    {'name': 'keys', 'op': 'keys', 'timeout': DEFAULT_TIMEOUT,
     'description': "List the game's hotkey rows (the names key's command takes, the key, the menu each works in, "
                    'what must be selected) without pressing anything. Build-menu rows work only with the build '
                    'menu open.',
     'inputSchema': _schema({'word': _s('Part of a row name or its hotkey-screen name (farm, idle, wonder).'),
                             'mode': _s("Only one menu's rows.", enum=['normal', 'build', 'script']),
                             'max': _i('Most rows.', default=40)})},
    {'name': 'input_test', 'op': 'input_test', 'timeout': 30,
     'description': 'Check from inside the game that its cursor and key queries answer only the virtual input '
                    '(the user\'s real mouse and keyboard never reach a headless game).',
     'inputSchema': _schema()},

    # -- input -------------------------------------------------------------------------------------
    {'name': 'move', 'op': 'move', 'timeout': 30,
     'description': 'Move the mouse to (x, y). ' + XY + INPUT,
     'inputSchema': _schema({'x': _i('X.'), 'y': _i('Y.'), 'why': WHY}, ['x', 'y'])},
    {'name': 'click', 'op': 'click', 'timeout': 30,
     'description': 'Click at (x, y). ' + XY + ' Left selects and presses buttons; right gives orders. The reply '
                    'says what changed (selection, menu, camera) or that nothing did.' + INPUT,
     'inputSchema': _schema({'x': _i('X.'), 'y': _i('Y.'), 'button': BUTTON,
                             'double': _b('Double-click.', default=False),
                             'shift': _b('Hold Shift (places several buildings; adds to a selection).', default=False),
                             'ctrl': _b('Hold Ctrl.', default=False), 'save': SAVE, 'why': WHY}, ['x', 'y'])},
    {'name': 'drag', 'op': 'drag', 'timeout': 60,
     'description': 'Press at (x1, y1), move in steps to (x2, y2), release (box-select, drag sliders). '
                    + XY + INPUT,
     'inputSchema': _schema({'x1': _i('Start X.'), 'y1': _i('Start Y.'), 'x2': _i('End X.'), 'y2': _i('End Y.'),
                             'button': BUTTON, 'steps': _i('Intermediate mouse moves.', default=12),
                             'shift': _b('Hold Shift.', default=False), 'ctrl': _b('Hold Ctrl.', default=False),
                             'save': SAVE, 'why': WHY},
                            ['x1', 'y1', 'x2', 'y2'])},
    {'name': 'wheel', 'op': 'wheel', 'timeout': 30,
     'description': 'Turn the mouse wheel at (x, y); delta in notches, positive = wheel up.'
                    + ' ' + XY + INPUT,
     'inputSchema': _schema({'x': _i('X.'), 'y': _i('Y.'), 'delta': _i('Wheel notches (+/-).'), 'why': WHY},
                            ['x', 'y', 'delta'])},
    {'name': 'key', 'op': 'key', 'timeout': lambda a: int(a.get('hold_ms', 0)) / 1000.0 + 30,
     'description': 'Press a key (key: "a", "F5", "enter", "esc", "space", "left", a digit or "0x41") or the key bound to a game command '
                    '(command, a row name from keys), with optional modifiers. Give key or command. A command '
                    'key outside its menu is refused, not pressed. The reply says what changed (selection, menu, '
                    'camera).' + INPUT,
     'inputSchema': _schema({'key': _s('Key name.'), 'command': _s('Game command name (resolved to its key).'),
                             'ctrl': _b('Hold Ctrl.', default=False), 'shift': _b('Hold Shift.', default=False),
                             'alt': _b('Hold Alt.', default=False),
                             'hold_ms': _i('Milliseconds to hold the key down.', default=0),
                             'force': _b('Press anyway: a command key outside the menu it belongs to, or any key '
                                         'while a window holds the input during a match (refused otherwise, '
                                         'Esc excepted).',
                                         default=False), 'save': SAVE, 'why': WHY}),
     'one_of': ['key', 'command']},
    {'name': 'type', 'op': 'type', 'timeout': 60,
     'description': 'Type text into the focused game control (chat, name boxes): characters only, so capitals '
                    'and punctuation come through and letters never act as hotkeys; a newline presses Enter.'
                    + INPUT,
     'inputSchema': _schema({'text': _s('Text to type.'), 'save': SAVE, 'why': WHY}, ['text'])},

    # -- console and scripts -----------------------------------------------------------------------
    {'name': 'console', 'op': 'console', 'timeout': lambda a: float(a.get('timeout', 10)) + 30,
     'description': 'Run a developer-console line and return its reply. Commands that change the game need '
                    'allow_sim=true; refused in multiplayer.'
                    + _raw('only the commands cleared for it (map-revealing ones refused; object commands only in '
                           'their "select" form)'),
     'inputSchema': _schema({'line': _s('Console line.'),
                             'allow_sim': _b('Allow commands that change the game.', default=False),
                             'timeout': _n('Seconds to wait for the reply.', default=10)}, ['line'])},
    {'name': 'eval', 'op': 'eval', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Evaluate a script expression through the console (e.g. "get_game_time()"). Function names '
                    'and argument counts are checked first. Expressions that change the game need allow_sim; refused '
                    'in multiplayer.'
                    + _raw('each call is checked first: your own player, or another only where the function returns '
                           'what the game shares (age, score, name, nation, team, defeated); ids your own or seen now; '
                           'tiles explored; map-revealing functions refused'),
     'inputSchema': _schema({'expr': _s('Script expression.'),
                             'allow_sim': _b('Allow expressions that change the game.', default=False)}, ['expr'])},
    {'name': 'log', 'op': 'log', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Captured OutputDebugString lines (script errors, compiler output), or console replies.'
                    + _raw('lines from writers not cleared for it (the computer players\' own lines) hidden and '
                           'counted, console=true refused'),
     'inputSchema': _schema({'grep': _s('Regex filter.'), 'tail': _i('Last N lines.', default=20),
                             'console': _b('Show console replies instead.', default=False)})},

    {'name': 'incident', 'op': 'incident', 'timeout': DEFAULT_TIMEOUT,
     'description': 'A severe problem of this run (a SEVERE PROBLEM line): the text files of its folder, or with guess '
                    'your guess written there as guess.md (it replaces an earlier one). No act in the game.',
     'inputSchema': _schema({'n': _i('Its number; default the newest.'),
                             'file': _s('Which file.', enum=list(INCIDENT_FILES), default=INCIDENT_FILES[0]),
                             'find': _s('Only the lines that match: words or a regular expression, case ignored.'),
                             'max': _i('Most characters, up to %d.' % INCIDENT_READ_MAX, default=INCIDENT_READ),
                             'guess': _s('Your guess, at most %d characters.' % INCIDENT_GUESS_MAX)})},

    # -- memory and symbols ------------------------------------------------------------------------
    {'name': 'get', 'op': 'get', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Read a state path by rise.pdb names, e.g. "game.frame", "MiscAccess::console_win", '
                    '"va:0x...:Type".' + _raw(PATHS),
     'inputSchema': _schema({'path': _s('State path.'), 'max': MAX}, ['path'])},
    {'name': 'dump', 'op': 'dump', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Same as get (an alias): an object path prints its members.' + _raw(PATHS),
     'inputSchema': _schema({'path': _s('State path.'), 'max': MAX}, ['path'])},
    {'name': 'members', 'op': 'members', 'timeout': 180,
     'description': 'Class layout from rise.pdb (offsets, names, types). No game needed.',
     'inputSchema': _schema({'cls': _s('Class name.'), 'max': _i('Most lines.', default=60)}, ['cls'])},
    {'name': 'find_class', 'op': 'find_class', 'timeout': 180,
     'description': 'Classes in rise.pdb whose name matches a regex. No game needed.',
     'inputSchema': _schema({'rx': _s('Regex.'), 'max': _i('Most lines.', default=40)}, ['rx'])},
    {'name': 'sym', 'op': 'sym', 'timeout': DEFAULT_TIMEOUT,
     'description': 'A symbol by name (address, signature) or a regex search of the map. No game needed.',
     'inputSchema': _schema({'name': _s('Symbol name or regex.'), 'max': MAX}, ['name'])},
    {'name': 'info', 'op': 'info', 'timeout': DEFAULT_TIMEOUT,
     'description': "What a unit, building, Wonder or technology is and does, from the game's own data files (the "
                    "ones that win: RON Revived's and other plugins' first): cost, hits, attack, armor, range, speed, "
                    "line of sight, population, its upgrade line, which nations have it, and the text the game's "
                    "tooltip shows with its numbers (a Wonder's effects). With a game running, a unit's counters too: "
                    "what it deals more or less damage to and what deals more to it (the game's damage table). Name "
                    "'wonders' lists every Wonder with its effects. Look it up before you choose; never guess what "
                    "something does. In a match the first cost line is your price now, from the engine (what the "
                    "game charges you, with what you have and lack); the data's cost follows as the base it grows "
                    "from. No game needed.",
     'inputSchema': _schema({'name': _s("A unit, building, Wonder or tech ('Colosseum', 'Phalanx', 'Thermodynamics'), "
                                        "or 'wonders'."),
                             'max': _i('How many matches to show.', default=3)}, ['name'])},
    {'name': 'atlas', 'op': 'atlas', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Search the Engine Atlas (documentation of the engine) by section: page, anchor, heading, '
                    'text and evidence level.',
     'inputSchema': _schema({'query': _s('Search words or a symbol name.'), 'max': _i('Most hits.', default=5)},
                            ['query'])},

    # -- hooks -------------------------------------------------------------------------------------
    {'name': 'trace', 'op': 'trace', 'timeout': lambda a: float(a.get('seconds', 10)) + 60,
     'description': 'Log calls of a game function for a while (arguments, optionally return values).'
                    + _raw(CALLS),
     'inputSchema': _schema({'fn': _s('Function name or address.'), 'n': _i('Calls to record.', default=20),
                             'seconds': _n('Seconds to listen.', default=10),
                             'ret': _b('Also log the return value.', default=False),
                             'args': _b('Log the arguments.', default=True),
                             'time': _b('Time every call (QueryPerformanceCounter, in the calling thread): the hook '
                                        'stays on for all of seconds, each shown call gets its duration, and the '
                                        'reply adds calls, total, mean, median, max and the slowest calls with '
                                        'their arguments. Needs the first byte of a function.', default=False),
                             'slow': _i('With time: how many slowest calls to keep (1 to 50).', default=5)},
                            ['fn'])},
    {'name': 'count', 'op': 'count', 'timeout': lambda a: float(a.get('seconds', 5)) + 60,
     'description': 'Count calls of functions for a while.' + _raw('counts only, as always'),
     'inputSchema': _schema({'fns': _strs('Function names or addresses.'),
                             'seconds': _n('Seconds to count.', default=5),
                             'time': _b('Also time every call (QueryPerformanceCounter, in the calling thread): '
                                        'calls, total, mean, median, max and the slowest calls with frame and '
                                        'caller, per function. Off, the hooks only count, as cheap as ever.',
                                        default=False),
                             'slow': _i('With time: how many slowest calls to keep (1 to 50).', default=5)},
                            ['fns'])},
    {'name': 'probe', 'op': 'probe', 'timeout': lambda a: float(a.get('seconds', 10)) + 60,
     'description': 'Probe any instruction, inside a function too: each hit records registers and memory reads '
                    '(ecx, [esp+8], word [ecx+0x14], byte [[esi+4]+9]) with its frame, up to n hits or seconds. '
                    'wait=false returns its id at once: results shows its hits, hooks lists it, unhook removes '
                    'it. During a match it needs Matrix Vision on; refused on Play-by-LMH with Matrix Vision off.',
     'inputSchema': _schema({'at': _s('Instruction address: 0x..., a symbol name, or name+0xOFF.'),
                             'reads': _strs('What to read at each hit: a register (eax ebx ecx edx esi edi ebp esp '
                                            'eip) or [reg+off] as a dword, "word [..]" or "byte [..]"; brackets '
                                            'nest (inner reads are pointers). Up to 16.'),
                             'n': _i('Hits to record.', default=50),
                             'seconds': _n('Seconds to listen (0 with wait=false: until unhook).', default=10),
                             'wait': _b('Block until it ends and return the hits.', default=True)}, ['at'])},
    {'name': 'watch', 'op': 'watch', 'timeout': lambda a: float(a.get('seconds', 10)) + 60,
     'description': 'Log the code that writes (or reads and writes) a memory location given as a state path.'
                    + _raw(PATHS),
     'inputSchema': _schema({'path': _s('State path of the location.'),
                             'kind': _s('Access to catch.', enum=['write', 'rw'], default='write'),
                             'len': _i('Bytes watched.', enum=[1, 2, 4], default=4),
                             'seconds': _n('Seconds to watch.', default=10),
                             'n': _i('Hits to record.', default=20)}, ['path'])},
    {'name': 'hooks', 'op': 'hooks', 'timeout': DEFAULT_TIMEOUT,
     'description': 'List active hooks (traces, counts, watches).' + _raw('counts only'),
     'inputSchema': _schema()},
    {'name': 'unhook', 'op': 'unhook', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Remove a hook by id, or all.' + _raw('as with Matrix Vision on'),
     'inputSchema': _schema({'id': _s('Hook id or "all".', default='all')})},

    # -- writes ------------------------------------------------------------------------------------
    {'name': 'set', 'op': 'set', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Write a number to a state path. Needs allow_write=true. Changes the game; refused in '
                    'multiplayer.' + _raw('the same targets as get: ' + PATHS),
     'inputSchema': _schema({'path': _s('State path.'), 'value': _s('Value (decimal or 0x hex).'),
                             'allow_write': WRITE}, ['path', 'value', 'allow_write'])},
    {'name': 'call', 'op': 'call', 'timeout': DEFAULT_TIMEOUT,
     'description': 'Call a game function on the main thread. Needs allow_write=true. Changes the game; refused '
                    'in multiplayer.' + _raw('only the few methods cleared for it (Leader::can_pay), this a named path of your own '
                                         'side'),
     'inputSchema': _schema({'fn': _s('Function name or address.'), 'values': _strs('Arguments, in order.'),
                             'allow_write': WRITE}, ['fn', 'allow_write'])},

    # -- standing orders ---------------------------------------------------------------------------
    # the callers take its long sleep in slices (planclient.py); timeout: one slice's
    {'name': 'plan', 'op': 'plan', 'timeout': planclient.ANSWER_S, 'description': plantool.description(),
     'inputSchema': plantool.schema()},

    # -- Code Mode (the engine's run_code and api_reference ops) ------------------------------------
    {'name': 'api_reference', 'op': 'api_reference', 'timeout': DEFAULT_TIMEOUT,
     'description': 'What a run_code program can call: every function in one line, or with name one of them in full. '
                    'What the play guides say: one section with guide, or the lines that match with find.',
     'inputSchema': _schema({'name': _s('"units.roster", a namespace ("units") or "all".'),
                             'guide': _s('A section: "nation Romans", "opening", "keys".'),
                             'find': _s('Words or a regular expression.')})},
    {'name': 'run_code', 'op': 'run_code', 'timeout': lambda a: float(a.get('timeout_ms', 60000)) / 1000 + 30,
     'description': 'Run a TypeScript program (an async function body) against the API of api_reference; its '
                    'return value is the result. Return small flat values. Refusals of the switches apply to each '
                    'call inside, as to the tool of the same name.',
     'inputSchema': _schema({'code': _s('The program text.'),
                             'timeout_ms': _i('Milliseconds the program may run (at most 600000).', default=60000)},
                            ['code'])},
]

# What a player's listing says in place of the texts above: tool -> (description, {argument: description}); what is not
# here stays as it is. A player re-reads its listing on every reply, so these keep to what it needs in a match.
PLAYER_TEXT = {
    'api_reference': ('What run_code programs can call: every function in a line, or one in full (name). The play '
                      'guides: a section (guide) or the lines that match (find).', {
                          'name': '"units.roster", "units", "plan" or "all".',
                          'guide': 'A section: "nation Romans", "keys".'}),
    'run_code': ('Run a TypeScript program (an async function body) on the functions of api_reference; returns its '
                 'return value: keep it small and flat.', {'timeout_ms': 'At most 600000.'}),
    'plan': (plantool.description(short=True), {}),
    'look': ('A picture of the game now, for what the state cannot answer.', {
        'zoom': 'minimap, commands, selection, resources, top, play or "x,y,w,h".',
        'width': 'Pixels wide; fewer cost fewer tokens.',
        'quality': 'JPEG 1..100.'}),
    'reply': ('Answer the person outside a plan call.', {
        'text': 'Your answer.',
        'to': 'Message number(s), "12,14"; empty: all read so far.',
        'check': 'It answers the last PLAY CHECK.'}),
    'status': ('Engine and game state.', {}),
}

# Code Mode runs these two; the others are the API's functions or visible MCP tools.
CODE_TOOLS = ('api_reference', 'run_code')
CODE_VISIBLE = ('api_reference', 'run_code', 'plan', 'look', 'reply', 'status')

BY_NAME = {t['name']: t for t in TOOLS}


def timeout_for(tool, args):
    """Seconds to wait for the daemon's reply to this call (the default when the entry's value is unusable)."""
    t = tool.get('timeout', DEFAULT_TIMEOUT)
    try:
        return float(t(args)) if callable(t) else float(t)
    except (TypeError, ValueError):
        return float(DEFAULT_TIMEOUT)


def _for_player(tool):
    """The tool with the texts of PLAYER_TEXT; its arguments and their types stay."""
    description, texts = PLAYER_TEXT.get(tool['name'], (tool['description'], {}))
    schema = tool['inputSchema']
    props = {name: dict(spec, description=texts.get(name, spec['description']))
             for name, spec in schema['properties'].items()}
    return dict(tool, description=description, inputSchema=dict(schema, properties=props))


def listing(mode='classic'):
    """The tools/list entries (only the MCP fields): 'code' those of CODE_VISIBLE, 'player' the same with shorter
    texts, 'classic' every tool but run_code, which needs Code Mode; api_reference stays for the play guides it
    reads."""
    if mode == 'classic':
        tools = [t for t in TOOLS if t['name'] != 'run_code']
    else:
        tools = [BY_NAME[n] for n in CODE_VISIBLE]
        if mode == 'player':
            tools = [_for_player(t) for t in tools]
    return [{'name': t['name'], 'description': t['description'], 'inputSchema': t['inputSchema']} for t in tools]
