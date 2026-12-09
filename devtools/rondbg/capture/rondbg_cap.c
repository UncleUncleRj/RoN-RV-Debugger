/* rondbg_cap.dll: copies the game's D3D11 frames and WASAPI audio into named shared memory.
 *
 * Loaded by rondbg's Frida agent (never from the game folder).
 * - Video: cap_on_flip() runs on the game's main thread at the top of D3D11GLSys::flip, before Present,
 *   copying into a ring of three staging textures and mapping finished ones without waiting for the GPU;
 *   the worker thread encodes JPEG (stream) or PNG (screenshot) with WIC into Local\rondbg-frame-<pid>.
 * - Audio: the worker thread hooks IDirectSound::CreateSoundBuffer (adding DSBCAPS_GLOBALFOCUS so buffers
 *   still mix while the window is cloaked in the background) and WASAPI's IAudioClient / IAudioRenderClient
 *   vtables. ReleaseBuffer converts mixed audio to stereo 16-bit PCM in Local\rondbg-audio-<pid> while
 *   wanted, and passes AUDCLNT_BUFFERFLAGS_SILENT when mute_host is set so the host PC stays silent.
 * Layouts: framebuf.py and notes/headless-play.md.
 */
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <initguid.h>
#include <d3d11.h>
#include <dxgi.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <dsound.h>
#include <wincodec.h>
#include <ocidl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

#define EXPORT __declspec(dllexport)

/* -- video shared memory (Local\rondbg-frame-<pid>) ------------------------------------------- */
#define CAP_MAGIC 0x46424452u   /* 'RDBF' */
#define CAP_VERSION 4u   /* 2: crop_* for PNG requests; 3: shot_w (resize) and shot_q (JPEG); 4: a shot that
                            cannot be made is answered (png_size 0), capture goes on */
#define HEADER_BYTES 128u
#define SLOT_BYTES (8u << 20)
#define MAP_BYTES (HEADER_BYTES + 3u * SLOT_BYTES)   /* two JPEG slots, one PNG slot */

typedef struct {
    volatile uint32_t magic, version;
    volatile uint32_t seq;            /* JPEG seqlock: odd while the header is being changed */
    volatile uint32_t width, height, game_frame;
    volatile uint32_t time_lo, time_hi;
    volatile uint32_t size, slot;
    volatile uint32_t wanted, rate, quality;   /* written by the reader */
    volatile uint32_t shot_req;                /* reader: bump to ask for a PNG */
    volatile uint32_t shot_done;               /* writer: = shot_req once the PNG is in its slot */
    volatile uint32_t error;                   /* 0, or why capture stopped */
    volatile uint32_t png_size, png_width, png_height, png_frame;
    volatile uint32_t copied, encoded, encode_ms, copy_us;
    volatile uint32_t error_hr, format;
    volatile uint32_t crop_x, crop_y, crop_w, crop_h;   /* reader: the part of the frame the next PNG holds */
    volatile uint32_t shot_w;   /* reader: the next shot's width, the crop resized to it (0: as it is) */
    volatile uint32_t shot_q;   /* reader: 0 = PNG, 1..100 = JPEG at that quality */
} CapHeader;

enum { ERR_NONE, ERR_MAP, ERR_FORMAT, ERR_D3D, ERR_WIC, ERR_TOO_BIG, ERR_THREAD };

static HANDLE g_map;
static CapHeader *g_hdr;
static uint8_t *g_slots;              /* slot 0, slot 1 (JPEG), slot 2 (PNG) */
static HANDLE g_ready_event;          /* "a frame was written": for readers that wait */

/* -- audio shared memory (Local\rondbg-audio-<pid>) ------------------------------------------- */
#define AUD_MAGIC 0x41424452u         /* 'RDBA' */
#define AUD_VERSION 1u
#define AUD_HEADER_BYTES 64u
#define AUD_RING_FRAMES (1u << 18)    /* 262,144 stereo frames = 1 MiB (~5.46 s at 48 kHz) */
#define AUD_FRAME_BYTES 4u            /* 2 channels * int16_t */
#define AUD_RING_BYTES (AUD_RING_FRAMES * AUD_FRAME_BYTES)
#define AUD_MAP_BYTES (AUD_HEADER_BYTES + AUD_RING_BYTES)

enum { AUD_WAITING = 0, AUD_HOOKED = 1, AUD_NO_DEVICE = 2, AUD_FAILED = 3, AUD_OFF = 4 };

typedef struct {
    volatile uint32_t magic, version;
    volatile uint32_t wanted;         /* reader: >0 while a viewer stream listens */
    volatile uint32_t mute_host;      /* writer: 1 silences WASAPI output on the host PC */
    volatile uint32_t sample_rate;    /* output PCM rate in Hz (<= 48000) */
    volatile uint32_t channels;       /* always 2 (stereo s16le) */
    volatile uint32_t seq;            /* seqlock: odd while write_lo/write_hi/sample_rate update */
    volatile uint32_t write_lo;       /* monotonic stereo frames written (low 32 bits) */
    volatile uint32_t write_hi;       /* monotonic stereo frames written (high 32 bits) */
    volatile uint32_t hook_state;     /* AUD_WAITING / AUD_HOOKED / AUD_NO_DEVICE / AUD_FAILED */
    volatile uint32_t callbacks;      /* total ReleaseBuffer calls seen */
    volatile uint32_t active_cbs;     /* callbacks with non-silent game samples */
    volatile uint32_t peak_q15;       /* recent peak amplitude 0..32767 */
    volatile uint32_t error_hr;       /* HRESULT when hook_state == AUD_FAILED */
    volatile uint32_t ds_buffers;     /* secondary DirectSound buffers given DSBCAPS_GLOBALFOCUS */
    volatile uint32_t reserved;
} AudHeader;

static HANDLE g_aud_map;
static AudHeader *g_aud;
static int16_t *g_aud_ring;           /* AUD_RING_FRAMES * 2 int16_t samples */
static uint64_t g_aud_wpos;
static HANDLE g_init_event;
static int g_want_audio_hooks;

DEFINE_GUID(CLSID_MMDeviceEnumerator_cap, 0xBCDE0395, 0xE52F, 0x467C, 0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E);
DEFINE_GUID(IID_IMMDeviceEnumerator_cap,  0xA95664D2, 0x9614, 0x4F35, 0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6);
DEFINE_GUID(IID_IAudioClient_cap,         0x1CB9AD4C, 0xDBFA, 0x4c32, 0xB1, 0x78, 0xC2, 0xF5, 0x68, 0xA7, 0x03, 0xB2);
DEFINE_GUID(IID_IAudioRenderClient_cap,   0xF294ACFC, 0x3146, 0x4483, 0xA7, 0xBF, 0xAD, 0xDC, 0xA7, 0xC2, 0x60, 0xE2);
DEFINE_GUID(CLSID_DirectSound_cap,        0x47D4D946, 0x62E8, 0x11CF, 0x93, 0xBC, 0x44, 0x45, 0x53, 0x54, 0x00, 0x00);
DEFINE_GUID(IID_IDirectSound_cap,         0x279AFA83, 0x4981, 0x11CE, 0xA5, 0x21, 0x00, 0x20, 0xAF, 0x0B, 0xE5, 0x60);
DEFINE_GUID(CLSID_DirectSound8_cap,       0x3901CC3F, 0x84B5, 0x4FA4, 0xBA, 0x35, 0xAA, 0x81, 0x72, 0xB8, 0xA0, 0x9B);
DEFINE_GUID(IID_IDirectSound8_cap,        0xC50A7E93, 0xF395, 0x4834, 0x9E, 0xF6, 0x7F, 0xA9, 0x9D, 0xE5, 0x09, 0x66);

typedef struct {
    uint32_t in_rate, out_rate, step;
    uint16_t ch, bits, align, kind;   /* kind: 1 = PCM16, 3 = FLOAT32, 0 = unsupported */
} AudioFmt;

#define AUD_SLOTS 16
typedef struct { void *ac; AudioFmt fmt; } AcSlot;
typedef struct { void *rc; AudioFmt fmt; BYTE *last_buf; } RcSlot;

static CRITICAL_SECTION g_aud_lock;
static AcSlot g_ac_slots[AUD_SLOTS];
static RcSlot g_rc_slots[AUD_SLOTS];
static int g_ac_next, g_rc_next;
static AudioFmt g_default_fmt;
static void *g_primary_rc;
static uint32_t g_primary_silent;
static volatile int g_in_probe;

typedef HRESULT (STDMETHODCALLTYPE *PFN_CreateSoundBuffer)(IDirectSound *, LPCDSBUFFERDESC, LPDIRECTSOUNDBUFFER *, LPUNKNOWN);
typedef HRESULT (STDMETHODCALLTYPE *PFN_AC_Initialize)(IAudioClient *, AUDCLNT_SHAREMODE, DWORD, REFERENCE_TIME, REFERENCE_TIME, const WAVEFORMATEX *, LPCGUID);
typedef HRESULT (STDMETHODCALLTYPE *PFN_AC_GetService)(IAudioClient *, REFIID, void **);
typedef HRESULT (STDMETHODCALLTYPE *PFN_RC_GetBuffer)(IAudioRenderClient *, UINT32, BYTE **);
typedef HRESULT (STDMETHODCALLTYPE *PFN_RC_ReleaseBuffer)(IAudioRenderClient *, UINT32, DWORD);

static PFN_CreateSoundBuffer g_orig_csb, g_orig_csb8;
static PFN_AC_Initialize g_orig_ac_init;
static PFN_AC_GetService g_orig_ac_svc;
static PFN_RC_GetBuffer g_orig_rc_get;
static PFN_RC_ReleaseBuffer g_orig_rc_rel;

static AudioFmt parse_wfx(const WAVEFORMATEX *w)
{
    AudioFmt f;
    memset(&f, 0, sizeof f);
    if (!w || !w->nSamplesPerSec || !w->nChannels || !w->nBlockAlign)
        return f;
    uint16_t tag = w->wFormatTag;
    if (tag == 0xFFFEu && w->cbSize >= 22) {
        /* WAVEFORMATEXTENSIBLE: SubFormat GUID starts at byte offset 24 */
        uint32_t sub = *(const uint32_t *)((const uint8_t *)w + 24);
        tag = (sub == 1u || sub == 3u) ? (uint16_t)sub : 0u;
    }
    f.in_rate = w->nSamplesPerSec;
    f.step = 1;
    while (f.in_rate / f.step > 48000u)
        f.step++;
    f.out_rate = f.in_rate / f.step;
    f.ch = w->nChannels;
    f.bits = w->wBitsPerSample;
    f.align = w->nBlockAlign;
    if (tag == 3u && w->wBitsPerSample == 32 && w->nBlockAlign >= w->nChannels * 4u)
        f.kind = 3;
    else if (tag == 1u && w->wBitsPerSample == 16 && w->nBlockAlign >= w->nChannels * 2u)
        f.kind = 1;
    return f;
}

static int patch_vtbl(void **vtbl, int idx, void *hook, void **orig_out)
{
    DWORD oldp = 0;
    if (!VirtualProtect(&vtbl[idx], sizeof(void *), PAGE_EXECUTE_READWRITE, &oldp))
        return 0;
    if (orig_out && !*orig_out)
        *orig_out = vtbl[idx];
    vtbl[idx] = hook;
    VirtualProtect(&vtbl[idx], sizeof(void *), oldp, &oldp);
    return 1;
}

static HRESULT STDMETHODCALLTYPE hook_csb_common(PFN_CreateSoundBuffer fn, IDirectSound *self,
                                                 LPCDSBUFFERDESC desc, LPDIRECTSOUNDBUFFER *ppBuf, LPUNKNOWN unk)
{
    uint8_t copy_buf[64];
    if (desc && desc->dwSize >= 20 && desc->dwSize <= sizeof(copy_buf) && !(desc->dwFlags & DSBCAPS_PRIMARYBUFFER)) {
        memcpy(copy_buf, desc, desc->dwSize);
        ((DSBUFFERDESC *)copy_buf)->dwFlags |= DSBCAPS_GLOBALFOCUS;
        HRESULT hr = fn(self, (LPCDSBUFFERDESC)copy_buf, ppBuf, unk);
        if (SUCCEEDED(hr)) {
            if (g_aud)
                InterlockedIncrement((volatile LONG *)&g_aud->ds_buffers);
            return hr;
        }
    }
    return fn(self, desc, ppBuf, unk);
}

static HRESULT STDMETHODCALLTYPE hook_csb(IDirectSound *s, LPCDSBUFFERDESC d, LPDIRECTSOUNDBUFFER *p, LPUNKNOWN u)
{
    return hook_csb_common(g_orig_csb, s, d, p, u);
}

static HRESULT STDMETHODCALLTYPE hook_csb8(IDirectSound *s, LPCDSBUFFERDESC d, LPDIRECTSOUNDBUFFER *p, LPUNKNOWN u)
{
    return hook_csb_common(g_orig_csb8, s, d, p, u);
}

static HRESULT STDMETHODCALLTYPE hook_ac_init(IAudioClient *self, AUDCLNT_SHAREMODE mode, DWORD flags,
                                              REFERENCE_TIME dur, REFERENCE_TIME per,
                                              const WAVEFORMATEX *wfx, LPCGUID sess)
{
    HRESULT hr = g_orig_ac_init(self, mode, flags, dur, per, wfx, sess);
    if (SUCCEEDED(hr) && !g_in_probe && wfx) {
        AudioFmt f = parse_wfx(wfx);
        EnterCriticalSection(&g_aud_lock);
        AcSlot *slot = NULL;
        for (int i = 0; i < AUD_SLOTS; i++) {
            if (g_ac_slots[i].ac == (void *)self) { slot = &g_ac_slots[i]; break; }
        }
        if (!slot) {
            slot = &g_ac_slots[g_ac_next];
            g_ac_next = (g_ac_next + 1) % AUD_SLOTS;
        }
        slot->ac = (void *)self;
        slot->fmt = f;
        if (g_aud && f.out_rate) {
            g_aud->sample_rate = f.out_rate;
            g_aud->channels = 2;
        }
        LeaveCriticalSection(&g_aud_lock);
    }
    return hr;
}

static HRESULT STDMETHODCALLTYPE hook_ac_svc(IAudioClient *self, REFIID riid, void **ppv)
{
    HRESULT hr = g_orig_ac_svc(self, riid, ppv);
    if (SUCCEEDED(hr) && !g_in_probe && ppv && *ppv && riid && IsEqualGUID(riid, &IID_IAudioRenderClient_cap)) {
        EnterCriticalSection(&g_aud_lock);
        AudioFmt f = g_default_fmt;
        for (int i = 0; i < AUD_SLOTS; i++) {
            if (g_ac_slots[i].ac == (void *)self && g_ac_slots[i].fmt.out_rate) {
                f = g_ac_slots[i].fmt;
                break;
            }
        }
        RcSlot *rs = NULL;
        for (int i = 0; i < AUD_SLOTS; i++) {
            if (g_rc_slots[i].rc == *ppv) { rs = &g_rc_slots[i]; break; }
        }
        if (!rs) {
            rs = &g_rc_slots[g_rc_next];
            g_rc_next = (g_rc_next + 1) % AUD_SLOTS;
        }
        rs->rc = *ppv;
        rs->fmt = f;
        rs->last_buf = NULL;
        g_primary_rc = *ppv;
        g_primary_silent = 0;
        LeaveCriticalSection(&g_aud_lock);
    }
    return hr;
}

static RcSlot *find_rc_locked(void *rc)
{
    for (int i = 0; i < AUD_SLOTS; i++) {
        if (g_rc_slots[i].rc == rc)
            return &g_rc_slots[i];
    }
    RcSlot *rs = &g_rc_slots[g_rc_next];
    g_rc_next = (g_rc_next + 1) % AUD_SLOTS;
    rs->rc = rc;
    rs->fmt = g_default_fmt;
    rs->last_buf = NULL;
    if (!g_primary_rc)
        g_primary_rc = rc;
    return rs;
}

static HRESULT STDMETHODCALLTYPE hook_rc_get(IAudioRenderClient *self, UINT32 frames, BYTE **ppData)
{
    HRESULT hr = g_orig_rc_get(self, frames, ppData);
    if (SUCCEEDED(hr) && !g_in_probe && ppData) {
        EnterCriticalSection(&g_aud_lock);
        RcSlot *rs = find_rc_locked((void *)self);
        rs->last_buf = *ppData;
        LeaveCriticalSection(&g_aud_lock);
    }
    return hr;
}

static inline int16_t f32_to_s16(float x)
{
    if (!(x == x))
        return 0;
    if (x >= 1.0f)
        return 32767;
    if (x <= -1.0f)
        return -32768;
    int v = (int)(x * 32767.0f);
    return (int16_t)(v > 32767 ? 32767 : (v < -32768 ? -32768 : v));
}

static uint32_t measure_and_push(const BYTE *buf, UINT32 frames, DWORD flags, const AudioFmt *f, int write_ring)
{
    if (!f->kind || !f->step || !f->out_rate)
        return 0;
    UINT32 out_n = frames / f->step;
    if (!out_n)
        return 0;
    int silent = (flags & AUDCLNT_BUFFERFLAGS_SILENT) || !buf;
    uint32_t peak = 0;
    uint64_t wpos = g_aud_wpos;
    if (silent) {
        if (write_ring && g_aud_ring) {
            for (UINT32 o = 0; o < out_n; o++) {
                size_t idx = (size_t)((wpos + o) & (AUD_RING_FRAMES - 1u)) * 2u;
                g_aud_ring[idx] = 0;
                g_aud_ring[idx + 1] = 0;
            }
        }
    } else if (f->kind == 3) {
        for (UINT32 o = 0; o < out_n; o++) {
            const float *p = (const float *)(buf + (size_t)(o * f->step) * f->align);
            int16_t l = f32_to_s16(p[0]);
            int16_t r = f->ch >= 2 ? f32_to_s16(p[1]) : l;
            uint32_t al = (uint32_t)(l < 0 ? -(int)l : (int)l);
            uint32_t ar = (uint32_t)(r < 0 ? -(int)r : (int)r);
            if (al > peak) peak = al;
            if (ar > peak) peak = ar;
            if (write_ring && g_aud_ring) {
                size_t idx = (size_t)((wpos + o) & (AUD_RING_FRAMES - 1u)) * 2u;
                g_aud_ring[idx] = l;
                g_aud_ring[idx + 1] = r;
            }
        }
    } else {
        for (UINT32 o = 0; o < out_n; o++) {
            const int16_t *p = (const int16_t *)(buf + (size_t)(o * f->step) * f->align);
            int16_t l = p[0];
            int16_t r = f->ch >= 2 ? p[1] : l;
            uint32_t al = (uint32_t)(l < 0 ? -(int)l : (int)l);
            uint32_t ar = (uint32_t)(r < 0 ? -(int)r : (int)r);
            if (al > peak) peak = al;
            if (ar > peak) peak = ar;
            if (write_ring && g_aud_ring) {
                size_t idx = (size_t)((wpos + o) & (AUD_RING_FRAMES - 1u)) * 2u;
                g_aud_ring[idx] = l;
                g_aud_ring[idx + 1] = r;
            }
        }
    }
    if (write_ring && g_aud) {
        uint64_t next = wpos + out_n;
        g_aud_wpos = next;
        g_aud->seq++;
        MemoryBarrier();
        g_aud->sample_rate = f->out_rate;
        g_aud->channels = 2;
        g_aud->write_lo = (uint32_t)next;
        g_aud->write_hi = (uint32_t)(next >> 32);
        MemoryBarrier();
        g_aud->seq++;
    }
    return peak;
}

static HRESULT STDMETHODCALLTYPE hook_rc_rel(IAudioRenderClient *self, UINT32 frames, DWORD flags)
{
    if (g_in_probe || !g_aud)
        return g_orig_rc_rel(self, frames, flags);
    BYTE *buf = NULL;
    AudioFmt fmt;
    int mute = (int)g_aud->mute_host;
    EnterCriticalSection(&g_aud_lock);
    RcSlot *rs = find_rc_locked((void *)self);
    buf = rs->last_buf;
    rs->last_buf = NULL;
    fmt = rs->fmt;
    g_aud->callbacks++;
    int is_prim = (g_primary_rc == (void *)self);
    int want = is_prim && (g_aud->wanted != 0);
    uint32_t peak = measure_and_push(buf, frames, flags, &fmt, want);
    if (!is_prim && peak > 4u && g_primary_silent > 5u) {
        g_primary_rc = (void *)self;
        is_prim = 1;
        if (g_aud->wanted != 0)
            measure_and_push(buf, frames, flags, &fmt, 1);
    }
    if (is_prim) {
        if (peak > 4u) {
            g_aud->active_cbs++;
            g_primary_silent = 0;
        } else {
            g_primary_silent++;
        }
        uint32_t decayed = (g_aud->peak_q15 * 7u) >> 3;
        g_aud->peak_q15 = peak > decayed ? peak : decayed;
    }
    LeaveCriticalSection(&g_aud_lock);

    if (mute) {
        if (buf && frames > 0 && fmt.align > 0 && fmt.align <= 64)
            memset(buf, 0, (size_t)frames * fmt.align);
        return g_orig_rc_rel(self, frames, AUDCLNT_BUFFERFLAGS_SILENT);
    }
    return g_orig_rc_rel(self, frames, flags);
}

static void init_audio_hooks(void)
{
    if (!g_aud || !g_want_audio_hooks)
        return;
    g_in_probe = 1;
    /* Pin both DLLs so their COM vtables stay mapped for the whole process lifetime */
    LoadLibraryW(L"dsound.dll");
    LoadLibraryW(L"AudioSes.dll");

    IDirectSound *ds = NULL;
    IDirectSound8 *ds8 = NULL;
    CoCreateInstance(&CLSID_DirectSound_cap, NULL, CLSCTX_INPROC_SERVER, &IID_IDirectSound_cap, (void **)&ds);
    CoCreateInstance(&CLSID_DirectSound8_cap, NULL, CLSCTX_INPROC_SERVER, &IID_IDirectSound8_cap, (void **)&ds8);
    if (ds)
        patch_vtbl(*(void ***)ds, 3, (void *)hook_csb, (void **)&g_orig_csb);
    if (ds8 && (!ds || *(void **)ds8 != *(void **)ds))
        patch_vtbl(*(void ***)ds8, 3, (void *)hook_csb8, (void **)&g_orig_csb8);
    if (ds) IDirectSound_Release(ds);
    if (ds8) IDirectSound8_Release(ds8);

    IMMDeviceEnumerator *en = NULL;
    IMMDevice *dev = NULL;
    IAudioClient *ac = NULL;
    IAudioRenderClient *rc = NULL;
    WAVEFORMATEX *wfx = NULL;
    HRESULT hr = CoCreateInstance(&CLSID_MMDeviceEnumerator_cap, NULL, CLSCTX_ALL,
                                  &IID_IMMDeviceEnumerator_cap, (void **)&en);
    if (SUCCEEDED(hr))
        hr = IMMDeviceEnumerator_GetDefaultAudioEndpoint(en, eRender, eConsole, &dev);
    if (hr == HRESULT_FROM_WIN32(ERROR_NOT_FOUND)) {
        g_aud->hook_state = AUD_NO_DEVICE;
        if (en) IMMDeviceEnumerator_Release(en);
        g_in_probe = 0;
        return;
    }
    if (SUCCEEDED(hr))
        hr = IMMDevice_Activate(dev, &IID_IAudioClient_cap, CLSCTX_ALL, NULL, (void **)&ac);
    if (SUCCEEDED(hr))
        hr = IAudioClient_GetMixFormat(ac, &wfx);
    if (SUCCEEDED(hr) && wfx) {
        g_default_fmt = parse_wfx(wfx);
        if (g_default_fmt.out_rate) {
            g_aud->sample_rate = g_default_fmt.out_rate;
            g_aud->channels = 2;
        }
        hr = IAudioClient_Initialize(ac, AUDCLNT_SHAREMODE_SHARED, 0, 1000000, 0, wfx, NULL);
    }
    if (SUCCEEDED(hr))
        hr = IAudioClient_GetService(ac, &IID_IAudioRenderClient_cap, (void **)&rc);
    if (SUCCEEDED(hr) && ac && rc) {
        int ok = patch_vtbl(*(void ***)ac, 3, (void *)hook_ac_init, (void **)&g_orig_ac_init) &&
                 patch_vtbl(*(void ***)ac, 14, (void *)hook_ac_svc, (void **)&g_orig_ac_svc) &&
                 patch_vtbl(*(void ***)rc, 3, (void *)hook_rc_get, (void **)&g_orig_rc_get) &&
                 patch_vtbl(*(void ***)rc, 4, (void *)hook_rc_rel, (void **)&g_orig_rc_rel);
        g_aud->hook_state = ok ? AUD_HOOKED : AUD_FAILED;
        if (!ok)
            g_aud->error_hr = (uint32_t)E_ACCESSDENIED;
    } else {
        g_aud->hook_state = AUD_FAILED;
        g_aud->error_hr = (uint32_t)hr;
    }
    if (wfx) CoTaskMemFree(wfx);
    if (rc) IAudioRenderClient_Release(rc);
    if (ac) IAudioClient_Release(ac);
    if (dev) IMMDevice_Release(dev);
    if (en) IMMDeviceEnumerator_Release(en);
    g_in_probe = 0;
}

/* -- game-thread state ------------------------------------------------------------------------ */
#define RING 3
typedef struct {
    ID3D11Texture2D *tex;
    int pending;           /* copied, not yet mapped */
    uint32_t frame, shot;  /* game frame; shot request it serves (0 = none) */
    int jpeg;              /* wanted for the stream */
} Staging;

static ID3D11Device *g_dev;
static ID3D11DeviceContext *g_ctx;
static ID3D11Texture2D *g_resolve;    /* for a multisampled back buffer */
static Staging g_ring[RING];
static UINT g_w, g_h;
static DXGI_FORMAT g_fmt;
static UINT g_samples;
static int g_next;
static ULONGLONG g_last_jpeg_ms;
static int g_dead;

/* -- hand-off to the worker ------------------------------------------------------------------- */
typedef struct {
    uint8_t *px;            /* w * h * 4, top-down */
    size_t cap;
    UINT w, h;
    int rgba;               /* 1: R8G8B8A8 order, 0: B8G8R8A8 */
    uint32_t frame, shot;
    int jpeg, full;
} CpuFrame;

static CRITICAL_SECTION g_lock;
static CpuFrame g_cpu[2];
static int g_latest = -1;     /* the newest filled buffer, not yet taken by the worker */
static int g_busy = -1;       /* the buffer the worker is encoding: the game thread never touches it */
static HANDLE g_work_event;
static HANDLE g_worker;

static void fail(uint32_t why, HRESULT hr)
{
    if (g_hdr && !g_hdr->error) {
        g_hdr->error_hr = (uint32_t)hr;
        g_hdr->error = why;
    }
    g_dead = 1;
}

static int is_rgba(DXGI_FORMAT f)
{
    return f == DXGI_FORMAT_R8G8B8A8_UNORM || f == DXGI_FORMAT_R8G8B8A8_UNORM_SRGB ||
           f == DXGI_FORMAT_R8G8B8A8_TYPELESS;
}

static int is_bgra(DXGI_FORMAT f)
{
    return f == DXGI_FORMAT_B8G8R8A8_UNORM || f == DXGI_FORMAT_B8G8R8A8_UNORM_SRGB ||
           f == DXGI_FORMAT_B8G8R8X8_UNORM || f == DXGI_FORMAT_B8G8R8X8_UNORM_SRGB ||
           f == DXGI_FORMAT_B8G8R8A8_TYPELESS || f == DXGI_FORMAT_B8G8R8X8_TYPELESS;
}

/* -- WIC worker ------------------------------------------------------------------------------- */
static IWICImagingFactory *g_wic;
static uint8_t *g_bgr;
static size_t g_bgr_cap;

static int encode(const GUID *container, const CpuFrame *f, uint8_t *dst, UINT dst_cap, float quality,
                  UINT *out_size)
{
    size_t need = (size_t)f->w * f->h * 3;
    if (need > g_bgr_cap) {
        free(g_bgr);
        g_bgr = (uint8_t *)malloc(need);
        g_bgr_cap = g_bgr ? need : 0;
        if (!g_bgr)
            return 0;
    }
    /* 24-bit BGR: what the JPEG encoder takes, and a PNG without the back buffer's alpha */
    const uint8_t *s = f->px;
    uint8_t *d = g_bgr;
    size_t n = (size_t)f->w * f->h;
    if (f->rgba) {
        for (size_t i = 0; i < n; i++, s += 4, d += 3) { d[0] = s[2]; d[1] = s[1]; d[2] = s[0]; }
    } else {
        for (size_t i = 0; i < n; i++, s += 4, d += 3) { d[0] = s[0]; d[1] = s[1]; d[2] = s[2]; }
    }

    IWICStream *stream = NULL;
    IWICBitmapEncoder *enc = NULL;
    IWICBitmapFrameEncode *frame = NULL;
    IPropertyBag2 *props = NULL;
    int ok = 0;
    HRESULT hr = IWICImagingFactory_CreateStream(g_wic, &stream);
    if (SUCCEEDED(hr)) hr = IWICStream_InitializeFromMemory(stream, dst, dst_cap);
    if (SUCCEEDED(hr)) hr = IWICImagingFactory_CreateEncoder(g_wic, container, NULL, &enc);
    if (SUCCEEDED(hr)) hr = IWICBitmapEncoder_Initialize(enc, (IStream *)stream, WICBitmapEncoderNoCache);
    if (SUCCEEDED(hr)) hr = IWICBitmapEncoder_CreateNewFrame(enc, &frame, &props);
    if (SUCCEEDED(hr) && props && quality > 0.0f) {
        PROPBAG2 opt;
        VARIANT v;
        memset(&opt, 0, sizeof opt);
        memset(&v, 0, sizeof v);
        opt.pstrName = L"ImageQuality";
        v.vt = VT_R4;
        v.fltVal = quality;
        IPropertyBag2_Write(props, 1, &opt, &v);
    }
    if (SUCCEEDED(hr)) hr = IWICBitmapFrameEncode_Initialize(frame, props);
    if (SUCCEEDED(hr)) hr = IWICBitmapFrameEncode_SetSize(frame, f->w, f->h);
    WICPixelFormatGUID pf = GUID_WICPixelFormat24bppBGR;
    if (SUCCEEDED(hr)) hr = IWICBitmapFrameEncode_SetPixelFormat(frame, &pf);
    if (SUCCEEDED(hr) && !IsEqualGUID(&pf, &GUID_WICPixelFormat24bppBGR)) hr = E_UNEXPECTED;
    if (SUCCEEDED(hr)) hr = IWICBitmapFrameEncode_WritePixels(frame, f->h, f->w * 3, (UINT)need, g_bgr);
    if (SUCCEEDED(hr)) hr = IWICBitmapFrameEncode_Commit(frame);
    if (SUCCEEDED(hr)) hr = IWICBitmapEncoder_Commit(enc);
    if (SUCCEEDED(hr)) {
        LARGE_INTEGER zero;
        ULARGE_INTEGER pos;
        zero.QuadPart = 0;
        hr = IWICStream_Seek(stream, zero, STREAM_SEEK_CUR, &pos);
        if (SUCCEEDED(hr)) {
            *out_size = (UINT)pos.QuadPart;
            ok = 1;
        }
    }
    if (FAILED(hr) && g_hdr) g_hdr->error_hr = (uint32_t)hr;   /* reported, but a big frame only skips */
    if (props) IPropertyBag2_Release(props);
    if (frame) IWICBitmapFrameEncode_Release(frame);
    if (enc) IWICBitmapEncoder_Release(enc);
    if (stream) IWICStream_Release(stream);
    return ok;
}

static void publish_jpeg(const CpuFrame *f)
{
    uint32_t slot = g_hdr->slot ^ 1u;            /* the one readers are not on */
    UINT size = 0;
    float q = (g_hdr->quality >= 1 && g_hdr->quality <= 100 ? g_hdr->quality : 80) / 100.0f;
    if (!encode(&GUID_ContainerFormatJpeg, f, g_slots + slot * SLOT_BYTES, SLOT_BYTES, q, &size))
        return;
    ULONGLONG t = GetTickCount64();
    g_hdr->seq++;                                 /* odd: changing */
    MemoryBarrier();
    g_hdr->width = f->w;
    g_hdr->height = f->h;
    g_hdr->game_frame = f->frame;
    g_hdr->time_lo = (uint32_t)t;
    g_hdr->time_hi = (uint32_t)(t >> 32);
    g_hdr->size = size;
    g_hdr->slot = slot;
    MemoryBarrier();
    g_hdr->seq++;                                 /* even: stable */
    g_hdr->encoded++;
    SetEvent(g_ready_event);
}

/* a screenshot of part of the screen: crop_x, crop_y, crop_w, crop_h set by the reader with its request
   (w = 0: the whole frame); for looking closely at small things such as the minimap */
static uint8_t *g_crop;
static size_t g_crop_cap;

static const CpuFrame *crop_of(const CpuFrame *f, CpuFrame *out)
{
    uint32_t x = g_hdr->crop_x, y = g_hdr->crop_y, w = g_hdr->crop_w, h = g_hdr->crop_h;
    if (!w || !h || x >= f->w || y >= f->h)
        return f;
    if (w > f->w - x) w = f->w - x;
    if (h > f->h - y) h = f->h - y;
    size_t need = (size_t)w * h * 4;
    if (need > g_crop_cap) {
        free(g_crop);
        g_crop = (uint8_t *)malloc(need);
        g_crop_cap = g_crop ? need : 0;
        if (!g_crop)
            return f;
    }
    for (uint32_t r = 0; r < h; r++)
        memcpy(g_crop + (size_t)r * w * 4, f->px + ((size_t)(y + r) * f->w + x) * 4, (size_t)w * 4);
    *out = *f;
    out->px = g_crop;
    out->cap = g_crop_cap;
    out->w = w;
    out->h = h;
    return out;
}

/* the shot resized to shot_w pixels wide (its height in proportion): each output pixel is the average of
   the source pixels it covers, so text and lines stay readable at any ratio; larger than the source, the
   nearest pixel is repeated. An agent sees fewer pixels and pays fewer tokens for them. */
static uint8_t *g_scaled;
static size_t g_scaled_cap;

static const CpuFrame *scale_of(const CpuFrame *f, uint32_t ow, CpuFrame *out)
{
    if (!ow || ow == f->w || !f->w || !f->h || ow > 8192)
        return f;
    uint32_t oh = (uint32_t)(((uint64_t)f->h * ow + f->w / 2) / f->w);
    if (!oh) oh = 1;
    size_t need = (size_t)ow * oh * 4;
    if (need > g_scaled_cap) {
        free(g_scaled);
        g_scaled = (uint8_t *)malloc(need);
        g_scaled_cap = g_scaled ? need : 0;
        if (!g_scaled)
            return f;
    }
    for (uint32_t oy = 0; oy < oh; oy++) {
        uint32_t y0 = (uint32_t)((uint64_t)oy * f->h / oh), y1 = (uint32_t)((uint64_t)(oy + 1) * f->h / oh);
        if (y1 <= y0) y1 = y0 + 1;
        if (y1 > f->h) y1 = f->h;
        for (uint32_t ox = 0; ox < ow; ox++) {
            uint32_t x0 = (uint32_t)((uint64_t)ox * f->w / ow), x1 = (uint32_t)((uint64_t)(ox + 1) * f->w / ow);
            if (x1 <= x0) x1 = x0 + 1;
            if (x1 > f->w) x1 = f->w;
            uint32_t s0 = 0, s1 = 0, s2 = 0, s3 = 0, n = 0;
            for (uint32_t y = y0; y < y1; y++) {
                const uint8_t *p = f->px + ((size_t)y * f->w + x0) * 4;
                for (uint32_t x = x0; x < x1; x++, p += 4) {
                    s0 += p[0]; s1 += p[1]; s2 += p[2]; s3 += p[3]; n++;
                }
            }
            uint8_t *q = g_scaled + ((size_t)oy * ow + ox) * 4;
            q[0] = (uint8_t)(s0 / n); q[1] = (uint8_t)(s1 / n); q[2] = (uint8_t)(s2 / n); q[3] = (uint8_t)(s3 / n);
        }
    }
    *out = *f;
    out->px = g_scaled;
    out->cap = g_scaled_cap;
    out->w = ow;
    out->h = oh;
    return out;
}

static void publish_png(const CpuFrame *whole)
{
    UINT size = 0;
    CpuFrame part, small;
    const CpuFrame *f = scale_of(crop_of(whole, &part), g_hdr->shot_w, &small);
    uint32_t q = g_hdr->shot_q;
    int ok = q >= 1 && q <= 100
        ? encode(&GUID_ContainerFormatJpeg, f, g_slots + 2u * SLOT_BYTES, SLOT_BYTES, q / 100.0f, &size)
        : encode(&GUID_ContainerFormatPng, f, g_slots + 2u * SLOT_BYTES, SLOT_BYTES, 0.0f, &size);
    if (!ok) {
        /* a screenshot that cannot be made must say so: answered with png_size 0 (error_hr the encoder's), and
           only this shot fails. A 4K PNG does not fit its slot; stopping all capture then (version 3) also ended
           the stream and every later shot, the JPEG of the same frame included (live check 2026-12-07). */
        g_hdr->png_size = 0;
        g_hdr->png_width = f->w;
        g_hdr->png_height = f->h;
        g_hdr->png_frame = f->frame;
        MemoryBarrier();
        g_hdr->shot_done = f->shot;
        SetEvent(g_ready_event);
        return;
    }
    g_hdr->png_size = size;
    g_hdr->png_width = f->w;
    g_hdr->png_height = f->h;
    g_hdr->png_frame = f->frame;
    MemoryBarrier();
    g_hdr->shot_done = f->shot;
    SetEvent(g_ready_event);
}

static DWORD WINAPI worker(LPVOID arg)
{
    (void)arg;
    HRESULT hr = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    init_audio_hooks();
    if (g_init_event)
        SetEvent(g_init_event);
    if (SUCCEEDED(hr) || hr == RPC_E_CHANGED_MODE)
        hr = CoCreateInstance(&CLSID_WICImagingFactory, NULL, CLSCTX_INPROC_SERVER, &IID_IWICImagingFactory,
                              (void **)&g_wic);
    if (FAILED(hr)) {
        fail(ERR_WIC, hr);
        return 1;
    }
    for (;;) {
        WaitForSingleObject(g_work_event, 500);
        CpuFrame f;
        EnterCriticalSection(&g_lock);
        int idx = g_latest;
        if (idx >= 0) {
            f = g_cpu[idx];
            g_cpu[idx].full = 0;
            g_busy = idx;
            g_latest = -1;
        }
        LeaveCriticalSection(&g_lock);
        if (idx < 0 || !f.full)
            continue;
        ULONGLONG t0 = GetTickCount64();
        if (f.shot && f.shot != g_hdr->shot_done)
            publish_png(&f);
        if (f.jpeg)
            publish_jpeg(&f);
        g_hdr->encode_ms = (uint32_t)(GetTickCount64() - t0);
        EnterCriticalSection(&g_lock);
        g_busy = -1;                               /* f.px may be refilled from now on */
        LeaveCriticalSection(&g_lock);
    }
}

/* -- game thread ------------------------------------------------------------------------------ */
static void release_ring(void)
{
    for (int i = 0; i < RING; i++) {
        if (g_ring[i].tex) ID3D11Texture2D_Release(g_ring[i].tex);
        memset(&g_ring[i], 0, sizeof g_ring[i]);
    }
    if (g_resolve) { ID3D11Texture2D_Release(g_resolve); g_resolve = NULL; }
}

static int make_ring(const D3D11_TEXTURE2D_DESC *bb)
{
    release_ring();
    D3D11_TEXTURE2D_DESC d = *bb;
    d.MipLevels = 1;
    d.ArraySize = 1;
    d.SampleDesc.Count = 1;
    d.SampleDesc.Quality = 0;
    d.Usage = D3D11_USAGE_STAGING;
    d.BindFlags = 0;
    d.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    d.MiscFlags = 0;
    for (int i = 0; i < RING; i++) {
        HRESULT hr = ID3D11Device_CreateTexture2D(g_dev, &d, NULL, &g_ring[i].tex);
        if (FAILED(hr)) { fail(ERR_D3D, hr); return 0; }
    }
    if (bb->SampleDesc.Count > 1) {
        D3D11_TEXTURE2D_DESC r = d;
        r.Usage = D3D11_USAGE_DEFAULT;
        r.CPUAccessFlags = 0;
        HRESULT hr = ID3D11Device_CreateTexture2D(g_dev, &r, NULL, &g_resolve);
        if (FAILED(hr)) { fail(ERR_D3D, hr); return 0; }
    }
    g_w = bb->Width;
    g_h = bb->Height;
    g_fmt = bb->Format;
    g_samples = bb->SampleDesc.Count;
    g_next = 0;
    return 1;
}

/* map every staging copy the GPU has finished, without waiting; hand the newest to the worker */
static void drain(void)
{
    for (int k = 0; k < RING; k++) {
        int i = (g_next + k) % RING;              /* oldest first */
        Staging *s = &g_ring[i];
        if (!s->pending)
            continue;
        D3D11_MAPPED_SUBRESOURCE m;
        HRESULT hr = ID3D11DeviceContext_Map(g_ctx, (ID3D11Resource *)s->tex, 0, D3D11_MAP_READ,
                                             D3D11_MAP_FLAG_DO_NOT_WAIT, &m);
        if (hr == DXGI_ERROR_WAS_STILL_DRAWING)
            return;                               /* later ones are newer still: try next flip */
        if (FAILED(hr)) { fail(ERR_D3D, hr); return; }
        EnterCriticalSection(&g_lock);
        int target = g_busy >= 0 ? (g_busy ^ 1) : (g_latest == 0 ? 1 : 0);
        CpuFrame *c = &g_cpu[target];
        size_t need = (size_t)g_w * g_h * 4;
        if (c->cap < need) {
            free(c->px);
            c->px = (uint8_t *)malloc(need);
            c->cap = c->px ? need : 0;
        }
        if (c->px) {
            for (UINT y = 0; y < g_h; y++)
                memcpy(c->px + (size_t)y * g_w * 4, (const uint8_t *)m.pData + (size_t)y * m.RowPitch, g_w * 4);
            c->w = g_w;
            c->h = g_h;
            c->rgba = is_rgba(g_fmt);
            c->frame = s->frame;
            c->shot = s->shot;
            c->jpeg = s->jpeg;
            c->full = 1;
            g_latest = target;
        }
        LeaveCriticalSection(&g_lock);
        ID3D11DeviceContext_Unmap(g_ctx, (ID3D11Resource *)s->tex, 0);
        s->pending = 0;
        SetEvent(g_work_event);
    }
}

/* Pins the module that implements a COM object (the one holding its vtable) until the process ends. At
   shut-down the game unloads its renderer (bighuge_close: graphsys close, then FreeLibrary of d3dgl.dll, the
   only module that imports d3d11.dll), which unmaps d3d11.dll while the graphics driver stays loaded with its
   threads, some with d3d11.dll code on their stacks (probed 2026-12-09, with and without this DLL). A thread
   that runs on in d3d11.dll then crashes the game on its way out (app run 2026-12-09-007: ucrtbase!memcpy
   under a d3d11.dll frame, then "invalid exception handler" in the unmapped d3d11.dll). The objects held here
   would also be released through unmapped code if the game restarted its renderer (System::init_graphics runs
   bighuge_close first). Pinned as init_audio_hooks pins dsound.dll and AudioSes.dll. */
static void pin_owner(const void *com_obj)
{
    HMODULE m;
    if (com_obj)
        GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                           (LPCWSTR)*(void *const *)com_obj, &m);
}

static void on_flip(IDXGISwapChain *sc, uint32_t game_frame)
{
    LARGE_INTEGER t0, t1, fq;
    QueryPerformanceCounter(&t0);
    ID3D11Texture2D *bb = NULL;
    HRESULT hr = IDXGISwapChain_GetBuffer(sc, 0, &IID_ID3D11Texture2D, (void **)&bb);
    if (FAILED(hr) || !bb) { fail(ERR_D3D, hr); return; }
    ID3D11Device *dev = NULL;
    ID3D11Texture2D_GetDevice(bb, &dev);
    if (dev != g_dev) {                           /* first call, or the renderer made a new device */
        release_ring();
        if (g_ctx) { ID3D11DeviceContext_Release(g_ctx); g_ctx = NULL; }
        if (g_dev) ID3D11Device_Release(g_dev);
        g_dev = dev;
        ID3D11Device_GetImmediateContext(g_dev, &g_ctx);
        pin_owner(g_dev);                         /* d3d11.dll (or whatever implements the device) */
        pin_owner(g_ctx);
        pin_owner(sc);                            /* dxgi.dll */
        g_w = g_h = 0;
    } else if (dev) {
        ID3D11Device_Release(dev);
    }
    D3D11_TEXTURE2D_DESC d;
    ID3D11Texture2D_GetDesc(bb, &d);
    g_hdr->format = (uint32_t)d.Format;
    if (!is_rgba(d.Format) && !is_bgra(d.Format)) {
        ID3D11Texture2D_Release(bb);
        fail(ERR_FORMAT, (HRESULT)d.Format);
        return;
    }
    if (d.Width != g_w || d.Height != g_h || d.Format != g_fmt || d.SampleDesc.Count != g_samples || !g_ring[0].tex) {
        if (!make_ring(&d)) { ID3D11Texture2D_Release(bb); return; }
    }
    drain();
    if (g_dead) { ID3D11Texture2D_Release(bb); return; }

    uint32_t req = g_hdr->shot_req;
    int shot = req != g_hdr->shot_done;
    ULONGLONG now = GetTickCount64();
    uint32_t rate = g_hdr->rate >= 1 && g_hdr->rate <= 60 ? g_hdr->rate : 15;
    int jpeg = g_hdr->wanted && now - g_last_jpeg_ms >= 1000u / rate;
    if (shot || jpeg) {
        Staging *s = &g_ring[g_next];
        if (!s->pending) {                        /* all three busy: skip this frame */
            if (g_samples > 1) {
                ID3D11DeviceContext_ResolveSubresource(g_ctx, (ID3D11Resource *)g_resolve, 0,
                                                       (ID3D11Resource *)bb, 0, d.Format);
                ID3D11DeviceContext_CopyResource(g_ctx, (ID3D11Resource *)s->tex, (ID3D11Resource *)g_resolve);
            } else {
                ID3D11DeviceContext_CopyResource(g_ctx, (ID3D11Resource *)s->tex, (ID3D11Resource *)bb);
            }
            s->pending = 1;
            s->frame = game_frame;
            s->shot = shot ? req : 0;
            s->jpeg = jpeg;
            g_next = (g_next + 1) % RING;
            g_hdr->copied++;
            if (jpeg) g_last_jpeg_ms = now;
        }
    }
    ID3D11Texture2D_Release(bb);
    QueryPerformanceCounter(&t1);
    QueryPerformanceFrequency(&fq);
    g_hdr->copy_us = (uint32_t)((t1.QuadPart - t0.QuadPart) * 1000000 / fq.QuadPart);
}

/* -- exports ---------------------------------------------------------------------------------- */
EXPORT int cap_init_ex(int pid, int mute_host, int audio_hooks)
{
    if (g_hdr)
        return 0;
    wchar_t name[64], ev[80], aname[64];
    swprintf(name, 64, L"Local\\rondbg-frame-%d", pid);
    swprintf(ev, 80, L"Local\\rondbg-frame-%d-ready", pid);
    swprintf(aname, 64, L"Local\\rondbg-audio-%d", pid);
    g_map = CreateFileMappingW(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, MAP_BYTES, name);
    if (!g_map)
        return 1;
    g_hdr = (CapHeader *)MapViewOfFile(g_map, FILE_MAP_ALL_ACCESS, 0, 0, MAP_BYTES);
    if (!g_hdr)
        return 2;
    g_slots = (uint8_t *)g_hdr + HEADER_BYTES;
    if (g_hdr->magic != CAP_MAGIC) {              /* a reader may have made it first: keep its requests */
        g_hdr->version = CAP_VERSION;
        g_hdr->magic = CAP_MAGIC;
    }
    g_aud_map = CreateFileMappingW(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, AUD_MAP_BYTES, aname);
    if (g_aud_map) {
        g_aud = (AudHeader *)MapViewOfFile(g_aud_map, FILE_MAP_ALL_ACCESS, 0, 0, AUD_MAP_BYTES);
        if (g_aud) {
            g_aud_ring = (int16_t *)((uint8_t *)g_aud + AUD_HEADER_BYTES);
            g_aud->mute_host = mute_host ? 1u : 0u;
            g_aud->channels = 2u;
            if (g_aud->magic != AUD_MAGIC) {
                g_aud->version = AUD_VERSION;
                g_aud->magic = AUD_MAGIC;
            }
            if (!audio_hooks)
                g_aud->hook_state = AUD_OFF;
        }
    }
    g_want_audio_hooks = audio_hooks ? 1 : 0;
    g_ready_event = CreateEventW(NULL, FALSE, FALSE, ev);
    g_work_event = CreateEventW(NULL, FALSE, FALSE, NULL);
    g_init_event = CreateEventW(NULL, TRUE, FALSE, NULL);
    InitializeCriticalSection(&g_lock);
    InitializeCriticalSection(&g_aud_lock);
    g_worker = CreateThread(NULL, 0, worker, NULL, 0, NULL);
    if (!g_worker) {
        fail(ERR_THREAD, (HRESULT)GetLastError());
        return 3;
    }
    if (g_want_audio_hooks && g_init_event)
        WaitForSingleObject(g_init_event, 2000);  /* audio hooks in place before dssl.dll starts */
    return 0;
}

EXPORT int cap_init(int pid)
{
    return cap_init_ex(pid, 1, 1);
}

EXPORT void *cap_header(void)
{
    return g_hdr;
}

EXPORT void *cap_audio_header(void)
{
    return g_aud;
}

EXPORT void cap_on_flip(void *swapchain, int game_frame)
{
    if (!g_hdr || g_dead || !swapchain)
        return;
    /* the game's floating-point state is left exactly as found */
    unsigned short cw;
    __asm__ volatile("fnstcw %0" : "=m"(cw));
    unsigned int csr = __builtin_ia32_stmxcsr();
    on_flip((IDXGISwapChain *)swapchain, (uint32_t)game_frame);
    __builtin_ia32_ldmxcsr(csr);
    __asm__ volatile("fldcw %0" : : "m"(cw));
}

EXPORT int cap_error(void)
{
    return g_hdr ? (int)g_hdr->error : -1;
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r)
{
    (void)r;
    if (reason == DLL_PROCESS_ATTACH)
        DisableThreadLibraryCalls(h);
    return TRUE;
}
