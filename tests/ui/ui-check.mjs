// The window's UI in headless Edge, driven over raw CDP (Node's built-in WebSocket; no npm packages).
//
// For every scenario of tests/ui/fake_backend.py it loads the page at 1600 and 1100 px wide, waits for
// document.body.dataset.ready == "1", checks the regions, saves <out>/<scenario>-<width>.png, and at 1600 px
// runs the scenario's behaviour checks (which save a few more pictures, such as the setup windows). It exits 1
// on a missing or misplaced region, a failed check, or any console error.
//
//   python -P -E tests\ui\fake_backend.py --port 5290        (in the background)
//   node tests\ui\ui-check.mjs http://127.0.0.1:5290 tests\ui\out [scenario ...]
//
// Edge runs as the window's WebView2 does: sound plays without a click (--autoplay-policy), muted here.
import {spawn} from 'node:child_process';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';

const EDGE = process.env.RVDBG_EDGE || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const SIZES = [[1600, 900], [1100, 800]];
const REGIONS = ['#picture', '#players', '#talk', '#feed', '#agent-pane', '#setup', '#engine-banner'];
const MAIN = ['#picture', '#players', '#talk', '#feed', '#agent-pane', '#tabClaude', '#tabOutput', '#paneMax'];
// the setup screen: the panel stands on the right with Claude Code alone (no tabs to switch, no sash, no maximize)
const SETUP_HIDDEN = ['#engine-banner', '#picture', '#talk', '#feed', '#tabOutput', '#paneSash', '#paneMax'];
const SPEC = {
  'first-run': {visible: ['#setup', '#agent-pane'], hidden: SETUP_HIDDEN, layout: 'setup'},
  'setup-problems': {visible: ['#setup', '#agent-pane'], hidden: SETUP_HIDDEN, layout: 'setup'},
  'ready': {visible: MAIN, hidden: ['#setup', '#engine-banner', '#agentUsage'], layout: 'main'},
  // the agent session's model and tokens in the panel's head (hidden in 'ready': no session yet)
  'playing': {visible: [...MAIN, '#agentUsage'], hidden: ['#setup', '#engine-banner'], layout: 'main'},
  'online': {visible: MAIN, hidden: ['#setup', '#engine-banner'], layout: 'main'},
  // the region check waits for the permission prompt's marker on the collapsed panel first
  'agent-waiting': {visible: MAIN, hidden: ['#setup', '#engine-banner'], layout: 'main',
    settle: "!!document.querySelector('#agent-pane').dataset.flag && " +
      "document.querySelector('#agentLamp').dataset.kind === 'wait'"},
  'engine-failed': {visible: [...MAIN, '#engine-banner'], hidden: ['#setup'], layout: 'main'},
  'theater': {visible: ['#picture', '#players', '#talk', '#feed', '#agentChip', '#agent-pane'],
    hidden: ['#setup', '#engine-banner', '#paneSash', '#paneMax'], layout: 'theater'},
  // no game yet: the actions overlay has nothing to show
  'first-agent': {visible: ['#picture', '#talk', '#agentChip', '#agent-pane'], hidden: ['#setup',
    '#engine-banner', '#agentBanner', '#feed']},
  // the game screen for the first time: the Guide lies over it
  'first-guide': {visible: [...MAIN, '#guide'], hidden: ['#setup', '#engine-banner'], layout: 'main',
    settle: "!document.querySelector('#guide').hidden"},
  // the person plays in the game's own window: the You card holds the picture's place, no play controls
  'you-playing': {visible: [...MAIN, '#youCard'], hidden: ['#setup', '#engine-banner', '#transport', '#placeholder'],
    layout: 'main'},
  // an automation match ended and the game quit: the after-battle report holds the picture's place
  'after-battle': {visible: [...MAIN, '#after', '#afPlot'], hidden: ['#setup', '#engine-banner', '#transport'],
    layout: 'main', settle: "!document.querySelector('#after').hidden"},
};
// the Guide's frames: one per region shown, each frame and its tag inside the window, no two tags overlapping
const GUIDE_REGIONS = ['toolbar', 'viewer', 'players', 'panel', 'talk', 'actions'];
const guideLayout = `(() => {
  const inside = (b) => b.left >= -1 && b.top >= -1 && b.right <= innerWidth + 1 && b.bottom <= innerHeight + 1;
  const out = {regions: [], bad: []}, tags = [];
  for (const f of document.querySelectorAll('#guide .guide-frame')) {
    const k = f.dataset.region, b = f.getBoundingClientRect(), t = f.querySelector('.guide-tag').getBoundingClientRect();
    out.regions.push(k);
    if (!inside(b)) out.bad.push(k + ' frame outside the window');
    if (!inside(t)) out.bad.push(k + ' tag outside the window');
    for (const [o, u] of tags) {
      if (t.left < u.right - 1 && u.left < t.right - 1 && t.top < u.bottom - 1 && u.top < t.bottom - 1) {
        out.bad.push(k + ' tag overlaps the ' + o + ' tag');
      }
    }
    tags.push([k, t]);
  }
  const key = document.querySelector('#guide .guide-key').getBoundingClientRect();
  if (!inside(key)) out.bad.push('the key outside the window');
  for (const [o, u] of tags) {
    if (key.left < u.right - 1 && u.left < key.right - 1 && key.top < u.bottom - 1 && u.top < key.bottom - 1) {
      out.bad.push('the key overlaps the ' + o + ' tag');
    }
  }
  return out; })()`;
async function checkGuide(p) {
  const g = await p.eval(guideLayout);
  for (const k of GUIDE_REGIONS) expect(g.regions.includes(k), 'no frame for ' + k);
  expect(!g.bad.length, g.bad.join('; '));
}
// where the regions sit: the panel under the game viewer and left of the agent's side, or right of the setup
const LAYOUT = {
  main: `(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
    const pane = r('#agent-pane'), players = r('#players'), talk = r('#talk'), desk = r('#desk'), pic = r('#picture');
    const stage = r('#stage');
    const bad = [];
    // a wide window moves the players under Agent actions; otherwise they sit between the picture and the panel
    const inSide = !!document.querySelector('#side > #players');
    if (inSide && players.left < talk.left - 1) bad.push('the players moved to the side but are not in it');
    if (!inSide && pane.top < players.bottom - 1) bad.push('the panel is not under the players');
    // the desk fills the window: the 16:9 picture meets its box on every side (no bars)
    if (pic.width - stage.width > 4 || pic.height - stage.height > 4) {
      bad.push('the picture has bars: ' + Math.round(stage.width) + ' x ' + Math.round(stage.height) + ' in a ' +
        Math.round(pic.width) + ' x ' + Math.round(pic.height) + ' box');
    }
    if (pane.right > talk.left + 1) bad.push('the panel is not left of Talk to Agent');
    if (Math.abs(talk.top - desk.top) > 2) bad.push('Talk to Agent is not at the top of the side');
    if (pic.height < 200) bad.push('the picture is only ' + Math.round(pic.height) + ' px tall');
    if (pane.bottom > desk.bottom + 1) bad.push('the panel runs past the bottom of the window');
    return bad.join('; '); })()`,
  // theater: Talk to Agent a bar above the picture with its input on the right; the agent's actions on the
  // picture's top right corner; the picture under the bar, inside the window
  theater: `(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
    const talk = r('#talk'), row = r('.talk-row'), pic = r('#picture'), desk = r('#desk'), feed = r('#feed');
    const stage = r('#stage');
    const bad = [];
    if (talk.bottom > pic.top + 1) bad.push('Talk to Agent is not above the picture');
    if (talk.height > 60) bad.push('Talk to Agent is ' + Math.round(talk.height) + ' px tall, not a slim bar');
    if (desk.right - row.right > 40 || row.left < desk.left + desk.width * 0.4) bad.push('the input is not on the right');
    if (pic.bottom > desk.bottom + 1) bad.push('the picture runs past the bottom of the window');
    if (document.querySelector('#feed').parentElement.id !== 'stage') bad.push('the actions are not on the picture');
    else if (feed.top - stage.top > 20 || stage.right - feed.right > 20 || feed.width > stage.width * 0.4) {
      bad.push('the actions are not a compact overlay in the top right corner');
    }
    return bad.join('; '); })()`,
  setup: `(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
    const pane = r('#agent-pane'), setup = r('#setup'), desk = r('#desk');
    const bad = [];
    if (pane.left < setup.right - 1) bad.push('the panel is not right of the setup');
    if (pane.height < desk.height - 2) bad.push('the panel is not full height beside the setup');
    return bad.join('; '); })()`,
};

// ---- CDP --------------------------------------------------------------------------------------------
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
  '`': {key: '`', code: 'Backquote', windowsVirtualKeyCode: 192, text: '`'},
  '?': {key: '?', code: 'Slash', windowsVirtualKeyCode: 191, text: '?'},
  ArrowUp: {key: 'ArrowUp', code: 'ArrowUp', windowsVirtualKeyCode: 38},
  ArrowDown: {key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40},
  ArrowLeft: {key: 'ArrowLeft', code: 'ArrowLeft', windowsVirtualKeyCode: 37},
  ArrowRight: {key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39},
  F8: {key: 'F8', code: 'F8', windowsVirtualKeyCode: 119},
  F12: {key: 'F12', code: 'F12', windowsVirtualKeyCode: 123},
};
function keyFor(ch) {
  if (KEYS[ch]) return KEYS[ch];
  const up = ch.toUpperCase();
  const code = /[a-z]/i.test(ch) ? 'Key' + up : /[0-9]/.test(ch) ? 'Digit' + ch : '';
  return {key: ch, code, windowsVirtualKeyCode: up.charCodeAt(0), text: ch};
}

class Page {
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
  async vis(sel) {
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

const termText = "(document.querySelector('#term .xterm-rows') || {}).textContent || ''";
const said = (id) => `(document.querySelector('#acts [data-msg="${id}"] .said-state') || {}).textContent || ''`;
// the terminal's rendered screen fits inside its pane (true while the pane is hidden or collapsed)
const termFits = `(() => { const t = document.querySelector('#term'), s = t && t.querySelector('.xterm-screen');
  if (!t || !s) return true;
  const a = t.getBoundingClientRect(), b = s.getBoundingClientRect();
  if (a.width < 60 || a.height < 40) return true;
  return b.width > 0 && b.width <= a.width + 0.5 && b.height <= a.height + 0.5; })()`;
const termSize = `(() => { const t = document.querySelector('#term'), s = t && t.querySelector('.xterm-screen');
  if (!t || !s) return 'no terminal';
  const a = t.getBoundingClientRect(), b = s.getBoundingClientRect();
  return 'a ' + Math.round(b.width) + ' px screen in a ' + Math.round(a.width) + ' px pane'; })()`;
// the fake world's RoN: Revived switch state, changed for a check (POST /__fake/revived)
const fakeRevived = (o) => "fetch('/__fake/revived', {method: 'POST', headers: {'Content-Type': 'application/json'}, " +
  'body: ' + JSON.stringify(JSON.stringify(o)) + '}).then((r) => r.json())';
const visible = (sel) => `(() => { const e = document.querySelector('${sel}');
  return !!e && e.checkVisibility() && e.getBoundingClientRect().width > 0; })()`;
function expect(cond, what) { if (!cond) throw new Error(what); }

// ---- behaviour checks, run once per scenario at 1600 px (they change the fake world) ------------------
const CHECKS = {
  'first-run': [
    ['the game check runs by itself and shows the folder', async (p) => {
      await p.waitCall((c) => c.path === '/host/setup/game', 'POST /host/setup/game');
      await p.waitFor("document.querySelector('#stepGame').dataset.state === 'done'", 'step 1 done');
      expect((await p.text('#stepGame')).includes('Rise of Nations'), 'step 1 names the game folder');
    }],
    ['the agent pane waits for the setup and offers no Start', async (p) => {
      expect(await p.vis('#paneSetup') === 'visible', 'the setup note is shown in the pane');
      expect(await p.vis('#agentStart') !== 'visible', 'Start agent is not offered during the setup');
    }],
    ['Finish waits for the workspace', async (p) => {
      expect(await p.eval("document.querySelector('#setupFinish').disabled"), 'Open is disabled before the workspace');
    }],
    ['Build the caches shows progress to done', async (p) => {
      await p.click('#setupWarm');
      await p.waitCall((c) => c.path === '/host/setup/warm', 'POST /host/setup/warm');
      await p.waitFor("document.querySelector('#stepWarm').dataset.state === 'done'", 'step 2 done');
    }],
    ['Write the workspace', async (p) => {
      await p.click('#setupWorkspace');
      await p.waitCall((c) => c.path === '/host/setup/workspace', 'POST /host/setup/workspace');
      await p.waitFor("document.querySelector('#stepWorkspace').dataset.state === 'done'", 'step 4 done');
    }],
    ['Open finishes the setup and starts the engine', async (p, out) => {
      await p.waitFor("!document.querySelector('#setupFinish').disabled", 'Open enabled');
      await p.click('#setupFinish');
      await p.waitCall((c) => c.path === '/host/setup/finish', 'POST /host/setup/finish');
      await p.waitFor("document.body.dataset.screen === 'main'", 'the main screen');
      await p.waitFor("document.querySelector('#phTitle').textContent.includes('No game running')",
        'the engine running with no game', 8000);
      expect(!!(await p.eval("document.querySelector('#agent-pane').dataset.collapsed")),
        'the panel starts collapsed on the game screen');
      expect((await p.text('#agentState')) === 'Not started', 'the collapsed panel says Not started');
      await p.click('#tabClaude');
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed", 'the tab opens the panel');
      expect(await p.vis('#agentStart') === 'visible', 'the pane offers Start after the setup');
      await p.shot(join(out, 'first-run-1600-finished.png'));
    }],
  ],
  'setup-problems': [
    ['the problems are listed and Open stays off', async (p) => {
      expect(await p.eval("document.querySelector('#stepGame').dataset.state") === 'problem', 'step 1 is a problem');
      expect(await p.eval("document.querySelectorAll('#stepGame .problem').length") === 3, 'three problems listed');
      expect(await p.eval("document.querySelector('#setupFinish').disabled"), 'Open is disabled');
    }],
    ['Browse fills the folder fields from the folder window', async (p, out) => {
      await p.click('#setupGameBrowse');
      await p.waitCall((c) => c.path === '/host/pick-folder' && c.body && /Rise of Nations/.test(c.body.title),
        'POST /host/pick-folder for the game');
      await p.waitFor("document.querySelector('#setupGameDir').value === 'D:\\\\Spiele\\\\Rise of Nations'",
        'the picked game folder in the field');
      const call = (await p.calls()).find((c) => c.path === '/host/pick-folder');
      expect(call.body.start === 'D:\\Games\\Rise of Nations', 'the window opens at the checked folder');
      await p.click('#setupWsBrowse');
      await p.waitFor("document.querySelector('#setupWsDir').value === 'D:\\\\Agent\\\\RoN-RV-Debugger'",
        'the picked workspace folder in the field');
      expect(await p.eval("document.querySelector('#setupGameDir').value") === 'D:\\Spiele\\Rise of Nations',
        'the game field keeps its folder');
      await p.shot(join(out, 'setup-problems-1600-browse.png'));
    }],
    ['Install Claude Code runs the installer in the pane', async (p) => {
      await p.click('#setupInstall');
      await p.waitCall((c) => c.path === '/host/setup/claude' && c.body && c.body.action === 'install', 'install');
      await p.waitFor(`(${termText}).includes('Claude Code installed')`, 'the installer output in the pane');
      await p.waitFor("document.querySelector('#stepClaude').dataset.state === 'done'", 'step 3 done');
    }],
  ],
  'ready': [
    ['RoN: Revived switch: no game, a flip saves at once; locked and hidden states', async (p, out) => {
      await p.waitFor(visible('#revived'), 'the RoN: Revived switch shown');
      expect(await p.eval("document.querySelector('#mods').contains(document.querySelector('#revived'))"),
        'the switch lives with the plugins pill, in the status row');
      expect(await p.vis('#revived .rv-name') === 'visible', 'no game, no pill: the switch names itself');
      const alone = await p.eval("document.querySelector('#revived .rv-name').innerText");
      expect(alone === 'RoN: Revived 2026.12.08', 'alone it reads like the pill, the installed version included (got "' +
        alone + '")');
      expect((await p.eval("document.querySelector('#revived').title")).startsWith('RoN: Revived 2026.12.08 is on'),
        'the tooltip names the version');
      await p.shot(join(out, 'ready-1600-revived-alone.png'));
      expect(await p.eval("document.querySelector('#rvSwitch').getAttribute('aria-checked')") === 'true', 'on at first');
      await p.click('#rvSwitch');
      const c = await p.waitCall((x) => x.path === '/api/revived', 'POST /api/revived');
      expect(c.body.on === false && c.body.action === 'write' && !('goodbye' in c.body),
        'off, write, no goodbye (got ' + JSON.stringify(c.body) + ')');
      expect(!(await p.eval("document.querySelector('#rvDlg').open")), 'no popup without a game');
      await p.waitFor("document.querySelector('#revived').dataset.on === '0'", 'the switch shows Off');
      expect((await p.text('#shotmsg')).includes('RoN: Revived is off'), 'the message says off');
      expect(!(await p.eval("document.querySelector('#revived').dataset.pending")), 'nothing pending without a game');
      await p.shot(join(out, 'ready-1600-revived-off.png'));
      await p.eval(fakeRevived({available: false, reason: 'The plugin loader (shfolder.dll) is not installed'}));
      await p.waitFor("document.querySelector('#rvSwitch').disabled", 'the switch locked');
      expect((await p.eval("document.querySelector('#revived').title")).includes('shfolder.dll'), 'the reason as its title');
      await p.eval(fakeRevived({installed: false}));
      await p.waitFor("document.querySelector('#revived').hidden", 'the switch hidden when RoN: Revived is not installed');
      await p.eval(fakeRevived({installed: true, available: true, reason: null, on: true}));     // as it was
    }],
    ['with no session, Ctrl+` gives Start the keyboard, and pressed again collapses the panel', async (p) => {
      await p.blur();
      await p.chord('`', 2);
      await p.waitFor("document.activeElement && document.activeElement.id === 'agentStart'", 'Start focused');
      await p.chord('`', 2);
      await p.waitFor("!!document.querySelector('#agent-pane').dataset.collapsed", 'the panel collapsed');
      await p.chord('`', 2);
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed", 'the panel open again');
    }],
    ['the pane offers Start', async (p) => {
      expect(await p.vis('#agentStart') === 'visible', 'Start agent is shown');
    }],
    ['Settings opens with the host settings', async (p, out) => {
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      expect(await p.eval("document.querySelector('#setStartAgent').checked"), 'start with every game is on');
      await p.shot(join(out, 'ready-1600-settings.png'));
      await p.click('#settingsCancel');
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings window closed');
    }],
    ['the switches: Play Wire | Hybrid | LMH on Hybrid, Matrix Vision on, and the pair named', async (p, out) => {
      expect(await p.vis('#sightmode') === 'visible', 'the Matrix Vision switch is in the toolbar');
      expect((await p.text('#sightmode')).includes('Matrix Vision'), 'the switch names Matrix Vision');
      expect(await p.eval("document.querySelector('#smSwitch').getAttribute('aria-checked')") === 'true',
        'Matrix Vision is on (knob right) in a single-player window');
      // Play: three positions in the user's order, Hybrid pressed
      const order = await p.eval("[...document.querySelectorAll('#playmode .seg-btn')].map((b) => b.dataset.mode).join()");
      expect(order === 'wire,hybrid,lmh', 'Play reads Wire | Hybrid | LMH (got ' + order + ')');
      expect(await p.eval("document.querySelector('#playmode .seg-btn[data-mode=\"hybrid\"]')" +
        ".getAttribute('aria-pressed')") === 'true', 'Hybrid is pressed in a single-player window');
      // every part of both switches names the pair, after its own text
      const now = 'The agent now gives orders, uses the mouse when it must; sees everything.';
      const tips = await p.eval("[...document.querySelectorAll('#playmode, #playmode button, #sightmode, #sightmode button')]" +
        ".map((b) => b.title)");
      expect(tips.length === 7 && tips.every((t) => t.includes(now)),
        'every part of the switches names the pair (got ' + JSON.stringify(tips) + ')');
      expect(tips[1].startsWith('Play-by-Wire: ') && tips[3].startsWith('Play-by-LMH ') &&
        tips[5].startsWith('Matrix Vision on: '), 'each part keeps its own text first');
      // Play is how the agent acts; what it knows is the Matrix Vision switch's
      const wireTip = await p.eval("document.querySelector('.seg-btn[data-mode=\"wire\"]').title");
      expect(wireTip.includes('only through the engine') && !/read|every command/.test(wireTip.split('The agent now')[0]),
        'the Wire button is about acting, not reading (got "' + wireTip + '")');
      const lmhTip = await p.eval("document.querySelector('.seg-btn[data-mode=\"lmh\"]').title");
      expect(!/picture|look,|only by the picture/.test(lmhTip.split('The agent now')[0]),
        'the LMH button leaves knowing to Matrix Vision (got "' + lmhTip + '")');
      await p.click('#playmode .seg-btn[data-mode="wire"]');
      await p.waitCall((c) => c.path === '/api/playmode' && c.body && c.body.mode === 'wire', 'POST /api/playmode wire');
      await p.waitFor("document.querySelector('#playmode').dataset.mode === 'wire'", 'Wire shown');
      expect((await p.text('#shotmsg')).includes('The agent now gives orders only; sees everything.'),
        'the message names the pair after a Play change');
      await p.click('#smSwitch');
      await p.waitCall((c) => c.path === '/api/knowledge' && c.body && c.body.sight === 'insight',
        'POST /api/knowledge insight');
      await p.waitFor("document.querySelector('#sightmode').dataset.sight === 'insight'", 'Matrix Vision off shown');
      await p.waitFor("document.querySelector('#smName').title" +
        ".includes('The agent now gives orders only; knows only what you can see.')", 'the tooltip follows');
      expect(await p.eval("document.querySelector('#smSwitch').getAttribute('aria-checked')") === 'false',
        'the switch is unchecked (knob left) when off');
      expect((await p.text('#shotmsg')).includes('The agent now gives orders only; knows only what you can see.'),
        'the message names the pair');
      expect(!(await p.text('#shotmsg')).includes('online game'), 'no online warning in a single-player game');
      await p.shot(join(out, 'ready-1600-wire-off.png'));
      await p.click('#smName');
      await p.waitCall((c) => c.path === '/api/knowledge' && c.body && c.body.sight === 'engine',
        'POST /api/knowledge engine at once (not online), from the name');
      await p.waitFor("document.querySelector('#sightmode').dataset.sight === 'engine'", 'on again');
      await p.click('#playmode .seg-btn[data-mode="hybrid"]');
      await p.waitFor("document.querySelector('#playmode').dataset.mode === 'hybrid'", 'Hybrid again');
    }],
    ['who plays remembered: Agent | You heads the menu of four, and Settings shows it', async (p, out) => {
      await p.click('#newBtn');
      await p.waitFor("!document.querySelector('#newMenu').hidden", 'the menu open');
      const starts = await p.eval("[...document.querySelectorAll('#newMenu [role=menuitem]')].map((b) => b.dataset.new).join()");
      expect(starts === 'battle,ctw,quick,menu', 'four starts, Main Menu last (got ' + starts + ')');
      expect((await p.text('#newMenu [data-new="menu"] .ng-title')) === 'Start the Game (Main Menu)', 'the Main Menu item');
      expect(await p.eval("document.querySelector('#newMenu [data-who=\"agent\"]').getAttribute('aria-checked')") === 'true',
        'Agent is the default');
      expect(await p.eval("document.activeElement && document.activeElement.dataset.new === 'battle'"),
        'the first start has the focus, not Who plays');
      await p.click('#newMenu [data-who="you"]');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.whoPlays === 'you',
        'PUT /host/prefs whoPlays you');
      expect(await p.vis('#newMenu') === 'visible', 'the menu stays open after Who plays');
      expect(await p.vis('#newMenu [data-new="ctw"] .ng-sub[data-for="you"]') === 'visible' &&
        await p.vis('#newMenu [data-new="ctw"] .ng-sub[data-for="agent"]') === 'hidden', 'each start says what You means');
      await sleep(250);
      await p.shot(join(out, 'ready-1600-newmenu-you.png'));
      // the arrows: Left and Right switch Who plays where it has the focus
      await p.key('ArrowLeft');
      await p.waitFor("document.querySelector('#newMenu').dataset.who === 'agent'", 'ArrowLeft picks Agent');
      await p.key('ArrowRight');
      await p.waitFor("document.querySelector('#newMenu').dataset.who === 'you'", 'ArrowRight picks You');
      await p.key('Escape');
      await p.waitFor("document.querySelector('#newMenu').hidden", 'the menu closed');
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      expect(await p.eval("document.querySelector('input[name=\"setWho\"][value=\"you\"]').checked"),
        'Settings shows Who plays: You');
      expect(await p.eval("document.querySelector('#setRecording').checked && document.querySelector('#setMarkSound').checked"),
        'Recording default and the mark sound are on');
      expect(await p.eval("document.querySelector('#setMarkKey').value") === 'Ctrl+Shift+F9', 'the default mark key');
      // Start with Steam: on by default; turned off here, it is kept and every start sends it (the battle below)
      expect(await p.eval("document.querySelector('#setSteam').checked"), 'Start with Steam on by default');
      expect((await p.text('#setSteam + span')).includes('Off: no mods load'), 'the Steam note');
      await p.click('#setSteam');
      // Show errors in the game: on by default; turned off here, every start sends it (the battle below)
      expect(await p.eval("document.querySelector('#setGameLines').checked"), 'Show errors in the game on by default');
      expect((await p.text('#setGameLines + span')).includes('message log'), 'the Show errors note');
      await p.click('#setGameLines');
      await p.click('#settingsSave');
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings window closed');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.startWithSteam === false,
        'PUT /host/prefs startWithSteam false');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.gameLines === false,
        'PUT /host/prefs gameLines false');
    }],
    ['battle with You hides agent options and shows recording; no agent comes with it', async (p, out) => {
      const before = (await p.calls()).length;
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="battle"]');
      await p.waitFor("document.querySelector('#battleDlg').open && document.querySelectorAll('#plRows tr').length >= 2",
        'the New battle window');
      expect(await p.eval("document.querySelector('input[name=\"battleWho\"][value=\"you\"]').checked"),
        'the window shows Who plays: You');
      expect(await p.vis('#agentGroup') === 'hidden', 'no Agent group with You');
      expect(await p.vis('#battleRecGroup') === 'visible', 'the Recording switch with You');
      expect(await p.eval("document.querySelector('input[name=\"battleRec\"][value=\"on\"]').checked"), 'Recording On by default');
      expect(await p.eval("!document.querySelector('#plRows tr:first-child .pl-input')"), 'no name box: the profile names you');
      expect((await p.text('#plRows tr:first-child .pl-tag')) === 'You', 'player 1 is tagged You');
      expect((await p.text('#battleSub')).includes('You play player 1'), 'the window says you play');
      await p.shot(join(out, 'ready-1600-battle-you.png'));
      // Agent in the window brings the Agent group back, and You again hides it
      await p.click('input[name="battleWho"][value="agent"]');
      await p.waitFor("document.querySelector('#agentGroup').checkVisibility() && " +
        "document.querySelector('#battleRecGroup').checkVisibility() && " +
        "!document.querySelector('#battleRecNote').checkVisibility()",
        'Agent shows the Agent group, and Recording without the You note');
      expect((await p.text('#battleRecLegend')) === 'Debug session', 'the group is the session for the agent');
      expect((await p.text('#plRows tr:first-child .pl-tag')) === 'Agent', 'player 1 is the agent again');
      await p.click('input[name="battleWho"][value="you"]');
      await p.waitFor("document.querySelector('#battleRecGroup').checkVisibility()", 'You shows Recording again');
      await p.click('input[name="battleRec"][value="off"]');
      await p.click('#battleStart');
      const sent = await p.waitCall((c) => c.path === '/api/battle', 'POST /api/battle');
      expect(sent.body.player === 'you' && sent.body.recording === false, 'player you, recording off sent (got ' +
        JSON.stringify({player: sent.body.player, recording: sent.body.recording}) + ')');
      expect(sent.body.steam === false, 'Start with Steam off in Settings is sent (got ' + sent.body.steam + ')');
      expect(sent.body.game_lines === false, 'Show errors in the game off is sent (got ' + sent.body.game_lines + ')');
      expect(!sent.body.setup.agent, 'no Agent choices sent for You');
      expect(sent.body.setup.players[0].name === undefined, 'no player 1 name sent for You');
      const calls = (await p.calls()).slice(before);
      const fg = calls.findIndex((c) => c.path === '/host/foreground'), bt = calls.findIndex((c) => c.path === '/api/battle');
      expect(fg >= 0 && fg < bt, 'foreground rights asked before the start');
      await p.waitFor(visible('#youCard'), 'the You card once the game runs', 8000);
      await p.waitCall((c) => c.path === '/host/markkey' && c.body && c.body.on === true, 'POST /host/markkey on');
      await sleep(600);
      expect(!(await p.calls()).slice(before).some((c) => c.path === '/host/agent/start'), 'no agent started for You');
      expect((await p.text('#youRecText')) === 'Not recording', 'the card says Recording is off');
      expect(await p.vis('#transport') === 'hidden', 'no play controls on the card');
      expect(await p.eval("[...document.querySelectorAll('#playmode .seg-btn')].every((x) => x.disabled) && " +
        "document.querySelector('#smSwitch').disabled"), 'Play and Matrix Vision rest while you play');
      // back to Agent for the checks after this one
      await p.click('#newBtn');
      await p.click('#newMenu [data-who="agent"]');
      await p.key('Escape');
      await p.waitFor("document.querySelector('#newMenu').dataset.who === 'agent'", 'Who plays back on Agent');
    }],
    ['New battle starts the game and the agent with it', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="battle"]');
      await p.waitFor("document.querySelector('#battleDlg').open && document.querySelectorAll('#plRows tr').length >= 2",
        'the New battle window with its players');
      // the Agent group: Play and Matrix Vision, Hybrid and on preselected
      expect(await p.vis('#agentGroup') === 'visible', 'the Agent group in the New battle window');
      expect(await p.eval("document.querySelector('input[name=\"agentPlay\"][value=\"hybrid\"]').checked && " +
        "document.querySelector('input[name=\"agentSight\"][value=\"engine\"]').checked"),
        'Hybrid and Matrix Vision on preselected');
      expect(await p.eval("[...document.querySelectorAll('input[name=\"agentPlay\"]')].map((x) => x.value).join()") ===
        'wire,hybrid,lmh', 'the three Play positions');
      await p.click('input[name="agentPlay"][value="lmh"]');
      await p.click('input[name="agentSight"][value="insight"]');
      expect((await p.text('#agentCombo')).includes('Plays by mouse and keys; knows only the screen'),
        'the group names the pair');
      // Survival of the Fittest: everyone alone, no Team column
      expect(await p.eval("document.querySelector('#plTeamHead').hidden && !document.querySelector('#plRows .pl-team')"),
        'no Team column for a style without teams');
      // Teams of 2 with four players: a Team select per row, Random by default
      await p.eval("(() => { const s = document.querySelector('#rule-gamestyles'); s.value = 'Teams of 2';" +
        " s.dispatchEvent(new Event('change')); })()");
      await p.click('#plAdd');
      await p.click('#plAdd');
      await p.waitFor("document.querySelectorAll('#plRows .pl-teamsel').length === 4 && " +
        "!document.querySelector('#plTeamHead').hidden", 'a Team select in each of the four rows');
      expect(await p.eval("[...document.querySelectorAll('#plRows .pl-teamsel')].every((s) => s.value === 'Random')"),
        'every team starts at Random');
      await p.eval("[...document.querySelectorAll('#plRows .pl-teamsel')].forEach((s, i) => { s.value = String(i % 2 + 1);" +
        " s.dispatchEvent(new Event('change')); })");
      expect(await p.eval("document.querySelector('#plNote').textContent.startsWith('Pick a team')"), 'the note on teams');
      await p.shot(join(out, 'ready-1600-battle.png'));
      // a narrow window folds each player row in two, the team beside the name
      await p.send('Emulation.setDeviceMetricsOverride', {width: 700, height: 900, deviceScaleFactor: 1, mobile: false});
      await sleep(300);
      await p.shot(join(out, 'ready-700-battle.png'));
      await p.send('Emulation.setDeviceMetricsOverride', {width: 1600, height: 900, deviceScaleFactor: 1, mobile: false});
      await sleep(300);
      // Barbarians: the game's own teams, read-only
      await p.eval("(() => { const s = document.querySelector('#rule-gamestyles'); s.value = 'Barbarians at the Gates!';" +
        " s.dispatchEvent(new Event('change')); })()");
      expect(await p.eval("[...document.querySelectorAll('#plRows .pl-teamfix')].map((s) => s.textContent).join() === " +
        "'1,2,2,2'"), 'Barbarians shows the agent on team 1, the computers on team 2');
      await p.eval("(() => { const s = document.querySelector('#rule-gamestyles'); s.value = 'Teams of 2';" +
        " s.dispatchEvent(new Event('change')); })()");
      await p.click('#battleStart');
      const sent = await p.waitCall((c) => c.path === '/api/battle' && c.body && c.body.player === 'agent',
        'POST /api/battle as the agent');
      expect(sent.body && sent.body.setup && sent.body.setup.players.map((x) => x.team).join() === '1,2,1,2',
        'the picked teams are sent');
      const ag = sent.body.setup.agent || {};
      expect(ag.play === 'lmh' && ag.sight === 'insight', 'the Agent choices are sent (got ' + JSON.stringify(ag) + ')');
      expect(sent.body.recording === true, 'Recording sent for the agent too (got ' + sent.body.recording + ')');
      await p.waitFor("document.querySelector('#playmode').dataset.mode === 'lmh' && " +
        "document.querySelector('#sightmode').dataset.sight === 'insight'",
        'the toolbar follows the battle\'s Agent choices', 8000);
      await p.waitCall((c) => c.path === '/host/agent/start' && c.body && c.body.resume === false,
        'POST /host/agent/start {"resume":false}');
      await p.waitFor(`(${termText}).includes('Welcome to Claude Code')`, 'the Claude Code banner in the pane');
      await p.waitFor("document.querySelector('#placeholder').hidden", 'the first frame of the picture', 8000);
    }],
    ['New CtW campaign lists the nations', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="ctw"]');
      await p.waitFor("document.querySelector('#ctwDlg').open && document.querySelectorAll('#ctwNation option').length > 3",
        'the CtW window with nations');
      await p.shot(join(out, 'ready-1600-ctw.png'));
      await p.click('#ctwCancel');
    }],
    ['Random Quick Match starts at once', async (p, out) => {
      await p.click('#newBtn');
      await p.waitFor("!document.querySelector('#newMenu').hidden", 'the menu open');
      expect((await p.text('#newMenu [data-new="quick"]')).includes('Random Quick Match'), 'the menu offers it');
      await sleep(250);
      await p.shot(join(out, 'ready-1600-newmenu.png'));
      const before = (await p.calls()).length;
      await p.click('#newMenu [data-new="quick"]');
      await p.waitCall((c) => c.path === '/api/quick' && c.method === 'POST', 'POST /api/quick');
      expect(!(await p.eval("document.querySelector('dialog[open]')")), 'no window opens');
      await p.waitFor("!document.querySelector('#waitover').hidden", 'Please wait over the picture');
      expect((await p.text('#waitWhat')) === 'Starting the match…', 'it says the match is starting');
      expect((await p.calls()).slice(before).filter((c) => c.path === '/api/quick').length === 1, 'one request');
      await p.waitFor("document.querySelector('#waitover').hidden", 'the overlay gone once the match runs', 8000);
      await p.waitFor("document.querySelector('#playmode').dataset.mode === 'hybrid' && " +
        "document.querySelector('#sightmode').dataset.sight === 'engine'",
        'a quick match plays Hybrid, Matrix Vision on', 4000);
    }],
    ['ctw with You has no nation: the game opens at the campaign screen', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="ctw"]');
      await p.waitFor("document.querySelector('#ctwDlg').open && document.querySelectorAll('#ctwNation option').length > 3",
        'the CtW window');
      expect(await p.vis('#ctwNationRow') === 'visible' && await p.vis('#ctwYou') === 'hidden', 'Agent: the nation');
      await p.click('input[name="ctwWho"][value="you"]');
      await p.waitFor("!document.querySelector('#ctwNationRow').checkVisibility() && " +
        "document.querySelector('#ctwYou').checkVisibility()", 'You: no nation, the campaign screen note');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.whoPlays === 'you',
        'Who plays in the window is the same choice');
      expect((await p.text('#ctwYou')).includes('campaign screen'), 'the note names the campaign screen');
      expect((await p.text('#ctwStart')) === 'Open the campaign screen', 'the start button says what happens');
      await p.shot(join(out, 'ready-1600-ctw-you.png'));
      await p.click('#ctwStart');
      const sent = await p.waitCall((c) => c.path === '/api/ctw', 'POST /api/ctw');
      expect(sent.body.player === 'you' && sent.body.recording === true, 'player you, recording on (got ' +
        JSON.stringify(sent.body) + ')');
      await p.waitFor(visible('#youCard'), 'the You card', 8000);
      await p.waitFor("document.querySelector('#youTitle').textContent.includes('menus')", 'the card says the menus');
    }],
    ['menu item starts main menu; play switch locked at menus for the agent', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-who="agent"]');
      await p.click('#newMenu [data-new="menu"]');
      const sent = await p.waitCall((c) => c.path === '/api/menu', 'POST /api/menu');
      // every start is recorded as Settings has it, the agent's too (docs/debug-sessions.md)
      expect(sent.body.player === 'agent' && sent.body.recording === true,
        'player agent, Recording sent (got ' + JSON.stringify(sent.body) + ')');
      expect(!(await p.eval("document.querySelector('dialog[open]')")), 'no window opens');
      await p.waitFor("!!document.querySelector('#playmode').dataset.locked", 'Play locked at the menus', 8000);
      expect(await p.eval("[...document.querySelectorAll('#playmode .seg-btn')].every((x) => x.disabled)"),
        'the Play switch is disabled');
      expect((await p.eval("document.querySelector('#playmode').title")).includes('until a battle starts'),
        'the switch says why');
      expect(await p.eval("document.querySelector('#playmode').dataset.mode") === 'lmh', 'Play-by-LMH');
      expect(!(await p.eval("document.querySelector('#smSwitch').disabled")), 'Matrix Vision stays the person\'s');
      expect((await p.text('#state')).includes('until a battle starts'), 'the status line says why');
      await p.shot(join(out, 'ready-1600-menu-locked.png'));
      // the person's Main Menu start: the game at its menus, theirs
      await p.click('#newBtn');
      await p.click('#newMenu [data-who="you"]');
      await p.click('#newMenu [data-new="menu"]');
      const mine = await p.waitCall((c) => c.path === '/api/menu' && c.body && c.body.player === 'you',
        'POST /api/menu as you');
      expect(mine.body.recording === true, 'the Recording default goes with it');
      await p.waitFor(visible('#youCard'), 'the You card', 8000);
      expect(!(await p.eval("document.querySelector('#playmode').dataset.locked")), 'no Play lock while you play');
      await p.click('#newBtn');
      await p.click('#newMenu [data-who="agent"]');
      await p.key('Escape');
    }],
    ['Open reports asks the host to open the folder', async (p) => {
      await p.click('#reports');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'reports', 'POST /host/open reports');
    }],
    ['T toggles theater mode and keeps it in the prefs', async (p) => {
      await p.blur();
      await p.key('t');
      await p.waitFor("document.querySelector('#desk').dataset.theater === '1'", 'theater mode on');
      await p.waitCall((c) => c.path === '/host/prefs' && c.body && c.body.theater === true, 'PUT /host/prefs theater');
      await p.key('t');
      await p.waitFor("!document.querySelector('#desk').dataset.theater", 'theater mode off');
    }],
    ['typing in the terminal reaches the session', async (p) => {
      await p.eval("document.querySelector('#term textarea').focus(), true");
      await p.type('hello');
      await p.key('Enter');
      await p.waitFor(`(${termText}).includes('You said: hello')`, 'the echo of the typed line');
    }],
    ['Ctrl+` collapses and reopens the panel, and Claude Code never gets the keys', async (p) => {
      const sent = async () => (await p.calls()).filter((c) => c.method === 'WS' && c.body && c.body.type === 'input')
        .length;
      await p.eval("document.querySelector('#term textarea').focus(), true");
      const before = await sent();
      await p.chord('`', 2);
      await p.waitFor("!!document.querySelector('#agent-pane').dataset.collapsed", 'the panel collapsed');
      expect(await p.vis('#agentState') === 'visible', 'the collapsed panel still shows the state');
      await p.chord('`', 2);
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed && " +
        "document.querySelector('#term').contains(document.activeElement)", 'the panel open, Claude Code focused');
      await sleep(300);
      expect(await sent() === before, 'Ctrl+` reached Claude Code');
    }],
    ['the Game output tab shows the game\'s messages, and the tab is kept', async (p) => {
      await p.click('#tabOutput');
      await p.waitFor("document.querySelector('#agent-pane').dataset.tab === 'output'", 'the Game output tab');
      expect(await p.vis('#output') === 'visible', 'the game output is shown');
      expect(await p.vis('#term') !== 'visible', 'the terminal is hidden behind its tab');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.panelTab === 'output',
        'PUT /host/prefs panelTab output');
      await p.click('#tabClaude');
      await p.waitFor("document.querySelector('#agent-pane').dataset.tab === 'claude'", 'the Claude Code tab');
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its panel (' + await p.eval(termSize) + ')');
      }
    }],
    ['maximize gives the panel the game column, and restores it', async (p, out) => {
      await p.click('#paneMax');
      await p.waitFor("document.querySelector('#desk').dataset.panelMax === '1'", 'the panel maximized');
      expect(await p.vis('#picture') !== 'visible', 'the picture is hidden while the panel is maximized');
      expect(await p.eval("Math.abs(document.querySelector('#agent-pane').getBoundingClientRect().top - " +
        "document.querySelector('#desk').getBoundingClientRect().top) < 2"), 'the panel reaches the top');
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its panel (' + await p.eval(termSize) + ')');
      }
      await p.shot(join(out, 'ready-1600-maximized.png'));
      await p.click('#paneMax');
      await p.waitFor("!document.querySelector('#desk').dataset.panelMax", 'the panel restored');
      await p.waitFor(visible('#picture') + " && document.querySelector('#picture').getBoundingClientRect().height > 100",
        'the picture back at its height');
    }],
    ['Guide lays a frame on every region, Escape closes it and ? opens it again', async (p, out) => {
      await p.blur();
      await p.click('#guideBtn');
      await p.waitFor("!document.querySelector('#guide').hidden", 'the guide open');
      await checkGuide(p);
      const tag = await p.text('#guide .guide-frame[data-region="toolbar"] .guide-text');
      expect(tag.includes('Hybrid') && tag.includes('Matrix Vision'),
        'the Guide names Hybrid and the Matrix Vision switch (got "' + tag + '")');
      await p.shot(join(out, 'ready-1600-guide.png'));
      await p.key('Escape');
      await p.waitFor("document.querySelector('#guide').hidden", 'the guide closed');
      expect(await p.eval("document.activeElement && document.activeElement.id === 'guideBtn'"),
        'the focus went back to Guide');
      await p.blur();
      await p.key('?');
      await p.waitFor("!document.querySelector('#guide').hidden", 'the guide open again on ?');
      await p.key('Escape');
      await p.waitFor("document.querySelector('#guide').hidden", 'the guide closed again');
    }],
    ['the sash resizes the panel and the height is kept', async (p) => {
      const h = "document.querySelector('#agent-pane').getBoundingClientRect().height";
      const h0 = await p.eval(h);
      await p.eval("document.querySelector('#paneSash').focus(), true");
      await p.chord('ArrowUp', 0);
      await p.waitFor(`${h} > ${h0} + 8`, 'the panel taller');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body &&
        typeof c.body.panelHeight === 'number', 'PUT /host/prefs panelHeight');
    }],
  ],
  'first-guide': [
    ['the Guide shows by itself the first time, with a frame per region, and Got it keeps it closed', async (p) => {
      await checkGuide(p);
      expect(await p.eval("document.activeElement && document.activeElement.id === 'guideClose'"),
        'Got it has the focus');
      await p.click('#guideClose');
      await p.waitFor("document.querySelector('#guide').hidden", 'the guide closed');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.guideSeen === true,
        'PUT /host/prefs guideSeen');
    }],
  ],
  'playing': [
    ['the debug status: counts, the last severe problem, its folders, Severe mark in the agent\'s game', async (p, out) => {
      await p.waitFor("!document.querySelector('#dbg').hidden", 'the debug status shows');
      const sum = async () => (await p.text('#dbgBtn')).replace(/\s+/g, ' ').trim();
      expect(await sum() === 'Debug session: 12 problems 1 severe', 'the counts (got "' + await sum() + '")');
      expect((await p.eval("document.querySelector('#dbg').dataset.mode")) === 'single', 'single player mode');
      expect(await p.vis('#dbgMode') === 'hidden', 'no mode chip in single player (the kind of game says it)');
      expect(!!(await p.eval("document.querySelector('#dbgSevereBox').dataset.new")), 'a severe problem not looked at stands out');
      const oneRow = await p.eval(`(() => { const a = document.querySelector('#state').getBoundingClientRect(),
        b = document.querySelector('#dbg').getBoundingClientRect(); return Math.abs(a.top - b.top) < 2; })()`);
      expect(oneRow, 'the debug status keeps the status row to one line at 1600 px');
      await p.click('#dbgBtn');
      await p.waitFor("!document.querySelector('#dbgPop').hidden", 'the debug card opens');
      expect(!(await p.eval("document.querySelector('#dbgSevereBox').dataset.new")), 'looked at: no longer new');
      expect((await p.text('#dbgLastText')) === '11:02 error: Pathing: no route for unit 412', 'the last severe problem');
      // the problems the count counts: the latest five lines, newest last, the rest named by count
      expect(await p.vis('#dbgRecent') === 'visible', 'the problem lines listed');
      expect(await p.eval("document.querySelectorAll('#dbgList li').length") === 5, 'five lines');
      const lastLine = (await p.text('#dbgList li:last-child .dbg-line')).replace(/\s+/g, ' ').trim();
      expect((await p.text('#dbgList li:last-child .dbg-at')) === '11:30' &&
        lastLine === 'Game warning Safe to Ignore: PROBABLY a warning', 'newest last (got "' + lastLine + '")');
      expect((await p.text('#dbgList li:nth-child(2) .dbg-rep')) === '×3', 'a repeat counted on its line');
      expect((await p.text('#dbgMore')) === '5 earlier problems are in timeline.txt in the session folder.',
        'the rest by count (got "' + await p.text('#dbgMore') + '")');
      expect(await p.vis('#dbgNone') === 'hidden', 'a severe problem: no "none severe" line');
      await sleep(250);   // past the card's opening fade
      await p.shot(join(out, 'playing-1600-debug-problems.png'));
      expect(await p.vis('#dbgMark') === 'visible', 'Severe mark in the agent\'s game');
      await sleep(250);   // past the card's opening fade
      await p.shot(join(out, 'playing-1600-debug.png'));
      await p.click('#dbgLastOpen');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'incident' &&
        /\\incidents\\01-11\.02-error$/.test(c.body.path), 'POST /host/open the incident folder');
      await p.click('#dbgOpen');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'run' &&
        /\\2026-12-08-\d{3}$/.test(c.body.path), 'POST /host/open the session folder');
      await p.click('#dbgMark');
      await p.waitCall((c) => c.path === '/api/mark' && c.body && c.body.severe === true, 'POST /api/mark severe');
      await p.waitFor("document.querySelector('#dbgSevere').textContent === '2'", 'the severe mark counted');
      await p.waitFor("document.querySelector('#dbgLastText').textContent.includes('severe mark')", 'the mark is last');
      expect((await p.text('#shotmsg')).includes('saved in incidents'), 'the status line names its folder');
      expect(!(await p.eval("!!document.querySelector('.toast')")) && await p.vis('#agentBanner') === 'hidden', 'no toast');
      await p.key('Escape');
      await p.waitFor("document.querySelector('#dbgPop').hidden", 'Escape closes the card');
      await p.size(900, 900);
      await sleep(300);
      await p.click('#dbgBtn');
      await p.waitFor("!document.querySelector('#dbgPop').hidden", 'the card at 900 px');
      await sleep(250);   // past the card's opening fade
      await p.shot(join(out, 'playing-900-debug.png'));
      const fits = await p.eval(`(() => { const r = document.querySelector('#dbgPop').getBoundingClientRect();
        return r.left >= 0 && r.right <= innerWidth + 1; })()`);
      expect(fits, 'the debug card fits a 900 px window');
      await p.key('Escape');
      await p.size(1600, 900);
      await p.eval("document.querySelector('#shotmsg').textContent = ''");   // the later layout checks measure a bar without it
      await sleep(300);
    }],
    ['the play check shows in the feed with the agent\'s answer', async (p) => {
      const checks = await p.eval(`[...document.querySelectorAll('#acts .act.check')].map((li) => li.textContent)`);
      expect(checks.length === 2, 'two play checks in the feed: ' + checks.length);
      const broken = checks.find((x) => x.includes('Sulphur with no Merchant')) || '';
      expect(broken.includes('Play check') && broken.includes('3 idle Citizens'), 'the broken rules listed');
      expect(broken.includes('Answered'), 'the answered check says Answered: ' + broken);
      expect(checks.some((x) => x.includes('Nothing new broken (1 misplaced building named before)')),
        'the check that holds says so');
      const reply = await p.eval(`[...document.querySelectorAll('#acts .act.said.from-agent')]
        .map((li) => li.textContent).find((x) => x.includes('on the play check at 2:00')) || ''`);
      expect(reply.includes('a Merchant to the Sulphur'), 'the agent\'s answer names the check');
    }],
    ['message states come from talk-state', async (p) => {
      await p.waitFor(`(${said(1)}) === 'Answered'`, '#1 Answered');
      await p.waitFor(`(${said(2)}) === 'Read, no answer yet'`, '#2 Read, no answer yet');
      expect((await p.eval(said(3))) !== 'Read, no answer yet', 'a button message never reads "Read, no answer yet"');
    }],
    ['the players strip shows four players, every seat the same width', async (p) => {
      expect(await p.eval("document.querySelectorAll('#tiles .tile:not([data-empty])').length") === 4, 'four tiles');
      expect(await p.eval("!!document.querySelector('#tiles .tile[data-you]')"), 'the agent seat is marked');
      const widths = await p.eval("[...document.querySelectorAll('#tiles .tile')].map((t) => " +
        "Math.round(t.getBoundingClientRect().width))");
      expect(widths.length === 8 && widths.every((x) => Math.abs(x - widths[1]) <= 1),
        'all eight seats one width (got ' + widths.join(', ') + ')');
      expect((await p.text('#tiles .tile[data-empty] .tile-name')) === 'No player', 'an empty seat says No player');
    }],
    ['each player sits in their lobby slot with their team, colour and flag', async (p) => {
      // the fake match: players 8, 2, 5 and 7 (their colours) in lobby slots 1 to 4
      const seats = await p.eval("[...document.querySelectorAll('#tiles .tile')].map((t) => t.dataset.empty ? '-' : " +
        "t.querySelector('.tile-name').textContent)");
      expect(seats.join('|') === 'Agent Smith|Napoleon|Cleopatra|Genghis Khan|-|-|-|-',
        'the seats follow the lobby slots, not the colours (got ' + seats.join('|') + ')');
      const teams = await p.eval("[...document.querySelectorAll('#tiles .tile:not([data-empty]) .tile-team')]" +
        ".map((t) => t.textContent)");
      expect(teams.join('|') === 'Team 1|Team 2|Team 1|No team', 'each card says its team (got ' + teams.join('|') + ')');
      const banner = await p.eval("getComputedStyle(document.querySelector('#tiles .tile .tile-banner')).color");
      expect(banner === 'rgb(255, 105, 0)', 'the first seat\'s banner has its player\'s colour (got ' + banner + ')');
      expect(await p.eval("document.querySelectorAll('#tiles .tile[data-empty] .tile-banner:not([style*=\"none\"])').length") === 0,
        'an empty seat has no banner');
      await p.waitFor("document.querySelectorAll('#tiles .tile-flag:not([hidden])').length === 3", 'three flags shown');
      const flags = await p.eval("[...document.querySelectorAll('#tiles .tile')].slice(0, 4)" +
        ".map((t) => t.querySelector('.tile-flag').hidden ? '-' : t.querySelector('.tile-flag').title)");
      expect(flags.join('|') === 'Americans flag|French flag|-|Mongols flag',
        'a flag by nation index, one by name, none where the mod has none (got ' + flags.join('|') + ')');
      expect((await p.eval("document.querySelector('#tiles .tile .tile-seat').title")).includes("game's player 8"),
        'the seat number names the game\'s own player number');
    }],
    ['the desk fills windows of every shape: no bars, no empty band, the players beside a wide picture', async (p, out) => {
      const fill = `(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
        const pic = r('#picture'), stage = r('#stage'), pane = r('#agent-pane'), players = r('#players'), desk = r('#desk');
        return {bars: Math.round(Math.max(pic.width - stage.width, pic.height - stage.height)),
          inSide: !!document.querySelector('#side > #players'), picH: Math.round(pic.height),
          above: Math.round(pane.top - desk.top), gap: Math.round(pane.top - Math.max(pic.bottom, players.bottom)),
          paneBottom: Math.round(desk.bottom - pane.bottom)}; })()`;
      const at = async (w, h) => {
        await p.size(w, h);
        await sleep(700);
        return p.eval(fill);
      };
      try {
        let f = await at(2560, 1080);           // wide: the players go under Agent actions, the picture fills the column
        await p.shot(join(out, 'playing-2560-wide.png'));
        expect(f.inSide, 'a 2560 x 1080 window moves the players to the side');
        expect(f.bars <= 4, 'no bars in a wide window (' + f.bars + ' px)');
        expect(Math.abs(f.picH - f.above) <= 3, 'the picture is as tall as the room above the panel (' + f.picH +
          ' of ' + f.above + ')');
        f = await at(1600, 1200);               // tall: the players under the picture, no bars
        await p.shot(join(out, 'playing-1600x1200-tall.png'));
        expect(!f.inSide && f.bars <= 4 && f.paneBottom <= 1, 'a tall window keeps the players under the picture, ' +
          'with no bars (' + JSON.stringify(f) + ')');
        await p.click('#paneToggle');           // the open panel takes the height the picture cannot use
        f = await at(1600, 1200);
        expect(f.bars <= 4 && Math.abs(f.gap) <= 2, 'the open panel meets the players or the picture (' +
          JSON.stringify(f) + ')');
        await p.click('#paneToggle');
        f = await at(1600, 900);
        expect(!f.inSide && f.bars <= 4, 'back at 1600 x 900: the standard layout (' + JSON.stringify(f) + ')');
      } finally {
        await p.size(1600, 900);
      }
    }],
    ['the toolbar names the kind of game and the plugins', async (p, out) => {
      expect((await p.text('#kindWhere')) === 'Single player', 'single player');
      expect((await p.text('#kindWhat')).startsWith('Quick Battle: Diplomacy'), 'the match and its setup');
      expect((await p.text('#modName')) === 'Modded Game', 'two plugins read Modded Game');
      expect((await p.text('#modCount')) === '2 plugins', 'the count');
      await p.click('#modBtn');
      await p.waitFor("!document.querySelector('#modPop').hidden", 'the plugin list');
      expect(await p.eval("document.querySelectorAll('#modPopList li').length") === 2, 'two plugins listed');
      expect((await p.text('#modPopList')).includes('Bigger Maps'), 'the second plugin named');
      await sleep(300);
      await p.shot(join(out, 'playing-1600-plugins.png'));
      await p.key('Escape');
      await p.waitFor("document.querySelector('#modPop').hidden", 'Esc closes the list');
    }],
    ['Shift+Enter keeps a new line, Enter sends', async (p) => {
      await p.eval("(() => { const t = document.querySelector('#talkText'); t.focus(); t.value = 'hold the line';" +
        " t.dispatchEvent(new Event('input')); return true; })()");
      await p.key('Enter', 8);
      expect((await p.eval("document.querySelector('#talkText').value")).includes('\n'), 'Shift+Enter added a line');
      await p.type('ok');
      await p.key('Enter');
      const c = await p.waitCall((x) => x.path === '/api/say', 'POST /api/say');
      expect(c.body.text === 'hold the line\nok', 'the text keeps its new line (got ' + JSON.stringify(c.body.text) + ')');
      await p.waitFor(`(${said(5)}).length > 0`, 'the new message #5 in the feed');
      await p.waitFor(`(${said(5)}) === 'Answered'`, '#5 answered', 8000);
    }],
    ['M mutes and keeps it in the prefs', async (p) => {
      await p.blur();
      await p.key('m');
      await p.waitFor("document.querySelector('#mute').dataset.audio === 'muted'", 'muted');
      await p.waitCall((c) => c.path === '/host/prefs' && c.body && c.body.muted === true, 'PUT /host/prefs muted');
    }],
    ['Space pauses the match', async (p) => {
      await p.blur();
      await p.key(' ');
      await p.waitCall((c) => c.path === '/api/control' && c.body && c.body.action === 'toggle', 'POST /api/control');
      await p.waitFor("document.querySelector('#play').dataset.state === 'paused'", 'the play button paused');
    }],
    ['RoN: Revived switch with a game: the popup; Cancel, Apply & Wait, Apply & Restart', async (p, out) => {
      await p.waitFor(visible('#revived'), 'the switch shown');
      await p.click('#rvSwitch');
      await p.waitFor("document.querySelector('#rvDlg').open", 'the popup open');
      expect((await p.text('#rvTitle')) === 'Disable RoN: Revived', 'its title');
      expect((await p.text('#rvSub')) === 'The game must be restarted for changes to be applied.', 'its sentence');
      expect(await p.vis('#rvByeRow') !== 'visible', 'no goodbye in a single-player game');
      const order = await p.eval("[...document.querySelectorAll('#rvDlg .dlg-foot button')]" +
        ".map((b) => b.textContent.trim()).join('|')");
      expect(order === 'Apply & Restart|Apply & Wait|Cancel', 'the buttons in order (got ' + order + ')');
      // a held Enter on the switch repeats into the popup: the first focus must be the harmless button
      expect(await p.eval("document.activeElement && document.activeElement.id === 'rvCancel'"),
        'Cancel focused first, not Apply & Restart');
      await p.shot(join(out, 'playing-1600-revived-popup.png'));
      await p.click('#rvCancel');
      await p.waitFor("!document.querySelector('#rvDlg').open", 'Cancel closes it');
      expect(!(await p.calls()).some((c) => c.path === '/api/revived'), 'Cancel posts nothing');
      expect(await p.eval("document.querySelector('#revived').dataset.on") === '1', 'the switch stays On');
      // open, Cancel and open again in one task: the first popup's close event comes after the second has opened,
      // and must not clear its choice (it did, so Apply & Wait sent nothing)
      await p.eval("(() => { const g = (id) => document.getElementById(id); g('rvSwitch').click(); g('rvCancel').click(); " +
        "g('rvSwitch').click(); return true; })()");
      await p.waitFor("document.querySelector('#rvDlg').open", 'the popup again');
      await sleep(100);
      expect(await p.eval("document.querySelector('#rvDlg').open"), 'the late close event leaves the new popup open');
      await p.click('#rvWait');
      const c = await p.waitCall((x) => x.path === '/api/revived', 'POST /api/revived (Apply & Wait)');
      expect(c.body.on === false && c.body.action === 'write', 'Apply & Wait writes (got ' + JSON.stringify(c.body) + ')');
      await p.waitFor("!document.querySelector('#rvDlg').open", 'the popup closes');
      await p.waitFor("document.querySelector('#revived').dataset.pending === '1'", 'the next-start ring shown');
      expect(await p.vis('#revived .rv-name') === 'visible', 'the name shows beside the Modded Game pill');
      expect((await p.eval("document.querySelector('#revived .rv-name').innerText")) === 'Revived',
        'joined, the name is the short "Revived": the pill beside it names the game');
      expect((await p.eval("document.querySelector('#revived').title")).includes('keeps that until it restarts'),
        'the tooltip says the change waits for the next start');
      expect((await p.text('#shotmsg')).includes('keeps going'), 'the message says the game keeps going');
      await p.shot(join(out, 'playing-1600-revived-pending.png'));
      await p.click('#rvSwitch');
      await p.waitFor("document.querySelector('#rvDlg').open", 'the popup to enable');
      expect((await p.text('#rvTitle')) === 'Enable RoN: Revived', 'the Enable title');
      await p.click('#rvRestart');
      const r = await p.waitCall((x) => x.path === '/api/revived' && x.body && x.body.action === 'restart',
        'POST /api/revived (Apply & Restart)');
      expect(r.body.on === true && !('goodbye' in r.body), 'on, restart, no goodbye offline (got ' +
        JSON.stringify(r.body) + ')');
      await p.waitFor("document.querySelector('#revived').dataset.on === '1'", 'On again');
      await p.waitFor("!document.querySelector('#revived').dataset.pending", 'nothing pending after the restart');
    }],
    ['End game takes a second click', async (p, out) => {
      await p.click('#end');
      expect((await p.text('#end')).includes('Click again'), 'the first click arms End game');
      expect(!(await p.calls()).some((c) => c.path === '/api/end'), 'no request on the first click');
      await p.click('#end');
      await p.waitCall((c) => c.path === '/api/end', 'POST /api/end');
      await p.waitFor("!document.querySelector('#waitover').hidden", 'Please wait over the picture');
      expect((await p.text('#waitWhat')) === 'Ending the game…', 'it says the game is ending');
      await sleep(250);
      await p.shot(join(out, 'playing-1600-wait.png'));
      await p.waitFor("document.querySelector('#waitover').hidden", 'the overlay gone once the game ended', 8000);
    }],
    ['after Restart engine a new #1 starts unread', async (p) => {
      // the new engine numbers its messages from 1 again; the old #1 was answered
      expect((await p.eval(said(1))) === 'Answered', 'the old #1 is answered before the restart');
      await p.eval("fetch('/host/engine/restart', {method: 'POST', headers: {'Content-Type': 'application/json'}, " +
        "body: '{}'}).then((r) => r.status)");
      await p.waitFor("document.querySelector('#phTitle').textContent.includes('No game running')", 'the new engine',
        8000);
      await p.eval("(() => { const t = document.querySelector('#talkText'); t.focus(); t.value = 'scout the east';" +
        " t.dispatchEvent(new Event('input')); return true; })()");
      await p.waitFor("!document.querySelector('#talkSend').disabled", 'Send enabled');
      await p.key('Enter');
      await p.waitCall((x) => x.path === '/api/say' && x.body && x.body.text === 'scout the east', 'POST /api/say');
      const newest = "document.querySelector('#acts [data-msg=\"1\"] .said-text')";
      await p.waitFor(`(${newest} || {}).textContent === 'scout the east'`, 'the new #1 in the feed');
      const first = await p.eval(said(1));
      expect(first === 'Not read yet', 'the new #1 reads "Not read yet" at first (got "' + first + '")');
      expect(await p.eval("document.querySelectorAll('#acts [data-msg=\"1\"]').length") === 1,
        'only the new line answers to #1');
      await p.waitFor(`(${said(1)}) === 'Answered'`, 'the new #1 answered', 8000);
    }],
  ],
  'online': [
    ['RoN: Revived switch online: the goodbye box, sent with Apply & Restart', async (p, out) => {
      await p.waitFor(visible('#revived'), 'the switch shown');
      // the switch is the RoN: Revived pill's tail: one outline, no second "Revived" beside the pill's own name
      await p.waitFor("document.querySelector('#modBtn').dataset.kind === 'revived'", 'the RoN: Revived pill');
      const tail = await p.eval(`(() => { const a = document.querySelector('#modBtn').getBoundingClientRect(),
        b = document.querySelector('#revived').getBoundingClientRect();
        return Math.abs(a.top - b.top) < 1 && Math.abs(a.right - 1 - b.left) < 1.5; })()`);
      expect(tail, 'the switch joined to the right end of the RoN: Revived pill');
      expect(await p.vis('#revived .rv-name') === 'hidden', 'the pill names it already: no second name');
      expect((await p.eval("document.querySelector('#rvSwitch').getAttribute('aria-label')")).startsWith('RoN: Revived'),
        'the switch keeps its accessible name');
      await p.shot(join(out, 'online-1600-revived-pill.png'));
      await p.click('#rvSwitch');
      await p.waitFor("document.querySelector('#rvDlg').open", 'the popup open');
      await p.waitFor(visible('#rvByeRow'), 'the goodbye box shown');
      expect((await p.eval("document.querySelector('#rvBye').value")).startsWith('RoN: Revived Debugger - Sorry!'),
        'the default goodbye');
      await p.shot(join(out, 'online-1600-revived-goodbye.png'));
      await p.eval("(() => { document.querySelector('#rvBye').value = 'Back in a minute!'; return true; })()");
      await p.click('#rvRestart');
      const c = await p.waitCall((x) => x.path === '/api/revived', 'POST /api/revived');
      expect(c.body.action === 'restart' && c.body.goodbye === 'Back in a minute!' && c.body.on === false,
        'restart with the edited goodbye (got ' + JSON.stringify(c.body) + ')');
    }],
    ['the debug status says Multiplayer debug', async (p, out) => {
      await p.waitFor("!document.querySelector('#dbg').hidden", 'the debug status shows');
      expect((await p.eval("document.querySelector('#dbg').dataset.mode")) === 'multiplayer', 'the multiplayer mode');
      expect((await p.text('#dbgModeText')) === 'Multiplayer debug', 'the badge names it');
      expect(await p.vis('#dbgMode .dbg-lock') === 'visible', 'the lock: the debugger only reads');
      expect((await p.text('#dbgBtn')).replace(/\s+/g, ' ').includes('0 problems 0 severe'), 'no problems yet');
      await p.click('#dbgBtn');
      await p.waitFor("!document.querySelector('#dbgPop').hidden", 'the debug card');
      expect(await p.vis('#dbgLast') === 'hidden' && await p.vis('#dbgNone') === 'visible', 'no severe problem yet');
      expect((await p.text('#dbgNone')) === 'No problem so far.' && await p.vis('#dbgRecent') === 'hidden',
        'no problem: nothing listed');
      expect((await p.text('#dbgPopSub')).includes('only reads the game'), 'the card says why');
      await sleep(250);   // past the card's opening fade
      await p.shot(join(out, 'online-1600-debug.png'));
      // "1 problem 0 severe" (the person's report, 2026-12-09): the card shows that problem, and that it is not severe
      const fakeDebug = (o) => "fetch('/__fake/debug', {method: 'POST', headers: {'Content-Type': 'application/json'}, " +
        'body: ' + JSON.stringify(JSON.stringify(o)) + '}).then((r) => r.json())';
      await p.eval(fakeDebug({problems: 1, recent: [{at: '02:14', kind: 'plugin', n: 1,
        text: 'RON Revived.log: warning: hotkey F9 is taken'}]}));
      await p.waitFor("document.querySelector('#dbgProblems').textContent === '1'", 'one problem counted');
      expect(await p.eval("document.querySelectorAll('#dbgList li').length") === 1, 'that problem listed');
      expect((await p.text('#dbgRecentL')) === 'The problem', 'its heading');
      expect((await p.text('#dbgList')).includes('hotkey F9 is taken'), 'its text');
      expect((await p.text('#dbgNone')) === 'It is not severe.', 'and that it is not severe');
      expect(await p.vis('#dbgMore') === 'hidden', 'nothing more to name');
      await p.shot(join(out, 'online-1600-debug-one-problem.png'));
      // an engine that sends only the count: the card names the count and where it is recorded
      await p.eval(fakeDebug({problems: 2, recent: null}));
      await p.waitFor("document.querySelector('#dbgProblems').textContent === '2'", 'two problems counted');
      expect((await p.text('#dbgMore')) === '2 problems are recorded in timeline.txt in the session folder.',
        'the count and where (got "' + await p.text('#dbgMore') + '")');
      expect(await p.vis('#dbgList') === 'hidden', 'no empty list');
      await p.eval(fakeDebug({problems: 0, recent: []}));
      await p.waitFor("document.querySelector('#dbgProblems').textContent === '0'", 'back to none');
      await p.key('Escape');
    }],
    ['online limits: no Restart, no Start new game, Hybrid on', async (p) => {
      expect(await p.vis('#restart') === 'hidden', 'Restart game is hidden');
      expect(await p.vis('#newGame') === 'hidden', 'Start new game is hidden');
      expect(await p.vis('#kind') === 'visible' &&
        (await p.eval("document.querySelector('#kind').dataset.where")) === 'online', 'the kind says online');
      expect((await p.text('#kindWhere')) === 'Online multiplayer', 'the kind names online multiplayer');
      expect((await p.text('#modName')).startsWith('RoN: Revived'), 'RON Revived alone reads RoN: Revived');
      expect(await p.eval("document.querySelector('.seg-btn[data-mode=\"hybrid\"]').getAttribute('aria-pressed')") === 'true',
        'Hybrid is on');
      expect(await p.text('#speedName') === 'Multiplayer', 'the play controls say Multiplayer');
      expect(await p.eval("!!document.querySelector('#tiles .tile[data-shared]')"), 'the other player is private');
    }],
    ['online starts with Matrix Vision off; turning it on takes a second click, then shows honey', async (p, out) => {
      expect(await p.eval("document.querySelector('#smSwitch').getAttribute('aria-checked')") === 'false',
        'Matrix Vision is off');
      expect((await p.eval("document.querySelector('#sightmode').title")).includes(
        'The agent now gives orders, uses the mouse when it must; knows only what you can see.'), 'Hybrid, off named');
      await p.click('#smSwitch');
      expect((await p.text('#shotmsg')).includes('online game'), 'the warning is shown');
      expect(!!(await p.eval("document.querySelector('#sightmode').dataset.armed")), 'the switch is armed');
      expect(!(await p.calls()).some((c) => c.path === '/api/knowledge'), 'no request on the first click');
      await p.shot(join(out, 'online-1600-sight-armed.png'));
      await p.click('#smName');
      await p.waitCall((c) => c.path === '/api/knowledge' && c.body && c.body.sight === 'engine',
        'POST /api/knowledge engine');
      await p.waitFor("!!document.querySelector('#sightmode').dataset.warn", 'on, online, shows honey');
      expect((await p.text('#shotmsg')).includes('The agent now gives orders, uses the mouse when it must; sees everything.'),
        'Hybrid, on named');
      await p.shot(join(out, 'online-1600-sight-engine.png'));
      // off again: toward less, at once
      await p.click('#smSwitch');
      await p.waitCall((c) => c.path === '/api/knowledge' && c.body && c.body.sight === 'insight',
        'POST /api/knowledge insight at once');
    }],
    ['online, Play switches at once: no position gives more than Hybrid', async (p) => {
      for (const m of ['wire', 'lmh', 'hybrid']) {
        await p.click('#playmode .seg-btn[data-mode="' + m + '"]');
        await p.waitCall((c) => c.path === '/api/playmode' && c.body && c.body.mode === m, 'POST /api/playmode ' + m);
        await p.waitFor("document.querySelector('#playmode').dataset.mode === '" + m + "'", m + ' shown');
        expect(!(await p.text('#shotmsg')).includes('online game'), 'no online warning for ' + m);
      }
      expect((await p.text('#shotmsg')).includes('Switched to Hybrid'), 'the message after the switch names it');
    }],
  ],
  'after-battle': [
    ['the report: result, reason, chart, players, moments, counts', async (p, out) => {
      expect((await p.text('#afWord')) === 'Defeat', 'the result word');
      expect(await p.eval("document.querySelector('#afSheet').dataset.result") === 'defeat', 'the defeat colour');
      expect((await p.text('#afLength')) === '15:00 played', 'the length');
      expect((await p.text('#afReason')).includes('Musical Chairs at the 15:00 chair'), 'the reason');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-line').length") === 4, 'a line per player');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-end').length") === 4, 'four lines named at their ends');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-out').length") === 2, 'two players out');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-chair').length") === 3, 'the 5:00, 10:00, 15:00 chairs');
      expect((await p.text('#afNote')).includes('every 5 minutes'), 'the chairs explained');
      expect(await p.eval("document.querySelectorAll('#afRows tr').length") === 4, 'four players in the table');
      expect(await p.eval("document.querySelectorAll('#afRows tr[data-out]').length") === 2, 'two marked out');
      expect((await p.text('#afRows tr[data-you] .af-tag')) === 'agent', 'our seat says agent');
      expect(await p.eval("document.querySelectorAll('#afMoments li').length") === 9, 'the moments');
      expect((await p.text('#afSideH')) === 'The agent\u2019s side', 'the side named');
      expect((await p.text('#afProblems')).startsWith('2 problems recorded'), 'the problems');
      await p.shot(join(out, 'after-battle-1600-report.png'));
      // the crosshair and every score at that moment under the pointer
      await p.hover(await p.eval(`(() => { const b = document.querySelector('#afPlot .af-hit').getBoundingClientRect();
        return {x: b.left + b.width * 0.5, y: b.top + b.height / 2}; })()`));
      await p.waitFor("!document.querySelector('#afPlot .af-tip').hidden", 'the tooltip');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-tip-r').length") === 4, 'a tooltip row per player');
      await p.shot(join(out, 'after-battle-1600-hover.png'));
      await p.eval("document.querySelector('.af-rules').open = true, document.querySelector('#after').scrollTop = 1e6, true");
      await p.shot(join(out, 'after-battle-1600-lower.png'));
    }],
    ['Open session folder, then Close puts it away for good', async (p) => {
      await p.click('#afOpen');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'run' &&
        String(c.body.path).endsWith('2026-12-10-004'), 'POST /host/open run');
      await p.click('#afClose');
      await p.waitFor("document.querySelector('#after').hidden", 'the sheet closed');
      expect(await p.eval("sessionStorage.getItem('rvdbg.afterClosed')") === '2026-12-10-004#1', 'remembered as closed');
      await p.eval("sessionStorage.removeItem('rvdbg.afterClosed'), true");   // the next load shows it again
    }],
  ],
  'you-playing': [
    ['you card shows: the counts, the last trigger, no picture stream, the agent switches at rest', async (p, out) => {
      expect((await p.text('#youTitle')) === 'You are playing in the game window', 'the card title');
      expect((await p.text('#youRecText')) === 'Recording', 'Recording on');
      expect((await p.text('#youLines')) === '214' && (await p.text('#youWarnings')) === '3' &&
        (await p.text('#youShots')) === '2', 'the three counts');
      expect((await p.text('#youLastText')).includes('Pathing: no route'), 'the last trigger');
      expect((await p.text('#youKeyName')) === 'Ctrl+Shift+F9', 'the mark key named');
      expect((await p.text('#youRun')).includes('2026-12-07-004'), 'the run folder');
      const r = await p.eval("fetch('/__fake/calls').then((r) => r.json())");
      expect(r.streams === 0, 'no picture stream opened (' + r.streams + ')');
      expect(!(await p.eval("document.querySelector('#pic').getAttribute('src')")), 'no picture source');
      expect(await p.eval("[...document.querySelectorAll('#playmode .seg-btn')].every((x) => x.disabled) && " +
        "document.querySelector('#smSwitch').disabled"), 'Play and Matrix Vision rest');
      expect((await p.eval("document.querySelector('#sightmode').title")).includes('playing this game yourself'),
        'the switches say why');
      expect((await p.text('#tiles .tile[data-you] .tile-who')).includes('You'), 'your seat says You');
      expect((await p.text('#state')) === 'You are playing', 'the status line');
    }],
    ['markkey on while you game runs', async (p) => {
      const c = await p.waitCall((x) => x.path === '/host/markkey' && x.body && x.body.on === true, 'POST /host/markkey on');
      expect(c.body.key === 'Ctrl+Shift+F9' && c.body.severeKey === 'Ctrl+Shift+F10' && c.body.sound === true,
        'the default chords with their sound (got ' + JSON.stringify(c.body) + ')');
      expect((await p.text('#youSevereKeyName')) === 'Ctrl+Shift+F10', 'the card names the severe mark key');
      // a 0.4.0 person whose mark key is Ctrl+Shift+F10 keeps it; the severe key's default moves to Ctrl+Shift+F11
      const got = await p.eval("import('/js/settings.js').then((m) => [m.severeKeyFor('Ctrl+Shift+F10', ''), " +
        "m.severeKeyFor('Ctrl+Shift+F9', ''), m.severeKeyFor('Ctrl+Shift+F10', 'Ctrl+Alt+F7')].join('|'))");
      expect(got === 'Ctrl+Shift+F11|Ctrl+Shift+F10|Ctrl+Alt+F7', 'the severe default beside an old mark key (got ' +
        got + ')');
    }],
    ['Severe mark on the You card, not in the debug status', async (p) => {
      await p.click('#dbgBtn');
      await p.waitFor("!document.querySelector('#dbgPop').hidden", 'the debug card');
      expect(await p.vis('#dbgMark') === 'hidden', 'the debug card has no Severe mark in your game');
      await p.key('Escape');
      await p.click('#youSevere');
      await p.waitCall((c) => c.path === '/api/mark' && c.body && c.body.severe === true, 'POST /api/mark severe');
      await p.waitFor("document.querySelector('#dbgSevere').textContent === '1'", 'the severe mark counted');
      await p.waitFor("document.querySelector('#youLastText').textContent.includes('severe mark')", 'the card\'s last');
      expect((await p.text('#shotmsg')).startsWith('Severe mark saved in incidents'), 'the status line');
    }],
    ['Mark now and Bring game to front', async (p, out) => {
      await p.click('#youMark');
      await p.waitCall((c) => c.path === '/api/mark', 'POST /api/mark');
      await p.waitFor("document.querySelector('#youShots').textContent === '3'", 'the shot counted');
      await p.waitFor("document.querySelector('#youLastText').textContent.includes('marked by you')", 'the mark is last');
      expect((await p.text('#shotmsg')).startsWith('Marked'), 'the message says marked');
      const before = (await p.calls()).length;
      await p.click('#youFront');
      await p.waitCall((c) => c.path === '/api/front', 'POST /api/front');
      const calls = (await p.calls()).slice(before);
      const fg = calls.findIndex((c) => c.path === '/host/foreground'), fr = calls.findIndex((c) => c.path === '/api/front');
      expect(fg >= 0 && fg < fr, 'foreground rights before the front request');
      await p.shot(join(out, 'you-playing-1600-card.png'));
      await p.size(1280, 720);
      await sleep(500);
      await p.shot(join(out, 'you-playing-1280x720-card.png'));
      const fits = await p.eval(`(() => { const c = document.querySelector('#youCard .yc-inner').getBoundingClientRect(),
        pic = document.querySelector('#picture').getBoundingClientRect();
        return c.width <= pic.width + 1 && c.left >= pic.left - 1; })()`);
      expect(fits, 'the card fits the picture at 1280 x 720');
      await p.size(1600, 900);
      await sleep(300);
    }],
    ['a new mark key in Settings takes the old one off and registers the new one', async (p, out) => {
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      await p.eval("document.querySelector('#setMarkKey').focus(), true");
      expect((await p.eval("document.querySelector('#setMarkKey').value")).startsWith('Press'), 'the box listens');
      await p.chord('F12', 0);
      expect((await p.text('#setMarkHint')).includes('Steam'), 'F12 alone is refused');
      await p.chord('F8', 2 | 8);
      expect((await p.eval("document.querySelector('#setMarkKey').value")) === 'Ctrl+Shift+F8', 'the chord captured (got ' +
        await p.eval("document.querySelector('#setMarkKey').value") + ')');
      await p.shot(join(out, 'you-playing-1600-settings.png'));
      const before = (await p.calls()).length;
      await p.click('#settingsSave');
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings window closed');
      await p.waitCall((c) => c.path === '/host/markkey' && c.body && c.body.on === true && c.body.key === 'Ctrl+Shift+F8',
        'the new key registered');
      const calls = (await p.calls()).slice(before).filter((c) => c.path === '/host/markkey');
      expect(calls[0].body.on === false, 'the old key goes off first');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.markKey === 'Ctrl+Shift+F8',
        'PUT /host/prefs markKey');
      await p.waitFor("document.querySelector('#youKeyName').textContent === 'Ctrl+Shift+F8'", 'the card names the new key');
    }],
    ['the severe mark key in Settings: not the mark key, stored and registered', async (p) => {
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      expect((await p.eval("document.querySelector('#setSevereKey').value")) === 'Ctrl+Shift+F10', 'the default severe key');
      expect((await p.eval("document.querySelector('#setSevereKey').closest('fieldset').querySelector('legend').textContent"))
        === 'Debug sessions', 'in the Debug sessions group');
      expect((await p.eval("['setSteam', 'setGameLines', 'setMarkKey'].every((id) => " +
        "document.getElementById(id).closest('fieldset') === document.querySelector('#setSevereKey').closest('fieldset'))")),
        'with Start with Steam, Show errors in the game and the mark key');
      await p.eval("document.querySelector('#setSevereKey').focus(), true");
      await p.chord('F8', 2 | 8);                         // the mark key now
      expect((await p.text('#setSevereHint')).includes('mark key already'), 'the mark key is refused');
      await p.chord('F11', 2 | 8);
      expect((await p.eval("document.querySelector('#setSevereKey').value")) === 'Ctrl+Shift+F11', 'the chord captured');
      await p.click('#settingsSave');
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings window closed');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.severeKey === 'Ctrl+Shift+F11',
        'PUT /host/prefs severeKey');
      await p.waitCall((c) => c.path === '/host/markkey' && c.body && c.body.on === true && c.body.severeKey === 'Ctrl+Shift+F11'
        && c.body.key === 'Ctrl+Shift+F8', 'both keys registered');
      await p.waitFor("document.querySelector('#youSevereKeyName').textContent === 'Ctrl+Shift+F11'", 'the card names it');
    }],
    ['you card hides after End: the end, Review fills the Talk box, the run folder, the mark key off', async (p, out) => {
      await p.click('#youEnd');
      expect((await p.text('#youEnd')).includes('Click again'), 'the first click arms End game');
      await p.click('#youEnd');
      await p.waitCall((c) => c.path === '/api/end', 'POST /api/end');
      await p.waitFor("document.querySelector('#youCard').dataset.state === 'ended'", 'the card shows the end', 8000);
      expect((await p.text('#youSub')).includes('End pressed'), 'how it ended');
      expect((await p.text('#youRecText')) === 'Recorded', 'Recorded');
      expect(await p.vis('#youEndActs') === 'visible' && await p.vis('#youPlayActs') === 'hidden', 'the end buttons');
      await p.waitCall((c) => c.path === '/host/markkey' && c.body && c.body.on === false, 'POST /host/markkey off');
      await p.shot(join(out, 'you-playing-1600-ended.png'));
      const before = (await p.calls()).length;
      await p.click('#youReview');
      expect((await p.eval("document.querySelector('#talkText').value")) === 'Review my last match', 'the Talk box filled');
      expect(await p.eval("document.activeElement && document.activeElement.id === 'talkText'"), 'the Talk box focused');
      await sleep(400);
      expect(!(await p.calls()).slice(before).some((c) => c.path === '/api/say'), 'not sent');
      await p.click('#youOpen');
      const op = await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'run', 'POST /host/open run');
      expect(op.body.path.endsWith('2026-12-07-004'), 'the run folder path');
      await p.click('#youClose');
      await p.waitFor("document.querySelector('#youCard').hidden", 'the card hides');
      await p.waitFor("document.querySelector('#phTitle').textContent.includes('No game running')", 'the viewer back');
    }],
  ],
  'agent-waiting': [
    ['a permission prompt marks the collapsed panel and opens nothing', async (p, out) => {
      await p.waitFor("!!document.querySelector('#agent-pane').dataset.flag && " +
        "document.querySelector('#agentLamp').dataset.kind === 'wait'", 'the marker on the collapsed panel', 6000);
      expect(!!(await p.eval("document.querySelector('#agent-pane').dataset.collapsed")), 'the panel stayed collapsed');
      expect((await p.text('#agentState')).toLowerCase().includes('permission'), 'the state names the permission');
      expect((await p.eval("getComputedStyle(document.querySelector('#tabClaude')).backgroundColor")) !==
        'rgba(0, 0, 0, 0)', 'the Claude Code tab carries the marker');
      await p.shot(join(out, 'agent-waiting-1600-marker.png'));
      await p.click('#tabClaude');
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed && " +
        "!document.querySelector('#agent-pane').dataset.flag", 'the panel open, the marker gone');
      expect(await p.eval("document.querySelector('#agentLamp').dataset.kind === 'wait'"), 'still waiting once open');
    }],
    ['typing in the pane clears the wait', async (p) => {
      await p.eval("document.querySelector('#term textarea').focus(), true");
      await p.type('1');
      await p.waitFor("document.querySelector('#agentLamp').dataset.kind !== 'wait'", 'the wait cleared');
    }],
  ],
  'engine-failed': [
    ['the banner says why and Restart engine restarts it', async (p) => {
      expect((await p.text('#engine-banner')).toLowerCase().includes('engine exited (code 3)'),
        'the banner names the error');
      await p.click('#engineRestart');
      await p.waitCall((c) => c.path === '/host/engine/restart', 'POST /host/engine/restart');
      await p.waitFor("document.querySelector('#engine-banner').hidden", 'the banner gone', 6000);
      await p.waitFor("document.querySelector('#phTitle').textContent.includes('No game running')", 'the engine back',
        8000);
    }],
  ],
  'theater': [
    ['the actions overlay fades at rest, opens on hover, and stays in full screen without the input', async (p, out) => {
      const op = (n) => `+getComputedStyle(document.querySelectorAll('#feed .act')[${n}]).opacity`;
      const glass = "getComputedStyle(document.querySelector('#feed')).backgroundColor !== 'rgba(0, 0, 0, 0)'";
      expect(await p.eval("document.querySelectorAll('#feed .act').length") >= 4, 'at least four entries to fade');
      await p.hover({x: 4, y: 4});
      await p.waitFor(`${op(0)} === 1 && ${op(1)} === 1 && ${op(2)} < 0.9 && ${op(3)} < ${op(2)}`,
        'the two newest entries at full strength, older ones fading');
      expect(!(await p.eval(glass)), 'no glass behind the list at rest');
      await p.shot(join(out, 'theater-1600-overlay.png'));
      await p.hover('#feed');
      await p.waitFor(`${op(2)} === 1 && ${op(3)} === 1 && ${glass} && ` +
        "getComputedStyle(document.querySelector('#acts')).overflowY === 'auto'", 'every entry on glass, scrolling');
      expect(await p.vis('#actHead') === 'visible', 'the list names itself on hover');
      await p.shot(join(out, 'theater-1600-overlay-hover.png'));
      await p.hover({x: 4, y: 4});
      await p.waitFor(`${op(2)} < 0.9`, 'the list at rest again');
      await p.blur();
      await p.key('f');
      await p.waitFor("!!document.querySelector('#picture').dataset.fullscreen", 'full screen');
      const fs = await p.eval(`(() => { const pic = document.querySelector('#picture').getBoundingClientRect();
        const talk = document.querySelector('#talk'), t = talk.getBoundingClientRect();
        const top = document.elementFromPoint(t.left + t.width / 2, t.top + t.height / 2);
        return {feedIn: document.querySelector('#feed').parentElement.id === 'stage',
          talkIn: document.querySelector('#picture').contains(talk), talkShows: !!top && talk.contains(top),
          fills: pic.width >= innerWidth - 1 && pic.height >= innerHeight - 1}; })()`);
      expect(fs.fills, 'the picture fills the window');
      expect(fs.feedIn, 'the actions stay on the picture in full screen');
      expect(!fs.talkIn && !fs.talkShows, 'no input in full screen');
      await p.shot(join(out, 'theater-1600-fullscreen.png'));
      await p.key('f');
      await p.waitFor("!document.querySelector('#picture').dataset.fullscreen", 'full screen left');
      expect(await p.eval("document.querySelector('#feed').parentElement.id === 'stage'"), 'back in theater, on the picture');
      await p.key('t');
      await p.waitFor("!document.querySelector('#desk').dataset.theater && " +
        "document.querySelector('#feed').parentElement.id === 'side' && !document.querySelector('#feed').dataset.overlay",
        'the default view puts the actions back in the side');
      expect(await p.eval("document.querySelector('#talk').nextElementSibling.id === 'feed'"), 'under Talk to Agent');
      await p.key('t');
      await p.waitFor("document.querySelector('#desk').dataset.theater === '1'", 'theater mode on again');
    }],
    ['leaving theater never widens the page, even before the first fit', async (p) => {
      // the terminal was opened while the pane was hidden; show the pane and measure in the same task, before
      // any animation frame can fit it
      const over = await p.eval("document.querySelector('#theater').click(), " +
        "document.documentElement.scrollWidth - window.innerWidth");
      expect(over <= 0, 'the page scrolls sideways by ' + over + ' px as the pane shows');
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its pane (' + await p.eval(termSize) + ')');
      }
      await p.click('#theater');
      await p.waitFor("document.querySelector('#desk').dataset.theater === '1'", 'theater mode on again');
    }],
    ['the agent chip and the waiting banner, which opens the pane', async (p, out) => {
      await p.waitFor("!document.querySelector('#agentBanner').hidden", 'the waiting banner', 6000);
      await p.shot(join(out, 'theater-1600-waiting.png'));
      await p.click('#agentBannerOpen');
      await p.waitFor("!document.querySelector('#desk').dataset.theater", 'theater mode left');
      expect(await p.vis('#agent-pane') === 'visible', 'the panel is shown');
      // the terminal was made while the pane was hidden: it must fit the pane once it shows
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its pane (' + await p.eval(termSize) + ')');
      }
    }],
  ],
  'first-agent': [
    ['a New battle in theater starts the agent and the banner says to trust the folder', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="battle"]');
      await p.waitFor("document.querySelector('#battleDlg').open && document.querySelectorAll('#plRows tr').length >= 2",
        'the New battle window');
      await p.click('#battleStart');
      const sent = await p.waitCall((c) => c.path === '/api/battle', 'POST /api/battle');
      const ag = sent.body && sent.body.setup && sent.body.setup.agent || {};
      expect(ag.play === 'hybrid' && ag.sight === 'engine',
        'Hybrid with Matrix Vision on sent by default (got ' + JSON.stringify(ag) + ')');
      await p.waitCall((c) => c.path === '/host/agent/start', 'POST /host/agent/start');
      expect(await p.eval("document.querySelector('#desk').dataset.theater === '1'"), 'still in theater mode');
      await p.waitFor(visible('#agentBanner'), 'the banner over the picture');
      await p.waitFor("document.querySelector('#agentBannerTitle').textContent.includes('trust this folder')",
        'the banner names the trust question', 6000);
      const chip = await p.text('#chipText');
      expect(chip.includes('trust') && !chip.includes('idle'), 'the chip names the question (got "' + chip + '")');
      expect((await p.text('#agentBannerMsg')).includes('1. Yes, I trust this folder'), 'the banner says what to choose');
      await p.shot(join(out, 'first-agent-1600-trust.png'));
    }],
    ['the pane says what to choose, and Enter on No ends with a hint', async (p, out) => {
      await p.click('#agentBannerOpen');
      await p.waitFor("!document.querySelector('#desk').dataset.theater", 'theater mode left');
      await p.waitFor(visible('#agentTrust') + " && document.querySelector('#agentTrust').dataset.kind === 'ask'",
        'the trust line in the pane');
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its pane (' + await p.eval(termSize) + ')');
      }
      await p.shot(join(out, 'first-agent-1600-pane.png'));
      await p.eval("document.querySelector('#term textarea').focus(), true");
      await p.key('Enter');
      await p.waitFor("document.querySelector('#agentMsg').textContent.includes('answered No')", 'the hint after No');
      expect(await p.vis('#agentTrust') === 'hidden', 'the trust line is gone once the session ended');
    }],
    ['Start again and 1 trusts the folder', async (p) => {
      await p.click('#headStart');
      await p.waitFor("document.querySelector('#agentTrust').dataset.kind === 'ask'", 'the trust question again');
      await p.eval("document.querySelector('#term textarea').focus(), true");
      await p.key('1');
      await p.waitFor(`(${termText}).includes('Welcome to Claude Code')`, 'the Claude Code banner');
      await p.waitFor("document.querySelector('#agentTrust').hidden", 'the trust line gone');
    }],
  ],
};

// ---- run ------------------------------------------------------------------------------------------
async function launch() {
  const udd = mkdtempSync(join(tmpdir(), 'rvdbg-ui-check-'));
  const proc = spawn(EDGE, ['--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + udd, '--no-first-run',
    '--no-default-browser-check', '--disable-extensions', '--disable-sync', '--disable-background-networking',
    '--mute-audio', '--autoplay-policy=no-user-gesture-required', '--window-size=1600,900', 'about:blank'],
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

async function main() {
  const [base, outArg, ...only] = process.argv.slice(2);
  if (!base || !outArg) {
    console.log('usage: node tests/ui/ui-check.mjs <base url> <out dir> [scenario ...]');
    process.exit(2);
  }
  const out = resolve(outArg);
  mkdirSync(out, {recursive: true});
  const scenarios = only.length ? only : Object.keys(SPEC);
  for (const s of scenarios) if (!SPEC[s]) { console.log('unknown scenario ' + s); process.exit(2); }
  const {cdp, proc, udd} = await launch();
  const failures = [];
  let passed = 0, total = 0;
  try {
    const {targetId} = await cdp.send('Target.createTarget', {url: 'about:blank'});
    const {sessionId} = await cdp.send('Target.attachToTarget', {targetId, flatten: true});
    const page = new Page(cdp, sessionId, new URL(base).origin);
    for (const m of ['Page.enable', 'Runtime.enable', 'Log.enable']) await page.send(m);
    for (const scenario of scenarios) {
      for (const [w, h] of SIZES) {
        const tag = scenario + ' ' + w;
        const problems = [];
        page.errors = [];
        await page.size(w, h);
        await page.goto(base + '/?scenario=' + scenario);
        try {
          await page.waitFor("document.body && document.body.dataset.ready === '1'", 'data-ready', 15000);
        } catch (e) { problems.push(e.message); }
        await sleep(900);
        if (SPEC[scenario].settle) {
          try { await page.waitFor(SPEC[scenario].settle, 'the scenario to settle', 6000); } catch (e) {
            problems.push(e.message);
          }
        }
        try { await page.waitFor(termFits, 'the terminal to fit its pane', 4000); } catch {
          problems.push('the terminal does not fit its pane (' + await page.eval(termSize) + ')');
        }
        for (const sel of REGIONS) if ((await page.vis(sel)) === 'missing') problems.push(sel + ' is missing');
        for (const sel of SPEC[scenario].visible) {
          const v = await page.vis(sel);
          if (v !== 'visible') problems.push(sel + ' should be visible (' + v + ')');
        }
        for (const sel of SPEC[scenario].hidden) {
          const v = await page.vis(sel);
          if (v === 'visible') problems.push(sel + ' should be hidden');
        }
        if (SPEC[scenario].layout) {
          const bad = await page.eval(LAYOUT[SPEC[scenario].layout]);
          if (bad) problems.push(bad);
        }
        const over = await page.eval('document.documentElement.scrollWidth - window.innerWidth');
        if (over > 0) problems.push('the page scrolls sideways by ' + over + ' px');
        await page.shot(join(out, scenario + '-' + w + '.png'));
        total++;
        if (problems.length) failures.push([tag + ' regions', problems]); else passed++;
        if (w === SIZES[0][0]) {
          for (const [name, fn] of CHECKS[scenario] || []) {
            total++;
            try { await fn(page, out); passed++; console.log('  ok    ' + scenario + ': ' + name); } catch (e) {
              failures.push([scenario + ': ' + name, [e.message]]);
              console.log('  FAIL  ' + scenario + ': ' + name + ': ' + e.message);
            }
          }
        }
        await sleep(300);
        total++;
        if (page.errors.length) failures.push([tag + ' console', page.errors.slice(0, 8)]); else passed++;
        console.log((problems.length || page.errors.length ? 'FAIL  ' : 'ok    ') + tag +
          (problems.length ? '  ' + problems.join('; ') : '') +
          (page.errors.length ? '  console: ' + page.errors.slice(0, 3).join(' | ') : ''));
      }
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
  console.log('\n' + passed + '/' + total + ' passing' + (failures.length ? ', ' + failures.length + ' failing:' : ''));
  for (const [what, why] of failures) console.log('  ' + what + ': ' + why.join('; '));
  process.exit(failures.length ? 1 : 0);
}

main().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
