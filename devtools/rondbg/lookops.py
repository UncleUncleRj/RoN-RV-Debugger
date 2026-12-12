"""LookOps: the agent's pictures of the game: `frame`, `look` with its zoom, `screenshot` and `clean_shots`.

A look waits for a picture the capture DLL encoded after it asked; when none comes in time it returns the last one,
marked OLD PICTURE. `look` is one throwaway file for the agent to see; `screenshot` keeps a lossless PNG in the run
folder (or, for the person, in their own folder); `clean_shots` deletes a run's saved ones.
"""
import base64
import json
import re
import struct
import time

FRESH_WAIT_S = 3.0      # how long look waits for a picture made after it asked
STALE_FRAMES = 15       # a picture more than this many game frames (1 s) behind the game is called old
# named parts for look --zoom: x, y (from the bottom when the last item is true), width (None: to the right
# edge), height; the bottom bar's layout is fixed pixels (Atlas hud.html#layout), checked at 1920x1080
ZOOMS = {'minimap': (316, 190, 340, 190, True), 'commands': (0, 190, 320, 190, True),
         'selection': (650, 170, None, 170, True), 'resources': (0, 0, 320, 90, False),
         'top': (0, 0, None, 90, False),
         'play': (0, 0, None, 885, False)}       # the map above the bottom panel (the playing field)


class LookOps:
    def _need_capture(self, r):
        """Raise when the capture DLL is not running in the game or has stopped with an error."""
        if not r.ready():
            raise RuntimeError('capture is not running in this game yet (it starts with the renderer; '
                               'is the capture DLL built? powershell -File engine/capture/build.ps1)')   # app mode
        err = r.error()
        if err:
            raise RuntimeError('capture stopped: ' + err)

    def op_frame(self, max_width=1280, quality=80, look=False):
        """The latest picture as base64 JPEG (for MCP image content). look: the agent is looking, so the
        viewer's feed says so (the viewer's own picture requests and screenshot replies pass False)."""
        t0 = time.time()
        g = self._game()
        r = self.frames()
        self._need_capture(r)
        before = self._draw_counts(g)
        # Only a picture encoded after this request counts: without a viewer stream the capture DLL encodes
        # nothing, and the slot still holds the picture of the last look, however old (it can come back at once,
        # far behind the game).
        seq0 = r.get('seq')
        # a You game's ring keeps its own rate; an agent game's look sets its own for the moment, as without a ring
        own = self.streams == 0 and not (getattr(self, '_you_want', None) and getattr(self, 'player', 'agent') == 'you')
        if own:
            r.want(True, self.stream_rate, quality)
        try:
            f = r.latest(FRESH_WAIT_S, after=seq0)
            fresh = f is not None
            if not fresh:
                f = r.latest(0.05)
        finally:
            if own:
                self._capture_want(r)
        if not f:
            raise RuntimeError('no frame within %g s (is the game drawing? "status" shows drawn/flips)' % FRESH_WAIT_S)
        after = self._draw_counts(g)
        now = after.get('frame')
        lag = (now - f.game_frame) if isinstance(now, int) else None
        warn = None
        if not fresh:
            drew = (after.get('flips') or 0) - (before.get('flips') or 0)
            warn = ('OLD PICTURE: no new picture in %g s, so this one is from frame %d while the game is at frame %s. '
                    % (FRESH_WAIT_S, f.game_frame, now) +
                    ('The game drew %d frames meanwhile, so the capture is not saving them (status shows the '
                     'capture error, if any).' % drew if drew > 0 else
                     'The game drew nothing meanwhile: its hidden window stopped drawing (status: drawn, flips, '
                     'activation cleared).'))
        elif lag is not None and lag > STALE_FRAMES:
            warn = ('OLD PICTURE: frame %d, the game is %d frames (%.1f s of game time) further on.'
                    % (f.game_frame, lag, lag / 15.0))
        if look:
            res = {'frame': f.game_frame}
            if warn:
                res.update(stale=True, warning=warn, game_frame_now=now)
            self._record('look', {}, res, t0, f.game_frame)
        lines = ['frame %d, %dx%d, %d KB JPEG%s' % (f.game_frame, f.width, f.height, len(f.data) // 1024,
                                                    ', the game is at frame %d' % now if lag else '')]
        if warn:
            lines.insert(0, warn)
        return {'jpeg_b64': base64.b64encode(f.data).decode('ascii'), 'width': f.width, 'height': f.height,
                'game_frame': f.game_frame, 'game_frame_now': now, 'stale': bool(warn), 'warning': warn,
                'lines': lines}

    def _draw_counts(self, g):
        """The game's frame and its drawn and flipped counts from status; {} when status cannot be read."""
        try:
            st = g.rpc.status()
            return {'frame': st.get('frame'), 'flips': st.get('flips'), 'drawn': st.get('drawn')}
        except Exception:
            return {}

    def _minimap_rect(self, g):
        """The minimap's (x, y, w, h) on screen from its window (IFaceMiniMap), or None (then the stock place).
        Stock it sits in the bottom panel's mid_window (IFaceMainBase +0x8F8); RON Revived's folded interface
        makes it a child of the game view (MiscAccess::console) at the top right."""
        import windows
        from paths import root_value
        try:
            ctx = g.ctx()
            for root in ('MiscAccess::console', 'MiscAccess::iface_main'):
                p = struct.unpack('<I', ctx.read(root_value(ctx, root).addr, 4))[0]
                if p:
                    r = windows.rect_of(windows.controls(g, p), 'IFaceMiniMap')
                    if r:
                        return r
        except Exception:
            return None
        return None

    def _zoom_rect(self, zoom, w, h):
        """(x, y, w, h) of a named part of the screen or of "x,y,w,h" (picture pixels)."""
        z = str(zoom).strip().lower()
        if z in ZOOMS:
            x, y_from_bottom_or_top, zw, zh, bottom = ZOOMS[z]
            if zw is None:
                zw = w - x
            return x, (h - y_from_bottom_or_top) if bottom else y_from_bottom_or_top, zw, zh
        try:
            x, y, zw, zh = (int(v) for v in re.split(r'[,\s]+', z))
        except ValueError:
            raise ValueError('zoom wants %s or "x,y,w,h" in picture pixels' % ', '.join(sorted(ZOOMS)))
        if zw <= 0 or zh <= 0:
            raise ValueError('zoom width and height must be positive')
        return x, y, zw, zh

    def _look_zoom(self, zoom=None, width=None, quality=None):
        """Part of the screen (zoom; default the whole picture) at any width (default the part's own size),
        as PNG, or JPEG at quality when given (or whenever width shrinks it: tokens follow pixels, not
        bytes, so the format only changes the file size). Small things such as the minimap, a tooltip or a
        button's number need their own pixels; a whole picture shown scaled down loses them."""
        from common import TMP
        g = self._game()
        r = self.frames()
        self._need_capture(r)
        t0 = time.time()
        st = self.capture_status() or {}
        size = getattr(g, 'size_wh', None) or (st.get('width') or 1920, st.get('height') or 1080)
        rect = None
        if zoom and str(zoom).strip().lower() == 'minimap':
            rect = self._minimap_rect(g)        # where the game has it: RON Revived moves it to the top right
        if rect is None:
            rect = self._zoom_rect(zoom, *size) if zoom else (0, 0, size[0], size[1])
        width = int(width) if width else 0
        if width and not 16 <= width <= 8192:
            raise ValueError('width must be 16..8192 pixels')
        q = int(quality) if quality else (80 if width and width < rect[2] else 0)
        if q and not 1 <= q <= 100:
            raise ValueError('quality must be 1..100')
        f = r.request_png(6.0, crop=rect, width=width, jpeg=q)
        path = TMP / ('look-zoom.jpg' if q else 'look-zoom.png')
        path.write_bytes(f.data)
        now = self._draw_counts(g).get('frame')
        self._record('look', {k: v for k, v in (('zoom', zoom and str(zoom)), ('width', width or None)) if v},
                     {'frame': f.game_frame}, t0, f.game_frame)
        scale = rect[2] / float(f.width) if f.width else 1.0
        lines = ['%s (frame %d, %dx%d of the part %d,%d,%dx%d; overwritten by the next one)' % (
            path, f.game_frame, f.width, f.height, rect[0], rect[1], rect[2], rect[3])]
        if abs(scale - 1.0) > 0.001 or rect[0] or rect[1]:
            lines.append('to click a point seen at (px, py): x = %d + px * %.3g, y = %d + py * %.3g' % (
                rect[0], scale, rect[1], rect[3] / float(f.height) if f.height else 1.0))
        full_w = size[0]
        if width and f.width != width and abs(f.width - rect[2]) <= 1:
            lines.append('the capture DLL is older than this engine and did not resize: rebuild it '
                         '(powershell -File engine/capture/build.ps1)')                     # app mode
        elif rect[2] < full_w and f.width == full_w:
            lines.append('the capture DLL is older than this engine and sent the whole picture: rebuild it '
                         '(powershell -File engine/capture/build.ps1)')                     # app mode
        if isinstance(now, int) and now - f.game_frame > STALE_FRAMES:
            lines.insert(0, 'OLD PICTURE: frame %d, the game is at frame %d' % (f.game_frame, now))
        return {'path': str(path), 'x': rect[0], 'y': rect[1], 'width': f.width, 'height': f.height,
                'scale': scale, 'jpeg': bool(q), 'game_frame': f.game_frame, 'lines': lines}

    def op_look(self, zoom=None, width=None, quality=None):
        """The current picture as one throwaway JPEG (<state>\\look.jpg, overwritten each time): for an
        agent to see the game. Nothing is saved in the run folder or shown as an action; `screenshot` is for
        pictures worth keeping. zoom: a part instead (minimap, commands, selection, resources, top, play,
        or "x,y,w,h"); width: that many pixels wide (fewer pixels, fewer tokens; the reply says how to turn
        its points back into game pixels); quality: JPEG quality."""
        from common import TMP
        if zoom or width or quality:
            return self._look_zoom(zoom, width, quality)
        r = self.op_frame(look=True)
        path = TMP / 'look.jpg'
        path.write_bytes(base64.b64decode(r['jpeg_b64']))
        lines = ['%s (frame %d, %dx%d; overwritten by the next look)' % (path, r['game_frame'], r['width'],
                                                                        r['height'])]
        if r.get('warning'):
            lines.insert(0, r['warning'])
        return {'path': str(path), 'width': r['width'], 'height': r['height'], 'game_frame': r['game_frame'],
                'stale': r['stale'], 'warning': r['warning'], 'lines': lines}

    def op_screenshot(self, name=None, user=False):
        """Save the next drawn frame as a lossless PNG in the run folder, with a JSON sidecar. user: a screenshot
        the person took (the window's button): it goes to their own folder (common.user_shots_dir), named by
        date, time, run and frame, with no sidecar (actions.jsonl records it)."""
        g = self._game()
        r = self.frames()
        self._need_capture(r)
        t0 = time.time()
        f = r.request_png(6.0)
        if user:
            from common import user_shots_dir
            folder = user_shots_dir()
            folder.mkdir(parents=True, exist_ok=True)
            run = g.run.name if g.run else 'run'
            path = folder / ('%s run %s frame %d.png' % (time.strftime('%Y-%m-%d %H-%M-%S'), run.rsplit('-', 1)[-1],
                                                          f.game_frame))
            path.write_bytes(f.data)
            self._record('screenshot', {'name': name, 'user': True}, {'path': str(path)}, t0, f.game_frame)
            return {'path': str(path), 'width': f.width, 'height': f.height, 'game_frame': f.game_frame,
                    'lines': ['saved %s (%dx%d, frame %d, %d KB)' % (path, f.width, f.height, f.game_frame,
                                                                      len(f.data) // 1024)]}
        shots = g.run / 'shots'
        shots.mkdir(parents=True, exist_ok=True)
        n = len(list(shots.glob('*.png'))) + 1
        safe = re.sub(r'[^A-Za-z0-9_.-]+', '-', name).strip('-')[:40] if name else ''
        path = shots / ('%03d-f%d%s.png' % (n, f.game_frame, '-' + safe if safe else ''))
        path.write_bytes(f.data)
        last = self.actions.last
        side = {'game_frame': f.game_frame, 'width': f.width, 'height': f.height,
                'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'last_action': last}
        path.with_suffix('.json').write_text(json.dumps(side, indent=1, default=str), encoding='utf-8')
        self._record('screenshot', {'name': name}, {'path': path.name}, t0, f.game_frame)
        return {'path': str(path), 'width': f.width, 'height': f.height, 'game_frame': f.game_frame,
                'lines': ['saved %s (%dx%d, frame %d, %d KB)' % (path, f.width, f.height, f.game_frame,
                                                                  len(f.data) // 1024)]}

    def op_clean_shots(self, run=None, keep=None):
        """Delete a run's saved screenshots (PNG + sidecar) except those whose name contains a word in keep.
        run: a run folder name; default the current or last run."""
        from common import runs_root
        if run:
            folder = runs_root() / run
        elif self.game and self.game.run:
            folder = self.game.run
        else:
            raise ValueError('no run yet: name one with --run')
        shots = folder / 'shots'
        keep = [k.lower() for k in (keep or [])]
        gone, kept = 0, []
        for png in sorted(shots.glob('*.png')) if shots.is_dir() else []:
            if any(k in png.name.lower() for k in keep):
                kept.append(png.name)
                continue
            for f in (png, png.with_suffix('.json')):
                try:
                    f.unlink()
                except OSError:
                    pass
            gone += 1
        if shots.is_dir() and not any(shots.iterdir()):
            shots.rmdir()
        return {'deleted': gone, 'kept': kept,
                'lines': ['%s: deleted %d screenshot(s)%s' % (folder.name, gone,
                                                              ', kept ' + ', '.join(kept) if kept else '')]}
