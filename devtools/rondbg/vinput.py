"""Virtual input: key names, message parameters, and the step lists the agent plays on the main thread.

The agent keeps the virtual cursor and key state (what GetCursorPos / GetKeyState / GetAsyncKeyState /
GetKeyboardState answer in a headless run) and posts the window messages; this module only describes
what to do. Coordinates are the game's client pixels, as in a screenshot.
"""
import ctypes

GAP = 2                 # pump passes between the parts of an action (the game reads posted input next pass)
HOLD_MS = 300           # modifiers held after a click or drag, until the game has acted on it

WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x200, 0x201, 0x202, 0x203
WM_RBUTTONDOWN, WM_RBUTTONUP, WM_RBUTTONDBLCLK = 0x204, 0x205, 0x206
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x207, 0x208
VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12

NAMES = {
    'backspace': 0x08, 'tab': 0x09, 'enter': 0x0D, 'return': 0x0D, 'shift': 0x10, 'ctrl': 0x11, 'control': 0x11,
    'alt': 0x12, 'pause': 0x13, 'capslock': 0x14, 'esc': 0x1B, 'escape': 0x1B, 'space': 0x20, 'pageup': 0x21,
    'pgup': 0x21, 'pagedown': 0x22, 'pgdn': 0x22, 'end': 0x23, 'home': 0x24, 'left': 0x25, 'up': 0x26,
    'right': 0x27, 'down': 0x28, 'insert': 0x2D, 'ins': 0x2D, 'delete': 0x2E, 'del': 0x2E,
    'num0': 0x60, 'num1': 0x61, 'num2': 0x62, 'num3': 0x63, 'num4': 0x64, 'num5': 0x65, 'num6': 0x66,
    'num7': 0x67, 'num8': 0x68, 'num9': 0x69, 'multiply': 0x6A, 'add': 0x6B, 'subtract': 0x6D, 'decimal': 0x6E,
    'divide': 0x6F, 'oem_plus': 0xBB, 'oem_comma': 0xBC, 'oem_minus': 0xBD, 'oem_period': 0xBE, 'grave': 0xC0,
    '`': 0xC0, '~': 0xC0, '-': 0xBD, '=': 0xBB, ',': 0xBC, '.': 0xBE, '/': 0xBF, ';': 0xBA, "'": 0xDE,
    '[': 0xDB, ']': 0xDD, '\\': 0xDC,
}
for _i in range(1, 25):
    NAMES['f%d' % _i] = 0x6F + _i
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x6F}

_user32 = ctypes.WinDLL('user32')
_user32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
_user32.MapVirtualKeyW.restype = ctypes.c_uint


def vk(name):
    """'a' -> 0x41, 'F5' -> 0x74, 'esc' -> 0x1B, '7' -> 0x37, '0x41' -> 0x41."""
    if isinstance(name, int):
        return name
    s = str(name).strip()
    low = s.lower()
    if low.startswith('0x'):
        return int(low, 16)
    if low in NAMES:
        return NAMES[low]
    if len(s) == 1 and (s.isalpha() or s.isdigit()):
        return ord(s.upper())
    raise ValueError('unknown key %r (use a letter, digit, F1-F24, enter, esc, space, tab, arrows, '
                     'home/end/pgup/pgdn, ins/del, num0-num9, or a hex virtual-key code like 0x41)' % name)


def mouse_lparam(x, y):
    """A mouse message's lParam: y in the high word, x in the low word."""
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def key_lparam(code, up=False, alt=False):
    """A key message's lParam: repeat 1, the scan code, the extended, Alt and release bits."""
    scan = _user32.MapVirtualKeyW(code, 0) & 0xFF
    lparam = 1 | (scan << 16)
    if code in EXTENDED:
        lparam |= 1 << 24
    if alt:
        lparam |= 1 << 29
    if up:
        lparam |= (1 << 30) | (1 << 31)
    return lparam


def _key(code, down, alt):
    """One key step; with Alt (or Alt itself) the agent posts it as a system key message."""
    return {'op': 'key', 'vk': code, 'down': down, 'lparam': key_lparam(code, up=not down, alt=alt),
            'sys': bool(alt or code == VK_MENU)}


def _gap(n=GAP):
    """A pause of n pump passes between steps."""
    return {'op': 'gap', 'passes': n}


def _mods(ctrl, shift, alt, down):
    """Key steps for the held modifiers: pressed in order Ctrl, Shift, Alt; released the other way round."""
    out = []
    for flag, code in ((ctrl, VK_CONTROL), (shift, VK_SHIFT), (alt, VK_MENU)):
        if flag:
            out.append(_key(code, down, alt and code != VK_MENU))
    return out if down else list(reversed(out))


def _clamp(v):
    """A coordinate as an int; raises when it does not fit the message's 16 bits."""
    v = int(v)
    if not -32768 <= v <= 32767:
        raise ValueError('coordinate %d is out of range' % v)
    return v


def _held(out, a):
    """Wrap mouse steps in held modifier keys (Shift+click places several buildings): the key state answers
    them held and the mouse messages carry MK_SHIFT / MK_CONTROL (the agent's mk())."""
    ctrl, shift = bool(a.get('ctrl')), bool(a.get('shift'))
    if not (ctrl or shift):
        return out
    # held a while after the button: the game acts on a click later (Options::picked_spot reads
    # GetKeyState(VK_SHIFT) then, to keep placing), and a release 4 passes after the click comes first
    return (_mods(ctrl, shift, False, True) + [_gap(1)] + out + [{'op': 'gap', 'passes': GAP, 'ms': HOLD_MS}] +
            _mods(ctrl, shift, False, False) + [_gap(1)])


# Characters `type` sends as keys, not as characters: the edit boxes act on the key itself
TYPE_KEYS = {'\r': 0x0D, '\n': 0x0D, '\b': 0x08, '\t': 0x09}


def steps(kind, **a):
    """The agent's steps for one action."""
    if kind == 'move':
        return [{'op': 'cursor', 'x': _clamp(a['x']), 'y': _clamp(a['y'])}, _gap(1)]
    if kind == 'click':
        x, y = _clamp(a['x']), _clamp(a['y'])
        right = a.get('button', 'left') == 'right'
        down, up, dbl = (WM_RBUTTONDOWN, WM_RBUTTONUP, WM_RBUTTONDBLCLK) if right else \
            (WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK)
        out = [{'op': 'cursor', 'x': x, 'y': y}, _gap(),
               {'op': 'mouse', 'msg': down, 'x': x, 'y': y}, _gap(),
               {'op': 'mouse', 'msg': up, 'x': x, 'y': y}, _gap()]
        if a.get('double'):
            out += [{'op': 'mouse', 'msg': dbl, 'x': x, 'y': y}, _gap(),
                    {'op': 'mouse', 'msg': up, 'x': x, 'y': y}, _gap()]
        return _held(out, a)
    if kind == 'drag':
        x1, y1, x2, y2 = (_clamp(a[k]) for k in ('x1', 'y1', 'x2', 'y2'))
        n = max(2, min(200, int(a.get('n') or 12)))
        right = a.get('button', 'left') == 'right'
        down, up = (WM_RBUTTONDOWN, WM_RBUTTONUP) if right else (WM_LBUTTONDOWN, WM_LBUTTONUP)
        out = [{'op': 'cursor', 'x': x1, 'y': y1}, _gap(), {'op': 'mouse', 'msg': down, 'x': x1, 'y': y1}, _gap()]
        for i in range(1, n + 1):
            x = round(x1 + (x2 - x1) * i / n)
            y = round(y1 + (y2 - y1) * i / n)
            out += [{'op': 'cursor', 'x': x, 'y': y}, _gap(1)]
        out += [_gap(), {'op': 'mouse', 'msg': up, 'x': x2, 'y': y2}, _gap()]
        return _held(out, a)
    if kind == 'wheel':
        x, y = _clamp(a['x']), _clamp(a['y'])
        d = int(a['delta'])
        if not -32768 <= d * 120 <= 32767:
            raise ValueError('wheel delta must be a few notches (+-1..270)')
        return [{'op': 'cursor', 'x': x, 'y': y}, _gap(), {'op': 'wheel', 'x': x, 'y': y, 'delta': d * 120}, _gap()]
    if kind == 'key':
        code = vk(a['key'])
        ctrl, shift, alt = bool(a.get('ctrl')), bool(a.get('shift')), bool(a.get('alt'))
        hold = max(0, int(a.get('hold_ms') or 0))
        out = _mods(ctrl, shift, alt, True)
        if out:
            out.append(_gap(1))
        out += [_key(code, True, alt), {'op': 'gap', 'passes': GAP, 'ms': hold}, _key(code, False, alt), _gap(1)]
        out += _mods(ctrl, shift, alt, False)
        return out + [_gap(1)]
    if kind == 'type':
        text = str(a['text'])
        if len(text) > 500:
            raise ValueError('type takes at most 500 characters at a time')
        # Characters only (WM_CHAR). The game's message pump, in d3dgl.dll, runs TranslateMessage: a posted
        # key-down becomes a second character in the chat box (every letter doubled), loses Shift (the
        # translation reads the real keyboard, not the virtual one) and works as a hotkey besides (P pauses).
        # Enter, Backspace and Tab go as keys: the edit boxes act on the key.
        out = []
        for ch in text:
            code = TYPE_KEYS.get(ch)
            if code:
                out += [_key(code, True, False), _gap(1), _key(code, False, False)]
            else:
                out.append({'op': 'char', 'code': ord(ch)})
            out.append(_gap(1))
        return out
    raise ValueError('unknown input kind %r' % kind)
