"""The daemon's play operations: screenshots, frames, virtual input, the viewer. A mixin of Daemon.

Everything an agent does to the game through these goes into the run's actions.jsonl and the viewer's
action feed (actions.ActionLog). notes/headless-play.md sections 2-4 and 7.
"""
import base64
import json
import re
import buttons
import struct
import threading
import time

import appmode  # app mode
from actions import ActionLog, Hub
from framebuf import AUDIO_STATES, AudioReader, FrameReader, audio_error_text, error_text
from rules import HAND_OPS, ORDER_WAIT_S, input_allowed, order_wait_frames
import sight
import vinput

len_ = len      # op_watch has a parameter called len


# Engine Atlas facts used here (players.html "The leader record" and "The encoded block", hotkeys.html)
LEADERS_VA, LEADER_BYTES, LEADER_BLOCK = 0x00E3A390, 0x6EEC, 0x6EB8
TREASURY_KEY, RATE_KEY, AGE_KEY = 0x8221, 0x872, 0x62766
RES = ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')
AGES = ('Ancient', 'Classical', 'Medieval', 'Gunpowder', 'Enlightenment', 'Industrial', 'Modern', 'Information')
TECH_LINES, TECH_OFF, TECH_KEY = ('military', 'civic', 'commerce', 'science'), 0xE8, 0x63187   # block +0xE8..
# LeaderData (rise.pdb): +0x0 flags (1 exists, 4 human, 0x40 defeated), +0xC tribe, +0x3F8 city_num (what the
# script function num_cities returns, 0x009E92F0). Military units as ScenarioFuncSet::num_military_units
# (0x009E9EF0) counts them: the words at leader+0x5762 + 2i for 0x160 unit types, the i-th type being entry
# 50 + i of the unit-type list ([[0x00C061FC] + 0x10]), skipping types whose category (TypeData::cat, +0x14) is 5.
LEAD_FLAGS, LEAD_TRIBE, LEAD_CITIES, LEAD_COUNTS = 0x0, 0xC, 0x3F8, 0x5762
LEAD_POP_CAP, LEAD_POP = 0x7E4, 0x940    # LeaderData::pop_cap, the population (plain ints; check_population)
# LeaderData::score (+0x18, a plain int Leader::compute_score sums every tenth frame; ScenarioFuncSet::score reads it)
# and diplos[8] (+0x74: 2 = alliance). Game::is_team_game is game+0x820 bit 7; GameInfo style byte game+0x24 (7 =
# Team Diplomacy, where LeaderData::is_team puts a no-team slot on nobody's team). Atlas victory.html#score.
LEAD_SCORE, LEAD_DIPLOS, ALLIANCE = 0x18, 0x74, 2
GAME_TEAM_GAME, GAME_STYLE, STYLE_TEAM_DIPLOMACY, NO_TEAM = 0x820, 0x24, 7, 8


def team_scores(leaders, team_game, no_team=()):
    """LeaderData::get_team_score (0x006D6520) for each leader. leaders: {who: (flags, score, diplos[8])}. Outside a
    team game a player's own score; in one the average, rounded toward zero, of the scores of the player and every
    leader in play (flags & 1) on its team. During a match LeaderData::is_team answers with is_ally: alliance both
    ways. no_team: in Team Diplomacy the leaders whose slot has no team, who are on nobody's team."""
    out = {}
    for who, (_, own, diplos) in leaders.items():
        if not team_game:
            out[who] = own
            continue
        total, n = 0, 0
        for other, (flags, score, theirs) in leaders.items():
            mate = other == who or (flags & 1 and who not in no_team and other not in no_team
                                    and diplos[other] == ALLIANCE and theirs[who] == ALLIANCE)
            if mate:
                total, n = total + score, n + 1
        q = abs(total) // max(n, 1)
        out[who] = -q if total < 0 else q
    return out
# the game's population limit: GameInfo::pop_limit (game+0x31) indexes pop_limits (its data pointer at 0x00E80030,
# 0x58-byte entries, the number at +0x3C), as Build::do_queue and Leader::end_process read it
POP_LIMIT_INDEX, POP_LIMITS_DATA, POP_LIMIT_BYTES, POP_LIMIT_VALUE = 0x31, 0x00E80030, 0x58, 0x3C


def cap_line(pop, cap, game_max=None):
    """The train reply's line at the population cap, or None below it."""
    if not cap or pop is None or pop < cap:
        return None
    if game_max is not None and cap >= game_max:
        return ("  at the population cap (%d of %d), the game's population limit: nothing more trains; "
                'the order stays queued' % (pop, cap))
    return ('  at the population cap (%d of %d): nothing trains until it rises (Military research at the Library); '
            'the order stays queued' % (pop, cap))


UNITTYPES_REF, MIL_FIRST, MIL_TYPES, CAT_CIVIL = 0x00C061FC, 50, 0x160, 5
GAME_PLAYERS, PLAYER_BYTES, PLAYER_FLAGS, PLAYER_WHO, PLAYER_NAME = 'game.info.player', 0x8C, 0x30, 0x33, 0x40
PLAYER_TEAM, TEAMS = 0x34, 4        # Player::team: TeamIndex TEAM_1..TEAM_4 = 0..3, NO_TEAM 8 (Atlas diplomacy.html#teams)
# team_colors (TeamColors, 0x00E39CE0): TeamColor records of 0x64 bytes, one per colour (Atlas rendering.html); a
# leader's colour is LeaderData::team_color (+0x6928), which Setup::build_game sets to the leader index, Player::who
# (Leader::init(who, tribe, who) at 0x005ACEF7), and a scenario may set otherwise. The setup screen draws a row's
# swatch from record [who] with TeamColor::get_iface (0x005C545C), whose plain value is the Color iface (+0x40:
# red, green, blue bytes). TeamColors::init fills the table, alternatecolors.xml included.
TEAM_COLORS_VA, TEAM_COLOR_BYTES, TEAM_COLOR_IFACE, LEAD_TEAM_COLOR = 0x00E39CE0, 0x64, 0x40, 0x6928
KEY_MAP_REF, KEYMAP_STRINGS, KEYMAP_ROWS, KEYMAP_ENTRY = 0x00C06228, 0x00C899D8, 461, 0x50
READONLY_PREFIXES = ('get_', 'is_', 'num_', 'find_', 'has_', 'can_', 'count', 'population', 'score',
                     'resource_position', 'timer_expired', 'involved_', 'object_near', 'building_near')
# script functions that only move the view (ScenarioFuncSet::move_camera sets the camera's pan target at
# MiscAccess::camera+0x2A0..+0x2B0, tile * 192 + 96): no allow_sim, and the run is not marked altered
VIEW_ONLY = ('move_camera', 'jump_camera', 'center_camera_on')
FOLLOW_S = 5.0          # the camera follow: how often it moves to the units it follows
FOLLOW_MIN_TILES = 3    # ... when their centre has moved at least this far
# orders that send units somewhere start the follow on their military units (as rondbg's script army orders did;
# without it the camera stood still for a whole battle, run 2026-12-09-011); never on the scout line (the person does
# not want a scout followed around the map), whose names are Data\unitrules.xml's <NAME>s
FOLLOW_VERBS = ('move', 'attack', 'patrol', 'advance')
SCOUT_TYPES = ('Scout', 'Explorer', 'Commando', 'Special Forces')

LOGGED = {'console', 'set', 'call', 'start', 'stop', 'attach', 'unpause', 'eval', 'watch', 'restart', 'pause',
          'resume', 'step'}                                                                   # recorded by handle
SELF_LOGGED = {'move', 'click', 'drag', 'wheel', 'key', 'type', 'screenshot', 'order',
               'diplomacy', 'campaign'}                                                       # record their own


class PressNotButton(RuntimeError):
    """op_modal: the control has no engine press (hooks/deferred-calls.js refused it): click it, or refuse on Wire."""
FRESH_WAIT_S = 3.0      # how long look waits for a picture made after it asked
STALE_FRAMES = 15       # a picture more than this many game frames (1 s) behind the game is called old
GRID_X0, GRID_DX, GRID_UP, GRID_DY = 32, 63, 145, 40     # command-button centres: x0 + dx*col, height - up + dy*row
# named parts for look --zoom: x, y (from the bottom when the last item is true), width (None: to the right
# edge), height; the bottom bar's layout is fixed pixels (Atlas hud.html#layout), checked at 1920x1080
ZOOMS = {'minimap': (316, 190, 340, 190, True), 'commands': (0, 190, 320, 190, True),
         'selection': (650, 170, None, 170, True), 'resources': (0, 0, 320, 90, False),
         'top': (0, 0, None, 90, False),
         'play': (0, 0, None, 885, False)}       # the map above the bottom panel (the playing field)
SETTLE_PASSES = 4       # message-pump passes to let an input's effect land before reading the interface

# Engine Atlas facts for reading the interface (hud.html#commands, hotkeys.html#tables, nations.html#names-icons)
# one PtrArray per family, each indexed by the global type index (length +0x4, pointer list +0x10):
# unittypes, buildtypes, techtypes, goodtypes, spelltypes, itemtypes, govtypes, bonustypes
TYPE_TABLES = (0x00C0A264, 0x00C0AA90, 0x00C0AAAC, 0x00C096E4, 0x00C0AB00, 0x00C0AAC8, 0x00C0AB38, 0x00C0AB1C)
TYPE_NAME, TYPE_SHOWN = 0x60, 0x74                              # TypeData name, display_name (String)
OBJECTS_REF = 0x00C0618C                                        # GameAccess::objects (a reference)
MODES = {0: 'normal play', 1: 'build menu', 2: 'stances', 3: 'government', 4: 'script editor', 19: 'diplomacy',
         20: 'diplomacy (negotiating)'}
CONDITIONS = {-1: '', -2: 'a building selected', -3: 'units selected', -4: 'a building selected',
              -5: 'aircraft selected', -6: 'land or sea units selected'}
MOUSE_NAMES = {1: 'Wheel Up', 2: 'Wheel Down', 3: 'Middle'}


# What the game shows every player about the others: name and nation, human, agent or computer, defeated, the age (the
# Diplomacy window, IFaceDiplo::draw_player_area -> draw_player_age, no multiplayer test) and the score and team score
# (the score list, StatWin::setup_normal_entries). Resources, cities, army and research only for our own seat.
SHARED_FIELDS = ('player', 'leader', 'slot', 'team', 'colour', 'tribe', 'name', 'nation', 'human', 'you', 'defeated',
                 'age', 'age_index', 'score', 'team_score')


def score_text(p):
    """'score N', with the team score in a team game: 'score N (team M)'."""
    t = p.get('team_score')
    return 'score %s' % p.get('score') + (' (team %s)' % t if t is not None else '')


# income per minute (docs/research/buttons.md, "Income per minute": Options::describe's resource tooltip)
INCOME_OFF, INCOME_KEY = 0x94, 0x90236          # LeaderData::income_get: the stock block +0x94 + 4r, xor 0x90236
GATHER_RATE_OFF = 0x27C                          # Constants +0x27C GATHER_RATE (frames): the gather period
CONSTANTS_REF, GAMEC_REF = 0x00C061E4, 0x00C061E8   # GameAccessConst::constantsc, gamec (pointers)
GAME_SPEED_OFF = 0x2F                            # Game +0x2F: the game speed byte the tooltip reads for knowledge
GATHER_HANDICAP, TURBO_RESOURCES = 0x006D66A0, 0x0043ECB0   # LeaderData::get_gather_handicap, Game::is_turbo_resources


def income_per_minute(word, gather_rate, handicap, turbo, speed, r):
    """The tooltip's "+N every S seconds" as a per-minute number, in the game's own integer arithmetic: N =
    (word + 8) >> 4 (rounded sixteenths); S = GATHER_RATE / 15 * 100 / (handicap + 100), 2/3 of that under turbo
    resources, and for knowledge (r = 3) times 4/3 at game speed 5..6 or 2 at 7 and above. None when S is 0."""
    def idiv(a, b):
        q = abs(a) // abs(b)
        return q if (a >= 0) == (b > 0) else -q
    if handicap + 100 == 0:
        return None
    period = idiv(idiv(gather_rate, 15) * 100, handicap + 100)
    if turbo:
        period = idiv(period * 2, 3)
    if r == 3 and 1 < speed and 4 < speed:
        period = idiv(period * 4, 3) if speed < 7 else period * 2
    if period <= 0:
        return None
    n = idiv(word + 8, 16)                      # the tooltip's (x + 8) / 16, truncated as C does
    return round(n * 60 / period)


def treasury_line(p):
    """'food 100 (+180/min)  timber 50': the stock, and the income per minute where it is not 0."""
    per = p.get('per_min') or {}
    return '  '.join('%s %d%s' % (k, v, ' (+%d/min)' % per[k] if per.get(k) else '')
                     for k, v in p['treasury'].items())


def setup_row(slots, who):
    """The setup row (GameInfo::player index from 0: the player's slot in the lobby) that plays leader who: the
    first live row whose who byte names it, as LeaderData::get_name finds it (two rows sharing a nation: the
    first). None when no row does or the rows are unreadable."""
    if not slots:
        return None
    for n in range(min(8, len(slots) // PLAYER_BYTES)):
        o = n * PLAYER_BYTES
        flags = struct.unpack_from('<H', slots, o + PLAYER_FLAGS)[0]
        if flags & 1 and not flags & 0x50 and slots[o + PLAYER_WHO] == who:
            return n
    return None


def shared_view(rows):
    """players() rows as a multiplayer game shares them: our own seat whole, the others' public fields only."""
    return [r if r.get('you') else dict({k: r.get(k) for k in SHARED_FIELDS}, shared=True) for r in rows]


def key_text(key, mouse=0):
    """A key-map key as the hotkey screen would say it: Ctrl+Shift+F, Wheel Up, '-' for none."""
    vkc = key & 0xFFFF
    mods = [m for bit, m in ((0x20000, 'Ctrl'), (0x40000, 'Alt'), (0x10000, 'Shift')) if key & bit]
    if vkc:
        names = {v: k for k, v in reversed(list(vinput.NAMES.items())) if len(k) > 1 and not k.startswith('oem')}
        if 0x30 <= vkc <= 0x5A:
            base = chr(vkc)
        elif vkc in names:
            base = names[vkc].capitalize() if not names[vkc].startswith('f') else names[vkc].upper()
        else:
            base = {0xBB: '=', 0xBC: ',', 0xBD: '-', 0xBE: '.', 0xBF: '/', 0xBA: ';', 0xDE: "'", 0xDB: '[',
                    0xDD: ']', 0xDC: '\\', 0xC0: '`'}.get(vkc, '0x%02X' % vkc)
    elif mouse:
        base = MOUSE_NAMES.get(mouse, 'Mouse %d' % mouse if mouse < 4 else 'Extra %d' % (mouse - 3))
    else:
        return '-'
    return '+'.join(mods + [base])


class PlayOps:
    @property
    def source(self):
        return getattr(self._tl, 'source', 'cli')

    @source.setter
    def source(self, v):
        self._tl.source = v

    def _play_init(self):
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
        r = self.frames(need=False)
        if not r:
            return None
        h = r.header()
        return {'ready': h['magic'] != 0, 'wanted': h['wanted'], 'seq': h['seq'], 'width': h['width'],
                'game_frame': h['game_frame'] if h['seq'] else None,
                'height': h['height'], 'copied': h['copied'], 'encoded': h['encoded'], 'encode_ms': h['encode_ms'],
                'copy_us': h['copy_us'], 'error': error_text(h['error'], h['error_hr'])}

    def audio_status(self):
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

    def _need_capture(self, r):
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
        # nothing, and the slot still holds the picture of the last look, however old (a look once returned
        # frame 5894 at frame 6151, in 0 ms).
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
        the user took (the window's button): it goes to their own folder (common.user_shots_dir), named by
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

    # -- action log -------------------------------------------------------------------------------
    def _record(self, op, args, result, t0, frame=None):
        hand = getattr(self._tl, 'by_hand', None)       # Hybrid: the mouse or keys during a match (Daemon.handle)
        if hand is not None and op in HAND_OPS:
            args = dict(args or {}, by_hand=hand)
        return self.actions.record(self.source, op, args, result, (time.time() - t0) * 1000, frame)

    def after_op(self, op, args, data, error, t0):
        """Called by Daemon.handle: log console/memory/lifecycle commands, and failed actions (not lookups
        that failed before any input, such as a hotkey name guessed wrong)."""
        if getattr(self._tl, 'quiet', False):
            return
        if op in LOGGED or (error and op in SELF_LOGGED):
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

    # -- virtual input ----------------------------------------------------------------------------
    def _input(self, op, args, steps):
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
        input job returns, so reading it at once missed a deselect."""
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

    def op_click(self, x, y, button='left', double=False, shift=False, ctrl=False):
        # on a window, say which control the click lands on: the Ready box of a game setup stayed disabled
        # (until Apply Changes) through a dozen clicks that each reported only "no change"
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

    def op_drag(self, x1, y1, x2, y2, button='left', steps=12, shift=False, ctrl=False):
        return self._input('drag', {'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2, 'button': button, 'shift': shift,
                                    'ctrl': ctrl},
                           vinput.steps('drag', x1=x1, y1=y1, x2=x2, y2=y2, button=button, n=steps, shift=shift,
                                        ctrl=ctrl))

    def op_wheel(self, x, y, delta):
        return self._input('wheel', {'x': x, 'y': y, 'delta': delta}, vinput.steps('wheel', x=x, y=y, delta=delta))

    def op_key(self, key=None, command=None, ctrl=False, shift=False, alt=False, hold_ms=0, force=False):
        if command:
            key, mods, row = self.hotkey_for(command)
            ctrl, shift, alt = ctrl or mods.get('ctrl'), shift or mods.get('shift'), alt or mods.get('alt')
            g = self._game()
            mode = self._ui(g).get('mode')
            if row['mode'] not in (0, mode) and mode is not None and not force:
                # KeyMap::lookup tries the current mode's rows, then normal play's: in normal play a build-menu
                # key means another command (the woodcutter's camp key opened the Wonders page)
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
        if not force and vinput.vk(key) != 0x1B:
            # during a match a window that holds the input takes the key: Enter on the end of a battle pressed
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

    def op_type(self, text):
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

    # -- the command panel without a picture -----------------------------------------------------------
    def option_names(self):
        cache = getattr(self, '_option_names', None)
        if cache is None:
            try:
                cache = self.types().enum_values('OptionIndex')
            except Exception:
                cache = {}
            self._option_names = cache
        return cache

    def op_panel(self):
        """What the command panel holds now: the interface mode, the selection, and each button (its command,
        the unit, building or technology it is for, and whether it is dimmed), read from the game's own list
        (MiscAccess::options, Atlas hud.html#commands)."""
        from paths import evaluate, read_number
        g = self._game()
        ctx = g.ctx()
        ui = self._ui(g)
        n = read_number(ctx, 'MiscAccess::options.num')        # the buttons in use (length is the capacity)
        lst = read_number(ctx, 'MiscAccess::options.list')
        names = self.option_names()
        buttons = []
        if lst and 0 < n <= 0x64:
            raw = g.read(lst, n * 0x14)
            for i in range(n):
                code, obj, count, dis = struct.unpack_from('<iiii', raw, i * 0x14)
                gx, gy = raw[i * 0x14 + 0x10], raw[i * 0x14 + 0x11]
                b = {'code': code, 'command': names.get(code, 'option %d' % code), 'object': obj, 'count': count,
                     'disabled': bool(dis), 'col': gx, 'row': gy}
                if obj > 0:
                    b['object_name'] = self.type_name(g, obj)
                buttons.append(b)
        sel = ui.get('selected')
        lines = ['interface: %s; %s selected; %d command button(s)' % (
            MODES.get(ui.get('mode'), ui.get('mode')), sel if sel is not None else '?', len(buttons))]
        if ui.get('ids'):
            kinds = {}
            for oid in ui['ids'][:40]:
                nm = self.object_type_name(g, oid, ui.get('who', 0))
                kinds[nm] = kinds.get(nm, 0) + 1
            lines.append('  selection: ' + ', '.join('%d %s' % (c, k) for k, c in kinds.items()))
        if ui.get('placing'):
            lines.append('  placing: %s (click the map where it goes; right click or Esc cancels)'
                         % (self.type_name(g, ui['placing']) or 'type %d' % ui['placing']))
        height = self._picture_height(g)
        for b in buttons:       # the grid's cells are fixed pixels from the bottom left (checked at 1920x1080)
            b['x'], b['y'] = GRID_X0 + GRID_DX * b['col'], height - GRID_UP + GRID_DY * b['row']
        for b in sorted(buttons, key=lambda b: (b['row'], b['col'])):
            lines.append('  click %4d %4d  %-26s %s%s' % (
                b['x'], b['y'], b['command'].removeprefix('OPTION_').lower(), b.get('object_name') or '',
                '  (dimmed)' if b['disabled'] else ''))
        return {'ui': ui, 'buttons': buttons, 'lines': lines}

    def _picture_height(self, g):
        try:
            h = self.capture_status()['height']
            if h:
                return h
        except Exception:
            pass
        return getattr(g, 'size_wh', (1920, 1080))[1]

    def object_type_name(self, g, oid, who):
        """The shown type name of player who's object number oid (Atlas objects.html#object-table: the
        objects reference, per player [objects + 0x14 + 0x1C * p][id]; SubObjectData+0x18 ptype)."""
        from paths import string_text
        try:
            u32 = lambda a: struct.unpack('<I', g.read(a, 4))[0]   # noqa: E731
            objs = u32(OBJECTS_REF - 0x400000 + g.base)
            arr = u32(objs + 0x14 + 0x1C * who)
            obj = u32(arr + 4 * oid) if arr else 0
            ptype = u32(obj + 0x18) if obj else 0
            if ptype:
                ctx = g.ctx()
                return string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME) or 'object #%d' % oid
        except Exception:
            pass
        return 'object #%d' % oid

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

    # -- watch ------------------------------------------------------------------------------------
    def op_watch(self, path, kind='write', len=4, seconds=10, n=20):
        """Hardware watchpoint on a state path (game.frame, va:0x..): who writes (or reads) it."""
        size = int(len)
        if size not in (1, 2, 4):
            raise ValueError('watch length must be 1, 2 or 4')
        if kind not in ('write', 'rw'):
            raise ValueError('kind must be write or rw')
        from paths import evaluate
        g = self._game()
        started_limited = self._limited()
        v = self._limit_target(g, path, 'watch') if started_limited else evaluate(g.ctx(), path)
        self.hook_seq += 1
        wid = 'w%d' % self.hook_seq
        _e, start = g.events_since(0)
        g.rpc.watch(wid, v.addr, size, 'rw' if kind == 'rw' else 'w', int(n))
        done = g.wait_event(lambda e: e.get('type') == 'watch-done' and e.get('id') == wid, float(seconds))
        if not done:
            g.rpc.unwatch(wid)
            done = g.wait_event(lambda e: e.get('type') == 'watch-done' and e.get('id') == wid, 3)
        evs = [e for e in g.events_since(start, ('watch',))[0] if e.get('id') == wid]
        limited = self._limit_now()             # a switch to In sight while it waited limits the reply
        if limited and not started_limited:
            self._limit_target(g, path, 'watch')    # the target as In sight would have checked it: else refused
        where = '' if limited else ' @0x%X' % v.addr          # In sight names no memory of its own
        lines = ['%s%s (%d bytes, %s): %d hits, %d shown' % (path, where, size, kind,
                                                             done['hits'] if done else -1, len_(evs))]
        for e in evs:
            pc = e['pc']
            name = self.sym.name_at(pc) if isinstance(pc, int) else pc
            # only the game's own frames (the fuzzy backtrace also finds addresses in system DLLs)
            stack = [self.sym.name_at(a) for a in e.get('stack', []) if isinstance(a, int)][:4]
            lines.append('  f%s  %s (the instruction after the access)%s' % (
                e.get('frame'), name, ('  <- ' + ' <- '.join(stack)) if stack else ''))
        return {'id': wid, 'events': evs, 'lines': lines}

    # -- the Engine Atlas ---------------------------------------------------------------------------
    def atlas(self):
        if getattr(self, '_atlas', None) is None:
            from atlas import AtlasIndex
            self._atlas = AtlasIndex.load()
        return self._atlas

    def op_atlas(self, query, max=5):
        """Search the Engine Atlas: page#section, heading, evidence levels and the matching text."""
        from atlas import PUBLIC, excerpt
        hits = self.atlas().search(query, max=int(max))
        if not hits:
            return {'hits': [], 'lines': ['nothing on the Atlas matches %r' % query]}
        lines = []
        for h in hits:
            lines.append('%s#%s  %s  [%s]' % (h.page, h.anchor, h.heading, ', '.join(h.evidence) or 'no badges'))
            lines.append('    ' + excerpt(h.text, query))
        lines.append('(%s; public pages: %s<page>)' % (self.atlas().source, PUBLIC))
        return {'hits': [h._asdict() for h in hits], 'lines': lines}

    def op_info(self, name, max=3):
        """What a unit, building, Wonder or technology is and does (gamedata.py): its stats, cost, line, nations and
        the text the game's tooltip shows, with its numbers, from the data files the game reads (the loaded plugins'
        first; with no game, the plugins switched on). 'wonders' lists every Wonder with its effects. A unit's
        counters (what it deals more or less damage to) come from the running game's damage table."""
        import difflib
        import gamedata
        import techlines
        from pathlib import Path
        from common import GAME
        g = self.game if (self.game and self.game.rpc and self.game.alive()) else None
        stems = None
        if g is not None:
            try:
                import mods
                stems = [Path(p['file']).stem for p in mods.describe(GAME, g.mod_paths()).get('plugins') or ()]
            except Exception:
                stems = None
        if stems is None:                      # no game: the plugins switched on, as the next start loads them
            import flags
            stems = flags.load_order(Path(GAME) / 'plugins')
        data = gamedata.cached(GAME, stems)
        techs = techlines.cached(GAME, stems)
        if not data.entries:
            raise RuntimeError('info: the game\'s data files could not be read (%s)' % GAME)
        q = str(name or '').strip()
        if techlines.key(q) in ('wonders', 'wonder', 'all wonders'):
            return {'lines': data.wonder_lines() + [gamedata.source_line(data)]}
        found = data.find(q, techs)
        if not found:
            names = sorted({e.name for e in data.entries if e.name})
            near = difflib.get_close_matches(q, names, n=5, cutoff=0.6)
            raise ValueError('info: nothing named %r%s' % (q, '; did you mean %s?' % ', '.join(near) if near else ''))
        age, damage, prices = None, None, {}
        if g is not None:
            try:
                age = self._leader_techs(g, self._seat(g)[1])[0]
            except Exception:
                age = None
            if any(e.kind == 'unit' for e in found[:int(max)]):
                damage = self._damage_table(g)
            prices = self._prices(g, [e.type for e in found[:int(max)]])
        lines = []
        for e in found[:int(max)]:
            if lines:
                lines.append('')
            lines += data.describe(e, damage=damage, techs=techs, age=age, price=prices.get(e.type))
        if len(found) > int(max):
            lines.append('(%d more match: %s)' % (len(found) - int(max), ', '.join(e.name for e in found[int(max):][:12])))
        lines.append(gamedata.source_line(data))
        return {'lines': lines, 'found': [{'name': e.name, 'kind': e.kind, 'type': e.type} for e in found[:int(max)]]}

    def _damage_table(self, g):
        """gamedata.Damage over the running game's table (Balance's 493 x 493 percents), read once per game; None
        when it cannot be read."""
        import gamedata
        key = (g.pid, getattr(g, 'run', None) and str(g.run))
        cached = getattr(self, '_damage_cache', None)
        if cached and cached[0] == key:
            return cached[1]
        try:
            raw = g.read(gamedata.DAMAGE_TABLE - 0x400000 + g.base, gamedata.DAMAGE_SIDE * gamedata.DAMAGE_SIDE * 2)
            dmg = gamedata.Damage(raw)
        except Exception:
            return None
        if not any(dmg.v):
            return None                        # not filled yet (all zero)
        self._damage_cache = (key, dmg)
        return dmg

    def op_eval(self, expr, allow_sim=False, timeout=10):
        """One script expression through the console's eval, checked first against the Atlas's table of
        the game's script functions (names and argument counts). Read-only calls (get_, is_, num_ ...)
        need no allow_sim; anything else does, and marks the run altered."""
        from atlas import eval_calls
        idx = self.atlas()
        calls = eval_calls(expr)
        if not calls:
            raise ValueError('eval wants a call such as num_players() or population(1)')
        problems = []
        for name, n in calls:
            f = idx.script_function(name)
            if not f:
                near = idx.near_functions(name)
                problems.append('%s is not a game script function%s' % (
                    name, ' (did you mean %s?)' % ', '.join(near) if near else ''))
                continue
            need = len([p for p in f.params if '=' not in p])
            if not need <= n <= len(f.params):
                problems.append('%s takes %d argument(s): %s(%s), got %d' % (name, len(f.params), name,
                                                                             ', '.join(f.params), n))
        if problems:
            raise ValueError('; '.join(problems) + ' (Atlas: script-functions.html#reference)')
        g = self._game()
        if g.rpc.status().get('mp'):
            raise RuntimeError('refused: this is a multiplayer game')
        if self._limited() and not getattr(self._tl, 'orders_checked', False):
            # In sight: every call checked before anything runs (sightlimits.check_eval); script orders that army
            # checked itself (your own units, orders_checked) are not checked again
            import sightlimits
            me = self._limit_me(g, 'eval')
            why = sightlimits.check_eval(expr, me, sightlimits.SightWorld(g, me))
            if why:
                raise RuntimeError(why)
        readonly = all(name.startswith(READONLY_PREFIXES) or name in VIEW_ONLY for name, _n in calls)
        if not readonly and not allow_sim:
            raise RuntimeError('%s may change the game; pass allow_sim to run it (the run is then marked altered)'
                               % ', '.join(sorted({n for n, _ in calls if not n.startswith(READONLY_PREFIXES)})))
        if not readonly:
            g.altered.append('eval: ' + expr)
        r = g.job('console', {'line': 'eval ' + expr}, int(timeout * 1000))
        lines = r['lines'] or ['(no output)']
        return {'value': lines[-1] if lines else None, 'frame': r['frame'], 'lines': lines}

    # -- the modal window in text (windows.py) ---------------------------------------------------------
    def op_modal(self, press=None, all=False):
        """The window that holds the game's input now (Window::modal: a menu, a dialog, a pop-up, the end of
        a battle) without a picture: its class and caption, and its controls with their text and click
        points. press: a number from the list, or a button's name or text. On Play-by-Wire and Hybrid a button or
        check box is pressed by the engine, without the mouse (_press); any other control is clicked, which
        Play-by-Wire refuses during a match. On Play-by-LMH it is clicked."""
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

    # -- units in text, orders without the mouse (units.py) ------------------------------------------
    def _units_of(self, g, who):
        import units
        from paths import string_text
        ctx = g.ctx()
        cache = getattr(self, '_unit_type_names', None)
        if cache is None or cache[0] != g.pid:
            cache = self._unit_type_names = (g.pid, {})
        names = cache[1]

        def type_name(ptype):
            if ptype not in names:
                try:
                    names[ptype] = string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME) or '?'
                except Exception:
                    names[ptype] = '?'
            return names[ptype]
        return units.player_units(g, who - 1, type_name, self._military_types(g), MIL_FIRST)

    @staticmethod
    def _seat(g):
        """(slot, leader) of the local player. slot: MiscAccess::console.play (Console +0x2A0), an index into the
        setup's GameInfo::player[] (and the selection lists, Atlas hud.html); leader: that slot's Player::who
        (+0x33), the colour slot that indexes the leader records, the object table and the "player N" numbering.
        They differ whenever the colours are not in seat order (a Random Quick Match, New battle's colour
        choice). Every read of the local player goes through here. Raises RuntimeError when unreadable."""
        from paths import evaluate, read_number
        ctx = g.ctx()
        slot = read_number(ctx, 'MiscAccess::console.play')
        if not 0 <= slot < 8:
            raise RuntimeError('the local player cannot be read (console.play %d)' % slot)
        who = g.read(evaluate(ctx, GAME_PLAYERS).addr + slot * PLAYER_BYTES + PLAYER_WHO, 1)[0]
        if who > 7:
            raise RuntimeError('the local player cannot be read (setup slot %d names leader %d)' % (slot, who))
        return slot, who

    def _me(self, g):
        """Your player number as state and the script functions count them (from 1): your leader (_seat) + 1
        (ScenarioFuncSet orders index their tables with who - 1)."""
        return self._seat(g)[1] + 1

    def _own_buildings(self, g, me):
        """Your (me, from 1) live buildings with their queue length ('queued')."""
        import units
        from paths import string_text
        ctx = g.ctx()

        def type_name(ptype):
            try:
                return string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME) or '?'
            except Exception:
                return '?'
        return units.player_buildings(g, me - 1, type_name, queue=True)

    def _buildings_of(self, g, who):
        """Player who's (from 1) live buildings, as _units_of gives the units."""
        import units
        from paths import string_text
        ctx = g.ctx()

        def type_name(ptype):
            try:
                return string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME) or '?'
            except Exception:
                return '?'
        return units.player_buildings(g, who - 1, type_name)

    def _filtered(self):
        """True when this request's answer is limited to what the player could see (Play-by-Wire + In sight during
        a match; Daemon.handle sets the mode). A request with no mode set is filtered (fail closed)."""
        return getattr(self._tl, 'mode', 'filtered') == 'filtered'

    def _limited(self):
        """True when this request runs within the In sight limits on what goes in and comes out (the raw tools and
        script orders on Play-by-Wire + In sight during a match; Daemon.handle sets the mode, sightlimits.py)."""
        return getattr(self._tl, 'mode', None) == 'limited'

    def _limit_now(self):
        """_limited() for a long raw op (trace, watch, count) about to answer: the switches are read again, as the
        person may have flipped them while it waited. A switch to In sight limits the reply (never the other way:
        an op that started limited stays limited); a switch to a combination that refuses the op refuses the
        reply. Only the agent's requests are re-read (Daemon.handle sets _tl.recheck)."""
        rc = getattr(self._tl, 'recheck', None)
        if rc:
            op, args = rc
            mode, source = getattr(self._tl, 'mode', None), getattr(self, 'source', None)
            try:
                now = self.mode_of(op, args)
            finally:        # mode_of can tell the agent (a nested handle on this thread): this request's state stays
                self._tl.mode, self._tl.recheck, self.source = mode, rc, source
            if now == 'refused':
                from rules import refusal
                raise RuntimeError(refusal(op, self.play_mode, self.sight, now))
            if now == 'limited':
                self._tl.mode = 'limited'
        return self._limited()

    def _limit_me(self, g, op):
        """Your player (from 1) for an In sight limit; raises the one-line refusal when it cannot be read (nothing can
        be attributed then)."""
        import sightlimits
        try:
            return self._me(g)
        except Exception as e:
            raise RuntimeError(sightlimits.refusal(op, 'your player cannot be read, so nothing is attributed: %s' % e))

    def _limit_target(self, g, path, op, record_ok=False):
        """A named path for get, dump, watch, set and call's this, held to In sight (sightlimits.check_target):
        -> its Value; raises the one-line refusal. Your player and your setup row from _seat."""
        import sightlimits
        try:
            slot, who = self._seat(g)
        except Exception as e:
            raise RuntimeError(sightlimits.refusal(op, 'your player cannot be read, so nothing is attributed: %s' % e))
        why, v = sightlimits.check_target(g.ctx(), path, who + 1, slot, op, record_ok)
        if why:
            raise RuntimeError(why)
        return v

    def op_units(self, who=None, enemies=False, max=40, idle=False):
        """A player's units without a picture: grouped by type, with tile positions, ids and hurt counts.
        who: a player number (default yours); enemies: every other player's too. On In sight another player's
        units only when your player sees them now (the game's own test, one job); on Engine all of them, the seen
        ones as In sight shows them and the rest under a line marked [engine]."""
        import units
        g = self._game()
        me = self._me(g)
        if idle:
            return self._idle_citizens(g, me)
        filtered = self._filtered()
        whos = [int(who)] if who is not None else [me]
        if enemies:
            whos += [p['player'] for p in (self.players(g) or []) if p['player'] not in whos and not p['defeated']]
        got = {w: self._units_of(g, w) for w in whos}
        seen, _x, err = sight.check(g, me, [(w, u['id']) for w in whos if w != me for u in got[w]])
        lines, data = [], {}
        for w in whos:
            us = got[w]
            if w == me:
                mil = [u for u in us if u['military']]
                data[w] = us
                own = self._own_buildings(g, me)
                self._add_working(g, me, own)
                lines.append('player %d (you): %d units, %d military; %d building%s' % (
                    w, len(us), len(mil), len(own), '' if len(own) == 1 else 's'))
                lines += units.group_lines(us, int(max))
                if own:
                    lines.append('your buildings (ids for order train / research / rally / eject and can):')
                    lines += units.building_lines(own, int(max))
                continue
            for u in us:
                u['seen'] = bool(seen.get((w, u['id'])))
            shown = [u for u in us if u['seen']]
            hidden = [u for u in us if not u['seen']]
            data[w] = shown if filtered else us
            mil = [u for u in shown if u['military']]
            lines.append('player %d: %s' % (w, '%d unit%s seen now, %d military' % (
                len(shown), '' if len(shown) == 1 else 's', len(mil)) if shown else 'none seen now'))
            lines += units.group_lines(shown, int(max))
            if not filtered and hidden:
                lines.append(sight.ENGINE + 'player %d, not seen now: %d unit%s, %d military' % (
                    w, len(hidden), '' if len(hidden) == 1 else 's', len([u for u in hidden if u['military']])))
                lines += [sight.ENGINE + ln for ln in units.group_lines(hidden, int(max))]
        if err:
            lines.append(sight.unreadable_line(err, filtered))
        out = {'units': data, 'me': me, 'lines': lines}
        if me in whos:
            out['buildings'] = own
        return out

    def _add_working(self, g, me, buildings):
        """Each gathering building's 'working': (gatherers, room), one job (BuildData::num_gatherers, gather_max)."""
        import orders
        if not buildings:
            return
        try:
            res = g.job('working', {'who': me - 1, 'ids': [b['id'] for b in buildings], 'objects_va': orders.OBJECTS_VA,
                                    'self_fns': list(orders.SELF_FNS),
                                    'fn': {'num_gatherers': orders.FN['num_gatherers']}}, 10000)
        except Exception:
            return
        got = res.get('working') or {}
        for b in buildings:
            w = got.get(str(b['id']))
            if w:
                b['working'] = tuple(w)

    def _idle_flags(self, g, me, ids):
        import units
        return units.idle_flags(g, me - 1, ids)

    def _idle_citizens(self, g, me):
        """units --idle: your Citizens with no order, and the City Center button that sends them to work."""
        import events
        import units
        cz = [u for u in self._units_of(g, me) if events.CITIZEN_FIRST <= u.get('type_index', -1) <= events.CITIZEN_LAST]
        flags = self._idle_flags(g, me, [u['id'] for u in cz])
        idle = [u for u in cz if flags.get(u['id'])]
        lines = ['%d idle Citizen%s of %d' % (len(idle), '' if len(idle) == 1 else 's', len(cz))]
        lines += units.group_lines(idle, 40)
        if idle:
            try:
                _w, cities = self._site_world(g, me)
                own = sorted([c for c in cities if c['who'] == me - 1], key=lambda c: c['index'])
            except Exception:
                own = []
            for c in own[:4]:
                lines.append('  send them to work: order use %d "send idle Citizens to work" (%s\'s City Center; '
                             'or "... to farms" / "to woodcutters" / "to mines")' % (c['o'], c.get('name') or '?'))
        return {'idle': [u['id'] for u in idle], 'citizens': len(cz), 'lines': lines}

    # -- group names: @NAME wherever ids are taken (docs/buttons.md, part D; the forces: docs/board.md, 1b) ---------
    _MATCH_LOCK = threading.Lock()

    def _match_key(self, g):
        """(pid, run, epoch): one match. The epoch rises when the frame goes back (a new battle in the same game
        process and run, as Conquer the World starts them), so groups and the board never carry over. The frame is
        read inside the lock: threads (the board's scanner, replies) then record frames in the order they read them,
        and an older read that lands late is never taken for the frame going back."""
        base = (getattr(g, 'pid', None), str(getattr(g, 'run', None)))
        with self._MATCH_LOCK:
            try:
                frame = int(g.rpc.status().get('frame') or 0)
            except Exception:
                frame = None
            if getattr(self, '_match_base', None) != base:
                self._match_base, self._match_epoch, self._match_frame = base, 0, None
            elif frame is not None and self._match_frame is not None and frame < self._match_frame:
                self._match_epoch += 1
            if frame is not None:
                self._match_frame = frame
            return base + (self._match_epoch,)

    def _group_store(self, g):
        key = self._match_key(g)
        if getattr(self, '_groups_key', None) != key:
            self._groups_key, self._groups, self._group_orders = key, {}, {}
        return self._groups

    def _group_orders_of(self, g):
        """{group name: its last order {'verb', 'x', 'y', 'target', 'frame'}} for this match."""
        self._group_store(g)
        return self._group_orders

    def _type_info(self, g, ptype):
        """units.type_info, cached per game process; None when unreadable."""
        import units
        cache = getattr(self, '_type_infos', None)
        if cache is None or cache[0] != getattr(g, 'pid', None):
            cache = self._type_infos = (getattr(g, 'pid', None), {})
        if ptype not in cache[1]:
            try:
                cache[1][ptype] = units.type_info(g, ptype) if ptype else None
            except Exception:
                cache[1][ptype] = None
        return cache[1][ptype]

    def _type_cat(self, g, ptype):
        """The unit category of a type (TypeData::cat), -1 when unreadable."""
        info = self._type_info(g, ptype)
        return info['cat'] if info else -1

    @staticmethod
    def _group_name(name):
        key = str(name).strip().lstrip('@').lower()
        if not key or not key.replace('-', '').replace('_', '').isalnum():
            raise ValueError('group: a name is letters, digits, - and _ (not %r)' % str(name))
        return key

    @staticmethod
    def _one_group(ids):
        """The group name when ids is one @NAME word, else None."""
        words = ids if isinstance(ids, (list, tuple)) else str(ids or '').replace(',', ' ').split()
        if len(words) == 1 and str(words[0]).startswith('@'):
            return str(words[0])[1:].lower()
        return None

    def _expand_ids(self, g, ids):
        """ids with @NAME words -> the group's living units in their place (a string, as the ops take ids). A group
        with no living unit is refused, so an order never goes out empty."""
        if ids is None:
            return None
        words = ids if isinstance(ids, (list, tuple)) else str(ids).replace(',', ' ').split()
        if not any(str(w).startswith('@') for w in words):
            return ids
        store = self._group_store(g)
        alive = {u['id'] for u in self._units_of(g, self._me(g))}
        out = []
        for w in words:
            w = str(w)
            if w.startswith('@'):
                name = w[1:].lower()
                if name not in store:
                    raise ValueError('no group named %s (group lists them; group --ids ... makes one)' % name)
                live = [i for i in store[name] if i in alive]
                if not live:
                    raise ValueError('group %s has no living units (group lists your groups)' % name)
                out += [str(i) for i in live]
            else:
                out.append(w)
        return ' '.join(dict.fromkeys(out))

    @staticmethod
    def _order_text(o):
        where = ' to (%s,%s)' % (o['x'], o['y']) if o.get('x') is not None and o.get('y') is not None else ''
        return '%s%s%s' % (o['verb'], where, ' on %s' % o['target'] if o.get('target') else '')

    def _group_list(self, store, gorders, own):
        """group alone: each group with its living members by type, centre and last order; the dead leave."""
        lines = []
        for n in sorted(store):
            gids = store[n]
            live = [own[i] for i in gids if i in own]
            if not live:
                store.pop(n)
                gorders.pop(n, None)
                lines.append('%s: all its units are lost (the group is removed)' % n)
                continue
            store[n] = [u['id'] for u in live]
            by = {}
            for u in live:
                by[u.get('type') or '?'] = by.get(u.get('type') or '?', 0) + 1
            types = ', '.join('%d %s' % (c, t) for t, c in sorted(by.items(), key=lambda kv: (-kv[1], kv[0])))
            cx = sum(u['x'] for u in live) / len(live)
            cy = sum(u['y'] for u in live) / len(live)
            o = gorders.get(n)
            lost = len(gids) - len(live)
            lines.append('%s: %d (%s) around (%d,%d)%s%s; ids %s' % (
                n, len(live), types, round(cx), round(cy), ', last order ' + self._order_text(o) if o else '',
                '; %d lost since the last list' % lost if lost else '',
                ' '.join(str(u['id']) for u in live[:24]) + (' ...' if len(live) > 24 else '')))
        if not lines:
            lines.append('no groups (group --ids ... makes one named for its make-up; group NAME --ids ... names it)')
        return {'groups': {n: list(v) for n, v in store.items()}, 'lines': lines}

    def op_group(self, name=None, ids=None, drop=False, add=False, rename=None):
        """Your forces as named groups, one per task (docs/board.md, 1b). group --ids ... saves a new group named for
        its make-up by the game's own rule for control groups (infantry-1, cavalry-2, mixed-army-1, mixed-navy-1 ...);
        group NAME --ids ... saves or replaces NAME; --add adds to it (merging: the units leave their old groups, and
        a group left empty is removed); --rename NEW renames it for its task (attack-blue, defend-city); --drop
        removes it; group alone lists them: living members by type, centre, last order. A unit is in one group at a
        time; the dead leave. @NAME works wherever ids are taken (order, army, options, camera, board). This match
        only; not the game's Ctrl+number groups."""
        import board
        import orders
        g = self._game()
        me = self._me(g)
        store = self._group_store(g)
        gorders = self._group_orders
        own = {u['id']: u for u in self._units_of(g, me)}
        if name is None and ids is None:
            if drop or add or rename is not None:
                raise ValueError('group: --drop, --add and --rename need a group name')
            return self._group_list(store, gorders, own)
        key = self._group_name(name) if name is not None else None
        if rename is not None:
            if key not in store:
                raise ValueError('no group named %s (group lists them)' % key)
            new = self._group_name(rename)
            if new != key and new in store:
                raise ValueError('a group named %s exists already: pick another name, or merge with group %s --add '
                                 '--ids @%s' % (new, new, key))
            store[new] = store.pop(key)
            if key in gorders:
                gorders[new] = gorders.pop(key)
            return {'groups': {n: list(v) for n, v in store.items()},
                    'lines': ['group %s is now %s; use @%s for ids' % (key, new, new)]}
        if drop:
            if key is None:
                raise ValueError('group: --drop needs a group name')
            store.pop(key, None)
            gorders.pop(key, None)
            return {'groups': {n: list(v) for n, v in store.items()}, 'lines': ['group %s dropped' % key]}
        rs = orders.refs(self._expand_ids(g, ids), me)
        if not rs:
            raise ValueError('group: give its unit ids (--ids)')
        keep = list(dict.fromkeys(oid for who, oid in rs if who == me and oid in own))
        left = [('%d:%d' % (who, oid)) if who != me else str(oid) for who, oid in rs if who != me or oid not in own]
        if not keep:
            raise ValueError('group %s: none of these is a unit of yours' % (key or ''))
        if key is None:
            key = board.next_name(board.makeup_word([self._type_cat(g, own[i].get('ptype')) for i in keep]),
                                  set(store))
        base = [i for i in store.get(key, []) if i in own] if add else []
        members = base + [i for i in keep if i not in base]
        taken, emptied = [], []
        moving = set(members)
        for n in list(store):
            if n == key:
                continue
            after = [i for i in store[n] if i not in moving]
            if len(after) == len(store[n]):
                continue
            if after:
                taken.append('@%s (%d)' % (n, len(store[n]) - len(after)))
                store[n] = after
            else:
                store.pop(n)
                gorders.pop(n, None)
                emptied.append('@' + n)
        store[key] = members
        lines = ['group %s: %d units (%s); use @%s for ids' % (key, len(members), ' '.join(str(i) for i in members[:24]),
                                                               key)]
        if emptied:
            lines.append('  %s merged into %s (no units left there: removed)' % (', '.join(emptied), key))
        if taken:
            lines.append('  taken from %s (a unit is in one group at a time)' % ', '.join(taken))
        if left:
            lines.append('  left out (not a unit of yours, or not there): ' + ' '.join(left))
        return {'groups': {n: list(v) for n, v in store.items()}, 'lines': lines}

    def op_seen(self, who=None, max=40):
        """The other players' units and buildings with their tiles: on In sight those your player sees now (units
        in sight, buildings in sight now; the game's own tests, one job); on Engine all of them, each line your
        player would not see marked [engine]. who: one player (default every other player still in the game)."""
        import units
        g = self._game()
        me = self._me(g)
        filtered = self._filtered()
        rows = self.players(g) or []
        if who is not None and not 1 <= int(who) <= 8:
            raise ValueError('who: a player number, 1 to 8')
        if who is not None and int(who) == me:
            raise ValueError('seen lists the other players\' objects; "units" lists yours')
        whos = [int(who)] if who is not None else [p['player'] for p in rows if p['player'] != me and not p['defeated']]
        names = {p['player']: p.get('name') or p.get('nation') for p in rows}
        objs = {}
        for w in whos:
            objs[w] = [dict(u, kind='unit') for u in self._units_of(g, w)] + \
                [dict(b, kind='building') for b in self._buildings_of(g, w)]
        seen, _x, err = sight.check(g, me, [(w, o['id']) for w in whos for o in objs[w]])
        lines, data = [], {}
        for w in whos:
            for o in objs[w]:
                o['seen'] = bool(seen.get((w, o['id'])))
            shown = [o for o in objs[w] if o['seen']]
            hidden = [o for o in objs[w] if not o['seen']]
            data[w] = shown if filtered else objs[w]
            su = [o for o in shown if o['kind'] == 'unit']
            sb = [o for o in shown if o['kind'] == 'building']
            lines.append('player %d%s: %s' % (w, ' (%s)' % names[w] if names.get(w) else '',
                                             '%d unit%s and %d building%s seen now' % (
                                                 len(su), '' if len(su) == 1 else 's', len(sb),
                                                 '' if len(sb) == 1 else 's') if shown else 'nothing seen now'))
            lines += units.group_lines(su, int(max)) + units.building_lines(sb, int(max))
            if not filtered and hidden:
                hu = [o for o in hidden if o['kind'] == 'unit']
                hb = [o for o in hidden if o['kind'] == 'building']
                lines.append(sight.ENGINE + 'player %d, not seen now: %d unit%s and %d building%s' % (
                    w, len(hu), '' if len(hu) == 1 else 's', len(hb), '' if len(hb) == 1 else 's'))
                lines += [sight.ENGINE + ln for ln in units.group_lines(hu, int(max)) +
                          units.building_lines(hb, int(max))]
        if not whos:
            lines.append('no other players in the match')
        if err:
            lines.append(sight.unreadable_line(err, filtered))
        return {'objects': data, 'me': me, 'lines': lines}

    # -- one map tile in text (tiles.py) ------------------------------------------------------------
    def build_type_index(self, g, name):
        """A building type's index (0x19E..0x21E) from its shown or internal name, or a number."""
        import tiles
        s = str(name).strip()
        if re.fullmatch(r'(0x[0-9a-fA-F]+|\d+)', s):
            i = int(s, 0)
            if not tiles.BUILD_FIRST <= i <= tiles.BUILD_LAST:
                raise ValueError('type %s is not a building type (0x%X..0x%X)' % (s, tiles.BUILD_FIRST, tiles.BUILD_LAST))
            return i
        rows = []
        for i in range(tiles.BUILD_FIRST, tiles.BUILD_LAST + 1):
            names = {n for n in (self.type_name(g, i, shown=True), self.type_name(g, i, shown=False)) if n}
            rows.append((i, names))
        want = s.lower()
        exact = [i for i, ns in rows if any(n.lower() == want for n in ns)]
        if exact:
            return exact[0]
        part = [(i, ns) for i, ns in rows if any(want in n.lower() for n in ns)]
        if len(part) == 1:
            return part[0][0]
        if not part:
            raise ValueError('no building type named %r' % s)
        raise ValueError('%r names %d building types: %s' % (s, len(part), ', '.join(
            sorted({min(ns, key=len) for _, ns in part})[:12])))

    @staticmethod
    def _tile_args(w, player):
        """The tile job's arguments for world w (tiles.world_info) and player (from 1)."""
        import tiles
        return {'console_ref': tiles.CONSOLE_REF, 'terrain_ref': tiles.TERRAIN_REF, 'cursor_off': tiles.CURSOR_OFF,
                'fn': tiles.FN, 'leaders_va': tiles.LEADERS_VA, 'leader_bytes': tiles.LEADER_BYTES,
                'city_mark_off': tiles.LEAD_CITY_MARK, 'cities_va': tiles.CITIES_VA,
                'buildtypes_ref': tiles.BUILDTYPES_REF, 'find_scratch': tiles.OBJECTS_VA + 0x1FC,
                'tiles_x': w['tiles_x'], 'tiles_y': w['tiles_y'], 'who': player - 1}

    def _site_world(self, g, me):
        """(world, cities): tiles.world_info and every live city with its name, centre tile and radius (the tile
        job's list, tiles.cities_info)."""
        import tiles
        from paths import string_text
        r = tiles.Reader(g.read, g.base)
        w = tiles.world_info(r)
        if not w['wdata'] or not w['tmask'] or w['tiles_x'] <= 0:
            raise RuntimeError('there is no map yet (no match is loaded)')
        res = g.job('tile', dict(self._tile_args(w, me), tx=0, ty=0), 10000)
        ctx = g.ctx()
        return w, tiles.cities_info(r, res.get('cities'), lambda a: string_text(ctx, a, 60))

    def _site_masks(self, g, w, box):
        """mask_at(x, y) over the box; on In sight a tile the player has not explored counts as nothing (the trees
        and mountains a ranking counts would tell what lies under the fog)."""
        import tiles
        masks = tiles.mask_box(tiles.Reader(g.read, g.base), w, *box)
        if not self._filtered():
            return masks
        explored = self._explored_tiles(g, box)
        return lambda x, y: masks(x, y) if (x, y) in explored else 0

    def _explored_tiles(self, g, box):
        """The tiles of the box your player has explored (one sight job), as a set."""
        import tiles
        w = tiles.world_info(tiles.Reader(g.read, g.base))
        x0, y0 = max(0, box[0]), max(0, box[1])
        x1, y1 = min(w['tiles_x'] - 1, box[2]), min(w['tiles_y'] - 1, box[3])
        want = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
        _seen, explored, _now, _err = sight.check_all(g, self._me(g), [], want,
                                                      bounds=(w['tiles_x'], w['tiles_y']))
        return {t for t in want if explored.get(t)}

    @staticmethod
    def _pick_city(own, city):
        """Your city by its index (as tile and cities print it) or a part of its name; default your first city."""
        if not own:
            raise ValueError('you have no city')
        own = sorted(own, key=lambda c: c['index'])
        if city is None or str(city).strip() == '':
            return own[0]
        key = str(city).strip().lower()
        for c in own:
            if key.isdigit() and int(key) == c['index']:
                return c
        hits = [c for c in own if key in (c.get('name') or '').lower()]
        if len(hits) == 1 or (hits and (hits[0].get('name') or '').lower() == key):
            return hits[0]
        raise ValueError('no city of yours %s %r (yours: %s)' % (
            'matches' if hits else 'named', city, ', '.join('%d %s' % (c['index'], c.get('name') or '?') for c in own)))

    def op_sites(self, type, city=None, x=None, y=None, max=5):
        """Where a building of yours can stand near one of your cities (or near tile x, y): every tile in the city's
        radius asked with the placement ghost's own check (BuildTypeData::blocked_site, one job), the free ones ranked:
        camps and mills by the trees near, mines and smelters by the mountains near, the rest nearest the centre.
        On In sight unexplored tiles never pass (the check answers BLOCKED_UNSEEN for them)."""
        import tiles
        g = self._game()
        if not g.rpc.status().get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        limit = int(max) if max else 5
        if limit < 1:
            raise ValueError('sites: max is 1 or more')
        w, cities = self._site_world(g, me)
        btype = self.build_type_index(g, type)
        tname = self.type_name(g, btype) or str(type)
        if x is not None and y is not None:
            centre, radius = (int(x), int(y)), tiles.NEAR_RADIUS
            where = 'near tile (%d, %d)' % centre
            c = None
        else:
            c = self._pick_city([c for c in cities if c['who'] == me - 1], city)
            centre, radius = (c['tx'], c['ty']), c['radius']
            where = 'in %s (city %d, centre (%d, %d), radius %d)' % (c.get('name') or '?', c['index'], c['tx'],
                                                                     c['ty'], radius)
        cands = tiles.site_candidates(centre[0], centre[1], radius, (w['tiles_x'], w['tiles_y']))
        res = g.job('sites', dict(self._tile_args(w, me), build=btype, tiles=[list(t) for t in cands]), 30000)
        codes = res.get('codes') or []
        free = [t for t, code in zip(cands, codes) if code == 0]
        kind = tiles.site_kind(tname)
        box = (centre[0] - radius - tiles.NEAR_COUNT, centre[1] - radius - tiles.NEAR_COUNT,
               centre[0] + radius + tiles.NEAR_COUNT, centre[1] + radius + tiles.NEAR_COUNT)
        ranked = tiles.rank_sites(free, kind, self._site_masks(g, w, box) if kind != 'centre' else (lambda i, j: 0),
                                  centre)[:limit] if free else []
        lines = ['%s %s: %d free spot(s) of %d tiles' % (tname, where, len(free), len(cands))]
        if not ranked:
            why = {}
            for code in codes:
                if code:
                    why[tiles.blocked_name(code)] = why.get(tiles.blocked_name(code), 0) + 1
            lines.append('  no room: ' + ', '.join('%s %d' % kv for kv in sorted(why.items(), key=lambda kv: -kv[1])[:4]))
        word = {'forest': 'trees', 'mountain': 'mountain tiles'}.get(kind)
        for s in ranked:
            lines.append('  (%d, %d): %d from the centre%s' % (s['tile'] + (s['dist'],) + (
                ', %d %s within %d' % (s['near'], word, tiles.NEAR_COUNT) if word else '',)))
        if ranked:
            lines.append('  build with: order build --type "%s" %d %d --ids CITIZENS%s' % (
                tname, ranked[0]['tile'][0], ranked[0]['tile'][1],
                ' (or order build --type "%s" --city %d --ids CITIZENS)' % (tname, c['index']) if c else ''))
        return {'sites': [{'tile': list(s['tile']), 'dist': s['dist'], 'near': s['near']} for s in ranked],
                'city': {k: c[k] for k in ('index', 'name', 'tx', 'ty', 'radius')} if c else None,
                'free': len(free), 'tiles': len(cands), 'lines': lines}

    def _city_buildings(self, g, me):
        """Your buildings with their city (BuildData::city) and type index."""
        return self._own_buildings(g, me)

    def _citizen_ids(self, g, me):
        """Your Citizens' ids (types 0x32, 0x33, the Citizen line; Scholars are not Citizens)."""
        import events
        return [u['id'] for u in self._units_of(g, me)
                if events.CITIZEN_FIRST <= u.get('type_index', -1) <= events.CITIZEN_LAST]

    def op_cities(self):
        """Each of your cities: what stands in it, and what it can still have, one of each building: the types your
        Citizens' build menu offers now (the game's own menu, pages build and military) that the city has none of,
        each with the nearest free spot to its centre (the placement check), or no room. Wonders and buildings not
        available yet are listed apart. Build one with order build --type X --city N."""
        import cityplan
        import tiles
        g = self._game()
        if not g.rpc.status().get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        citizens = self._citizen_ids(g, me)
        if not citizens:
            raise ValueError('cities: you have no Citizen, so the build menu cannot be read')
        groups = [{'ids': citizens[:1], 'buildings': False}]
        menu = {}
        for page in (0, 1, cityplan.WONDER_PAGE):
            res = self._options_job(g, me, groups, 1, page)
            menu[page] = ((res.get('groups') or [{}])[0]).get('entries') or []
        offer = cityplan.offered(menu, lambda t: self._button_name(g, t))
        w, cities = self._site_world(g, me)
        own = sorted([c for c in cities if c['who'] == me - 1], key=lambda c: c['index'])
        blds = self._city_buildings(g, me)
        lines, data = [], []
        for c in own:
            plan = cityplan.city_plan(c, blds, offer)
            first = {}
            cands = tiles.site_candidates(c['tx'], c['ty'], c['radius'], (w['tiles_x'], w['tiles_y']))
            # camps, mills, mines, smelters: ranked as sites ranks them (the trees or mountains near), else the
            # nearest free tile to the centre (one job for all of them)
            ranked = [m for m in plan['missing'] if tiles.site_kind(m['name']) != 'centre']
            plain = [m for m in plan['missing'] if m not in ranked]
            if plain:
                res = g.job('sites', dict(self._tile_args(w, me), builds=[m['type'] for m in plain],
                                          first_only=True, tiles=[list(t) for t in cands]), 30000)
                first = res.get('first') or {}
            for m in ranked:
                res = g.job('sites', dict(self._tile_args(w, me), build=m['type'], tiles=[list(t) for t in cands]),
                            30000)
                free = [t for t, code in zip(cands, res.get('codes') or []) if code == 0]
                if free:
                    r = c['radius'] + tiles.NEAR_COUNT
                    masks = self._site_masks(g, w, (c['tx'] - r, c['ty'] - r, c['tx'] + r, c['ty'] + r))
                    best = tiles.rank_sites(free, tiles.site_kind(m['name']), masks, (c['tx'], c['ty']))[0]
                    first[str(m['type'])] = list(best['tile'])
            missing = [dict(m, spot=list(first[str(m['type'])]) if first.get(str(m['type'])) else None)
                       for m in plan['missing']]
            lines.append('%s (city %d) at (%d, %d), radius %d' % (c.get('name') or '?', c['index'], c['tx'], c['ty'],
                                                                  c['radius']))
            lines.append('  has: ' + (cityplan.has_text(plan['has']) or 'nothing'))
            if missing:
                lines.append('  missing (build with order build --type X --city %d --ids CITIZENS):' % c['index'])
                for m in missing:
                    lines.append('    %s' % ('%s at (%d, %d)' % ((m['name'],) + tuple(m['spot'])) if m['spot'] else
                                             '%s: no room' % m['name']))
            else:
                lines.append('  missing: nothing it can have now')
            if plan['not_yet']:
                lines.append('  not yet: ' + ', '.join(plan['not_yet']))
            data.append({'index': c['index'], 'name': c.get('name'), 'tile': [c['tx'], c['ty']],
                         'radius': c['radius'], 'has': plan['has'], 'missing': missing, 'not_yet': plan['not_yet']})
        can, later = cityplan.wonders(offer)
        if can:
            lines.append('Wonders you can build: ' + ', '.join(can))
        if not own:
            lines.append('you have no city')
        return {'cities': data, 'wonders': can, 'wonders_later': later, 'lines': lines}

    def _placement(self, g, btype, x, y, player):
        """(code, BlockIndex name) of building type btype at tile (x, y) for player (from 1): the placement ghost's
        own check (BuildTypeData::blocked_site, through the tile job). 0 = it can stand there."""
        import tiles
        w = tiles.world_info(tiles.Reader(g.read, g.base))
        args = dict(self._tile_args(w, player), tx=int(x), ty=int(y), build=int(btype))
        res = g.job('tile', args, 10000)
        code = res.get('blocked')
        if code is None:
            raise RuntimeError('the placement check gave no answer')
        return code, tiles.blocked_name(code)

    def op_tile(self, x=None, y=None, px=None, py=None, build=None, who=None):
        """What is on one map tile, from the game's own grids: terrain (land class, water), the territory owner,
        the city it belongs to, the objects covering it, free or not, and with build= whether that building could
        be placed there for who (default you) and the game's reason when not (BuildTypeData::blocked_site, the
        placement ghost's check). The tile: x, y in tiles; or px, py in game client pixels through the game's
        own mouse picking; default the virtual cursor. On In sight only what the player could know: an unexplored
        tile says so and nothing else; others' objects only in sight now (sight.py); the build check for your
        own player only. On Engine the whole tile, the lines In sight would hide marked [engine]."""
        import tiles
        from paths import string_text
        g = self._game()
        ctx = g.ctx()
        if (x is None) != (y is None) or (px is None) != (py is None):
            raise ValueError('give both x and y (tiles) or both px and py (pixels)')
        r = tiles.Reader(g.read, g.base)
        w = tiles.world_info(r)
        if not w['wdata'] or not w['tmask'] or w['tiles_x'] <= 0:
            raise RuntimeError('there is no map yet (no match is loaded)')
        me = self._me(g)
        player = int(who) if who is not None else me
        filtered = self._filtered()
        if filtered and player != me:
            # the placement check for another seat tells what that seat has explored (BLOCKED_UNSEEN)
            raise ValueError('with Matrix Vision off a build check is for your own player only (leave out who)')
        args = self._tile_args(w, player)
        if x is not None:
            args.update(tx=int(x), ty=int(y))
            source = None
        elif px is not None:
            args.update(px=int(px), py=int(py))
            source = 'under pixel (%d, %d)' % (int(px), int(py))
        else:
            args['cursor'] = True
            source = 'under the virtual cursor'
        btype = None
        if build is not None:
            btype = self.build_type_index(g, build)
            args['build'] = btype
        res = g.job('tile', args, 10000)
        if x is not None:
            tx, ty = int(x), int(y)
        else:
            tx, ty = tiles.tile_of(res['wx']), tiles.tile_of(res['wy'])
            if res.get('from_game_cursor'):
                source = "under the game's own cursor (its last mouse move; no virtual cursor in this run)"
            elif source == 'under the virtual cursor':
                source = 'under the virtual cursor (%d, %d)' % (res['px'], res['py'])
        names = {}
        for p in (self.players(g) or []):
            names[p['player']] = p.get('name') or p.get('nation')
        cache = {}

        def type_name(ptype):
            if ptype not in cache:
                try:
                    cache[ptype] = (string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME)
                                    or '?')
                except Exception:
                    cache[ptype] = '?'
            return cache[ptype]
        info = tiles.read_tile(r, tx, ty, type_name, lambda a: string_text(ctx, a, 60), res.get('cities'))
        placement = None
        if btype is not None:
            placement = {'type': self.type_name(g, btype) or 'type 0x%X' % btype, 'type_index': btype,
                         'who': player - 1, 'code': res['blocked'], 'reason': tiles.blocked_name(res['blocked'])}
            info['placement'] = placement
        if res.get('px') is not None:
            info['world'] = [res['wx'], res['wy']]
            info['pixel'] = [res['px'], res['py']]
        if res.get('game_cursor'):
            info['game_cursor'] = res['game_cursor']
        cursor = []
        if info.get('game_cursor') and info.get('pixel'):
            cursor.append("the game's own cursor tile (its last mouse move): (%d, %d)" % tuple(info['game_cursor']))
        # what the player could know of it (one sight job): the tile explored, others' objects seen, the city
        # centres and the goods' tiles explored
        mine = me - 1
        others = [(o['who'] + 1, o['id']) for o in info['objects'] if o['kind'] != 'goods' and o['who'] != mine]
        want = [(tx, ty)] + [(c['tx'], c['ty']) for c in (info['city'], info['nearest_city']) if c] + \
            [(int(o['x']), int(o['y'])) for o in info['objects'] if o['kind'] == 'goods']
        seen, explored, now, err = sight.check_all(g, me, others, want, bounds=tuple(info['map_tiles']))
        view = tiles.insight_view(info, mine, lambda o: seen.get((o['who'] + 1, o['id']), False),
                                  lambda t: explored.get(tuple(t), False), lambda t: now.get(tuple(t), False))
        if view is None:
            head = 'tile (%d, %d)%s' % (tx, ty, ' ' + source if source else '')
            shown = [head + (': unexplored' if not err else
                             ': not shown, the sight could not be read (%s)' % err)]
        else:
            shown = tiles.lines_for(view, names, view.get('placement'), source) + cursor
        if filtered:
            if view is None:
                return {'tile': [tx, ty], 'explored': False, 'lines': shown}
            return dict(view, explored=True, lines=shown)
        lines = sight.mark(tiles.lines_for(info, names, placement, source) + cursor, shown)
        if err:
            lines.append('(the sight could not be read (%s): every line is marked)' % err)
        return dict(info, explored=view is not None, lines=lines)

    def op_army(self, order, x, y, ids=None, who=None, type=None, idle=False):
        """Your units to tile (x, y): move, attack-to or patrol as the game's own player commands (a short form of
        order: Play-by-Wire, solo and online, the run not altered; solo the camera then follows them). ids: these unit ids
        (default every military unit of yours; who = your own seat is the same). who (another seat's units) and
        explore have no player command: they
        go through the game's script functions (unit_*_order), only on Play-by-Wire (on In sight your own units
        only) and in single player, and mark the run altered."""
        import units
        o = str(order).lower()
        if o not in units.ORDERS:
            raise ValueError('order is one of %s' % ', '.join(units.ORDERS))
        if who is not None:
            try:
                seat = int(who)
            except (ValueError, TypeError):
                raise ValueError('who is a player number, not %r' % (who,))
            try:
                mine = self._me(self._game())
            except Exception:
                mine = None         # your player unknown: the script path decides (and refuses on In sight)
            if seat == mine:
                who = None          # your own seat: the player commands (the run not altered), as without who
        if who is None and o != 'explore':
            verb = {'move': 'move', 'attack-to': 'attack', 'patrol': 'patrol'}[o]
            if not ids or type or idle:
                import orders
                g = self._game()
                me = self._me(g)
                pool = self._units_of(g, me)
                if ids:
                    rs = orders.refs(self._expand_ids(g, ids), me)
                    foreign = ['%d:%d' % r for r in rs if r[0] != me]
                    if foreign:
                        raise ValueError('not your unit: %s (army orders only your own units)' % ', '.join(foreign))
                    want = {oid for _w, oid in rs}
                    pool = [u for u in pool if u['id'] in want]
                elif not type:
                    pool = [u for u in pool if u['military']]
                if type:
                    key = str(type).strip().lower()
                    pool = [u for u in pool if key in str(u.get('type', '')).lower()]
                if idle:
                    flags = self._idle_flags(g, me, [u['id'] for u in pool])
                    pool = [u for u in pool if flags.get(u['id'])]
                ids = [u['id'] for u in pool]
                if not ids:
                    if type or idle:
                        raise RuntimeError('no units of yours match%s%s' % (' type %r' % type if type else '',
                                                                           ' and idle' if idle else ''))
                    raise RuntimeError('player %d has no military units to order' % me)
            return self.op_order(verb, ids=ids, x=x, y=y)
        return self._army_script(o, x, y, ids, who)

    def _army_script(self, order, x, y, ids=None, who=None):
        """army through the script functions (unit_move_order & co.): another seat's units, or explore."""
        import units
        fn = units.ORDERS[order]
        g = self._game()
        if g.rpc.status().get('mp'):
            raise RuntimeError('refused: this is a multiplayer game (script orders run on this machine only)')
        me = self._me(g) if who is None else int(who)
        if self._limited():
            # In sight: script orders for your own units only (they act, so the tiles need not be explored)
            import sightlimits
            mine = self._limit_me(g, 'army')
            if me != mine:
                raise RuntimeError(sightlimits.refusal('army', "ordering another seat's units is refused; your "
                                                       'player is %d' % mine))
        if ids:
            pick = [int(i) for i in (ids if isinstance(ids, (list, tuple)) else str(ids).replace(',', ' ').split())]
        else:
            pick = [u['id'] for u in self._units_of(g, me) if u['military']]
        if not pick:
            raise RuntimeError('player %d has no military units to order' % me)
        done, failed = 0, []
        self._tl.orders_checked = True          # each call is fn(your player, a unit id, x, y): yours by its player
        try:
            for uid in pick:
                try:
                    self.op_eval('%s(%d, %d, %d, %d)' % (fn, me, uid, int(x), int(y)), allow_sim=True)
                    done += 1
                except Exception as e:
                    failed.append('%d (%s)' % (uid, e))
        finally:
            self._tl.orders_checked = False
        lines = ['%s to tile (%d, %d) by script: %d unit(s) ordered (the run is marked altered)%s' % (
            order, int(x), int(y), done, '; failed: ' + ', '.join(failed[:5]) if failed else '')]
        if done and order != 'explore' and getattr(self, '_follow_auto', True):
            # what was just sent is where the action is: the camera follows these units (camera --follow off); not
            # a scout sent exploring, which the person does not want followed around the map
            self._set_follow(me, pick)
            lines.append('the camera follows them (every %g s; "camera --follow off" stops it)' % FOLLOW_S)
        return {'ordered': done, 'failed': failed, 'lines': lines}

    # -- orders: the game's own player commands (orders.py, hooks/orders.js) --------------------------------------
    def _order_world(self, g, me, insight):
        import orders
        return orders.GameWorld(self, g, me, insight)

    def _type_count(self, g):
        """How many types the game has (types+0x08, the count of the TypeIndex list); 0 when unreadable."""
        import orders
        try:
            return struct.unpack('<i', g.read(orders.TYPES_REF - 0xC - 0x400000 + g.base, 4))[0]
        except Exception:
            return 0

    def order_type_index(self, g, name, kind):
        """A unit, building or tech type's index from its shown or internal name, or a number (TypeIndex)."""
        import orders
        ranges = {'unit': (orders.UNIT_FIRST, orders.UNIT_LAST), 'building': (orders.BUILD_FIRST, orders.BUILD_LAST)}
        s = str(name).strip()
        if kind == 'tech':
            count = self._type_count(g)
            lo, hi = orders.BUILD_LAST + 1, max(orders.BUILD_LAST + 1, min(count, 2000) - 1)
        else:
            lo, hi = ranges[kind]
        if re.fullmatch(r'(0x[0-9a-fA-F]+|\d+)', s):
            i = int(s, 0)
            if not lo <= i <= hi:
                raise ValueError('type %s is not a %s type (0x%X..0x%X)' % (s, kind, lo, hi))
            return i
        want = s.lower()
        exact, part = [], []
        for i in range(lo, hi + 1):
            names = {n for n in (self.type_name(g, i, shown=True), self.type_name(g, i, shown=False)) if n}
            if any(n.lower() == want for n in names):
                exact.append(i)
            elif any(want in n.lower() for n in names):
                part.append((i, names))
        if exact:
            return exact[0]
        if kind == 'tech':
            shown = self._tech_by_shown(g, s, lo, hi)
            if shown is not None:
                return shown
        if len(part) == 1:
            return part[0][0]
        if not part:
            raise ValueError('no %s type named %r' % (kind, s))
        raise ValueError('%r names %d %s types: %s' % (s, len(part), kind, ', '.join(
            sorted({min(ns, key=len) for _, ns in part})[:12])))

    def _order_reads(self, g, me, jobs, before=None):
        """What the engine did with the orders, by pure reads (no game function): for units the order list
        (UnitData +0xC8 OrderList: +0xD8 length, +0xDC head_node; the node's +0x8 UnitOrder *, its class by its
        vtable); for buildings the queue count (BuildData::queued, +0x82). before: {id: queued} read before."""
        import units
        from common import to_live, to_va
        leader = me - 1
        try:
            objs = struct.unpack('<I', g.read(to_live(units.OBJECTS_REF, g.base), 4))[0]
            arr = struct.unpack('<I', g.read(objs + 0x14 + 0x1C * leader, 4))[0]
        except Exception:
            return []
        out = []
        for job in jobs:
            ids = job.get('sent') or ([job['object']] if job.get('object') is not None else job['ids'])
            for oid in ids:
                try:
                    p = struct.unpack('<I', g.read(arr + 4 * oid, 4))[0]
                    if job['kind'] == 'building':
                        q = g.read(p + 0x82, 1)[0] if p else None
                        out.append({'id': oid, 'queued_before': (before or {}).get(oid), 'queued': q})
                        continue
                    n, head = struct.unpack('<iI', g.read(p + 0xD8, 8))
                    first = order = None
                    if n > 0 and head:
                        order = struct.unpack('<I', g.read(head + 8, 4))[0]
                        vt = struct.unpack('<I', g.read(order, 4))[0] if order else 0
                        first = self.sym.vtable_class(to_va(vt, g.base)) if vt else None
                    rec = {'id': oid, 'orders': max(n, 0), 'first': first, 'ptr': order}
                    if before is not None and job['kind'] == 'unit':
                        rec['was'] = before.get(oid)        # the same read before the command (took_order)
                    out.append(rec)
                except Exception:
                    continue
        return out

    def op_order(self, verb, ids=None, x=None, y=None, target=None, type=None, count=1, stance=None, slot=None,
                 queue=False, siege=False, button=None, on=False, off=False, city=None, angle=None, name=None):
        """One order as the game's own player command (CommandManager::issue_*, the same bytes a click sends), on the
        game thread, without the selection, the camera or the interface mode (solo, a move, attack or patrol of
        military units then starts the camera follow: _follow_order). ids: your units or buildings (as units
        prints them; PLAYER:ID for another's, which is refused). target: an id of yours or PLAYER:ID. x, y: a tile.
        type: a unit, building or tech name. Refused in one line, before anything is sent, when a player could not
        give it. Online it waits for the turn the command lands in. The run is not marked altered."""
        import orders
        g = self._game()
        st = g.rpc.status()
        if not st.get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        group = self._one_group(ids)                 # an order to one @NAME: the group's last order
        ids = self._expand_ids(g, ids)
        insight = getattr(self, 'sight', 'insight') != 'engine'      # fail closed: unknown counts as In sight
        world = self._order_world(g, me, insight)
        args = {'ids': ids, 'x': x, 'y': y, 'target': target, 'type': type, 'count': count, 'stance': stance,
                'slot': slot, 'queue': queue, 'siege': siege, 'on': on, 'off': off, 'angle': angle}
        pre, stock0 = [], None
        if str(verb or '').strip().lower() in ('signal', 'rename'):          # diplomacy.ORDER_VERBS: leader commands
            return self._leader_order(g, st, me, str(verb).strip().lower(), args, world, name)
        if str(verb or '').strip().lower() == 'build' and city is not None and x is None and y is None:
            spot = self.op_sites(type, city=city, max=1)
            if not spot['sites']:
                raise ValueError('build %s: %s' % (type, '; '.join(spot['lines'])))
            args['x'], args['y'] = spot['sites'][0]['tile']
            pre.append('site (%d, %d) from sites (%s)' % (args['x'], args['y'], spot['lines'][0]))
        if str(verb or '').strip().lower() == 'use':
            jobs, pre = self._plan_use(g, me, args, world, button, on, off)
            if not jobs:
                return {'sent': [], 'commands': 0, 'verb': 'use', 'lines': pre}
            stock0 = self._stock(g, me) if jobs[0]['verb'] in ('buy', 'sell') else None
        else:
            jobs = orders.plan(verb, me, args, world)
        # the ground before the move: an order whose straight way crosses an enemy defence's reach is sent with a
        # WARNING line (docs/board.md, 4), never refused
        warn = self._board_warning(g, me, jobs[0]['verb'], ids, args['x'], args['y'], target) if jobs else None
        t0 = time.time()
        before = {}
        # jobs with a 'read' are judged by that field (orders.state_outcome); 'noread' ones (the second command of a
        # pair, a building's recall) by nothing; the rest by their order lists or queue counts
        plain = [j for j in jobs if not j.get('read') and not j.get('noread')]
        if plain and plain[0]['kind'] == 'building' and plain[0]['verb'] in ('train', 'research', 'unqueue'):
            before = {r['id']: r['queued'] for r in self._order_reads(g, me, plain)}
        elif plain and plain[0]['kind'] == 'unit' and plain[0]['verb'] not in orders.NOT_READ_BACK:
            # each unit's order list before: after the turn, a unit still on the same first order did not take it
            # (a build the game dropped read as "1 of 4 have an order now (GatherOrder 1)" before)
            before = {r['id']: {'orders': r.get('orders'), 'ptr': r.get('ptr'), 'first': r.get('first')}
                      for r in self._order_reads(g, me, plain)}
        state0 = self._state_reads(world, jobs)
        tname = world.type_name(jobs[0]['type']) if jobs[0]['type'] is not None else None
        if jobs[0]['verb'] == 'research' and jobs[0]['type'] is not None:
            tname = self.tech_label(g, jobs[0]['type'], me - 1) or tname     # as the player sees it now
        lines, results = list(pre), []
        for job in jobs:
            lines += list(job.get('notes') or [])
        for job in jobs:
            end = time.time() + orders.RETRY_S
            while True:
                res = g.job(orders.JOB, orders.job_args(job, me - 1, st.get('mp')), orders.JOB_MS)
                if res.get('refused') != 'package_full' or time.time() >= end:
                    break
                time.sleep(0.03)                # the package empties at the turn: the next pass solo
            job['sent'] = res.get('sent') or []
            if not res.get('accepted'):
                full = [c['target'] for c in job['checks'] if c['check'] == 'full']
                obj = full[0] if full else job['object']
                if obj is None and job.get('target'):
                    obj = 'building %d' % job['target'][1]
                why = orders.refusal(res.get('refused') or 'not_accepted', tname, obj,
                                     res)
                if res.get('refused') == 'researched':
                    why += self.tech_next(g, job['type'], me - 1)
                if job.get('independent'):          # order use on several buildings: each on its own
                    lines.append('#%s: %s' % (' '.join(str(i) for i in job['ids'] or [job['object']]), why))
                    continue
                if not results:
                    raise RuntimeError(why)
                lines.append('%s (the rest was sent: %d of %d commands)' % (why, len(results), len(jobs)))
                break
            results.append((job, res))
            lines.append(orders.sent_line(job, res, tname))
        if not results:
            raise RuntimeError('; '.join(lines[len(pre):]) or 'nothing was sent')
        g.info['played'] = True        # run.json: this run received player commands (not "altered")
        frame = results[0][1].get('frame')
        wait = None
        if st.get('mp'):
            wait = self._order_wait(g, results[-1][1].get('frame') or st.get('frame') or 0)
        else:
            self._settle(g)            # solo: the package runs in this pass's CommandManager::process_turn
        sent_plain = [j for j, _r in results if not j.get('read') and not j.get('noread')]
        outs = []
        if sent_plain:
            outs.append(orders.outcome_line(sent_plain[0]['verb'], self._order_reads(g, me, sent_plain, before)))
        outs += self._state_outcomes(world, [j for j, _r in results], state0)
        if not outs:
            outs.append('the engine: sent (%s is not read back)' % jobs[0]['verb'])
        outcome = '; '.join(outs).replace('; the engine: ', '; ')
        if ': nothing' in outcome:
            # the package's verdict, so a live failure tells "sent and dropped by the game" from "never sent"
            outcome += ' [package: %s]' % ', '.join('%s, grew %s bytes' % (
                'accepted' if r.get('accepted') else r.get('refused'), r.get('grew')) for _j, r in results)
        if jobs[0]['verb'] in ('buy', 'sell'):
            outcome = 'the engine: ' + orders.stock_change(stock0, self._stock(g, me))
        elif jobs[0]['verb'] == 'endless':
            now = self._endless_states(g, me, [i for j, _r in results for i in j['ids']])
            outcome = 'the engine: endless queue now %s' % ', '.join(
                '#%d %s' % (i, 'on' if v else 'off' if v is not None else '?') for i, v in now.items())
        if group:
            self._group_orders_of(g)[group] = {'verb': jobs[0]['verb'], 'x': args['x'], 'y': args['y'],
                                               'target': target, 'frame': frame}
        follow = None if ': nothing' in outcome else self._follow_order(g, st, me, jobs[0]['verb'], ids)
        lines.append(outcome + ('; ' + follow if follow else ''))
        if warn:
            lines.append(warn)
        if self._board_live(st):
            self._board_kick()            # scan the ground the units now move on
        if jobs[0]['verb'] == 'train':
            cap = self._cap_line(g, me)
            if cap:
                lines.append(cap)
        if st.get('paused'):
            lines.append('  (the game is paused: the command ran; the units act after resume)')
        if wait:
            lines.append('  order wait: the match did not move in %.1f s (waiting on another player?)' % (
                wait['ms'] / 1000.0) if wait['stalled'] else
                '  order wait: ran %d of %d frames (two turns) in %d ms' % (wait['ran'], wait['frames'], wait['ms']))
        sent = [i for _j, r in results for i in (r.get('sent') or [])]
        # grew: bytes each command added to the package (group 3 + 2n, or 3 for a repeat, + the command): the live
        # check of the layout (docs/research/orders.md, Live probes)
        result = {'sent': sent, 'frame': frame, 'commands': len(results), 'verb': jobs[0]['verb'],
                  'grew': [r.get('grew') for _j, r in results]}
        if wait:
            result['order_wait'] = wait
        self._record('order', dict(args, verb=verb), dict(result, lines=lines[:3]), t0, frame)
        return dict(result, lines=lines)

    def _follow_order(self, g, st, me, verb, ids):
        """After an order that sends units somewhere (FOLLOW_VERBS): the camera follows the military units among
        them (not the scout line), for the person watching. Not online (camera is refused there), not after
        camera --follow off. -> the line to add, or None."""
        if verb not in FOLLOW_VERBS or st.get('mp') or not getattr(self, '_follow_auto', True):
            return None
        try:
            words = ids if isinstance(ids, (list, tuple)) else str(ids or '').replace(',', ' ').split()
            want = set()
            for w in words:
                who, _, oid = str(w).rpartition(':')            # PLAYER:ID: yours only
                if not who or int(who) == me:
                    want.add(int(oid))
            pick = [u['id'] for u in self._units_of(g, me)
                    if u['id'] in want and u['military'] and u.get('type') not in SCOUT_TYPES]
        except Exception:
            return None
        if not pick:
            return None
        self._set_follow(me, pick)
        return 'the camera follows them (every %g s; "camera --follow off" stops it)' % FOLLOW_S

    @staticmethod
    def _state_reads(world, jobs):
        """{(read, id): value} for the jobs with a 'read' (orders.STATE_READS), by GameWorld.state (pure reads)."""
        out = {}
        for job in jobs:
            name = job.get('read')
            if name:
                for oid in job['ids'] or [job['object']]:
                    out[(name, oid)] = world.state(name, oid)
        return out

    @staticmethod
    def _state_outcomes(world, jobs, before):
        """One line per read kind, from the reads before and after (orders.state_outcome)."""
        groups = {}
        for job in jobs:
            name = job.get('read')
            if name:
                g = groups.setdefault(name, {'want': job.get('want'), 'rows': []})
                for oid in job['ids'] or [job['object']]:
                    g['rows'].append({'id': oid, 'before': before.get((name, oid)), 'after': world.state(name, oid)})
        import orders
        return [orders.state_outcome(name, g['rows'], g['want']) for name, g in groups.items()]

    def _plan_use(self, g, me, args, world, button, on, off):
        """order use: the buttons `options` reads now for these ids, the one the name matches, and the jobs that press
        it (orders.plan_use). -> (jobs, lines said before sending). Several buildings: one job each (a refusal for one
        does not stop the others); a Market trade once for the player; the endless queue only where it differs."""
        import orders
        text = buttons.norm(button or '')
        if not text:
            raise ValueError('order use: name the button, as options prints it (order use IDS "<name>")')
        if on and off:
            raise ValueError('order use: --on or --off, not both')
        groups = self._option_groups(g, me, args.get('ids'))
        res = self._options_job(g, me, groups)
        jobs, pre = [], []
        if text in ('endless', 'endless queue', 'infinite', 'infinite queue'):
            if not (on or off):
                raise ValueError('order use endless: say --on or --off (the command toggles, so the state is asked '
                                 'first)')
            want = bool(on)
            for grp in res.get('groups') or []:
                bid = grp['ids'][0]
                if not groups[0]['buildings'] or grp.get('endless') is None:
                    pre.append('#%d: no endless queue (it queues nothing)' % bid)
                elif grp['endless'] == want:
                    pre.append('#%d: endless queue already %s' % (bid, 'on' if want else 'off'))
                elif want and not grp.get('queued'):
                    # BuildData::can_infinite: a training building with a unit in its queue (docs/research/buttons.md)
                    pre.append('#%d: the endless queue needs a unit in its queue: train one first, then turn it on'
                               % bid)
                else:
                    extra = buttons.endless_extra_line(bid, grp.get('queued'), want)
                    if extra:
                        pre.append(extra)
                    for j in orders.plan_endless(me, dict(args, ids=str(bid)), world, want):
                        jobs.append(dict(j, independent=True))
            if not jobs and len(groups) == 1 and 'needs a unit' in pre[-1]:
                raise ValueError(pre[-1])
            return jobs, pre
        market_done = False
        found = []
        for grp in res.get('groups') or []:
            named = self._named_buttons(g, grp.get('entries') or [])
            e, cands = buttons.match(text, named)
            if e is None:
                ids = ' '.join(str(i) for i in grp['ids'][:12])
                if len(groups) == 1:
                    raise ValueError('order use: no button %r on %s; %s: %s' % (
                        button, ids, 'did you mean' if cands else 'its buttons', '; '.join(cands[:12]) or 'none'))
                pre.append('#%s: no button %r (%s)' % (ids, button, '; '.join(cands[:6]) or 'no buttons'))
                continue
            found.append(e)
            if e['code'] in buttons.BUY_CODES | buttons.SELL_CODES:
                if market_done:
                    continue
                market_done = True
            gargs = dict(args, ids=' '.join(str(i) for i in grp['ids']))
            try:
                for j in orders.plan_use(e, me, gargs, world):
                    jobs.append(dict(j, independent=len(groups) > 1))
            except ValueError as ex:
                if len(groups) == 1:
                    raise
                pre.append('#%s: %s' % (grp['ids'][0], ex))
        if not jobs and not found:
            raise ValueError('order use: no button %r on any of them' % button)
        if not jobs:
            raise ValueError('; '.join(pre))
        return jobs, pre

    # -- battle diplomacy and the leader commands (diplomacy.py; docs/research/wire-diplomacy.md) --------------------
    def _diplo_snapshot(self, g):
        """diplomacy.snapshot from the running game (pure reads)."""
        import diplomacy

        class Mem:
            def va(self, v, n):
                return g.read(v - 0x400000 + g.base, n)

            def at(self, a, n):
                return g.read(a, n)
        slot, who = self._seat(g)
        return diplomacy.snapshot(Mem(), who, slot)

    def _diplo_send(self, g, st, me, p, allied=False):
        """The 'diplo' job for a plan, retried while the package is full -> the job's result; raises the one-line
        refusal. me: your player (from 1)."""
        import diplomacy
        import gametext
        strings = None
        if any(c['kind'] == 'rename' for c in p['calls']):
            strings = {k: g.sym.addr(gametext.SYMBOLS[k]) for k in diplomacy.STRING_SYMBOLS}
        end = time.time() + 3.0
        while True:
            res = g.job(diplomacy.JOB, diplomacy.job_args(p, me - 1, st.get('mp'), strings, allied),
                        diplomacy.JOB_MS) or {}
            if res.get('refused') != 'package_full' or time.time() >= end:
                break
            time.sleep(0.03)                    # the package empties at the turn: the next pass solo
        if not res.get('ok'):
            raise RuntimeError(diplomacy.refusal(res.get('refused') or 'not_sent', res))
        g.info['played'] = True                 # run.json: player commands, not "altered"
        return res

    def _diplo_wait(self, g, st, res):
        """Let the command run: online the turn it lands in, solo this pass's process_turn. -> the wait or None."""
        if st.get('mp'):
            return self._order_wait(g, res.get('frame') or st.get('frame') or 0)
        self._settle(g)
        return None

    def op_diplomacy(self, verb=None, player=None, peace=False, alliance=False, give=None, ask=None, attack=None,
                     why=None):
        """Battle diplomacy without the mouse. No verb (or show): what your Diplomacy panel shows: each player's stance
        with you, the deals on the table (who proposes what), with Matrix Vision on also the other players'
        stances. Verbs, each the game's own player command (the bytes the panel sends; never its pop-up): war P,
        cancel-alliance P, propose P [peace | alliance] [give 'food=100 ...'] [ask 'wealth=50 ...'] [attack 'Q ...'] (its
        terms, then Propose; gifts alone run at once), accept P, reject P, withdraw P. Refused in one line when the
        player could not do it. The reply says what was sent and, after the turn ran, what the engine did. help P /
        refuse P answer a RON Revived ally request on the mod's panel and need why, the reason (_ally_answer)."""
        import diplomacy
        g = self._game()
        st = g.rpc.status()
        if not st.get('playing'):
            raise RuntimeError('no match is playing')
        insight = getattr(self, 'sight', 'insight') != 'engine'      # fail closed: unknown counts as In sight
        snap = self._diplo_snapshot(g)
        v = str(verb or 'show').strip().lower()
        if v == 'show':
            try:
                names = {r['player']: r for r in self.players(g, shared=True, calls=False) or []}
            except Exception:
                names = {}
            from sight import ENGINE
            return {'lines': diplomacy.describe(snap, names, insight, ENGINE) + self.ally_lines(snap.get('frame'))}
        if v in ('help', 'refuse'):
            return self._ally_answer(v, player, st, why)
        args = {'player': player, 'peace': peace, 'alliance': alliance, 'give': give, 'ask': ask, 'attack': attack}
        p = diplomacy.plan(v, snap, args, insight)
        me = snap['me'] + 1
        t0 = time.time()
        stock0 = snap.get('stock')
        res = self._diplo_send(g, st, me, p, p.get('allied'))
        lines = [diplomacy.sent_line(p, res)]
        wait = self._diplo_wait(g, st, res)
        after = self._diplo_snapshot(g)
        lines.append(diplomacy.outcome(p['verb'], snap, after, p['whom']))
        if p['verb'] in ('propose', 'accept'):
            import orders
            moved = orders.stock_change(stock0, after.get('stock'))
            if not moved.startswith('nothing'):
                lines.append('  your treasury: ' + moved)
        if st.get('paused'):
            lines.append('  (the game is paused: the command waits for the next turn)')
        if wait and wait.get('stalled'):
            lines.append('  order wait: the match did not move in %.1f s (waiting on another player?)' % (
                wait['ms'] / 1000.0))
        result = {'verb': p['verb'], 'player': p['whom'] + 1, 'frame': res.get('frame'),
                  'commands': [c['name'] for c in p['calls']]}
        self._record('diplomacy', {k: v2 for k, v2 in dict(args, verb=v).items() if v2 not in (None, False, '')},
                     dict(result, lines=lines[:3]), t0, res.get('frame'))
        return dict(result, lines=lines)

    def _ally_answer(self, verb, player, st, why=None):
        """diplomacy help P / refuse P: answer RON Revived's ally request from player P (allyask.py) on the mod's own
        panel: a virtual click on its Accept or Decline (allypanel.py), so the mod answers as for a person (the
        tribute or the taunt, its thanks, the panel closed, the request marked answered). P's request must be the
        one the panel shows, the oldest open one. Without the panel (an older RON Revived, a visible run, a
        multiplayer game outside online mode) the answer goes by order, as the panel's would: a joint attack or a
        defence the taunt said to the allies (78 accepts an attack, 80 a defence, 2 declines), resources the amount
        as a gift (help) or nothing (refuse); the mod then keeps showing the request until it runs out. why: the
        reason, required: the agent weighs every request."""
        import allyask
        book = getattr(self, 'ally_asks', None)
        try:
            a = int(str(player).strip().lstrip('#'))
        except ValueError:
            raise ValueError('%s: name the ally that asked: a player number, as the ALLY REQUEST message gives it'
                             % verb)
        q = book.request(a) if book is not None else None
        if q is None:
            raise ValueError("refused: player %d has no RON Revived ally request open for you (they come as ALLY "
                             "REQUEST messages; state lists the open ones)" % a)
        why = ' '.join(str(why or '').split())
        if not why:
            raise ValueError('%s %d: give your reason (--why "..."; MCP why): weigh the request first, what it costs '
                             'you now (your stock, income and next step) against what a stronger ally is worth to '
                             'your team' % (verb, a))
        yes = verb == 'help'
        t0 = time.time()
        g = self._game()
        lines = self._ally_on_panel(g, st, book, a, q, yes)
        if lines is not None:
            frame = self._frame_now()
            book.answered(a, yes, frame)
            if st.get('paused'):
                lines.append('  (the game is paused: the answer goes out with the next turn)')
            self._record('diplomacy', {'verb': verb, 'player': a, 'kind': q['kind'], 'why': why},
                         {'lines': lines[:3]}, t0, frame)
            return {'verb': verb, 'player': a, 'kind': q['kind'], 'on_panel': True, 'lines': lines}
        first = book.first_taunt(a)
        if first is not None:
            raise ValueError("refused: the answer is a taunt, and RON Revived gives a taunt to the oldest open %s "
                             "request: player %d's; answer it first (diplomacy help %d or refuse %d)"
                             % (q['kind'], first, first, first))
        if q['kind'] == 'resources':
            if yes:
                r = self.op_diplomacy('propose', player=a, give='%s=%d' % (q['res'], q['amount']))
                lines = ['help: player %d asked for %d %s; sent as a gift:' % (a, q['amount'], q['res'])] + \
                    r.get('lines', [])
            else:
                lines = ["refuse: nothing is sent (the panel's Decline sends nothing either); player %d's panel "
                         'closes when the request runs out' % a]
        else:
            taunt = allyask.TAUNT_NO if not yes else (
                allyask.TAUNT_COMING if q['kind'] == 'attack' else allyask.TAUNT_HOLD)
            r = self.op_chat(str(taunt), to='allies')
            lines = ['%s: taunt %d said to the allies (%s player %d\'s %s request)' % (
                verb, taunt, 'accepts' if yes else 'declines', a, q['kind'])] + r.get('lines', [])
            if yes and q['kind'] == 'attack':
                x, y = q['tile']
                lines.append('now march: army move %d %d (or attack-to; --ids or @GROUP for part of the army). Its '
                             'army attacks once %d fighting units of yours are within %d tiles of (%d, %d), or after '
                             '%d s' % (x, y, allyask.NEAR_UNITS, allyask.NEAR_TILES, x, y, book.wait_s))
            elif yes:
                lines.append('now send your army to its city under attack: seen %d lists its cities and the enemy '
                             'units near them' % a)
        frame = self._frame_now()
        book.answered(a, yes, frame, on_panel=False)
        lines.append("  RON Revived's panel was not answered (%s): it stays on screen until the request runs out"
                     % (self._ally_panel_why or 'no panel'))
        if st.get('paused'):
            lines.append('  (the game is paused: the answer goes out with the next turn)')
        self._record('diplomacy', {'verb': verb, 'player': a, 'kind': q['kind'], 'why': why}, {'lines': lines[:3]},
                     t0, frame)
        return {'verb': verb, 'player': a, 'kind': q['kind'], 'on_panel': False, 'lines': lines}

    _ally_panel_why = None

    def _ally_on_panel(self, g, st, book, a, q, yes):
        """Answer player a's request on RON Revived's panel -> the reply's lines, or None when the panel cannot take
        it (self._ally_panel_why says why; the caller answers by order). Raises when another request is on the panel
        first, or when the press was made but the mod did not take it (nothing else is sent then: a second answer
        could give twice)."""
        import allyask
        import allypanel
        from common import GAME
        from rules import input_allowed
        self._ally_panel_why = None
        ok, _why = input_allowed(st.get('mp'), getattr(self, 'online', False))
        if not ok:
            self._ally_panel_why = 'a multiplayer game outside online mode takes no clicks'
            return None
        if st.get('mode') == 'visible':
            self._ally_panel_why = 'a visible run takes no virtual clicks'
            return None
        watch = getattr(self, '_ally_watch', None)
        if watch is None:
            watch = self._ally_watch = allypanel.Watch(clock=time.time)
        panel = watch.now(g)
        if panel is None:
            self._ally_panel_why = 'the panel was not found in the game'
            return None
        shows = book.on_panel(self._frame_now())
        if shows is not None and shows != a:
            if book.request(shows) is None:     # answered by order earlier: the mod shows it until it runs out
                self._ally_panel_why = "it still shows player %d's request, answered by order" % shows
                return None
            raise ValueError("refused: RON Revived's panel shows the oldest open request first: player %d's; answer "
                             "it first (diplomacy help %d or refuse %d, with --why)" % (shows, shows, shows))
        end = time.time() + 2.0                 # it shows on the next drawn frame after the request
        while not panel['shown'] and time.time() < end:
            time.sleep(0.1)
            panel = watch.now(g) or panel
        if not panel['shown']:
            self._ally_panel_why = 'the panel is not on screen'
            return None
        log = allyask.log_path(GAME)
        off = allyask.log_size(log)
        seat = self._seat(g)[1] + 1
        button = 'accept' if yes else 'decline'
        res = allypanel.press(g, watch, button,
                              confirm=lambda: allyask.answered_in_log(log, off, a, seat, q['kind'], yes))
        x, y = res['point']
        if not res['closed']:
            raise RuntimeError("pressed %s on RON Revived's panel at (%d, %d), but the mod did not take it (no answer "
                               "line in its log): nothing else was sent; look at the panel and try again"
                               % (button.title(), x, y))
        lines = ["%s: pressed %s on RON Revived's ally request panel at (%d, %d); the mod took it" % (
            'help' if yes else 'refuse', button.title(), x, y)]
        if q['kind'] == 'resources':
            lines.append('  the mod sends player %d the %d %s itself (the game\'s tribute) and the ally thanks you'
                         % (a, q['amount'], q['res']) if yes else
                         '  nothing is sent; the ally says it will manage')
        else:
            taunt = allyask.TAUNT_NO if not yes else (
                allyask.TAUNT_COMING if q['kind'] == 'attack' else allyask.TAUNT_HOLD)
            lines.append('  the mod says taunt %d to the allies (%s player %d\'s %s request)' % (
                taunt, 'accepts' if yes else 'declines', a, q['kind']))
            if yes and q['kind'] == 'attack':
                x, y = q['tile']
                lines.append('now march: army move %d %d (or attack-to; --ids or @GROUP for part of the army). Its '
                             'army attacks once %d fighting units of yours are within %d tiles of (%d, %d), or after '
                             '%d s' % (x, y, allyask.NEAR_UNITS, allyask.NEAR_TILES, x, y, book.wait_s))
            elif yes:
                lines.append('now send your army to its city under attack: seen %d lists its cities and the enemy '
                             'units near them' % a)
        return lines

    def _leader_order(self, g, st, me, verb, args, world, name=None):
        """order signal / order rename: the leader commands that act on the map or a building (diplomacy.py)."""
        import diplomacy
        from paths import string_text
        t0 = time.time()
        if verb == 'signal':
            p = diplomacy.plan_signal(args.get('x'), args.get('y'), world.map_tiles())
            res = self._diplo_send(g, st, me, p)
            lines = ['signal at tile (%d, %d) sent at frame %s: command 0x%02X (players whose chat setting lets it '
                     'through see it on the map)' % (p['tile'] + (res.get('frame'), diplomacy.PING[1]))]
            self._diplo_wait(g, st, res)
            lines.append('the engine: sent (a signal leaves nothing in the game state to read back)')
        else:
            import orders
            refs = orders.refs(args.get('ids'), me)
            if len(refs) != 1:
                raise ValueError('rename: name one of your buildings (ids), the city it stands in takes the name')
            who, oid = refs[0]
            o = world.object(me, oid) if who == me else None
            if o is None or o.get('kind') != 'building':
                raise ValueError('rename: %s is not a building of yours (process_rename_city names the city of the '
                                 'building it is given, so only your own)' % ('%d:%d' % refs[0] if who != me else oid))
            text = diplomacy.check_name(name)
            city = self._building_city(g, me, oid)
            if city is None:
                raise ValueError('rename: building %d stands in no city' % oid)
            ctx = g.ctx()
            old = string_text(ctx, city + diplomacy.CITY_NAME, 60) or '?'
            p = diplomacy.plan_rename(me - 1, oid, text)
            res = self._diplo_send(g, st, me, p)
            lines = ['rename %r -> %r sent at frame %s: command 0x%02X, building %d' % (
                old, text, res.get('frame'), diplomacy.RENAME[1], oid)]
            self._diplo_wait(g, st, res)
            now = string_text(ctx, city + diplomacy.CITY_NAME, 60)
            lines.append('the engine: the city is named %r now' % now if now == text else
                         'the engine: nothing: the city is still named %r' % now)
        if st.get('paused'):
            lines.append('  (the game is paused: the command waits for the next turn)')
        self._record('order', dict({k: v for k, v in args.items() if v not in (None, False, '')}, verb=verb,
                                   **({'name': name} if name else {})), {'lines': lines[:3]}, t0, res.get('frame'))
        return {'sent': [], 'frame': res.get('frame'), 'commands': 1, 'verb': verb, 'lines': lines}

    def _building_city(self, g, me, oid):
        """Your building's city (process_rename_city: the object's +0x72 city index into cities + 0x10 + 0x1C * who)
        -> the CityData address, or None. Only a building (object +8 & 0x20), as process_rename_city requires. The game
        reads +0x72 on what the building's vtable +0xAC returns; read here on the object itself, as +0x3C returns it
        for buildings (SELF_FNS): Live for +0xAC."""
        import diplomacy
        import units
        from common import to_live
        try:
            objs = struct.unpack('<I', g.read(to_live(units.OBJECTS_REF, g.base), 4))[0]
            arr = struct.unpack('<I', g.read(objs + 0x14 + 0x1C * (me - 1), 4))[0]
            p = struct.unpack('<I', g.read(arr + 4 * oid, 4))[0]
            if not p or not g.read(p + 8, 1)[0] & diplomacy.OBJ_BUILDING:
                return None
            idx = struct.unpack('<h', g.read(p + diplomacy.B_CITY, 2))[0]
            if idx < 0:
                return None
            lst = struct.unpack('<I', g.read(to_live(diplomacy.CITIES_VA + 0x10 + 0x1C * (me - 1), g.base), 4))[0]
            c = struct.unpack('<I', g.read(lst + 4 * idx, 4))[0] if lst else 0
            return c or None
        except Exception:
            return None

    def _stock(self, g, me):
        """Your treasury: the leader's +0x6EB8 words xor 0x8221 (as can_pay_cost reads them), or None."""
        from orders import LEADERS_VA, LEADER_BYTES, STOCK_OFF, STOCK_KEY
        try:
            live = lambda v: v - 0x400000 + g.base          # noqa: E731
            ptr = struct.unpack('<I', g.read(live(LEADERS_VA + (me - 1) * LEADER_BYTES) + STOCK_OFF, 4))[0]
            return [struct.unpack('<i', g.read(ptr + 4 * r, 4))[0] ^ STOCK_KEY for r in range(6)]
        except Exception:
            return None

    def _endless_states(self, g, me, ids):
        """{building id: True/False/None}: WallData::build_masks (+0x60) & INFINITE, read from the object table."""
        import units
        from common import to_live
        out = {}
        try:
            objs = struct.unpack('<I', g.read(to_live(units.OBJECTS_REF, g.base), 4))[0]
            arr = struct.unpack('<I', g.read(objs + 0x14 + 0x1C * (me - 1), 4))[0]
        except Exception:
            return {i: None for i in ids}
        for i in ids:
            try:
                p = struct.unpack('<I', g.read(arr + 4 * i, 4))[0]
                out[i] = bool(struct.unpack('<H', g.read(p + 0x60, 2))[0] & 0x40) if p else None
            except Exception:
                out[i] = None
        return out

    def _cap_line(self, g, me):
        """After a train order: at the population cap the queue takes the order and trains nothing (Atlas players.html
        #pop-warnings), so say it. The game's limit: pop_limits (an Array at 0x00E80030 - 0x10, 0x58-byte entries,
        +0x3C the number) at GameInfo::pop_limit (game+0x31), as Build::do_queue reads it."""
        try:
            live = lambda v: v - 0x400000 + g.base          # noqa: E731
            raw = g.read(live(LEADERS_VA + (me - 1) * LEADER_BYTES) + LEAD_POP_CAP, LEAD_POP + 4 - LEAD_POP_CAP)
            cap = struct.unpack_from('<i', raw, 0)[0]
            pop = struct.unpack_from('<i', raw, LEAD_POP - LEAD_POP_CAP)[0]
        except Exception:
            return None
        game_max = None
        try:
            idx = g.read(live(g.sym.addr('?game@@3VGame@@A')) + POP_LIMIT_INDEX, 1)[0]
            arr = struct.unpack('<I', g.read(live(POP_LIMITS_DATA), 4))[0]
            game_max = struct.unpack('<i', g.read(arr + idx * POP_LIMIT_BYTES + POP_LIMIT_VALUE, 4))[0]
        except Exception:
            pass
        return cap_line(pop, cap, game_max)

    # -- what your buildings can queue now (the 'options' job, hooks/buttons.js) --------------------------------------
    def _queue_name(self, g, t, kind):
        """t's name as order --type takes it back to the same index: the shown name, else the internal one, else
        the index."""
        for shown in (True, False):
            n = self.type_name(g, t, shown=shown)
            if not n:
                continue
            try:
                if self.order_type_index(g, n, kind) == t:
                    return n
            except ValueError:
                pass
        return '0x%X' % t

    def _option_groups(self, g, me, ids):
        """ids -> the job's groups: each building alone, all units as one group (as the panel takes a selection).
        Your own objects only: any other id gets orders.HIDDEN's words. Units and buildings together are refused."""
        import orders
        rs = orders.refs(ids, me)
        if not rs:
            raise ValueError('name your units or buildings by id (units lists them)')
        for who, oid in rs:
            if who != me:
                raise ValueError(orders.HIDDEN % ('%d:%d' % (who, oid)))
        blds = [oid for _w, oid in rs if oid >= orders.FIRST_BUILDING_ID]
        unts = [oid for _w, oid in rs if oid < orders.FIRST_BUILDING_ID]
        if blds and unts:
            raise ValueError('name units or buildings, not both (a building\'s buttons are its own)')
        if blds:
            return [{'ids': [b], 'buildings': True} for b in blds]
        return [{'ids': unts[:orders.GROUP_MAX], 'buildings': False}]

    def _options_job(self, g, me, groups, mode=0, mode_data=0):
        import orders
        args = {'who': me - 1, 'groups': groups, 'mode': mode, 'mode_data': mode_data,
                'console_ref': buttons.CONSOLE_REF, 'sel_ref': buttons.SELECT_LIST_REF, 'sel_bytes': buttons.SELECT_BYTES,
                'options_ref': buttons.OPTIONS_REF, 'make_fn': buttons.SELECT_MAKE_OPTIONS,
                'objects_va': orders.OBJECTS_VA, 'unit_mark_va': orders.UNIT_MARK_VA,
                'building_first': orders.FIRST_BUILDING_ID, 'captain_fns': list(orders.CAPTAIN_FNS),
                'leaders_va': orders.LEADERS_VA, 'leader_bytes': orders.LEADER_BYTES, 'types_ref': orders.TYPES_REF,
                'queue_fail_va': orders.QUEUE_FAIL, 'pay_fns': list(orders.PAY_FNS), 'self_fns': list(orders.SELF_FNS),
                'active_fns': list(orders.ACTIVE_FNS),
                'cost_fns': list(orders.COST_FNS), 'tech_first': orders.BUILD_LAST + 1,
                'options_bytes': buttons.OPTIONS_BYTES, 'option_bytes': buttons.OPTION_BYTES,
                'option_room': buttons.OPTION_ROOM, 'buy_last': max(buttons.BUY_CODES),
                'queue_codes': sorted(buttons.QUEUE_CODES), 'spell_code': buttons.SPELL,
                'market_codes': sorted(buttons.BUY_CODES | buttons.SELL_CODES),
                'craft_first': buttons.CRAFT_FIRST, 'craft_last': buttons.CRAFT_LAST, 'spelltypes_ref': buttons.SPELLTYPES_REF,
                'fn': {k: orders.FN[k] for k in ('researching', 'has_tech', 'type_avail', 'can_queue')} | {
                    'spellcaster': buttons.GET_SPELLCASTER, 'valid_spellcaster': buttons.GET_VALID_SPELLCASTER,
                    'market_prices': buttons.CALC_MARKET_PRICES}}
        return g.job('options', args, 15000)

    def _prices(self, g, types):
        """Your price now for each type index, from the engine: {type: (cost per resource, your stock)}, both lists
        of six in RES_NAMES order (TypeData::get_cost as the game charges it, hooks/orders.js costsQuery). Only while a
        match plays; {} otherwise or when it cannot be read (info then shows the data's cost alone)."""
        import orders
        try:
            if not types or not g.rpc.status().get('playing'):
                return {}
            who = self._seat(g)[1]
            r = g.job('costs', {'types': [int(t) for t in types], 'who': who, 'types_ref': orders.TYPES_REF,
                                'cost_fns': list(orders.COST_FNS), 'leaders_va': orders.LEADERS_VA,
                                'leader_bytes': orders.LEADER_BYTES, 'stock_off': orders.STOCK_OFF,
                                'stock_key': orders.STOCK_KEY}, 10000)
        except Exception:
            return {}
        stock = r.get('stock')
        out = {}
        for t in types:
            cost = (r.get('costs') or {}).get(str(t))
            if isinstance(cost, list) and len(cost) == 6:
                out[t] = (cost, stock if isinstance(stock, list) and len(stock) == 6 else None)
        return out

    def _button_name(self, g, t):
        """A type's name as order train / research / build --type takes it back (units, buildings, techs)."""
        import orders
        if orders.UNIT_FIRST <= t <= orders.UNIT_LAST:
            kind = 'unit'
        elif orders.BUILD_FIRST <= t <= orders.BUILD_LAST:
            kind = 'building'
        else:
            kind = 'tech'
        n = self._queue_name(g, t, kind)
        return None if n.startswith('0x') else n

    def _named_buttons(self, g, entries):
        return buttons.name_entries(entries, self.option_names(), lambda t: self._button_name(g, t))

    def op_options(self, ids, page=None):
        """The buttons the game shows for your objects, as if you had selected them, without touching your
        selection or panel: one building at a time (several ids: each on its own), or units as one group. Each
        button by the name `order use` takes, with yes and its cost, or why not. page: main (default), or a
        Citizen's build menu: build, military, wonders."""
        import orders
        g = self._game()
        if not g.rpc.status().get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        mode, mode_data = buttons.page_mode(page)
        groups = self._option_groups(g, me, self._expand_ids(g, ids))
        res = self._options_job(g, me, groups, mode, mode_data)
        own = {b['id']: b for b in self._own_buildings(g, me)} if groups[0]['buildings'] else {}
        lines, data = [], []
        if res.get('restored') is False:
            lines.append('WARNING: your selection or panel may not be as it was (the restore did not match); '
                         'select again if it looks wrong')
        for grp in res.get('groups') or []:
            named = self._named_buttons(g, grp.get('entries') or [])
            for oid, why in grp.get('dropped') or []:
                lines.append('#%d: %s' % (oid, orders.HIDDEN % oid if why in ('gone', 'no such unit') else why))
            if not grp.get('ids') or not [i for i in grp['ids'] if i not in dict(grp.get('dropped') or [])]:
                continue
            if grp['ids'][0] >= orders.FIRST_BUILDING_ID:
                b = own.get(grp['ids'][0], {})
                head = '%s #%d' % (b.get('type', 'building'), grp['ids'][0])
                if b:
                    head += ' at (%d, %d)' % (b.get('x', 0), b.get('y', 0))
                if grp.get('queue_max'):
                    head += ', queue %s/%s' % (grp.get('queued', b.get('queued', '?')), grp['queue_max'])
            else:
                head = '%d unit(s) %s' % (len(grp['ids']), ' '.join(str(i) for i in grp['ids'][:12]))
            lines.append('%s: %d button(s)%s' % (head, len(named), '' if named else ' (none)'))
            idtext = ' '.join(str(i) for i in grp['ids'][:12])
            for e in named:
                lines.append('  ' + buttons.line(e).replace(' ID ', ' %s ' % idtext))
            if grp.get('endless') is not None:
                lines.append('  ' + buttons.endless_line(grp['endless']).replace('ID', str(grp['ids'][0])))
            if named:
                lines.append('  press one with: order use %s "<name>"' % ' '.join(str(i) for i in grp['ids'][:12]))
            data.append({'ids': grp['ids'], 'endless': grp.get('endless'), 'queue_max': grp.get('queue_max'),
                         'buttons': [{k: e.get(k) for k in ('name', 'label', 'code', 'type', 'disabled', 'gx', 'gy')}
                                     | {'ok': buttons.availability(e)[0], 'why': buttons.availability(e)[1]}
                                     for e in named]})
        return {'objects': data, 'lines': lines}

    def op_can(self, ids):
        """What each of your buildings (ids as units lists them) can queue now: its train, research and upgrade
        buttons as `options` reads them, each with its cost and yes, or why not. Names as order train / research
        --type takes them. Your own buildings only: any other id gets the same words as one that is not there."""
        import orders
        g = self._game()
        me = self._me(g)
        rs = orders.refs(ids, me)
        if not rs:
            raise ValueError('can: name your buildings by id (units lists them)')
        own = {b['id']: b for b in self._own_buildings(g, me)}
        for who, oid in rs:
            if who != me or oid not in own:
                raise ValueError(orders.HIDDEN % ('%d:%d' % (who, oid)))
        res = self._options_job(g, me, [{'ids': [oid], 'buildings': True} for _w, oid in rs])
        lines, data = [], []
        for grp in res.get('groups') or []:
            oid = grp['ids'][0]
            b = own.get(oid, {})
            if grp.get('dropped'):
                lines.append('building #%d: not there' % oid)
                continue
            items = []
            for e in self._named_buttons(g, grp.get('entries') or []):
                if e['code'] not in buttons.QUEUE_CODES or not e.get('check'):
                    continue
                t = e['type']
                kind = 'unit' if orders.UNIT_FIRST <= t <= orders.UNIT_LAST else 'tech'
                why = orders.queue_why(e['check'])
                items.append({'type': t, 'name': self._queue_name(g, t, kind), 'kind': kind, 'button': e['name'],
                              'ok': why is None, 'why': why, 'cost': orders.cost_dict(e['check'].get('cost'))})
            items.sort(key=lambda i: (not i['ok'], i['kind'] != 'unit', i['name']))
            data.append({'id': oid, 'type': b.get('type'), 'queued': grp.get('queued', b.get('queued')),
                         'queue_max': grp.get('queue_max'), 'items': items})
            lines.append('building #%d %s at (%d, %d), queue %s/%s: %d of %d can be queued now' % (
                oid, b.get('type', '?'), b.get('x', 0), b.get('y', 0), grp.get('queued', b.get('queued')),
                grp.get('queue_max'), len([i for i in items if i['ok']]), len(items)))
            for i in items:
                cost = orders.cost_text(i['cost'])
                lines.append('  %s: %s' % (i['name'], 'yes, %s' % cost if i['ok'] else
                                           'no, %s%s' % (i['why'], ' (%s)' % cost if i['why'] == orders.WHY['pay']
                                                         else '')))
            if not items:
                lines.append('  nothing (this building queues nothing)')
        return {'buildings': data, 'lines': lines}

    # -- the camera: where the user watching the viewer looks -------------------------------------------
    def op_camera(self, x=None, y=None, unit=None, who=None, follow=None, jump=False):
        """Move the view (not the game): to tile (x, y), onto unit id `unit`, or follow units every few
        seconds (follow: "army" = your military units, "off", or unit ids). For the user watching the viewer;
        the agent needs no picture for it. Through the script functions move_camera / jump_camera /
        center_camera_on, which change only the view. Orders that send military units somewhere (order move /
        attack / patrol / advance, army move / attack-to / patrol, army --who) start or restart the follow in single
        player; army explore and the scout line do not (_follow_order)."""
        g = self._game()
        me = self._me(g) if who is None else int(who)
        lines = []
        if follow is not None:
            f = str(follow).strip().lower()
            if f in ('off', 'none', 'stop'):
                self._follow = None
                self._follow_auto = False
                lines.append('camera follow off (orders no longer start it; "camera --follow army" again)')
            else:
                self._follow_auto = True
                if f in ('army', 'military', 'on'):
                    ids = [u['id'] for u in self._units_of(g, me) if u['military']]
                else:
                    ids = [int(i) for i in str(self._expand_ids(g, f)).replace(',', ' ').split()]
                if not ids:
                    raise RuntimeError('nothing to follow: player %d has no such units' % me)
                self._set_follow(me, ids)
                lines.append('the camera follows %d unit(s) every %g s' % (len(ids), FOLLOW_S))
        if (unit is not None or x is not None) and follow is None and getattr(self, '_follow', None):
            # looking somewhere on purpose: the follow pauses until the next order that sends military units
            self._follow = None
            lines.append('camera follow paused (the next order that sends military units, or --follow army, starts it again)')
        if unit is not None:
            self.op_eval('center_camera_on(%d, %d)' % (me, int(unit)))
            lines.append('camera on unit %d of player %d' % (int(unit), me))
        elif x is not None and y is not None:
            self.op_eval('%s(%d, %d)' % ('jump_camera' if jump else 'move_camera', int(x), int(y)))
            lines.append('camera %s to tile (%d, %d)' % ('jumped' if jump else 'moving', int(x), int(y)))
        if not lines:
            raise ValueError('camera wants x and y, --unit, or --follow army|off|ids')
        return {'lines': lines}

    def _set_follow(self, who, ids):
        import threading
        self._follow = {'who': who, 'ids': list(ids), 'last': None}
        t = getattr(self, '_follow_thread', None)
        if not t or not t.is_alive():
            self._follow_thread = threading.Thread(target=self._follow_loop, name='camera-follow', daemon=True)
            self._follow_thread.start()

    def _follow_loop(self):
        while not getattr(self, 'exiting', False):
            time.sleep(FOLLOW_S)
            f = getattr(self, '_follow', None)
            g = self.game
            if not f or not g or not g.alive() or not g.rpc:
                continue
            try:
                if not g.rpc.status().get('playing'):
                    continue
                us = [u for u in self._units_of(g, f['who']) if u['id'] in set(f['ids'])]
                if not us:
                    self._follow = None             # all gone (dead, or a new match): stop following
                    continue
                cx = sum(u['x'] for u in us) / len(us)
                cy = sum(u['y'] for u in us) / len(us)
                last = f['last']
                if last and abs(cx - last[0]) < FOLLOW_MIN_TILES and abs(cy - last[1]) < FOLLOW_MIN_TILES:
                    continue
                self.op_eval('move_camera(%d, %d)' % (int(cx), int(cy)))
                f['last'] = (cx, cy)
            except Exception:
                continue

    def op_state(self):
        """The match in game terms: time, pause, and each player's age, treasury and income, read from the
        leader records the Atlas documents (players.html#leaders, #encoded)."""
        g = self._game()
        st = g.rpc.status()
        frame = st.get('frame', 0)
        secs = max(frame, 0) // 15
        players = self.players(g) if st.get('playing') else []
        filtered = self._filtered()
        if filtered:
            players = sight.filter_players(players, self._me(g)) if players else []
        state = {'frame': frame, 'game_time': '%d:%02d' % (secs // 60, secs % 60), 'playing': bool(st.get('playing')),
                 'paused': st.get('paused'), 'mp': st.get('mp'), 'modal': st.get('modal'), 'players': players}
        where = ('PAUSED' if st.get('paused') else 'playing') if st.get('playing') else 'menu / not in a match'
        window = '  a modal window is open' if st.get('modal') else ''
        if not st.get('playing') and self._on_ctw_map():
            # the map is the game's own modal window (ConquestWin), not a pop-up: only a window over it is one
            import campaign
            try:
                v = campaign.read_view(g)
            except Exception:
                v = None
            where = 'on the Conquer the World map, no battle'
            window = ('  a window over the map is open: %s (%s)' % (v['window']['class'], v['window']['hint'])
                      if v and v['phase'] == 'window' else '')
        lines = ['frame %d (game time %s)  %s%s' % (frame, state['game_time'], where, window)]
        if st.get('playing'):
            ui = self._ui(g)
            state['interface'] = {k: ui.get(k) for k in ('mode', 'selected', 'camera')}
            if 'error' not in ui:
                lines.append('interface: %s, %d selected, camera at %s ("panel" lists the command buttons)' % (
                    MODES.get(ui['mode'], 'mode %s' % ui['mode']), ui['selected'], ui['camera']))
            lines += self.ally_lines(frame)         # RON Revived's ally requests still open, armies waiting
        for p in players:
            who = ', '.join(x for x in (p['name'], p['nation'], 'human' if p['human'] else 'computer',
                                        'you' if p['you'] else '', 'DEFEATED' if p['defeated'] else '') if x)
            lines.append('player %d  %s' % (p['player'], who))
            lines.append('   %s Age, %s' % (p['age'], score_text(p)))
            if p.get('shared'):
                continue                # In sight: another player's own records are not shown
            mark = '' if p['you'] else sight.ENGINE     # what In sight would hide
            lines.append(mark + '   %d %s, %s military unit%s; techs %s' % (
                p['cities'], 'city' if p['cities'] == 1 else 'cities',
                '?' if p['military'] is None else p['military'], '' if p['military'] == 1 else 's',
                ' '.join('%s %d' % (k, v) for k, v in p['techs'].items())))
            if p.get('pop_cap'):
                # the population against its cap (LeaderData::check_population): at the cap a queue takes orders
                # but trains nothing, which reads like "too few resources" without this line
                lines.append(mark + '   population %d of %d%s' % (p['pop'], p['pop_cap'], (
                    ': AT THE CAP, nothing more trains until it rises (Military research at the Library, '
                    "up to the game's Population limit)"
                    if p['pop'] >= p['pop_cap'] else '')))
            lines.append(mark + '   ' + treasury_line(p))
        try:
            import ctw
            camp = ctw.summary(g)
        except Exception:
            camp = None
        if camp:
            shared = ctw.shared_summary(camp)
            state['ctw'] = shared if filtered else camp
            lines += (ctw.summary_lines(shared) if filtered
                      else sight.mark(ctw.summary_lines(camp), ctw.summary_lines(shared)))
        return {'state': state, 'lines': lines}

    # -- the players, as the viewer's roster and state show them ------------------------------------
    def players(self, g, shared=False, calls=True):
        """Every player in the match: lobby slot, team, colour, name, nation (and its tribe index, for the flag), human,
        agent or computer, age, score, treasury and income, cities,
        military units and the four Library lines, read from the leader records (Atlas players.html#leaders,
        #encoded) and the setup's player slots (#names). Per-run facts (the military unit types, nation
        names, player names) are read once and kept. shared: only what the game shows every player
        (shared_view), for a multiplayer game. calls False: memory reads only, no game call (the income per minute
        only when its terms were already read; the multiplayer debug mode's match.txt)."""
        rows = self._players(g, calls)
        return shared_view(rows) if shared else rows

    def _income_terms(self, g, ask=True):
        """(GATHER_RATE, {leader: gather handicap}, turbo, speed) for this match, asked once per run (the 'income'
        job calls LeaderData::get_gather_handicap and Game::is_turbo_resources), or None when they cannot be read.
        ask False: only the terms already read (no game call), else None."""
        key = (g.pid, str(g.run))
        cache = getattr(self, '_income_cache', None)
        if cache and cache[0] == key:
            return cache[1]
        if not ask:
            return None
        terms = None
        try:
            live = lambda v: v - 0x400000 + g.base          # noqa: E731
            consts = struct.unpack('<I', g.read(live(CONSTANTS_REF), 4))[0]
            game = struct.unpack('<I', g.read(live(GAMEC_REF), 4))[0]
            rate = struct.unpack('<i', g.read(consts + GATHER_RATE_OFF, 4))[0]
            speed = g.read(game + GAME_SPEED_OFF, 1)[0]
            res = g.job('income', {'leaders_va': LEADERS_VA, 'leader_bytes': LEADER_BYTES, 'gamec_ref': GAMEC_REF,
                                   'fn': {'handicap': GATHER_HANDICAP, 'turbo': TURBO_RESOURCES}}, 5000)
            terms = (rate, {int(k): v for k, v in (res.get('handicap') or {}).items()}, bool(res.get('turbo')), speed)
        except Exception:
            terms = None
        if terms and terms[1]:
            self._income_cache = (key, terms)       # a failed or empty read is asked again next time
        return terms

    def _per_minute(self, g, who, words, calls=True):
        terms = self._income_terms(g, ask=calls)
        if not terms or who not in terms[1]:
            return None
        rate, hcap, turbo, speed = terms
        return {RES[r]: income_per_minute(words[r], rate, hcap[who], turbo, speed, r) for r in range(6)}

    def _players(self, g, calls=True):
        u32 = lambda b, o: struct.unpack_from('<I', b, o)[0]   # noqa: E731
        s32 = lambda x: x - (1 << 32) if x & 0x80000000 else x  # noqa: E731
        live = lambda v: v - 0x400000 + g.base          # noqa: E731
        cache = getattr(self, '_roster', None)
        if not cache or cache['key'] != (g.pid, str(g.run)):
            cache = self._roster = {'key': (g.pid, str(g.run)), 'military': None, 'nations': None, 'names': {}}
        if cache['military'] is None:
            cache['military'] = self._military_types(g)
        if cache['nations'] is None:
            cache['nations'] = self._nation_names()
        mil = cache['military']
        ctx = g.ctx()
        try:
            from paths import evaluate
            slots = g.read(evaluate(ctx, GAME_PLAYERS).addr, 8 * PLAYER_BYTES)
        except Exception:
            slots = None
        try:
            colours = g.read(live(TEAM_COLORS_VA), 8 * TEAM_COLOR_BYTES)
        except Exception:
            colours = None
        try:
            me = self._seat(g)[1]       # your leader: no row is 'you' when it cannot be read
            cache['me'] = me            # kept for readers that make no game call (the ally requests, allyops.py)
        except Exception:
            me = None
        out = []
        scores = {}                     # who: (flags, score, diplos) of every leader in play, for the team scores
        for who in range(8):
            lead = live(LEADERS_VA + who * LEADER_BYTES)
            try:
                head = g.read(lead, LEAD_CITIES + 4)
                flags = u32(head, LEAD_FLAGS)
                if not flags & 1:
                    continue
                scores[who] = (flags, s32(u32(head, LEAD_SCORE)),
                               struct.unpack_from('<8i', head, LEAD_DIPLOS))
                blk = u32(g.read(lead + LEADER_BLOCK, 4), 0)
                raw = g.read(blk, 0xF8) if blk else None
            except MemoryError:
                continue
            if not raw:
                continue
            age = u32(raw, 0xDC) ^ AGE_KEY
            if age > 7:
                continue
            treasury = {RES[r]: s32(u32(raw, 4 * r) ^ TREASURY_KEY) for r in range(6)}
            rate = {RES[r]: round(s32(u32(raw, 0x64 + 4 * r) ^ RATE_KEY) / 16) for r in range(6)}
            per_min = self._per_minute(g, who, [s32(u32(raw, INCOME_OFF + 4 * r) ^ INCOME_KEY) for r in range(6)],
                                       calls)
            techs = {TECH_LINES[i]: s32(u32(raw, TECH_OFF + 4 * i) ^ TECH_KEY) for i in range(4)}
            military = None
            if mil:
                try:
                    counts = struct.unpack('<%dH' % MIL_TYPES, g.read(lead + LEAD_COUNTS, 2 * MIL_TYPES))
                    military = sum(c for c, m in zip(counts, mil) if m)
                except MemoryError:
                    military = None
            tribe = u32(head, LEAD_TRIBE)
            try:
                pops = g.read(lead + LEAD_POP_CAP, LEAD_POP + 4 - LEAD_POP_CAP)
                pop, pop_cap = s32(u32(pops, LEAD_POP - LEAD_POP_CAP)), s32(u32(pops, 0))
            except MemoryError:
                pop = pop_cap = None
            nations = cache['nations'] or []
            row = setup_row(slots, who)
            team = None
            if row is not None:
                t = slots[row * PLAYER_BYTES + PLAYER_TEAM]
                team = t + 1 if t < TEAMS else 0
            colour = None
            if colours:
                try:
                    index = g.read(lead + LEAD_TEAM_COLOR, 1)[0]
                except MemoryError:
                    index = who
                if index >= len(colours) // TEAM_COLOR_BYTES:
                    index = who
                c = index * TEAM_COLOR_BYTES + TEAM_COLOR_IFACE
                colour = '#%02x%02x%02x' % tuple(colours[c:c + 3])
            # leader record 0 is the game's (and the scripts') player 1: population(1) = its population. slot: the
            # player's row in the lobby from 1, which the Players strip follows; team 1-4, 0 no team, None unread
            out.append({'player': who + 1, 'leader': who, 'slot': row + 1 if row is not None else None,
                        'team': team, 'colour': colour, 'tribe': tribe if 0 <= tribe < 0x100 else None,
                        'name': self._player_name(g, ctx, slots, who, cache),
                        'nation': nations[tribe] if 0 <= tribe < len(nations) else None,
                        'human': bool(flags & 4), 'you': me == who, 'defeated': bool(flags & 0x40),
                        'age': AGES[age], 'age_index': age, 'score': scores[who][1],
                        'treasury': treasury, 'rate': rate, 'per_min': per_min,
                        'cities': s32(u32(head, LEAD_CITIES)), 'military': military, 'techs': techs,
                        'pop': pop, 'pop_cap': pop_cap})
        team = self._team_scores(g, slots, scores)
        for r in out:
            r['team_score'] = team.get(r['leader'])
        return out

    def _team_scores(self, g, slots, scores):
        """{leader: team score} in a team game (the score list and the Score victory count it), {} otherwise or when
        the game cannot be read."""
        try:
            game = struct.unpack('<I', g.read(g.base - 0x400000 + GAMEC_REF, 4))[0]
            if not game or not g.read(game + GAME_TEAM_GAME, 1)[0] & 0x80:
                return {}
            no_team = ()
            if g.read(game + GAME_STYLE, 1)[0] == STYLE_TEAM_DIPLOMACY and slots:
                no_team = set()
                for who in scores:
                    row = setup_row(slots, who)
                    if row is not None:
                        rec = slots[row * PLAYER_BYTES:(row + 1) * PLAYER_BYTES]
                        if rec[PLAYER_FLAGS] & 1 and rec[PLAYER_TEAM] == NO_TEAM:
                            no_team.add(who)
            return team_scores(scores, True, no_team)
        except Exception:
            return {}

    def _military_types(self, g):
        """For each of the 0x160 unit types num_military_units walks: True when it counts as military."""
        live = lambda v: v - 0x400000 + g.base          # noqa: E731
        try:
            table = struct.unpack('<I', g.read(live(UNITTYPES_REF), 4))[0]
            lst = struct.unpack('<I', g.read(table + 0x10, 4))[0]
            ptrs = struct.unpack('<%dI' % MIL_TYPES, g.read(lst + 4 * MIL_FIRST, 4 * MIL_TYPES))
            mask = []
            for p in ptrs:
                mask.append(bool(p) and struct.unpack('<i', g.read(p + 0x14, 4))[0] != CAT_CIVIL)
            return mask
        except Exception:
            return None                 # the types are not loaded yet: tried again on the next read

    @staticmethod
    def _nation_names():
        """Nation names by tribe index: the PLAYER#_TRIBE list the game writes into autostart.ini."""
        try:
            from common import USER_DIR
            from settings import get_ini
            v = get_ini((USER_DIR / 'autostart.ini').read_bytes(), 'OPTIONS', 'PLAYER#_TRIBE')
            return [x.strip() for x in v.split(',')] if v else []
        except Exception:
            return []

    @staticmethod
    def _player_name(g, ctx, slots, who, cache):
        """The name of leader who: the setup slot whose who byte names it (as LeaderData::get_name finds it)."""
        if who in cache['names']:
            return cache['names'][who]
        n = setup_row(slots, who)
        if n is None:
            return None
        from paths import string_text
        from paths import evaluate
        try:
            name = string_text(ctx, evaluate(ctx, GAME_PLAYERS).addr + n * PLAYER_BYTES + PLAYER_NAME, 60) or None
        except Exception:
            return None
        if name:
            cache['names'][who] = name
        return name

    def _row(self, g, command):
        table = self._keymap(g)
        name = command.upper()
        if not name.startswith('OPTION_'):
            name = 'OPTION_' + name
        row = table.get(name) or table.get(command.upper())
        if row is None:
            near = self._near_rows(table, command)
            self._tl.quiet = True               # a name lookup, not input: not shown as a failed action
            raise ValueError('no key-map row %s%s; "keys WORD" lists the rows without pressing anything' % (
                name, ' (did you mean %s?)' % ', '.join(near) if near else ''))
        return row

    @staticmethod
    def _near_rows(table, word):
        import difflib
        w = word.upper().removeprefix('OPTION_')
        hits = [n for n, r in table.items() if w in n or w in r['display'].upper()]
        return (hits or difflib.get_close_matches('OPTION_' + w, list(table), n=5))[:6]

    def hotkey_for(self, command):
        """(key name, modifiers, row) of a game command from the live key map (Atlas hotkeys.html#tables)."""
        g = self._game()
        row = self._row(g, command)
        vkc = row['key'] & 0xFFFF
        if not vkc:
            self._tl.quiet = True
            raise ValueError('%s has no key%s' % (row['name'], ' (it is on mouse button %d)' % row['mouse']
                                                  if row['mouse'] else ''))
        key = row['key']
        return '0x%02X' % vkc, {'shift': bool(key & 0x10000), 'ctrl': bool(key & 0x20000),
                                'alt': bool(key & 0x40000)}, row

    def _keymap(self, g):
        """{row name: row} from the live key map: key and mouse button (a dependent row's parent key added),
        mode, option, selection condition, the name the hotkey screen shows."""
        cache = getattr(self, '_keymap_cache', None)
        if cache and cache[0] == g.pid:
            return cache[1]
        from paths import string_text
        live = lambda v: v - 0x400000 + g.base          # noqa: E731
        u32 = lambda b, o: struct.unpack_from('<I', b, o)[0]   # noqa: E731
        s32 = lambda b, o: struct.unpack_from('<i', b, o)[0]   # noqa: E731
        kmap = u32(g.read(live(KEY_MAP_REF), 4), 0)
        names = live(KEYMAP_STRINGS)            # String[461] in place (MSVC mangles a static array as a pointer)
        ssize = self.types().cls('String').size
        rows = g.read(kmap + 4, KEYMAP_ROWS * KEYMAP_ENTRY)
        ctx = g.ctx()
        table = {}
        entries = []
        for i in range(KEYMAP_ROWS):
            e = KEYMAP_ENTRY * i
            entries.append({'key': u32(rows, e), 'mouse': u32(rows, e + 4), 'mode': s32(rows, e + 8),
                            'option': s32(rows, e + 0xC), 'param': s32(rows, e + 0x10),
                            'needs': s32(rows, e + 0x14), 'dep': s32(rows, e + 0x40), 'display_at': kmap + 4 + e + 0x18})
        for i, r in enumerate(entries):
            if 0 <= r['dep'] < KEYMAP_ROWS:             # a dependent row: the parent's key plus its own modifiers
                p = entries[r['dep']]
                r['key'], r['mouse'] = (p['key'] & 0xFFFF) | (r['key'] & 0x70000), p['mouse']
            try:
                nm = string_text(ctx, names + i * ssize)
            except Exception:
                nm = ''
            try:
                r['display'] = string_text(ctx, r.pop('display_at'))
            except Exception:
                r['display'] = ''
            if nm:
                r['name'] = nm.upper()
                table[r['name']] = r
        # cache only a filled map: read before the game builds it, every key is 0, and a cached empty map
        # made every row "has no key" for the rest of the run (seen after viewer restarts)
        if any(r['key'] or r['mouse'] for r in table.values()):
            self._keymap_cache = (g.pid, table)
        return table

    def op_keys(self, word=None, mode=None, max=40):
        """The game's hotkey rows (name, key, the menu it works in, what must be selected), without pressing
        anything. word: part of a row name or of the name the hotkey screen shows (farm, idle, wonder)."""
        g = self._game()
        table = self._keymap(g)
        want = {'normal': 0, 'build': 1, 'script': 4}.get(mode, mode)
        rows = [r for r in table.values()
                if (not word or word.upper() in r['name'] or word.upper() in r['display'].upper())
                and (want is None or r['mode'] == int(want))]
        lines = ['%d hotkey rows%s%s' % (len(rows), ' match %r' % word if word else '',
                                         ' in mode %s' % mode if mode is not None else '')]
        for r in rows[:int(max)]:
            lines.append('  %-30s %-12s %-12s %s%s' % (
                r['name'], key_text(r['key'], r['mouse']), MODES.get(r['mode'], 'mode %d' % r['mode']),
                r['display'], self._needs_text(g, r['needs'])))
        if len(rows) > int(max):
            lines.append('  (+%d more; narrow the word or raise --max)' % (len(rows) - int(max)))
        if rows and any(r['mode'] == 1 for r in rows[:int(max)]):
            lines.append('build-menu rows work only while the build menu is open (select a Citizen, then '
                         'OPTION_BUILD, key B, or its button); pressed in normal play the same key means something else')
        return {'rows': [dict(r) for r in rows[:int(max)]], 'lines': lines}

    def _needs_text(self, g, needs):
        if needs in CONDITIONS:
            return ('  [needs %s]' % CONDITIONS[needs]) if CONDITIONS[needs] else ''
        if needs >= 0:
            return '  [needs a %s selected]' % (self.type_name(g, needs) or 'type 0x%X' % needs)
        return '  [condition %d]' % needs

    def type_name(self, g, index, shown=True):
        """A type's name by type index (Atlas nations.html#names-icons): the shown name, else the internal one
        (shown=False: the internal one). Cached per game by (index, shown)."""
        cache = getattr(self, '_type_names', None)
        if not cache or cache[0] != g.pid:
            cache = self._type_names = (g.pid, {})
        key = (index, bool(shown))
        if key in cache[1]:
            return cache[1][key]
        from paths import string_text
        name = None
        try:
            t = 0
            for table in TYPE_TABLES:
                length, _size, _inc, lst = struct.unpack_from('<iihxxI', g.read(table - 0x400000 + g.base + 4, 0x10))
                if lst and 0 <= index < length:
                    t = struct.unpack('<I', g.read(lst + 4 * index, 4))[0]
                    if t:
                        break
            if t:
                ctx = g.ctx()
                name = (string_text(ctx, t + TYPE_SHOWN) if shown else '') or string_text(ctx, t + TYPE_NAME) or None
        except Exception:
            name = None
        cache[1][key] = name
        return name

    def _techs(self, g):
        """techlines.Techs of the running game: its Data\\techrules.xml and alternatenames.xml, the loaded plugins'
        folders first. None when they cannot be read."""
        import mods
        import techlines
        from pathlib import Path
        from common import GAME
        try:
            stems = [Path(p['file']).stem for p in mods.describe(GAME, g.mod_paths()).get('plugins') or ()]
        except Exception:
            stems = []
        try:
            return techlines.cached(GAME, stems)
        except Exception:
            return None

    def _leader_techs(self, g, who):
        """(age index 0..7, {line: levels researched}) of leader who (from 0), from its encoded block (as _players
        reads them); (None, {}) when it cannot be read."""
        try:
            lead = LEADERS_VA + who * LEADER_BYTES - 0x400000 + g.base
            blk = struct.unpack('<I', g.read(lead + LEADER_BLOCK, 4))[0]
            raw = g.read(blk, 0xF8) if blk else None
        except Exception:
            return None, {}
        if not raw:
            return None, {}
        age = struct.unpack_from('<I', raw, 0xDC)[0] ^ AGE_KEY
        words = struct.unpack_from('<4I', raw, TECH_OFF)
        techs = {TECH_LINES[i]: struct.unpack('<i', struct.pack('<I', words[i] ^ TECH_KEY))[0] for i in range(4)}
        return (age if age <= 7 else None), techs

    def _tech_base(self, g, t):
        """A tech's name as techrules.xml has it (the internal name, else the shown one)."""
        return self.type_name(g, t, shown=False) or self.type_name(g, t)

    def _tech_by_shown(self, g, name, lo, hi):
        """A tech's type index from a name the game shows for it in some age ('Thermodynamics' = Written Word in the
        Industrial Age; alternatenames.xml), the player's current age first. None when no tech has that name."""
        import techlines
        techs = self._techs(g)
        bases = techs.bases(name) if techs is not None else set()
        if not bases:
            return None
        try:
            age = self._leader_techs(g, self._seat(g)[1])[0]
        except Exception:
            age = None
        now = sorted(b for b in bases if age is not None and techlines.key(techs.shown(b, age)) == techlines.key(name))
        for b in now + sorted(bases - set(now)):
            for i in range(lo, hi + 1):
                if techlines.key(self._tech_base(g, i) or '') == b:
                    return i
        return None

    def tech_label(self, g, t, who):
        """A tech as leader who (from 0) sees it now: 'Thermodynamics (Science 1, Written Word)' (the game's name for
        it in the player's age, alternatenames.xml); None when it cannot be named."""
        base = self._tech_base(g, t)
        techs = self._techs(g)
        if not base or techs is None:
            return base
        return techs.label(base, self._leader_techs(g, who)[0])

    def tech_next(self, g, t, who):
        """The 'already researched' refusal's tail: the tech's line and level, and the line's next level (named as
        the player sees it now). '' when the tech is on no Library line or nothing can be read."""
        base = self._tech_base(g, t)
        techs = self._techs(g)
        if not base or techs is None:
            return ''
        at = techs.line_of(base)
        if not at:
            return ''
        age, counts = self._leader_techs(g, who)
        return techs.next_text(base, age, counts.get(at[1]) if at[1] else None)

    # -- what the interface shows -------------------------------------------------------------------
    def _ui(self, g):
        """The interface state input can change: its mode, the local selection, the camera."""
        from paths import evaluate, read_number
        ctx = g.ctx()
        out = {}
        try:
            out['mode'] = read_number(ctx, 'MiscAccess::options.mode')
            play = self._seat(g)[0]               # the selection lists go by setup slot
            sel = 'select_groups.select_list.list[%d]' % play
            n = read_number(ctx, sel + '.num')
            out['selected'] = n
            out['who'] = read_number(ctx, sel + '.who')
            ids = []
            if 0 < n <= 128:
                ids = list(struct.unpack('<%dh' % n, g.read(evaluate(ctx, sel + '.list').addr, 2 * n)))
            out['ids'] = ids
            spot = read_number(ctx, 'MiscAccess::options.selecting_spot')
            out['placing'] = read_number(ctx, 'MiscAccess::options.opt.object') if spot else None
            out['camera'] = (round(read_number(ctx, 'MiscAccess::camera.loc_x')),
                             round(read_number(ctx, 'MiscAccess::camera.loc_y')))
        except Exception as e:
            out['error'] = str(e)
        return out

    @staticmethod
    def ui_changes(op, args, before, after):
        """Sentences on what an input changed in the interface, and whether it seems to have done nothing."""
        if 'error' in before or 'error' in after or not before or not after:
            return [], None
        said = []
        if before.get('mode') != after.get('mode'):
            said.append('interface: %s -> %s' % (MODES.get(before['mode'], before['mode']),
                                                 MODES.get(after['mode'], after['mode'])))
        if before.get('placing') != after.get('placing'):
            said.append('placing: %s' % ('%s - click the map where it goes (right click or Esc cancels)'
                                         % after.get('placing_name', 'type %s' % after['placing'])
                                         if after.get('placing') else 'no longer placing a building'))
        if before.get('selected') != after.get('selected') or before.get('ids') != after.get('ids'):
            said.append('selection: %d -> %d object(s)' % (before['selected'], after['selected']))
        cb, ca = before.get('camera'), after.get('camera')
        moved = cb and ca and (abs(cb[0] - ca[0]) > 1 or abs(cb[1] - ca[1]) > 1)
        if moved:
            said.append('THE CAMERA MOVED by (%d, %d): positions taken from an earlier picture are off now; '
                        'look again before clicking' % (ca[0] - cb[0], ca[1] - cb[1]))
        nothing = None
        if not said and op in ('click', 'drag') and (args or {}).get('button', 'left') == 'left':
            if after.get('placing'):
                # placement goes on after a valid spot while Shift is held, and after an invalid one always
                nothing = ('still placing %s: with Shift held a valid spot gets a foundation and placement goes on; '
                           'an invalid one says why in the tooltip (look to tell which)' % (
                               after.get('placing_name') or 'a building'))
            else:
                nothing = ('no change seen: the selection, the interface mode and the camera are as before (the '
                           'click may have hit nothing; a button that opens nothing new also looks like this)')
        return said, nothing

