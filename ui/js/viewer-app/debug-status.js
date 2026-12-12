// The debug status in the toolbar: the session's mode and problem counts on one pill, and its card.
import {el, S} from '../viewer-core/state.js';
import {h, isNum, num, setText} from '../viewer-core/format.js';

// the debug status (docs/debug-sessions.md "The window"): the session's mode and counts on one pill, which opens a
// card with the last severe problem (Open folder), Open session folder, and Severe mark in the agent's games. No
// toast: a severe problem the person has not looked at yet fills its count in madder until the card is opened.
const dbgSeen = {folder: '', severe: 0};
export function renderDebug(d) {
  const on = !!(d && d.folder);
  el.dbg.hidden = !on;
  if (!on) { setDbgPop(false); return; }
  if (d.folder !== dbgSeen.folder) { dbgSeen.folder = d.folder; dbgSeen.severe = 0; }
  const mp = d.mode === 'multiplayer';
  el.dbg.dataset.mode = mp ? 'multiplayer' : 'single';
  setText(el.dbgModeText, mp ? 'Multiplayer debug' : '');
  const problems = isNum(d.problems) ? d.problems : 0, severe = isNum(d.severe) ? d.severe : 0;
  setText(el.dbgProblems, num(problems));
  setText(el.dbgProblemsL, problems === 1 ? 'problem' : 'problems');
  setText(el.dbgSevere, num(severe));
  if (severe > 0) el.dbgSevereBox.dataset.some = '1'; else delete el.dbgSevereBox.dataset.some;
  if (!el.dbgPop.hidden) dbgSeen.severe = severe;
  if (severe > dbgSeen.severe) el.dbgSevereBox.dataset.new = '1'; else delete el.dbgSevereBox.dataset.new;
  dbgSeen.shown = severe;
  setText(el.dbgPopSub, mp ? 'Multiplayer debug: the debugger only reads the game, so every player stays in step.'
    : 'Single player. Every game the debugger starts is recorded, whoever plays.');
  renderDebugRecent(problems, Array.isArray(d.recent) ? d.recent : null);
  const last = d.last;
  el.dbgLast.hidden = !last;
  el.dbgNone.hidden = !!last;
  // the count the pill shows is every problem line in the timeline, severe or not: say which of them is severe
  setText(el.dbgNone, problems === 0 ? 'No problem so far.'
    : problems === 1 ? 'It is not severe.' : 'None of them is severe so far.');
  let lastText = '';
  if (last) {
    lastText = (last.at ? last.at + ' ' : '') + [last.kind, last.text].filter(Boolean).join(': ');
    setText(el.dbgLastText, lastText);
    el.dbgLastOpen.dataset.path = last.folder || '';
  }
  el.dbgBtn.title = 'This game\'s debug session: ' + num(problems) + ' ' + (problems === 1 ? 'problem' : 'problems') +
    ' in its timeline, ' + num(severe) + ' severe, each saved in a folder of its own' +
    (lastText ? '. Last: ' + lastText : '') + (mp ? '. Multiplayer debug: reads only' : '');
  el.dbgOpen.dataset.path = d.folder;
  // Severe mark here in the agent's games; in the person's own game it is on the You card
  el.dbgMark.hidden = !S.game || !S.status || S.status.player === 'you';
}
// the problem lines behind the count (status.debug.recent: the latest few, oldest first, {at, kind, text, n}), newest
// last as in the timeline; the rest are named by count and by where they are. An engine without the list: the
// count and where it is recorded, in words.
const DBG_KINDS = {warning: 'Game warning', script: 'Script error', plugin: 'Plugin log', severe: 'Severe'};
let dbgRecentKey = '';
function renderDebugRecent(problems, recent) {
  const key = problems + '|' + JSON.stringify(recent);
  if (key === dbgRecentKey) return;
  dbgRecentKey = key;
  el.dbgRecent.hidden = problems === 0;
  if (problems === 0) return;
  const rows = recent || [];
  const shown = rows.reduce((a, p) => a + (isNum(p.n) && p.n > 0 ? p.n : 1), 0);
  setText(el.dbgRecentL, problems === 1 ? 'The problem' : rows.length > 1 ? 'Latest problems' : 'Latest problem');
  el.dbgList.replaceChildren(...rows.map((p) => {
    const li = h('li');
    li.dataset.kind = p.kind || '';
    li.append(h('span', 'dbg-at', p.at || '--:--'));
    const line = h('span', 'dbg-line');
    // a game warning's text repeats its level word ("WARNING: ..."): the kind says it already
    const text = p.kind === 'warning' ? String(p.text || '').replace(/^WARNING:\s*/, '') : String(p.text || '');
    line.append(h('span', 'dbg-kind', DBG_KINDS[p.kind] || p.kind || 'Problem'), ' ' + text);
    if (isNum(p.n) && p.n > 1) {
      const rep = h('span', 'dbg-rep', '×' + num(p.n));
      rep.title = num(p.n) + ' times in a row';
      line.append(rep);
    }
    li.append(line);
    return li;
  }));
  el.dbgList.hidden = !rows.length;
  const rest = problems - shown;
  el.dbgMore.hidden = rest <= 0;
  if (rest > 0) {
    setText(el.dbgMore, rows.length
      ? num(rest) + ' earlier ' + (rest === 1 ? 'problem is' : 'problems are') + ' in timeline.txt in the session folder.'
      : (problems === 1 ? 'One problem is' : num(problems) + ' problems are') +
        ' recorded in timeline.txt in the session folder.');
  }
}
function setDbgPop(open) {
  if (el.dbgPop.hidden === !open) return;
  // the card opens leftwards from the pill's right end; when the row wraps the pill to its start (narrow windows),
  // there is no room to the left, so it opens rightwards from the pill's left end
  if (open) {
    const r = el.dbgBtn.getBoundingClientRect();
    if (r.right - Math.min(380, innerWidth - 24) < 8) el.dbgPop.dataset.side = 'right';
    else delete el.dbgPop.dataset.side;
  }
  el.dbgPop.hidden = !open;
  el.dbgBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  if (open) {
    dbgSeen.severe = dbgSeen.shown || 0;
    delete el.dbgSevereBox.dataset.new;
  }
}

export function initDebugStatus() {
  el.dbgBtn.addEventListener('click', () => setDbgPop(el.dbgPop.hidden));
  document.addEventListener('pointerdown', (e) => {
    if (!el.dbgPop.hidden && !el.dbgPop.contains(e.target) && !el.dbgBtn.contains(e.target)) setDbgPop(false);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !el.dbgPop.hidden) { setDbgPop(false); el.dbgBtn.focus(); }
  });
}
