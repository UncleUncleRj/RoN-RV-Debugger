// The behaviour checks of scenario first-agent (?scenario=first-agent of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {expect, termFits, termSize, termText, visible} from '../lib/probes.mjs';

export default [
    ['a New battle in theater starts the agent and the banner says to trust the folder', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="battle"]');
      await p.waitFor("document.querySelector('#battleDlg').open && document.querySelectorAll('#plRows tr').length >= 2",
        'the New battle window');
      await p.click('#battleStart');
      const sent = await p.waitCall((c) => c.path === '/api/battle', 'POST /api/battle');
      const ag = sent.body && sent.body.setup && sent.body.setup.agent || {};
      expect(ag.play === 'hybrid' && ag.sight === 'engine',
        'Hybrid with Matrix Vision on sent by default (got ' + JSON.stringify(ag) + ')');
      await p.waitCall((c) => c.path === '/host/agent/start', 'POST /host/agent/start');
      expect(await p.eval("document.querySelector('#desk').dataset.theater === '1'"), 'still in theater mode');
      await p.waitFor(visible('#agentBanner'), 'the banner over the picture');
      await p.waitFor("document.querySelector('#agentBannerTitle').textContent.includes('trust this folder')",
        'the banner names the trust question', 6000);
      const chip = await p.text('#chipText');
      expect(chip.includes('trust') && !chip.includes('idle'), 'the chip names the question (got "' + chip + '")');
      expect((await p.text('#agentBannerMsg')).includes('1. Yes, I trust this folder'), 'the banner says what to choose');
      await p.shot(join(out, 'first-agent-1600-trust.png'));
    }],
    ['the pane says what to choose, and Enter on No ends with a hint', async (p, out) => {
      await p.click('#agentBannerOpen');
      await p.waitFor("!document.querySelector('#desk').dataset.theater", 'theater mode left');
      await p.waitFor(visible('#agentTrust') + " && document.querySelector('#agentTrust').dataset.kind === 'ask'",
        'the trust line in the pane');
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its pane (' + await p.eval(termSize) + ')');
      }
      await p.shot(join(out, 'first-agent-1600-pane.png'));
      await p.eval("document.querySelector('#term textarea').focus(), true");
      await p.key('Enter');
      await p.waitFor("document.querySelector('#agentMsg').textContent.includes('answered No')", 'the hint after No');
      expect(await p.visibility('#agentTrust') === 'hidden', 'the trust line is gone once the session ended');
    }],
    ['Start again and 1 trusts the folder', async (p) => {
      await p.click('#headStart');
      await p.waitFor("document.querySelector('#agentTrust').dataset.kind === 'ask'", 'the trust question again');
      await p.eval("document.querySelector('#term textarea').focus(), true");
      await p.key('1');
      await p.waitFor(`(${termText}).includes('Welcome to Claude Code')`, 'the Claude Code banner');
      await p.waitFor("document.querySelector('#agentTrust').hidden", 'the trust line gone');
    }],
];
