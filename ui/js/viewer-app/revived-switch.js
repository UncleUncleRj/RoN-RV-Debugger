// The RoN: Revived switch in the toolbar and its window (docs/revived-switch.md).
import {el, S} from '../viewer-core/state.js';
import {setText} from '../viewer-core/format.js';
import {post} from '../viewer-core/requests.js';
import {dlgMsg, openDialog} from '../viewer-core/setup-windows.js';
import {holdWait, say} from './toolbar.js';
import {grantFront, youPlays} from './you-play.js';

// The setting the next start uses, from status.revived (the engine reads plugins\load-order.txt); the person's alone.
// With no game a flip saves it at once. With a game running the window asks first: Apply & Restart, Apply & Wait or
// Cancel; in a multiplayer game Apply & Restart says the goodbye in the chat before the game closes.
let rvBusy = false, rvWant = null;
function rvState() { return (S.status || {}).revived || null; }
export function renderRevived() {
  const st = S.status || {}, r = rvState();
  el.revived.hidden = !(r && r.installed);
  if (el.revived.hidden) return;
  const on = r.on !== false;
  el.revived.dataset.on = on ? '1' : '0';
  el.rvSwitch.setAttribute('aria-checked', on ? 'true' : 'false');
  el.rvSwitch.setAttribute('aria-label', 'RoN: Revived ' + (on ? 'on' : 'off') + ' at the next start');
  if (r.pending) el.revived.dataset.pending = '1'; else delete el.revived.dataset.pending;
  // the installed version: shown while the switch stands alone (no game, so no plugins pill to name it)
  setText(el.rvVer, r.version ? ' ' + r.version : '');
  const why = !r.available ? (r.reason || 'RoN: Revived is not installed as a plugin')
    : !S.connected ? 'The engine is not connected'
    : st.busy ? 'Wait until the debugger has finished what it is doing' : '';
  el.rvSwitch.disabled = !!why || rvBusy;
  el.revived.title = why || 'RoN: Revived' + (r.version ? ' ' + r.version : '') + ' is ' + (on ? 'on' : 'off') +
    ' for the next start' +
    (r.pending ? ': the running game started with it ' + (on ? 'off' : 'on') + ' and keeps that until it restarts'
      : '') + '. Click to turn it ' + (on ? 'off' : 'on') + '.';
}
function flipRevived(want) {
  const r = rvState();
  if (!r || !r.available || rvBusy || (S.status || {}).busy || want === (r.on !== false)) return;
  if (!S.game) { applyRevived(want, 'write'); return; }
  rvWant = want;
  setText(el.rvTitle, (want ? 'Enable' : 'Disable') + ' RoN: Revived');
  el.rvByeRow.hidden = !r.multiplayer;
  el.rvBye.value = r.goodbye || '';
  dlgMsg(el.rvMsg, '');
  openDialog(el.rvDlg);
  el.rvCancel.focus();        // a held Enter on the switch repeats into here: never onto Apply & Restart
}
function rvDialogButtons(disabled) {
  for (const b of [el.rvRestart, el.rvWait, el.rvCancel]) b.disabled = disabled;
}
async function applyRevived(want, action) {
  if (rvBusy) return;
  const r = rvState() || {};
  const inDialog = el.rvDlg.open;
  const word = want ? 'on' : 'off';
  const body = {on: want, action};
  const bye = action === 'restart' && r.multiplayer;
  if (bye) body.goodbye = el.rvBye.value;
  rvBusy = true; rvDialogButtons(true); renderRevived();
  if (inDialog) dlgMsg(el.rvMsg, action === 'restart' ? 'Applying and restarting…' : 'Applying…');
  try {
    if (action === 'restart' && youPlays()) await grantFront();
    const res = await post('api/revived', {headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body)}, 15000);
    let d = null;
    try { d = await res.json(); } catch (_) { d = {error: 'the engine answered ' + res.status}; }
    if (d.error) {
      if (inDialog) dlgMsg(el.rvMsg, 'Not applied: ' + d.error, 'err');
      else say('RoN: Revived not changed: ' + d.error, 'err');
      return;
    }
    if (S.status && S.status.revived) {
      const loaded = S.status.revived.loaded;
      S.status.revived = Object.assign({}, S.status.revived, {on: want,
        pending: !!S.game && loaded !== null && loaded !== undefined && loaded !== want});
    }
    if (inDialog) closeRevived();
    if (action === 'restart') {
      holdWait('revived');
      say((bye && String(body.goodbye || '').trim() ? 'Saying goodbye in the chat, then restarting'
        : 'Restarting') + ' the game with RoN: Revived ' + word + '…', 'busy');
    } else if (S.game) {
      say('RoN: Revived is ' + word + ' for the next start. The running game keeps going until you end or ' +
        'restart it.', 'ok');
    } else {
      say('RoN: Revived is ' + word + '. The next start ' + (want ? 'loads it.' : 'loads the stock game.'), 'ok');
    }
  } catch (e) {
    const text = 'RoN: Revived not changed: the engine did not answer (' + (e && e.message || e) + ')';
    if (inDialog) dlgMsg(el.rvMsg, text, 'err'); else say(text, 'err');
  } finally {
    rvBusy = false; rvDialogButtons(false); renderRevived();
  }
}
function closeRevived() {
  rvWant = null;
  if (typeof el.rvDlg.close === 'function') el.rvDlg.close(); else el.rvDlg.removeAttribute('open');
}

export function initRevivedSwitch() {
  el.rvSwitch.addEventListener('click', () => flipRevived((rvState() || {}).on === false));
  // the tail's name is part of the control, as a label is: a click on it flips the switch (the switch keeps the focus)
  el.revived.querySelector('.rv-name').addEventListener('click', () => {
    if (!el.rvSwitch.disabled) { el.rvSwitch.focus(); el.rvSwitch.click(); }
  });
  el.rvForm.addEventListener('submit', (e) => { e.preventDefault(); if (rvWant !== null) applyRevived(rvWant, 'restart'); });
  el.rvWait.addEventListener('click', () => { if (rvWant !== null) applyRevived(rvWant, 'write'); });
  el.rvCancel.addEventListener('click', () => { if (!rvBusy) closeRevived(); });
  el.rvDlg.addEventListener('cancel', (e) => { if (rvBusy) e.preventDefault(); });
  // the close event comes a moment after close(): when the popup has opened again by then (Cancel, then the switch at
  // once), this event belongs to the earlier popup and must not clear the new one's choice
  el.rvDlg.addEventListener('close', () => {
    if (el.rvDlg.open) return;
    rvWant = null;
    if (!el.rvSwitch.disabled) el.rvSwitch.focus();
  });
  el.rvDlg.addEventListener('click', (e) => {
    // a click on the backdrop (outside the window's box) cancels, as Esc does
    if (e.target !== el.rvDlg || rvBusy) return;
    const b = el.rvDlg.getBoundingClientRect();
    if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom) closeRevived();
  });
}
