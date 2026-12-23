// RoN-RV-Debugger window: the Guide. A legend laid over the window, as on a map: every region on the screen gets
// a frame and a tag with its name and what it is for, and a key says how to bring the Guide back. It shows by
// itself once (prefs guideSeen), the first time the game screen opens after setup; Guide in the toolbar or ?
// opens it again. Escape, Got it or a click outside the key closes it.
import {prefs} from './api.js';

const REGIONS = [
  {key: 'toolbar', sel: '#bar', name: 'Toolbar',
    text: 'Start, restart or end a game, and choose who plays it (the agent, or you in the game’s own window); ' +
      'choose how the agent acts (Play: Wire, only through the engine; Hybrid, orders first and the mouse and ' +
      'keys when no order can do it; LMH, mouse and hotkeys only) and what it may know (Matrix Vision: on, ' +
      'everything the engine knows; off, only what the player could see), turn RoN: Revived on or off ' +
      'for the next start (the switch on its pill), and see what the engine is doing.'},
  {key: 'viewer', sel: '#picture', name: 'Game viewer',
    text: 'The game, live. It runs hidden from your desktop; you watch it here while the agent plays. Space ' +
      'pauses a solo game, T is theater mode, F is full screen. When you play yourself, a card here shows ' +
      'what is being recorded.'},
  {key: 'players', sel: '#players', name: 'Players', text: 'Every player’s age, score and resources.'},
  {key: 'panel', sel: '#agent-pane', name: 'Claude Code and Game output',
    text: 'Claude Code is the agent itself, on your own Claude login: watch it work, answer its questions, or ' +
      'type to it. Game output is what the game reports. Ctrl+` opens and closes this panel.'},
  {key: 'talk', sel: '#talk', name: 'Talk to Agent',
    text: 'Orders and questions during the match. The agent reads them with its next command.'},
  {key: 'actions', sel: '#feed', name: 'Agent actions',
    text: 'What the agent did in the game, and your messages with its answers, newest first.'},
];
// the panel in a browser without the program: no terminal of the agent's
const PANEL_STANDALONE = {name: 'Game output', text: 'What the game reports. Ctrl+` opens and closes this panel.'};
const GAP = 8;        // a tag sits this far inside its frame, or outside it
const INSET = 3;      // a frame sits this far inside its region

export function startGuide({isMainScreen}) {
  const $ = (id) => document.getElementById(id);
  const el = {guide: $('guide'), frames: $('guideFrames'), close: $('guideClose'), btn: $('guideBtn')};
  const key = el.guide.querySelector('.guide-key');
  let back = null;

  const overlaps = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
  const inWindow = (r) => r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight;

  // One region's frame and tag. The tag takes the first spot that fits, is in the window and covers no rectangle
  // in taken (the key, the tags placed so far): inside the frame first, then outside it; then it adds its own
  // rectangle to taken. f is the frame's box on the screen (fw x fh), tw x th the tag's size.
  function frameFor(region, taken) {
    const e = document.querySelector(region.sel);
    if (!e || !e.checkVisibility()) return null;
    const b = e.getBoundingClientRect();
    // only the part on the screen (a narrow window scrolls)
    const f = {left: Math.max(0, b.left) + INSET, top: Math.max(0, b.top) + INSET,
      right: Math.min(innerWidth, b.right) - INSET, bottom: Math.min(innerHeight, b.bottom) - INSET};
    const fw = f.right - f.left, fh = f.bottom - f.top;
    if (fw < 40 || fh < 16) return null;
    const frame = document.createElement('div');
    frame.className = 'guide-frame';
    frame.dataset.region = region.key;
    Object.assign(frame.style, {left: f.left + 'px', top: f.top + 'px', width: fw + 'px', height: fh + 'px'});
    const tag = document.createElement('p');
    tag.className = 'guide-tag';
    const name = document.createElement('strong');
    name.className = 'guide-name';
    name.textContent = region.name;
    const text = document.createElement('span');
    text.className = 'guide-text';
    text.textContent = region.text;
    tag.append(name, text);
    // a short, wide region (the toolbar) takes its tag on one line
    const wide = fh < 120 && fw > 640;
    if (wide) tag.classList.add('is-wide');
    tag.style.maxWidth = Math.max(220, Math.min(fw - 2 * GAP, wide ? 960 : 380)) + 'px';
    frame.append(tag);
    el.frames.append(frame);
    const tw = tag.offsetWidth, th = tag.offsetHeight;
    // inside at the top left, inside at the top right, above, below, inside at the bottom left
    const spots = [
      [f.left + GAP, f.top + GAP, th + 2 * GAP <= fh],
      [f.right - GAP - tw, f.top + GAP, th + 2 * GAP <= fh],
      [f.left + GAP, f.top - GAP - th, true],
      [f.left + GAP, f.bottom + GAP, true],
      [f.left + GAP, f.bottom - GAP - th, th + 2 * GAP <= fh],
    ];
    let at = null;
    for (const [x, y, fits] of spots) {
      const r = {left: x, top: y, right: x + tw, bottom: y + th};
      if (fits && inWindow(r) && !taken.some((t) => overlaps(r, t))) { at = r; break; }
    }
    if (!at) at = {left: f.left + GAP, top: Math.max(0, f.top + GAP), right: f.left + GAP + tw, bottom: f.top + GAP + th};
    taken.push({left: at.left - 2, top: at.top - 2, right: at.right + 2, bottom: at.bottom + 2});
    // the tag is placed in the frame's own coordinates (past its dashed border)
    tag.style.left = (at.left - f.left - 1.5) + 'px';
    tag.style.top = (at.top - f.top - 1.5) + 'px';
    return frame;
  }

  function layout() {
    el.frames.textContent = '';
    const k = key.getBoundingClientRect();
    const taken = [{left: k.left - GAP, top: k.top - GAP, right: k.right + GAP, bottom: k.bottom + GAP}];
    const standalone = document.documentElement.dataset.mode === 'standalone';
    for (const r of REGIONS) {
      frameFor(standalone && r.key === 'panel' ? Object.assign({}, r, PANEL_STANDALONE) : r, taken);
    }
  }

  function isOpen() { return !el.guide.hidden; }
  function open(from) {
    if (isOpen()) return;
    back = from || document.activeElement;
    el.guide.hidden = false;
    layout();
    el.close.focus();
  }
  function close() {
    if (!isOpen()) return;
    el.guide.hidden = true;
    el.frames.textContent = '';
    if (!prefs.get('guideSeen', false)) prefs.set('guideSeen', true);
    if (back && back !== document.body && document.contains(back) && typeof back.focus === 'function') back.focus();
    back = null;
  }

  el.btn.addEventListener('click', () => open(el.btn));
  el.close.addEventListener('click', close);
  el.guide.addEventListener('click', (e) => { if (!key.contains(e.target)) close(); });
  window.addEventListener('resize', () => { if (isOpen()) layout(); });
  // While the Guide is open it keeps the keys: Escape closes it, Tab stays on Got it, and the window's own
  // shortcuts (Space, T, F, M...) wait. ? opens it from the game screen, except while typing.
  window.addEventListener('keydown', (e) => {
    if (isOpen()) {
      if (e.key === 'Escape') { e.preventDefault(); close(); }
      else if (e.key === 'Tab') { e.preventDefault(); el.close.focus(); }
      e.stopPropagation();
      return;
    }
    if (e.key !== '?' || e.ctrlKey || e.altKey || e.metaKey || e.isComposing) return;
    if (!isMainScreen() || document.querySelector('dialog[open]')) return;
    const t = e.target, tag = t && t.tagName;
    if (tag === 'TEXTAREA' || tag === 'INPUT' || tag === 'SELECT' || (t && t.isContentEditable)) return;
    e.preventDefault();
    open(document.activeElement);
  }, true);

  return {
    open: () => open(null),
    close,
    // the first time the game screen opens: once only
    showOnce: () => { if (!prefs.get('guideSeen', false) && isMainScreen()) open(null); },
  };
}
