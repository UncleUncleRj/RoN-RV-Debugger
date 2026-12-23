"""rvdbg - RoN-RV-Debugger's command line for Rise of Nations (stock EE exe 0x6674863F); rondbg's CLI.

  python -P -E engine/rondbg.py <command> [args]      (rvdbg.cmd in the agent's workspace runs this)

Starts a background daemon on first use (port file <state>\\port.json). Prints at most --max lines
(default 20); --json prints the raw reply.

App mode (RVDBG_APP=1): RoN-RV-Debugger runs the engine, so this never starts one. Without an engine it
says NOT_RUNNING. Each request carries the port file's token.
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appmode  # noqa: E402  app mode
import guides  # noqa: E402
import planclient  # noqa: E402
import playercli  # noqa: E402
from common import HERE, PORT_FILE, TMP  # noqa: E402
from diplomacy import VERBS as DIPLOMACY_VERBS  # noqa: E402
from campaign import VERBS as CAMPAIGN_VERBS  # noqa: E402
from orders import VERBS_ALL as ORDER_VERBS  # noqa: E402
from rules import HOOK_OPS  # noqa: E402

DETACHED = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED_PROCESS | NEW_PROCESS_GROUP | NO_WINDOW
NOT_RUNNING = ("RoN-RV-Debugger's engine is not running. Open RoN-RV-Debugger (or press Restart engine), "   # app mode
               "then try again.")
PLAN_GOT = TMP / 'plan_got'     # which report `plan` printed last: each run of the CLI is a client of its own


def _read_port_file():
    """The port file's object (port, http_port, pid, version, token), or None."""
    try:
        info = json.loads(PORT_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) else None


def _connect(timeout=2.0, info=None):
    """A socket to the daemon the port file names, or None when there is none or it does not answer."""
    info = info or _read_port_file()
    if not info:
        return None
    try:
        return socket.create_connection(('127.0.0.1', int(info['port'])), timeout=timeout)
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _daemon_pid():
    """The daemon's pid from the port file, or None."""
    try:
        return int(json.loads(PORT_FILE.read_text(encoding='utf-8'))['pid'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ensure_daemon(wait_s=60):
    """A socket to the daemon, starting one (detached, its output in <state>\\daemon.log) when none answers."""
    s = _connect()
    if s:
        return s
    TMP.mkdir(parents=True, exist_ok=True)
    log = open(TMP / 'daemon.log', 'ab')
    subprocess.Popen([sys.executable, '-P', '-E', str(HERE / 'daemon.py')], cwd=str(HERE), stdin=subprocess.DEVNULL,
                     stdout=log, stderr=log, creationflags=DETACHED, close_fds=True)
    end = time.time() + wait_s
    while time.time() < end:
        time.sleep(0.3)
        s = _connect()
        if s:
            return s
    raise SystemExit('error: the daemon did not start; see %s' % (TMP / 'daemon.log'))


def request(op, args, timeout=60):
    """Send one op with its args to the daemon (one JSON line each way) -> the reply as a dict
    (planclient.Unanswered when there is no daemon or it closed the connection); planclient.NoReply when it says
    nothing in time."""
    if appmode.APP:     # app mode: the program owns the engine; a client never starts one
        info = _read_port_file()
        s = _connect(info=info) if info else None
        if s is None:
            return planclient.Unanswered(ok=False, error=NOT_RUNNING)
    else:
        s = ensure_daemon()
        info = _read_port_file() or {}
    req = {'id': 1, 'op': op, 'args': args}
    if info.get('token'):
        req['token'] = info['token']        # app mode: the engine refuses a request without it
    buf = b''
    try:
        s.settimeout(timeout)
        s.sendall((json.dumps(req) + '\n').encode('utf-8'))
        while not buf.endswith(b'\n'):
            chunk = s.recv(1 << 16)
            if not chunk:
                break
            buf += chunk
    except socket.timeout:
        raise planclient.NoReply('error: no reply within %d s (the daemon may still be working; try "status")' % timeout)
    except OSError:         # app mode: a reset, the engine went away without an answer
        buf = b''
    finally:
        s.close()
    if not buf:
        return planclient.Unanswered(ok=False,
                                     error=NOT_RUNNING if appmode.APP else 'the daemon closed the connection')
    return json.loads(buf.decode('utf-8'))


def format_reply(rep, max_lines=20):
    """The reply's lines, then what the person wrote in the viewer meanwhile (never cut by --max)."""
    msgs = list(rep.get('messages') or [])
    if not rep.get('ok'):
        err = rep.get('error', '?')
        out = [err if err == NOT_RUNNING else 'error: ' + err]     # app mode: that sentence as it is
        if rep.get('trace'):
            out += rep['trace'].rstrip().splitlines()[-3:]
        return out + msgs
    lines = (rep.get('data') or {}).get('lines') or ['ok']
    if len(lines) > max_lines:
        lines = lines[:max_lines] + ['(+%d more lines; --max to raise)' % (len(lines) - max_lines)]
    return lines + msgs


def _you_flags(a, extra=''):
    """--you and --no-recording, for the commands that start a game."""
    a.add_argument('--you', action='store_true', help="the person plays it themselves in the game's own window "
                   '(You play): the agent only reads and talks, the debugger records' + extra)
    a.add_argument('--no-recording', action='store_true', help='with --you: no game recording of it (the logs '
                   'and screenshots stay)')


def _steam_flags(a):
    """--no-steam (and the hidden --steam), for the commands that start a game."""
    a.add_argument('--no-steam', action='store_true', help='keep Steam out (SteamAPI_Init returns 0; no mod loads); '
                   'by default every start lets it run, and an online start always does')
    # Steam is on by default; commands that pass --steam still work
    a.add_argument('--steam', action='store_true', help=argparse.SUPPRESS)


def _steam_args(ns):
    """--no-steam -> {'steam': False}; nothing otherwise (the engine's default: Steam on)."""
    return {'steam': False} if ns.no_steam else {}


def _you_args(ns):
    """--you / --no-recording -> the request's player and recording."""
    return {'player': 'you' if ns.you else 'agent', 'recording': not ns.no_recording}


WHY_HELP = 'Hybrid, during a match: which order could not do it (the Agent actions log marks it "by hand")'
SAVE_HELP = "allow a Save in the game's save window, only when the person asked for one (it ends the match)"


def build_parser():
    """The rvdbg command line: one subcommand per daemon op."""
    p = argparse.ArgumentParser(prog='rvdbg', description='Rise of Nations runtime debug interface')  # app mode
    p.add_argument('--json', action='store_true', help='print the raw reply')
    p.add_argument('--max', type=int, default=20, help='lines to print (default 20)')
    sub = p.add_subparsers(dest='cmd', required=True)

    a = sub.add_parser('start', help='start the stock game with test settings')
    a.add_argument('--autostart', action='store_true', help='autostart.ini USEAUTOSTART=1 (a match, no menus)')
    a.add_argument('--solo', action='store_true', help='a match with no opponent: you alone (implies --autostart)')
    a.add_argument('--set', action='append', metavar='KEY=VALUE', help='autostart option override (repeatable)')
    a.add_argument('--switch', action='append', metavar='WORD', help='command-line word for the game (repeatable)')
    _steam_flags(a)
    a.add_argument('--loud', action='store_true', help='no quiet settings: own window mode, sound, focus')
    a.add_argument('--logs', action='store_true', help='rise.ini AllowLogs=1; copy Logs\\ into the run folder')
    a.add_argument('--reveal', action='store_true', help='rise2.ini StartReveal=1')
    a.add_argument('--deadline', type=int, default=30, help='seconds before a windowless, idle start is a hang')
    a.add_argument('--trace', action='append', metavar='FN', help='trace FN from the first instruction (repeatable)')
    a.add_argument('--n', type=int, default=20, help='calls to record per --trace function')
    a.add_argument('--unpause', action='store_true', help='once the match plays, unpause it if it starts paused')
    a.add_argument('--loads', action='store_true',
                   help='log every library load attempt from the first instruction ("log --grep ^load" reads them)')
    a.add_argument('--visible', action='store_true', help='a normal (quiet) window instead of headless')
    a.add_argument('--no-draw', action='store_true', help='headless without drawing (speed measurements)')
    a.add_argument('--size', default='1920x1080', help='window and picture size, WxH (default 1920x1080)')
    a.add_argument('--activation', choices=['pointer', 'patch'], default='pointer',
                   help='how headless drawing is switched on (default pointer; patch is the automatic fallback)')
    a.add_argument('--online', action='store_true',
                   help='online multiplayer, sight only: Steam on, the main menu, then only pictures, panel, '
                        'modal, keys and input (everything else refused)')
    _you_flags(a)
    a = sub.add_parser('unpause', help='wait for the match, then unpause it if paused (console "pause")')
    a.add_argument('--timeout', type=float, default=180)
    a = sub.add_parser('results', help='calls recorded by start --trace')
    a.add_argument('id', nargs='?')
    a = sub.add_parser('attach', help='attach to a running game')
    a.add_argument('pid', nargs='?', type=int)
    for name, h in (('stop', 'stop the game, restore settings'), ('status', 'game state'),
                    ('shutdown', 'stop the game and the daemon'), ('hooks', 'active hooks'),
                    ('restart', 'stop and start the same match again (same settings, nations and map)'),
                    ('pause', 'pause the match (time stops; clicks and keys still reach the interface)'),
                    ('resume', 'let a paused match run'),
                    ('panel', 'the command panel without a picture: interface mode, selection, buttons')):
        sub.add_parser(name, help=h)
    a = sub.add_parser('ctw', help='close any game, start a new Conquer the World campaign (The Entire World) '
                       'through the menus, up to the strategic map')
    a.add_argument('--nation', default='Americans', help='the nation to play (a row the list shows unscrolled)')
    _you_flags(a, ' (the game opens at the campaign screen; --nation does not apply)')
    _steam_flags(a)
    a = sub.add_parser('menu', help='close any game, start the game at its main menu (Start the Game (Main Menu)): '
                       'for the agent on Play-by-LMH, locked until a battle starts')
    _you_flags(a)
    _steam_flags(a)
    sub.add_parser('mark', help='mark this moment of the running game (every start is recorded): a screenshot with '
                   'the frames before it and a line in its timeline')
    a = sub.add_parser('units', help='units in text: grouped by type, tile positions, ids (no picture)')
    a.add_argument('--who', type=int, help='player number (default yours)')
    a.add_argument('--enemies', action='store_true', help="every other player's units too: with Matrix Vision off only "
                   'those your player sees now; with Matrix Vision on all, the unseen under a line marked [engine]')
    a.add_argument('--idle', action='store_true', help='only your idle Citizens, and the button that sends them to work')
    a = sub.add_parser('roster', help='what each of your units does and where, grouped; with a filter a line each')
    a.add_argument('--city', help='your city, by name')
    a.add_argument('--job', help='gather, build, repair, move, attack, guard, inside, other, idle, a resource, or '
                   'farms, wood, mine')
    a.add_argument('--id', type=int, help='one unit of yours')
    a = sub.add_parser('group', help='your forces as named groups for @NAME in ids: --ids alone names a new group for '
                       'its make-up (infantry-1); no name and no ids: list them')
    a.add_argument('name', nargs='?')
    a.add_argument('--ids', nargs='+', help='the units (ids, or another @NAME)')
    a.add_argument('--add', action='store_true', help='add the units to the group (they leave their old groups)')
    a.add_argument('--rename', help='a new name for the group (its task: attack-blue)')
    a.add_argument('--drop', action='store_true', help='remove the group')
    a = sub.add_parser('tile', help='one map tile in text: terrain, territory, city, objects, free; '
                       '--build NAME: can it be placed (read-only)')
    a.add_argument('x', type=int, nargs='?', help='tile x (default: the tile under the virtual cursor)')
    a.add_argument('y', type=int, nargs='?', help='tile y')
    a.add_argument('--px', type=int, help='client pixel x instead of a tile (the game\'s own mouse picking)')
    a.add_argument('--py', type=int, help='client pixel y')
    a.add_argument('--build', help='a building type name or index: could it be placed here, and why not')
    a.add_argument('--who', type=int, help='player number for --build and the city (default yours)')
    a = sub.add_parser('board', help='the battlefield in text: a map and a key of defences with their reach, '
                       'cities, enemy armies and your groups (Matrix Vision off: what your player knows)')
    a.add_argument('--around', help='a group @NAME, an id, PLAYER:ID, or x,y (default: the whole map)')
    a.add_argument('--radius', type=int, help='tiles around (default 12)')
    a = sub.add_parser('seen', help="the other players' units and buildings in text: with Matrix Vision off only those "
                       'your player sees now; with Matrix Vision on all, marked [engine]')
    a.add_argument('--who', type=int, help='one player (default every other player still in the game)')
    a = sub.add_parser('order', help="your units or buildings, by the game's own player commands (Play-by-Wire): "
                       'move, attack, patrol, guard, halt, stance, gather, build, repair, train, research, unqueue, '
                       'rally, garrison, eject, and the unit and building commands (disband, cancel, alarm, formation, '
                       'rotate, follow, flee-to, aircraft, trade, come-out, ...); use --button NAME presses a button '
                       'options named')
    a.add_argument('verb', choices=list(ORDER_VERBS))
    a.add_argument('x', type=int, nargs='?', help='tile x')
    a.add_argument('y', type=int, nargs='?', help='tile y')
    a.add_argument('--ids', nargs='+', help='your unit or building ids, as units prints them (1 2 3 or 1,2,3)')
    a.add_argument('--target', help='the target: an id of yours, or PLAYER:ID')
    a.add_argument('--type', help='unit type (train), building type (build) or tech (research): a name or index; '
                   'formation: line, refused, envelop, echelon-right, echelon-left, next, previous')
    a.add_argument('--count', type=int, help='how many to train (1 to 20)')
    a.add_argument('--stance', help='aggressive, defensive, stand-ground, raid, raze, hold-fire; citizens: gather, '
                   'build-and-gather, build, stand')
    a.add_argument('--slot', type=int, help='unqueue, cancel: the queue position, from 0')
    a.add_argument('--angle', type=float, help='rotate: degrees to turn, negative = left (the buttons turn 15)')
    a.add_argument('--queue', action='store_true', help="add to the end of the units' orders (shift)")
    a.add_argument('--siege', action='store_true', help='attack: a siege attack on the target')
    a.add_argument('--city', help='build: no tile, the best spot sites finds in this city of yours (index or name)')
    a.add_argument('--button', help='use: the button, as options prints it ("upgrade Phalanx", "endless")')
    a.add_argument('--on', action='store_true', help='endless (use), auto-explore, transport, repeat: turn it on')
    a.add_argument('--off', action='store_true', help='endless (use), auto-explore, transport, repeat: turn it off')
    a.add_argument('--name', help="rename: the city's new name (at most 20 characters)")
    a = sub.add_parser('diplomacy', help="battle diplomacy by the game's own commands: show (what your Diplomacy "
                       'panel shows), war, cancel-alliance, propose, accept, reject, withdraw; help and refuse answer '
                       "a RON Revived ally request (ALLY REQUEST messages) as its panel's Accept and Decline")
    a.add_argument('verb', nargs='?', default='show', choices=list(DIPLOMACY_VERBS))
    a.add_argument('player', type=int, nargs='?', help='the other player (a number, as state lists them)')
    a.add_argument('--peace', action='store_true', help='propose: peace')
    a.add_argument('--alliance', action='store_true', help='propose: an alliance')
    a.add_argument('--give', nargs='+', help='propose: goods you give, food=100 wealth=50 (not knowledge)')
    a.add_argument('--ask', nargs='+', help='propose: goods you ask for, wealth=200')
    a.add_argument('--attack', nargs='+', help='propose: a joint attack on these players')
    a.add_argument('--why', help='help and refuse: your reason, required (weigh the request first); shown in the '
                                 "window's action feed")
    a = sub.add_parser('can', help='what your buildings can queue now: unit types and techs, cost, yes or why not')
    a.add_argument('--ids', nargs='+', required=True, help='your building ids, as units lists them (2000 2001 or '
                   '2000,2001)')
    sub.add_parser('cities', help='each of your cities: what stands in it, what it can still have (one of each '
                   'building) with the nearest free spot')
    sub.add_parser('playcheck', help='the play rules checked against your match now (production buildings outside '
                   'the circles, camps and mines inside, Merchants, idle Citizens, Caravans), then the reminders')
    a = sub.add_parser('sites', help='where a building of yours can stand in a city (the placement check over the '
                       'city radius), best spots first')
    a.add_argument('type', help='the building, as options --page build names it')
    a.add_argument('--city', help='your city: its index or part of its name (default your first city)')
    a.add_argument('--near', type=int, nargs=2, metavar=('X', 'Y'), help='instead of a city: near this tile')
    a.add_argument('--spots', type=int, help='how many spots (default 5)')
    a = sub.add_parser('options', help="your objects' buttons as the game shows them, by the name order use takes")
    a.add_argument('--ids', nargs='+', required=True, help='one or more building ids (each on its own), or unit ids '
                   '(one group), as units lists them')
    a.add_argument('--page', choices=['main', 'build', 'military', 'wonders'],
                   help="a Citizen's build menu page instead of the main panel")
    a = sub.add_parser('army', help='your units to a tile as player commands (move/attack-to/patrol X Y in tiles); '
                       '--who N and explore by script')
    a.add_argument('order', choices=['move', 'attack-to', 'patrol', 'explore'])
    a.add_argument('x', type=int)
    a.add_argument('y', type=int)
    a.add_argument('--ids', nargs='+', help='unit ids (default all your military units): 1 2 3 or 1,2,3')
    a.add_argument('--who', type=int, help="another player's units, by script (Wire or Hybrid with Matrix Vision on, single player)")
    a.add_argument('--type', help='only units whose type contains this (hop = Hoplites; default: all military)')
    a.add_argument('--idle', action='store_true', help='only units with no order')
    a = sub.add_parser('campaign', help='the Conquer the World map by the engine (Play-by-Wire): show, map, wait, '
                       'move ARMY TERRITORY, stay ARMY, end, fight, place/remove/build/buy TERRITORY, vassal/peace/'
                       'ally/war/negotiate NATION, card CARD TERRITORY, buy-card, pick N, click TERRITORY, cancel')
    a.add_argument('verb', nargs='?', default='show', choices=list(CAMPAIGN_VERBS))
    a.add_argument('what', nargs='?', help='the army, card or choice (or the territory / nation for one-word verbs)')
    a.add_argument('to', nargs='?', help='the territory or nation')
    a.add_argument('--max', type=int, dest='map_max', help='map: most territories to list (default 200)')
    a.add_argument('--timeout', type=float, help='wait: most seconds (default 30, at most 120)')
    a = sub.add_parser('modal', help='the window holding the input (menu, dialog, pop-up) and its buttons, in text')
    a.add_argument('--press', help='click a control: its number in the list, or its name or text')
    a.add_argument('--all', action='store_true', help='every visible control, not only buttons and text')
    a.add_argument('--save', action='store_true', help=SAVE_HELP)
    a.add_argument('--why', help=WHY_HELP)
    a = sub.add_parser('camera', help='move the view for the user watching (tiles), or follow units every 5 s')
    a.add_argument('x', type=int, nargs='?')
    a.add_argument('y', type=int, nargs='?')
    a.add_argument('--unit', type=int, help='centre on this unit id of yours')
    a.add_argument('--follow', help='army (your military units), off, or unit ids')
    a.add_argument('--jump', action='store_true', help='jump instead of panning')
    a = sub.add_parser('step', help='run a paused match for N game frames (15 = 1 s), then pause again')
    a.add_argument('frames', nargs='?', type=int, default=15)
    a = sub.add_parser('events', help='what happened in the match from engine hooks, one line each (frame, kind, '
                                      'ids, tile); Matrix Vision off: yours and what you saw; Matrix Vision on: all, marked [engine]')
    a.add_argument('--wait', type=float, default=0, help='block up to this many seconds for the first event')
    a.add_argument('--raw', action='store_true', help="one line per hit: no merging, other players' attrition kept")
    a = sub.add_parser('inbox', help='messages the user wrote in the viewer (Talk to Agent, End/Restart)')
    a.add_argument('--wait', type=float, default=0, help='block up to this many seconds for a message')
    a.add_argument('--peek', action='store_true', help='show unread messages without marking them read')
    a = sub.add_parser('reply', help="answer the user: the text appears in the viewer's feed")
    a.add_argument('text')
    a.add_argument('--to', help='the message number(s) this answers (12 or 12,14); default: every one read')
    a.add_argument('--check', action='store_true', help='this answers the last PLAY CHECK block (then no message '
                                                        'counts as answered unless --to names it)')
    a = sub.add_parser('chat', help="say a line in the game's chat (Wire: the chat command; LMH and the setup room: "
                                    'the keys)')
    a.add_argument('text')
    a.add_argument('--to', default='all', choices=['all', 'allies', 'enemies'], help='who hears it (a match)')
    a = sub.add_parser('notices', help="the game's latest lines for the player again (GAME NOTICE)")
    a.add_argument('--max', type=int, default=20)
    a = sub.add_parser('keys', help='list the hotkey rows (name, key, menu, selection) without pressing anything')
    a.add_argument('word', nargs='?', help='part of a row name or its hotkey-screen name (farm, idle, wonder)')
    a.add_argument('--mode', choices=['normal', 'build', 'script'], help='only the rows of one menu')
    a = sub.add_parser('restore', help='restore settings left by a crash')
    a.add_argument('--kill', action='store_true', help='first end a game an earlier run left running')
    a = sub.add_parser('wait', help='wait for: frame N | playing | menu | pump | seconds N (game time, at most 120)')
    a.add_argument('what', choices=['frame', 'playing', 'menu', 'pump', 'seconds'])
    a.add_argument('n', nargs='?', type=int)
    a.add_argument('--timeout', type=float, default=60)
    for name in ('get', 'dump'):
        a = sub.add_parser(name, help='read a state path (game.frame, MiscAccess::console_win, va:0x..:Type)')
        a.add_argument('path')
    a = sub.add_parser('members', help='class layout from rise.pdb (no game needed)')
    a.add_argument('cls')
    a = sub.add_parser('find-class', help='classes whose name matches a regex')
    a.add_argument('rx')
    a = sub.add_parser('sym', help='a symbol by name (address, signature) or a regex search')
    a.add_argument('name')
    a = sub.add_parser('console', help='run a developer-console line')
    a.add_argument('line')
    a.add_argument('--allow-sim', action='store_true', help='allow commands that change the game')
    a.add_argument('--timeout', type=float, default=10)
    a = sub.add_parser('trace', help='log calls of a function')
    a.add_argument('fn')
    a.add_argument('--n', type=int, default=20)
    a.add_argument('--for', dest='seconds', type=float, default=10)
    a.add_argument('--ret', action='store_true', help='also log the return value')
    a.add_argument('--no-args', action='store_true')
    a.add_argument('--time', action='store_true', help='time every call for all of --for; adds the slowest calls')
    a.add_argument('--slow', type=int, default=5, help='with --time: slowest calls to keep (1 to 50)')
    a = sub.add_parser('count', help='count calls of functions')
    a.add_argument('fns', nargs='+')
    a.add_argument('--for', dest='seconds', type=float, default=5)
    a.add_argument('--time', action='store_true', help='also time every call (total, mean, median, max, slowest)')
    a.add_argument('--slow', type=int, default=5, help='with --time: slowest calls to keep (1 to 50)')
    a = sub.add_parser('probe', help='record registers and memory at any instruction each time it runs')
    a.add_argument('at', help='0x..., a symbol name, or name+0xOFF')
    a.add_argument('--read', dest='reads', action='append', metavar='R',
                   help='ecx, [esp+8], "word [ecx+0x14]", "byte [[esi+4]+9]" (repeatable; default ecx)')
    a.add_argument('--n', type=int, default=50)
    a.add_argument('--for', dest='seconds', type=float, default=10)
    a.add_argument('--no-wait', action='store_true', help='return the id at once (results ID shows the hits)')
    a = sub.add_parser('unhook', help='remove a hook (id) or all')
    a.add_argument('id', nargs='?', default='all')
    a = sub.add_parser('log', help='captured OutputDebugString lines (or --console replies)')
    a.add_argument('--grep')
    a.add_argument('--tail', type=int, default=20)
    a.add_argument('--console', action='store_true')
    a = sub.add_parser('incident', help="a severe problem's text files, or your guess written into its folder")
    a.add_argument('n', nargs='?', type=int, help='its number (default the newest of this run)')
    a.add_argument('--file', help='incident.txt (default), dump.txt, match-log.txt or guess.md')
    a.add_argument('--find', help='only the lines that match: words or a regular expression')
    a.add_argument('--chars', type=int, help='most characters (default 4000, at most 12000)')
    a.add_argument('--guess', help='the guess to write as guess.md; - reads it from stdin')
    a = sub.add_parser('set', help='write a number to a state path (--allow-write)')
    a.add_argument('path')
    a.add_argument('value')
    a.add_argument('--allow-write', action='store_true')
    a = sub.add_parser('call', help='call a game function on the main thread (--allow-write)')
    a.add_argument('fn')
    a.add_argument('values', nargs='*')
    a.add_argument('--allow-write', action='store_true')
    a = sub.add_parser('clean-shots', help="delete a run's saved screenshots (default the current or last run)")
    a.add_argument('--run', help='run folder name, such as 2026-11-29-081')
    a.add_argument('--keep', action='append', metavar='WORD', help='keep screenshots whose name has WORD (repeatable)')
    a = sub.add_parser('look', help='see the game now: one throwaway JPEG, overwritten each time (nothing saved)')
    a.add_argument('--zoom', help='a part only: minimap, commands, selection, resources, top, play (the map '
                                  'above the bottom panel), or x,y,w,h')
    a.add_argument('--width', type=int, help='resize to this many pixels wide (fewer pixels = fewer tokens)')
    a.add_argument('--quality', type=int, help='JPEG quality 1..100 (default 80 when --width shrinks it)')
    a = sub.add_parser('screenshot', help='keep a picture: the next drawn frame as PNG in the run folder')
    a.add_argument('--name', help='a word added to the file name')
    a = sub.add_parser('move', help='move the virtual pointer (client pixels, as in a screenshot)')
    a.add_argument('x', type=int)
    a.add_argument('y', type=int)
    a.add_argument('--why', help=WHY_HELP)
    a = sub.add_parser('click', help='click at x y (virtual input; headless runs)')
    a.add_argument('x', type=int)
    a.add_argument('y', type=int)
    a.add_argument('--right', action='store_true')
    a.add_argument('--double', action='store_true')
    a.add_argument('--shift', action='store_true', help='hold Shift (places several buildings, adds to a selection)')
    a.add_argument('--ctrl', action='store_true', help='hold Ctrl')
    a.add_argument('--save', action='store_true', help=SAVE_HELP)
    a.add_argument('--why', help=WHY_HELP)
    a = sub.add_parser('drag', help='drag from x1 y1 to x2 y2')
    for k in ('x1', 'y1', 'x2', 'y2'):
        a.add_argument(k, type=int)
    a.add_argument('--right', action='store_true')
    a.add_argument('--steps', type=int, default=12)
    a.add_argument('--shift', action='store_true', help='hold Shift')
    a.add_argument('--ctrl', action='store_true', help='hold Ctrl')
    a.add_argument('--save', action='store_true', help=SAVE_HELP)
    a.add_argument('--why', help=WHY_HELP)
    a = sub.add_parser('wheel', help='mouse wheel at x y, delta notches (+ away from you)')
    a.add_argument('x', type=int)
    a.add_argument('y', type=int)
    a.add_argument('delta', type=int)
    a.add_argument('--why', help=WHY_HELP)
    a = sub.add_parser('key', help='press a key (a, F5, enter, esc, space, arrows, 0x41...) or --command NAME')
    a.add_argument('key', nargs='?')
    a.add_argument('--command', help='a game command name from its key bindings')
    a.add_argument('--ctrl', action='store_true')
    a.add_argument('--shift', action='store_true')
    a.add_argument('--alt', action='store_true')
    a.add_argument('--hold', dest='hold_ms', type=int, default=0, help='hold the key for ms')
    a.add_argument('--force', action='store_true', help='press a --command key even outside its menu')
    a.add_argument('--save', action='store_true', help=SAVE_HELP)
    a.add_argument('--why', help=WHY_HELP)
    a = sub.add_parser('type', help='type text into the game (chat, console, a name box)')
    a.add_argument('text')
    a.add_argument('--save', action='store_true', help=SAVE_HELP)
    a.add_argument('--why', help=WHY_HELP)
    sub.add_parser('input-test', help='check from inside the game that only virtual input reaches it')
    a = sub.add_parser('info', help="what a unit, building, Wonder or tech is and does (the game's data files); "
                                    "'wonders' lists every Wonder")
    a.add_argument('name', nargs='+')
    a.add_argument('--matches', type=int, default=3, help='how many matches to show (default 3)')
    a = sub.add_parser('atlas', help='search the Engine Atlas (page#section, evidence, text)')
    a.add_argument('query')
    a = sub.add_parser('run', help='run a Code Mode program from a file: TypeScript, the body of an async function '
                       'whose return value is the result (api-reference lists the functions)')
    a.add_argument('file')
    a.add_argument('--timeout', type=int, default=60000, metavar='MS',
                   help="the program's time limit in milliseconds (default 60000)")
    a = sub.add_parser('plan', help='standing orders and the next report: sleeps until it is ready')
    a.add_argument('--json', dest='plan_args', default='{}', metavar='ARGS',
                   help="the tool's arguments as a JSON object; - reads it from stdin (PowerShell eats the quotes)")
    a = sub.add_parser('api-reference', help='the Code Mode API, every function in one line, and the play guides')
    a.add_argument('--name', help='one function in full (units.roster), a namespace, or all')
    a.add_argument('--guide', help="one section of the play guides ('nation Romans')")
    a.add_argument('--find', help="the guides' lines that match these words or this regular expression")
    a = sub.add_parser('eval', help='one script expression, checked against the Atlas script-function table')
    a.add_argument('expr')
    a.add_argument('--allow-sim', action='store_true', help='allow functions that change the game')
    sub.add_parser('state', help='the match in game terms: time, players, ages, treasury, income')
    a = sub.add_parser('watch', help='hardware watchpoint: who writes (or reads) a state path')
    a.add_argument('path')
    a.add_argument('--rw', action='store_true', help='reads too')
    a.add_argument('--len', type=int, default=4, choices=[1, 2, 4])
    a.add_argument('--for', dest='seconds', type=float, default=10)
    a.add_argument('--n', type=int, default=20)
    a = sub.add_parser('view', help='where the user watches the game: the RoN-RV-Debugger window (nothing opens), '
                                    'else the live viewer as a Brave tab')    # app mode
    a.add_argument('--no-open', action='store_true', help='only print its address')
    a = sub.add_parser('window', help='front (takes focus) | back | min | restore')
    a.add_argument('action', choices=['front', 'back', 'min', 'restore'])
    a = sub.add_parser('agent-event', help="tell the RoN-RV-Debugger window what Claude Code is doing (its "
                                           "Notification hook runs this)")      # app mode
    a.add_argument('--kind', help='what happened: permission_prompt, idle_prompt, ...')
    a.add_argument('--message', default='', help='the text to show')
    a.add_argument('--stdin', action='store_true',
                   help="read a Claude Code hook's event (JSON) from stdin: its notification_type (else "
                        "hook_event_name) and message")
    a = sub.add_parser('play', help='run a match with stand-alone players, each a small Claude Code session of its own, '
                       'a fresh one at each handover, until one ends with a report (printed)')
    a.add_argument('--model', help='the Claude Code model the players run on')
    a.add_argument('--brief', help='what the first player is told (default: stdin when it is not a terminal)')
    a.add_argument('--folder', help='the folder with the agent pack (default: this one, else the engine\'s)')
    a.add_argument('--stop', action='store_true', help='stop the running player and its runner')
    a = sub.add_parser('tell', help='a message for the player, as if the person wrote it in the Talk box')
    a.add_argument('text')
    return p


def hook_event(raw):    # app mode
    """(kind, message) from a Claude Code hook's JSON input (bytes, read as UTF-8 whatever the console's code
    page): notification_type, else hook_event_name, and message."""
    if isinstance(raw, bytes):
        raw = raw.decode('utf-8-sig', errors='replace')
    try:
        ev = json.loads(raw or '{}')
    except ValueError:
        ev = None
    if not isinstance(ev, dict):
        raise SystemExit('error: agent-event --stdin wants a Claude Code hook event (a JSON object) on stdin')
    kind = ev.get('notification_type') or ev.get('hook_event_name')
    return (str(kind) if kind else None), str(ev.get('message') or '')


def hook_session(raw):    # app mode
    """{'transcript', 'session'} from a Claude Code hook's JSON input (every hook gets transcript_path and
    session_id): the window shows the session's model and tokens from that transcript (agentuse.py). {} when absent."""
    if isinstance(raw, bytes):
        raw = raw.decode('utf-8-sig', errors='replace')
    try:
        ev = json.loads(raw or '{}')
    except ValueError:
        return {}
    if not isinstance(ev, dict):
        return {}
    out = {}
    if isinstance(ev.get('transcript_path'), str) and ev['transcript_path'].strip():
        out['transcript'] = ev['transcript_path'].strip()
    if isinstance(ev.get('session_id'), str) and ev['session_id'].strip():
        out['session'] = ev['session_id'].strip()
    return out


def _ids(words):
    """--ids as given (nargs: '1 2', or '1,2', or both) -> one space-separated string, every id kept."""
    return ' '.join(w for word in words for w in str(word).replace(',', ' ').split()) if words else None


def _plan_args(text):
    """plan --json: the arguments object, checked as the MCP tool's are."""
    import mcp_tools        # the tool table: only this command reads it
    from toolargs import check_args, clean
    if text == '-':
        text = sys.stdin.read()
    try:
        args = json.loads(text.lstrip('\ufeff'))
    except ValueError as e:
        raise SystemExit('error: plan --json is not JSON: %s' % e)
    tool = mcp_tools.BY_NAME['plan']
    why = check_args(tool, args) if isinstance(args, dict) else 'plan --json takes a JSON object'
    if why:
        raise SystemExit('error: ' + why)
    return clean(tool, args)


def _plan(args):
    """The op `plan` over all its slices -> (its reply, what to do once it is printed: keep `got` for the next
    run)."""
    try:
        got = int(PLAN_GOT.read_text())
    except (OSError, ValueError):
        got = None
    client = planclient.PlanClient(got)
    rep, ticket = client.call(lambda a, t: request('plan', a, t), args)

    def printed():
        client.delivered(ticket)
        if ticket is not None:
            TMP.mkdir(parents=True, exist_ok=True)
            PLAN_GOT.write_text('' if client.got is None else str(client.got))
    return rep, printed


def to_request(ns):
    """Parsed command line -> (op, args, timeout in seconds) for request()."""
    c = ns.cmd
    timeout = 60
    if c == 'start':
        args = {'autostart': ns.autostart, 'set': ns.set, 'switches': ns.switch, 'steam': not ns.no_steam,
                'loud': ns.loud, 'logs': ns.logs, 'reveal': ns.reveal, 'deadline': ns.deadline,
                'trace': ns.trace, 'n': ns.n, 'unpause': ns.unpause, 'loads': ns.loads,
                'headless': not ns.visible, 'draw': not ns.no_draw, 'activation': ns.activation,
                'size': ns.size, 'solo': ns.solo, 'online': ns.online}
        if ns.you:
            args.update(_you_args(ns))
        return 'start', args, ns.deadline * 8 + 180
    if c == 'results':
        return 'results', {'id': ns.id}, timeout
    if c == 'unpause':
        return 'unpause', {'timeout': ns.timeout}, ns.timeout + 30
    if c == 'attach':
        return 'attach', {'pid': ns.pid}, timeout
    if c == 'restore':
        return 'restore', {'kill': ns.kill}, 90
    if c in ('stop', 'status', 'shutdown', 'hooks', 'pause', 'resume', 'panel'):
        return c, {}, 90 if c in ('stop', 'shutdown') else timeout
    if c == 'restart':
        return 'restart', {}, 30 * 8 + 400
    if c == 'modal':
        return 'modal', {'press': ns.press, 'all': ns.all, 'save': ns.save}, timeout
    if c == 'campaign':
        args = {'verb': ns.verb}
        for k, a in (('what', 'what'), ('to', 'to'), ('max', 'map_max'), ('timeout', 'timeout')):
            if getattr(ns, a) is not None:        # map_max: the map's --max (the global --max caps the printed lines)
                args[k] = getattr(ns, a)
        return 'campaign', args, 150 if ns.verb == 'wait' else timeout
    if c == 'camera':
        return 'camera', {k: v for k, v in (('x', ns.x), ('y', ns.y), ('unit', ns.unit), ('follow', ns.follow),
                                            ('jump', ns.jump)) if v is not None and v is not False}, timeout
    if c == 'units':
        return 'units', {'who': ns.who, 'enemies': ns.enemies, 'max': ns.max, 'idle': ns.idle}, timeout
    if c == 'roster':
        args = {k: v for k, v in (('city', ns.city), ('job', ns.job), ('id', ns.id)) if v is not None}
        return 'roster', dict(args, max=ns.max), timeout
    if c == 'group':
        args = {k: v for k, v in (('name', ns.name), ('ids', _ids(ns.ids)), ('rename', ns.rename)) if v is not None}
        for flag in ('drop', 'add'):
            if getattr(ns, flag):
                args[flag] = True
        return 'group', args, timeout
    if c == 'board':
        return 'board', {k: v for k, v in (('around', ns.around), ('radius', ns.radius)) if v is not None}, timeout
    if c == 'seen':
        return 'seen', {'who': ns.who, 'max': ns.max}, timeout
    if c == 'tile':
        return 'tile', {k: v for k, v in (('x', ns.x), ('y', ns.y), ('px', ns.px), ('py', ns.py),
                                          ('build', ns.build), ('who', ns.who)) if v is not None}, timeout
    if c == 'army':
        args = {'order': ns.order, 'x': ns.x, 'y': ns.y, 'ids': _ids(ns.ids)}
        if ns.who is not None:
            args['who'] = ns.who
        if ns.type:
            args['type'] = ns.type
        if ns.idle:
            args['idle'] = True
        return 'army', args, timeout + 60
    if c == 'can':
        return 'can', {'ids': _ids(ns.ids)}, timeout
    if c == 'cities':
        return 'cities', {}, timeout
    if c == 'playcheck':
        return 'playcheck', {}, timeout
    if c == 'sites':
        args = {'type': ns.type}
        if ns.city is not None:
            args['city'] = ns.city
        if ns.near:
            args['x'], args['y'] = ns.near
        if ns.spots is not None:
            args['max'] = ns.spots
        return 'sites', args, timeout
    if c == 'options':
        return 'options', {k: v for k, v in (('ids', _ids(ns.ids)), ('page', ns.page)) if v is not None}, timeout
    if c == 'order':
        args = {'verb': ns.verb}
        for k in ('x', 'y', 'target', 'type', 'count', 'stance', 'slot', 'button', 'city', 'angle', 'name'):
            if getattr(ns, k) is not None:
                args[k] = getattr(ns, k)
        if ns.ids:
            args['ids'] = _ids(ns.ids)
        for k in ('queue', 'siege', 'on', 'off'):
            if getattr(ns, k):
                args[k] = True
        return 'order', args, timeout
    if c == 'diplomacy':
        args = {'verb': ns.verb}
        if ns.player is not None:
            args['player'] = ns.player
        for k in ('peace', 'alliance'):
            if getattr(ns, k):
                args[k] = True
        for k in ('give', 'ask', 'attack'):
            if getattr(ns, k):
                args[k] = ' '.join(getattr(ns, k))
        return 'diplomacy', args, timeout
    if c == 'ctw':
        if ns.you:
            return 'ctw', dict(_you_args(ns), **_steam_args(ns)), 400
        return 'ctw', dict({'nation': ns.nation}, **_steam_args(ns)), 400
    if c == 'menu':
        return 'menu', dict(_you_args(ns) if ns.you else {}, **_steam_args(ns)), 30 * 8 + 180
    if c == 'mark':
        return 'mark', {}, timeout
    if c == 'step':
        return 'step', {'frames': ns.frames}, ns.frames / 15.0 + 90
    if c == 'inbox':
        args = {'wait': ns.wait, 'peek': ns.peek}
        if ns.wait and not ns.peek:
            # the shells above this wait: the engine ends it, taking nothing, once one is gone (a stopped
            # background command can lose its shell and leave this process running)
            import winproc
            args['watch'] = winproc.ancestors(os.getpid())
        return 'inbox', args, ns.wait + 30
    if c == 'events':
        args = {'wait': ns.wait, 'max': ns.max}
        if ns.raw:
            args['raw'] = True
        return 'events', args, ns.wait + 30
    if c == 'reply':
        return 'reply', {'text': ns.text, 'to': ns.to, 'check': ns.check}, timeout
    if c == 'chat':
        return 'chat', {'text': ns.text, 'to': ns.to}, timeout
    if c == 'notices':
        return 'notices', {'max': ns.max}, timeout
    if c == 'keys':
        return 'keys', {'word': ns.word, 'mode': ns.mode, 'max': max(ns.max, 40)}, timeout
    if c == 'wait' and ns.what == 'seconds':
        if ns.n is None:
            raise SystemExit('error: wait seconds needs a number')
        return 'wait', {'seconds': ns.n}, ns.n * 2 + 60
    if c == 'wait':
        args = {'timeout': ns.timeout}
        if ns.what == 'frame':
            if ns.n is None:
                raise SystemExit('error: wait frame needs a number')
            args['frame'] = ns.n
        elif ns.what in ('playing', 'menu'):
            args[ns.what] = True
        return 'wait', args, ns.timeout + 30
    if c in ('get', 'dump'):
        return c, {'path': ns.path, 'max': ns.max}, timeout
    if c == 'members':
        return 'members', {'cls': ns.cls, 'max': max(ns.max, 60)}, 180
    if c == 'find-class':
        return 'find_class', {'rx': ns.rx, 'max': ns.max}, 180
    if c == 'sym':
        return 'sym', {'name': ns.name, 'max': ns.max}, timeout
    if c == 'console':
        return 'console', {'line': ns.line, 'allow_sim': ns.allow_sim, 'timeout': ns.timeout}, ns.timeout + 30
    if c == 'trace':
        a = {'fn': ns.fn, 'n': ns.n, 'seconds': ns.seconds, 'ret': ns.ret, 'args': not ns.no_args}
        if ns.time:
            a.update({'time': True, 'slow': ns.slow})
        return 'trace', a, ns.seconds + 60
    if c == 'count':
        a = {'fns': ns.fns, 'seconds': ns.seconds}
        if ns.time:
            a.update({'time': True, 'slow': ns.slow})
        return 'count', a, ns.seconds + 60
    if c == 'probe':
        return 'probe', {'at': ns.at, 'reads': ns.reads or ['ecx'], 'n': ns.n, 'seconds': ns.seconds,
                         'wait': not ns.no_wait}, ns.seconds + 60
    if c == 'unhook':
        return 'unhook', {'id': ns.id}, timeout
    if c == 'log':
        return 'log', {'grep': ns.grep, 'tail': ns.tail, 'console': ns.console}, timeout
    if c == 'incident':
        ns.max = max(ns.max, 1000)         # lines printed: the text is cut by the engine (--chars)
        guess = sys.stdin.read() if ns.guess == '-' else ns.guess
        args = {'n': ns.n, 'file': ns.file, 'find': ns.find, 'max': ns.chars, 'guess': guess}
        return 'incident', {k: v for k, v in args.items() if v is not None}, timeout
    if c == 'set':
        return 'set', {'path': ns.path, 'value': ns.value, 'allow_write': ns.allow_write}, timeout
    if c == 'call':
        return 'call', {'fn': ns.fn, 'values': ns.values, 'allow_write': ns.allow_write}, timeout
    if c == 'window':
        return 'window', {'action': ns.action}, timeout
    if c == 'look':
        return 'look', {k: v for k, v in (('zoom', ns.zoom), ('width', ns.width), ('quality', ns.quality)) if v}, 30
    if c == 'clean-shots':
        return 'clean_shots', {'run': ns.run, 'keep': ns.keep}, 30
    if c == 'screenshot':
        return 'screenshot', {'name': ns.name}, 30
    if c == 'move':
        return 'move', {'x': ns.x, 'y': ns.y}, 30
    if c == 'click':
        return 'click', {'x': ns.x, 'y': ns.y, 'button': 'right' if ns.right else 'left', 'double': ns.double,
                         'shift': ns.shift, 'ctrl': ns.ctrl, 'save': ns.save}, 30
    if c == 'drag':
        return 'drag', {'x1': ns.x1, 'y1': ns.y1, 'x2': ns.x2, 'y2': ns.y2,
                        'button': 'right' if ns.right else 'left', 'steps': ns.steps, 'shift': ns.shift,
                        'ctrl': ns.ctrl, 'save': ns.save}, 60
    if c == 'wheel':
        return 'wheel', {'x': ns.x, 'y': ns.y, 'delta': ns.delta}, 30
    if c == 'key':
        if not ns.key and not ns.command:
            raise SystemExit('error: key needs a key name or --command')
        return 'key', {'key': ns.key, 'command': ns.command, 'ctrl': ns.ctrl, 'shift': ns.shift, 'alt': ns.alt,
                       'hold_ms': ns.hold_ms, 'force': ns.force, 'save': ns.save}, 30 + ns.hold_ms / 1000
    if c == 'type':
        return 'type', {'text': ns.text, 'save': ns.save}, 60
    if c == 'input-test':
        return 'input_test', {}, 30
    if c == 'view':
        return 'view', {'open': not ns.no_open}, 30
    if c == 'agent-event':      # app mode: a hook, not the agent (it takes none of the person's messages)
        raw = sys.stdin.buffer.read() if ns.stdin else None
        kind, message = hook_event(raw) if ns.stdin else (ns.kind, ns.message)
        if not kind:
            raise SystemExit('error: agent-event needs --kind or --stdin')
        return 'agent_event', dict({'kind': kind, 'message': message or '', '_source': 'hook'},
                                   **(hook_session(raw) if ns.stdin else {})), 10
    if c == 'tell':             # the main agent passes the person's words on: not the agent's own request
        return 'player_event', {'kind': 'tell', 'text': ns.text, '_source': 'hook'}, timeout
    if c == 'info':
        ns.max = max(ns.max, 120)          # lines printed: one entry is 10-25 lines, 'wonders' one per Wonder
        return 'info', {'name': ' '.join(ns.name), 'max': min(ns.matches, 10)}, 60
    if c == 'atlas':
        return 'atlas', {'query': ns.query, 'max': min(ns.max, 10)}, 60
    if c == 'run':
        try:
            with open(ns.file, encoding='utf-8-sig') as f:
                code = f.read()
        except (OSError, UnicodeDecodeError) as e:
            raise SystemExit('error: cannot read %s: %s' % (ns.file, e))
        ns.max = max(ns.max, 1000)         # lines printed: the result is capped by the engine (resultcap.py)
        return 'run_code', {'code': code, 'timeout_ms': ns.timeout}, ns.timeout / 1000 + 30
    if c == 'plan':
        ns.max = max(ns.max, 1000)         # lines printed: a report is bounded by the engine
        return 'plan', _plan_args(ns.plan_args), planclient.ANSWER_S
    if c == 'api-reference':
        ns.max = max(ns.max, 1000)         # lines printed: 'all' is the longest answer
        args = {k: getattr(ns, k) for k in ('name', 'guide', 'find') if getattr(ns, k)}
        return 'api_reference', dict(args, guides=guides.folder()), 30
    if c == 'eval':
        return 'eval', {'expr': ns.expr, 'allow_sim': ns.allow_sim}, 60
    if c == 'state':
        return 'state', {}, 60
    if c == 'watch':
        return 'watch', {'path': ns.path, 'kind': 'rw' if ns.rw else 'write', 'len': ns.len,
                         'seconds': ns.seconds, 'n': ns.n}, ns.seconds + 30
    raise SystemExit('unknown command ' + c)


def utf8_stdio(newline=None):
    """stdin, stdout and stderr in UTF-8 whatever the console: Python reads and writes a pipe in the ANSI code
    page (cp1252 here), which turns the person's non-ASCII text into '?' or bytes that are not UTF-8.
    errors='replace': a character or byte that cannot pass becomes a replacement mark, never an exception.
    newline='\\n' on stdout writes bare line feeds (the MCP stream)."""
    for name in ('stdin', 'stdout', 'stderr'):
        kw = {'encoding': 'utf-8', 'errors': 'replace'}
        if name == 'stdout' and newline is not None:
            kw['newline'] = newline
        try:
            getattr(sys, name).reconfigure(**kw)
        except (AttributeError, ValueError):
            pass


def main(argv=None):
    """Run one command: parse it, send it to the daemon, print the reply -> exit code (0 ok, 1 error)."""
    utf8_stdio()        # app mode: the agent reads this through a pipe (rvdbg.cmd inbox --wait)
    ns = build_parser().parse_args(argv)
    if ns.cmd == 'play':        # runs here for as long as the match lasts, not in the engine
        return playercli.main(ns, request, _daemon_pid)
    op, args, timeout = to_request(ns)
    if getattr(ns, 'why', None):
        args['why'] = ns.why          # Hybrid: why the mouse or keys (the Agent actions log's "by hand")
    if op not in HOOK_OPS:
        # the agent's CLI never speaks as the person's window or the app (the daemon trusts those sources, You play)
        args.pop('_source', None)
    pid = _daemon_pid() if op == 'shutdown' else None
    rep, printed = _plan(args) if op == 'plan' else (request(op, args, timeout), None)
    if pid and rep.get('ok'):
        # return only once it is gone: a command sent while it exits would reach it, not a new daemon
        import winproc
        if not winproc.wait_exit(pid, 15):
            rep.setdefault('data', {}).setdefault('lines', []).append('the daemon (pid %d) is still exiting' % pid)
    if op == 'agent_event' and not ns.json:
        # a hook: SessionStart adds what it prints to the agent's context, so nothing; and exit 0 even with the
        # engine down, else Claude Code shows a hook error in the agent's pane at each event
        return 0
    if ns.json:
        print(json.dumps(rep, indent=1))
    else:
        for line in format_reply(rep, ns.max):
            print(line)
    if printed:
        sys.stdout.flush()
        printed()
    return 0 if rep.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
