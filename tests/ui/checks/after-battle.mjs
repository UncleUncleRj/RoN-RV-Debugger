// The behaviour checks of scenario after-battle (?scenario=after-battle of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {expect} from '../lib/probes.mjs';

export default [
    ['the report: result, reason, chart, players, moments, counts', async (p, out) => {
      expect((await p.text('#afWord')) === 'Defeat', 'the result word');
      expect(await p.eval("document.querySelector('#afSheet').dataset.result") === 'defeat', 'the defeat colour');
      expect((await p.text('#afLength')) === '15:00 played', 'the length');
      expect((await p.text('#afReason')).includes('Musical Chairs at the 15:00 chair'), 'the reason');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-line').length") === 4, 'a line per player');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-end').length") === 4, 'four lines named at their ends');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-out').length") === 2, 'two players out');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-chair').length") === 3, 'the 5:00, 10:00, 15:00 chairs');
      expect((await p.text('#afNote')).includes('every 5 minutes'), 'the chairs explained');
      expect(await p.eval("document.querySelectorAll('#afRows tr').length") === 4, 'four players in the table');
      expect(await p.eval("document.querySelectorAll('#afRows tr[data-out]').length") === 2, 'two marked out');
      expect((await p.text('#afRows tr[data-you] .af-tag')) === 'agent', 'our seat says agent');
      expect(await p.eval("document.querySelectorAll('#afMoments li').length") === 9, 'the moments');
      expect((await p.text('#afSideH')) === 'The agent\u2019s side', 'the side named');
      expect((await p.text('#afProblems')).startsWith('2 problems recorded'), 'the problems');
      await p.shot(join(out, 'after-battle-1600-report.png'));
      // the crosshair and every score at that moment under the pointer
      await p.hover(await p.eval(`(() => { const b = document.querySelector('#afPlot .af-hit').getBoundingClientRect();
        return {x: b.left + b.width * 0.5, y: b.top + b.height / 2}; })()`));
      await p.waitFor("!document.querySelector('#afPlot .af-tip').hidden", 'the tooltip');
      expect(await p.eval("document.querySelectorAll('#afPlot .af-tip-r').length") === 4, 'a tooltip row per player');
      await p.shot(join(out, 'after-battle-1600-hover.png'));
      await p.eval("document.querySelector('.af-rules').open = true, document.querySelector('#after').scrollTop = 1e6, true");
      await p.shot(join(out, 'after-battle-1600-lower.png'));
    }],
    ['Open session folder, then Close puts it away for good', async (p) => {
      await p.click('#afOpen');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'run' &&
        String(c.body.path).endsWith('2026-12-10-004'), 'POST /host/open run');
      await p.click('#afClose');
      await p.waitFor("document.querySelector('#after').hidden", 'the sheet closed');
      expect(await p.eval("sessionStorage.getItem('rvdbg.afterClosed')") === '2026-12-10-004#1', 'remembered as closed');
      await p.eval("sessionStorage.removeItem('rvdbg.afterClosed'), true");   // the next load shows it again
    }],
];
