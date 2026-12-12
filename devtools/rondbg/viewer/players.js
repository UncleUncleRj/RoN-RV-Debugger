// One player's tile under the picture: name, nation, age, score, resources and income, cities, military and the
// four technology lines. Multiplayer shows the others' age and score only.
import {el} from './viewer-core/state.js';
import {h, isNum, num, setText} from './viewer-core/format.js';
import {LINES, MAX_TECH, RES} from './viewer-core/players.js';

export function buildTile(n) {
  const li = h('li', 'tile');
  li.dataset.empty = '1';
  const head = h('div', 'tile-head');
  const name = h('span', 'tile-name', 'N/A');
  const tag = h('span', 'tile-tag');
  tag.hidden = true;
  head.append(name, tag);
  const who = h('p', 'tile-who');
  const age = h('p', 'tile-age');
  const score = h('p', 'tile-score');
  // multiplayer: the game shows the others' age and score, not their resources, army or research
  const priv = h('p', 'tile-private', 'Resources, army and research are private');
  priv.hidden = true;
  const res = h('dl', 'tile-res');
  const resCells = {};
  for (const [k, label] of RES) {
    const v = h('dd', 'res-v'), r = h('dd', 'res-r');
    res.append(h('dt', null, label), v, r);
    resCells[k] = [v, r];
  }
  const counts = h('p', 'tile-counts');
  const cities = h('span', 'cnt'), mil = h('span', 'cnt');
  counts.append(cities, mil);
  const techs = h('ul', 'tile-techs');
  const techCells = {};
  for (const [k, label] of LINES) {
    const row = h('li', 'tech');
    row.dataset.line = k;
    const pips = h('span', 'pips');
    for (let i = 0; i < MAX_TECH; i++) pips.append(h('i'));
    const val = h('span', 'tech-n');
    row.append(h('span', 'tech-l', label), pips, val);
    techs.append(row);
    techCells[k] = {row, pips, val};
  }
  const body = h('div', 'tile-body');
  body.append(who, age, score, priv, res, counts, techs);
  li.append(head, body);
  li.setAttribute('aria-label', 'Player ' + (n + 1) + ': no player');
  el.tiles.append(li);
  return {li, name, tag, who, age, score, priv, resCells, cities, mil, techCells, key: null};
}
export function fillTile(t, p) {
  if (!p) {
    if (t.li.dataset.empty === '1') return;
    t.li.dataset.empty = '1';
    delete t.li.dataset.you; delete t.li.dataset.defeated; delete t.li.dataset.shared;
    setText(t.name, 'N/A');
    t.name.title = '';
    t.tag.hidden = true;
    t.li.setAttribute('aria-label', 'No player in this slot');
    return;
  }
  delete t.li.dataset.empty;
  const name = p.name || 'Player ' + p.player;
  setText(t.name, name);
  t.name.title = name;
  if (p.you) t.li.dataset.you = '1'; else delete t.li.dataset.you;
  if (p.defeated) t.li.dataset.defeated = '1'; else delete t.li.dataset.defeated;
  t.tag.hidden = !p.defeated;
  setText(t.tag, p.defeated ? 'Defeated' : '');
  // the local player is the agent's seat
  const team = !isNum(p.team) ? '' : p.team >= 1 ? 'Team ' + p.team : 'no team';
  setText(t.who, [p.nation, p.you ? 'Agent' : p.human ? 'human' : 'computer', team].filter(Boolean).join(', ')
    .replace(/^./, (c) => c.toUpperCase()));
  setText(t.age, (p.age || '–') + ' Age');
  t.age.title = isNum(p.age_index) ? 'Age ' + (p.age_index + 1) + ' of 8' : '';
  const teamScore = isNum(p.team_score) ? ', team ' + num(p.team_score) : '';
  setText(t.score, isNum(p.score) ? 'Score ' + num(p.score) + teamScore : '');
  t.score.title = teamScore ? "Team score: the average of the team's scores, as the score list shows it" : '';
  if (p.shared) t.li.dataset.shared = '1'; else delete t.li.dataset.shared;
  t.priv.hidden = !p.shared;
  for (const [k] of RES) {
    const [v, r] = t.resCells[k];
    const amount = p.treasury ? p.treasury[k] : null, rate = p.rate ? p.rate[k] : null;
    setText(v, num(amount));
    setText(r, isNum(rate) && rate ? (rate > 0 ? '+' : '−') + num(Math.abs(rate)) : '');
    r.title = isNum(rate) ? 'Income rate ' + num(rate) : '';
  }
  setText(t.cities, isNum(p.cities) ? num(p.cities) + (p.cities === 1 ? ' city' : ' cities') : '– cities');
  setText(t.mil, isNum(p.military) ? num(p.military) + ' military' : '– military');
  t.mil.title = 'Military units: everything but citizens and other civilians, counted as the game counts them';
  for (const [k, label] of LINES) {
    const c = t.techCells[k], n = p.techs && isNum(p.techs[k]) ? p.techs[k] : 0;
    const pips = c.pips.children;
    for (let i = 0; i < pips.length; i++) pips[i].className = i < n ? 'on' : '';
    setText(c.val, String(n));
    c.row.title = label + ': ' + n + ' of ' + MAX_TECH + ' technologies';
  }
  t.li.setAttribute('aria-label', 'Player ' + p.player + ', ' + name + ', ' + (p.age || '') + ' Age' +
    (p.defeated ? ', defeated' : ''));
}
