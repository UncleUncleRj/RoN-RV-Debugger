// The standing orders' line above the Agent actions feed: how many rules and orders the engine carries out by itself,
// who holds them or why none goes out, and the Hold and Go on buttons. Shown only while the status has a plan.
// While the agent holds them both buttons show: Hold makes the hold the person's, with no orders in between.
import {el, S} from './state.js';
import {setText} from './format.js';
import {page, say} from './page.js';
import {post} from './requests.js';

const HOLD = 'Stops the engine from sending any standing order until you press Go on.';
const OWN = 'Makes the hold yours: the orders stay held until you press Go on, whatever the agent does.';
const BARRED = {you: 'not sent while you play', lmh: 'not sent on Play-by-LMH'};
let posting = false;

const count = (n, word) => (n ? n : 'no') + ' ' + word + (n === 1 ? '' : 's');

function note(plan) {
  const text = [plan.held && (plan.by_person ? 'held by you' : 'held by the agent'), BARRED[plan.barred]]
    .filter(Boolean).join(', ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function renderStanding() {
  const plan = S.game && S.status ? S.status.plan : null;
  el.standing.hidden = !plan;
  if (!plan) return;
  setText(el.standingCount, count(plan.rules, 'rule') + ', ' + count(plan.orders, 'order'));
  setText(el.standingNote, note(plan));
  el.standing.dataset.held = plan.held ? '1' : '0';
  el.planHold.hidden = !!(plan.held && plan.by_person);
  el.planHold.title = plan.held ? OWN : HOLD;
  el.planGo.hidden = !plan.held;
}

// aria-busy, not disabled: a disabled button would drop the keyboard's focus
async function press(button, hold) {
  if (posting || !(S.status && S.status.plan)) return;
  posting = true;
  const focused = document.activeElement === button;
  button.setAttribute('aria-busy', 'true');
  try {
    const r = await post('api/plan', {headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({hold})}, 10000);
    let d = null;
    try { d = await r.json(); } catch (_) { d = {error: page.words.answered + r.status}; }
    if (d.error) say('Not done: ' + d.error, 'err');
    else if (S.status) S.status.plan = d.plan;
  } catch (e) {
    say(page.words.pressFailed + (e && e.message || e) + ')', 'err');
  } finally {
    posting = false;
    button.removeAttribute('aria-busy');
    renderStanding();
    // the pressed button may be gone: the keyboard goes to the one that is left
    if (focused && button.hidden && [button, document.body].includes(document.activeElement)) {
      (button === el.planHold ? el.planGo : el.planHold).focus();
    }
  }
}

export function initStanding() {
  el.planHold.addEventListener('click', () => press(el.planHold, true));
  el.planGo.addEventListener('click', () => press(el.planGo, false));
}
