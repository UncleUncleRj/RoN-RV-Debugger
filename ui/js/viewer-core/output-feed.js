// The Game output feed: the game's debug lines by source, and its pop-ups with their answers.
import {el, S, MAX_LOG} from './state.js';
import {clip, gameTime, h, isNum, num, wall} from './format.js';
import {page} from './page.js';

const SRC_NAMES = {A: 'debug', W: 'debug', H: 'headless', C: 'capture', P: 'pop-up', L: 'load'};
const SRC_TITLES = {A: 'OutputDebugStringA', W: 'OutputDebugStringW', H: 'headless mode', C: 'capture DLL',
  P: 'pop-up', L: 'library load'};
function trimLogs() {
  while (el.logs.childElementCount > MAX_LOG) el.logs.lastElementChild.remove();
  el.logCount.textContent = num(Math.min(S.logs + S.popups, MAX_LOG)) + (S.logs + S.popups > MAX_LOG ? '+' : '');
  el.logEmpty.hidden = true;
}
export function addLog(ev) {
  const src = String(ev.src || '?');
  const li = h('li', 'log');
  li.dataset.src = src;
  const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
  when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
  const tag = h('span', 'tag', SRC_NAMES[src] || src);
  tag.title = SRC_TITLES[src] || 'source ' + src;
  li.append(when, tag, h('span', 'text', clip(ev.text, 600)));
  el.logs.prepend(li);
  S.logs++;
  trimLogs();
}
export function addPopup(ev) {
  const li = h('li', 'popup');
  const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
  when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
  const box = h('div', 'pop-body');
  box.append(h('strong', 'pop-cap', ev.caption ? clip(ev.caption, 120) : 'Pop-up'));
  if (ev.text) box.append(h('p', 'pop-text', clip(ev.text, 600)));
  box.append(h('p', 'pop-ans', ev.shown && page.words.popupShown ? page.words.popupShown :
    ev.answer ? 'Answered: ' + clip(ev.answer, 80) : 'Not answered'));
  li.append(when, box);
  el.logs.prepend(li);
  S.popups++;
  el.popCount.hidden = false;
  el.popCount.textContent = S.popups === 1 ? '1 pop-up' : num(S.popups) + ' pop-ups';
  trimLogs();
}
