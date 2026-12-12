// The behaviour checks of scenario engine-failed (?scenario=engine-failed of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {expect} from '../lib/probes.mjs';

export default [
    ['the banner says why and Restart engine restarts it', async (p) => {
      expect((await p.text('#engine-banner')).toLowerCase().includes('engine exited (code 3)'),
        'the banner names the error');
      await p.click('#engineRestart');
      await p.waitCall((c) => c.path === '/host/engine/restart', 'POST /host/engine/restart');
      await p.waitFor("document.querySelector('#engine-banner').hidden", 'the banner gone', 6000);
      await p.waitFor("document.querySelector('#phTitle').textContent.includes('No game running')", 'the engine back',
        8000);
    }],
];
