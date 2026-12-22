"""InputOps: virtual mouse and keyboard input, the waits after it, pause/resume/step and the input self-test.

Every input goes to the game as steps of the 'input' job (vinput.py describes them). After it the reply says what
changed in the interface (InterfaceOps.ui_changes) and whether a modal window took it; online it waits two turns,
because an order runs a turn after the turn it was given in. `key --command` presses a game command by its key in
the live key map, and refuses a key that means something else in the current interface mode.
"""
import struct
import time

import vinput
from interfaceops import MODES
from rules import ORDER_WAIT_S, input_allowed, order_wait_frames

SETTLE_PASSES = 4       # message-pump passes to let an input's effect land before reading the interface


class InputOps:
    # -- virtual input ----------------------------------------------------------------------------
    def _input(self, op, args, steps):
        """Send the input steps (the 'input' job) and answer what they changed. Refused where rules.input_allowed
        refuses input and in a visible run, where the real mouse and keyboard are the input."""
        g = self._game()
        st = g.rpc.status()
        online = getattr(self, 'online', False)
        ok, why = input_allowed(st.get('mp'), online)
        if not ok:
            raise RuntimeError(why)
        if st.get('mode') == 'visible':
            raise RuntimeError('virtual input needs a headless run (this one has a visible window, where '
                               'your own mouse and keyboard are the input)')
        t0 = time.time()
        ui0 = self._ui(g)
        res = g.job('input', {'steps': steps}, 15000)
        g.info['played'] = True        # run.json: this run received input (not "altered": that is console/memory)
        self._settle(g)
        wait = None
        if online and st.get('playing') and not res.get('modalBefore') and not res.get('paused') \
                and op in ('click', 'drag', 'key', 'type'):
            # online an order runs a turn after the turn it was given in: report what it did, not the moment before
            wait = self._order_wait(g, res.get('frame') or st.get('frame') or 0)
        ui1 = self._ui(g)
        if ui1.get('placing'):
            ui1['placing_name'] = self.type_name(g, ui1['placing']) or 'type %d' % ui1['placing']
        before, after = res.get('modalBefore'), res.get('modal')
        note = ''
        if not st.get('playing'):
            pass        # at the menus every screen is a modal window: no warning
        elif before:
            note = ' - a modal window was already open: it may have taken the input instead'
        elif after:
            note = ' - a modal window is open now'
        lines = ['%s done at frame %s%s%s' % (op, res.get('frame'), note,
                                             ' - the game is paused' if res.get('paused') else '')]
        changes, nothing = self.ui_changes(op, args, ui0, ui1)
        if after and not before:
            nothing = None
        lines += ['  ' + c for c in changes] + (['  ' + nothing] if nothing else [])
        if wait:
            lines.append('  order wait: the match did not move in %.1f s (waiting on another player?)' % (
                wait['ms'] / 1000.0) if wait['stalled'] else
                '  order wait: ran %d of %d frames (two turns) in %d ms' % (wait['ran'], wait['frames'], wait['ms']))
        result = {'frame': res.get('frame'), 'modal': after, 'modal_before': before, 'paused': res.get('paused'),
                  'changes': changes, 'no_change': bool(nothing), 'ui': {k: ui1.get(k) for k in ('mode', 'selected')}}
        if wait:
            result['order_wait'] = wait
        self._record(op, args, result, t0, res.get('frame'))
        return dict(result, lines=lines)

    def _turn_length(self, g):
        """Frames in the current turn (TurnControl::turn_length, +0x3C), or None when it cannot be read."""
        try:
            from paths import read_number
            return int(read_number(g.ctx(), 'turn_control.turn_length'))
        except Exception:
            return None

    def _order_wait(self, g, f0):
        """Wait until the match has run two turns past frame f0, at most ORDER_WAIT_S: an order given online is
        sent at the end of its turn and runs on every machine a turn later (Atlas sync.html#commands)."""
        frames = order_wait_frames(self._turn_length(g))
        t0 = time.time()
        end = t0 + ORDER_WAIT_S
        f = f0
        while True:
            try:
                f = g.rpc.status().get('frame', f)
            except Exception:
                break
            if f >= f0 + frames or time.time() >= end:
                break
            time.sleep(0.02)
        ran = max(0, f - f0)
        return {'frames': frames, 'ran': ran, 'ms': int((time.time() - t0) * 1000), 'stalled': ran == 0}

    @staticmethod
    def _settle(g, passes=SETTLE_PASSES, limit_s=0.5):
        """Let the game's message pump run a few more passes: a click's selection is applied after the
        input job returns, so a read at once misses a deselect."""
        try:
            p0 = g.rpc.status()['pumpCalls']
            end = time.time() + limit_s
            while time.time() < end and g.rpc.status()['pumpCalls'] < p0 + passes:
                time.sleep(0.01)
        except Exception:
            pass

    def op_move(self, x, y):
        return self._input('move', {'x': x, 'y': y}, vinput.steps('move', x=x, y=y))

    def _modal_now(self, g):
        """(pointer, class) of the window that holds the game's input (Window::modal), or (0, None)."""
        import windows
        from paths import root_value
        ctx = g.ctx()
        p = struct.unpack('<I', ctx.read(root_value(ctx, 'Window::modal').addr, 4))[0]
        return p, (windows._class(ctx, p) if p else None)

    def _control_at(self, g, x, y):
        """The control of the modal window under the point: the deepest that contains it, front first."""
        import windows
        p, _cls = self._modal_now(g)
        if not p:
            return None
        best = None
        for r in windows.controls(g, p):
            l, t, rr, b = r['screen']
            if l <= x < rr and t <= y < b and (best is None or r['depth'] > best['depth']):
                best = r
        return best

    def _save_allowed(self, save):
        """A Save in the game's save window goes ahead: save=true (the person asked for it), or the person's own
        input (the viewer, the host), which is not the agent's."""
        return bool(save) or self.source in ('viewer', 'host')

    def _save_guard(self, save, at=None):
        """Refuse input that would press Save in the game's save window (windows.SAVE_REFUSED) unless
        _save_allowed. at: the (x, y) a left click or drag ends on; None for Enter, which saves wherever the mouse
        is. A window that cannot be read is let through: the guard never blocks input it cannot judge."""
        import windows
        if self._save_allowed(save):
            return
        try:
            g = self._game()
            if not g.rpc.status().get('modal'):
                return
            p, cls = self._modal_now(g)
            btn = windows.save_button(cls, windows.controls(g, p)) if p else None
        except Exception:
            return
        if btn is None:
            return
        if at is not None:
            sl, st, sr, sb = btn['screen']
            if not (sl <= at[0] < sr and st <= at[1] < sb):
                return
        self._tl.quiet = True
        raise RuntimeError(windows.SAVE_REFUSED)

    def op_click(self, x, y, button='left', double=False, shift=False, ctrl=False, save=False):
        if button == 'left':
            self._save_guard(save, at=(x, y))
        # on a window, say which control the click lands on: the Ready box of a game setup stays disabled until
        # Apply Changes, and without this every click on it reports only "no change"
        hit = None
        try:
            g = self._game()
            if g.rpc.status().get('modal'):
                hit = self._control_at(g, x, y)
        except Exception:
            hit = None
        out = self._input('click', {'x': x, 'y': y, 'button': button, 'double': double, 'shift': shift,
                                    'ctrl': ctrl},
                          vinput.steps('click', x=x, y=y, button=button, double=double, shift=shift, ctrl=ctrl))
        if hit:
            import windows
            lab = windows.label(hit)
            extra = ['  on %s%s%s' % (hit['class'], ' %s' % hit['name'] if hit.get('name') else '',
                                      ' "%s"' % lab if lab and lab != hit.get('name') else '')]
            if hit.get('disabled'):
                extra.append('  that control is DISABLED (dimmed): the click did nothing; something else comes '
                             'first ("modal" lists what is enabled; a game setup wants Apply Changes)')
            out['lines'][1:1] = extra
            out['control'] = {k: hit.get(k) for k in ('class', 'name', 'caption', 'text', 'disabled')}
        return out

    def op_drag(self, x1, y1, x2, y2, button='left', steps=12, shift=False, ctrl=False, save=False):
        if button == 'left':
            self._save_guard(save, at=(x2, y2))
        return self._input('drag', {'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2, 'button': button, 'shift': shift,
                                    'ctrl': ctrl},
                           vinput.steps('drag', x1=x1, y1=y1, x2=x2, y2=y2, button=button, n=steps, shift=shift,
                                        ctrl=ctrl))

    def op_wheel(self, x, y, delta):
        return self._input('wheel', {'x': x, 'y': y, 'delta': delta}, vinput.steps('wheel', x=x, y=y, delta=delta))

    def op_key(self, key=None, command=None, ctrl=False, shift=False, alt=False, hold_ms=0, force=False,
               save=False):
        if command:
            key, mods, row = self.hotkey_for(command)
            ctrl, shift, alt = ctrl or mods.get('ctrl'), shift or mods.get('shift'), alt or mods.get('alt')
            g = self._game()
            mode = self._ui(g).get('mode')
            if row['mode'] not in (0, mode) and mode is not None and not force:
                # KeyMap::lookup tries the current mode's rows, then normal play's: in normal play a build-menu
                # key means another command (the woodcutter's camp key opens the Wonders page)
                self._tl.quiet = True
                raise RuntimeError('not pressed: %s works only in the %s, and the interface is in %s, where '
                                   'that key means something else. %s' % (
                                       row['name'], MODES.get(row['mode'], 'mode %d' % row['mode']),
                                       MODES.get(mode, 'mode %d' % mode),
                                       'Select a Citizen and open the build menu first (OPTION_BUILD, key B).'
                                       if row['mode'] == 1 else 'force=true presses it anyway.'))
            if row['mode'] == 0 and mode and not force:
                taken = [r for r in self._keymap(g).values() if r['mode'] == mode and r['key'] == row['key']
                         and r['mouse'] == row['mouse']]
                if taken:
                    self._tl.quiet = True
                    raise RuntimeError('not pressed: in the %s that key is %s, not %s (Esc leaves the menu; '
                                       'force=true presses it anyway)' % (MODES.get(mode, 'mode %d' % mode),
                                                                          taken[0]['name'], row['name']))
        if not key:
            raise ValueError('key needs a key name (a, F5, enter, esc, 0x41...) or --command')
        if vinput.vk(key) == 0x0D:
            self._save_guard(save)          # Enter in the save window saves, force or not
        if not force and vinput.vk(key) != 0x1B:
            # during a match a window that holds the input takes the key: Enter on the end of a battle presses
            # its default button, Quit. Esc is for closing windows and goes through.
            g = self._game()
            st = g.rpc.status()
            if st.get('playing') and st.get('modal'):
                p, cls = self._modal_now(g)
                if p:
                    self._tl.quiet = True
                    raise RuntimeError('not pressed: the %s window holds the input, so the key would go to it '
                                       '(Enter presses its default button). "modal" lists its buttons and "modal '
                                       '--press" presses one; Esc closes most windows; force=true presses the key '
                                       'anyway' % cls)
        return self._input('key', {'key': key, 'command': command, 'ctrl': ctrl, 'shift': shift, 'alt': alt},
                           vinput.steps('key', key=key, ctrl=ctrl, shift=shift, alt=alt, hold_ms=hold_ms))

    def op_type(self, text, save=False):
        if '\n' in text or '\r' in text:
            self._save_guard(save)          # a newline presses Enter
        return self._input('type', {'text': text}, vinput.steps('type', text=text))

    # -- pausing between moves ----------------------------------------------------------------------
    def _paused(self, g):
        return bool(g.rpc.status().get('paused'))

    def op_pause(self):
        """Pause a solo match (the console's "pause"), so time stops while the agent reads and decides.
        The interface still takes clicks and keys while paused (selection, menus, camera); orders wait."""
        g = self._game()
        st = g.rpc.status()
        if not st.get('playing'):
            raise RuntimeError('not in a match')
        if st.get('paused'):
            return {'paused': True, 'frame': st['frame'], 'lines': ['already paused at frame %d' % st['frame']]}
        self.op_console('pause')
        end = time.time() + 5
        while time.time() < end and not self._paused(g):
            time.sleep(0.1)
        st = g.rpc.status()
        if not st.get('paused'):
            raise RuntimeError('sent "pause" but the match is still running (frame %d)' % st['frame'])
        return {'paused': True, 'frame': st['frame'], 'lines': ['paused at frame %d' % st['frame']]}

    def op_resume(self):
        """Let a paused match run again (the console's "go")."""
        g = self._game()
        st = g.rpc.status()
        if not st.get('paused'):
            return {'paused': False, 'frame': st['frame'], 'lines': ['not paused (frame %d)' % st['frame']]}
        self.op_console('go')
        end = time.time() + 5
        while time.time() < end and self._paused(g):
            time.sleep(0.1)
        st = g.rpc.status()
        if st.get('paused'):
            raise RuntimeError('sent "go" but the match is still paused (frame %d)' % st['frame'])
        return {'paused': False, 'frame': st['frame'], 'lines': ['running from frame %d' % st['frame']]}

    def op_step(self, frames=15, timeout=60):
        """Run a paused match for some game frames (15 = one second of game time), then pause it again:
        turn-by-turn play, so reading a picture costs no game time."""
        g = self._game()
        f0 = g.rpc.status()['frame']
        self.op_resume()
        target = f0 + max(1, int(frames))
        try:
            g.job('wait', {'frame': target}, int(timeout * 1000))
        finally:
            self.op_pause()
        f1 = g.rpc.status()['frame']
        return {'frame': f1, 'lines': ['ran frames %d -> %d (%.1f s of game time), paused again' % (
            f0, f1, (f1 - f0) / 15.0)]}

    def op_input_test(self):
        """From inside the game: the cursor and key queries answer only the virtual state."""
        g = self._game()
        r = g.rpc.selftestinput()
        ok = r['cursor'] == r['expected'] and r['keysDown'] == r['virtualDown']
        lines = ['GetCursorPos %s (virtual %s), GetKeyState(shift) %d, GetAsyncKeyState(lbutton) %d, '
                 'keys down %d (virtual %d): %s' % (r['cursor'], r['expected'], r['shift'], r['lbutton'],
                                                    r['keysDown'], r['virtualDown'],
                                                    'only the virtual state reaches the game' if ok else 'MISMATCH')]
        return {'ok': ok, 'result': r, 'lines': lines}
