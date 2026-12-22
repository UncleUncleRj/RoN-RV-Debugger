"""ModalOps: the window that holds the game's input, and pressing its buttons by the engine (`modal`).

`modal` lists the controls of Window::modal (a menu, a dialog, the end of a battle) with their click points. On
Play-by-Wire and Hybrid `modal --press` presses a button or check box by the engine, through a deferred call the
game's own message loop runs (hooks/deferred-calls.js); any other control is clicked, which Play-by-Wire refuses
during a match.
"""
import struct
import time

from rules import input_allowed


class PressNotButton(RuntimeError):
    """op_modal: the control has no engine press (hooks/deferred-calls.js refused it): click it, or refuse on Wire."""


class ModalOps:
    # -- the modal window in text (windows.py) ---------------------------------------------------------
    def op_modal(self, press=None, all=False):
        """The window that holds the game's input now (Window::modal: a menu, a dialog, a pop-up, the end of
        a battle) without a picture: its class and caption, and its controls with their text and click
        points. press: a number from the list, or a button's name or text. On Play-by-Wire and Hybrid a button or
        check box is pressed by the engine, without the mouse (_press); any other control is clicked, which
        Play-by-Wire refuses during a match. A button windows.NO_ENGINE_PRESS lists is refused, with its click
        point for trying it with the mouse. On Play-by-LMH it is clicked."""
        import windows
        from paths import root_value
        g = self._game()
        ctx = g.ctx()
        p = struct.unpack('<I', ctx.read(root_value(ctx, 'Window::modal').addr, 4))[0]
        if not p:
            # RON Revived's ally request panel is a button it draws, not a window: its open requests instead
            return {'modal': None, 'lines': ['no modal window: the game takes input normally'] + self.ally_lines(
                self._frame_now())}
        cls = windows._class(ctx, p)
        recs = windows.controls(g, p)
        shown = recs if all else [r for r in recs if windows.clickable(r['class']) or r.get('text') or r.get('caption')]
        if press is not None:
            r = windows.find(shown, press)
            name = windows.label(r) or r['name']
            if r.get('disabled'):
                raise RuntimeError('%r is disabled (dimmed)' % name)
            play = getattr(self, 'play_mode', 'hybrid')
            wire_match = play == 'wire' and getattr(self._tl, 'playing', False)    # a match, or the CtW map
            if play != 'lmh':
                why = None
                refused = windows.engine_press_refused(cls, r)
                if refused:
                    at = (' (click %d,%d)' % r['center']) if r.get('center') else ''
                    wire = ', and only the person switches to Hybrid' if play == 'wire' else ''
                    raise RuntimeError('%r in %s has no engine press: %s; to try it anyway, press it with the mouse '
                                       'in Hybrid%s%s' % (name, cls, refused, at, wire))
                if windows.engine_pressable(r['class']):
                    try:
                        return self._press(g, ctx, p, r)
                    except PressNotButton as e:
                        why = str(e)
                if wire_match:
                    raise RuntimeError(
                        'refused by Play-by-Wire (engine routes only, no mouse or keys) %s: %r is a %s, and %s; '
                        'Hybrid lets the mouse click it, and only the person switches'
                        % ('on the Conquer the World map' if getattr(self._tl, 'on_map', False) else 'during a match',
                           name, r['class'], why or 'only buttons and check boxes have an engine press'))
            if not r.get('center'):
                raise RuntimeError('%r has no place on screen' % (windows.label(r) or r['name']))
            out = self.op_click(*r['center'])
            # the next window takes a moment to open: wait up to 3 s for Window::modal to change
            end = time.time() + 3
            after = p
            while time.time() < end:
                after = struct.unpack('<I', ctx.read(root_value(ctx, 'Window::modal').addr, 4))[0]
                if after and after != p:
                    break
                time.sleep(0.1)
            now = windows._class(ctx, after) if after else 'none (the game takes input)'
            return dict(out, lines=['pressed %r at %d,%d; modal window now: %s' % (
                windows.label(r) or r['name'], r['center'][0], r['center'][1], now)] + out['lines'][1:])
        head = '%s%s' % (cls, (' "%s"' % windows._text(ctx, p + windows.W_CAPTION)) if windows._text(
            ctx, p + windows.W_CAPTION) else '')
        lines = ['modal window: %s, %d control(s)%s' % (head, len(shown), '' if all else
                                                         ' with text or a button ("modal --all" lists every one)')]
        for i, r in enumerate(shown):
            lines.append('  %2d %s%s%s%s at %s%s' % (
                i, r['class'], ' %s' % r['name'] if r['name'] else '',
                ' "%s"' % windows.label(r) if windows.label(r) and windows.label(r) != r['name'] else '',
                ' (disabled)' if r['disabled'] else '',
                '%d,%d' % r['center'] if r['center'] else 'no screen place', ''))
        lines.append('press one: "modal --press N|NAME|TEXT"')
        return {'modal': cls, 'controls': [{k: v for k, v in r.items() if k != 'addr'} for r in shown],
                'lines': lines}

    def _press(self, g, ctx, root, r):
        """Presses a button of the modal window by the engine, without the mouse: the button's on_left_click, run
        from a timer the game's own message loop calls (hooks/deferred-calls.js), so a window the press opens can
        be answered by the next press. Waits up to 3 s for the press to run and the modal window to change; a press
        whose window is still open is reported as waiting inside it. Raises PressNotButton when the control has no
        engine press (its class's on_left_click reads the point)."""
        import windows
        from paths import root_value
        name = windows.label(r) or r['name']
        st = g.rpc.status()
        ok, why = input_allowed(st.get('mp'), getattr(self, 'online', False))
        if not ok:
            raise RuntimeError(why)
        t0 = time.time()
        try:
            d = g.job('defer', {'kind': 'press', 'btn': r['addr'], 'root': root}, 5000)
        except Exception as e:
            if str(e).startswith('not a button'):
                raise PressNotButton(str(e)) from None
            raise RuntimeError('pressing %r: %s' % (name, e)) from None

        def modal_now():
            return struct.unpack('<I', ctx.read(root_value(ctx, 'Window::modal').addr, 4))[0]

        end, done_at, s, after = time.time() + 3, None, {'state': 'queued'}, root
        while time.time() < end:
            s = g.job('defer_state', {'id': d['id']}, 5000)
            after = modal_now()
            if s['state'] == 'error':
                raise RuntimeError('pressing %r: %s' % (name, s['error']))
            if s['state'] == 'running' and after and after != root:
                break                       # a window the press opened: the press waits inside it (while it runs
                #                             with no modal window, one window closed and the next is not up yet)
            if s['state'] == 'done' and after != root:
                break                       # this window closed, or another took its place
            if s['state'] == 'done':
                done_at = done_at or time.time()
                if time.time() - done_at > 1.0:
                    break                   # pressed; the window stayed (a check box, a page button)
            time.sleep(0.05)
        if s['state'] == 'queued':
            g.job('defer_state', {'id': d['id'], 'cancel': True}, 5000)
            raise RuntimeError('pressing %r: the press did not run in 3 s (the game did not run its timer: is it '
                               'loading or stuck?); nothing was pressed' % name)
        g.info['played'] = True
        now = windows._class(ctx, after) if after else 'none (the game takes input)'
        waits = s['state'] == 'running'
        lines = ['pressed %r by the engine (no mouse); modal window now: %s%s' % (
            name, now, ' - the press waits inside it until it closes: answer it with modal --press' if waits else '')]
        result = {'pressed': name, 'engine': True, 'modal': now, 'waiting': waits, 'frame': s.get('frame')}
        self._record('modal', {'press': name}, dict(result, lines=lines), t0, s.get('frame'))
        return dict(result, lines=lines)
