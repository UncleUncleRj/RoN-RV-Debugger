"""RON Revived's ally request panel on screen (the mod's allyreq.c, "the panel"): found, read and pressed.

The mod shows each request to you in a panel of its own (the asking ally's medallion, the request, a countdown,
Accept and Decline): one native IFaceButton, a game Window of PANEL_W x PANEL_H pixels and a child of the game's
Console window (MiscAccess::console). allyreq_tick moves it to the middle of the Console, 190 pixels from its top,
and shows it (flags bit 0) for the oldest open request to you; it hides it once that request is answered on it or
runs out. It is not a modal window, so `modal` does not list it.

Accept and Decline are drawn on the panel, not windows of their own. A click on the panel reaches the mod
(IFaceMainBase::on_button_clicked, qol.c -> allyreq_panel_click), which reads where the pointer is on the panel
(Window::get_mouse_pos: the cursor, here rondbg's virtual one) and answers as the button under it says: Accept on
a resource request sends the tribute itself, on an attack or a defence the taunt. Only an answer there marks the
request answered (ui_done): a tribute sent by order leaves the panel up until the request runs out, and the mod's
log then says "ran out unanswered". So the engine answers on the panel, with a virtual click at the button's
centre. The mod takes no click in the first GUARD_S after the panel shows ("no click meant for the map").

Window (rise.pdb): +0x08 flags (bit 0 shown), +0x80 children_order (PtrArray: count +4, pointers +0x10),
+0x126 rect_client (short left, right, top, bottom, in the parent's client coordinates), +0x12E rect_nonclient,
+0x13E rect_screen_clip (the part on screen, in screen pixels).
"""
import struct
import time

from common import to_live

CONSOLE_REF = 0x00C06210        # MiscAccess::console (a pointer): the panel's parent (qol.c qol_create_buttons)
W_FLAGS, W_CHILDREN, W_RECT, W_NONCLIENT, W_SCREEN = 0x08, 0x80, 0x126, 0x12E, 0x13E
HEAD = 0x150                    # bytes read from a window's start: every field above
SHOWN = 0x1                     # flags bit 0
MAX_CHILDREN = 400              # a larger children count is taken as a bad read
# allyreq.c: PW, PH; BTN_W, BTN_H; BTN_T = PH - 18 - BTN_H; DECLINE_L = PW - 18 - BTN_W; ACCEPT_L = DECLINE_L - 12 -
# BTN_W. The mod's other panels (assist_panel.c 320 x 352, cards.c) have other sizes.
PANEL_W, PANEL_H = 460, 178
BTN_W, BTN_H = 132, 30
BTN_T = PANEL_H - 18 - BTN_H
DECLINE_L = PANEL_W - 18 - BTN_W
ACCEPT_L = DECLINE_L - 12 - BTN_W
GUARD_S = 0.4                   # allyreq_panel_click: GetTickCount() - g_shown_at < 400 is not an answer
CLOSE_WAIT_S = 2.0              # how long a press waits for the panel to hide
BUTTONS = ('accept', 'decline')


def _u32(b, o=0):
    """The unsigned dword at offset o of bytes b."""
    return struct.unpack_from('<I', b, o)[0]


def _rect(head, off):
    """(left, top, right, bottom) of a RectTemplate<short> stored left, right, top, bottom."""
    l, r, t, b = struct.unpack_from('<4h', head, off)
    return l, t, r, b


def _size(head):
    """(width, height) of a window from its rect_client."""
    l, t, r, b = _rect(head, W_RECT)
    return r - l, b - t


def _place(head, ox, oy):
    """A window's place on screen from its parent's: rect_nonclient when set (a top-level window keeps its place
    there and rect_client from 0), else rect_client (windows.controls does the same)."""
    l, t, r, b = _rect(head, W_RECT)
    nl, nt, nr, nb = _rect(head, W_NONCLIENT)
    if nr > nl and nb > nt:
        return ox + nl, oy + nt
    return ox + l, oy + t


def _console(g):
    """The Console window's address (MiscAccess::console), or None while the game has none."""
    p = _u32(g.read(to_live(CONSOLE_REF, g.base), 4))
    return p or None


def _class_of(g):
    """A function giving a window's class name from its vtable (windows._class), for find."""
    import windows
    ctx = g.ctx()
    return lambda p: windows._class(ctx, p)


def find(g, cls_of=None):
    """The panel's address, or None: the Console's child of the panel's size whose class is an IFaceButton. The mod
    keeps the panel in its own static memory, so the address holds for the game's life (cache it, check with read)."""
    console = _console(g)
    if not console:
        return None
    head = g.read(console, HEAD)
    count = struct.unpack_from('<i', head, W_CHILDREN + 4)[0]
    child_list = _u32(head, W_CHILDREN + 0x10)
    if not child_list or not 0 < count <= MAX_CHILDREN:
        return None
    cls_of = cls_of or _class_of(g)
    for child in struct.unpack('<%dI' % count, g.read(child_list, 4 * count)):
        if not child:
            continue
        try:
            child_head = g.read(child, HEAD)
        except Exception:
            continue
        if _size(child_head) == (PANEL_W, PANEL_H) and 'IFaceButton' in (cls_of(child) or ''):
            return child
    return None


def read(g, p):
    """The panel at p now: {'addr', 'shown', 'screen': (l, t, r, b), 'accept': (x, y), 'decline': (x, y)} with the
    buttons' centres in game client pixels (what click takes), or None when p is no longer the panel."""
    head = g.read(p, HEAD)
    if _size(head) != (PANEL_W, PANEL_H):
        return None
    shown = bool(_u32(head, W_FLAGS) & SHOWN)
    sl, st, sr, sb = _rect(head, W_SCREEN)
    if (sr - sl, sb - st) == (PANEL_W, PANEL_H):
        left, top = sl, st              # on screen whole: the screen clip is its place
    else:
        console = _console(g)
        ox = oy = 0
        if console:
            ox, oy = _place(g.read(console, HEAD), 0, 0)
        left, top = _place(head, ox, oy)
    return {'addr': p, 'shown': shown, 'screen': (left, top, left + PANEL_W, top + PANEL_H),
            'accept': (left + ACCEPT_L + BTN_W // 2, top + BTN_T + BTN_H // 2),
            'decline': (left + DECLINE_L + BTN_W // 2, top + BTN_T + BTN_H // 2)}


class Watch:
    """The panel of one game process: found once, then read (two small reads), with the moment it was first seen
    shown. tick() -> 'shown' / 'hidden' on a change, else None."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self.pid = None
        self.addr = None
        self.state = None           # the last read()
        self.shown_at = None        # clock() when it was first seen shown, None while hidden
        self.missing_until = 0      # no new search before this (a game without the panel is searched rarely)

    def reset(self, pid=None):
        """Forget the panel: a new game process (pid) is searched afresh."""
        self.pid, self.addr, self.state, self.shown_at, self.missing_until = pid, None, None, None, 0

    def now(self, g, cls_of=None):
        """The panel's read() now (found first when needed), or None: no panel (RON Revived off, an older version, a
        game still at the menus)."""
        pid = getattr(g, 'pid', None)
        if pid != self.pid:
            self.reset(pid)
        panel = None
        if self.addr:
            try:
                panel = read(g, self.addr)
            except Exception:
                panel = None
            if panel is None:
                self.addr = None
        if panel is None and self.clock() >= self.missing_until:
            try:
                self.addr = find(g, cls_of)
            except Exception:
                self.addr = None
            if self.addr:
                panel = read(g, self.addr)
            else:
                self.missing_until = self.clock() + 10
        if panel is not None:
            if panel['shown'] and self.shown_at is None:
                self.shown_at = self.clock()
            elif not panel['shown']:
                self.shown_at = None
        else:
            self.shown_at = None
        return panel

    def tick(self, g, cls_of=None):
        """Read the panel again: 'shown' or 'hidden' when that changed since the last tick, else None."""
        was = bool(self.state and self.state['shown'])
        self.state = self.now(g, cls_of)
        shown = bool(self.state and self.state['shown'])
        if shown != was:
            return 'shown' if shown else 'hidden'
        return None


def press(g, watch, button, confirm=None, sleep=time.sleep, cls_of=None):
    """Click Accept or Decline on the shown panel as a person would (a virtual click at its centre), then wait until
    confirm() says the mod took the answer (its log line), or, without confirm, until the panel hides ->
    {'button', 'point', 'closed'}. The mod shows the next open request at once, so a panel up again does not mean the
    press missed: confirm decides when given. Raises a plain reason when the panel is not there or not shown."""
    if button not in BUTTONS:
        raise ValueError('press accept or decline, not %r' % button)
    panel = watch.now(g, cls_of)
    if panel is None:
        raise RuntimeError("RON Revived's ally request panel was not found in the game")
    if not panel['shown']:
        raise RuntimeError("RON Revived's ally request panel is not on screen")
    since = watch.clock() - (watch.shown_at if watch.shown_at is not None else watch.clock())
    if since < GUARD_S:
        sleep(GUARD_S - since + 0.1)      # the mod takes no click this soon after it shows
    import vinput
    x, y = panel[button]
    g.job('input', {'steps': vinput.steps('click', x=x, y=y)}, 15000)
    end = watch.clock() + CLOSE_WAIT_S
    closed = False
    while True:
        if confirm is not None:
            if confirm():
                closed = True
                break
        else:
            cur = watch.now(g, cls_of)
            if cur is None or not cur['shown']:
                closed = True
                break
        if watch.clock() >= end:
            break
        sleep(0.05)
    return {'button': button, 'point': (x, y), 'closed': closed}
