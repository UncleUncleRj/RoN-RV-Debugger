// The behaviour checks of scenario standing (?scenario=standing of the fake backend): the line above the feed with
// its Hold button, and what the engine sends by itself in the feed. Run once at 1600 px.
import {join} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {expect} from '../lib/probes.mjs';

const fake = (p, path, body) => p.eval(`fetch('/__fake/${path}', {method: 'POST',
  headers: {'Content-Type': 'application/json'}, body: ${JSON.stringify(JSON.stringify(body))}}).then((r) => r.ok)`);
const plan = (p, o) => fake(p, 'plan', {plan: o && Object.assign(
  {rules: 8, orders: 3, held: false, by_person: false, barred: ''}, o)});
const line = async (p) => (await p.text('#standing .standing-text')).replace(/\s+/g, ' ').trim();
const reads = async (p, want) => {
  await p.waitFor(`document.querySelector('#standing .standing-text').textContent.replace(/\\s+/g, ' ').trim() === ${
    JSON.stringify(want)}`, 'the line "' + want + '"');
};
const rows = (p) => p.eval(`[...document.querySelectorAll('#acts .act[data-src="plan"]')]
  .map((li) => li.querySelector('.act-body').textContent.replace(/\\s+/g, ' ').trim())`);
const buttons = (p) => p.eval(`[...document.querySelectorAll('#standing button')].filter((b) => !b.hidden &&
  b.checkVisibility()).map((b) => b.textContent).join(', ')`);
const shot = async (p, out, name) => {
  await p.shot(join(out, 'standing-1600-' + name + '.png'));
  await p.size(944, 561);
  await sleep(500);
  const over = await p.eval('document.documentElement.scrollWidth - window.innerWidth');
  expect(over <= 0, 'no sideways scroll at 944 px (' + over + ')');
  const cut = await p.eval(`(() => { const s = document.querySelector('#standing');
    if (s.hidden) return '';
    const b = s.querySelector('button').getBoundingClientRect(), r = s.getBoundingClientRect();
    return b.right > r.right + 1 || b.bottom > r.bottom + 1 || s.scrollWidth > s.clientWidth + 1
      ? 'the button or the text leaves the line' : ''; })()`);
  expect(!cut, cut);
  await p.shot(join(out, 'standing-944-' + name + '.png'));
  await p.size(1600, 900);
  await sleep(500);
};

export default [
    ['the line reads the counts and stands above the feed; Hold says what it does', async (p, out) => {
      await reads(p, 'Standing orders: 8 rules, 3 orders');
      expect((await p.text('#planHold')) === 'Hold', 'the button reads Hold');
      expect((await p.eval("document.querySelector('#planHold').title")) ===
        'Stops the engine from sending any standing order until you press Go on.', 'its title');
      const above = await p.eval(`(() => document.querySelector('#standing').getBoundingClientRect().bottom <=
        document.querySelector('#acts').getBoundingClientRect().top + 1)()`);
      expect(above, 'the line is above the feed');
      await shot(p, out, 'normal');
    }],
    ['repeats of what the engine sends by itself are one row each (test_feed_merges_repeats)', async (p) => {
      const got = await rows(p);
      expect(got.includes('rule citizens: 4 Citizens'), 'four trainings in one row (got ' + JSON.stringify(got) + ')');
      expect(got.filter((t) => t.startsWith('order 2: build Market')).length === 1 &&
        got.some((t) => t.startsWith('order 2: build Market, refused 30 times') && t.includes('not enough timber')),
        'an order refused every second is one row (got ' + JSON.stringify(got) + ')');
      expect(got.includes('rule farms: build Farm ×2'), 'two farms in one row');
      expect(got.includes('Woke the agent: the order list is empty'), 'the wake and its reason');
    }],
    ['a pressed button is named, and so is the group units join', async (p) => {
      const got = await rows(p);
      for (const want of ['rule trade: sell timber ×2', 'rule trade: upgrade to Phalanx', 'rule army: group army']) {
        expect(got.includes(want), 'a row "' + want + '" (got ' + JSON.stringify(got) + ')');
      }
    }],
    ['Hold turns to Go on, the line says who holds, and the press is in the feed', async (p, out) => {
      await p.click('#planHold');
      const c = await p.waitCall((x) => x.path === '/api/plan', 'POST /api/plan');
      expect(c.body && c.body.hold === true, 'it posts hold: true');
      await reads(p, 'Standing orders: 8 rules, 3 orders Held by you');
      expect(await buttons(p) === 'Go on', 'the button reads Go on');
      await p.waitFor("document.querySelector('#acts').textContent.includes('You pressed Hold')", 'the press in the feed');
      await shot(p, out, 'held-by-you');
      await p.click('#planGo');
      await p.waitCall((x) => x.path === '/api/plan' && x.body && x.body.hold === false, 'POST /api/plan hold false');
      await reads(p, 'Standing orders: 8 rules, 3 orders');
      expect(await buttons(p) === 'Hold', 'the button reads Hold again');
    }],
    ['only the note is read out when it changes, not every count', async (p) => {
      const live = await p.eval(`[...document.querySelectorAll('#standing [aria-live], #standing[aria-live]')]
        .map((e) => e.id).join(' ')`);
      expect(live === 'standingNote', 'aria-live on the note alone (got "' + live + '")');
    }],
    ['theater with nothing in the feed yet: Hold stays on the picture', async (p, out) => {
      await p.blur();
      await p.key('t');
      await p.waitFor("!!document.querySelector('#stage #standing')", 'the feed on the picture');
      await p.eval("window.kept = [...document.querySelectorAll('#acts > li')], document.querySelector('#acts').replaceChildren(), true");
      await sleep(400);
      expect(await p.visibility('#planHold') === 'visible', 'Hold is there with an empty feed');
      await p.shot(join(out, 'standing-1600-theater-empty.png'));
      await plan(p, null);
      await p.waitFor("document.querySelector('#standing').hidden", 'no plan');
      expect(await p.visibility('#feed') === 'hidden', 'and no empty box without a plan');
      await plan(p, {});
      await p.waitFor("!document.querySelector('#standing').hidden", 'the line is back');
      await p.eval("document.querySelector('#acts').append(...window.kept), true");
      await p.key('t');
      await p.waitFor("!document.querySelector('#stage #standing')", 'back to the side');
    }],
    ['the keyboard reaches the button and shows where it is', async (p) => {
      await p.eval("document.querySelector('#talkSend').focus(), true");
      await p.eval("document.querySelector('#planHold').focus({focusVisible: true}), true");
      expect((await p.eval("getComputedStyle(document.querySelector('#planHold')).outlineStyle")) === 'solid',
        'a visible focus ring');
      expect((await p.eval("document.querySelector('#planHold').tabIndex")) === 0, 'in the tab order');
      await p.blur();
    }],
    ['the agent\'s own hold, a barred engine, one and none, and no plan at all', async (p, out) => {
      await plan(p, {held: true});
      await reads(p, 'Standing orders: 8 rules, 3 orders Held by the agent');
      expect(await buttons(p) === 'Hold, Go on', 'the person can make the hold theirs (' + await buttons(p) + ')');
      await shot(p, out, 'held-by-agent');
      await p.eval("document.querySelector('#planHold').focus(), true");
      await p.click('#planHold');
      await reads(p, 'Standing orders: 8 rules, 3 orders Held by you');
      expect(await buttons(p) === 'Go on', 'then only Go on');
      expect((await p.eval('document.activeElement.id')) === 'planGo', 'the keyboard goes to the button left');
      await p.blur();
      await plan(p, {barred: 'you'});
      await reads(p, 'Standing orders: 8 rules, 3 orders Not sent while you play');
      expect((await p.text('#planHold')) === 'Hold', 'Hold still holds');
      await plan(p, {barred: 'lmh', held: true, by_person: true, rules: 25, orders: 140});
      await reads(p, 'Standing orders: 25 rules, 140 orders Held by you, not sent on Play-by-LMH');
      await shot(p, out, 'long');
      await plan(p, {rules: 1, orders: 0});
      await reads(p, 'Standing orders: 1 rule, no orders');
      await plan(p, {rules: 0, orders: 1});
      await reads(p, 'Standing orders: no rules, 1 order');
      await plan(p, null);
      await p.waitFor("document.querySelector('#standing').hidden", 'no plan, no line');
      await shot(p, out, 'absent');
    }],
    ['a later repeat starts its own row, which the next ones join', async (p) => {
      const n = (await rows(p)).length;
      // long after every row above (the page skips events older than its newest: this check is the last)
      const at = 1e10;
      const train = (t, extra) => fake(p, 'action', Object.assign({t: at + t, frame: 9000, source: 'plan',
        op: 'order', args: {verb: 'train', type: 'Citizens', ids: [2000], count: 1, plan: 'rule citizens'},
        result: {}, ms: 3}, extra));
      await train(0);
      await train(5);
      await p.waitFor(`document.querySelector('#acts .act').textContent.includes('rule citizens: 2 Citizens')`,
        'the new row on top counts 2');
      expect((await rows(p)).length === n + 1, 'one new row');
      expect((await p.eval(`document.querySelector('#acts .act .src').textContent`)) === 'engine',
        'marked as the engine\'s');
      await train(100);
      await p.waitFor(`document.querySelectorAll('#acts .act[data-src="plan"]').length === ${n + 2}`,
        'a later repeat is its own row');
      for (const t of [101, 102, 103]) await train(t, {result: {error: 'refused: not enough food'}});
      await p.waitFor(`document.querySelector('#acts .act .act-line').textContent ===
        'rule citizens: Citizens, refused 3 times'`, 'refused trainings are not counted as trained');
      await train(104, {args: {verb: 'train', type: 'Citizens', count: 1, plan: 'rule citizens', plan_match: 'next'}});
      await p.waitFor(`document.querySelectorAll('#acts .act[data-src="plan"]').length === ${n + 4}`,
        'another match starts its own row');
    }],
];
