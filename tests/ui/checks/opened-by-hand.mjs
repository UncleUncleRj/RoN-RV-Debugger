// The behaviour checks of scenario opened-by-hand (?scenario=opened-by-hand of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {expect} from '../lib/probes.mjs';

export default [
    ['the model question opens on Opus, the default', async (p, out) => {
      await p.waitFor("document.querySelector('#modelDlg').open", 'the model question');
      expect(await p.eval("document.activeElement && document.activeElement.id") === 'modelOpus', 'Opus 5.5 has the focus');
      expect(await p.eval("'current' in document.querySelector('#modelOpus').dataset"), 'Opus 5.5 is marked current');
      expect((await p.text('#modelDlg')).includes('Haiku 5.5'), 'Haiku 5.5 is offered');
      await p.shot(join(out, 'opened-by-hand-1600-model.png'));
    }],
    ['Haiku saves the setting and closes the question for this start', async (p) => {
      await p.click('#modelHaiku');
      const c = await p.waitCall((x) => x.path === '/host/settings' && x.method === 'PUT', 'PUT /host/settings');
      expect(c.body.agentModel === 'haiku', 'agentModel haiku (got ' + JSON.stringify(c.body) + ')');
      await p.waitCall((x) => x.path === '/host/model-asked', 'POST /host/model-asked');
      await p.waitFor("!document.querySelector('#modelDlg').open", 'the question closed');
    }],
    ['Update available names the version and opens the release page', async (p, out) => {
      expect(await p.visibility('#updateBtn') === 'visible', 'the update button shows');
      expect((await p.text('#updateBtn')).includes('1.0.1'), 'it names 1.0.1');
      await p.shot(join(out, 'opened-by-hand-1600-update.png'));
      await p.click('#updateBtn');
      await p.waitCall((x) => x.path === '/host/open' && x.body && x.body.what === 'update', 'POST /host/open update');
      await p.waitFor("document.querySelector('#shotmsg').textContent.includes('release page')", 'the message says so');
    }],
];
