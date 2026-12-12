// The toolbar's kind of game (single player or online, and which match) and which game it is: the plugins pill
// and its card.
import {el} from '../viewer-core/state.js';
import {h, num, setText} from '../viewer-core/format.js';

export function renderKind(k) {
  el.kind.hidden = !k;
  if (!k) return;
  el.kind.dataset.where = k.where || 'single';
  setText(el.kindWhere, k.where_label || 'Single player');
  const what = [k.kind, k.detail].filter(Boolean).join(': ');
  setText(el.kindWhat, what);
  el.kind.title = k.where_label + (what ? ', ' + what : '');
}
let modsKey = '';
export function renderMods(m) {
  el.modBtn.hidden = !m;
  if (!m) { setModPop(false); modsKey = ''; return; }
  const key = JSON.stringify(m);
  if (key === modsKey) return;
  modsKey = key;
  const n = (m.plugins || []).length;
  el.modBtn.dataset.kind = m.kind;
  const revived = m.kind === 'revived' && m.plugins[0];
  setText(el.modName, m.label + (revived && revived.version ? ' ' + revived.version : ''));
  el.modCount.hidden = m.kind !== 'modded';
  setText(el.modCount, n === 1 ? '1 plugin' : num(n) + ' plugins');
  if (m.kind === 'vanilla') {
    el.modBtn.setAttribute('aria-disabled', 'true');
    el.modBtn.title = 'The stock game: no plugin is loaded' +
      (m.loader ? ' (the plugin loader is there, ' + (m.loader.version || 'version unknown') + ')' : '');
    setModPop(false);
  } else {
    el.modBtn.removeAttribute('aria-disabled');
    el.modBtn.title = 'Show the plugins the game loaded';
  }
  setText(el.modPopSub, (n === 1 ? 'One plugin is' : num(n) + ' plugins are') + ' loaded in the running game' +
    (m.loader ? ', through the plugin loader ' + (m.loader.version || '') : '') + '.');
  el.modPopList.replaceChildren(...(m.plugins || []).map((p) => {
    const li = h('li');
    const head = h('div', 'mp-head');
    head.append(h('span', 'mp-name', p.name || p.file));
    if (p.version) head.append(h('span', 'mp-ver', p.version));
    li.append(head);
    if (p.author) li.append(h('p', 'mp-by', 'By ' + p.author));
    if (p.description) li.append(h('p', 'mp-desc', p.description));
    li.append(h('p', 'mp-file', p.file));
    return li;
  }));
}
function setModPop(open) {
  if (open && el.modBtn.dataset.kind === 'vanilla') open = false;
  if (el.modPop.hidden === !open) return;
  el.modPop.hidden = !open;
  el.modBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
}

export function initGameKind() {
  el.modBtn.addEventListener('click', () => setModPop(el.modPop.hidden));
  document.addEventListener('pointerdown', (e) => {
    if (!el.modPop.hidden && !el.modPop.contains(e.target) && !el.modBtn.contains(e.target)) setModPop(false);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !el.modPop.hidden) { setModPop(false); el.modBtn.focus(); }
  });
}
