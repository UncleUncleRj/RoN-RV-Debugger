// One seat's tile under the picture: the player's colour (a pennant), nation flag, name, team, age, score,
// resources and income, cities, military and the four technology lines; and the nation flags the game's mod
// declares.
import {request} from '../api.js';
import {el, S} from '../viewer-core/state.js';
import {h, isNum, num, setText} from '../viewer-core/format.js';
import {SVGNS} from '../viewer-core/overlay.js';
import {LINES, MAX_TECH, RES, SLOTS, tiles} from '../viewer-core/players.js';

export function buildTile(n) {
  const li = h('li', 'tile');
  li.dataset.empty = '1';
  const head = h('div', 'tile-head');
  // the player's colour: a small pennant hanging from the seat's top edge (an SVG, so white and yellow keep an edge)
  const banner = document.createElementNS(SVGNS, 'svg');
  banner.setAttribute('class', 'tile-banner');
  banner.setAttribute('viewBox', '0 0 10 20');
  banner.setAttribute('aria-hidden', 'true');
  const cloth = document.createElementNS(SVGNS, 'path');
  cloth.setAttribute('d', 'M0.5 0 H9.5 V19.5 L5 15 L0.5 19.5 Z');
  banner.append(cloth);
  banner.style.display = 'none';
  const flag = h('img', 'tile-flag');
  flag.alt = '';
  flag.width = 22; flag.height = 22;
  flag.decoding = 'async';
  flag.hidden = true;
  const seat = h('span', 'tile-seat', String(n + 1));
  seat.title = 'Lobby slot ' + (n + 1);
  const name = h('span', 'tile-name', 'No player');
  const tag = h('span', 'tile-tag');
  tag.hidden = true;
  head.append(flag, seat, name, tag);
  li.append(banner);
  const whoRow = h('p', 'tile-whorow');
  const who = h('span', 'tile-who');
  const team = h('span', 'tile-team');
  whoRow.append(who, team);
  const line = h('p', 'tile-line');
  const age = h('span', 'tile-age');
  const score = h('span', 'tile-score');
  line.append(age, score);
  // multiplayer: the game shows the others' age and score, not their resources, army or research
  const priv = h('p', 'tile-private', 'Resources, army and research are private');
  priv.hidden = true;
  const res = h('dl', 'tile-res');
  const resCells = {};
  for (const [k, label] of RES) {
    // one cell per resource: its name over its stock and income, three cells to a row
    const v = h('dd', 'res-v'), r = h('dd', 'res-r');
    const cell = h('div', 'res-cell');
    cell.append(h('dt', null, label), v, r);
    res.append(cell);
    resCells[k] = [v, r];
  }
  const foot = h('div', 'tile-foot');
  const counts = h('p', 'tile-counts');
  const cities = h('span', 'cnt'), mil = h('span', 'cnt');
  counts.append(cities, mil);
  const techs = h('ul', 'tile-techs');
  techs.setAttribute('aria-label', 'Library');
  const techCells = {};
  for (const [k, label] of LINES) {
    const row = h('li', 'tech');
    row.dataset.line = k;
    const pips = h('span', 'pips');
    pips.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < MAX_TECH; i++) pips.append(h('i'));
    const val = h('span', 'vh');
    row.append(pips, val);
    techs.append(row);
    techCells[k] = {row, pips, val, label};
  }
  foot.append(counts, techs);
  const body = h('div', 'tile-body');
  body.append(whoRow, line, priv, res, foot);
  li.append(head, body);
  li.setAttribute('aria-label', 'Seat ' + (n + 1) + ': no player');
  li.title = 'Seat ' + (n + 1) + ': no player';
  el.tiles.append(li);
  return {n, li, banner, flag, seat, name, tag, who, team, age, score, priv, resCells, cities, mil, techCells};
}

export function fillTile(t, p) {
  if (!p) {
    if (t.li.dataset.empty === '1') return;
    t.li.dataset.empty = '1';
    delete t.li.dataset.you; delete t.li.dataset.defeated; delete t.li.dataset.shared;
    setText(t.name, 'No player');
    t.name.title = '';
    t.tag.hidden = true;
    setBanner(t, null);
    setFlag(t, null, '');
    setText(t.team, '');
    setTitle(t.seat, 'Lobby slot ' + (t.n + 1));
    t.li.setAttribute('aria-label', 'Seat ' + (t.n + 1) + ': no player');
    t.li.title = 'Seat ' + (t.n + 1) + ': no player';
    return;
  }
  delete t.li.dataset.empty;
  t.li.removeAttribute('title');
  const name = p.name || 'Player ' + p.player;
  setText(t.name, name);
  t.name.title = name;
  if (p.you) t.li.dataset.you = '1'; else delete t.li.dataset.you;
  if (p.defeated) t.li.dataset.defeated = '1'; else delete t.li.dataset.defeated;
  t.tag.hidden = !p.defeated;
  setText(t.tag, p.defeated ? 'Defeated' : '');
  // the local player is the agent's seat, or the person's in a game they play themselves
  const mine = (S.status || {}).player === 'you' ? 'You' : 'Agent';
  setText(t.who, [p.nation, p.you ? mine : p.human ? 'human' : 'computer'].filter(Boolean).join(', ')
    .replace(/^./, (c) => c.toUpperCase()));
  const team = teamText(p.team);
  setText(t.team, team);
  setBanner(t, typeof p.colour === 'string' && /^#[0-9a-f]{6}$/i.test(p.colour) ? p.colour : null);
  setFlag(t, flagFor(p), p.nation ? p.nation + ' flag' : '');
  // the seat is the lobby slot; the game's own number (F1-F8, the scripts' player N) is the colour's
  setTitle(t.seat, 'Lobby slot ' + (t.n + 1) + (isNum(p.player) ? '; the game\'s player ' + p.player : ''));
  setText(t.age, (p.age || '–') + ' Age');
  t.age.title = isNum(p.age_index) ? 'Age ' + (p.age_index + 1) + ' of 8' : '';
  setText(t.score, isNum(p.score) ? 'Score ' + num(p.score) : '');
  if (p.shared) t.li.dataset.shared = '1'; else delete t.li.dataset.shared;
  t.priv.hidden = !p.shared;
  for (const [k] of RES) {
    const [v, r] = t.resCells[k];
    const amount = p.treasury ? p.treasury[k] : null, rate = p.rate ? p.rate[k] : null;
    setText(v, num(amount));
    setText(r, isNum(rate) && rate ? (rate > 0 ? '+' : '−') + num(Math.abs(rate)) : '');
    if (isNum(rate) && rate < 0) r.dataset.neg = '1'; else delete r.dataset.neg;
    r.title = isNum(rate) ? 'Income rate ' + num(rate) : '';
  }
  setText(t.cities, isNum(p.cities) ? num(p.cities) + (p.cities === 1 ? ' city' : ' cities') : '– cities');
  setText(t.mil, isNum(p.military) ? num(p.military) + ' military' : '– military');
  t.mil.title = 'Military units: everything but citizens and other civilians, counted as the game counts them';
  for (const [k] of LINES) {
    const c = t.techCells[k], n = p.techs && isNum(p.techs[k]) ? p.techs[k] : 0;
    const pips = c.pips.children;
    for (let i = 0; i < pips.length; i++) pips[i].className = i < n ? 'on' : '';
    const say = c.label + ': ' + n + ' of ' + MAX_TECH + ' technologies';
    setText(c.val, say);
    c.row.title = say;
  }
  t.li.setAttribute('aria-label', 'Seat ' + (t.n + 1) + ', ' + name + (team ? ', ' + team : '') + ', ' +
    (p.age || '') + ' Age' + (p.defeated ? ', defeated' : ''));
}
function teamText(team) {
  return !isNum(team) ? '' : team >= 1 ? 'Team ' + team : 'No team';
}
// the status comes every second: these write only what changed, as setText does, so a tick costs no layout work
function setTitle(e, v) { if (e.title !== v) e.title = v; }
function setBanner(t, colour) {
  if (t.colour === colour) return;
  t.colour = colour;
  if (colour) t.banner.style.color = colour;
  t.banner.style.display = colour ? '' : 'none';
}
function setFlag(t, url, label) {
  if (t.flagUrl !== url) {
    t.flagUrl = url;
    if (url) t.flag.src = url; else t.flag.removeAttribute('src');
    t.flag.hidden = !url;
  }
  setTitle(t.flag, url ? label : '');
}

// Nation flags: the art the game's mod declares (the engine's /api/flags), asked once per game
// A nation's flag is the cell for its index, else the one for its name, so a nation a mod adds brings its own.
const FLAGS = {key: null, tribes: {}, names: {}, asking: false};
function flagFor(p) {
  const byTribe = isNum(p.tribe) ? FLAGS.tribes[p.tribe] : null;
  if (byTribe) return byTribe;
  const name = String(p.nation || '').toLowerCase().replace(/[^a-z0-9]/g, '');
  return (name && FLAGS.names[name]) || null;
}
export function syncFlags(players) {
  const st = S.status || {};
  const mods = ((st.mods || {}).plugins || []).map((x) => x.file).join('|');
  const key = (S.runKey || '') + '#' + mods;
  if (!players || !players.length || FLAGS.asking || key === FLAGS.key) return;
  FLAGS.asking = true;
  request('GET', '/api/flags', undefined, 15000).then((r) => {
    const d = (r && r.ok && r.data) || {};
    FLAGS.tribes = d.tribes || {};
    FLAGS.names = d.names || {};
    FLAGS.key = key;
    for (let i = 0; i < SLOTS; i++) {
      const p = S.roster[i];
      if (p) setFlag(tiles[i], flagFor(p), p.nation ? p.nation + ' flag' : '');
    }
  }).catch(() => { /* no flags this time: the next status asks again */ }).finally(() => { FLAGS.asking = false; });
}
