// The standalone viewer (devtools/rondbg/viewer/) in headless Edge, driven over raw CDP (Node's built-in
// WebSocket; no npm packages), with its DOM recorded and compared to a committed golden.
//
//   python -P -E tests\ui\viewer_backend.py --port 5291 --control-port 5292      (in the background)
//   node tests/ui/viewer-check.mjs <viewer url> <out dir> [--control <url>] [--app <fake backend url>]
//        [--update] [--compare <before dir>] [--steps <regex>]
//
// Targets:
//   A  GET /demo: demo.html, whose fakes (demo-fakes.js) stand in for the events stream, fetch and the picture.
//      The check bypasses viewer.py's CSP (script-src 'self') for every target A navigation (Page.setBypassCSP).
//      Step A11 loads /demo with the CSP in force, to prove the demo runs under it; while demo.html has an
//      inline script, which that CSP blocks, A11 is skipped and says so.
//   B  GET / from viewer_backend.py: the real page over the real viewer.py and a scripted fake daemon, driven
//      through the backend's control port (--control, default the viewer's port + 1). The CSP stays in force,
//      and every script the page loads must answer 200 text/javascript.
//   C  (--app only) the app's page from tests/ui/fake_backend.py: its scenarios at 1600 px and a scripted pass
//      in 'playing'. For the before/after comparison only; never in the golden. Each snapshot waits until the
//      layout stands still; the comparison leaves out the agent pane's terminal and replaces frame numbers and
//      clock times (the fake backend runs on the wall clock) with placeholders (appSteady).
//
// Determinism: a script installed before each document (installShims) freezes Date.now() and new Date() at
// window.__clock (2026-01-01T12:00:00Z; the check moves it explicitly, and viewer_backend.py freezes the
// server's clock at the same time), holds every setInterval callback until the check runs them
// (window.__vc.tick(): each held interval once, in the order they were set; tick('page') skips the demo's own
// intervals), counts pending short timeouts (<= 2.5 s) and fetches so a step can wait for the page to settle,
// records every fetch and EventSource the page opens (window.__vc.requests; a window.fetch accessor wraps
// whatever demo.html assigns), counts the status events, and clears localStorage. The timezone is UTC, the
// locale en-US, prefers-reduced-motion reduce, prefers-color-scheme light, and the viewport sizes fixed.
// The demo loads with ?still=1&paused=1.
//
// Each snapshot (<out>/<target>/<step>.json, with <step>.png) holds:
//   dom        a canonical walk of body (script elements skipped): per element the tag, id, sorted classes,
//              every attribute but style (src and href as their first 40 characters plus the length), the
//              live hidden/disabled/open/checked/value, and its own text; one indented line each
//   local      per element its style attribute and its rectangle (never in the golden)
//   feeds      the rows of #acts and #logs (classes, data-op, data-msg, data-src, text)
//   controls   every button, input, select, textarea and details: disabled, pressed, expanded, checked,
//              value, visible, text
//   focus      the focused element
//   listeners  DOMDebugger.getEventListeners for window, document and every element with an id or a
//              listener-bearing role, as (target, type, capture, passive, once) in order; the handlers' text
//              goes to <out>/handlers.txt only (hooked handlers change by design)
//   requests   the recorder's log (and, in target B, the calls the fake daemon received)
//   console    errors and warnings (an error fails the check)
// tests/ui/viewer-golden.json holds dom, feeds, controls, focus, listeners and requests of targets A and B, with
// repeated blocks stored once; --update rewrites it (after an intended UI change, see docs/developers.md).
// --compare <before dir> also compares the local parts, the screenshots (pixels counted in the headless page)
// and target C with an earlier run's out dir, and lists every difference in <out>/compare.txt.
//
// Exit: 0 when all is well; 1 on a golden difference, a console error, a failed wait, a missing or failed
// script, or a --compare difference other than screenshot pixels (those are listed for review); 2 on bad
// arguments. It prints counts and the first differences only (step, part, line, before, after).
import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {dirname, join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {setTimeout as sleep} from 'node:timers/promises';

const EDGE = process.env.RVDBG_EDGE || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const HERE = dirname(fileURLToPath(import.meta.url));
const GOLDEN = join(HERE, 'viewer-golden.json');
const START_MS = Date.UTC(2026, 0, 1, 12, 0, 0);      // the frozen clock; viewer_backend.py START is the same
const ARM_MS = 4000;                                  // End game's wait for a second click (viewer-core/state.js)
const SHORT_TIMER_MS = 2500;                          // a step waits for pending timeouts up to this long
const GOLDEN_PARTS = ['dom', 'feeds', 'controls', 'focus', 'listeners', 'requests'];
const BLOCK_MIN = 12;                                 // a repeated part or subtree this long is stored once

// ---- CDP (a driver like the UI check's lib/edge.mjs, kept apart for this check's own Edge flags and Page) ----
class Cdp {
  constructor(url) { this.url = url; this.seq = 0; this.waiting = new Map(); this.listeners = new Set(); }
  async open() {
    this.ws = new WebSocket(this.url);
    await new Promise((ok, fail) => {
      this.ws.onopen = ok;
      this.ws.onerror = () => fail(new Error('the DevTools socket did not open'));
    });
    this.ws.onmessage = (m) => {
      const msg = JSON.parse(typeof m.data === 'string' ? m.data : Buffer.from(m.data).toString('utf8'));
      if (msg.id && this.waiting.has(msg.id)) {
        const {ok, fail, timer} = this.waiting.get(msg.id);
        clearTimeout(timer);
        this.waiting.delete(msg.id);
        if (msg.error) fail(new Error(msg.error.message)); else ok(msg.result);
      } else if (msg.method) {
        for (const fn of this.listeners) fn(msg);
      }
    };
  }
  send(method, params = {}, sessionId = undefined, ms = 30000) {
    const id = ++this.seq;
    return new Promise((ok, fail) => {
      const timer = setTimeout(() => { this.waiting.delete(id); fail(new Error(method + ' timed out')); }, ms);
      this.waiting.set(id, {ok, fail, timer});
      this.ws.send(JSON.stringify(sessionId ? {id, method, params, sessionId} : {id, method, params}));
    });
  }
  on(fn) { this.listeners.add(fn); }
  close() { try { this.ws.close(); } catch { /* gone */ } }
}

const KEYS = {
  Enter: {key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r'},
  Escape: {key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27},
  ' ': {key: ' ', code: 'Space', windowsVirtualKeyCode: 32, text: ' '},
  '-': {key: '-', code: 'Minus', windowsVirtualKeyCode: 189, text: '-'},
  '+': {key: '+', code: 'Equal', windowsVirtualKeyCode: 187, text: '+'},
  ArrowUp: {key: 'ArrowUp', code: 'ArrowUp', windowsVirtualKeyCode: 38},
  ArrowDown: {key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40},
  Home: {key: 'Home', code: 'Home', windowsVirtualKeyCode: 36},
  End: {key: 'End', code: 'End', windowsVirtualKeyCode: 35},
};
function keyFor(ch) {
  if (KEYS[ch]) return KEYS[ch];
  const up = ch.toUpperCase();
  const code = /[a-z]/i.test(ch) ? 'Key' + up : /[0-9]/.test(ch) ? 'Digit' + ch : '';
  return {key: ch, code, windowsVirtualKeyCode: up.charCodeAt(0), text: ch};
}

class Page {
  constructor(cdp, sid) {
    this.cdp = cdp; this.sid = sid; this.errors = []; this.warnings = [];
    cdp.on((m) => {
      if (m.sessionId !== sid) return;
      const p = m.params || {};
      if (m.method === 'Runtime.consoleAPICalled' && (p.type === 'error' || p.type === 'assert')) {
        this.errors.push('console.' + p.type + ': ' + (p.args || []).map((a) => a.value ?? a.description ?? '').join(' '));
      } else if (m.method === 'Runtime.consoleAPICalled' && p.type === 'warning') {
        this.warnings.push('console.warn: ' + (p.args || []).map((a) => a.value ?? a.description ?? '').join(' '));
      } else if (m.method === 'Runtime.exceptionThrown') {
        const d = p.exceptionDetails || {};
        this.errors.push('exception: ' + ((d.exception && d.exception.description) || d.text) + ' at ' + (d.url || '') +
          ':' + d.lineNumber);
      } else if (m.method === 'Log.entryAdded' && p.entry && (p.entry.level === 'error' || p.entry.level === 'warning')) {
        const url = p.entry.url || '';
        if (/^(edge|chrome|devtools):/.test(url) || /\/favicon\.ico$/.test(url)) return;   // the browser's own requests
        (p.entry.level === 'error' ? this.errors : this.warnings).push('log: ' + p.entry.text + (url ? ' (' + url + ')' : ''));
      }
    });
  }
  send(method, params = {}, ms) { return this.cdp.send(method, params, this.sid, ms); }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true});
    if (r.exceptionDetails) {
      const d = r.exceptionDetails;
      throw new Error((d.exception && d.exception.description) || d.text);
    }
    return r.result.value;
  }
  async waitFor(expression, what, ms = 6000) {
    const end = Date.now() + ms;
    let last;
    while (Date.now() < end) {
      try { last = await this.eval(expression); if (last) return last; } catch (e) { last = e.message; }
      await sleep(100);
    }
    throw new Error('timed out waiting for ' + what + (last && last !== false ? ' (last: ' + last + ')' : ''));
  }
  async goto(url) {
    let fired;
    const loaded = new Promise((ok) => { fired = ok; });
    const off = (m) => { if (m.sessionId === this.sid && m.method === 'Page.loadEventFired') fired(); };
    this.cdp.on(off);
    await this.send('Page.navigate', {url});
    await Promise.race([loaded, sleep(15000)]);
    this.cdp.listeners.delete(off);
  }
  async size(w, h) {
    await this.send('Emulation.setDeviceMetricsOverride', {width: w, height: h, deviceScaleFactor: 1, mobile: false});
  }
  async click(sel) {
    await this.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)});
      if (!e) throw new Error('no element ${sel.replace(/'/g, '')}'); e.click(); return true; })()`);
  }
  async key(ch, modifiers = 0) {
    const k = keyFor(ch);
    await this.send('Input.dispatchKeyEvent', Object.assign({type: k.text ? 'keyDown' : 'rawKeyDown', modifiers}, k,
      modifiers & 8 && ch === 'Enter' ? {text: '\r'} : {}));
    await this.send('Input.dispatchKeyEvent', {type: 'keyUp', modifiers, key: k.key, code: k.code,
      windowsVirtualKeyCode: k.windowsVirtualKeyCode});
  }
  async type(text) { for (const ch of text) await this.key(ch); }
  async blur() { await this.eval('document.activeElement && document.activeElement.blur(), true'); }
  // a real mouse press and release on an element's centre (a click through the browser's input, with pointer events)
  async press(sel) {
    const at = await this.eval(`(() => { const b = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect();
      return {x: b.left + b.width / 2, y: b.top + b.height / 2}; })()`);
    for (const type of ['mousePressed', 'mouseReleased']) {
      await this.send('Input.dispatchMouseEvent', {type, x: at.x, y: at.y, button: 'left', clickCount: 1});
    }
  }
  async shot(file) {
    // the text caret blinks: hidden for the picture only
    await this.eval(`(() => { const s = document.createElement('style'); s.id = '__vcCaret';
      s.textContent = '* { caret-color: transparent !important; }';
      (document.head || document.documentElement).append(s); return true; })()`);
    try {
      const r = await this.send('Page.captureScreenshot', {format: 'png'}, 30000);
      writeFileSync(file, Buffer.from(r.data, 'base64'));
    } finally {
      await this.eval("(() => { const s = document.getElementById('__vcCaret'); if (s) s.remove(); return true; })()");
    }
  }
}

// ---- the determinism shims (run in the page before its own scripts) ---------------------------------------
function installShims(startMs) {
  if (window.__vc) return;
  const vc = window.__vc = {requests: [], inflight: 0, statuses: 0, intervals: []};
  window.__clock = startMs;
  try { localStorage.clear(); } catch (_) { /* no storage here (about:blank) */ }
  // the clock: Date.now() and new Date() read window.__clock; new Date(value) is unchanged
  const RealDate = Date;
  class FrozenDate extends RealDate {
    constructor(...args) { if (args.length) super(...args); else super(window.__clock); }
    static now() { return window.__clock; }
  }
  window.Date = FrozenDate;
  // short timeouts are counted, so a step can wait until they have run
  const realSetTimeout = window.setTimeout.bind(window), realClearTimeout = window.clearTimeout.bind(window);
  const pending = new Set();
  window.setTimeout = function (fn, ms, ...args) {
    const short = !(ms > 2500);
    const id = realSetTimeout(() => { pending.delete(id); if (typeof fn === 'function') fn(...args); }, ms);
    if (short) pending.add(id);
    return id;
  };
  window.clearTimeout = function (id) { pending.delete(id); realClearTimeout(id); };
  vc.pending = () => pending.size;
  // intervals are held: vc.tick() runs each once, in the order they were set; tick('page') skips the demo's own
  const realClearInterval = window.clearInterval.bind(window);
  const caller = () => {
    const line = (new Error().stack || '').split('\n')[3] || '';
    const m = /\(?((?:https?|file):\/\/[^\s)]*?):\d+:\d+\)?\s*$/.exec(line);
    try { return m ? new URL(m[1]).pathname : ''; } catch (_) { return ''; }
  };
  let nextInterval = 1e7;
  window.setInterval = function (fn, ms, ...args) {
    const id = nextInterval++;
    vc.intervals.push({id, fn, args, demo: /^\/demo(-fakes\.js)?$/.test(caller())});
    return id;
  };
  window.clearInterval = function (id) {
    const i = vc.intervals.findIndex((x) => x.id === id);
    if (i >= 0) vc.intervals.splice(i, 1); else realClearInterval(id);
  };
  vc.tick = (which) => {
    for (const it of vc.intervals.slice()) {
      if (!vc.intervals.includes(it) || (which === 'page' && it.demo) || typeof it.fn !== 'function') continue;
      try { it.fn(...it.args); } catch (e) { realSetTimeout(() => { throw e; }, 0); }
    }
    return vc.intervals.length;
  };
  // the recorder: fetch (also what demo.html assigns to window.fetch) and EventSource
  const wrapFetch = (f) => function (input, init) {
    const u = new URL(typeof input === 'string' ? input : String(input && input.url || input), location.href);
    const rec = {method: String((init && init.method) || 'GET').toUpperCase(), path: u.pathname + u.search};
    if (init && typeof init.body === 'string') rec.body = init.body;
    vc.requests.push(rec);
    vc.inflight++;
    let p;
    try { p = f.call(window, input, init); } catch (e) { vc.inflight--; throw e; }
    return Promise.resolve(p).finally(() => { vc.inflight--; });
  };
  let innerFetch = window.fetch, wrappedFetch = wrapFetch(innerFetch);
  Object.defineProperty(window, 'fetch', {configurable: true, enumerable: true, get: () => wrappedFetch,
    set: (v) => { innerFetch = v; wrappedFetch = wrapFetch(v); }});
  const wrapEventSource = (C) => {
    function EventSourceRecorded(url, init) {
      const u = new URL(String(url), location.href);
      vc.requests.push({method: 'EVENTSOURCE', path: u.pathname + u.search});
      const es = new C(url, init);
      try { es.addEventListener('status', () => { vc.statuses++; }); } catch (_) { /* not an event target */ }
      return es;
    }
    EventSourceRecorded.prototype = C.prototype;
    return EventSourceRecorded;
  };
  let wrappedES = wrapEventSource(window.EventSource);
  Object.defineProperty(window, 'EventSource', {configurable: true, enumerable: true, get: () => wrappedES,
    set: (v) => { wrappedES = wrapEventSource(v); }});
}

// ---- the snapshot (run in the page) -----------------------------------------------------------------------
function takeSnapshot() {
  const squash = (s) => String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
  const pathOf = (e) => {
    if (e === window) return 'window';
    if (e === document) return 'document';
    const parts = [];
    while (e && e.nodeType === 1) {
      if (e.id) { parts.unshift('#' + e.id); break; }
      const p = e.parentElement;
      const tag = e.tagName.toLowerCase();
      if (!p) { parts.unshift(tag); break; }
      const same = [...p.children].filter((c) => c.tagName === e.tagName);
      parts.unshift(tag + (same.length > 1 ? ':' + (same.indexOf(e) + 1) : ''));
      e = p;
    }
    return parts.join('>');
  };
  const ownText = (e) => {
    let t = '';
    for (const n of e.childNodes) if (n.nodeType === 3) t += n.nodeValue;
    return squash(t);
  };
  const dom = [], local = [];
  const walk = (e, depth) => {
    const tag = e.tagName.toLowerCase();
    if (tag === 'script') return;
    const pad = '  '.repeat(depth);
    let d = tag + (e.id ? '#' + e.id : '');
    const cls = [...e.classList].sort();
    if (cls.length) d += '.' + cls.join('.');
    const attrs = [...e.attributes].map((a) => [a.name, a.value]).sort((x, y) => (x[0] < y[0] ? -1 : x[0] > y[0] ? 1 : 0));
    for (const [name, raw] of attrs) {
      if (name === 'id' || name === 'class' || name === 'style') continue;
      let v = raw;
      if (name === 'src' || name === 'href') v = v.slice(0, 40) + '…' + v.length;
      else if (v.length > 160) v = v.slice(0, 160) + '…' + v.length;
      d += ' ' + name + '=' + JSON.stringify(v);
    }
    const live = [];
    if (e.hidden) live.push('hidden');
    if ('disabled' in e && e.disabled) live.push('disabled');
    if ((tag === 'details' || tag === 'dialog') && e.open) live.push('open');
    if (tag === 'input' && (e.type === 'checkbox' || e.type === 'radio')) live.push('checked=' + e.checked);
    if (tag === 'input' || tag === 'select' || tag === 'textarea') live.push('value=' + JSON.stringify(e.value));
    if (tag === 'option' && e.selected) live.push('selected');
    if (live.length) d += ' {' + live.join(' ') + '}';
    const t = ownText(e);
    if (t) d += ' ' + JSON.stringify(t);
    dom.push(pad + d);
    const r = e.getBoundingClientRect();
    const n = (v) => Math.round(v * 10) / 10;
    local.push(pad + tag + (e.id ? '#' + e.id : '') + ' style=' + JSON.stringify(e.getAttribute('style') || '') +
      ' rect=' + [n(r.left), n(r.top), n(r.width), n(r.height)].join(','));
    for (const c of e.children) walk(c, depth + 1);
  };
  walk(document.body, 0);
  const feeds = [];
  for (const li of document.querySelectorAll('#acts > li, #logs > li')) {
    feeds.push(li.parentElement.id + ' ' + [...li.classList].sort().join('.') + ' op=' + (li.dataset.op || '') +
      ' msg=' + (li.dataset.msg || '') + ' src=' + (li.dataset.src || '') + ' ' + JSON.stringify(squash(li.textContent)));
  }
  const controls = [];
  for (const e of document.querySelectorAll('button, input, select, textarea, details')) {
    const bits = [pathOf(e)];
    if (e.disabled) bits.push('disabled');
    if (e.hasAttribute('aria-pressed')) bits.push('pressed=' + e.getAttribute('aria-pressed'));
    if (e.hasAttribute('aria-expanded')) bits.push('expanded=' + e.getAttribute('aria-expanded'));
    if (e.tagName === 'DETAILS') bits.push('open=' + e.open);
    if (e.type === 'checkbox' || e.type === 'radio') bits.push('checked=' + e.checked);
    if ('value' in e && e.tagName !== 'BUTTON') bits.push('value=' + JSON.stringify(e.value));
    bits.push(e.checkVisibility() ? 'visible' : 'not-visible');
    bits.push(JSON.stringify(squash(e.textContent).slice(0, 80)));
    controls.push(bits.join(' '));
  }
  const sel = '[id], button, [data-new], [data-mode], [data-who], dialog, details, summary, form, input, select, ' +
    'textarea, [role]';
  const targets = [window, document, ...document.querySelectorAll(sel)];
  window.__vcTargets = targets;
  const vc = window.__vc || {requests: []};
  return {dom, local, feeds, controls, focus: document.activeElement ? pathOf(document.activeElement) : '',
    targets: targets.map(pathOf), requests: vc.requests.slice()};
}

// ---- golden: repeated blocks stored once ------------------------------------------------------------------
const hashOf = (lines) => createHash('sha1').update(lines.join('\n')).digest('hex').slice(0, 12);
const indentOf = (s) => s.length - s.trimStart().length;
function packTree(lines, blocks) {
  // a subtree of BLOCK_MIN lines or more becomes one '@<hash>' line at its indent; its lines (indent relative
  // to its root, inner subtrees packed first) go into blocks
  const end = (i) => { const d = indentOf(lines[i]); let j = i + 1; while (j < lines.length && indentOf(lines[j]) > d) j++; return j; };
  const pack = (i, j) => {
    const out = [];
    for (let k = i; k < j;) {
      const e = end(k), d = indentOf(lines[k]);
      const inner = [lines[k], ...pack(k + 1, e)];
      if (e - k >= BLOCK_MIN) {
        const rel = inner.map((s) => s.slice(d));
        const key = hashOf(rel);
        blocks[key] = rel;
        out.push(' '.repeat(d) + '@' + key);
      } else {
        out.push(...inner);
      }
      k = e;
    }
    return out;
  };
  return pack(0, lines.length);
}
function unpackTree(lines, blocks) {
  const out = [];
  for (const s of lines) {
    const d = indentOf(s), t = s.slice(d);
    if (t.startsWith('@') && blocks[t.slice(1)]) out.push(...unpackTree(blocks[t.slice(1)], blocks).map((x) => ' '.repeat(d) + x));
    else out.push(s);
  }
  return out;
}
function packGolden(steps) {
  const blocks = {}, out = {};
  for (const [tag, snap] of Object.entries(steps)) {
    const g = {};
    for (const part of GOLDEN_PARTS) {
      let v = snap[part];
      if (part === 'dom') v = packTree(v, blocks);
      else if (Array.isArray(v) && v.length >= BLOCK_MIN && part !== 'requests') {
        const lines = v.map(String), key = hashOf(lines);
        blocks[key] = lines;
        v = '@' + key;
      }
      g[part] = v;
    }
    out[tag] = g;
  }
  return {format: 1, steps: out, blocks};
}
function unpackGolden(golden) {
  const steps = {};
  for (const [tag, g] of Object.entries(golden.steps || {})) {
    const s = {};
    for (const part of GOLDEN_PARTS) {
      let v = g[part];
      if (typeof v === 'string' && v.startsWith('@') && golden.blocks[v.slice(1)]) v = golden.blocks[v.slice(1)];
      if (part === 'dom' && Array.isArray(v)) v = unpackTree(v, golden.blocks);
      s[part] = v;
    }
    steps[tag] = s;
  }
  return steps;
}

// ---- differences ------------------------------------------------------------------------------------------
const asLines = (v) => (Array.isArray(v) ? v.map((x) => (typeof x === 'string' ? x : JSON.stringify(x)))
  : [typeof v === 'string' ? v : JSON.stringify(v)]);
function ancestry(lines, i) {
  // the chain of parents of a dom line, from its indentation
  const chain = [];
  let d = indentOf(lines[i] || '');
  for (let k = i - 1; k >= 0 && d > 0; k--) {
    if (indentOf(lines[k]) < d) { d = indentOf(lines[k]); chain.unshift(lines[k].trim().split(' ')[0]); }
  }
  return chain.join(' > ');
}
function diffPart(before, after, part) {
  // -> null when equal, else {at, where, before: [...], after: [...]} for the first differing window
  const a = asLines(before), b = asLines(after);
  if (a.length === b.length && a.every((x, i) => x === b[i])) return null;
  let s = 0;
  while (s < a.length && s < b.length && a[s] === b[s]) s++;
  let ea = a.length, eb = b.length;
  while (ea > s && eb > s && a[ea - 1] === b[eb - 1]) { ea--; eb--; }
  return {at: s + 1, where: part === 'dom' || part === 'local' ? ancestry(a, s) : '', before: a.slice(s, Math.min(ea, s + 4)),
    after: b.slice(s, Math.min(eb, s + 4)), changed: Math.max(ea - s, eb - s)};
}
function diffSteps(before, after, parts, label) {
  const found = [];
  for (const tag of Object.keys(before)) if (!(tag in after)) found.push({step: tag, part: '-', text: 'missing in ' + label});
  for (const tag of Object.keys(after)) if (!(tag in before)) found.push({step: tag, part: '-', text: 'new, not in ' + label});
  for (const tag of Object.keys(before)) {
    if (!(tag in after)) continue;
    for (const part of parts) {
      const d = diffPart(before[tag][part], after[tag][part], part);
      if (d) found.push({step: tag, part, d});
    }
  }
  return found;
}
function showDiff(f) {
  if (!f.d) return '  ' + f.step + ': ' + f.text;
  const d = f.d;
  const out = ['  ' + f.step + ' ' + f.part + ': ' + d.changed + ' line(s) differ from line ' + d.at +
    (d.where ? ' (in ' + d.where + ')' : '')];
  for (const s of d.before) out.push('      before: ' + s.trim().slice(0, 220));
  for (const s of d.after) out.push('      after:  ' + s.trim().slice(0, 220));
  return out.join('\n');
}

// ---- the run ----------------------------------------------------------------------------------------------
class Run {
  constructor(page, out, opts) {
    this.page = page; this.out = out; this.opts = opts; this.failures = [];
    this.snaps = {A: {}, B: {}, C: {}}; this.target = 'A'; this.handlers = []; this.scripts = [];
    this.serverT = START_MS / 1000;
  }
  fail(what, why) { this.failures.push([what, why]); console.log('  FAIL  ' + what + ': ' + why); }
  async settle(maxMs = 5000) {
    const end = Date.now() + maxMs;
    await sleep(60);
    while (Date.now() < end) {
      let s;
      try { s = await this.page.eval('(() => { const v = window.__vc; return v ? [v.inflight, v.pending()] : [0, 0]; })()'); } catch { s = [1, 0]; }
      if (!s[0] && !s[1]) break;
      await sleep(60);
    }
    try { await this.page.eval('new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(() => ok(true))))'); } catch { /* navigating */ }
  }
  async layoutStill(maxMs = 6000) {
    // target C: the app page's fake backend runs on the wall clock and some regions finish their layout late, so
    // wait until every box (the terminal and the frame number aside) is where it was 300 ms before
    const boxes = `(() => { const out = []; for (const e of document.querySelectorAll('body *')) {
      if (e.closest('#term') || e.id === 'frameno') continue; const r = e.getBoundingClientRect();
      out.push([r.left, r.top, r.width, r.height].map(Math.round).join(',')); } return out.join(';'); })()`;
    const end = Date.now() + maxMs;
    let last = await this.page.eval(boxes);
    while (Date.now() < end) {
      await sleep(300);
      const now = await this.page.eval(boxes);
      if (now === last) return;
      last = now;
    }
  }
  async statusAfter() {
    // target B: wait for one more status event from the server, so the page's last status is at the current clock
    const n = await this.page.eval('window.__vc.statuses');
    await this.page.waitFor('window.__vc.statuses > ' + n, 'a status event', 4000);
  }
  async snap(tag, {tick = 'all'} = {}) {
    const p = this.page;
    await this.settle();
    if (tick) await p.eval('window.__vc.tick(' + JSON.stringify(tick === 'page' ? 'page' : '') + ')');
    if (this.target === 'B') await this.statusAfter();
    await this.settle();
    if (this.target === 'C') await this.layoutStill();
    const s = await p.eval('(' + takeSnapshot.toString() + ')()');
    const listeners = [];
    const {result} = await p.send('Runtime.evaluate', {expression: 'window.__vcTargets', objectGroup: 'vc'});
    const {result: props} = await p.send('Runtime.getProperties', {objectId: result.objectId, ownProperties: true});
    const byIndex = new Map(props.filter((x) => /^\d+$/.test(x.name) && x.value && x.value.objectId)
      .map((x) => [Number(x.name), x.value.objectId]));
    for (let i = 0; i < s.targets.length; i++) {
      if (!byIndex.has(i)) continue;
      const r = await p.send('DOMDebugger.getEventListeners', {objectId: byIndex.get(i)});
      for (const l of r.listeners) {
        listeners.push(s.targets[i] + ' ' + l.type + (l.useCapture ? ' capture' : '') + (l.passive ? ' passive' : '') +
          (l.once ? ' once' : ''));
        const text = l.handler && l.handler.description ? l.handler.description.replace(/\s+/g, ' ').slice(0, 160) : '';
        this.handlers.push(this.target + '/' + tag + ' ' + s.targets[i] + ' ' + l.type + ': ' + text);
      }
    }
    await p.send('Runtime.releaseObjectGroup', {objectGroup: 'vc'});
    await p.eval('delete window.__vcTargets, true');
    const snap = {dom: s.dom, feeds: s.feeds, controls: s.controls, focus: s.focus, listeners,
      requests: this.target === 'B' ? {page: s.requests, server: await this.calls()} : s.requests,
      local: s.local, console: [...p.errors, ...p.warnings]};
    if (p.errors.length) this.fail(this.target + '/' + tag + ' console', p.errors.slice(0, 4).join(' | '));
    p.errors = []; p.warnings = [];
    const dir = join(this.out, this.target);
    mkdirSync(dir, {recursive: true});
    writeFileSync(join(dir, tag + '.json'), JSON.stringify(snap, null, 1).replace(/\n/g, '\r\n') + '\r\n');
    await p.shot(join(dir, tag + '.png'));
    this.snaps[this.target][tag] = snap;
    return snap;
  }
  // target A: the demo page, with the CSP bypassed
  async demo(query, [w, h] = [1600, 900]) {
    const q = new URLSearchParams('still=1&paused=1');
    for (const [k, v] of new URLSearchParams(query || '')) q.set(k, v);
    await this.page.send('Page.setBypassCSP', {enabled: true});
    await this.page.size(w, h);
    await this.page.goto(this.opts.viewer + '/demo?' + q.toString());
    await this.page.waitFor("document.readyState === 'complete' && !!document.getElementById('clock')", 'the demo page', 10000);
    await this.settle();
  }
  // target B: the control port of viewer_backend.py
  async ctl(path, body) {
    const r = await fetch(this.opts.control + path, {method: 'POST', body: JSON.stringify(body || {}),
      headers: {'Content-Type': 'application/json'}});
    if (!r.ok) throw new Error('control ' + path + ' answered ' + r.status);
    return r.json();
  }
  async calls() {
    if (this.target !== 'B') return [];
    return (await (await fetch(this.opts.control + '/calls')).json()).calls;
  }
  async advance(seconds) {
    this.serverT += seconds;
    await this.ctl('/clock', {t: this.serverT});
    await this.page.eval('window.__clock = ' + Math.round(this.serverT * 1000) + ', true');
  }
  async step(name, fn) {
    if (this.opts.steps && !this.opts.steps.test(name)) return;
    const t0 = Date.now();
    let r;
    try { r = await fn(); } catch (e) { this.fail(this.target + '/' + name, e && e.message || String(e)); return; }
    if (r === 'skipped') return;
    console.log('  ok    ' + this.target + '/' + name + ' (' + ((Date.now() - t0) / 1000).toFixed(1) + ' s)');
  }
}

async function clickSettled(run, sel) { await run.page.click(sel); await run.settle(); }
const shotMsgOk = "document.getElementById('shotmsg').dataset.kind === 'ok'";

async function targetA(run) {
  run.target = 'A';
  const p = run.page;
  await run.step('A1', async () => {
    for (const size of [[1600, 900], [1100, 800], [700, 900]]) {
      await run.demo('', size);
      await p.waitFor("document.querySelectorAll('#acts > li').length >= 20 && !document.getElementById('popCount').hidden",
        'the replay (actions, conversation, pop-up)');
      await run.snap('A1-live-' + size[0]);
    }
  });
  await run.step('A2', async () => {
    await run.demo('');
    await p.eval("document.getElementById('talkText').focus(), true");
    await p.type('hello');
    await p.key('Enter');
    await p.waitFor("document.getElementById('talkHint').textContent.startsWith('Sent')", 'the message sent');
    await run.snap('A2-sent');
    await p.type('one');
    await p.key('Enter', 8);
    await p.type('two');
    await p.waitFor("document.getElementById('talkText').value === 'one\\ntwo'", 'Shift+Enter to keep a new line');
    await run.snap('A2-newline');
  });
  await run.step('A3', async () => {
    await run.demo('');
    const t0 = Date.now();
    await p.click('#end');
    await p.waitFor("document.getElementById('end').dataset.armed === '1'", 'End game armed');
    await run.snap('A3-armed');
    const left = ARM_MS + 100 - (Date.now() - t0);
    if (left < 0) throw new Error('the armed snapshot took longer than ' + ARM_MS + ' ms');
    await sleep(left);
    await p.waitFor("!document.getElementById('end').dataset.armed", 'End game disarmed');
    await run.snap('A3-disarmed');
    await p.click('#end');
    await p.click('#end');
    await p.waitFor(shotMsgOk, 'the game ending');
    await run.snap('A3-ended');
  });
  await run.step('A4', async () => {
    await run.demo('');
    for (const mode of ['lmh', 'wire', 'hybrid']) {
      await clickSettled(run, `.pm-label[data-mode="${mode}"]`);
      await p.waitFor(`document.getElementById('playmode').dataset.mode === '${mode}'`, 'play mode ' + mode);
      await run.snap('A4-' + mode);
    }
  });
  await run.step('A5', async () => {
    await run.demo('');
    await clickSettled(run, '#play');
    await run.snap('A5-play');
    await clickSettled(run, '#slower');
    await clickSettled(run, '#faster');
    await p.blur();
    for (const k of [' ', '-', '+']) { await p.key(k); await run.settle(); }
    await run.snap('A5-keys');
  });
  await run.step('A6', async () => {
    await run.demo('');
    await p.blur();
    await p.key('m'); await run.snap('A6-muted');
    await p.key('m'); await run.snap('A6-unmuted');
    await p.key('t'); await run.snap('A6-theater');
    await p.key('t'); await run.snap('A6-default');
    // F: the fallback (the page's own RONDBG_FORCE_FS_FALLBACK), which Esc leaves; then the browser's full screen,
    // which F leaves (headless Edge grants it to a key press and keeps Esc for itself)
    await p.eval('window.RONDBG_FORCE_FS_FALLBACK = true');
    await p.key('f'); await run.snap('A6-full-fallback');
    await p.key('Escape'); await run.snap('A6-full-escape');
    await p.eval('delete window.RONDBG_FORCE_FS_FALLBACK, true');
    await p.key('f');
    await p.waitFor("!!document.fullscreenElement", 'the browser\'s full screen');
    await run.snap('A6-full-native');
    await p.key('f');
    await p.waitFor("!document.fullscreenElement", 'the browser\'s full screen left');
    await run.snap('A6-full-native-exit');
    await run.demo('fs=1');
    await run.snap('A6-fs-start');
    await p.blur();
    await p.key('Escape'); await run.snap('A6-fs-escape');
  });
  await run.step('A7', async () => {
    await run.demo('');
    await clickSettled(run, '#newBtn');
    await run.snap('A7-menu');
    for (const k of ['ArrowDown', 'ArrowUp', 'Home', 'End']) await p.key(k);
    await run.snap('A7-menu-keys');
    await p.key('Escape');
    await run.snap('A7-menu-escape');
    const open = async (which) => {
      await p.click('#newBtn');
      await clickSettled(run, `[data-new="${which}"]`);
      await p.waitFor(`document.getElementById('${which === 'battle' ? 'battleDlg' : 'ctwDlg'}').open`, which + ' window');
    };
    await open('battle');
    await p.waitFor("document.querySelectorAll('#plRows tr').length > 0", 'the battle rows');
    await run.snap('A7-battle');
    await clickSettled(run, '#plAdd');
    await run.snap('A7-battle-add');
    await p.eval(`(() => { const s = document.getElementById('rule-gamerules'); s.value = 'Custom';
      s.dispatchEvent(new Event('change', {bubbles: true})); return true; })()`);
    await run.snap('A7-battle-custom');
    await clickSettled(run, '#battleReset');
    await p.waitFor("document.getElementById('battleMsg').textContent.startsWith('Back to')", 'the battle reset');
    await run.snap('A7-battle-reset');
    await clickSettled(run, '#battleCancel');
    await run.snap('A7-battle-cancel');
    await open('battle');
    await clickSettled(run, '#battleStart');
    await p.waitFor("!document.getElementById('battleDlg').open", 'the battle started');
    await run.snap('A7-battle-start');
    await open('ctw');
    await p.waitFor("document.getElementById('ctwNation').options.length > 2", 'the nation list');
    await run.snap('A7-ctw');
    await p.eval(`(() => { const s = document.getElementById('ctwNation'); s.value = 'Spanish';
      s.dispatchEvent(new Event('change', {bubbles: true})); return true; })()`);
    await clickSettled(run, '#ctwCancel');
    await run.snap('A7-ctw-cancel');
    await open('ctw');
    await clickSettled(run, '#ctwStart');
    await p.waitFor("!document.getElementById('ctwDlg').open", 'the campaign started');
    await run.snap('A7-ctw-start');
  });
  await run.step('A8', async () => {
    await run.demo('');
    await clickSettled(run, '#shot');
    await p.waitFor(shotMsgOk, 'the screenshot message');
    await run.snap('A8-screenshot');
  });
  await run.step('A9', async () => {
    await run.demo('');
    await p.eval('window.__clock += 5000, true');
    await run.snap('A9-stale', {tick: 'page'});
    await p.eval('window.__clock -= 5000, true');
    await run.snap('A9-back', {tick: 'page'});
  });
  await run.step('A10', async () => {
    const variants = ['state=nogame', 'state=waiting', 'state=small', 'online=1', 'players=0', 'players=8', 'theater=1',
      'mode=wire', 'paused=0&speed=0', 'audio=blocked', 'open=battle', 'open=ctw', 'open=menu', 'theme=light'];
    for (const v of variants) {
      await run.demo(v);
      const tag = 'A10-' + v.replace(/[=&]/g, '-');
      await run.snap(tag);
      if (v === 'audio=blocked') {
        await p.press('#clock');
        await run.snap(tag + '-click');
      }
    }
  });
  await run.step('A11', async () => {
    const html = await (await fetch(run.opts.viewer + '/demo')).text();
    if (/<script(?![^>]*\bsrc=)[^>]*>/i.test(html)) {
      console.log('  skip  A/A11: demo.html still has inline scripts (they run at /demo only with the CSP bypassed)');
      return 'skipped';
    }
    await p.send('Page.setBypassCSP', {enabled: false});
    await p.size(1600, 900);
    p.errors = []; p.warnings = [];
    await p.goto(run.opts.viewer + '/demo?still=1&paused=1');
    await p.waitFor("document.getElementById('pic') && document.getElementById('pic').naturalWidth > 0",
      'the demo picture with the CSP in force', 10000);
    await run.settle();
    if (p.errors.length) throw new Error('console: ' + p.errors.slice(0, 4).join(' | '));
    p.warnings = [];
  });
}

const B_GAME = {pid: 4120, run: 'viewer-check', exe_variant: 'stock+4gb', frame: 9000, playing: true, paused: false,
  speed: 2, mp: false, mode: 'headless', activation: 'pointer', drawn: 8990, shownScenes: 8990, flips: 8995, presented: 8990,
  activeCleared: 0, captureDll: 'loaded', input: {x: 640, y: 360, posted: 40, busy: false}, popups: [],
  headlessError: null, window: {w: 1280, h: 720}, modal: false};
const B_PLAYERS = [
  {player: 1, slot: 1, leader: 0, name: 'Agent Smith', nation: 'Dutch', human: false, you: true, defeated: false, team: 1,
    age: 'Classical', age_index: 1, score: 1240, team_score: 1100,
    treasury: {food: 1240, timber: 860, wealth: 300, knowledge: 120, metal: 410, oil: 0},
    rate: {food: 96, timber: 64, wealth: 38, knowledge: 22, metal: 40, oil: 0}, cities: 2, military: 31,
    techs: {military: 2, civic: 3, commerce: 1, science: 2}},
  {player: 2, slot: 2, leader: 1, name: 'King Philip II', nation: 'Spanish', human: false, you: false, defeated: false,
    team: 2, age: 'Ancient', age_index: 0, score: 980,
    treasury: {food: 600, timber: 420, wealth: 150, knowledge: 40, metal: 0, oil: 0},
    rate: {food: 70, timber: -12, wealth: 20, knowledge: 8, metal: 0, oil: 0}, cities: 1, military: 12,
    techs: {military: 1, civic: 1, commerce: 0, science: 1}},
  {player: 3, slot: 3, leader: 2, name: 'Montezuma', nation: 'Aztecs', human: false, you: false, defeated: true, team: 2,
    age: 'Ancient', age_index: 0, score: 310,
    treasury: {food: 0, timber: 0, wealth: 0, knowledge: 0, metal: 0, oil: 0},
    rate: {food: 0, timber: 0, wealth: 0, knowledge: 0, metal: 0, oil: 0}, cities: 0, military: 0,
    techs: {military: 0, civic: 0, commerce: 0, science: 0}},
];
function bEvents(t0) {
  const act = (k, op, args, result, extra = {}) => ({type: 'action', t: t0 + k, frame: 9000 - 300 + k * 10,
    source: 'mcp', op, args, result: result || {}, ms: 10 + k, ...extra});
  const log = (k, src, text) => ({type: 'log', src, text, frame: 9000 - 300 + k * 10, t: t0 + k});
  return [
    act(1, 'move', {x: 420, y: 300}),
    act(2, 'click', {x: 520, y: 380, button: 'left', double: false}),
    act(3, 'drag', {x1: 400, y1: 330, x2: 720, y2: 470, button: 'left'}),
    act(4, 'wheel', {x: 640, y: 360, delta: 240}),
    act(5, 'key', {key: '.', command: 'OPTION_CYCLE_PEASANT'}, {changes: ['selection: 0 -> 1 object(s)',
      'THE CAMERA MOVED by (-1600, 2400)']}),
    act(6, 'type', {text: 'hello from the agent'}),
    act(7, 'look', {}, {frame: 8700, stale: true, warning: 'OLD PICTURE: no new picture in 3 s, so this one is from frame ' +
      '8700; the game drew nothing meanwhile.'}),
    act(8, 'click', {x: 300, y: 900, button: 'left'}, {error: 'point 300, 900 lies outside the 1280 x 720 client area'}),
    act(9, 'say', {id: 1, kind: 'say', text: 'Build a church near the city'}, {}, {source: 'viewer', ms: 0}),
    {type: 'message-read', id: 1, read: t0 + 10},
    act(11, 'reply', {text: 'A church needs the Classical Age; researching it first.', to: [1]}, {}, {ms: 0}),
    {type: 'message-answered', ids: [1], answered: t0 + 12},
    log(13, 'A', 'BHS: compiled scenario\\scriptlibrary\\aitools.bhs (0 errors)'),
    log(14, 'W', 'Loading map "Highlands" 6 players'),
    log(15, 'H', 'headless window 1 cloaked'),
    log(16, 'C', 'capture DLL loaded'),
    log(17, 'P', 'a pop-up line'),
    log(18, 'L', 'load C:\\Windows\\SysWOW64\\dsound.dll'),
    log(19, 'X', 'a line from an unknown source'),
    {type: 'popup', caption: 'Rise of Nations', text: 'The connection to the Steam servers was lost. Continue offline?',
      answer: 'OK (automation)', frame: 8900, t: t0 + 20},
    {type: 'popup', caption: '', text: 'An unanswered window', answer: null, frame: 8910, t: t0 + 21},
  ];
}

async function targetB(run) {
  run.target = 'B';
  const p = run.page;
  await run.ctl('/reset');
  await p.send('Page.setBypassCSP', {enabled: false});
  await run.step('B1', async () => {
    await p.size(1600, 900);
    await p.goto(run.opts.viewer + '/');
    await p.waitFor("document.getElementById('phTitle') && document.getElementById('phTitle').textContent === 'No game running'",
      'the page with no game', 10000);
    await run.snap('B1-no-game');
  });
  await run.step('B2', async () => {
    await run.ctl('/game', {status: B_GAME, players: B_PLAYERS});
    await p.waitFor("document.getElementById('clock').textContent !== '--:--'", 'the game in the status', 8000);
    // the page's ticker (a held interval) marks a picture whose load event has not come as shown
    await p.waitFor("window.__vc.tick('page') >= 0 && document.getElementById('pic').naturalWidth > 0 && " +
      "document.getElementById('placeholder').hidden", 'the picture from /stream.mjpg', 8000);
    await p.waitFor("document.getElementById('facts').textContent.includes('Viewers1')", 'one picture stream', 8000);
    await run.snap('B2-game');
  });
  await run.step('B3', async () => {
    const t0 = run.serverT;
    for (const ev of bEvents(t0)) {
      await run.advance(1);
      await run.ctl('/emit', ev);
    }
    await p.waitFor("document.querySelectorAll('#logs > li').length >= 9", 'the emitted events');
    await run.snap('B3-feeds');
  });
  await run.step('B4', async () => {
    await p.eval("document.getElementById('talkText').focus(), true");
    await p.type('hello');
    await p.key('Enter');
    await p.waitFor("document.getElementById('talkHint').textContent.startsWith('Sent')", 'the message sent');
    await clickSettled(run, '.pm-label[data-mode="lmh"]');
    await p.waitFor("document.getElementById('playmode').dataset.mode === 'lmh'", 'play mode lmh', 4000);
    await clickSettled(run, '#play');
    await p.waitFor("document.getElementById('play').dataset.state === 'paused'", 'the game paused');
    await clickSettled(run, '#faster');
    await clickSettled(run, '#shot');
    await p.waitFor(shotMsgOk, 'the screenshot message (last: ' + await p.eval("document.getElementById('shotmsg').textContent + ' ' + document.getElementById('shot').disabled") + ')');
    await p.click('#end');
    await clickSettled(run, '#end');
    await p.waitFor(shotMsgOk + " && document.getElementById('shotmsg').textContent.startsWith('The game is ending')",
      'the game ending');
    await run.snap('B4-buttons');
  });
  await run.step('B5', async () => {
    await run.ctl('/game', {status: null});
    await p.waitFor("document.getElementById('phTitle').textContent === 'No game running'", 'the placeholder', 8000);
    await p.waitFor("document.getElementById('facts').textContent.includes('Viewers0')", 'the stream closed', 8000);
    await run.snap('B5-game-stopped');
  });
  await run.step('B6', async () => {
    for (const value of ['viewer-check', null]) {
      await p.eval('window.__marker = 1, true');
      await run.ctl('/page-version', {value});
      await p.waitFor("!window.__marker && document.readyState === 'complete' && !!document.getElementById('clock')",
        'the tab to reload', 8000);
    }
    await p.waitFor("document.getElementById('phTitle').textContent === 'No game running'", 'the page after the reload', 8000);
    await run.snap('B6-reloaded');
  });
  await run.step('B7', async () => {
    const bad = run.scripts.filter((s) => s.status !== 200 || !/^text\/javascript/.test(s.mime));
    if (!run.scripts.length) throw new Error('no script responses seen');
    if (bad.length) throw new Error(bad.length + ' script(s) not 200 text/javascript: ' + JSON.stringify(bad.slice(0, 3)));
    console.log('        ' + run.scripts.length + ' script responses, all 200 text/javascript');
  });
}

const C_SCENARIOS = ['first-run', 'setup-problems', 'ready', 'playing', 'online', 'agent-waiting', 'engine-failed',
  'theater', 'first-agent', 'first-guide', 'you-playing', 'after-battle'];
async function targetC(run) {
  run.target = 'C';
  const p = run.page;
  await p.send('Page.setBypassCSP', {enabled: false});
  const load = async (s) => {
    await p.size(1600, 900);
    await p.goto(run.opts.app + '/?scenario=' + s);
    await p.waitFor("document.body && document.body.dataset.ready === '1'", 'data-ready', 15000);
    await sleep(900);
    await run.settle();
  };
  for (const s of C_SCENARIOS) {
    await run.step('C-' + s, async () => { await load(s); await run.snap('C-' + s); });
  }
  await run.step('C-playing-pass', async () => {
    await load('playing');
    await p.waitFor("!document.getElementById('slower').disabled", 'the play controls', 8000);
    await clickSettled(run, '#slower');
    await clickSettled(run, '#faster');
    await run.snap('C-playing-speed');
    await p.blur();
    await p.key('f');
    await run.snap('C-playing-full');
    await p.key('f');
    await clickSettled(run, '#tabOutput');
    await run.snap('C-playing-output');
  });
}

// ---- screenshots compared in the page ---------------------------------------------------------------------
async function pixelDiff(page, a, b) {
  const fn = async (x, y) => {
    const load = (src) => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = src; });
    const [ia, ib] = await Promise.all([load(x), load(y)]);
    if (ia.width !== ib.width || ia.height !== ib.height) return -1;
    const px = (img) => {
      const c = new OffscreenCanvas(img.width, img.height), g = c.getContext('2d');
      g.drawImage(img, 0, 0);
      return g.getImageData(0, 0, img.width, img.height).data;
    };
    const da = px(ia), db = px(ib);
    let n = 0;
    for (let i = 0; i < da.length; i += 4) {
      if (da[i] !== db[i] || da[i + 1] !== db[i + 1] || da[i + 2] !== db[i + 2] || da[i + 3] !== db[i + 3]) n++;
    }
    return n;
  };
  const url = (f) => 'data:image/png;base64,' + readFileSync(f).toString('base64');
  return page.eval('(' + fn.toString() + ')(' + JSON.stringify(url(a)) + ', ' + JSON.stringify(url(b)) + ')');
}

// Target C's fake backend (tests/ui/fake_backend.py) stamps its events and frames with the wall clock, and the agent
// pane's terminal fills in at its own pace; neither is the viewer's code. Before comparing two runs of target C,
// the terminal's subtree is left out and the frame numbers, the game time and clock times are replaced by
// placeholders.
function appSteady(steps) {
  const scrub = (s) => String(s).replace(/\bframe [\d,]+/g, 'frame #').replace(/\b\d{1,2}:\d{2}:\d{2}( [AP]M)?/g, 'hh:mm:ss');
  const dropTerm = (lines) => {
    const out = [];
    let skip = -1;
    for (const line of lines) {
      const d = indentOf(line);
      if (skip >= 0 && d > skip) continue;
      skip = /^[a-z0-9-]+#term[.\s{]/.test(line.slice(d)) ? d : -1;
      const gameClock = /^span#clock[.\s]/.test(line.slice(d));     // the game time, from the frame number
      out.push(scrub(gameClock ? line.replace(/"\d+:\d{2}(:\d{2})?"/, '"m:ss"') : line));
    }
    return out;
  };
  const out = {};
  for (const [tag, snap] of Object.entries(steps)) {
    const s = {...snap};
    for (const part of ['dom', 'local']) if (Array.isArray(s[part])) s[part] = dropTerm(s[part]);
    for (const part of ['feeds', 'controls']) if (Array.isArray(s[part])) s[part] = s[part].map(scrub);
    out[tag] = s;
  }
  return out;
}

function readSnaps(dir) {
  const out = {};
  if (!existsSync(dir)) return out;
  for (const f of readdirSync(dir)) if (f.endsWith('.json')) out[f.slice(0, -5)] = JSON.parse(readFileSync(join(dir, f), 'utf8'));
  return out;
}

async function compareBefore(run, page, before) {
  const lines = [];
  let fails = 0, pixels = 0;
  for (const t of ['A', 'B', 'C']) {
    const old = readSnaps(join(before, t)), now = run.snaps[t];
    if (!Object.keys(old).length || !Object.keys(now).length) {
      lines.push(t + ': not compared (' + (Object.keys(old).length ? 'not run now' : 'not in ' + before) + ')');
      continue;
    }
    const scope = run.opts.steps ? Object.fromEntries(Object.entries(old).filter(([k]) => k in now)) : old;
    const parts = t === 'C' ? [...GOLDEN_PARTS, 'local'] : ['local'];
    const found = t === 'C' ? diffSteps(appSteady(scope), appSteady(now), parts, before) : diffSteps(scope, now, parts, before);
    fails += found.length;
    lines.push(t + ': ' + Object.keys(now).length + ' snapshots, ' + found.length + ' difference(s)' +
      (t === 'C' ? '' : ' in the local parts (the rest is the golden\'s)'));
    for (const f of found) lines.push(showDiff(f));
    for (const tag of Object.keys(now)) {
      const a = join(before, t, tag + '.png'), b = join(run.out, t, tag + '.png');
      if (!existsSync(a) || !existsSync(b)) continue;
      const n = await pixelDiff(page, a, b);
      if (n !== 0) { pixels++; lines.push('  ' + t + '/' + tag + ' screenshot: ' + (n < 0 ? 'size differs' : n + ' pixel(s) differ') + ' (review)'); }
    }
  }
  writeFileSync(join(run.out, 'compare.txt'), lines.join('\r\n') + '\r\n');
  console.log('\ncompare with ' + before + ':');
  for (const l of lines.slice(0, 40)) console.log('  ' + l);
  if (lines.length > 40) console.log('  ... ' + (lines.length - 40) + ' more lines in ' + join(run.out, 'compare.txt'));
  console.log('  ' + fails + ' difference(s), ' + pixels + ' screenshot(s) with pixel differences');
  return fails;
}

async function launch() {
  const udd = mkdtempSync(join(tmpdir(), 'rvdbg-viewer-check-'));
  const proc = spawn(EDGE, ['--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + udd, '--no-first-run',
    '--no-default-browser-check', '--disable-extensions', '--disable-sync', '--disable-background-networking',
    '--mute-audio', '--autoplay-policy=no-user-gesture-required', '--lang=en-US', '--window-size=1600,900',
    // the demo paints its picture on a canvas: the GPU canvas gives a slightly different JPEG on each load, the
    // software one the same bytes every time
    '--disable-gpu', '--disable-accelerated-2d-canvas', '--disable-gpu-rasterization', 'about:blank'],
  {stdio: 'ignore'});
  const portFile = join(udd, 'DevToolsActivePort');
  const end = Date.now() + 20000;
  while (!existsSync(portFile) || readFileSync(portFile, 'utf8').split('\n').length < 2) {
    if (Date.now() > end) throw new Error('Edge did not open its DevTools port');
    await sleep(100);
  }
  const [port, path] = readFileSync(portFile, 'utf8').split('\n').map((s) => s.trim());
  const cdp = new Cdp('ws://127.0.0.1:' + port + path);
  await cdp.open();
  return {cdp, proc, udd};
}

function parseArgs(argv) {
  const pos = [], opts = {update: false};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--update') opts.update = true;
    else if (a === '--app' || a === '--compare' || a === '--control' || a === '--steps') {
      if (i + 1 >= argv.length) return null;
      opts[a.slice(2)] = argv[++i];
    } else if (a.startsWith('--')) return null;
    else pos.push(a);
  }
  if (pos.length !== 2) return null;
  opts.viewer = pos[0].replace(/\/+$/, '');
  opts.outDir = resolve(pos[1]);
  if (opts.app) opts.app = opts.app.replace(/\/+$/, '');
  if (!opts.control) {
    const u = new URL(opts.viewer);
    opts.control = u.protocol + '//' + u.hostname + ':' + (Number(u.port) + 1);
  }
  opts.control = opts.control.replace(/\/+$/, '');
  if (opts.steps) opts.steps = new RegExp(opts.steps);
  return opts;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (!opts) {
    console.log('usage: node tests/ui/viewer-check.mjs <viewer url> <out dir> [--control <url>] [--app <fake backend url>]' +
      ' [--update] [--compare <before dir>] [--steps <regex>]');
    process.exit(2);
  }
  const out = opts.outDir;
  rmSync(out, {recursive: true, force: true});
  mkdirSync(out, {recursive: true});
  const {cdp, proc, udd} = await launch();
  let run, page;
  let exit = 0;
  try {
    const {targetId} = await cdp.send('Target.createTarget', {url: 'about:blank'});
    const {sessionId} = await cdp.send('Target.attachToTarget', {targetId, flatten: true});
    page = new Page(cdp, sessionId);
    for (const m of ['Page.enable', 'Runtime.enable', 'Log.enable', 'Network.enable', 'DOM.enable']) await page.send(m);
    await page.send('Emulation.setTimezoneOverride', {timezoneId: 'UTC'});
    await page.send('Emulation.setLocaleOverride', {locale: 'en-US'});
    await page.send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-reduced-motion', value: 'reduce'},
      {name: 'prefers-color-scheme', value: 'light'}]});
    await page.send('Page.addScriptToEvaluateOnNewDocument', {source: '(' + installShims.toString() + ')(' + START_MS + ');'});
    run = new Run(page, out, opts);
    cdp.on((m) => {
      if (m.sessionId !== sessionId || run.target !== 'B') return;
      const p = m.params || {};
      if (m.method === 'Network.responseReceived' && p.type === 'Script') {
        run.scripts.push({url: p.response.url, status: p.response.status, mime: p.response.mimeType});
      } else if (m.method === 'Network.loadingFailed' && p.type === 'Script') {
        run.scripts.push({url: '?', status: 0, mime: 'failed: ' + p.errorText});
      }
    });
    console.log('target A: ' + opts.viewer + '/demo (CSP bypassed)');
    await targetA(run);
    console.log('target B: ' + opts.viewer + '/ (control ' + opts.control + ')');
    await targetB(run);
    if (opts.app) {
      console.log('target C: ' + opts.app + ' (the app page)');
      await targetC(run);
    }
    writeFileSync(join(out, 'handlers.txt'), run.handlers.join('\r\n') + '\r\n');

    const now = {...run.snaps.A, ...run.snaps.B};
    const goldenNow = packGolden(now);
    const text = JSON.stringify(goldenNow, null, 1).replace(/\n/g, '\r\n') + '\r\n';
    console.log('\nsnapshots: A ' + Object.keys(run.snaps.A).length + ', B ' + Object.keys(run.snaps.B).length +
      ', C ' + Object.keys(run.snaps.C).length + '; golden ' + Math.round(text.length / 1024) + ' KB (' +
      Object.keys(goldenNow.blocks).length + ' blocks)');
    writeFileSync(join(out, 'golden-now.json'), text);
    if (opts.update) {
      if (opts.steps) { console.log('not updated: --steps runs only some steps'); exit = 1; }
      else if (run.failures.length) { console.log('not updated: ' + run.failures.length + ' failure(s)'); exit = 1; }
      else { writeFileSync(GOLDEN, text); console.log('golden updated: ' + GOLDEN); }
    } else if (!existsSync(GOLDEN)) {
      run.fail('golden', 'no ' + GOLDEN + ' (make it with --update)');
    } else {
      let before = unpackGolden(JSON.parse(readFileSync(GOLDEN, 'utf8')));
      if (opts.steps) before = Object.fromEntries(Object.entries(before).filter(([k]) => k in now));
      const found = diffSteps(before, unpackGolden(goldenNow), GOLDEN_PARTS, 'the golden');
      writeFileSync(join(out, 'golden-diff.txt'), found.map(showDiff).join('\r\n') + '\r\n');
      if (found.length) {
        console.log('\ngolden: ' + found.length + ' difference(s) (all in ' + join(out, 'golden-diff.txt') + '):');
        for (const f of found.slice(0, 8)) console.log(showDiff(f));
        run.failures.push(['golden', found.length + ' difference(s)']);
      } else {
        console.log('golden: no difference (' + Object.keys(before).length + ' steps)');
      }
    }
    if (opts.compare) {
      if (await compareBefore(run, page, resolve(opts.compare))) run.failures.push(['compare', 'differences with ' + opts.compare]);
    }
  } finally {
    try { await cdp.send('Browser.close', {}, undefined, 5000); } catch { /* already closing */ }
    cdp.close();
    await sleep(600);
    try { proc.kill(); } catch { /* gone */ }
    for (let i = 0; i < 10; i++) {
      try { rmSync(udd, {recursive: true, force: true}); break; } catch { await sleep(300); }
    }
  }
  const failures = run ? run.failures : [['run', 'did not start']];
  console.log('\n' + (failures.length ? failures.length + ' failure(s):' : 'viewer check passed'));
  for (const [what, why] of failures.slice(0, 20)) console.log('  ' + what + ': ' + why);
  process.exit(failures.length || exit ? 1 : 0);
}

main().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
