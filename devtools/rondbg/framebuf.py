"""The capture DLL's shared memory (capture/rondbg_cap.c): the daemon's reader, and a writer for tests.

Layout: a 128-byte header of 32 little-endian u32 fields, then two JPEG slots and one PNG slot of
8 MiB each. The JPEG slots are a seqlock: the writer encodes into the slot readers are not on, makes
`seq` odd, updates the header, makes it even. A reader copies the current slot and checks `seq` did
not move. A screenshot is a request counter: the reader bumps `shot_req`, the DLL writes the PNG
and sets `shot_done` to it.
"""
import mmap
import struct
import time
from collections import namedtuple

MAGIC = 0x46424452          # 'RDBF'
HEADER_BYTES = 128
SLOT_BYTES = 8 << 20
MAP_BYTES = HEADER_BYTES + 3 * SLOT_BYTES
HEADER_FIELDS = ('magic', 'version', 'seq', 'width', 'height', 'game_frame', 'time_lo', 'time_hi', 'size',
                 'slot', 'wanted', 'rate', 'quality', 'shot_req', 'shot_done', 'error', 'png_size',
                 'png_width', 'png_height', 'png_frame', 'copied', 'encoded', 'encode_ms', 'copy_us',
                 'error_hr', 'format', 'crop_x', 'crop_y', 'crop_w', 'crop_h', 'shot_w', 'shot_q')
_OFF = {k: i * 4 for i, k in enumerate(HEADER_FIELDS)}
ERRORS = {1: 'shared memory could not be mapped', 2: 'the back buffer has a pixel format capture does not read',
          3: 'a D3D11 call failed', 4: 'WIC (the image encoder) could not start',
          5: 'the frame did not fit its 8 MiB slot', 6: 'the encoder thread could not start'}

Frame = namedtuple('Frame', 'seq width height game_frame time_ms kind data')


def map_name(pid):
    """The shared memory's name for the game process pid."""
    return 'Local\\rondbg-frame-%d' % pid


def error_text(code, hr):
    """The header's error code and HRESULT (for code 2 the DXGI format) as text; None for no error."""
    if not code:
        return None
    what = ERRORS.get(code, 'error %d' % code)
    if code == 2:
        return '%s (DXGI format %d)' % (what, hr)
    return '%s (0x%08x)' % (what, hr & 0xFFFFFFFF)


class _Shared:
    """The mapped frame memory: header fields by name, and the slots."""
    def __init__(self, name):
        self.name = name
        self.mm = mmap.mmap(-1, MAP_BYTES, tagname=name)

    def get(self, field):
        return struct.unpack_from('<I', self.mm, _OFF[field])[0]

    def put(self, field, value):
        struct.pack_into('<I', self.mm, _OFF[field], value & 0xFFFFFFFF)

    def header(self):
        vals = struct.unpack_from('<32I', self.mm, 0)
        return dict(zip(HEADER_FIELDS, vals))

    def slot(self, i, n):
        """The first n bytes of slot i (0 and 1 JPEG, 2 PNG)."""
        start = HEADER_BYTES + i * SLOT_BYTES
        return bytes(self.mm[start:start + n])

    def close(self):
        try:
            self.mm.close()
        except (BufferError, ValueError):
            pass


class FrameReader(_Shared):
    """The daemon's side: frames and screenshots from the capture DLL."""
    def __init__(self, pid=None, name=None):
        super().__init__(name or map_name(pid))

    def ready(self):
        """The DLL has set the header up."""
        return self.get('magic') == MAGIC

    def error(self):
        """The DLL's error as text, or None."""
        h = self.header()
        return error_text(h['error'], h['error_hr'])

    def want(self, on, rate=15, quality=80):
        """Ask for JPEG frames (on) at rate a second (1-60) and JPEG quality (1-100), or stop them."""
        self.put('rate', max(1, min(60, int(rate))))
        self.put('quality', max(1, min(100, int(quality))))
        self.put('wanted', 1 if on else 0)

    def _read_jpeg(self):
        """The current JPEG frame, or None while the writer is mid-update or moved on during the copy."""
        seq_before = self.get('seq')
        if seq_before & 1 or not seq_before:
            return None
        h = self.header()
        if not h['size'] or h['size'] > SLOT_BYTES:
            return None
        data = self.slot(h['slot'], h['size'])
        if self.get('seq') != seq_before:
            return None
        return Frame(seq_before, h['width'], h['height'], h['game_frame'], h['time_lo'] | h['time_hi'] << 32, 'jpeg',
                     data)

    def latest(self, timeout_s=1.0, after=None):
        """The newest JPEG frame (one newer than seq `after` if given), or None by the deadline."""
        end = time.time() + timeout_s
        while True:
            f = self._read_jpeg()
            if f and (after is None or f.seq != after):
                return f
            if time.time() >= end:
                return None
            time.sleep(0.005)

    def request_png(self, timeout_s=5.0, crop=None, width=0, jpeg=0):
        """The next drawn frame as PNG; crop (x, y, w, h) asks for that part only (capture DLL version 2);
        width resizes the part to that many pixels wide, and jpeg 1..100 encodes JPEG at that quality
        instead of PNG (version 3)."""
        x, y, w, h = crop or (0, 0, 0, 0)
        for k, v in (('crop_x', x), ('crop_y', y), ('crop_w', w), ('crop_h', h), ('shot_w', width or 0),
                     ('shot_q', jpeg or 0)):
            self.put(k, max(0, int(v)))
        req = (self.get('shot_req') + 1) & 0xFFFFFFFF or 1
        self.put('shot_req', req)
        end = time.time() + timeout_s
        while time.time() < end:
            if self.get('shot_done') == req:
                h = self.header()
                if not h['png_size']:           # version 4: this shot could not be made (a 4K PNG), capture goes on
                    raise RuntimeError('screenshot failed: ' + error_text(5, h['error_hr']))
                return Frame(req, h['png_width'], h['png_height'], h['png_frame'], int(time.time() * 1000), 'png',
                             self.slot(2, h['png_size']))
            err = self.error()
            if err:
                raise RuntimeError('screenshot failed: ' + err)
            time.sleep(0.01)
        raise TimeoutError('no screenshot within %.1f s: the game drew no frame (paused drawing, a load, or '
                           'capture not running)' % timeout_s)


class FrameWriter(_Shared):
    """What the DLL does, for tests."""
    def __init__(self, name):
        super().__init__(name)
        self.put('magic', MAGIC)
        self.put('version', 1)

    def begin(self):
        self.put('seq', self.get('seq') + 1)

    def end(self):
        self.put('seq', self.get('seq') + 1)

    def write_jpeg(self, data, w, h, frame):
        slot = self.get('slot') ^ 1
        start = HEADER_BYTES + slot * SLOT_BYTES
        self.mm[start:start + len(data)] = data
        self.begin()
        t = int(time.time() * 1000)
        for k, v in (('width', w), ('height', h), ('game_frame', frame), ('time_lo', t), ('time_hi', t >> 32),
                     ('size', len(data)), ('slot', slot)):
            self.put(k, v)
        self.end()

    def write_png(self, data, w, h, frame, req):
        start = HEADER_BYTES + 2 * SLOT_BYTES
        self.mm[start:start + len(data)] = data
        for k, v in (('png_size', len(data)), ('png_width', w), ('png_height', h), ('png_frame', frame)):
            self.put(k, v)
        self.put('shot_done', req)

    def fail_png(self, req, hr):
        """A shot that could not be made (capture DLL version 4)."""
        self.put('png_size', 0)
        self.put('error_hr', hr)
        self.put('shot_done', req)


# -- audio shared memory (Local\rondbg-audio-<pid>) ---------------------------------------------
AUDIO_MAGIC = 0x41424452            # 'RDBA'
AUDIO_HEADER_BYTES = 64
AUDIO_RING_FRAMES = 1 << 18         # 262,144 stereo frames = 1 MiB (~5.46 s at 48 kHz)
AUDIO_FRAME_BYTES = 4               # 2 channels * s16le
AUDIO_RING_BYTES = AUDIO_RING_FRAMES * AUDIO_FRAME_BYTES
AUDIO_MAP_BYTES = AUDIO_HEADER_BYTES + AUDIO_RING_BYTES
AUDIO_FIELDS = ('magic', 'version', 'wanted', 'mute_host', 'sample_rate', 'channels', 'seq',
                'write_lo', 'write_hi', 'hook_state', 'callbacks', 'active_cbs', 'peak_q15',
                'error_hr', 'ds_buffers', 'reserved')
_AUDIO_OFF = {k: i * 4 for i, k in enumerate(AUDIO_FIELDS)}
AUDIO_STATES = {0: 'waiting', 1: 'hooked', 2: 'no_device', 3: 'failed', 4: 'off'}

AudioChunk = namedtuple('AudioChunk', 'end_pos sample_rate channels data')


def audio_map_name(pid):
    return 'Local\\rondbg-audio-%d' % pid


def audio_error_text(state, hr):
    if state == 2:
        return 'no default Windows audio output device'
    if state == 3:
        return 'WASAPI hook failed (0x%08x)' % (hr & 0xFFFFFFFF)
    return None


class _AudioShared:
    """The mapped audio memory: header fields by name, then the ring of stereo s16le frames."""
    def __init__(self, name):
        self.name = name
        self.mm = mmap.mmap(-1, AUDIO_MAP_BYTES, tagname=name)

    def get(self, field):
        return struct.unpack_from('<I', self.mm, _AUDIO_OFF[field])[0]

    def put(self, field, value):
        struct.pack_into('<I', self.mm, _AUDIO_OFF[field], value & 0xFFFFFFFF)

    def header(self):
        vals = struct.unpack_from('<16I', self.mm, 0)
        return dict(zip(AUDIO_FIELDS, vals))

    def close(self):
        try:
            self.mm.close()
        except (BufferError, ValueError):
            pass


class AudioReader(_AudioShared):
    """The daemon's side: the game's sound from the capture DLL's ring."""
    def __init__(self, pid=None, name=None):
        super().__init__(name or audio_map_name(pid))

    def ready(self):
        """The DLL has set the header up."""
        return self.get('magic') == AUDIO_MAGIC

    def want(self, on):
        """Ask the DLL to copy the game's sound into the ring, or stop."""
        self.put('wanted', 1 if on else 0)

    def write_state(self):
        """(write_pos, sample_rate, channels) read consistently under `seq`, or None if mid-write."""
        for _ in range(4):
            seq_before = self.get('seq')
            if seq_before & 1:
                continue
            h = self.header()
            if self.get('seq') == seq_before:
                return h['write_lo'] | (h['write_hi'] << 32), h['sample_rate'], h['channels'] or 2
        return None

    def read_since(self, pos, max_frames=8192):
        """Stereo s16le frames written since `pos`, or None when nothing new is ready."""
        state = self.write_state()
        if not state:
            return None
        write_pos, rate, channels = state
        if not rate or write_pos <= pos:
            return None
        max_lag = min(AUDIO_RING_FRAMES // 2, max(2048, rate // 4))
        if pos < 0 or write_pos - pos > max_lag:
            pos = max(0, write_pos - max(480, rate // 25))  # stay near live (~40 ms), never stale
        avail = min(write_pos - pos, max_frames)
        if avail <= 0:
            return None
        idx = pos & (AUDIO_RING_FRAMES - 1)
        first = min(avail, AUDIO_RING_FRAMES - idx)
        off0 = AUDIO_HEADER_BYTES + idx * AUDIO_FRAME_BYTES
        data = bytes(self.mm[off0:off0 + first * AUDIO_FRAME_BYTES])
        rest = avail - first
        if rest:
            data += bytes(self.mm[AUDIO_HEADER_BYTES:AUDIO_HEADER_BYTES + rest * AUDIO_FRAME_BYTES])
        state_after = self.write_state()
        if state_after and state_after[0] - pos > AUDIO_RING_FRAMES:    # the writer lapped the copy: stale
            return None
        return AudioChunk(pos + avail, rate, channels, data)

    def next_chunk(self, after=None, timeout_s=0.5):
        """Wait up to timeout_s for the next chunk of stereo PCM after frame position `after`."""
        if after is None:
            state = self.write_state()
            if state and state[1]:
                after = max(0, state[0] - max(480, state[1] // 50))
            else:
                after = 0
        end = time.time() + timeout_s
        while True:
            state = self.write_state()
            min_batch = max(240, (state[1] // 100) if state and state[1] else 480)
            if state and state[0] - after >= min_batch:
                chunk = self.read_since(after)
                if chunk:
                    return chunk
            if time.time() >= end:
                return self.read_since(after)
            time.sleep(0.015)


class AudioWriter(_AudioShared):
    """Test writer matching rondbg_cap.c's audio ring."""
    def __init__(self, name, sample_rate=48000):
        super().__init__(name)
        self.wpos = 0
        self.put('version', 1)
        self.put('channels', 2)
        self.put('sample_rate', sample_rate)
        self.put('hook_state', 1)
        self.put('magic', AUDIO_MAGIC)

    def begin(self):
        self.put('seq', self.get('seq') + 1)

    def end(self):
        self.put('seq', self.get('seq') + 1)

    def write_pcm(self, pcm, sample_rate=None):
        """Append stereo s16le frames to the ring (wrapping at its end) and publish the new write position."""
        if len(pcm) % AUDIO_FRAME_BYTES:
            raise ValueError('stereo s16le data must be a multiple of 4 bytes')
        frames = len(pcm) // AUDIO_FRAME_BYTES
        if frames > AUDIO_RING_FRAMES:
            pcm = pcm[-AUDIO_RING_BYTES:]
            frames = AUDIO_RING_FRAMES
        idx = self.wpos & (AUDIO_RING_FRAMES - 1)
        first = min(frames, AUDIO_RING_FRAMES - idx)
        off0 = AUDIO_HEADER_BYTES + idx * AUDIO_FRAME_BYTES
        n0 = first * AUDIO_FRAME_BYTES
        self.mm[off0:off0 + n0] = pcm[:n0]
        if frames > first:
            self.mm[AUDIO_HEADER_BYTES:AUDIO_HEADER_BYTES + (frames - first) * AUDIO_FRAME_BYTES] = pcm[n0:]
        self.wpos += frames
        self.begin()
        if sample_rate is not None:
            self.put('sample_rate', int(sample_rate))
        self.put('write_lo', self.wpos)
        self.put('write_hi', self.wpos >> 32)
        self.end()
        self.put('callbacks', self.get('callbacks') + 1)

