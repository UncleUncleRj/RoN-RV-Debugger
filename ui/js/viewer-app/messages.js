// The state of the person's numbered messages in the feed. A message's state comes from message-read /
// message-answered and, after a (re)connect, from the engine's talk-state event, so an answered message stays
// answered across reconnects. Button messages (End game, Pause...) need no answer: they read "Not read yet",
// then "Read". Also the play check's row and its answer.
import {el, MAX_ACTIONS} from '../viewer-core/state.js';
import {clip, gameTime, h, isNum, num, wall} from '../viewer-core/format.js';

const msgs = new Map();       // message number -> {kind, state, read, answered, el}
const checks = new Map();     // a play check's time (M:SS) -> its answer state (addCheck, addSaid)
function msgFor(id) {
  let m = msgs.get(id);
  if (!m) { m = {kind: null, state: null, read: null, answered: null, el: null}; msgs.set(id, m); }
  return m;
}
function renderMsg(id) {
  const m = msgs.get(id);
  if (!m || !m.el) return;
  const button = !!m.kind && m.kind !== 'say';
  let text = 'Not read yet', state = 'unread', at = null;
  if (!button && (m.answered || m.state === 'answered')) {
    text = 'Answered'; state = 'answered'; at = isNum(m.answered) ? 'Answered at ' + wall(m.answered) : '';
  } else if (m.read || m.state === 'read' || m.state === 'answered') {
    text = button ? 'Read' : 'Read, no answer yet'; state = button ? 'seen' : 'read';
    at = isNum(m.read) ? 'Read at ' + wall(m.read) : '';
  }
  if (m.el.textContent !== text) m.el.textContent = text;
  m.el.dataset.state = state;
  m.el.title = at || '';
}

// addSaid's hooks: a typed message's line carries its number; an agent's answer to a play check names the check
// and marks its row answered; a message's state element follows its number
export function messageLine(li, a, mine) {
  if (mine && isNum(a.id)) li.dataset.msg = String(a.id);
}
export function checkAnswer(who, a, mine, ev) {
  if (!mine && a.check) {
    who.append(h('span', 'said-id', ' on the play check at ' + a.check));
    const st = checks.get(a.check);
    if (st) { st.textContent = 'Answered'; st.dataset.state = 'answered'; st.title = ev.t ? 'Answered at ' + wall(ev.t) : ''; }
  }
}
export function trackMessage(st, a) {
  const m = msgFor(a.id);
  m.kind = a.kind || 'say';
  m.el = st;
  renderMsg(a.id);
}

// the engine's play check (every 2 game minutes): the rules broken now, which the agent answers in the feed
export function addCheck(ev) {
  const a = ev.args || {};
  const items = Array.isArray(a.items) ? a.items : [];
  const li = h('li', 'act check' + (items.length ? ' warn' : ''));
  li.dataset.op = 'play_check';
  const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
  when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
  const body = h('span', 'act-body');
  const line = h('span', 'act-line');
  line.append(h('span', 'op', 'Play check'));
  body.append(line);
  const res = h('span', 'act-res');
  for (const it of items) res.append(h('span', 'res res-warn', clip(it.text, 240)));
  const old = isNum(a.old) && a.old > 0 ? a.old : 0;
  if (a.why) res.append(h('span', 'res res-note', 'Reminders only: ' + clip(a.why, 200)));
  else if (!items.length) res.append(h('span', 'res res-note', old
    ? 'Nothing new broken (' + old + ' misplaced building' + (old === 1 ? '' : 's') + ' named before)'
    : 'The checked rules hold'));
  else if (old) res.append(h('span', 'res res-note', 'And ' + old + ' misplaced building' + (old === 1 ? '' : 's') + ' named before'));
  body.append(res);
  const meta = h('span', 'act-meta');
  if (items.length && a.at) {                     // the agent answers it with reply --check (addSaid marks it)
    const st = h('span', 'said-state', 'Waiting for the agent\'s answer');
    st.dataset.state = 'read';
    meta.append(st);
    checks.set(a.at, st);
    while (checks.size > 40) checks.delete(checks.keys().next().value);
  }
  li.append(when, body, meta);
  el.acts.prepend(li);
  while (el.acts.childElementCount > MAX_ACTIONS) el.acts.lastElementChild.remove();
  el.actEmpty.hidden = true;
}
export function markRead(id, t) {
  const m = msgFor(id);
  m.read = isNum(t) ? t : (m.read || true);
  renderMsg(id);
}
// the agent replied after reading it (the engine reminds it of a read message until it does)
export function markAnswered(id, t) {
  const m = msgFor(id);
  m.answered = isNum(t) ? t : (m.answered || true);
  renderMsg(id);
}
// The engine's talk-state lists every message it keeps, so it is the truth: a listed message takes its state
// from it (a read or answered mark from before does not outlive it), and a message it no longer lists is from
// an earlier engine run or too old to change, so its line keeps what it last showed.
export function applyTalkState(list) {
  const listed = new Set();
  for (const x of Array.isArray(list) ? list : []) {
    if (!x || !isNum(x.n)) continue;
    listed.add(x.n);
    const m = msgFor(x.n);
    if (x.kind) m.kind = x.kind;
    m.state = x.state;
    if (x.state === 'unread') { m.read = null; m.answered = null; } else if (x.state === 'read') m.answered = null;
    renderMsg(x.n);
  }
  for (const id of [...msgs.keys()]) if (!listed.has(id)) forgetMessage(id);
}
// message numbers start at 1 again in every engine process: an earlier run's lines stop answering to them
function forgetMessage(id) {
  const m = msgs.get(id);
  msgs.delete(id);
  if (!m || !m.el) return;
  const li = m.el.closest('li');
  if (li) delete li.dataset.msg;
  m.el.title = 'From an earlier engine run' + (m.el.title ? ' (' + m.el.title + ')' : '');
}
export function forgetMessages() {
  checks.clear();
  for (const id of [...msgs.keys()]) forgetMessage(id);
}
