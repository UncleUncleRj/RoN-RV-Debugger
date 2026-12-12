// End game and Restart game: the first click arms the button, a second click within ARM_MS does it.
// (Start new game opens a setup window instead: the window is the confirmation.)
import {el, ARM_MS} from './state.js';
import {page, renderButtons, say} from './page.js';
import {post} from './requests.js';

export const BUTTONS = {
  end: {label: 'End game', armed: 'Click again to end', busy: 'Ending…', path: 'api/end',
    going: 'Ending the game…', done: 'The game is ending. The agent has been told.', failed: 'Game not ended: '},
  restart: {label: 'Restart game', armed: 'Click again to restart', busy: 'Restarting…', path: 'api/restart',
    going: 'Restarting the match. It takes about 20 s.',
    done: 'Restarting the same match. The agent has been told.', failed: 'Match not restarted: '},
};
export const armed = {end: 0, restart: 0};
// the match button whose request is under way ('end', 'restart'), or a start the page posts itself
export let posting = null;
export function setPosting(kind) { posting = kind; }
export function disarm(k) { clearTimeout(armed[k]); armed[k] = 0; renderButtons(); }
export async function press(k) {
  if (!armed[k]) {
    for (const o of Object.keys(armed)) if (o !== k) disarm(o);
    armed[k] = setTimeout(() => disarm(k), ARM_MS);
    renderButtons();
    return;
  }
  disarm(k);
  posting = k;
  page.holdWait(k);
  renderButtons();
  say(BUTTONS[k].going, 'busy');
  try {
    const r = await post(BUTTONS[k].path, null, 90000);
    let d = null;
    try { d = await r.json(); } catch (_) { d = {error: page.words.answered + r.status}; }
    if (d.error) say(BUTTONS[k].failed + d.error, 'err');
    else say(BUTTONS[k].done, 'ok');
  } catch (e) {
    say(page.words.pressFailed + (e && e.message || e) + ')', 'err');
  } finally {
    posting = null;
    renderButtons();
  }
}

export function initMatchButtons() {
  el.end.addEventListener('click', () => press('end'));
  el.restart.addEventListener('click', () => press('restart'));
}
