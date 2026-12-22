// The Agent actions feed: one row per command the agent gave (what, where, the result's warnings, who sent it), and
// the conversation in the same feed: the person's messages (numbered, with their read state) and the agent's replies.
import {el, S, MAX_ACTIONS} from './state.js';
import {clip, gameTime, h, isNum, keyCombo, num, wall, xy} from './format.js';
import {page} from './page.js';
import {animateAction} from './overlay.js';

function describeArgs(op, a) {
  a = a || {};
  const more = page.describeMore(op, a);
  if (more !== undefined) return more;
  switch (op) {
    case 'move': return isNum(a.x) ? 'to ' + xy(a.x, a.y) : '';
    case 'click': return [a.button === 'right' ? 'right' : 'left', a.double ? 'double' : '', isNum(a.x) ? 'at ' + xy(a.x, a.y) : '']
      .filter(Boolean).join(' ');
    case 'drag': return (a.button === 'right' ? 'right ' : '') + (isNum(a.x1) ? xy(a.x1, a.y1) + ' to ' + xy(a.x2, a.y2) : '');
    case 'wheel': return ((a.delta || 0) > 0 ? 'up' : 'down') + (isNum(a.delta) ? ' ' + Math.abs(a.delta) : '') +
      (isNum(a.x) ? ' at ' + xy(a.x, a.y) : '');
    case 'key': return keyCombo(a);
    case 'type': return '“' + clip(a.text, 60) + '”';
    default: {
      const bits = [];
      for (const k of Object.keys(a)) {
        const v = a[k];
        if (v == null || typeof v === 'object') continue;
        bits.push(Object.keys(a).length === 1 ? String(v) : k + ' ' + v);
        if (bits.length >= 3) break;
      }
      return clip(bits.join(', '), 80);
    }
  }
}
export const OP_NAMES = {click: 'Click', move: 'Move', drag: 'Drag', wheel: 'Scroll', key: 'Key', type: 'Type',
  look: 'Agent is looking at the game', screenshot: 'Agent kept a picture', console: 'Console',
  restart: 'Restarted the match', ctw: 'Started a new Conquer the World campaign', stop: 'Stopped the game', start: 'Started the game', pause: 'Paused',
  resume: 'Resumed', step: 'Ran a step', seed_sweep: 'Seed sweep', player_model: 'Model'};
const QUIET_ARGS = {look: true, screenshot: true};   // a sentence of their own: no arguments, no file names

// The conversation: the person's messages and the agent's replies
export const SAY_KIND = {end: 'You pressed End game', restart: 'You pressed Restart game',
  ctw: 'You started a new Conquer the World campaign', battle: 'You started a new battle',
  pause: 'You paused the match', resume: 'You resumed the match', speed: 'You changed the game speed',
  playmode: 'You switched the play mode'};
function addSaid(ev) {
  const a = ev.args || {};
  const mine = ev.op === 'say';
  const li = h('li', 'act said ' + (mine ? 'from-user' : 'from-agent'));
  li.dataset.op = ev.op;
  if (mine && a.kind && a.kind !== 'say') li.classList.add('button-msg');
  page.messageLine(li, a, mine);
  const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
  when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
  const body = h('span', 'act-body');
  const who = h('span', 'op', mine ? (SAY_KIND[a.kind] || 'You') : 'Agent');
  // typed messages carry their number, which the agent answers by (reply --to 12)
  if (mine && (!a.kind || a.kind === 'say') && isNum(a.id)) who.append(h('span', 'said-id', ' #' + a.id));
  if (!mine && Array.isArray(a.to) && a.to.length) who.append(h('span', 'said-id', ' to #' + a.to.join(', #')));
  page.checkAnswer(who, a, mine, ev);
  body.append(who);
  body.append(h('span', 'said-text', clip(a.text, 2000)));
  const meta = h('span', 'act-meta');
  if (mine) {
    const st = h('span', 'said-state', 'Not read yet');
    meta.append(st);
    if (isNum(a.id)) page.trackMessage(st, a);
  }
  li.append(when, body, meta);
  el.acts.prepend(li);
  while (el.acts.childElementCount > MAX_ACTIONS) el.acts.lastElementChild.remove();
  el.actEmpty.hidden = true;
}

// the person's own play controls (pause, play, speed) are told by the message each one leaves for the agent
const USER_SPEED = {SLOWER: 1, FASTER: 1};
export function addAction(ev) {
  const op = String(ev.op || '?');
  if (op === 'say' || op === 'reply') { addSaid(ev); return; }
  if (page.ownAction(ev, op)) return;
  const mine = ev.source === 'viewer' && (op === 'pause' || op === 'resume' ||
    (op === 'key' && USER_SPEED[(ev.args || {}).command]));
  if (mine && !(ev.result || {}).error && !ev.error) return;
  const r = ev.result || {};
  const err = r.error || ev.error;
  const li = h('li', 'act');
  li.dataset.op = op;
  const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
  when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
  const body = h('span', 'act-body');
  const line = h('span', 'act-line');
  const opEl = h('span', 'op', OP_NAMES[op] || op);
  if (op === 'click' && (ev.args || {}).button === 'right') opEl.classList.add('right');
  if (QUIET_ARGS[op]) line.append(opEl); else line.append(opEl, ' ', h('span', 'args', describeArgs(op, ev.args)));
  body.append(line);
  const flags = [];
  if (err) { li.classList.add('err'); flags.push(h('span', 'res res-err', clip(err, 200))); }
  if (r.modal_before) { li.classList.add('warn'); flags.push(h('span', 'res res-warn', 'A modal window was already open: it may have taken the input')); }
  else if (r.modal) flags.push(h('span', 'res res-note', 'Opened a modal window'));
  if (r.paused) { li.classList.add('warn'); flags.push(h('span', 'res res-warn', 'The game is paused')); }
  if (r.stale) { li.classList.add('warn'); flags.push(h('span', 'res res-warn', clip(r.warning || 'An old picture', 240))); }
  for (const c of (Array.isArray(r.changes) ? r.changes : [])) {
    const moved = /CAMERA MOVED/.test(c);
    if (moved) li.classList.add('warn');
    flags.push(h('span', 'res ' + (moved ? 'res-warn' : 'res-note'),
      clip(moved ? 'The camera moved' : c.replace(' -> ', ' → '), 160)));
  }
  if (r.no_change) flags.push(h('span', 'res res-note', 'Nothing changed: the click may have hit nothing'));
  if (!err && r.path && !QUIET_ARGS[op]) flags.push(h('span', 'res res-path', clip(r.path, 160)));
  if (flags.length) { const fl = h('span', 'act-res'); fl.append(...flags); body.append(fl); }
  const meta = h('span', 'act-meta');
  meta.append(h('span', 'src src-' + (ev.source === 'mcp' ? 'mcp' : 'cli'), ev.source || '?'));
  if (isNum(ev.ms)) meta.append(h('span', 'ms', ev.ms + ' ms'));
  li.append(when, body, meta);
  el.acts.prepend(li);
  while (el.acts.childElementCount > MAX_ACTIONS) el.acts.lastElementChild.remove();
  S.actions++;
  el.actCount.textContent = num(Math.min(S.actions, MAX_ACTIONS)) + (S.actions > MAX_ACTIONS ? '+' : '');
  el.actEmpty.hidden = true;
  if (!err) animateAction(op, ev.args);   // a refused action never reached the game
}
