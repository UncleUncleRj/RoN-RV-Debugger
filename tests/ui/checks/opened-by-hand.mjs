// The behaviour checks of scenario opened-by-hand (?scenario=opened-by-hand of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {expect} from '../lib/probes.mjs';

export default [
    ['the model question opens on Haiku, the default, above Sonnet and Opus', async (p, out) => {
      await p.waitFor("document.querySelector('#modelDlg').open", 'the model question');
      expect(await p.eval("document.activeElement && document.activeElement.id") === 'modelHaiku', 'Haiku 5.5 has the focus');
      expect(await p.eval("'current' in document.querySelector('#modelHaiku').dataset"), 'Haiku 5.5 is marked current');
      const order = await p.eval(`[...document.querySelectorAll('#modelDlg .model-pick')].map((b) =>
        [b.value, Math.round(b.getBoundingClientRect().top), Math.round(b.getBoundingClientRect().left)])`);
      expect(order.map((o) => o[0]).join() === 'haiku,sonnet,opus', 'Haiku, Sonnet, Opus (got ' + JSON.stringify(order) + ')');
      expect(order[0][1] < order[1][1] && order[1][1] < order[2][1] && new Set(order.map((o) => o[2])).size === 1,
        'one above the other (got ' + JSON.stringify(order) + ')');
      expect((await p.text('#modelHaiku')).includes('Medium token use') && (await p.text('#modelSonnet')).includes('Heavy') &&
        (await p.text('#modelOpus')).includes('Extreme'), 'each names its token use');
      await p.shot(join(out, 'opened-by-hand-1600-model.png'));
    }],
    ['Opus saves its own model and closes the question for this start', async (p) => {
      await p.click('#modelOpus');
      const c = await p.waitCall((x) => x.path === '/host/settings' && x.method === 'PUT', 'PUT /host/settings');
      expect(c.body.agentModel === 'opus', 'agentModel opus (got ' + JSON.stringify(c.body) + ')');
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
