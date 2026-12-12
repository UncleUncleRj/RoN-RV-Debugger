// The behaviour checks of scenario first-run (?scenario=first-run of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {expect, fakeSetup} from '../lib/probes.mjs';

export default [
    ['the game check runs by itself and shows the folder', async (p) => {
      await p.waitCall((c) => c.path === '/host/setup/game', 'POST /host/setup/game');
      await p.waitFor("document.querySelector('#stepGame').dataset.state === 'done'", 'step 1 done');
      expect((await p.text('#stepGame')).includes('Rise of Nations'), 'step 1 names the game folder');
    }],
    ['the agent pane waits for the setup and offers no Start', async (p) => {
      expect(await p.visibility('#paneSetup') === 'visible', 'the setup note is shown in the pane');
      expect(await p.visibility('#agentStart') !== 'visible', 'Start agent is not offered during the setup');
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
    ['Open asks before it ends a running game, and Keep playing keeps it', async (p, out) => {
      await p.eval(fakeSetup({game_running: true}));
      await p.waitFor("!document.querySelector('#setupFinish').disabled", 'Open enabled');
      await p.click('#setupFinish');
      await p.waitFor("!!document.querySelector('#setupEndGame')", 'the end-the-game question');
      expect((await p.text('#stepDone')).includes('A game is running'), 'the question names the running game');
      await p.eval("document.querySelector('#stepDone').scrollIntoView({block: 'center'})");
      await p.shot(join(out, 'first-run-1600-ask-end.png'));
      await p.click('#setupKeepGame');
      await p.waitFor("!!document.querySelector('#setupFinish') && !document.querySelector('#setupEndGame')",
        'Keep playing puts Open back');
      expect(await p.eval("document.body.dataset.screen") !== 'main', 'still on the setup screen');
    }],
    ['Open finishes the setup and starts the engine', async (p, out) => {
      await p.waitFor("!document.querySelector('#setupFinish').disabled", 'Open enabled');
      await p.click('#setupFinish');
      await p.waitFor("!!document.querySelector('#setupEndGame')", 'the question again');
      await p.click('#setupEndGame');
      await p.waitCall((c) => c.path === '/host/setup/finish' && c.body && c.body.end_game === true,
        'POST /host/setup/finish with end_game');
      // the browser logs each 409 the question came with: expected here, not a page error
      p.errors = p.errors.filter((e) => !(e.includes('409 (Conflict)') && e.includes('/host/setup/finish')));
      await p.waitFor("document.body.dataset.screen === 'main'", 'the main screen');
      await p.waitFor("document.querySelector('#phTitle').textContent.includes('No game running')",
        'the engine running with no game', 8000);
      expect(!!(await p.eval("document.querySelector('#agent-pane').dataset.collapsed")),
        'the panel starts collapsed on the game screen');
      expect((await p.text('#agentState')) === 'Not started', 'the collapsed panel says Not started');
      await p.click('#tabClaude');
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed", 'the tab opens the panel');
      expect(await p.visibility('#agentStart') === 'visible', 'the pane offers Start after the setup');
      await p.shot(join(out, 'first-run-1600-finished.png'));
    }],
];
