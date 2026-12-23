// The window's UI in headless Edge, driven over raw CDP (Node's built-in WebSocket; no npm packages).
//
// For every scenario of tests/ui/fake_backend.py it loads the page at 1600 and 1100 px wide, waits for
// document.body.dataset.ready == "1", checks the regions, saves <out>/<scenario>-<width>.png, and at 1600 px
// runs the scenario's behaviour checks (which save a few more pictures, such as the setup windows). It exits 1
// on a missing or misplaced region, a failed check, or any console error.
//
//   python -P -E tests\ui\fake_backend.py --port 5290        (in the background)
//   node tests\ui\ui-check.mjs http://127.0.0.1:5290 tests\ui\out [scenario ...]
//
// Edge runs as the window's WebView2 does: sound plays without a click (--autoplay-policy), muted here.
//
// This file is the runner. Each scenario's expected regions are in lib/screens.mjs, its behaviour checks in
// checks/<scenario>.mjs, the shared probes in lib/probes.mjs, and Edge and its CDP driver in lib/edge.mjs.
import {mkdirSync, rmSync} from 'node:fs';
import {join, resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {launch, Page} from './lib/edge.mjs';
import {LAYOUT, REGIONS, SPEC} from './lib/screens.mjs';
import {termFits, termSize} from './lib/probes.mjs';
import firstRun from './checks/first-run.mjs';
import setupProblems from './checks/setup-problems.mjs';
import ready from './checks/ready.mjs';
import firstGuide from './checks/first-guide.mjs';
import playing from './checks/playing.mjs';
import online from './checks/online.mjs';
import afterBattle from './checks/after-battle.mjs';
import youPlaying from './checks/you-playing.mjs';
import agentWaiting from './checks/agent-waiting.mjs';
import engineFailed from './checks/engine-failed.mjs';
import theater from './checks/theater.mjs';
import firstAgent from './checks/first-agent.mjs';
import openedByHand from './checks/opened-by-hand.mjs';
import standing from './checks/standing.mjs';

const SIZES = [[1600, 900], [1100, 800]];

// ---- behaviour checks, run once per scenario at 1600 px (they change the fake world) ------------------
const CHECKS = {
  'first-run': firstRun, 'setup-problems': setupProblems, 'ready': ready, 'first-guide': firstGuide,
  'playing': playing, 'standing': standing, 'online': online, 'after-battle': afterBattle, 'you-playing': youPlaying,
  'agent-waiting': agentWaiting, 'engine-failed': engineFailed, 'theater': theater, 'first-agent': firstAgent,
  'opened-by-hand': openedByHand,
};

// ---- run ------------------------------------------------------------------------------------------
async function main() {
  const [base, outArg, ...only] = process.argv.slice(2);
  if (!base || !outArg) {
    console.log('usage: node tests/ui/ui-check.mjs <base url> <out dir> [scenario ...]');
    process.exit(2);
  }
  const out = resolve(outArg);
  mkdirSync(out, {recursive: true});
  const scenarios = only.length ? only : Object.keys(SPEC);
  for (const s of scenarios) if (!SPEC[s]) { console.log('unknown scenario ' + s); process.exit(2); }
  const {cdp, proc, profileDir} = await launch();
  const failures = [];
  let passed = 0, total = 0;
  try {
    const {targetId} = await cdp.send('Target.createTarget', {url: 'about:blank'});
    const {sessionId} = await cdp.send('Target.attachToTarget', {targetId, flatten: true});
    const page = new Page(cdp, sessionId, new URL(base).origin);
    for (const m of ['Page.enable', 'Runtime.enable', 'Log.enable']) await page.send(m);
    for (const scenario of scenarios) {
      for (const [w, h] of SIZES) {
        const tag = scenario + ' ' + w;
        const problems = [];
        page.errors = [];
        await page.size(w, h);
        await page.goto(base + '/?scenario=' + scenario);
        try {
          await page.waitFor("document.body && document.body.dataset.ready === '1'", 'data-ready', 15000);
        } catch (e) { problems.push(e.message); }
        await sleep(900);
        if (SPEC[scenario].settle) {
          try { await page.waitFor(SPEC[scenario].settle, 'the scenario to settle', 6000); } catch (e) {
            problems.push(e.message);
          }
        }
        try { await page.waitFor(termFits, 'the terminal to fit its pane', 4000); } catch {
          problems.push('the terminal does not fit its pane (' + await page.eval(termSize) + ')');
        }
        for (const sel of REGIONS) if ((await page.visibility(sel)) === 'missing') problems.push(sel + ' is missing');
        for (const sel of SPEC[scenario].visible) {
          const v = await page.visibility(sel);
          if (v !== 'visible') problems.push(sel + ' should be visible (' + v + ')');
        }
        for (const sel of SPEC[scenario].hidden) {
          const v = await page.visibility(sel);
          if (v === 'visible') problems.push(sel + ' should be hidden');
        }
        if (SPEC[scenario].layout) {
          const bad = await page.eval(LAYOUT[SPEC[scenario].layout]);
          if (bad) problems.push(bad);
        }
        const over = await page.eval('document.documentElement.scrollWidth - window.innerWidth');
        if (over > 0) problems.push('the page scrolls sideways by ' + over + ' px');
        await page.shot(join(out, scenario + '-' + w + '.png'));
        total++;
        if (problems.length) failures.push([tag + ' regions', problems]); else passed++;
        if (w === SIZES[0][0]) {
          for (const [name, fn] of CHECKS[scenario] || []) {
            total++;
            try { await fn(page, out); passed++; console.log('  ok    ' + scenario + ': ' + name); } catch (e) {
              failures.push([scenario + ': ' + name, [e.message]]);
              console.log('  FAIL  ' + scenario + ': ' + name + ': ' + e.message);
            }
          }
        }
        await sleep(300);
        total++;
        if (page.errors.length) failures.push([tag + ' console', page.errors.slice(0, 8)]); else passed++;
        console.log((problems.length || page.errors.length ? 'FAIL  ' : 'ok    ') + tag +
          (problems.length ? '  ' + problems.join('; ') : '') +
          (page.errors.length ? '  console: ' + page.errors.slice(0, 3).join(' | ') : ''));
      }
    }
  } finally {
    try { await cdp.send('Browser.close', {}, undefined, 5000); } catch { /* already closing */ }
    cdp.close();
    await sleep(600);
    try { proc.kill(); } catch { /* gone */ }
    for (let i = 0; i < 10; i++) {
      try { rmSync(profileDir, {recursive: true, force: true}); break; } catch { await sleep(300); }
    }
  }
  console.log('\n' + passed + '/' + total + ' passing' + (failures.length ? ', ' + failures.length + ' failing:' : ''));
  for (const [what, why] of failures) console.log('  ' + what + ': ' + why.join('; '));
  process.exit(failures.length ? 1 : 0);
}

main().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
