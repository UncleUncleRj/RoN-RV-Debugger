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
const MAIN = ['#picture', '#players', '#talk', '#feed', '#agent-pane'];
const SPEC = {
  'first-run': {visible: ['#setup', '#agent-pane'], hidden: ['#engine-banner', '#picture', '#talk', '#feed']},
  'setup-problems': {visible: ['#setup', '#agent-pane'], hidden: ['#engine-banner', '#picture', '#talk', '#feed']},
  'ready': {visible: MAIN, hidden: ['#setup', '#engine-banner']},
  'playing': {visible: MAIN, hidden: ['#setup', '#engine-banner']},
  'online': {visible: MAIN, hidden: ['#setup', '#engine-banner']},
  'agent-waiting': {visible: MAIN, hidden: ['#setup', '#engine-banner']},
  'engine-failed': {visible: [...MAIN, '#engine-banner'], hidden: ['#setup']},
  'theater': {visible: ['#picture', '#players', '#talk', '#feed', '#agentChip'], hidden: ['#setup', '#engine-banner',
    '#agent-pane']},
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
  async type(text) { for (const ch of text) await this.key(ch); }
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
    ['New battle starts the game and the agent with it', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="battle"]');
      await p.waitFor("document.querySelector('#battleDlg').open && document.querySelectorAll('#plRows tr').length >= 2",
        'the New battle window with its players');
      await p.shot(join(out, 'ready-1600-battle.png'));
      await p.click('#battleStart');
      await p.waitCall((c) => c.path === '/api/battle', 'POST /api/battle');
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
  ],
  'playing': [
    ['message states come from talk-state', async (p) => {
      await p.waitFor(`(${said(1)}) === 'Answered'`, '#1 Answered');
      await p.waitFor(`(${said(2)}) === 'Read, no answer yet'`, '#2 Read, no answer yet');
      expect((await p.eval(said(3))) !== 'Read, no answer yet', 'a button message never reads "Read, no answer yet"');
    }],
    ['the players strip shows four players', async (p) => {
      expect(await p.eval("document.querySelectorAll('#tiles .tile:not([data-empty])').length") === 4, 'four tiles');
      expect(await p.eval("!!document.querySelector('#tiles .tile[data-you]')"), 'the agent seat is marked');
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
    ['End game takes a second click', async (p) => {
      await p.click('#end');
      expect((await p.text('#end')).includes('Click again'), 'the first click arms End game');
      expect(!(await p.calls()).some((c) => c.path === '/api/end'), 'no request on the first click');
      await p.click('#end');
      await p.waitCall((c) => c.path === '/api/end', 'POST /api/end');
    }],
  ],
  'online': [
    ['online limits: no Restart, no Start new game, LMH on', async (p) => {
      expect(await p.vis('#restart') === 'hidden', 'Restart game is hidden');
      expect(await p.vis('#newGame') === 'hidden', 'Start new game is hidden');
      expect(await p.vis('#online') === 'visible', 'the Online badge is shown');
      expect(await p.eval("document.querySelector('.pm-label[data-mode=\"lmh\"]').getAttribute('aria-pressed')") === 'true',
        'Play-by-LMH is on');
      expect(await p.text('#speedName') === 'Multiplayer', 'the play controls say Multiplayer');
      expect(await p.eval("!!document.querySelector('#tiles .tile[data-shared]')"), 'the other player is private');
    }],
    ['Wire online takes a second click after a warning', async (p) => {
      await p.click('.pm-label[data-mode="wire"]');
      expect((await p.text('#shotmsg')).includes('online game'), 'the warning is shown');
      expect(!(await p.calls()).some((c) => c.path === '/api/playmode'), 'no request on the first click');
      await p.click('.pm-label[data-mode="wire"]');
      await p.waitCall((c) => c.path === '/api/playmode' && c.body && c.body.mode === 'wire', 'POST /api/playmode wire');
    }],
  ],
  'agent-waiting': [
    ['a permission prompt opens the collapsed pane', async (p) => {
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed && " +
        "document.querySelector('#agentLamp').dataset.kind === 'wait'", 'the pane open and waiting', 6000);
      expect((await p.text('#agentState')).toLowerCase().includes('permission'), 'the state names the permission');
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
    ['the agent chip and the waiting banner, which opens the pane', async (p, out) => {
      await p.waitFor("!document.querySelector('#agentBanner').hidden", 'the waiting banner', 6000);
      await p.shot(join(out, 'theater-1600-waiting.png'));
      await p.click('#agentBannerOpen');
      await p.waitFor("!document.querySelector('#desk').dataset.theater", 'theater mode left');
      expect(await p.vis('#agent-pane') === 'visible', 'the pane is shown');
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
        for (const sel of REGIONS) if ((await page.vis(sel)) === 'missing') problems.push(sel + ' is missing');
        for (const sel of SPEC[scenario].visible) {
          const v = await page.vis(sel);
          if (v !== 'visible') problems.push(sel + ' should be visible (' + v + ')');
        }
        for (const sel of SPEC[scenario].hidden) {
          const v = await page.vis(sel);
          if (v === 'visible') problems.push(sel + ' should be hidden');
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
