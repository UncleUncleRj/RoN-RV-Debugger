// The behaviour checks of scenario setup-problems (?scenario=setup-problems of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {expect, termText} from '../lib/probes.mjs';

export default [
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
];
