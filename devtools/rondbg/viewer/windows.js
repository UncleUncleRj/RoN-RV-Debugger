// New battle and New Conquer the World, the standalone page's parts: the game's setup lists, the setup last
// started (kept between visits), the players table, and starting the battle or the campaign.
import {el} from './viewer-core/state.js';
import {h, isNum, setText} from './viewer-core/format.js';
import {getJson, post} from './viewer-core/requests.js';
import {battle, closeDialog, ctwNation, dlgMsg, freshSetup, option, renderRules, runningNote} from
  './viewer-core/setup-windows.js';
import {renderTransport, setSpeedNames, speedNames} from './viewer-core/transport.js';
import {say} from './controls.js';
import {BATTLE_KEY, NATION_KEY, store, stored} from './storage.js';

export async function battleCatalog(force) {
  if (battle.cat && !force) return battle.cat;
  const d = await getJson('api/battle-options');
  if (!d || d.error || !d.lists) throw new Error(d && d.error || 'no setup lists');
  battle.cat = d;
  setSpeedNames((d.lists.gamespeeds || speedNames).slice(0, 4));
  renderTransport();
  return d;
}
export function savedSetup(cat) {
  // the last setup the person started, with any value the game no longer offers put back to its default
  let s = null;
  try { s = JSON.parse(stored(BATTLE_KEY) || 'null'); } catch (_) { s = null; }
  if (!s || !Array.isArray(s.players) || !s.players.length) return freshSetup(cat);
  const out = freshSetup(cat);
  for (const [k, v] of Object.entries(s.options || {})) if ((cat.lists[k] || []).includes(v)) out.options[k] = v;
  const hcs = cat.lists['PLAYER#_HANDICAP'] || ['Standard'];
  out.players = s.players.slice(0, cat.max_players).map((p, i) => ({
    tribe: cat.nations.includes(p.tribe) ? p.tribe : 'Random',
    who: isNum(p.who) && p.who >= 0 && p.who < cat.colours ? p.who : i,
    handicap: hcs.includes(p.handicap) ? p.handicap : hcs[0],
    name: i === 0 ? (p.name || cat.agent_name) : null}));
  const used = new Set();
  for (const p of out.players) {               // one colour each
    if (used.has(p.who)) p.who = [...Array(cat.colours).keys()].find((c) => !used.has(c));
    used.add(p.who);
  }
  out.seed = /^\d+$/.test(String(s.seed || '')) ? String(s.seed) : '';
  return out;
}
function renderPlayers() {
  const cat = battle.cat, st = battle.setup;
  const hcs = cat.lists['PLAYER#_HANDICAP'] || ['Standard'];
  const rows = st.players.map((p, i) => {
    const tr = h('tr', i === 0 ? 'pl-agent' : null);
    const n = h('th', 'pl-n', String(i + 1));
    n.scope = 'row';
    const nameCell = h('td', 'pl-name');
    if (i === 0) {
      const inp = h('input', 'pl-input');
      inp.type = 'text'; inp.maxLength = 30; inp.value = p.name || cat.agent_name; inp.spellcheck = false;
      inp.setAttribute('aria-label', 'Player 1 name');
      inp.addEventListener('input', () => { p.name = inp.value; });
      nameCell.append(inp, h('span', 'pl-tag', 'Agent'));
    } else {
      nameCell.append(h('span', 'pl-cpu', 'Computer'));
    }
    const nation = h('select', 'pl-sel');
    nation.setAttribute('aria-label', 'Player ' + (i + 1) + ' nation');
    for (const nm of cat.nations) nation.append(option(nm, nm, nm === p.tribe));
    nation.addEventListener('change', () => { p.tribe = nation.value; });
    const colour = h('select', 'pl-sel pl-colour');
    colour.setAttribute('aria-label', 'Player ' + (i + 1) + ' colour');
    for (let c = 0; c < cat.colours; c++) colour.append(option(String(c), String(c + 1), c === p.who));
    colour.dataset.c = String(p.who);
    colour.addEventListener('change', () => {
      const want = Number(colour.value), other = st.players.find((q) => q !== p && q.who === want);
      if (other) other.who = p.who;           // the game gives each player a colour of its own: swap
      p.who = want;
      renderPlayers();
    });
    const hc = h('select', 'pl-sel');
    hc.setAttribute('aria-label', 'Player ' + (i + 1) + ' handicap');
    for (const v of hcs) hc.append(option(v, v, v === p.handicap));
    hc.addEventListener('change', () => { p.handicap = hc.value; });
    const del = h('td', 'pl-del');
    if (i > 0) {
      const x = h('button', 'pl-x');
      x.type = 'button';
      x.setAttribute('aria-label', 'Remove player ' + (i + 1));
      x.title = 'Remove this player';
      x.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>';
      x.addEventListener('click', () => { st.players.splice(i, 1); renderPlayers(); el.plAdd.focus(); });
      del.append(x);
    }
    const tdN = h('td'); tdN.append(nation);
    const tdC = h('td'); tdC.append(colour);
    const tdH = h('td'); tdH.append(hc);
    tr.append(n, nameCell, tdN, tdC, tdH, del);
    return tr;
  });
  el.plRows.replaceChildren(...rows);
  const n = st.players.length;
  setText(el.plCount, n === 1 ? 'the agent alone, no opponent' : n + ' players');
  el.plAdd.disabled = n >= cat.max_players;
}
export function renderBattle() {
  renderPlayers();
  renderRules();
  dlgMsg(el.battleMsg, runningNote());
  el.battleStart.disabled = battle.busy;
}

let ctwBusy = false;

export function initWindows() {
  el.plAdd.addEventListener('click', () => {
    const cat = battle.cat, st = battle.setup;
    if (!cat || st.players.length >= cat.max_players) return;
    const used = new Set(st.players.map((p) => p.who));
    st.players.push({tribe: 'Random', who: [...Array(cat.colours).keys()].find((c) => !used.has(c)),
      handicap: (cat.lists['PLAYER#_HANDICAP'] || ['Standard'])[0], name: null});
    renderPlayers();
  });
  el.battleReset.addEventListener('click', async () => {
    try {
      const cat = await battleCatalog(true);
      battle.setup = freshSetup(cat);
      renderBattle();
      dlgMsg(el.battleMsg, 'Back to the settings in autostart.ini.');
    } catch (e) {
      dlgMsg(el.battleMsg, 'Not reset: ' + (e && e.message || e), 'err');
    }
  });
  el.battleForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (battle.busy || !battle.cat) return;
    const st = battle.setup;
    if (st.seed && !/^\d+$/.test(st.seed)) { dlgMsg(el.battleMsg, 'The map seed must be a whole number, or empty.', 'err'); return; }
    const setup = {options: st.options, players: st.players.map((p, i) => ({tribe: p.tribe, who: p.who,
      handicap: p.handicap, name: i === 0 ? p.name : undefined})), seed: st.seed || null};
    battle.busy = true; el.battleStart.disabled = true;
    dlgMsg(el.battleMsg, 'Starting…');
    try {
      const r = await post('api/battle', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({setup})}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
      if (d.error) { dlgMsg(el.battleMsg, 'Not started: ' + d.error, 'err'); return; }
      store(BATTLE_KEY, JSON.stringify(st));
      closeDialog(el.battleDlg);
      say('Starting a new battle. It takes about 20 s; the agent has been told.', 'busy');
    } catch (err) {
      dlgMsg(el.battleMsg, 'Not started: rondbg did not answer (' + (err && err.message || err) + ')', 'err');
    } finally {
      battle.busy = false; el.battleStart.disabled = false;
    }
  });
  el.ctwForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (ctwBusy) return;
    ctwBusy = true; el.ctwStart.disabled = true;
    dlgMsg(el.ctwMsg, 'Starting…');
    try {
      const r = await post('api/ctw', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({nation: ctwNation})}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
      if (d.error) { dlgMsg(el.ctwMsg, 'Not started: ' + d.error, 'err'); return; }
      store(NATION_KEY, ctwNation);
      closeDialog(el.ctwDlg);
      say('Starting a new Conquer the World campaign as ' + (ctwNation === 'Random' ? 'a random nation'
        : 'the ' + ctwNation) + '. It takes about 12 s; the agent has been told.', 'busy');
    } catch (err) {
      dlgMsg(el.ctwMsg, 'Not started: rondbg did not answer (' + (err && err.message || err) + ')', 'err');
    } finally {
      ctwBusy = false; el.ctwStart.disabled = false;
    }
  });
}
