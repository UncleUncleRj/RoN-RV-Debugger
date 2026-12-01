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


# Play modes. Play-by-Wire: every command. Play-by-LMH (Look, Mouse, Hotkeys): during a match the agent
# plays by sight, as a person at the keyboard does, and only these ops run (names as Daemon.handle sees
# them, '-' as '_'); at the menus and in the lobby every command still works. start --online defaults to
# LMH, every other start to Wire; the user switches in the viewer.
PLAY_MODES = {'wire': 'Play-by-Wire', 'lmh': 'Play-by-LMH'}
LMH_OPS = frozenset({
    'start', 'stop', 'shutdown', 'restore', 'status',                       # lifecycle
    'look', 'frame', 'screenshot', 'clean_shots', 'modal', 'panel', 'keys',  # what is on the screen
    'move', 'click', 'drag', 'wheel', 'key', 'type', 'input_test',          # the player's hands
    'wait', 'view', 'inbox', 'reply', 'say',                                # pacing and the viewer
    'atlas', 'sym', 'members', 'find_class',                                # documentation, no game read
})


def lmh_allowed(op):
    """-> (ok, reason) for an op during a match in Play-by-LMH."""
    if op in LMH_OPS:
        return True, ''
    return False, ('refused in Play-by-LMH (look, mouse, hotkeys) during a match: %s. Allowed: %s' % (
        op.replace('_', '-'), ', '.join(sorted(o.replace('_', '-') for o in LMH_OPS))))


ORDER_WAIT_S = 2.5        # longest wait after an order online, seconds


def order_wait_frames(turn_length):
    """Frames to wait after an order online: two turns (an order runs a turn after the turn it was given
    in; TurnControl::turn_length, +0x3C, frames a turn). 10 frames a turn when it cannot be read."""
    if not isinstance(turn_length, int) or turn_length <= 0:
        turn_length = 10
    return 2 * min(turn_length, 30)
