// RoN-RV-Debugger window: Settings. The host's settings (contract C6, through GET/PUT /host/settings, without
// "window" and "prefs") and the window's own choices (sound and theater mode, Who plays, the Recording default,
// the mark key and its sound, kept in the prefs), plus the folders the host opens in Explorer and a way back
// into the setup.
import {prefs, request, why, openFolder} from './api.js';

const MODELS = ['default', 'sonnet', 'opus', 'haiku'];
// the mark key: a chord the host can register (MarkKey.Parse): Ctrl, Alt, Shift, Win and one of these keys
const MARK_DEFAULT = 'Ctrl+Shift+F9';
const MARK_NAMED = {Pause: 'Pause', ScrollLock: 'ScrollLock', Insert: 'Insert', Home: 'Home', End: 'End',
  PageUp: 'PageUp', PageDown: 'PageDown'};
// the key's name in the chord, or null for a key the mark cannot use
function markKeyName(e) {
  const k = e.key;
  if (/^F([1-9]|1[0-9]|2[0-4])$/.test(k)) return k;
  if (MARK_NAMED[e.code]) return MARK_NAMED[e.code];
  if (/^Key[A-Z]$/.test(e.code)) return e.code.slice(3);
  if (/^Digit[0-9]$/.test(e.code)) return e.code.slice(5);
  return null;
}
// why a chord cannot be the mark key, or '' when it can
export function markKeyProblem(chord) {
  const parts = String(chord || '').split('+');
  const key = parts[parts.length - 1], mods = parts.slice(0, -1);
  if (!key) return 'Press a key.';
  if (key === 'F12' && !mods.length) return 'F12 is Steam’s screenshot key: add Ctrl, Alt or Shift, or choose another.';
  if (/^[A-Z0-9]$/.test(key) && !mods.some((m) => m === 'Ctrl' || m === 'Alt' || m === 'Win')) {
    return 'A letter or digit needs Ctrl, Alt or Win with it, or typing in the game would mark.';
  }
  return '';
}

export function startSettings({getSettings, setSettings, info, viewer, openSetup}) {
  const $ = (id) => document.getElementById(id);
  const el = {
    dlg: $('settingsDlg'), form: $('settingsForm'), about: $('aboutLine'), msg: $('settingsMsg'),
    gameDir: $('setGameDir'), workspace: $('setWorkspace'), rerun: $('setRerun'), autoPlay: $('setAutoPlay'),
    startAgent: $('setStartAgent'), model: $('setModel'), claudePath: $('setClaudePath'), ownSetup: $('setOwnSetup'),
    muted: $('setMuted'), theater: $('setTheater'), cancel: $('settingsCancel'), save: $('settingsSave'),
    opener: $('settingsBtn'), recording: $('setRecording'), markKey: $('setMarkKey'), markReset: $('setMarkReset'),
    markSound: $('setMarkSound'), markHint: $('setMarkHint'), steam: $('setSteam'), gameLines: $('setGameLines'),
  };
  let busy = false;
  const markDefault = () => String((info() || {}).markKey || MARK_DEFAULT);
  const markHint = el.markHint.textContent;

  // the mark key box: a click (or focus) listens for the next chord; Escape leaves it as it was
  let markBefore = '';
  function markMsg(text) {
    el.markHint.textContent = text || markHint;
    if (text) el.markKey.dataset.bad = '1'; else delete el.markKey.dataset.bad;
  }
  el.markKey.addEventListener('focus', () => {
    markBefore = el.markKey.value;
    el.markKey.dataset.capturing = '1';
    el.markKey.value = 'Press the keys…';
  });
  el.markKey.addEventListener('blur', () => {
    if (el.markKey.dataset.capturing) { el.markKey.value = markBefore; delete el.markKey.dataset.capturing; }
  });
  el.markKey.addEventListener('keydown', (e) => {
    if (e.key === 'Tab') return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === 'Escape') { el.markKey.blur(); return; }
    const key = markKeyName(e);
    if (!key) {
      if (!['Control', 'Alt', 'Shift', 'Meta'].includes(e.key)) markMsg('That key cannot be the mark key: use F1–F24, a letter, a digit, Pause, Scroll Lock, Insert, Home, End, Page Up or Page Down.');
      return;
    }
    const chord = [e.ctrlKey && 'Ctrl', e.altKey && 'Alt', e.shiftKey && 'Shift', e.metaKey && 'Win', key]
      .filter(Boolean).join('+');
    const bad = markKeyProblem(chord);
    if (bad) { markMsg(bad); return; }
    markMsg('');
    markBefore = chord;
    delete el.markKey.dataset.capturing;
    el.markKey.value = chord;
  });
  el.markReset.addEventListener('click', () => { el.markKey.value = markDefault(); markMsg(''); });

  function msg(text, kind) {
    el.msg.textContent = text || '';
    if (kind) el.msg.dataset.kind = kind; else delete el.msg.dataset.kind;
  }
  function fill() {
    const s = getSettings() || {};
    el.gameDir.textContent = s.gameDir || 'not set yet';
    el.workspace.textContent = s.workspaceDir || 'not set yet';
    el.autoPlay.checked = s.autoPlay !== false;
    el.startAgent.checked = s.startAgentWithGame !== false;
    el.model.value = MODELS.includes(s.agentModel) ? s.agentModel : 'default';
    el.claudePath.value = s.claudePath || '';
    el.ownSetup.checked = !!s.useOwnClaudeSetup;
    el.muted.checked = viewer.isMuted();
    el.theater.checked = viewer.isTheater();
    for (const r of el.dlg.querySelectorAll('input[name="setWho"]')) r.checked = r.value === viewer.getWho();
    el.recording.checked = prefs.get('recordingDefault', true) !== false;
    el.steam.checked = prefs.get('startWithSteam', true) !== false;
    el.gameLines.checked = prefs.get('gameLines', true) !== false;
    el.markKey.value = viewer.markKey();
    delete el.markKey.dataset.capturing;
    markMsg('');
    el.markSound.checked = prefs.get('markSound', true) !== false;
    const i = info();
    el.about.textContent = 'RoN-RV-Debugger ' + (i.version || '') + (i.build ? ', build ' + i.build : '') +
      (i.mode === 'browser' ? ', running in a browser' : '');
  }
  function open() {
    fill();
    msg('');
    if (!el.dlg.open) el.dlg.showModal();
  }
  function close() {
    if (el.dlg.open) el.dlg.close();
  }
  el.dlg.addEventListener('close', () => { if (el.opener) el.opener.focus(); });
  el.dlg.addEventListener('click', (e) => {
    // a click on the backdrop (outside the window's box) cancels, as Esc does
    if (e.target !== el.dlg) return;
    const r = el.dlg.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close();
  });
  el.cancel.addEventListener('click', close);
  el.rerun.addEventListener('click', () => { close(); openSetup(); });
  for (const b of el.dlg.querySelectorAll('[data-open]')) {
    b.addEventListener('click', async () => {
      try {
        await openFolder(b.dataset.open);
        msg('Opened in Explorer.', 'ok');
      } catch (e) {
        msg('Not opened: ' + e.message, 'err');
      }
    });
  }
  el.form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (busy) return;
    const current = Object.assign({}, getSettings() || {});
    delete current.window;
    delete current.prefs;
    const next = Object.assign(current, {
      autoPlay: el.autoPlay.checked,
      startAgentWithGame: el.startAgent.checked,
      agentModel: el.model.value,
      claudePath: el.claudePath.value.trim() || null,
      useOwnClaudeSetup: el.ownSetup.checked,
    });
    busy = true;
    el.save.disabled = true;
    msg('Saving…');
    try {
      const r = await request('PUT', '/host/settings', next, 10000);
      if (!r.ok) throw new Error(why(r));
      setSettings(r.data && typeof r.data === 'object' ? r.data : next);
      viewer.setMuted(el.muted.checked);
      viewer.setTheater(el.theater.checked);
      const who = el.dlg.querySelector('input[name="setWho"]:checked');
      if (who) viewer.setWho(who.value);
      prefs.set('recordingDefault', el.recording.checked);
      prefs.set('startWithSteam', el.steam.checked);
      prefs.set('gameLines', el.gameLines.checked);
      const key = el.markKey.dataset.capturing ? markBefore : el.markKey.value;
      const markChanged = key !== viewer.markKey() || el.markSound.checked !== (prefs.get('markSound', true) !== false);
      if (key && !markKeyProblem(key)) prefs.set('markKey', key);
      prefs.set('markSound', el.markSound.checked);
      if (markChanged) viewer.markKeyChanged();
      close();
      viewer.say('Settings saved.', 'ok');
    } catch (err) {
      msg('Not saved: ' + err.message, 'err');
    } finally {
      busy = false;
      el.save.disabled = false;
    }
  });

  return {open};
}
