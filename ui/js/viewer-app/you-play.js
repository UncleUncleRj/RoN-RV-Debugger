// You play: while the person plays a game themselves, the You card in the picture's place (no picture or sound
// stream), the mark keys the host registers, Mark now, Severe mark, Bring game to front and opening folders.
import {prefs, request, why} from '../api.js';
import {severeKeyFor} from '../settings.js';
import {el, S} from '../viewer-core/state.js';
import {gameTime, h, isNum, num, setText} from '../viewer-core/format.js';
import {isFullscreen, toggleFullscreen} from '../viewer-core/fullscreen.js';
import {press} from '../viewer-core/match-buttons.js';
import {talkHint} from '../viewer-core/talk.js';
import {engineJson, host, hostPost} from './host.js';
import {say} from './toolbar.js';
import {renderPicState} from './status.js';

// the picture and sound streams: for a game the agent plays, not for one the person plays in its own window
export function youPlays() { return !!S.game && !!S.status && S.status.player === 'you'; }
export function wantStream() { return !!S.game && !youPlays(); }

// You play: the card in the picture's place, and the mark key
// While the person plays a game themselves (status.player 'you'), the engine's Recorder card (status.you) shows
// what is being kept. After the end the card stays with where it all went, until the next game or Back to the
// viewer; an engine that drops the card at the end leaves the last one we saw, marked as ended.
const MARK_DEFAULT = 'Ctrl+Shift+F9', SEVERE_DEFAULT = 'Ctrl+Shift+F10';
export const markKey = () => String(prefs.get('markKey', host.markKeyDefault || MARK_DEFAULT) || MARK_DEFAULT);
export const severeKey = () => severeKeyFor(markKey(), prefs.get('severeKey', ''), host.severeKeyDefault || SEVERE_DEFAULT);
const markSound = () => prefs.get('markSound', true) !== false;
function lastText(last) {
  if (!last) return 'None yet';
  if (typeof last === 'string') return last;
  const at = isNum(last.frame) ? gameTime(last.frame) + ' ' : '';
  return at + [last.kind, last.text].filter(Boolean).join(': ');
}
export function renderYou() {
  const st = S.status || {};
  let c = st.you || null;
  if (c) S.youLast = c;
  else if (S.youLast && !S.game) {
    // the engine dropped the card: keep the last one, ended
    if (!S.youLast.ended) S.youLast = Object.assign({}, S.youLast, {ended: 'the game closed'});
    c = S.youLast;
  } else if (S.game) S.youLast = null;
  const runKey = c ? String(c.run || '') : null;
  const show = !!c && runKey !== S.youDismissed && (st.player === 'you' ? !!S.game || !!c.ended : !!c.ended && !S.game);
  const was = S.youShown;
  S.youShown = show;
  el.youCard.hidden = !show;
  if (show) el.screen.dataset.you = '1'; else delete el.screen.dataset.you;
  if (!show) { if (was) renderPicState(); return; }
  const ended = !!c.ended;
  el.youCard.dataset.state = ended ? 'ended' : 'playing';
  el.youRec.dataset.on = c.recording ? '1' : '0';
  setText(el.youRecText, ended ? (c.recording ? 'Recorded' : 'Not recorded') : (c.recording ? 'Recording' : 'Not recording'));
  el.youRec.title = c.recording ? 'The game’s own recording of each match goes into the run folder'
    : 'Recording is off: no replay; the timeline, the logs and the screenshots are kept all the same';
  const atMenu = S.game && !S.game.playing;
  setText(el.youTitle, ended ? 'Your game ended' : atMenu ? 'The game is yours, at its menus'
    : 'You are playing in the game window');
  setText(el.youSub, ended
    ? 'It ended: ' + c.ended + '. The agent has been told where the logs are; it reviews them when you ask.'
    : atMenu ? 'It runs in its own window. Start a match there; the debugger records each one, and the agent keeps ' +
      'its hands off.'
      : 'The agent keeps its hands off. Everything about the match goes into its run folder, for the agent to ' +
        'review when you ask.');
  setText(el.youLines, num(c.lines));
  setText(el.youWarnings, num(c.warnings));
  if (isNum(c.warnings) && c.warnings > 0) el.youWarnBox.dataset.some = '1'; else delete el.youWarnBox.dataset.some;
  setText(el.youShots, num(c.shots));
  const lt = lastText(c.last);
  setText(el.youLastText, lt);
  el.youLast.title = c.last ? lt : '';
  setText(el.youKeyName, markKey());
  setText(el.youSevereKeyName, severeKey());
  el.youKey.hidden = ended;
  el.youPlayActs.hidden = ended;
  el.youEndActs.hidden = !ended;
  el.youRunLine.hidden = !c.run;
  setText(el.youRun, c.run || '');
  if (!was) renderPicState();
}
// the mark keys (the mark key and the severe mark key): registered by the host while a game the person plays
// runs, and given back once it ends. markOn: 'mark|severe' as registered, or null.
let markOn = null, markBusy = false, markFailed = null;
const markWant = () => (host.markKeys !== false && youPlays() ? markKey() + '|' + severeKey() : null);
export async function syncMarkKey(force) {
  const want = markWant();
  if (markBusy || (want === markOn && !force)) return;
  markBusy = true;
  try {
    if (markOn && (force || want !== markOn)) {
      const [k, sk] = markOn.split('|');
      await request('POST', '/host/markkey', {on: false, key: k, severeKey: sk, sound: markSound()}, 8000).catch(() => null);
      markOn = null;
    }
    if (want) {
      const [k, sk] = want.split('|');
      const r = await request('POST', '/host/markkey', {on: true, key: k, severeKey: sk, sound: markSound()}, 8000);
      markOn = want;          // a refused key is not tried again until it changes: the card's buttons still work
      const d = r.data || {};
      if (!r.ok || !r.data || d.ok === false || d.error) {
        markFailed = want;
        say('The mark key ' + k + ' did not register: ' + (d.error || why(r)) +
          '. Choose another in Settings; Mark now on the card still works.', 'err');
      } else if (d.severeError) {
        markFailed = want;
        say('The severe mark key ' + sk + ' did not register: ' + d.severeError +
          ' Choose another in Settings; Severe mark on the card still works.', 'err');
      } else markFailed = null;
    }
  } catch (e) {
    markOn = want;
    say('The mark keys did not register: ' + (e && e.message || e) + '. The card\'s Mark now and Severe mark still work.', 'err');
  } finally {
    markBusy = false;
    if (markWant() !== markOn) setTimeout(syncMarkKey, 0);
  }
}
// foreground rights for the game before a You start or Bring game to front (Windows refuses a window that
// takes the front unasked); a refusal here only means the game may open behind this window
export async function grantFront() {
  if (host.markKeys === false) return false;           // no program to pass its foreground on
  try { await hostPost('/host/foreground'); return true; } catch (_) { return false; }
}
// Severe mark (the You card; the debug status in the agent's games): an incident folder with a dump, and the
// agent's guess. The answer shows in the status line and the debug status, never as a toast.
async function severeMark(btn) {
  btn.disabled = true;
  try {
    const d = await engineJson('api/mark', {severe: true}, 20000);
    if (d.error) say('Not saved: ' + d.error, 'err');
    else {
      const where = (d.lines || []).find((l) => /^saved in /.test(l));
      say('Severe mark ' + (where || 'saved') + ': a folder with a dump; the agent writes its guess there.', 'ok');
    }
  } catch (e) {
    say('Not saved: the engine did not answer (' + (e && e.message || e) + ')', 'err');
  } finally {
    btn.disabled = false;
  }
}
export async function openIn(what, path, label) {
  if (!path) return;
  try {
    await hostPost('/host/open', {what, path});
    say('Opened the ' + label + ' in Explorer.', 'ok');
  } catch (e) {
    el.shotmsg.dataset.kind = 'err';
    el.shotmsg.replaceChildren('The ' + label + ' did not open (' + (e && e.message || e) + '). It is ', h('code', null, path));
  }
}

export function initYouPlay() {
  el.youFront.addEventListener('click', async () => {
    el.youFront.disabled = true;
    try {
      await grantFront();
      const d = await engineJson('api/front');
      if (d.error) say('The game window did not come to the front: ' + d.error, 'err');
      else say('', '');
    } catch (e) {
      say('The game window did not come to the front: ' + (e && e.message || e), 'err');
    } finally {
      el.youFront.disabled = false;
    }
  });
  el.youMark.addEventListener('click', async () => {
    el.youMark.disabled = true;
    try {
      const d = await engineJson('api/mark', {}, 15000);
      if (d.error) say('Not marked: ' + d.error, 'err');
      else say('Marked: a screenshot of this moment, with the seconds before it, and a line in the timeline.', 'ok');
    } catch (e) {
      say('Not marked: the engine did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      el.youMark.disabled = false;
    }
  });
  el.youSevere.addEventListener('click', () => severeMark(el.youSevere));
  el.dbgMark.addEventListener('click', () => severeMark(el.dbgMark));
  el.dbgOpen.addEventListener('click', () => openIn('run', el.dbgOpen.dataset.path, 'session folder'));
  el.dbgLastOpen.addEventListener('click', () => openIn('incident', el.dbgLastOpen.dataset.path, 'problem\'s folder'));
  el.youEnd.addEventListener('click', () => press('end'));
  el.youReview.addEventListener('click', async () => {
    if (isFullscreen()) await toggleFullscreen();       // full screen has no Talk box
    el.talkText.value = 'Review my last match';
    el.talkText.dispatchEvent(new Event('input'));
    el.talkText.focus();
    el.talkText.setSelectionRange(el.talkText.value.length, el.talkText.value.length);
    talkHint('Press Enter to send it. The agent reads summary.txt in the run folder first.');
  });
  el.youOpen.addEventListener('click', async () => {
    const run = S.youLast && S.youLast.run;
    if (!run) return;
    try {
      await hostPost('/host/open', {what: 'run', path: run});
      say('Opened the run folder in Explorer.', 'ok');
    } catch (e) {
      el.shotmsg.dataset.kind = 'err';
      el.shotmsg.replaceChildren('The run folder did not open (' + (e && e.message || e) + '). It is ',
        h('code', null, run));
    }
  });
  el.youClose.addEventListener('click', () => {
    S.youDismissed = S.youLast ? String(S.youLast.run || '') : null;
    renderYou();
    el.newBtn.focus();
  });
}
