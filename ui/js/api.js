// RoN-RV-Debugger window: requests to the host. The page has one origin, the host's loopback server: its own
// routes are /host/* (contract C7) and it proxies the engine's routes (/api/*, /stream.mjpg, /audio.pcm,
// /events) with their rondbg paths and shapes. The browser sends the host's cookie with every request.

// One JSON request with a time limit. Resolves to {status, ok, data} (data: the parsed JSON, or null); throws
// an Error with a readable message when nothing answered.
export async function request(method, path, body, ms = 15000) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), ms);
  const init = {method, cache: 'no-store', signal: ctl.signal};
  if (body !== undefined) {
    init.headers = {'Content-Type': 'application/json'};
    init.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch (err) {
    if (err && err.name === 'AbortError') throw new Error('no answer in ' + Math.round(ms / 1000) + ' s');
    throw new Error('no answer (' + (err && err.message || err) + ')');
  } finally {
    clearTimeout(timer);
  }
  let data = null;
  if (res.status !== 204) {
    const text = await res.text();
    if (text) {
      try { data = JSON.parse(text); } catch (_) { data = null; }
    }
  }
  return {status: res.status, ok: res.ok, data};
}

// The reason a failed reply gives, for a message line.
export function why(r) {
  if (r && r.data && r.data.error) return r.data.error;
  return 'the program answered ' + (r ? r.status : 'nothing');
}

// The window's own preferences (C6 "prefs", at most 64 KB), kept by the host instead of localStorage: the
// page's origin can change from one start to the next. Changes are saved a moment later, in one PUT.
export const prefs = {
  data: {},
  timer: 0,
  async load() {
    try {
      const r = await request('GET', '/host/prefs', undefined, 8000);
      this.data = r.ok && r.data && typeof r.data === 'object' && !Array.isArray(r.data) ? r.data : {};
    } catch (_) {
      this.data = {};
    }
  },
  get(key, fallback) {
    return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : fallback;
  },
  set(key, value) {
    if (this.data[key] === value) return;
    this.data[key] = value;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => { this.save(); }, 300);
  },
  async save() {
    try {
      await request('PUT', '/host/prefs', this.data, 8000);
    } catch (_) {
      /* kept in memory; the next change saves again */
    }
  },
};

// The host's own events (C7 /host/events): data-only messages {"type": "engine" | "setup" | "agent" |
// "notice", ...}. Reconnects every 2 s after an error, as the viewer's stream does.
export function hostEvents(onEvent) {
  let es = null;
  let timer = 0;
  const deliver = (fallbackType) => (e) => {
    let d = null;
    try { d = JSON.parse(e.data); } catch (_) { return; }
    if (!d || typeof d !== 'object') return;
    if (!d.type && fallbackType) d.type = fallbackType;
    if (d.type) onEvent(d);
  };
  function connect() {
    clearTimeout(timer);
    try {
      es = new EventSource('/host/events');
    } catch (_) {
      timer = setTimeout(connect, 2000);
      return;
    }
    es.onmessage = deliver(null);
    for (const t of ['engine', 'setup', 'agent', 'notice']) es.addEventListener(t, deliver(t));
    es.onerror = () => {
      try { es.close(); } catch (_) { /* closed already */ }
      timer = setTimeout(connect, 2000);
    };
  }
  connect();
}

// Ask the host to open one of its folders in Explorer (C7 /host/open).
export async function openFolder(what) {
  const r = await request('POST', '/host/open', {what}, 8000);
  if (!r.ok) throw new Error(why(r));
}
