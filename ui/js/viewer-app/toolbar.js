// The toolbar's message line (say), Save screenshot, the state of End game, Restart game and Start new game, and
// Please wait over the picture.
import {el, S} from '../viewer-core/state.js';
import {h, isNum, num, setText} from '../viewer-core/format.js';
import {post} from '../viewer-core/requests.js';
import {BUTTONS, armed, posting} from '../viewer-core/match-buttons.js';
import {setNewMenu} from './new-game.js';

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
  // the You card's End game is the toolbar's, in the same state
  el.youEnd.disabled = el.end.disabled;
  el.youEnd.textContent = el.end.textContent;
  if (el.end.dataset.armed) el.youEnd.dataset.armed = '1'; else delete el.youEnd.dataset.armed;
  const starting = busy === 'battle' || busy === 'ctw' || busy === 'quick' || busy === 'menu';
  el.newBtn.disabled = !!busy || !S.connected;
  el.newBtn.setAttribute('aria-busy', starting ? 'true' : 'false');
  setText(el.newLabel, starting ? WAIT_WHAT[busy] : 'Start new game');
  if (el.newBtn.disabled) setNewMenu(false);
  renderWait();
}
// Please wait over the picture: while End, Restart, a new battle or a new campaign is under way
// The engine's busy flag decides; a click's own request (and the moment before the next status names the
// engine's work) holds it up too, so the overlay never blinks off in between.
const WAIT_WHAT = {end: 'Ending the game…', restart: 'Restarting the game…', battle: 'Starting the battle…',
  ctw: 'Starting the campaign…', quick: 'Starting the match…', menu: 'Starting the game…',
  revived: 'Restarting the game…'};
const WAIT_HOLD_MS = 4000;
let waitHold = null, waitTimer = 0;
export function holdWait(kind) {
  if (!WAIT_WHAT[kind]) return;
  waitHold = {kind, until: Date.now() + WAIT_HOLD_MS};
  clearTimeout(waitTimer);
  waitTimer = setTimeout(renderWait, WAIT_HOLD_MS + 50);
  renderWait();
}
function renderWait() {
  const st = S.status || {};
  if (st.busy && waitHold && st.busy === waitHold.kind) waitHold = null;   // the engine has taken over
  let kind = st.busy || posting;
  if (!kind && waitHold && Date.now() < waitHold.until) kind = waitHold.kind;
  const on = !!WAIT_WHAT[kind] && S.connected;
  if (el.waitover.hidden === on) el.waitover.hidden = !on;
  if (on) setText(el.waitWhat, WAIT_WHAT[kind]);
}
export function setWaitHold(value) { waitHold = value; }
export function say(text, kind) {
  el.shotmsg.textContent = text || '';
  if (kind) el.shotmsg.dataset.kind = kind; else delete el.shotmsg.dataset.kind;
}

export function initToolbar() {
  el.shot.addEventListener('click', async () => {
    if (shotBusy) return;
    shotBusy = true; el.shot.disabled = true;
    say('Saving a screenshot…', 'busy');
    try {
      const r = await post('api/screenshot', null, 30000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status + ' without JSON'}; }
      if (!r.ok && !d.error) d.error = 'the engine answered ' + r.status;
      if (d.error) {
        say('Screenshot not saved: ' + d.error, 'err');
      } else {
        el.shotmsg.dataset.kind = 'ok';
        el.shotmsg.replaceChildren('Saved ', h('code', null, d.path || '(no path given)'),
          isNum(d.width) ? ` (${d.width} × ${d.height}${isNum(d.game_frame) ? ', frame ' + num(d.game_frame) : ''})` : '');
      }
    } catch (e) {
      say('Screenshot not saved: the engine did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      shotBusy = false;
      el.shot.disabled = !S.game;
    }
  });
}
