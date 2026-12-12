// New battle, the window's parts: the game's setup lists, the setup last started (kept in the prefs), the players
// table with teams, the Agent group (Play and Matrix Vision for this battle), Recording, and starting the battle.
import {prefs} from '../api.js';
import {el, S} from '../viewer-core/state.js';
import {h, isNum, setText} from '../viewer-core/format.js';
import {getJson, post} from '../viewer-core/requests.js';
import {battle, closeDialog, dlgMsg, freshSetup, option, renderRules, runningNote} from
  '../viewer-core/setup-windows.js';
import {renderTransport, setSpeedNames, speedNames} from '../viewer-core/transport.js';
import {host} from './host.js';
import {caption} from './switches.js';
import {gameLinesOn, setWho, steamOn} from './new-game.js';
import {grantFront} from './you-play.js';
import {say} from './toolbar.js';

export async function battleCatalog(force) {
  if (battle.cat && !force) return battle.cat;
  battle.loading = true;
  try {
    const d = await getJson('api/battle-options');
    if (!d || d.error || !d.lists) throw new Error(d && d.error || 'no setup lists');
    battle.cat = d;
    setSpeedNames((d.lists.gamespeeds || speedNames).slice(0, 4));
    renderTransport();
    return d;
  } finally {
    battle.loading = false;
  }
}
export function savedSetup(cat) {
  // the last setup the person started, with any value the game no longer offers put back to its default
  const s = prefs.get('battle', null);
  if (!s || typeof s !== 'object' || !Array.isArray(s.players) || !s.players.length) return freshSetup(cat);
  const out = freshSetup(cat);
  for (const [k, v] of Object.entries(s.options || {})) if ((cat.lists[k] || []).includes(v)) out.options[k] = v;
  const hcs = cat.lists['PLAYER#_HANDICAP'] || ['Standard'];
  out.players = s.players.slice(0, cat.max_players).map((p, i) => ({
    tribe: cat.nations.includes(p.tribe) ? p.tribe : 'Random',
    who: isNum(p.who) && p.who >= 0 && p.who < cat.colours ? p.who : i,
    handicap: hcs.includes(p.handicap) ? p.handicap : hcs[0],
    team: TEAM_ALL.includes(String(p.team)) ? String(p.team) : 'Random',
    name: i === 0 ? (p.name || cat.agent_name) : null}));
  const used = new Set();
  for (const p of out.players) {               // one colour each
    if (used.has(p.who)) p.who = [...Array(cat.colours).keys()].find((c) => !used.has(c));
    used.add(p.who);
  }
  out.seed = /^\d+$/.test(String(s.seed || '')) ? String(s.seed) : '';
  return out;
}
// Teams & allies decides the Team column (battle.team_style): 'pick' = a team per player (Random deals them as
// the game's setup screen does), 'fixed' = the game deals them (Barbarians), 'none' = everyone alone: no column
const TEAM_ALL = ['Random', '1', '2', '3', '4', 'None'];
function teamStyle() {
  const ts = (battle.cat.team_styles || {})[battle.setup.options.gamestyles];
  return battle.setup.players.length < 2 || !ts ? {kind: 'none'} : ts;
}
function teamNote(ts) {
  const names = 'Computer players take a leader’s name in the game.';
  if (ts.kind === 'pick') {
    return 'Pick a team for each player. Random lets the game deal teams out, as its own setup screen does' +
      (ts.choices.includes('None') ? '; None leaves a player on no team. ' : '. ') + names;
  }
  if (ts.kind === 'fixed') return battle.setup.options.gamestyles + ' sets the teams: ' +
    (S.who === 'you' ? 'you' : 'the agent') + ' on team ' + ts.fixed.agent + ', the computers on team ' +
    ts.fixed.computers + '. ' + names;
  return (battle.setup.players.length < 2 ? '' : 'Every player plays alone in this style. ') + names;
}
function teamCell(p, i, ts) {
  const td = h('td', 'pl-team');
  if (ts.kind === 'fixed') {
    const t = ts.fixed[i === 0 ? 'agent' : 'computers'];
    const s = h('span', 'pl-teamfix', t);
    s.dataset.team = t;
    s.title = 'Set by ' + battle.setup.options.gamestyles;
    td.append(s);
    return td;
  }
  if (!ts.choices.includes(p.team)) p.team = 'Random';
  const sel = h('select', 'pl-sel pl-teamsel');
  sel.setAttribute('aria-label', 'Player ' + (i + 1) + ' team');
  for (const v of ts.choices) sel.append(option(v, v, v === p.team));
  sel.dataset.team = p.team;
  sel.addEventListener('change', () => { p.team = sel.value; sel.dataset.team = p.team; });
  td.append(sel);
  return td;
}
export function renderPlayers() {
  const cat = battle.cat, st = battle.setup;
  const hcs = cat.lists['PLAYER#_HANDICAP'] || ['Standard'];
  const ts = teamStyle(), withTeam = ts.kind !== 'none';
  el.plTable.classList.toggle('has-team', withTeam);
  el.plTeamHead.hidden = !withTeam;
  setText(el.plNote, teamNote(ts));
  const rows = st.players.map((p, i) => {
    const tr = h('tr', i === 0 ? (S.who === 'you' ? 'pl-you' : 'pl-agent') : null);
    const n = h('th', 'pl-n', String(i + 1));
    n.scope = 'row';
    const nameCell = h('td', 'pl-name');
    if (i === 0 && S.who === 'you') {
      // the game names the person's seat from their own profile
      nameCell.append(h('span', 'pl-cpu', 'Your profile name'), h('span', 'pl-tag pl-tag-you', 'You'));
    } else if (i === 0) {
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
    const tdH = h('td', 'pl-hc'); tdH.append(hc);
    tr.append(n, nameCell, tdN, tdC);
    if (withTeam) tr.append(teamCell(p, i, ts));
    tr.append(tdH, del);
    return tr;
  });
  el.plRows.replaceChildren(...rows);
  const n = st.players.length;
  setText(el.plCount, n === 1 ? 'the agent alone, no opponent' : n + ' players');
  el.plAdd.disabled = n >= cat.max_players;
}
// the Agent group: Play and Matrix Vision for this battle, Hybrid with it on at every opening (the
// single-player default)
export const AGENT_DEFAULT = {play: 'hybrid', sight: 'engine'};
function renderAgent() {
  const ag = battle.agent;
  for (const i of el.agentGroup.querySelectorAll('input[name="agentPlay"]')) i.checked = i.value === ag.play;
  for (const i of el.agentGroup.querySelectorAll('input[name="agentSight"]')) i.checked = i.value === ag.sight;
  setText(el.agentCombo, caption(ag.play, ag.sight) +
    '. The toolbar’s switches still change both during the match.');
}
export function renderBattle() {
  const you = S.who === 'you';
  el.battleDlg.dataset.who = S.who;
  setText(el.battleSub, you ? 'The game’s own setup choices. You play player 1 in the game’s own window; the ' +
    'debugger records the match.' : 'The game’s own setup choices. The agent plays player 1, and the match ' +
    'starts unpaused.');
  el.agentGroup.hidden = you;
  setText(el.battleRecLegend, you ? 'You play' : 'Debug session');
  el.battleRecNote.hidden = !you;
  for (const i of el.battleRecGroup.querySelectorAll('input[name="battleRec"]')) i.checked = (i.value === 'on') === battle.recording;
  for (const i of el.battleDlg.querySelectorAll('input[name="battleWho"]')) i.checked = i.value === S.who;
  renderPlayers();
  renderRules();
  renderAgent();
  dlgMsg(el.battleMsg, runningNote());
  el.battleStart.disabled = battle.busy;
}

export function initBattleWindow() {
  el.plAdd.addEventListener('click', () => {
    const cat = battle.cat, st = battle.setup;
    if (!cat || st.players.length >= cat.max_players) return;
    const used = new Set(st.players.map((p) => p.who));
    st.players.push({tribe: 'Random', who: [...Array(cat.colours).keys()].find((c) => !used.has(c)),
      handicap: (cat.lists['PLAYER#_HANDICAP'] || ['Standard'])[0], team: 'Random', name: null});
    renderPlayers();
  });
  el.agentGroup.addEventListener('change', (e) => {
    const t = e.target;
    if (t.name === 'agentPlay') battle.agent.play = t.value;
    else if (t.name === 'agentSight') battle.agent.sight = t.value;
    renderAgent();
  });
  // With You: no Agent group (Play and Sight describe how the agent plays). The Recording switch is there for both
  for (const i of el.battleRecGroup.querySelectorAll('input[name="battleRec"]')) {
    i.addEventListener('change', () => { battle.recording = i.value === 'on'; });
  }
  for (const i of el.battleDlg.querySelectorAll('input[name="battleWho"]')) {
    i.addEventListener('change', () => { if (i.checked) setWho(i.value); });
  }
  el.battleReset.addEventListener('click', async () => {
    try {
      const cat = await battleCatalog(true);
      battle.setup = freshSetup(cat);
      battle.agent = Object.assign({}, AGENT_DEFAULT);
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
    const player = S.who, you = player === 'you';
    const setup = {options: st.options, players: st.players.map((p, i) => ({tribe: p.tribe, who: p.who,
      handicap: p.handicap, team: p.team || 'Random', name: i === 0 && !you ? p.name : undefined})),
      seed: st.seed || null};
    if (!you) setup.agent = {play: battle.agent.play, sight: battle.agent.sight};
    battle.busy = true; el.battleStart.disabled = true;
    dlgMsg(el.battleMsg, 'Starting…');
    try {
      const body = {setup, player, steam: steamOn(), recording: battle.recording, game_lines: gameLinesOn()};
      if (you) await grantFront();
      const r = await post('api/battle', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
      if (d.error) { dlgMsg(el.battleMsg, 'Not started: ' + d.error, 'err'); return; }
      prefs.set('battle', JSON.parse(JSON.stringify(st)));
      closeDialog(el.battleDlg);
      say(you ? 'Starting your battle. It opens in the game’s own window in about 20 s; the debugger records it.'
        : 'Starting a new battle. It takes about 20 s; the agent has been told.', 'busy');
      if (host.onGameStarting) host.onGameStarting('battle', player);
    } catch (err) {
      dlgMsg(el.battleMsg, 'Not started: the engine did not answer (' + (err && err.message || err) + ')', 'err');
    } finally {
      battle.busy = false; el.battleStart.disabled = false;
    }
  });
}
