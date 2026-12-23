"""ViewerOps: the request's context and record, the frame and audio readers, the action log and `view`.

Requests arrive on several threads, so each one's context lives in the thread-local `_tl` (who sent it, the mode
Daemon.handle gave it, its flags), and the `source` property reads it. `_play_init` sets up that context, the action
log and the viewer's streams for every op mixin; Daemon.__init__ calls it once.

The frame and audio readers follow the current game and ask the capture DLL for what the open viewer streams and
the session's Recorder need. Everything an agent does goes into the run's actions.jsonl and the viewer's action
feed (actions.ActionLog, through `_record` and `after_op`).
"""
import threading
import time

import appmode  # app mode
from actions import ActionLog, Hub
from framebuf import AUDIO_STATES, AudioReader, FrameReader, audio_error_text, error_text
from rules import HAND_OPS

LOGGED = {'console', 'set', 'call', 'start', 'stop', 'attach', 'unpause', 'eval', 'watch', 'restart', 'pause',
          'resume', 'step', 'run_code'}                                                       # recorded by handle
SELF_LOGGED = {'move', 'click', 'drag', 'wheel', 'key', 'type', 'screenshot', 'order',
               'diplomacy', 'campaign'}                                                       # record their own


class ViewerOps:
    @property
    def source(self):
        return getattr(self._tl, 'source', 'cli')

    @source.setter
    def source(self, v):
        self._tl.source = v

    def _play_init(self):
        """The state the op mixins share: the request's thread-local, the action log, the frame and audio readers
        and the viewer's stream counts. Daemon.__init__ calls it once."""
        self._tl = threading.local()       # requests arrive on several threads: the source is per request
        self.hub = Hub()
        self.actions = ActionLog(self.hub)
        self._reader = None
        self._reader_pid = None
        self._reader_lock = threading.Lock()
        self.streams = 0                    # open MJPEG streams: capture stays wanted while > 0
        self.stream_rate = 15
        self.stream_quality = 80
        self._you_want = None               # (rate, quality) of a You game's frame ring while its Recorder runs
        self._audio = None
        self._audio_pid = None
        self._audio_lock = threading.Lock()
        self.audio_streams = 0              # open /audio.pcm streams: audio ring stays wanted while > 0
        self.viewer = None

    # -- frames & audio ---------------------------------------------------------------------------
    def frames(self, need=True):
        """The capture reader for the current game (made again when the game changes)."""
        g = self.game
        pid = g.pid if g and g.rpc and g.alive() else None
        with self._reader_lock:
            if pid != self._reader_pid:
                if self._reader:
                    self._reader.close()
                self._reader = FrameReader(pid) if pid else None
                self._reader_pid = pid
                if self._reader:
                    self._capture_want(self._reader)
            r = self._reader
        if need and r is None:
            raise RuntimeError('no game: run "start" or "attach" first')
        return r

    def audio(self, need=True):
        """The audio ring reader for the current game (made again when the game changes)."""
        g = self.game
        pid = g.pid if g and g.rpc and g.alive() else None
        with self._audio_lock:
            if pid != self._audio_pid:
                if self._audio:
                    self._audio.close()
                self._audio = AudioReader(pid) if pid else None
                self._audio_pid = pid
                if self._audio:
                    self._audio.want(self.audio_streams > 0)
            r = self._audio
        if need and r is None:
            raise RuntimeError('no game: run "start" or "attach" first')
        return r

    def capture_status(self):
        """The capture DLL's header as the status reply shows it; None with no game."""
        r = self.frames(need=False)
        if not r:
            return None
        h = r.header()
        return {'ready': h['magic'] != 0, 'wanted': h['wanted'], 'seq': h['seq'], 'width': h['width'],
                'game_frame': h['game_frame'] if h['seq'] else None,
                'height': h['height'], 'copied': h['copied'], 'encoded': h['encoded'], 'encode_ms': h['encode_ms'],
                'copy_us': h['copy_us'], 'error': error_text(h['error'], h['error_hr'])}

    def audio_status(self):
        """The audio hook's header as the status reply shows it; None with no game."""
        r = self.audio(need=False)
        if not r:
            return None
        h = r.header()
        if not h['magic']:
            return {'ready': False, 'state': 'off', 'wanted': 0, 'sample_rate': 0, 'channels': 2,
                    'callbacks': 0, 'active_cbs': 0, 'peak': 0.0, 'error': None}
        st = AUDIO_STATES.get(h['hook_state'], 'unknown')
        return {'ready': h['hook_state'] == 1, 'state': st, 'wanted': h['wanted'], 'mute_host': bool(h['mute_host']),
                'sample_rate': h['sample_rate'], 'channels': h['channels'] or 2,
                'callbacks': h['callbacks'], 'active_cbs': h['active_cbs'],
                'peak': round(min(1.0, h['peak_q15'] / 32767.0), 4),
                'ds_buffers': h['ds_buffers'], 'error': audio_error_text(h['hook_state'], h['error_hr'])}

    def _capture_want(self, r):
        """What the capture DLL is asked for: while a You game's Recorder runs, its ring's rate and quality (the
        person's frame rate comes first: a viewer stream never raises it); while an agent game's Recorder runs (every
        start has one, docs/debug-sessions.md), the higher of the ring's and an open viewer stream's; else frames
        while a viewer stream is open; else nothing."""
        you = getattr(self, '_you_want', None)
        if you and getattr(self, 'player', 'agent') != 'you' and self.streams > 0:
            r.want(True, max(you[0], self.stream_rate), max(you[1], self.stream_quality))
        elif you:
            r.want(True, you[0], you[1])
        else:
            r.want(self.streams > 0, self.stream_rate, self.stream_quality)

    def stream_open(self):
        self.streams += 1
        r = self.frames(need=False)
        if r:
            self._capture_want(r)

    def stream_close(self):
        self.streams = max(0, self.streams - 1)
        r = self.frames(need=False)
        if r and self.streams == 0:
            self._capture_want(r)

    def audio_open(self):
        self.audio_streams += 1
        r = self.audio(need=False)
        if r:
            r.want(True)

    def audio_close(self):
        self.audio_streams = max(0, self.audio_streams - 1)
        r = self.audio(need=False)
        if r and self.audio_streams == 0:
            r.want(False)

    # -- action log -------------------------------------------------------------------------------
    def _record(self, op, args, result, t0, frame=None):
        """One line in the action log for this request's source, with the time the op took since t0."""
        hand = getattr(self._tl, 'by_hand', None)       # Hybrid: the mouse or keys during a match (Daemon.handle)
        if hand is not None and op in HAND_OPS:
            args = dict(args or {}, by_hand=hand)
        owner = getattr(self._tl, 'plan_owner', None)   # the plan's runner: its order's number or the rule it is for
        if owner is not None:
            self._tl.plan_recorded = True
            args = dict(args or {}, plan=owner, plan_match=self._tl.plan_match)
        return self.actions.record(self.source, op, args, result, (time.time() - t0) * 1000, frame)

    def after_op(self, op, args, data, error, t0):
        """Called by Daemon.handle: log console/memory/lifecycle commands, and failed actions (not lookups
        that failed before any input, such as a hotkey name guessed wrong). Whatever the plan's runner sends that
        recorded no row of its own gets one here, so the person sees all of it."""
        if getattr(self._tl, 'quiet', False):
            return
        unrecorded = getattr(self._tl, 'plan_owner', None) is not None and not self._tl.plan_recorded
        if op in LOGGED or (error and op in SELF_LOGGED) or unrecorded:
            if error:
                result = {'error': error}
            else:
                lines = (data or {}).get('lines') or []
                result = {'lines': lines[:3]}
            frame = None
            try:
                if self.game and self.game.rpc and op not in ('stop', 'start'):
                    frame = self.game.rpc.status().get('frame')
            except Exception:
                frame = None
            self._record(op, args, result, t0, frame)

    # -- viewer -----------------------------------------------------------------------------------
    def op_view(self, open=True):
        """The viewer's address; opens it as a tab in Brave unless open is false or a tab is open. In app mode
        the RoN-RV-Debugger window is the viewer: nothing opens, and the answer says how many event streams
        (window or tab) are connected."""
        if appmode.APP:     # app mode
            n = self.hub.clients()
            return {'tabs': n, 'browser': None,
                    'lines': ['The RoN-RV-Debugger window shows the game (%d viewer connection(s)).' % n]}
        if not self.viewer:
            raise RuntimeError('the viewer is not running in this daemon')
        url = self.viewer.url
        tabs = self.hub.clients()          # each open viewer page holds one event connection
        if open and not tabs and time.time() - getattr(self.viewer, 'started', 0) < 120:
            # a new daemon, same address: a tab left open from the last one reconnects within seconds
            end = time.time() + 8
            while time.time() < end and not tabs:
                time.sleep(0.5)
                tabs = self.hub.clients()
        lines = ['viewer: ' + url,
                 'viewer tabs connected: %d' % tabs + (' (it reconnects by itself after a restart: '
                                                       'do not open another)' if tabs else '')]
        browser = None
        if open and tabs:
            # a browser keeps at most 6 connections to one site and each tab holds 2 (picture and events):
            # a third tab leaves the page's buttons waiting for a free connection that never comes
            lines.append('not opened: a viewer tab is already open')
            open = False
        if open:
            import winproc
            browser = winproc.open_in_browser(url)
            lines.append('opened in ' + browser)
        return {'url': url, 'browser': browser, 'tabs': tabs, 'lines': lines}
