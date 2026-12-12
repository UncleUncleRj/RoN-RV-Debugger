// The agent's marks over the picture: its pointer, click ripples, drag trails, wheel marks and the caption for keys
// and typed text. Positions are in game client pixels, placed as percentages of the capture size.
import {el, S, reducedMotion} from './state.js';
import {clip, h, isNum, keyCombo} from './format.js';

const pctX = (x) => (x / S.capW * 100) + '%';
const pctY = (y) => (y / S.capH * 100) + '%';
export function placePointer(x, y) {
  if (!isNum(x) || !isNum(y)) return;
  x = Math.max(0, Math.min(S.capW, x)); y = Math.max(0, Math.min(S.capH, y));
  S.pointer = {x, y};
  el.pointer.hidden = false;
  el.pointer.style.left = pctX(x);
  el.pointer.style.top = pctY(y);
}
function fx(cls, x, y, life, inner) {
  const e = h('div', 'mark ' + cls);
  e.style.left = pctX(x); e.style.top = pctY(y);
  if (inner) e.appendChild(inner);
  el.fx.appendChild(e);
  setTimeout(() => e.remove(), life);
  while (el.fx.childElementCount > 24) el.fx.firstElementChild.remove();
  return e;
}
function rippleClick(a) {
  const right = a.button === 'right';
  const cls = right ? 'ripple right' : 'ripple left';
  fx(cls, a.x, a.y, 900);
  if (a.double) setTimeout(() => fx(cls + ' second', a.x, a.y, 900), reducedMotion.matches ? 0 : 140);
}
export const SVGNS = 'http://www.w3.org/2000/svg';
function dragTrail(a) {
  const g = document.createElementNS(SVGNS, 'g');
  g.setAttribute('class', 'trail' + (a.button === 'right' ? ' right' : ''));
  const line = document.createElementNS(SVGNS, 'line');
  line.setAttribute('x1', a.x1); line.setAttribute('y1', a.y1);
  line.setAttribute('x2', a.x2); line.setAttribute('y2', a.y2);
  line.setAttribute('vector-effect', 'non-scaling-stroke');
  g.appendChild(line);
  el.trails.appendChild(g);
  fx('dot start' + (a.button === 'right' ? ' right' : ''), a.x1, a.y1, 1800);
  fx('dot end' + (a.button === 'right' ? ' right' : ''), a.x2, a.y2, 1800);
  setTimeout(() => g.remove(), 1800);
  while (el.trails.childElementCount > 8) el.trails.firstElementChild.remove();
}
function wheelMark(a) {
  const notches = Math.max(1, Math.min(3, Math.round(Math.abs(a.delta || 120) / 120)));
  const up = (a.delta || 0) > 0;
  const wrap = h('span', 'wheel-in');
  for (let i = 0; i < notches; i++) wrap.appendChild(h('span', 'chev'));
  fx('wheel ' + (up ? 'up' : 'down'), a.x, a.y, 1100, wrap);
}
let captionTimer = 0;
function showCaption(parts) {
  el.caption.replaceChildren(...parts);
  el.caption.classList.remove('show');
  void el.caption.offsetWidth;
  el.caption.classList.add('show');
  clearTimeout(captionTimer);
  captionTimer = setTimeout(() => el.caption.classList.remove('show'), 1800);
}
export function animateAction(op, a) {
  if (!a) return;
  switch (op) {
    case 'move': placePointer(a.x, a.y); break;
    case 'click': placePointer(a.x, a.y); if (isNum(a.x) && isNum(a.y)) rippleClick(a); break;
    case 'drag':
      if ([a.x1, a.y1, a.x2, a.y2].every(isNum)) { placePointer(a.x1, a.y1); dragTrail(a); setTimeout(() => placePointer(a.x2, a.y2), 30); }
      break;
    case 'wheel': placePointer(a.x, a.y); if (isNum(a.x) && isNum(a.y)) wheelMark(a); break;
    case 'key': showCaption([h('kbd', null, keyCombo(a))]); break;
    case 'type': showCaption([h('span', 'cap-label', 'typed '), h('q', null, clip(a.text, 48))]); break;
    default: break;
  }
}
