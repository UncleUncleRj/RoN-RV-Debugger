// The toolbar's own controls: the Play switch (Wire | Hybrid | LMH), Save screenshot, the End game / Restart game
// / Start new game buttons' state and the message line, and the Start new game menu.
import {el, S} from './viewer-core/state.js';
import {h, isNum, num, setText} from './viewer-core/format.js';
import {post} from './viewer-core/requests.js';
import {BUTTONS, armed, disarm, posting} from './viewer-core/match-buttons.js';
import {openBattle, openCtw} from './viewer-core/setup-windows.js';

// Play: Wire | Hybrid | LMH
// Only the person switches it. Every start is on Hybrid; no position gives the agent more online than Hybrid, so
// the switch changes at once. (Matrix Vision is a switch in the app's toolbar; this page has none.)
// playModeBusy: a switch request is under way; PLAY_MODE_DONE: the message after a switch, per position.
let playModeBusy = false;
const PLAY_MODE_DONE = {
  wire: 'Switched to Play-by-Wire: in a match the agent acts only through the engine; the mouse and keys are refused.',
  hybrid: 'Switched to Hybrid: the agent gives orders first and uses the mouse and keys only when no order can do it.',
  lmh: 'Switched to Play-by-LMH: in a match the agent acts by mouse and hotkeys only.',
};
// the position the status names; Hybrid when it names none or an unknown one
function playMode() { const m = (S.status || {}).play_mode; return PLAY_MODE_DONE[m] ? m : 'hybrid'; }
export function renderPlayMode() {
  const mode = playMode();
  el.playmode.dataset.mode = mode;
  for (const b of el.playmode.querySelectorAll('button')) {
    b.setAttribute('aria-pressed', b.dataset.mode === mode ? 'true' : 'false');
    b.disabled = playModeBusy || !S.connected;
  }
}
// the switch's answer in the toolbar's message line
function playModeSay(text, kind) { el.shotmsg.dataset.kind = kind; el.shotmsg.textContent = text; }
async function setPlayMode(want) {
  if (want === playMode() || playModeBusy || !PLAY_MODE_DONE[want]) return;
  playModeBusy = true; renderPlayMode();
  try {
    const r = await post('api/playmode', {headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({mode: want})}, 10000);
    let d = null;
    try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
    if (d.error) playModeSay('Play mode not changed: ' + d.error, 'err');
    else {
      S.status = Object.assign({}, S.status, {play_mode: d.play_mode});
      playModeSay(PLAY_MODE_DONE[d.play_mode] || 'Play mode changed.', 'ok');
    }
  } catch (e) {
    playModeSay('Play mode not changed: rondbg did not answer (' + (e && e.message || e) + ')', 'err');
  } finally {
    playModeBusy = false; renderPlayMode();
  }
}

export let shotBusy = false;

export function renderButtons() {
  const st = S.status || {};
  const busy = st.busy || posting;
  // online mode: no restart, no new game; End game stays as the person's stop button
  el.newGame.hidden = el.restart.hidden = !!st.online;
  for (const k of Object.keys(BUTTONS)) {
    const b = el[k], spec = BUTTONS[k];
    const can = k === 'end' ? !!S.game : !!(st.can_restart || S.game);
    b.disabled = !!busy || !can || !S.connected;
    const isArmed = armed[k] && !busy;
    b.textContent = busy === k ? spec.busy : isArmed ? spec.armed : spec.label;
    if (isArmed) b.dataset.armed = '1'; else delete b.dataset.armed;
    b.setAttribute('aria-busy', busy === k ? 'true' : 'false');
  }
  const starting = busy === 'battle' || busy === 'ctw';
  el.newBtn.disabled = !!busy || !S.connected;
  el.newBtn.setAttribute('aria-busy', starting ? 'true' : 'false');
  setText(el.newLabel, starting ? (busy === 'battle' ? 'Starting the battle…' : 'Starting the campaign…')
    : 'Start new game');
  if (el.newBtn.disabled) setNewMenu(false);
}
export function say(text, kind) { el.shotmsg.dataset.kind = kind; el.shotmsg.textContent = text; }

// Start new game: a menu of two, each opening its setup window
const menuItems = () => [...el.newMenu.querySelectorAll('[role=menuitem]')];
export function setNewMenu(open) {
  if (!open) {
    if (el.newMenu.hidden) return;
    el.newMenu.hidden = true;
    el.newBtn.setAttribute('aria-expanded', 'false');
    return;
  }
  for (const o of Object.keys(armed)) disarm(o);
  el.newMenu.hidden = false;
  el.newBtn.setAttribute('aria-expanded', 'true');
  const items = menuItems();
  items.forEach((b, i) => { b.tabIndex = i ? -1 : 0; });
  items[0].focus();
}

export function initControls() {
  for (const b of el.playmode.querySelectorAll('.pm-label')) b.addEventListener('click', () => setPlayMode(b.dataset.mode));
  el.shot.addEventListener('click', async () => {
    if (shotBusy) return;
    shotBusy = true; el.shot.disabled = true;
    el.shotmsg.dataset.kind = 'busy';
    el.shotmsg.textContent = 'Saving a screenshot…';
    try {
      const r = await post('api/screenshot', null, 30000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status + ' without JSON'}; }
      if (!r.ok && !d.error) d.error = 'the server answered ' + r.status;
      if (d.error) {
        el.shotmsg.dataset.kind = 'err';
        el.shotmsg.textContent = 'Screenshot not saved: ' + d.error;
      } else {
        el.shotmsg.dataset.kind = 'ok';
        el.shotmsg.replaceChildren('Saved ', h('code', null, d.path || '(no path given)'),
          isNum(d.width) ? ` (${d.width} × ${d.height}${isNum(d.game_frame) ? ', frame ' + num(d.game_frame) : ''})` : '');
      }
    } catch (e) {
      el.shotmsg.dataset.kind = 'err';
      el.shotmsg.textContent = 'Screenshot not saved: rondbg did not answer (' + (e && e.message || e) + ')';
    } finally {
      shotBusy = false;
      el.shot.disabled = !S.game;
    }
  });
  el.newMenu.addEventListener('keydown', (e) => {
    const items = menuItems();
    const i = items.indexOf(document.activeElement);
    let j = null;
    if (e.key === 'ArrowDown') j = (i + 1) % items.length;
    else if (e.key === 'ArrowUp') j = (i - 1 + items.length) % items.length;
    else if (e.key === 'Home') j = 0;
    else if (e.key === 'End') j = items.length - 1;
    else if (e.key === 'Escape') { e.preventDefault(); setNewMenu(false); el.newBtn.focus(); return; }
    else if (e.key === 'Tab') { setNewMenu(false); return; }
    e.stopPropagation();          // M, F, T and Space inside the menu are not the page's shortcuts
    if (j === null) return;
    e.preventDefault();
    items.forEach((b) => { b.tabIndex = -1; });
    items[j].tabIndex = 0;
    items[j].focus();
  });
  for (const b of menuItems()) {
    b.addEventListener('click', () => {
      setNewMenu(false);
      if (b.dataset.new === 'battle') openBattle(); else openCtw();
    });
  }
}
