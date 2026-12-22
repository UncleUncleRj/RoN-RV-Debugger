"""The game's windows in text: the modal window (a menu, a dialog, a pop-up, the end of a battle) and the
controls in it, each with its class, name, text and a click point, so an agent can answer a window without a
picture.

Window (rise.pdb; Atlas interface.html#windows): +0x08 flags (bit 0 visible, 0x8 disabled), +0x0C id,
+0x10 id_string (the name in the interface XML), +0x74 parent, +0x80 children_order (PtrArray: count +4,
pointers at +0x10), +0xB8 caption (String), +0x126 rect_client (short left, right, top, bottom, in the
parent's client coordinates), +0x13E rect_screen_clip (the part on screen, screen pixels). Button +0x2C4
string, its text. The modal window is the global Window::modal.
"""
import struct

from dwords import u32 as _u32

W_FLAGS, W_ID, W_NAME, W_PARENT, W_CHILDREN, W_CAPTION = 0x08, 0x0C, 0x10, 0x74, 0x80, 0xB8
W_RECT, W_SCREEN = 0x126, 0x13E
B_TEXT = 0x2C4
VISIBLE, DISABLED = 0x1, 0x8
MAX_DEPTH, MAX_CONTROLS = 6, 120


def _text(ctx, addr):
    """The game String at addr as text, stripped; '' when it cannot be read."""
    from paths import string_text
    try:
        return (string_text(ctx, addr, 120) or '').strip()
    except Exception:
        return ''


def _class(ctx, p):
    """The class name of the object at p from its vtable, else the global it is; '?' when neither."""
    from paths import dyn_class, in_exe, va_of
    name = dyn_class(ctx, p)
    if not name and in_exe(ctx, p):
        name = ctx.sym.name_at(va_of(ctx, p))
    return name or '?'


def clickable(cls):
    """A class an agent can press: a button, check box, spot, combo box or list box."""
    c = cls.lower()
    return 'button' in c or 'checkbox' in c or c.endswith('spot') or 'combo' in c or 'listbox' in c


def controls(g, root, max_depth=MAX_DEPTH):
    """Every visible window under root (depth first, front first), with what an agent needs to press it."""
    ctx = g.ctx()
    out = []

    def walk(p, depth, ox, oy):
        if len(out) >= MAX_CONTROLS or depth > max_depth:
            return
        try:
            head = g.read(p, 0x150)
        except Exception:
            return
        flags = _u32(head, W_FLAGS)
        if not flags & VISIBLE:
            return
        cls = _class(ctx, p)
        # a window's place in its parent's client coordinates: rect_nonclient when it is set (a top-level
        # window such as a pop-up keeps its screen place there and rect_client from 0), else rect_client
        # (a control, rect_nonclient empty); added up from the screen down
        l, r, t, b = struct.unpack_from('<4h', head, W_RECT)
        nl, nr, nt, nb = struct.unpack_from('<4h', head, W_RECT + 8)
        if nr > nl and nb > nt:
            sl, st, sr, sb = ox + nl, oy + nt, ox + nl + (r - l), oy + nt + (b - t)
        else:
            sl, st, sr, sb = ox + l, oy + t, ox + r, oy + b
        rec = {'addr': p, 'class': cls, 'depth': depth, 'id': struct.unpack_from('<i', head, W_ID)[0],
               'name': _text(ctx, p + W_NAME), 'caption': _text(ctx, p + W_CAPTION),
               'disabled': bool(flags & DISABLED), 'screen': (sl, st, sr, sb),
               'center': ((sl + sr) // 2, (st + sb) // 2) if sr > sl and sb > st else None}
        if 'button' in cls.lower():
            rec['text'] = _text(ctx, p + B_TEXT)
        if depth:
            out.append(rec)
        n = struct.unpack_from('<i', head, W_CHILDREN + 4)[0]
        data = _u32(head, W_CHILDREN + 0x10)
        if data and 0 < n <= 400:
            for c in struct.unpack('<%dI' % n, g.read(data, 4 * n)):
                if c:
                    walk(c, depth + 1, sl, st)
    walk(root, 0, 0, 0)
    return out


def engine_pressable(cls):
    """A control the engine press may take (hooks/deferred-calls.js): a button or check box. The agent checks the
    class's on_left_click itself and refuses any other, so this only spares a list box or spot the round trip."""
    c = cls.lower()
    return 'button' in c or 'checkbox' in c


# LoadWin::on_button_clicked 0x0083EB40 runs "save" as Enter (on_key_click 0x0083E220): the engine press, a mouse
# click on the button and Enter in the window all save. A Save in a match started from the autostart file writes the
# save and then closes the game, so the agent saves only when the person asked for it (save=true).
SAVE_REFUSED = ('not done: this would press Save in the game\'s save window, and a Save in a match the engine '
                'started ends the match after the save is written. Pass save=true only when the person asked for a '
                'save in a message')


def is_save_button(cls, rec):
    """The Save button of the game's save window: LoadWin's control with the XML name "save"."""
    return (cls or '').lower() == 'loadwin' and (rec.get('name') or '').lower() == 'save'


def save_button(cls, recs):
    """The save window's Save button among its controls when it is shown and enabled, or None."""
    for r in recs:
        if is_save_button(cls, r) and not r.get('disabled'):
            sl, st, sr, sb = r['screen']
            if sr > sl and sb > st:
                return r
    return None


def rect_of(recs, cls):
    """(x, y, w, h) on screen of the first visible window of a class among controls(), or None."""
    for r in recs:
        if r['class'] == cls:
            sl, st, sr, sb = r['screen']
            if sr > sl and sb > st:
                return sl, st, sr - sl, sb - st
    return None


def label(rec):
    """A control's words: its text, else its caption, else its name."""
    return rec.get('text') or rec.get('caption') or rec.get('name') or ''


def find(recs, want):
    """The control a word names: its number in the list, or a name / text match (exact, then contained)."""
    text = str(want).strip()
    press = [r for r in recs if clickable(r['class']) and r['center']]
    if text.isdigit():
        i = int(text)
        if 0 <= i < len(recs):
            return recs[i]
        raise ValueError('no control %d (the list has %d)' % (i, len(recs)))
    low = text.lower()
    for key in ('name', 'text', 'caption'):
        hit = [r for r in press if (r.get(key) or '').lower() == low]
        if hit:
            return hit[0]
    hit = [r for r in press if low in label(r).lower() or low in (r.get('name') or '').lower()]
    if len(hit) == 1:
        return hit[0]
    if not hit:
        raise ValueError('no button matches %r: %s' % (text, ', '.join(repr(label(r) or r['name'])
                                                                       for r in press[:20])))
    raise ValueError('%r matches %d buttons: %s' % (text, len(hit), ', '.join(repr(label(r)) for r in hit[:10])))
