// The behaviour checks of scenario theater (?scenario=theater of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {expect, termFits, termSize} from '../lib/probes.mjs';

export default [
    ['the actions overlay fades at rest, opens on hover, and stays in full screen without the input', async (p, out) => {
      const op = (n) => `+getComputedStyle(document.querySelectorAll('#feed .act')[${n}]).opacity`;
      const glass = "getComputedStyle(document.querySelector('#feed')).backgroundColor !== 'rgba(0, 0, 0, 0)'";
      expect(await p.eval("document.querySelectorAll('#feed .act').length") >= 4, 'at least four entries to fade');
      await p.hover({x: 4, y: 4});
      await p.waitFor(`${op(0)} === 1 && ${op(1)} === 1 && ${op(2)} < 0.9 && ${op(3)} < ${op(2)}`,
        'the two newest entries at full strength, older ones fading');
      expect(!(await p.eval(glass)), 'no glass behind the list at rest');
      await p.shot(join(out, 'theater-1600-overlay.png'));
      await p.hover('#feed');
      await p.waitFor(`${op(2)} === 1 && ${op(3)} === 1 && ${glass} && ` +
        "getComputedStyle(document.querySelector('#acts')).overflowY === 'auto'", 'every entry on glass, scrolling');
      expect(await p.visibility('#actHead') === 'visible', 'the list names itself on hover');
      await p.shot(join(out, 'theater-1600-overlay-hover.png'));
      await p.hover({x: 4, y: 4});
      await p.waitFor(`${op(2)} < 0.9`, 'the list at rest again');
      await p.blur();
      await p.key('f');
      await p.waitFor("!!document.querySelector('#picture').dataset.fullscreen", 'full screen');
      const fs = await p.eval(`(() => { const pic = document.querySelector('#picture').getBoundingClientRect();
        const talk = document.querySelector('#talk'), t = talk.getBoundingClientRect();
        const top = document.elementFromPoint(t.left + t.width / 2, t.top + t.height / 2);
        return {feedIn: document.querySelector('#feed').parentElement.id === 'stage',
          talkIn: document.querySelector('#picture').contains(talk), talkShows: !!top && talk.contains(top),
          fills: pic.width >= innerWidth - 1 && pic.height >= innerHeight - 1}; })()`);
      expect(fs.fills, 'the picture fills the window');
      expect(fs.feedIn, 'the actions stay on the picture in full screen');
      expect(!fs.talkIn && !fs.talkShows, 'no input in full screen');
      await p.shot(join(out, 'theater-1600-fullscreen.png'));
      await p.key('f');
      await p.waitFor("!document.querySelector('#picture').dataset.fullscreen", 'full screen left');
      expect(await p.eval("document.querySelector('#feed').parentElement.id === 'stage'"), 'back in theater, on the picture');
      await p.key('t');
      await p.waitFor("!document.querySelector('#desk').dataset.theater && " +
        "document.querySelector('#feed').parentElement.id === 'side' && !document.querySelector('#feed').dataset.overlay",
        'the default view puts the actions back in the side');
      expect(await p.eval("document.querySelector('#talk').nextElementSibling.id === 'feed'"), 'under Talk to Agent');
      await p.key('t');
      await p.waitFor("document.querySelector('#desk').dataset.theater === '1'", 'theater mode on again');
    }],
    ['leaving theater never widens the page, even before the first fit', async (p) => {
      // the terminal was opened while the pane was hidden; show the pane and measure in the same task, before
      // any animation frame can fit it
      const over = await p.eval("document.querySelector('#theater').click(), " +
        "document.documentElement.scrollWidth - window.innerWidth");
      expect(over <= 0, 'the page scrolls sideways by ' + over + ' px as the pane shows');
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its pane (' + await p.eval(termSize) + ')');
      }
      await p.click('#theater');
      await p.waitFor("document.querySelector('#desk').dataset.theater === '1'", 'theater mode on again');
    }],
    ['the agent chip and the waiting banner, which opens the pane', async (p, out) => {
      await p.waitFor("!document.querySelector('#agentBanner').hidden", 'the waiting banner', 6000);
      await p.shot(join(out, 'theater-1600-waiting.png'));
      await p.click('#agentBannerOpen');
      await p.waitFor("!document.querySelector('#desk').dataset.theater", 'theater mode left');
      expect(await p.visibility('#agent-pane') === 'visible', 'the panel is shown');
      // the terminal was made while the pane was hidden: it must fit the pane once it shows
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its pane (' + await p.eval(termSize) + ')');
      }
    }],
];
