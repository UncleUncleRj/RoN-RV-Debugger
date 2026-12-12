// Text helpers: numbers, game time, wall-clock time, clipped text, new elements, key names and coordinates.
import {FPS} from './state.js';

export const nf = new Intl.NumberFormat('en-US');
export const num = (n) => (typeof n === 'number' && isFinite(n)) ? nf.format(n) : '–';
export function gameTime(frame) {
  if (typeof frame !== 'number' || frame < 0) return '--:--';
  const s = Math.floor(frame / FPS), hh = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, sec = s % 60;
  const mm = String(m).padStart(2, '0'), ss = String(sec).padStart(2, '0');
  return hh ? `${hh}:${mm}:${ss}` : `${mm}:${ss}`;
}
export function wall(t) {
  if (typeof t !== 'number') return '';
  return new Date(t * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
}
export const clip = (s, n) => { s = String(s == null ? '' : s); return s.length > n ? s.slice(0, n - 1) + '…' : s; };
// a new element: h('span', 'when', '00:12') is <span class="when">00:12</span>
export function h(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
export function keyCombo(a) {
  const parts = [];
  if (a.ctrl) parts.push('Ctrl');
  if (a.alt) parts.push('Alt');
  if (a.shift) parts.push('Shift');
  let k = a.key != null ? String(a.key) : (a.command != null ? String(a.command) : '?');
  if (k.length === 1) k = k.toUpperCase();
  else k = k.charAt(0).toUpperCase() + k.slice(1);
  parts.push(k);
  return parts.join('+');
}
export const xy = (x, y) => `${Math.round(x)}, ${Math.round(y)}`;
export const isNum = (v) => typeof v === 'number' && isFinite(v);

// sets an element's text only when it changed
export function setText(e, t) { if (e.textContent !== t) e.textContent = t; }
