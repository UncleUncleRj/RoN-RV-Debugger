// The viewer page in a browser (rondbg view) in headless Edge: the app's own interface (ui/) as the engine serves it
// without the program. The server is the real devtools/rondbg/viewer.py over a scripted fake daemon
// (viewer_backend.py), so the routes, the guard, the CSP and the host routes are checked with the page. What the
// interface itself does is checked by ui-check.mjs; here is only what differs in a browser: the parts that need the
// program are gone, everything else is there and works, the choices are kept, and an open tab reloads when the
// page's files change. It exits 1 on a failed check or any console error.
//
//   python -P -E tests\ui\viewer_backend.py --port 5291        (in the background; its control port is 5292)
//   node tests\ui\viewer-check.mjs http://127.0.0.1:5291 build\viewer-check [--control http://127.0.0.1:5292]
import {mkdirSync, rmSync} from 'node:fs';
import {join, resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {launch, Page} from './lib/edge.mjs';
import {LAYOUT} from './lib/screens.mjs';
import {expect, visible} from './lib/probes.mjs';

const SHOWN = ['#bar', '#picture', '#players', '#talk', '#feed', '#agent-pane', '#tabOutput', '#paneMax', '#newBtn',
  '#playmode', '#sightmode', '#settingsBtn', '#guideBtn', '#theater', '#fs', '#shot', '#mute'];
const PROGRAM_ONLY = ['#tabClaude', '#paneBody', '#agentChip', '#agentBanner', '#agentTrust', '#reports', '#setup',
  '#engine-banner', '#updateBtn', '#appUpdate', '#youKey'];
const READY = "document.body && document.body.dataset.ready === '1'";

function parseArgs(argv) {
  const [base, out] = argv;
  if (!base || !out) {
    console.log('usage: node tests/ui/viewer-check.mjs <base url> <out dir> [--control <url>]');
    process.exit(2);
  }
  const at = argv.indexOf('--control');
  const next = new URL(base);
  next.port = String(Number(next.port) + 1);
  return {base: new URL(base).origin, out: resolve(out), control: at > 0 ? argv[at + 1] : next.origin};
}

async function checks(p, out, ctl) {
  const calls = async () => (await ctl('/calls')).calls;
  const shown = async (list, want) => {
    for (const sel of list) {
      const v = await p.visibility(sel);
      expect((v === 'visible') === want, sel + ' should be ' + (want ? 'visible' : 'gone') + ' (' + v + ')');
    }
  };
  return [
    ['the app’s interface without the parts that need the program', async () => {
      expect(await p.eval("document.documentElement.dataset.mode") === 'standalone', 'the page knows it runs alone');
      await p.click('#guideClose');
      await shown(SHOWN.filter((s) => s !== '#players'), true);
      await shown(PROGRAM_ONLY, false);
      expect((await p.text('#phTitle')) === 'No game running', 'no game, and the page says so');
      expect(await p.eval("[...document.fonts].some((f) => f.status === 'loaded')"), 'the interface’s fonts load');
    }],
    ['a match: the picture, the players and the play controls', async () => {
      await ctl('/game', {on: true});
      await p.waitFor(visible('#transport'), 'the play controls');
      await p.waitFor("!document.querySelector('#stage').classList.contains('blank')", 'the picture');
      await p.waitFor("document.querySelectorAll('#tiles > *').length >= 2", 'two players');
      const bad = await p.eval(LAYOUT.main);
      expect(!bad, bad);
      await p.shot(join(out, 'match-1600.png'));
      await p.click('#play');
      await p.waitFor(visible('#play'), 'the play button');
      expect((await calls()).some((c) => c.call === 'viewer_control'), 'Pause reached the engine');
    }],
    ['a message to the agent, its answer and an action in the feed', async () => {
      await p.eval("document.querySelector('#talkText').focus(), true");
      await p.type('hold the bridge');
      await p.key('Enter');
      await p.waitFor("document.querySelector('#feed').textContent.includes('hold the bridge')", 'the message in the feed');
      const say = (await calls()).find((c) => c.args.op === 'say');
      expect(say && say.args.args.text === 'hold the bridge', 'the engine got the message');
      await ctl('/emit', {type: 'message-read', id: 1, read: Date.now() / 1000});
      await ctl('/emit', {type: 'message-answered', ids: [1], answered: Date.now() / 1000});
      await p.waitFor("/Answered/.test(document.querySelector('#feed').textContent)", 'the message marked Answered');
    }],
    ['the panel is the game’s output alone; Ctrl+` opens and closes it', async () => {
      await ctl('/emit', {type: 'log', src: 'game', text: 'a line of debug output', frame: 9000, t: Date.now() / 1000});
      await p.blur();
      await p.chord('`', 2);
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed", 'the panel open');
      await p.waitFor("document.querySelector('#logs').textContent.includes('a line of debug output')", 'the log line');
      await shown(['#output'], true);
      await p.shot(join(out, 'output-1600.png'));
      await p.chord('`', 2);
      await p.waitFor("!!document.querySelector('#agent-pane').dataset.collapsed", 'the panel closed');
    }],
    ['Settings shows only the page’s own choices, and they are kept', async () => {
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      await shown(['#setModel', '#setGameDir', '#setMarkKey', '#setMarkSound', '#setAutoPlay'], false);
      await shown(['#setMuted', '#setTheater', '#setRecording', '[data-open="runs"]', '[data-open="logs"]'], true);
      await p.shot(join(out, 'settings-1600.png'));
      await p.eval("document.querySelector('#setRecording').checked = false");
      await p.eval("document.querySelector('#settingsForm').requestSubmit()");
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings saved');
      await sleep(700);
      const prefs = await p.eval("fetch('/host/prefs').then((r) => r.json())");
      expect(prefs.recordingDefault === false && prefs.guideSeen, 'kept by the engine: ' + JSON.stringify(prefs));
    }],
    ['New battle opens with the game’s choices', async () => {
      await p.click('#newBtn');
      await p.waitFor(visible('#newMenu'), 'the menu');
      await p.click('#newMenu [data-new="battle"]');
      await p.waitFor("document.querySelector('#battleDlg').open && document.querySelectorAll('#plRows > *').length > 1",
        'the battle window with its players');
      await p.shot(join(out, 'battle-1600.png'));
      await p.click('#battleCancel');
    }],
    ['theater mode', async () => {
      await p.click('#theater');
      await sleep(400);
      const bad = await p.eval(LAYOUT.theater);
      expect(!bad, bad);
      await shown(['#agentChip'], false);
      await p.shot(join(out, 'theater-1600.png'));
      await p.click('#theater');
    }],
    ['an open tab reloads when the page’s files change', async () => {
      await p.eval('window.before = 1, true');
      await ctl('/page-version', {value: 'another'});
      await p.waitFor('window.before === undefined && ' + READY, 'the reload', 15000);
      await ctl('/page-version', {value: null});
    }],
    ['a narrow window', async () => {
      await p.size(1100, 720);
      await sleep(500);
      const over = await p.eval('document.documentElement.scrollWidth - window.innerWidth');
      expect(over <= 0, 'the page scrolls sideways by ' + over + ' px');
      await p.shot(join(out, 'match-1100.png'));
    }],
  ];
}

async function main() {
  const {base, out, control} = parseArgs(process.argv.slice(2));
  mkdirSync(out, {recursive: true});
  const ctl = async (path, body) => (await fetch(control + path, body === undefined ? {}
    : {method: 'POST', body: JSON.stringify(body)})).json();
  await ctl('/reset', {});
  const {cdp, proc, profileDir} = await launch();
  const failures = [];
  let total = 0;
  try {
    const {targetId} = await cdp.send('Target.createTarget', {url: 'about:blank'});
    const {sessionId} = await cdp.send('Target.attachToTarget', {targetId, flatten: true});
    const page = new Page(cdp, sessionId, base);
    for (const m of ['Page.enable', 'Runtime.enable', 'Log.enable']) await page.send(m);
    await page.size(1600, 900);
    await page.goto(base + '/');
    await page.waitFor(READY, 'data-ready', 15000);
    await sleep(500);
    for (const [name, fn] of await checks(page, out, ctl)) {
      total++;
      try { await fn(); console.log('  ok    ' + name); } catch (e) {
        failures.push(name + ': ' + e.message);
        console.log('  FAIL  ' + name + ': ' + e.message);
      }
    }
    total++;
    if (page.errors.length) failures.push('console: ' + page.errors.slice(0, 8).join(' | '));
  } finally {
    try { await cdp.send('Browser.close', {}, undefined, 5000); } catch { /* already closing */ }
    cdp.close();
    await sleep(600);
    try { proc.kill(); } catch { /* gone */ }
    for (let i = 0; i < 10; i++) {
      try { rmSync(profileDir, {recursive: true, force: true}); break; } catch { await sleep(300); }
    }
  }
  console.log('\n' + (total - failures.length) + '/' + total + ' passing');
  for (const f of failures) console.log('  ' + f);
  process.exit(failures.length ? 1 : 0);
}

main().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
