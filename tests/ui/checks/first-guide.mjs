// The behaviour checks of scenario first-guide (?scenario=first-guide of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {checkGuide, expect} from '../lib/probes.mjs';

export default [
    ['the Guide shows by itself the first time, with a frame per region, and Got it keeps it closed', async (p) => {
      await checkGuide(p);
      expect(await p.eval("document.activeElement && document.activeElement.id === 'guideClose'"),
        'Got it has the focus');
      await p.click('#guideClose');
      await p.waitFor("document.querySelector('#guide').hidden", 'the guide closed');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.guideSeen === true,
        'PUT /host/prefs guideSeen');
    }],
];
