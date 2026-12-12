// Headless Edge over raw CDP for the UI check: launch() starts Edge with its own profile folder, Cdp is the
// DevTools WebSocket, Page one tab with the helpers the checks call (eval, click, type, text, visibility, shot...).
import {spawn} from 'node:child_process';
import {existsSync, mkdtempSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';

export const EDGE = process.env.RVDBG_EDGE || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';

// ---- CDP --------------------------------------------------------------------------------------------
export class Cdp {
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

export const KEYS = {
  Enter: {key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r'},
  Escape: {key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27},
  ' ': {key: ' ', code: 'Space', windowsVirtualKeyCode: 32, text: ' '},
  '`': {key: '`', code: 'Backquote', windowsVirtualKeyCode: 192, text: '`'},
  '?': {key: '?', code: 'Slash', windowsVirtualKeyCode: 191, text: '?'},
  ArrowUp: {key: 'ArrowUp', code: 'ArrowUp', windowsVirtualKeyCode: 38},
  ArrowDown: {key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40},
  ArrowLeft: {key: 'ArrowLeft', code: 'ArrowLeft', windowsVirtualKeyCode: 37},
  ArrowRight: {key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39},
  F8: {key: 'F8', code: 'F8', windowsVirtualKeyCode: 119},
  F12: {key: 'F12', code: 'F12', windowsVirtualKeyCode: 123},
};
export function keyFor(ch) {
  if (KEYS[ch]) return KEYS[ch];
  const up = ch.toUpperCase();
  const code = /[a-z]/i.test(ch) ? 'Key' + up : /[0-9]/.test(ch) ? 'Digit' + ch : '';
  return {key: ch, code, windowsVirtualKeyCode: up.charCodeAt(0), text: ch};
}

export class Page {
  constructor(cdp, sid, origin) {
    this.cdp = cdp; this.sid = sid; this.origin = origin; this.errors = [];
    cdp.on((m) => {
      if (m.sessionId !== sid) return;
      const p = m.params || {};
      if (m.method === 'Runtime.consoleAPICalled' && (p.type === 'error' || p.type === 'assert')) {
        this.errors.push('console.' + p.type + ': ' + (p.args || []).map((a) => a.value ?? a.description ?? '').join(' '));
      } else if (m.method === 'Runtime.exceptionThrown') {
        const d = p.exceptionDetails || {};
        this.errors.push('exception: ' + ((d.exception && d.exception.description) || d.text) + ' at ' + (d.url || '') +
          ':' + d.lineNumber);
      } else if (m.method === 'Log.entryAdded' && p.entry && p.entry.level === 'error') {
        const url = p.entry.url || '';
        if (/^(edge|chrome|devtools):/.test(url)) return;          // the browser's own pages
        this.errors.push('log: ' + p.entry.text + (url ? ' (' + url + ')' : ''));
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
  // a key with Ctrl (2), Alt (1) or Shift (8) held, as a shortcut: no text goes with it
  async chord(ch, modifiers) {
    const {key, code, windowsVirtualKeyCode} = keyFor(ch);
    await this.send('Input.dispatchKeyEvent', {type: 'rawKeyDown', modifiers, key, code, windowsVirtualKeyCode});
    await this.send('Input.dispatchKeyEvent', {type: 'keyUp', modifiers, key, code, windowsVirtualKeyCode});
  }
  async type(text) { for (const ch of text) await this.key(ch); }
  // the mouse to an element's centre, or to a point
  async hover(sel) {
    const at = typeof sel === 'string' ? await this.eval(`(() => {
      const b = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect();
      return {x: b.left + b.width / 2, y: b.top + b.height / 2}; })()`) : sel;
    await this.send('Input.dispatchMouseEvent', {type: 'mouseMoved', x: at.x, y: at.y});
  }
  async blur() { await this.eval('document.activeElement && document.activeElement.blur(), true'); }
  async calls() { return (await this.eval("fetch('/__fake/calls').then((r) => r.json())")).calls; }
  async waitCall(pred, what, ms = 6000) {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      const hit = (await this.calls()).find(pred);
      if (hit) return hit;
      await sleep(150);
    }
    throw new Error('timed out waiting for the request ' + what);
  }
  async text(sel) { return this.eval(`(document.querySelector(${JSON.stringify(sel)}) || {}).textContent || ''`); }
  // 'visible', 'hidden' (not rendered, or under 1 px) or 'missing' for the element sel
  async visibility(sel) {
    return this.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)});
      if (!e) return 'missing';
      const r = e.getBoundingClientRect();
      const shown = e.checkVisibility({visibilityProperty: true, opacityProperty: false}) && r.width >= 1 && r.height >= 1;
      return shown ? 'visible' : 'hidden'; })()`);
  }
  async shot(file) {
    const r = await this.send('Page.captureScreenshot', {format: 'png'}, 30000);
    writeFileSync(file, Buffer.from(r.data, 'base64'));
  }
}

export async function launch() {
  const profileDir = mkdtempSync(join(tmpdir(), 'rvdbg-ui-check-'));
  const proc = spawn(EDGE, ['--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + profileDir,
    '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-sync',
    '--disable-background-networking', '--mute-audio', '--autoplay-policy=no-user-gesture-required',
    '--window-size=1600,900', 'about:blank'],
  {stdio: 'ignore'});
  const portFile = join(profileDir, 'DevToolsActivePort');
  const end = Date.now() + 20000;
  while (!existsSync(portFile) || readFileSync(portFile, 'utf8').split('\n').length < 2) {
    if (Date.now() > end) throw new Error('Edge did not open its DevTools port');
    await sleep(100);
  }
  const [port, path] = readFileSync(portFile, 'utf8').split('\n').map((s) => s.trim());
  const cdp = new Cdp('ws://127.0.0.1:' + port + path);
  await cdp.open();
  return {cdp, proc, profileDir};
}
