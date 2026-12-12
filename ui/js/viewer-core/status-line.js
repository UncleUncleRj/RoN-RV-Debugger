// Parts of the status line both pages' renderStatus use: staleness, one fact, the state badge and the exe badge.
import {el, S, STALE_MS} from './state.js';
import {h} from './format.js';

export function isStale() { return !S.lastStatus || Date.now() - S.lastStatus > STALE_MS; }
export function fact(label, value, kind, title) {
  const wrap = h('div', 'fact');
  if (kind) wrap.dataset.kind = kind;
  if (title) wrap.title = title;
  wrap.append(h('dt', null, label), h('dd', null, value));
  return wrap;
}
export function setState(text, kind) { el.state.textContent = text; el.state.dataset.kind = kind; }
export function setExe(v) {
  el.exe.hidden = !S.game;
  if (!v) { el.exe.textContent = 'exe unknown'; el.exe.dataset.kind = 'unknown'; el.exe.title = ''; return; }
  const big = /4\s*gb/i.test(v);
  el.exe.replaceChildren(h('span', 'exe-name', v), h('span', 'exe-mem', big ? '4 GB' : '2 GB only'));
  el.exe.dataset.kind = big ? 'big' : 'small';
  el.exe.title = big ? 'The exe has the 4 GB (large address aware) flag' : 'The exe lacks the 4 GB flag: the game can use only 2 GB';
}
