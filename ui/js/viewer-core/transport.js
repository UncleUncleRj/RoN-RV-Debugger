// The play controls on the picture: pause / play and the game speed, in solo matches only (multiplayer keeps every
// player at the same pace).
import {el, S} from './state.js';
import {isNum, setText} from './format.js';
import {page, say} from './page.js';
import {post} from './requests.js';

// the game's speed names; a page's battleCatalog replaces them with the game's own (setSpeedNames)
export let speedNames = ['Very Slow', 'Slow', 'Normal', 'Fast'];
export function setSpeedNames(names) { speedNames = names; }
let ctlBusy = false;
export function renderTransport() {
  const g = S.game, st = S.status || {};
  el.transport.hidden = !g;
  if (!g) return;
  const mp = !!g.mp || !!st.online;
  const playing = !!g.playing;
  const speed = isNum(g.speed) ? g.speed : null;
  const can = playing && !mp && !ctlBusy && !st.busy && S.connected;
  el.play.disabled = !can;
  el.slower.disabled = !can || speed === null || speed <= 0;
  el.faster.disabled = !can || speed === null || speed >= speedNames.length - 1;
  const paused = !!g.paused;
  el.play.dataset.state = paused ? 'paused' : 'running';
  const label = paused ? 'Play' : 'Pause';
  if (el.play.getAttribute('aria-label') !== label) el.play.setAttribute('aria-label', label);
  el.play.title = label + ' (Space)';
  el.transport.dataset.lock = mp ? 'mp' : !playing ? 'menu' : '';
  let name;
  if (mp) name = 'Multiplayer';
  else if (!playing) name = 'Not in a match';
  else name = speed === null ? '–' : (speedNames[speed] || 'Speed ' + speed);
  setText(el.speedName, name);
  el.gauge.title = mp ? 'Pause and game speed are off in multiplayer: every player keeps the same pace'
    : !playing ? 'Pause and game speed work once a match plays'
    : 'Game speed ' + name + (speed !== null ? ', ' + (speed + 1) + ' of ' + speedNames.length : '');
  const notches = el.gauge.querySelectorAll('.tp-notches i');
  notches.forEach((n, i) => { n.className = playing && !mp && speed !== null && i <= speed ? 'on' : ''; });
  el.transport.dataset.paused = paused && playing ? '1' : '';
}
export async function control(action) {
  if (ctlBusy) return;
  ctlBusy = true; renderTransport();
  try {
    const r = await post('api/control', {headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action})}, 15000);
    let d = null;
    try { d = await r.json(); } catch (_) { d = {error: page.words.answered + r.status}; }
    if (d.error) say('Not done: ' + d.error, 'err');
    else if (S.game) {
      S.game = Object.assign({}, S.game, {paused: d.paused, speed: isNum(d.speed) ? d.speed : S.game.speed});
      if (el.shotmsg.dataset.kind === 'err') say('', '');
    }
  } catch (e) {
    say(page.words.controlFailed + (e && e.message || e) + ')', 'err');
  } finally {
    ctlBusy = false; renderTransport(); page.afterControl();
  }
}

export function initTransport() {
  el.play.addEventListener('click', () => control('toggle'));
  el.slower.addEventListener('click', () => control('slower'));
  el.faster.addEventListener('click', () => control('faster'));
}
