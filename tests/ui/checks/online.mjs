// The behaviour checks of scenario online (?scenario=online of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {expect, visible} from '../lib/probes.mjs';

export default [
    ['RoN: Revived switch online: the goodbye box, sent with Apply & Restart', async (p, out) => {
      await p.waitFor(visible('#revived'), 'the switch shown');
      // the switch is the RoN: Revived pill's tail: one outline, no second "Revived" beside the pill's own name
      await p.waitFor("document.querySelector('#modBtn').dataset.kind === 'revived'", 'the RoN: Revived pill');
      const tail = await p.eval(`(() => { const a = document.querySelector('#modBtn').getBoundingClientRect(),
        b = document.querySelector('#revived').getBoundingClientRect();
        return Math.abs(a.top - b.top) < 1 && Math.abs(a.right - 1 - b.left) < 1.5; })()`);
      expect(tail, 'the switch joined to the right end of the RoN: Revived pill');
      expect(await p.visibility('#revived .rv-name') === 'hidden', 'the pill names it already: no second name');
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
      expect(await p.visibility('#dbgMode .dbg-lock') === 'visible', 'the lock: the debugger only reads');
      expect((await p.text('#dbgBtn')).replace(/\s+/g, ' ').includes('0 problems 0 severe'), 'no problems yet');
      await p.click('#dbgBtn');
      await p.waitFor("!document.querySelector('#dbgPop').hidden", 'the debug card');
      expect(await p.visibility('#dbgLast') === 'hidden' && await p.visibility('#dbgNone') === 'visible',
        'no severe problem yet');
      expect((await p.text('#dbgNone')) === 'No problem so far.' && await p.visibility('#dbgRecent') === 'hidden',
        'no problem: nothing listed');
      expect((await p.text('#dbgPopSub')).includes('only reads the game'), 'the card says why');
      await sleep(250);   // past the card's opening fade
      await p.shot(join(out, 'online-1600-debug.png'));
      // "1 problem 0 severe": the card shows that problem, and that it is not severe
      const fakeDebug = (o) => "fetch('/__fake/debug', {method: 'POST', headers: {'Content-Type': 'application/json'}, " +
        'body: ' + JSON.stringify(JSON.stringify(o)) + '}).then((r) => r.json())';
      await p.eval(fakeDebug({problems: 1, recent: [{at: '02:14', kind: 'plugin', n: 1,
        text: 'RON Revived.log: warning: hotkey F9 is taken'}]}));
      await p.waitFor("document.querySelector('#dbgProblems').textContent === '1'", 'one problem counted');
      expect(await p.eval("document.querySelectorAll('#dbgList li').length") === 1, 'that problem listed');
      expect((await p.text('#dbgRecentL')) === 'The problem', 'its heading');
      expect((await p.text('#dbgList')).includes('hotkey F9 is taken'), 'its text');
      expect((await p.text('#dbgNone')) === 'It is not severe.', 'and that it is not severe');
      expect(await p.visibility('#dbgMore') === 'hidden', 'nothing more to name');
      await p.shot(join(out, 'online-1600-debug-one-problem.png'));
      // an engine that sends only the count: the card names the count and where it is recorded
      await p.eval(fakeDebug({problems: 2, recent: null}));
      await p.waitFor("document.querySelector('#dbgProblems').textContent === '2'", 'two problems counted');
      expect((await p.text('#dbgMore')) === '2 problems are recorded in timeline.txt in the session folder.',
        'the count and where (got "' + await p.text('#dbgMore') + '")');
      expect(await p.visibility('#dbgList') === 'hidden', 'no empty list');
      await p.eval(fakeDebug({problems: 0, recent: []}));
      await p.waitFor("document.querySelector('#dbgProblems').textContent === '0'", 'back to none');
      await p.key('Escape');
    }],
    ['online limits: no Restart, no Start new game, Hybrid on', async (p) => {
      expect(await p.visibility('#restart') === 'hidden', 'Restart game is hidden');
      expect(await p.visibility('#newGame') === 'hidden', 'Start new game is hidden');
      expect(await p.visibility('#kind') === 'visible' &&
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
];
