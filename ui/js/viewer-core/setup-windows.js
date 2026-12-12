// The setup windows' shared parts: opening and closing them, the Start new game button, New battle's rules (the
// game's setup screen, as autostart keys) and New Conquer the World's nation list (from the game's own list, so a
// mod's nations appear; Random first, then A to Z).
import {el, S} from './state.js';
import {h} from './format.js';
import {page, setNewMenu, battleCatalog, savedSetup, renderBattle} from './page.js';
import {getJson} from './requests.js';

export function openDialog(dlg) {
  if (dlg.open) return;
  if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', '');
}
export function closeDialog(dlg) {
  if (typeof dlg.close === 'function') dlg.close(); else dlg.removeAttribute('open');
  el.newBtn.focus();
}
export function dlgMsg(node, text, kind) {
  node.textContent = text || '';
  if (kind) node.dataset.kind = kind; else delete node.dataset.kind;
}
export function runningNote() {
  return S.game ? 'The running game closes when the new one starts.' : '';
}
export const option = (value, text, selected) => {
  const o = h('option', null, text);
  o.value = value;
  if (selected) o.selected = true;
  return o;
};

// New battle
const showName = (v) => String(v).replace(/^#ICON\d+/, '');          // map names carry their icon code
// the New battle window's state: cat the game's setup lists (battleCatalog), setup the choices being made, busy
// while a start is posted; the app adds loading, agent and recording
export const battle = {cat: null, setup: null, busy: false};
export function freshSetup(cat) {
  return {options: Object.assign({}, cat.defaults), players: cat.players.map((p) => Object.assign({}, p)),
    seed: ''};
}
function isStandard() {
  const rules = (battle.cat.lists.gamerules || [])[0];
  return battle.setup.options.gamerules === rules;
}
const GROUPS = [['game', 'Game'], ['rules', 'Rules'], ['victory', 'Victory'], ['uneven', 'Uneven teams']];
export function renderRules() {
  const cat = battle.cat, st = battle.setup;
  const fixed = new Set(isStandard() ? cat.standard_fixed : []);
  let noted = false;
  const groups = GROUPS.map(([g, title]) => {
    const fs = h('fieldset', 'rule-group');
    fs.dataset.group = g;
    fs.append(h('legend', page.classes.rulesLegend, title));
    const rules = cat.rules.filter((r) => r.group === g);
    if (!noted && rules.some((r) => fixed.has(r.key))) {
      noted = true;             // once, above the first rule Standard fixes
      fs.append(h('p', 'rule-note', 'Standard rules play the rules below at the game’s defaults. ' +
        'Choose Custom or another rule set to change them.'));
    }
    for (const r of rules) {
      const row = h('div', 'rule-row');
      const id = 'rule-' + r.key;
      const lab = h('label', 'rule-l', r.label);
      lab.htmlFor = id;
      if (fixed.has(r.key)) {
        row.classList.add('fixed');
        lab.removeAttribute('for');
        row.append(lab, h('span', 'rule-fixed', 'Set by Standard rules'));
      } else {
        const sel = h('select', 'rule-v');
        sel.id = id;
        for (const v of cat.lists[r.key]) sel.append(option(v, showName(v), v === st.options[r.key]));
        sel.addEventListener('change', () => {
          st.options[r.key] = sel.value;
          if (r.key === 'gamerules') { renderRules(); document.getElementById(id).focus(); }
          page.ruleChanged(r.key);
        });
        row.append(lab, sel);
      }
      fs.append(row);
    }
    if (g === 'game') {
      const row = h('div', 'rule-row');
      const lab = h('label', 'rule-l', 'Map seed');
      lab.htmlFor = 'rule-seed';
      const inp = h('input', 'rule-v rule-seed');
      inp.id = 'rule-seed'; inp.type = 'text'; inp.inputMode = 'numeric'; inp.autocomplete = 'off';
      inp.placeholder = 'New map each start';
      inp.value = st.seed || '';
      inp.title = 'Leave empty for a new map; a number builds that same map again';
      inp.addEventListener('input', () => { st.seed = inp.value.trim(); });
      row.append(lab, inp);
      fs.append(row);
    }
    return fs;
  });
  el.ruleGroups.replaceChildren(...groups);
}
export async function openBattle() {
  page.beforeOpenBattle();
  openDialog(el.battleDlg);
  if (!battle.cat) {
    el.battleDlg.dataset.loading = '1';
    dlgMsg(el.battleMsg, 'Reading the game’s setup lists…');
    el.battleStart.disabled = true;
  }
  try {
    const cat = await battleCatalog(!battle.cat);
    if (!battle.setup) battle.setup = savedSetup(cat);
    delete el.battleDlg.dataset.loading;
    renderBattle();
    const first = el.battleDlg.querySelector('.pl-input');
    if (first) first.focus();
  } catch (e) {
    dlgMsg(el.battleMsg, 'The setup lists did not load: ' + (e && e.message || e) + '. Close and try again.', 'err');
  }
}

// New Conquer the World campaign
export let ctwNation, nations = null;     // the nation chosen (from the page's saved one at init), the game's list
async function loadNations() {
  if (nations) return nations;
  try {
    const d = await getJson('api/ctw-nations');
    if (d && Array.isArray(d.nations) && d.nations.length) nations = d.nations;
  } catch (_) { /* below */ }
  return nations || ['Random', 'Americans'];
}
export async function openCtw() {
  page.beforeOpenCtw();
  openDialog(el.ctwDlg);
  dlgMsg(el.ctwMsg, runningNote());
  const list = await loadNations();
  if (!list.includes(ctwNation)) ctwNation = list.includes('Americans') ? 'Americans' : list[0];
  el.ctwNation.replaceChildren(...list.map((n) => option(n, n, n === ctwNation)));
  page.focusCtw();
}

export function initSetupWindows() {
  el.newBtn.addEventListener('click', () => setNewMenu(el.newMenu.hidden));
  el.newBtn.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' && el.newMenu.hidden) { e.preventDefault(); setNewMenu(true); }
  });
  document.addEventListener('click', (e) => { if (!el.newGame.contains(e.target)) setNewMenu(false); });
  el.battleCancel.addEventListener('click', () => closeDialog(el.battleDlg));
  ctwNation = page.savedNation();
  el.ctwNation.addEventListener('change', () => { ctwNation = el.ctwNation.value; });
  el.ctwCancel.addEventListener('click', () => closeDialog(el.ctwDlg));
  for (const dlg of [el.battleDlg, el.ctwDlg]) {
    // a click on the backdrop (outside the window's box) cancels, as Esc does
    dlg.addEventListener('click', (e) => {
      if (e.target !== dlg) return;
      const r = dlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) closeDialog(dlg);
    });
    dlg.addEventListener('close', () => el.newBtn.focus());
  }
}
