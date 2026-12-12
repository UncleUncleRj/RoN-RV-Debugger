// The after-battle report: an automation match's end screen
// With -automation the game quits the moment a match is won or lost, so the picture just stops. The engine's
// Recorder writes aftermatch.json and aftermatch.txt in the session folder and sends the report as the 'aftermatch'
// event (devtools/rondbg/aftermatch.py, docs/aftermatch.md; /api/aftermatch on a reconnect). This sheet over the
// picture's place shows it: the result and why, every player's score over time, the players at the end, the
// moments and our side's counts. It stays until Close (or Esc) or the next game; a report once closed (its
// session and match) does not come back.
import {el, S, FPS, $} from '../viewer-core/state.js';
import {gameTime, h, isNum, num, setText} from '../viewer-core/format.js';
import {api} from '../viewer-core/requests.js';
import {SVGNS} from '../viewer-core/overlay.js';
import {openIn} from './you-play.js';

const AF = {rep: null, drawn: '', ro: null, frame: 0};
const AF_WORD = {victory: 'Victory', defeat: 'Defeat', ended: 'Ended', crash: 'The game crashed', over: 'Match over'};
const AF_COUNTS = [['trained', 'Units trained'], ['built', 'Buildings finished'], ['researched', 'Research done'],
  ['killed', 'Enemy units killed'], ['destroyed', 'Enemy buildings destroyed'], ['cities_taken', 'Cities captured'],
  ['units_lost', 'Units lost'], ['buildings_lost', 'Buildings lost'], ['cities_lost', 'Cities lost'],
  ['attacks', 'Times under attack'], ['captured', 'Units captured or converted']];
const AF_H = 232, AF_LABELS = 4;
// the report's elements, found at init
let afEl = null;
const afBase = (p) => String(p || '').split(/[\\/]/).filter(Boolean).pop() || '';
const afKey = (r) => afBase(r.run) + '#' + String(isNum(r.match) ? r.match : 1);
const afColour = (c) => typeof c === 'string' && /^#[0-9a-f]{6}$/i.test(c) ? c : '#a39883';
const afName = (p) => String(p && p.name || (p && isNum(p.player) ? 'Player ' + p.player : 'A player'));
function afClosed(r) {
  try { return sessionStorage.getItem('rvdbg.afterClosed') === afKey(r); } catch (_) { return false; }
}
export function onAfter(r) {
  if (!r || typeof r !== 'object' || !r.automation || !r.result || afClosed(r)) return;
  // a replayed or late report of an earlier game never covers the next one
  if (S.game && S.game.run && afBase(S.game.run) !== afBase(r.run)) return;
  if (S.game && S.game.playing && isNum(S.game.frame) && isNum(r.end) && S.game.frame + FPS < r.end) return;
  const fresh = !AF.rep || afKey(AF.rep) !== afKey(r);
  AF.rep = r;
  renderAfter(r, fresh);
  afEl.after.hidden = false;
  el.screen.dataset.after = '1';
  if (!AF.ro && 'ResizeObserver' in window) {
    AF.ro = new ResizeObserver(() => {
      cancelAnimationFrame(AF.frame);
      AF.frame = requestAnimationFrame(() => { if (AF.rep && !afEl.after.hidden) afChart(AF.rep, false); });
    });
    AF.ro.observe(afEl.plot);
  }
}
function hideAfter(closed) {
  if (closed && AF.rep) { try { sessionStorage.setItem('rvdbg.afterClosed', afKey(AF.rep)); } catch (_) { /* kept until the next game */ } }
  AF.rep = null;
  afEl.after.hidden = true;
  delete el.screen.dataset.after;
}
// the next game (another session, or a new match of this one) puts the sheet away
export function afterOnStatus(g) {
  if (!AF.rep || !g) return;
  if ((g.run && afBase(g.run) !== afBase(AF.rep.run)) ||
      (g.playing && isNum(g.frame) && isNum(AF.rep.end) && g.frame + FPS < AF.rep.end)) hideAfter(false);
}
export async function afterFetch() {
  try {
    const r = await fetch(api('api/aftermatch'), {cache: 'no-store'});
    if (r.ok) onAfter(await r.json());
  } catch (_) { /* the event brings the next one */ }
}

function renderAfter(r, fresh) {
  const result = AF_WORD[r.result] ? r.result : 'over';
  afEl.sheet.dataset.result = result;
  setText(afEl.word, AF_WORD[result]);
  setText(afEl.length, r.length ? r.length + ' played' : '');
  setText(afEl.reason, String(r.reason || ''));
  setText(afEl.setup, String(r.setup || ''));
  afEl.setup.hidden = !r.setup;
  const players = (Array.isArray(r.players) ? r.players : []).filter((p) => p && typeof p === 'object');
  afChart(r, fresh);
  const order = players.slice().sort((a, b) => (isNum(b.score) ? b.score : -1) - (isNum(a.score) ? a.score : -1));
  afEl.rows.replaceChildren(...order.map((p) => afRow(p, r.player)));
  const moments = (Array.isArray(r.moments) ? r.moments : []).filter((m) => m && m.text);
  afEl.moments.replaceChildren(...(moments.length ? moments.map((m) => {
    const li = h('li');
    li.dataset.kind = String(m.kind || '');
    li.append(h('span', 'af-at', gameTime(m.frame)), h('span', 'af-what', String(m.text)));
    return li;
  }) : [h('li', 'af-none', 'No moments were noted in this match.')]));
  setText(afEl.sideH, r.player === 'you' ? 'Your side' : 'The agent\u2019s side');
  const c = r.counts || {};
  afEl.counts.replaceChildren(...AF_COUNTS.map(([k, label]) => {
    const v = isNum(c[k]) ? c[k] : 0;
    const box = h('div', 'af-count');
    if (!v) box.dataset.zero = '1';
    box.append(h('dt', null, label), h('dd', null, num(v)));
    return box;
  }));
  const pr = r.problems || {};
  const total = isNum(pr.total) ? pr.total : 0, severe = isNum(pr.severe) ? pr.severe : 0;
  setText(afEl.problems, total
    ? (total === 1 ? '1 problem' : num(total) + ' problems') + ' recorded in this session' +
      (severe ? ', ' + num(severe) + ' severe' : '') + '. Each has its own folder in the session folder.'
    : 'No problems recorded in this session.');
  if (total) afEl.problems.dataset.some = severe ? 'severe' : '1'; else delete afEl.problems.dataset.some;
  const rules = (Array.isArray(r.rules) ? r.rules : []).filter((x) => x && x.label);
  afEl.rules.replaceChildren(...rules.map((x) => {
    const row = h('div');
    row.append(h('dt', null, String(x.label)), h('dd', null, String(x.value == null ? '' : x.value)));
    return row;
  }));
  setText(afEl.file, r.file ? r.file + ' in the session folder' : '');
  afEl.open.disabled = !r.run;
}

function afRow(p, who) {
  const tr = h('tr');
  if (p.you) tr.dataset.you = '1';
  if (isNum(p.out)) tr.dataset.out = '1';
  const cell = h('td', 'af-who');
  const sw = h('span', 'af-sw');
  sw.style.background = afColour(p.colour);
  sw.setAttribute('aria-hidden', 'true');
  const name = h('span', 'af-name', afName(p));
  cell.append(sw, name);
  if (p.you) cell.append(h('span', 'af-tag', who === 'you' ? 'you' : 'agent'));
  if (p.nation) cell.append(h('span', 'af-nation', String(p.nation)));
  tr.append(cell, h('td', null, isNum(p.team) && p.team > 0 ? String(p.team) : '\u2013'),
    h('td', 'n', num(p.score)), h('td', 'n', num(p.peak)), h('td', null, p.age ? String(p.age) : '\u2013'),
    h('td', 'n', num(p.cities)), h('td', 'n', num(p.military)), h('td', 'n', isNum(p.out) ? gameTime(p.out) : '\u2013'));
  return tr;
}

// a player's score at a frame: the last one read at or before it (null before the first)
function afScoreAt(pts, f) {
  let v = null;
  for (const q of pts) { if (q[0] <= f) v = q[1]; else break; }
  return v;
}
function afNice(max) {
  const raw = Math.max(1, max) / 4, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) || 10 * mag;
  return {top: Math.max(step, Math.ceil(max / step) * step), step: Math.max(1, step)};
}
const sv = (tag, attrs) => {
  const e = document.createElementNS(SVGNS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  return e;
};
// Score over time, one 2 px line per player in their colour (the Players strip's), a ring where a player went out,
// dashed lines at the Musical Chairs checks; names at the line ends for up to four players, the table below is the
// legend; a crosshair with every score at that moment under the pointer.
function afChart(r, fresh) {
  const box = afEl.plot;
  const start = isNum(r.start) ? r.start : 0;
  const end = isNum(r.end) && r.end > start ? r.end : start + FPS;
  const series = (Array.isArray(r.players) ? r.players : []).filter((p) => p && typeof p === 'object').map((p) => ({
    p, colour: afColour(p.colour),
    pts: (Array.isArray(p.scores) ? p.scores : []).filter((q) => Array.isArray(q) && isNum(q[0]) && isNum(q[1]))
      .sort((a, b) => a[0] - b[0])})).filter((s) => s.pts.length);
  afEl.note.hidden = true;
  if (!series.length) {
    box.replaceChildren(h('p', 'af-empty', 'No scores were read in this match.'));
    return;
  }
  const W = Math.max(300, Math.round(box.clientWidth || 640)), H = AF_H;
  const named = series.length <= AF_LABELS;
  const pad = {l: 48, r: named ? 112 : 14, t: 12, b: 28};
  const top = Math.max(1, ...series.flatMap((s) => s.pts.map((q) => q[1])));
  const ny = afNice(top);
  const x = (f) => pad.l + (Math.min(Math.max(f, start), end) - start) / (end - start) * (W - pad.l - pad.r);
  const y = (v) => pad.t + (1 - Math.max(0, v) / ny.top) * (H - pad.t - pad.b);
  const svg = sv('svg', {viewBox: `0 0 ${W} ${H}`, class: 'af-svg' + (fresh ? ' af-drawn' : ''), role: 'img',
    'aria-label': 'Score over time for ' + series.length + ' players. The table below lists every final score.'});
  for (let v = 0; v <= ny.top + 1e-9; v += ny.step) {
    const yy = Math.round(y(v)) + 0.5;
    svg.append(sv('line', {x1: pad.l, x2: W - pad.r, y1: yy, y2: yy, class: v ? 'af-grid' : 'af-base'}));
    const t = sv('text', {x: pad.l - 8, y: yy + 4, class: 'af-tick', 'text-anchor': 'end'});
    t.textContent = num(v);
    svg.append(t);
  }
  const FPM = FPS * 60, span = end - start;
  const stepM = [0.5, 1, 2, 5, 10, 15, 20, 30, 60, 120].find((m) => span / (m * FPM) <= 6) || 240;
  for (let f = Math.ceil(start / (stepM * FPM)) * stepM * FPM; f <= end; f += stepM * FPM) {
    const t = sv('text', {x: x(f), y: H - 9, class: 'af-tick', 'text-anchor': 'middle'});
    t.textContent = gameTime(f);
    svg.append(t);
  }
  const chair = isNum(r.chairs) && r.chairs > 0 ? Math.round(r.chairs * FPM) : 0;
  if (chair) {
    let n = 0;
    for (let f = chair; f <= end && n < 60; f += chair, n++) {
      if (f <= start) continue;
      const xx = Math.round(x(f)) + 0.5;
      svg.append(sv('line', {x1: xx, x2: xx, y1: pad.t, y2: H - pad.b, class: 'af-chair'}));
    }
    afEl.note.hidden = false;
    setText(afEl.note, 'Dashed lines: the Musical Chairs checks, every ' +
      (r.chairs === 1 ? 'minute' : num(r.chairs) + ' minutes') + '. At each one the lowest score is out.');
  }
  const lines = sv('g', {class: 'af-lines'});
  for (const s of series) {
    if (s.pts.length === 1) {
      lines.append(sv('circle', {cx: x(s.pts[0][0]), cy: y(s.pts[0][1]), r: 3, fill: s.colour}));
    } else {
      const d = s.pts.map((q, i) => (i ? 'L' : 'M') + x(q[0]).toFixed(1) + ' ' + y(q[1]).toFixed(1)).join(' ');
      lines.append(sv('path', {d, class: 'af-halo'}), sv('path', {d, class: 'af-line', stroke: s.colour, pathLength: 1}));
    }
  }
  for (const s of series) {
    if (!isNum(s.p.out)) continue;
    const v = afScoreAt(s.pts, s.p.out);
    lines.append(sv('circle', {cx: x(s.p.out), cy: y(v == null ? 0 : v), r: 4.5, class: 'af-out', stroke: s.colour}));
  }
  svg.append(lines);
  if (named) {
    const ends = series.map((s) => ({s, yy: y(s.pts[s.pts.length - 1][1])})).sort((a, b) => a.yy - b.yy);
    for (let i = 1; i < ends.length; i++) ends[i].yy = Math.max(ends[i].yy, ends[i - 1].yy + 15);
    const over = ends[ends.length - 1].yy - (H - pad.b);
    if (over > 0) ends.forEach((e) => { e.yy -= over; });
    for (const e of ends) {
      svg.append(sv('line', {x1: W - pad.r + 6, x2: W - pad.r + 16, y1: e.yy, y2: e.yy, stroke: e.s.colour,
        class: 'af-key'}));
      const t = sv('text', {x: W - pad.r + 21, y: e.yy + 4, class: 'af-end'});
      const name = afName(e.s.p);
      t.textContent = name.length > 13 ? name.slice(0, 12) + '\u2026' : name;
      svg.append(t);
    }
  }
  const cross = sv('line', {x1: pad.l, x2: pad.l, y1: pad.t, y2: H - pad.b, class: 'af-cross', visibility: 'hidden'});
  const hit = sv('rect', {x: pad.l, y: 0, width: Math.max(1, W - pad.l - pad.r), height: H, class: 'af-hit'});
  svg.append(cross, hit);
  const tip = h('div', 'af-tip');
  tip.hidden = true;
  box.replaceChildren(svg, tip);
  hit.addEventListener('pointermove', (e) => {
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const px = (e.clientX - rect.left) * (W / rect.width);
    const at = Math.round(start + Math.min(Math.max((px - pad.l) / (W - pad.l - pad.r), 0), 1) * (end - start));
    cross.setAttribute('x1', x(at));
    cross.setAttribute('x2', x(at));
    cross.setAttribute('visibility', 'visible');
    const list = series.map((s) => ({s, v: afScoreAt(s.pts, at)})).filter((o) => o.v != null)
      .sort((a, b) => b.v - a.v);
    tip.replaceChildren(h('p', 'af-tip-t', gameTime(at)), ...list.map((o) => {
      const row = h('p', 'af-tip-r');
      const sw = h('span', 'af-sw');
      sw.style.background = o.s.colour;
      const out = isNum(o.s.p.out) && o.s.p.out <= at;
      row.append(sw, h('span', 'af-tip-n', afName(o.s.p)), h('span', 'af-tip-v', num(o.v) + (out ? ', out' : '')));
      return row;
    }));
    tip.hidden = false;
    const left = x(at) / W * rect.width, tw = tip.offsetWidth;
    tip.style.left = Math.round(left + 14 + tw > rect.width ? Math.max(0, left - 14 - tw) : left + 14) + 'px';
  });
  hit.addEventListener('pointerleave', () => {
    tip.hidden = true;
    cross.setAttribute('visibility', 'hidden');
  });
}

export function initAfterBattle() {
  afEl = {after: $('after'), sheet: $('afSheet'), word: $('afWord'), length: $('afLength'),
    reason: $('afReason'), setup: $('afSetup'), plot: $('afPlot'), note: $('afNote'), rows: $('afRows'),
    moments: $('afMoments'), sideH: $('afSideH'), counts: $('afCounts'), problems: $('afProblems'),
    rules: $('afRules'), open: $('afOpen'), close: $('afClose'), file: $('afFile')};
  afEl.close.addEventListener('click', () => hideAfter(true));
  afEl.open.addEventListener('click', () => { if (AF.rep) openIn('run', AF.rep.run, 'session folder'); });
  afEl.after.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); hideAfter(true); } });
}
