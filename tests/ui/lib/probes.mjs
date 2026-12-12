// Probes and helpers the checks share: page-side expressions (the Guide's layout, the terminal's text and fit,
// an element's visibility) and expect(), which fails a check with its message.

// the Guide's frames: one per region shown, each frame and its tag inside the window, no two tags overlapping
export const GUIDE_REGIONS = ['toolbar', 'viewer', 'players', 'panel', 'talk', 'actions'];
export const guideLayout = `(() => {
  const inside = (b) => b.left >= -1 && b.top >= -1 && b.right <= innerWidth + 1 && b.bottom <= innerHeight + 1;
  const out = {regions: [], bad: []}, tags = [];
  for (const f of document.querySelectorAll('#guide .guide-frame')) {
    const k = f.dataset.region, b = f.getBoundingClientRect(), t = f.querySelector('.guide-tag').getBoundingClientRect();
    out.regions.push(k);
    if (!inside(b)) out.bad.push(k + ' frame outside the window');
    if (!inside(t)) out.bad.push(k + ' tag outside the window');
    for (const [o, u] of tags) {
      if (t.left < u.right - 1 && u.left < t.right - 1 && t.top < u.bottom - 1 && u.top < t.bottom - 1) {
        out.bad.push(k + ' tag overlaps the ' + o + ' tag');
      }
    }
    tags.push([k, t]);
  }
  const key = document.querySelector('#guide .guide-key').getBoundingClientRect();
  if (!inside(key)) out.bad.push('the key outside the window');
  for (const [o, u] of tags) {
    if (key.left < u.right - 1 && u.left < key.right - 1 && key.top < u.bottom - 1 && u.top < key.bottom - 1) {
      out.bad.push('the key overlaps the ' + o + ' tag');
    }
  }
  return out; })()`;
export async function checkGuide(p) {
  const g = await p.eval(guideLayout);
  for (const k of GUIDE_REGIONS) expect(g.regions.includes(k), 'no frame for ' + k);
  expect(!g.bad.length, g.bad.join('; '));
}

export const termText = "(document.querySelector('#term .xterm-rows') || {}).textContent || ''";
export const said = (id) => `(document.querySelector('#acts [data-msg="${id}"] .said-state') || {}).textContent || ''`;
// the terminal's rendered screen fits inside its pane (true while the pane is hidden or collapsed)
export const termFits = `(() => { const t = document.querySelector('#term'), s = t && t.querySelector('.xterm-screen');
  if (!t || !s) return true;
  const a = t.getBoundingClientRect(), b = s.getBoundingClientRect();
  if (a.width < 60 || a.height < 40) return true;
  return b.width > 0 && b.width <= a.width + 0.5 && b.height <= a.height + 0.5; })()`;
export const termSize = `(() => { const t = document.querySelector('#term'), s = t && t.querySelector('.xterm-screen');
  if (!t || !s) return 'no terminal';
  const a = t.getBoundingClientRect(), b = s.getBoundingClientRect();
  return 'a ' + Math.round(b.width) + ' px screen in a ' + Math.round(a.width) + ' px pane'; })()`;
// the fake world's setup state, changed for a check (POST /__fake/setup)
export const fakeSetup = (o) => "fetch('/__fake/setup', {method: 'POST', headers: {'Content-Type': 'application/json'}, " +
  'body: ' + JSON.stringify(JSON.stringify(o)) + '}).then((r) => r.json())';
// the fake world's RoN: Revived switch state, changed for a check (POST /__fake/revived)
export const fakeRevived = (o) => "fetch('/__fake/revived', {method: 'POST', headers: {'Content-Type': 'application/json'}, " +
  'body: ' + JSON.stringify(JSON.stringify(o)) + '}).then((r) => r.json())';
export const visible = (sel) => `(() => { const e = document.querySelector('${sel}');
  return !!e && e.checkVisibility() && e.getBoundingClientRect().width > 0; })()`;
export function expect(cond, what) { if (!cond) throw new Error(what); }
