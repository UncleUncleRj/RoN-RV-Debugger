"""Safety rules and argument decoding: which console commands need --allow-sim, trace specs from
the mangled signature, start-up hang classification."""
import struct

# Console commands that only read, or control the session (Atlas, devtools page, "The developer
# console"). Everything else needs --allow-sim: it may change the game directly on this machine,
# outside the command queue, so replays and sync checks of the run are no longer valid.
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
        tt = t.target if t.kind in ('ptr', 'ref') else None
        if tt is not None and tt.kind == 'class' and tt.cls == 'String':
            strs[str(slot)] = 'String'
        elif tt is not None and tt.kind == 'char':
            strs[str(slot)] = 'a'
        elif tt is not None and tt.kind == 'wchar':
            strs[str(slot)] = 'w'
        slot += _slots(t)
    spec = {'conv': conv, 'nargs': slot, 'strs': strs}
    return spec, params


def decode_arg(t, words):
    """Raw stack words (hex strings) -> display text for one parameter."""
    vals = [int(w, 16) if isinstance(w, str) else int(w) for w in words]
    v = vals[0] & 0xFFFFFFFF
    k = t.kind
    if k == 'float' and t.size == 4:
        return '%g' % struct.unpack('<f', struct.pack('<I', v))[0]
    if k == 'float':
        return '%g' % struct.unpack('<d', struct.pack('<II', v, vals[1] & 0xFFFFFFFF))[0]
    if k in ('int', 'char', 'enum'):
        size = t.size or 4
        v &= (1 << (8 * size)) - 1
        if v >= 1 << (8 * size - 1):
            v -= 1 << (8 * size)
        return str(v)
    if k in ('uint', 'wchar'):
        return str(v & ((1 << (8 * (t.size or 4))) - 1))
    if k == 'bool':
        return 'true' if v & 0xFF else 'false'
    return '0x%X' % v


def input_allowed(mp, online=False):
    """Virtual input is ordinary player input (no --allow-sim). In a multiplayer game only in online mode:
    clicks and keys become the game's own commands, sent to every machine like any player's."""
    if mp and not online:
        return False, 'refused: this is a multiplayer game (input is for online mode: start --online)'
    return True, ''


# The two switches (docs/wire-play.md, "The two switches"). Play: how the agent acts, by orders (Play-by-Wire) or
# by look, mouse and hotkeys as a person (Play-by-LMH). Sight: what the agent may know, what the player could see
# (In sight) or everything the engine knows (Engine). A single-player start sets Wire + Engine, an online start
# LMH + In sight; only the user switches, in the viewer. Outside a match neither switch limits anything; the
# multiplayer refusals in the ops apply on top in every combination.
PLAY_MODES = {'wire': 'Play-by-Wire', 'lmh': 'Play-by-LMH'}
SIGHT_MODES = {'insight': 'In sight', 'engine': 'Engine'}

# What an op may do during a match in each combination: 'run'; 'filtered' (runs, its answer limited to what the
# player could see); 'limited' (runs within the In sight limits on what goes in and comes out); 'refused'.
# Engine cells are 'run': the op gives the whole picture. Cells in the order of MODE_CELLS.
MODE_CELLS = (('wire', 'insight'), ('wire', 'engine'), ('lmh', 'insight'), ('lmh', 'engine'))
_ROWS = (
    # the screen and the hands
    (('run', 'run', 'run', 'run'), ('look', 'frame', 'modal', 'panel', 'keys', 'screenshot', 'clean_shots',
                                    'move', 'click', 'drag', 'wheel', 'key', 'type', 'input_test')),
    # orders: own units, as player commands
    (('run', 'run', 'refused', 'refused'), ('order', 'army')),
    # reads and events
    (('filtered', 'run', 'refused', 'run'), ('state', 'units', 'seen', 'tile', 'events', 'can', 'options', 'sites', 'cities')),
    # the view and the clock (LMH: the minimap, the arrow keys, the pause hotkey)
    (('run', 'run', 'refused', 'refused'), ('camera', 'pause', 'resume', 'step', 'unpause')),
    # script orders (army with who: mode_rule)
    (('limited', 'run', 'refused', 'refused'), ('explore',)),
    # the raw engine and engine writes
    (('limited', 'run', 'refused', 'run'), ('eval', 'get', 'dump', 'watch', 'trace', 'hooks', 'unhook', 'results',
                                            'count', 'log', 'set', 'call', 'console')),
    # always: lifecycle, the windows and talk, pacing, the documentation (no game read)
    (('run', 'run', 'run', 'run'), ('start', 'stop', 'restart', 'battle', 'battle_options', 'quick_match', 'ctw',
                                    'ctw_nations',
                                    'status', 'shutdown', 'restore', 'attach', 'window', 'view', 'inbox', 'reply',
                                    'say', 'agent_event', 'wait', 'atlas', 'sym', 'members', 'find_class',
                                    'chat', 'notices', 'group',       # group: names for your own ids     # chat: Wire the command, LMH the keys (op_chat)
                                    'menu', 'mark',                   # menu: the Main Menu start; mark: a You game's mark
                                    'debug_status')),                 # the window's debug status (no game call)
)
MODE_TABLE = {op: cells for cells, ops in _ROWS for op in ops}
_SCRIPT_ORDER = ('limited', 'run', 'refused', 'refused')


def mode_rule(op, args, play, sight):
    """-> 'run' | 'filtered' | 'limited' | 'refused' for an op during a match (names as Daemon.handle sees them,
    '-' as '_'). An op not in MODE_TABLE is refused on In sight (fail closed) and runs on Engine."""
    op = op.replace('-', '_')
    cells = MODE_TABLE.get(op)
    if op == 'army' and ((args or {}).get('who') is not None or str((args or {}).get('order', '')).lower() == 'explore'):
        cells = _SCRIPT_ORDER                   # another seat's units, or explore: the script functions
    i = MODE_CELLS.index((play, sight))
    if cells is None:
        return 'refused' if sight == 'insight' else 'run'
    return cells[i]


# the 'filtered' ops whose In sight filter is built (sight.py, events.py; the ops read self._tl.mode): they run on In
# sight
FILTER_BUILT = {'state', 'units', 'seen', 'tile', 'events', 'can', 'options', 'sites', 'cities'}  # these five: your own only

# the 'limited' ops whose In sight limits are built (sightlimits.py; the ops read self._tl.mode): they run on In sight
# within them. 'explore' is army's order (no op of its own); a 'limited' op added later without its limits is refused.
LIMITS_BUILT = {'eval', 'get', 'dump', 'watch', 'trace', 'hooks', 'unhook', 'results', 'count', 'log', 'set', 'call',
                'console', 'army', 'explore'}

# until the In sight filter and limits are built, the other 'filtered' and 'limited' ops fail closed with these
# reasons
NOT_BUILT = {'filtered': 'its In sight filter is not built yet: not filtered yet',
             'limited': 'its In sight limits are not classified yet'}


def refusal(op, play, sight, mode='refused'):
    """The one line for an op the switches refuse, naming the switch that refuses it: Sight when Engine would let
    it run, else Play-by-LMH. mode 'filtered' / 'limited': an In sight op whose filter or limits are not built."""
    name = op.replace('_', '-')
    head = 'refused by Sight: In sight (only what the player could see) during a match: %s (%s)'
    if mode in NOT_BUILT:
        return head % (name, NOT_BUILT[mode])
    if sight == 'insight' and (play == 'wire' or mode_rule(op, {}, play, 'engine') != 'refused'):
        why = ('Play-by-LMH + In sight is the screen only: look, panel, modal, keys, and the mouse and hotkeys'
               if play == 'lmh' else 'not classified for In sight, so refused')
        return head % (name, why)
    return ('refused by Play-by-LMH (look, mouse, hotkeys) during a match: %s (act by look, panel, modal, keys, '
            'click, drag, key, type; the minimap and arrow keys move the view, the pause hotkey pauses)' % name)


COMBINATIONS = {
    ('wire', 'insight'): 'Play-by-Wire + In sight (a bot playing fair): play by orders; reads and events show only '
                         'what the player could see; the raw engine tools and script orders work within the In '
                         'sight limits.',
    ('wire', 'engine'): 'Play-by-Wire + Engine (a bot with the engine open): orders, and reads and events with the '
                        'whole picture (engine knowledge); every tool works.',
    ('lmh', 'insight'): 'Play-by-LMH + In sight (a person at the keyboard): during a match only the screen, mouse '
                        'and hotkeys (look, panel, modal, keys, click, drag, key, type); no orders, reads, events, '
                        'camera, clock or raw engine tools.',
    ('lmh', 'engine'): 'Play-by-LMH + Engine (a person with a debugger): act only by mouse and hotkeys (no orders, '
                       'camera or clock); state, units, seen, tile, events and the raw engine tools give the whole '
                       'picture.',
}


# You play (docs/you-play.md "While the person plays"): the person plays the game in its own window and the debugger
# records. For the whole run, menus included, the agent may only read, talk and look things up; everything else is
# refused (fail closed: an op not listed here is refused). The person's own buttons and the app are not the agent.
YOU_ALLOWED = frozenset((
    # reads (not options or can: they put the objects in the person's selection for a moment; modal only without
    # press, you_refusal)
    'state', 'units', 'seen', 'tile', 'events', 'sites', 'cities', 'get', 'dump', 'log', 'look',
    'frame', 'modal', 'panel', 'keys', 'screenshot',
    # talk, with the person (not chat: the game's chat speaks from the person's seat, or types into their window)
    'inbox', 'reply', 'say', 'notices',
    # the documentation
    'atlas', 'sym', 'members', 'find_class',
    # the session
    # (mark: an ordinary mark or the severe mark, severe=true, when the person asks: a file in the run, no game act)
    'status', 'wait', 'view', 'agent_event', 'mark', 'debug_status'))


def you_refusal(op, args=None):
    """None when the agent may run op with args while the person plays (YOU_ALLOWED), else the one line that
    refuses it."""
    op = (op or '').replace('-', '_')
    if op == 'modal' and (args or {}).get('press') not in (None, ''):
        return ('refused: the person is playing this game (You play): modal --press clicks in their game; modal '
                'without it reads the window')
    if op in YOU_ALLOWED:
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
