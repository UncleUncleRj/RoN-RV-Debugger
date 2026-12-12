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
