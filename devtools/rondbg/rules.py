"""Safety rules and argument decoding: which console commands need --allow-sim, trace specs from
the mangled signature, start-up hang classification."""
import struct

# Console commands that only read, or control the session (Atlas, devtools page, "The developer
# console"). Everything else needs --allow-sim: it may change the game directly on this machine,
# outside the command queue, so replays and sync checks of the run are then not valid.
SAFE_CONSOLE = {
    '?', 'cls', 'close', 'exit', 'quit', 'go', 'pause', 'break', 'coord', 'name', 'cursor', 'camera',
    'zoom', 'wheel', 'cbehind', 'bbox', 'ranges', 'colors', 'textureusage', 'loglevel', 'create_report',
    'helptext', 'interface', 'graphics', 'sounds', 'jukebox', 'select', 'next', 'object',
}


def console_allowed(line, mp, allow_sim):
    """-> (ok, reason)."""
    if mp:
        return False, 'refused: this is a multiplayer game'
    words = line.strip().split()
    if not words:
        return False, 'empty console line'
    cmd = words[0].lower()
    if cmd in SAFE_CONSOLE or allow_sim:
        return True, ''
    return False, ('"%s" may change the game outside the command queue; pass --allow-sim to run it '
                   '(the run is then marked altered)' % cmd)


def classify_start(elapsed_s, window_seen, recent_cpu_ms, deadline_s=30):
    """Start-up watchdog. recent_cpu_ms: CPU the game used in the last 5 s."""
    if window_seen:
        return 'ok'
    if elapsed_s >= deadline_s and recent_cpu_ms is not None and recent_cpu_ms < 50:
        return 'start-hang'
    if elapsed_s >= 2 * deadline_s:
        return 'start-timeout'
    return 'waiting'


def _slots(t):
    """The stack words a parameter of type t takes: 2 for an 8-byte number, else 1."""
    return 2 if t.size == 8 and t.kind in ('int', 'uint', 'float') else 1


def trace_spec(sig, types):
    """Signature -> (spec for the agent's hook(), [(param text, TypeInfo, first slot)])."""
    conv = sig.conv if sig else 'cdecl'
    params, slot, strs = [], 0, {}
    for p in (sig.params if sig else []):
        if p == '...':
            break
        t = types.from_text(p)
        params.append((p, t, slot))
        target = t.target if t.kind in ('ptr', 'ref') else None
        if target is not None and target.kind == 'class' and target.cls == 'String':
            strs[str(slot)] = 'String'
        elif target is not None and target.kind == 'char':
            strs[str(slot)] = 'a'
        elif target is not None and target.kind == 'wchar':
            strs[str(slot)] = 'w'
        slot += _slots(t)
    spec = {'conv': conv, 'nargs': slot, 'strs': strs}
    return spec, params


def decode_arg(t, words):
    """Raw stack words (hex strings) -> display text for one parameter."""
    vals = [int(w, 16) if isinstance(w, str) else int(w) for w in words]
    v = vals[0] & 0xFFFFFFFF
    kind = t.kind
    if kind == 'float' and t.size == 4:
        return '%g' % struct.unpack('<f', struct.pack('<I', v))[0]
    if kind == 'float':
        return '%g' % struct.unpack('<d', struct.pack('<II', v, vals[1] & 0xFFFFFFFF))[0]
    if kind in ('int', 'char', 'enum'):
        size = t.size or 4
        v &= (1 << (8 * size)) - 1
        if v >= 1 << (8 * size - 1):
            v -= 1 << (8 * size)
        return str(v)
    if kind in ('uint', 'wchar'):
        return str(v & ((1 << (8 * (t.size or 4))) - 1))
    if kind == 'bool':
        return 'true' if v & 0xFF else 'false'
    return '0x%X' % v


def input_allowed(mp, online=False):
    """Virtual input is ordinary player input (no --allow-sim). In a multiplayer game only in online mode:
    clicks and keys become the game's own commands, sent to every machine like any player's."""
    if mp and not online:
        return False, 'refused: this is a multiplayer game (input is for online mode: start --online)'
    return True, ''


# The two switches (docs/pure-wire.md, "The switches"; docs/wire-play.md for Sight's filter and limits). Play: how
# the agent acts: Play-by-Wire only by engine routes (orders, order use, camera, pause, the chat command; no mouse or
# keys during a match), Hybrid by orders first and the mouse and keys when no order can do it, Play-by-LMH (look,
# mouse, hotkeys) only by the mouse and keys, as a person. Sight, the toggle "Matrix Vision": off ('insight')
# the agent knows only what the player could see; on ('engine') everything the engine knows. Every start sets
# Hybrid, with the toggle on in single player and off online; only the person switches, in the viewer. Outside a
# match neither switch limits anything; the multiplayer refusals in the ops apply on top in every combination.
PLAY_MODES = {'wire': 'Play-by-Wire', 'hybrid': 'Hybrid', 'lmh': 'Play-by-LMH'}
SIGHT_MODES = {'insight': 'Matrix Vision off', 'engine': 'Matrix Vision on'}
SIGHT_TOGGLE = 'Matrix Vision'

# What an op may do during a match in each combination: 'run'; 'filtered' (runs, its answer limited to what the
# player could see); 'limited' (runs within the sight limits on what goes in and comes out); 'refused'.
# Matrix Vision on cells are 'run': the op gives the whole picture. Cells in the order of MODE_CELLS.
MODE_CELLS = (('wire', 'insight'), ('wire', 'engine'), ('hybrid', 'insight'), ('hybrid', 'engine'),
              ('lmh', 'insight'), ('lmh', 'engine'))
HAND_OPS = ('move', 'click', 'drag', 'wheel', 'key', 'type', 'input_test')
# sent with the source 'hook' (rondbg.py): Claude Code's own hooks and the stand-alone players' runner, not the agent,
# so they take none of the person's messages, and neither the switches nor You play limit them
HOOK_OPS = ('agent_event', 'player_event')
_HANDS = ('refused', 'refused', 'run', 'run', 'run', 'run')
_ROWS = (
    # the screen: reading it, in every mode
    (('run',) * 6, ('look', 'frame', 'modal', 'panel', 'keys', 'screenshot', 'clean_shots')),
    # the hands: not on Play-by-Wire
    (_HANDS, HAND_OPS),
    # orders: own units, as player commands
    (('run', 'run', 'run', 'run', 'refused', 'refused'), ('order', 'army')),
    # the Conquer the World map by the engine (campaign.py): its acts are engine routes (refused on LMH); its reads
    # are filtered with Matrix Vision off (the other nations' tribute and the armies the map does not show)
    (('filtered', 'run', 'filtered', 'run', 'refused', 'refused'), ('campaign',)),
    # reads and events
    (('filtered', 'run', 'filtered', 'run', 'refused', 'run'),
     ('state', 'units', 'roster', 'seen', 'tile', 'events', 'can', 'options', 'sites', 'cities', 'diplomacy', 'board',
      'playcheck')),
    # the view and the clock (LMH: the minimap, the arrow keys, the pause hotkey)
    (('run', 'run', 'run', 'run', 'refused', 'refused'), ('camera', 'pause', 'resume', 'step', 'unpause')),
    # script orders (army with who: mode_rule)
    (('limited', 'run', 'limited', 'run', 'refused', 'refused'), ('explore',)),
    # the raw engine and engine writes
    (('limited', 'run', 'limited', 'run', 'refused', 'run'),
     ('eval', 'get', 'dump', 'watch', 'trace', 'hooks', 'unhook', 'results', 'count', 'log', 'set', 'call', 'console',
      'probe')),
    # always: lifecycle, the windows and talk, pacing, the documentation (no game read)
    (('run',) * 6, ('start', 'stop', 'restart', 'battle', 'battle_options', 'quick_match', 'ctw',
                    'ctw_nations',
                    'status', 'shutdown', 'restore', 'attach', 'window', 'view', 'inbox', 'reply',
                    'say', 'wait', *HOOK_OPS, 'atlas', 'sym', 'members', 'find_class', 'info',
                    # chat: Wire/Hybrid the command, LMH the keys (op_chat); group: names for your own ids
                    'chat', 'notices', 'group',
                    'menu', 'mark',                   # menu: the Main Menu start; mark: a You game's mark
                    'debug_status',                   # the window's debug status (no game call)
                    # Code Mode: each API call a program makes is checked on its own (codeops.py)
                    'run_code', 'api_reference',
                    # seed sweeps: a start, its reads and its cancel (sweepops.py)
                    'sweep_start', 'sweep_status', 'sweep_result', 'sweep_cancel',
                    # the standing orders (planops.py): each order they send is checked on its own
                    'plan', 'plan_hold',         # plan_hold: the person's button; it refuses every other source
                    # a severe problem's folder: its files, the agent's guess (no game call)
                    'incident')),
)
MODE_TABLE = {op: cells for cells, ops in _ROWS for op in ops}
_SCRIPT_ORDER = ('limited', 'run', 'limited', 'run', 'refused', 'refused')
_ORDERS = MODE_TABLE['order']


def diplomacy_acts(args):
    """diplomacy with a verb other than show sends player commands (diplomacy.py): an order; without one it reads."""
    return str((args or {}).get('verb') or 'show').strip().lower() not in ('show', '')


def mode_rule(op, args, play, sight):
    """-> 'run' | 'filtered' | 'limited' | 'refused' for an op during a match (names as Daemon.handle sees them,
    '-' as '_'). An op not in MODE_TABLE is refused with Matrix Vision off (fail closed) and runs with it on."""
    op = op.replace('-', '_')
    cells = MODE_TABLE.get(op)
    if op == 'army' and ((args or {}).get('who') is not None or str((args or {}).get('order', '')).lower() == 'explore'):
        cells = _SCRIPT_ORDER                   # another seat's units, or explore: the script functions
    if op == 'diplomacy' and diplomacy_acts(args):
        cells = _ORDERS                         # war, propose, accept ...: player commands, as order
    # modal --press runs everywhere: on Wire and Hybrid the engine presses a button (modalops.py _press); a control with
    # no engine press is clicked, which op_modal itself refuses on Wire during a match
    i = MODE_CELLS.index((play, sight))
    if cells is None:
        return 'refused' if sight == 'insight' else 'run'
    return cells[i]


def map_rule(op, args, play, sight):
    """-> the rule for op while the Conquer the World map is up and no battle plays (SwitchOps.mode_of): the Play switch
    counts for the hands (refused on Play-by-Wire; Hybrid logs them "by hand") and for the campaign op (an engine route:
    refused on Play-by-LMH, filtered with Matrix Vision off); everything else runs as at the menus."""
    op = op.replace('-', '_')
    if op in HAND_OPS or op == 'campaign':
        return mode_rule(op, args, play, sight)
    return 'run'


def by_hand(op, args, play, playing):
    """True when op is (or, for modal --press, may fall back to) the mouse or keys on Hybrid during a match or on the
    Conquer the World map (playing: either): the reason is kept, and the Agent actions log marks a mouse or key action
    "by hand" (an engine press is not)."""
    op = (op or '').replace('-', '_')
    if play != 'hybrid' or not playing:
        return False
    return op in HAND_OPS or (op == 'modal' and (args or {}).get('press') not in (None, ''))


# the 'filtered' ops whose In sight filter is built (sight.py, events.py; the ops read self._tl.mode): they run on In
# sight
FILTER_BUILT = {'state', 'units', 'roster', 'seen', 'tile', 'events', 'can', 'options', 'sites', 'cities', 'diplomacy',
                'campaign', 'board', 'playcheck'}  # roster, can, options, sites, cities, diplomacy: your own only;
# board: sight.py;
# playcheck: your own side and rare resources on explored ground (playcheckops.py)

# the 'limited' ops whose In sight limits are built (sightlimits.py; the ops read self._tl.mode): they run on In sight
# within them. 'explore' is army's order (no op of its own); a 'limited' op added later without its limits is refused.
LIMITS_BUILT = {'eval', 'get', 'dump', 'watch', 'trace', 'hooks', 'unhook', 'results', 'count', 'log', 'set', 'call',
                'console', 'army', 'explore'}

# the other 'filtered' and 'limited' ops (no In sight filter or limits built for them) fail closed with these
# reasons
NOT_BUILT = {'filtered': 'its filter for Matrix Vision off is not built yet: not filtered yet',
             'limited': 'its limits for Matrix Vision off are not classified yet'}


def refusal(op, play, sight, mode='refused', args=None, on_map=False):
    """The one line for an op the switches refuse, naming the switch that refuses it: Matrix Vision when
    turning it on would let it run, else Play-by-Wire when Hybrid would, else Play-by-LMH. mode 'filtered' /
    'limited': an op whose filter or limits for Matrix Vision off are not built. on_map: refused on the
    Conquer the World map (map_rule), not in a match."""
    name = op.replace('_', '-')
    where = 'on the Conquer the World map' if on_map else 'during a match'
    head = 'refused by %s: off (only what the player could see) %s: %%s (%%s)' % (SIGHT_TOGGLE, where)
    if mode in NOT_BUILT:
        return head % (name, NOT_BUILT[mode])
    if sight == 'insight' and mode_rule(op, args or {}, play, 'engine') != 'refused':
        why = ('Play-by-LMH with Matrix Vision off is the screen only: look, panel, modal, keys, and the mouse and '
               'hotkeys' if play == 'lmh' else 'not classified for Matrix Vision off, so refused')
        return head % (name, why)
    if play == 'wire' and mode_rule(op, args or {}, 'hybrid', sight) != 'refused':
        if on_map:
            return ('refused by Play-by-Wire (engine routes only, no mouse or keys) on the Conquer the World map: %s '
                    '(act by campaign and modal --press; if they cannot do it, tell the person: Hybrid lets the mouse '
                    'and keys help, and only they switch)' % name)
        return ('refused by Play-by-Wire (engine routes only, no mouse or keys) during a match: %s (act by order, '
                'order use, diplomacy, camera, pause, step, chat; if no order can do it, tell the person: Hybrid '
                'lets the mouse and keys help, and only they switch)' % name)
    return ('refused by Play-by-LMH (look, mouse, hotkeys) %s: %s (act by look, panel, modal, keys, click, drag, key, '
            'type; the minimap and arrow keys move the view, the pause hotkey pauses)' % (where, name))


_FAIR = 'reads and events show only what the player could see; the raw engine tools and script orders work within ' \
        'those limits'
_ALL = 'reads and events give the whole picture (engine knowledge); every engine tool works'
COMBINATIONS = {
    ('wire', 'insight'): 'Play-by-Wire, %s off (a bot playing fair): act only by engine routes (order, order use, '
                         'camera, pause, step, chat), no mouse or keys during a match; %s.' % (SIGHT_TOGGLE, _FAIR),
    ('wire', 'engine'): 'Play-by-Wire, %s on (a bot with the engine open): act only by engine routes, no mouse or '
                        'keys during a match; %s.' % (SIGHT_TOGGLE, _ALL),
    ('hybrid', 'insight'): 'Hybrid, %s off: act by orders first; use the mouse and keys only when no order or '
                           'button press can do it, or an order\'s reply says the game did nothing (give why=, it '
                           'goes in the log as "by hand"); %s.' % (SIGHT_TOGGLE, _FAIR),
    ('hybrid', 'engine'): 'Hybrid, %s on: act by orders first; the mouse and keys only when no order or button press '
                          'can do it, or an order\'s reply says the game did nothing (give why=, logged "by hand"); '
                          '%s.' % (SIGHT_TOGGLE, _ALL),
    ('lmh', 'insight'): 'Play-by-LMH, %s off (a person at the keyboard): during a match only the screen, mouse and '
                        'hotkeys (look, panel, modal, keys, click, drag, key, type); no orders, reads, events, camera, '
                        'clock or raw engine tools.' % SIGHT_TOGGLE,
    ('lmh', 'engine'): 'Play-by-LMH, %s on (a person with a debugger): act only by mouse and hotkeys (no orders, '
                       'camera or clock); state, units, seen, tile, events and the raw engine tools give the whole '
                       'picture.' % SIGHT_TOGGLE,
}

# the window's caption beside the switches: one short line for each combination (docs/pure-wire.md "In the window")
CAPTIONS = {
    ('wire', 'insight'): 'Gives orders only; knows only what you can see',
    ('wire', 'engine'): 'Gives orders only; sees everything',
    ('hybrid', 'insight'): 'Gives orders, uses the mouse when it must; knows only what you can see',
    ('hybrid', 'engine'): 'Gives orders, uses the mouse when it must; sees everything',
    ('lmh', 'insight'): 'Plays by mouse and keys; knows only the screen',
    ('lmh', 'engine'): 'Plays by mouse and keys; may read the whole engine',
}


# You play (docs/you-play.md "While the person plays"): the person plays the game in its own window and the debugger
# records. For the whole run, menus included, the agent may only read, talk and look things up; everything else is
# refused (fail closed: an op not listed here is refused). The person's own buttons and the app are not the agent.
YOU_ALLOWED = frozenset((
    # reads (not options or can: they put the objects in the person's selection for a moment; modal only without
    # press, you_refusal)
    'state', 'units', 'roster', 'seen', 'tile', 'events', 'sites', 'cities', 'board', 'get', 'dump', 'log', 'look',
    'frame', 'modal', 'panel', 'keys', 'screenshot',
    # talk, with the person (not chat: the game's chat speaks from the person's seat, or types into their window)
    'inbox', 'reply', 'say', 'notices',
    # the documentation (info: the game's data files and its damage table, read only)
    'atlas', 'sym', 'members', 'find_class', 'info',
    # the session
    # (incident: the files of a severe problem and the agent's guess beside them, no game act)
    # (mark: an ordinary mark or the severe mark, severe=true, when the person asks: a file in the run, no game act)
    'status', 'wait', 'view', 'mark', 'incident', 'debug_status', *HOOK_OPS,
    # Code Mode: a program's API calls meet this gate one by one (codeops.py)
    'run_code', 'api_reference',
    # a seed sweep's reads (its start is refused: it starts battles)
    'sweep_status', 'sweep_result',
    # the standing orders: nothing starts while the person plays, and its handshake says so
    'plan'))


def you_refusal(op, args=None):
    """None when the agent may run op with args while the person plays (YOU_ALLOWED), else the one line that
    refuses it."""
    op = (op or '').replace('-', '_')
    if op == 'modal' and (args or {}).get('press') not in (None, ''):
        return ('refused: the person is playing this game (You play): modal --press clicks in their game; modal '
                'without it reads the window')
    if op in YOU_ALLOWED or (op == 'diplomacy' and not diplomacy_acts(args)):     # diplomacy without a verb reads
        return None
    return ('refused: the person is playing this game (You play): %s is not for the agent while they play (reads, '
            'talk and the documentation stay open; act only if they ask, and then only by reading)' % op.replace('_', '-'))


# The multiplayer debug mode (docs/debug-sessions.md): on by itself while a multiplayer match plays. What the debug
# sessions add only reads then; their one game call left is the message log line (dbgline: MessageWin::
# add_simple_message, drawn on this machine only, nothing sent). Fail closed: any other call or write is refused.
MP_DEBUG_CALLS = frozenset({'dbgline'})


def debug_call_refusal(mode, op):
    """None when the debug sessions' code may make the game call or write op in debug mode mode ('single' or
    'multiplayer'), else the line that refuses it."""
    if mode != 'multiplayer' or op in MP_DEBUG_CALLS:
        return None
    return ('refused by the multiplayer debug mode: %s calls or writes the game, and while a multiplayer match plays '
            'the debugger only reads (the message log line is its one call)' % op)


# a Main Menu start for the agent: the Play switch stays on Play-by-LMH at the menus
PLAY_LOCK_REASON = 'Play-by-LMH until a battle starts (a Main Menu start)'


ORDER_WAIT_S = 2.5        # longest wait after an order online, seconds


def order_wait_frames(turn_length):
    """Frames to wait after an order online: two turns (an order runs a turn after the turn it was given
    in; TurnControl::turn_length, +0x3C, frames a turn). 10 frames a turn when it cannot be read."""
    if not isinstance(turn_length, int) or turn_length <= 0:
        turn_length = 10
    return 2 * min(turn_length, 30)
