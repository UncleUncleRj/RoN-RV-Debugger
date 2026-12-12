// The two switches: Play (Wire | Hybrid | LMH) and Matrix Vision (on | off)
// Play is how the agent acts: Play-by-Wire only through the engine (orders, button presses, the camera, pause;
// in a match and on the Conquer the World map the mouse and keys are refused), Hybrid by orders first and the
// mouse and keys only when no order can do it (each such step marked by hand), Play-by-LMH only by the mouse and
// keys. Matrix Vision is what it may know: on, everything the engine knows; off, only what the player's
// side could see. Only the person switches. Every start is on Hybrid; single player with Matrix Vision
// on, online with it off. Online, turning Matrix Vision on takes a second click within ARM_MS after a
// warning, and the switch shows honey while it stays on; a game that stops being online disarms it. Play has no
// such guard: no position gives the agent more online than Hybrid, where online games start. What the two make
// together (CAPTIONS, the engine's rules.CAPTIONS word for word: tests/test_ui_captions.py) is in the tooltip of
// every part of both, in the message after a change, and in the New battle window (a line in the toolbar would
// cost the status line a row once a game's facts show).
import {el, S, ARM_MS} from '../viewer-core/state.js';
import {post} from '../viewer-core/requests.js';
import {say} from './toolbar.js';
import {youPlays} from './you-play.js';

const CAPTIONS = {
  'wire-insight': 'Gives orders only; knows only what you can see',
  'wire-engine': 'Gives orders only; sees everything',
  'hybrid-insight': 'Gives orders, uses the mouse when it must; knows only what you can see',
  'hybrid-engine': 'Gives orders, uses the mouse when it must; sees everything',
  'lmh-insight': 'Plays by mouse and keys; knows only the screen',
  'lmh-engine': 'Plays by mouse and keys; may read the whole engine',
};
const PLAY_DONE = {
  wire: 'Switched to Play-by-Wire: in a match the agent acts only through the engine; the mouse and keys are refused.',
  hybrid: 'Switched to Hybrid: the agent gives orders first and uses the mouse and keys only when no order can do it.',
  lmh: 'Switched to Play-by-LMH: in a match the agent acts by mouse and hotkeys only.',
};
const SIGHT_DONE = {
  engine: 'Turned Matrix Vision on: the agent may know everything the engine knows.',
  insight: 'Turned Matrix Vision off: in a match the agent knows only what the player could see.',
};
const SIGHT_WARN = 'This is an online game: Matrix Vision lets the agent know what the other players ' +
  'cannot see. Keep it off. Click again within 4 s to turn it on anyway.';
const playNow = () => { const m = (S.status || {}).play_mode; return CAPTIONS[m + '-engine'] ? m : 'hybrid'; };
const sightNow = () => ((S.status || {}).sight === 'insight' ? 'insight' : 'engine');
export const caption = (play, sight) => CAPTIONS[(play || playNow()) + '-' + (sight || sightNow())];
const lower = (t) => t.charAt(0).toLowerCase() + t.slice(1);
let playBusy = false, sightBusy = false, sightArmed = 0;
function sightDisarm() {
  clearTimeout(sightArmed); sightArmed = 0;
  if (el.shotmsg.textContent === SIGHT_WARN) say('', '');
}
// one switch's request: the engine answers with the field's new value, or an error that says why not
async function sendSwitch(path, body, field, what, done) {
  try {
    const r = await post(path, {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}, 10000);
    let d = null;
    try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
    if (d.error) { say(what + ' not changed: ' + d.error, 'err'); return; }
    S.status = Object.assign({}, S.status, {[field]: d[field]});
    say((done[d[field]] || '') + ' The agent now ' + lower(caption()) + '.', 'ok');
  } catch (e) {
    say(what + ' not changed: the engine did not answer (' + (e && e.message || e) + ')', 'err');
  }
}
async function setPlay(want) {
  if (want === playNow() || playBusy || !PLAY_DONE[want]) return;
  playBusy = true; renderPlayMode();
  try { await sendSwitch('api/playmode', {mode: want}, 'play_mode', 'Play', PLAY_DONE); }
  finally { playBusy = false; renderPlayMode(); }
}
async function setSight(want) {
  if (want === sightNow() || sightBusy) return;
  if (want === 'engine' && (S.status || {}).online && !sightArmed) {
    sightArmed = setTimeout(() => { sightDisarm(); renderPlayMode(); }, ARM_MS);
    say(SIGHT_WARN, 'err');
    renderPlayMode();
    return;
  }
  clearTimeout(sightArmed); sightArmed = 0;      // the second click: the warning has done its work
  sightBusy = true; renderPlayMode();
  try { await sendSwitch('api/knowledge', {sight: want}, 'sight', 'Matrix Vision', SIGHT_DONE); }
  finally { sightBusy = false; renderPlayMode(); }
}
// every part of both switches says what the two make together: its own text (kept at init), then the combination
let switchParts = [];
// A Main Menu start for the agent locks Play on LMH while no battle runs (the engine's play_locked); while the
// person plays (You), neither switch applies: both rest, disabled, and say why
const PLAY_LOCK_REASON = 'Play-by-LMH until a battle starts (a Main Menu start)';
const YOU_SWITCH_REASON = 'You are playing this game yourself: the agent’s switches do not apply';
export function renderPlayMode() {
  const st = S.status || {}, online = !!st.online, play = playNow(), sight = sightNow();
  if (sightArmed && !online) sightDisarm();
  el.playmode.dataset.mode = play;
  for (const b of el.playmode.querySelectorAll('.seg-btn')) {
    b.setAttribute('aria-pressed', b.dataset.mode === play ? 'true' : 'false');
    b.disabled = playBusy || !S.connected;
  }
  el.sightmode.dataset.sight = sight;
  if (online && sight === 'engine') el.sightmode.dataset.warn = '1'; else delete el.sightmode.dataset.warn;
  if (sightArmed) el.sightmode.dataset.armed = '1'; else delete el.sightmode.dataset.armed;
  el.smSwitch.setAttribute('aria-checked', sight === 'engine' ? 'true' : 'false');
  for (const b of el.sightmode.querySelectorAll('button')) b.disabled = sightBusy || !S.connected;
  const now = 'The agent now ' + lower(caption()) + '.';
  for (const b of switchParts) b.title = b.dataset.tip ? b.dataset.tip + '. ' + now : now;
  const you = youPlays();
  const locked = !you && !!st.play_locked;
  if (locked) el.playmode.dataset.locked = '1'; else delete el.playmode.dataset.locked;
  for (const g of [el.playmode, el.sightmode]) {
    if (you) g.dataset.you = '1'; else delete g.dataset.you;
  }
  if (locked || you) {
    for (const b of [el.playmode, ...el.playmode.querySelectorAll('button')]) {
      if (b.tagName === 'BUTTON') b.disabled = true;
      b.title = locked ? PLAY_LOCK_REASON : YOU_SWITCH_REASON;
    }
  }
  if (you) {
    for (const b of [el.sightmode, ...el.sightmode.querySelectorAll('button')]) {
      if (b.tagName === 'BUTTON') b.disabled = true;
      b.title = YOU_SWITCH_REASON;
    }
  }
}

export function initSwitches() {
  for (const b of el.playmode.querySelectorAll('.seg-btn')) b.addEventListener('click', () => setPlay(b.dataset.mode));
  for (const b of el.sightmode.querySelectorAll('button')) {
    b.addEventListener('click', () => setSight(sightNow() === 'engine' ? 'insight' : 'engine'));
  }
  switchParts = [el.playmode, el.sightmode].flatMap((g) => [g, ...g.querySelectorAll('button')]);
  for (const b of switchParts) b.dataset.tip = b.title || b.getAttribute('aria-label') || '';
}
