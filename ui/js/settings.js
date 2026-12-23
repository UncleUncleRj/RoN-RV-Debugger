// RoN-RV-Debugger window: Settings. The host's settings (through GET/PUT /host/settings, without "window" and
// "prefs") and the window's own choices (sound and theater mode, Who plays, the Recording default,
// the debug sessions' Start with Steam and Show errors in the game, the mark key, the severe mark key and their
// sound, kept in the prefs), plus the folders the host opens in Explorer and a way back into the setup.
import {prefs, request, why, openFolder} from './api.js';

// the agent's models, the default first; an earlier setting's "default" runs Opus, so the list shows it as Opus
const MODELS = ['haiku', 'sonnet', 'opus'];
const modelOf = (v) => (v === 'default' ? 'opus' : MODELS.includes(v) ? v : 'haiku');
// the mark key: a chord the host can register (MarkKey.Parse): Ctrl, Alt, Shift, Win and one of these keys
const MARK_DEFAULT = 'Ctrl+Shift+F9';
const SEVERE_DEFAULT = 'Ctrl+Shift+F10';
const SEVERE_FALLBACK = 'Ctrl+Shift+F11';
// the severe mark key: the one stored, else the default; a stored mark key on the severe key's default
// (Ctrl+Shift+F10) keeps it, and the severe key's default moves to the next free chord (MarkKey.SevereFallback)
export function severeKeyFor(mark, stored, byDefault) {
  if (stored) return String(stored);
  const d = String(byDefault || SEVERE_DEFAULT);
  return d === mark ? SEVERE_FALLBACK : d;
}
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
    severeKey: $('setSevereKey'), severeReset: $('setSevereReset'), severeHint: $('setSevereHint'),
  };
  let busy = false;
  const markDefault = () => String((info() || {}).markKey || MARK_DEFAULT);
  const severeDefault = () => severeKeyFor(markBox.value(), '', (info() || {}).severeKey);

  // a key box (the mark key, the severe mark key): a click (or focus) listens for the next chord; Escape leaves it
  // as it was. input: the text box that shows the chord; reset: its Default button; hint: the line under it, which
  // shows a problem in place of its own text; name: 'mark key' or 'severe mark key', for the messages;
  // byDefault(): the default chord; other(): the other box's chord, which this one may not take.
  function keyBox(input, reset, hint, name, byDefault, other) {
    const hintText = hint.textContent;
    let before = '';
    const box = {
      msg(text) {
        hint.textContent = text || hintText;
        if (text) input.dataset.bad = '1'; else delete input.dataset.bad;
      },
      // the chord to keep: the one shown, or the one before a capture still listening
      value: () => (input.dataset.capturing ? before : input.value),
      set(v) { input.value = v; delete input.dataset.capturing; box.msg(''); },
    };
    input.addEventListener('focus', () => {
      before = input.value;
      input.dataset.capturing = '1';
      input.value = 'Press the keys…';
    });
    input.addEventListener('blur', () => {
      if (input.dataset.capturing) { input.value = before; delete input.dataset.capturing; }
    });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Tab') return;
      e.preventDefault();
      e.stopPropagation();
      if (e.key === 'Escape') { input.blur(); return; }
      const key = markKeyName(e);
      if (!key) {
        if (!['Control', 'Alt', 'Shift', 'Meta'].includes(e.key)) box.msg('That key cannot be the ' + name + ': use F1–F24, a letter, a digit, Pause, Scroll Lock, Insert, Home, End, Page Up or Page Down.');
        return;
      }
      const chord = [e.ctrlKey && 'Ctrl', e.altKey && 'Alt', e.shiftKey && 'Shift', e.metaKey && 'Win', key]
        .filter(Boolean).join('+');
      const bad = markKeyProblem(chord) || (chord === other() ? chord + ' is the ' +
        (name === 'mark key' ? 'severe mark key' : 'mark key') + ' already: choose another.' : '');
      if (bad) { box.msg(bad); return; }
      before = chord;
      box.set(chord);
    });
    reset.addEventListener('click', () => {
      const v = byDefault();
      if (v === other()) { box.msg(v + ' is the ' + (name === 'mark key' ? 'severe mark key' : 'mark key') + ' now: change that one first.'); return; }
      box.set(v);
    });
    return box;
  }
  const markBox = keyBox(el.markKey, el.markReset, el.markHint, 'mark key', markDefault, () => severeBox.value());
  const severeBox = keyBox(el.severeKey, el.severeReset, el.severeHint, 'severe mark key', severeDefault,
    () => markBox.value());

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
    el.model.value = modelOf(s.agentModel);
    el.claudePath.value = s.claudePath || '';
    el.ownSetup.checked = !!s.useOwnClaudeSetup;
    el.muted.checked = viewer.isMuted();
    el.theater.checked = viewer.isTheater();
    for (const r of el.dlg.querySelectorAll('input[name="setWho"]')) r.checked = r.value === viewer.getWho();
    el.recording.checked = prefs.get('recordingDefault', true) !== false;
    el.steam.checked = prefs.get('startWithSteam', true) !== false;
    el.gameLines.checked = prefs.get('gameLines', true) !== false;
    markBox.set(viewer.markKey());
    severeBox.set(viewer.severeKey());
    el.markSound.checked = prefs.get('markSound', true) !== false;
    const i = info();
    if (i.mode === 'standalone') el.about.textContent = 'The rondbg viewer, in your browser';
    else el.about.textContent = 'RoN-RV-Debugger ' + (i.version || '') + (i.build ? ', build ' + i.build : '') +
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
      if (info().mode !== 'standalone') {        // without the program only the page's own choices are here
        const r = await request('PUT', '/host/settings', next, 10000);
        if (!r.ok) throw new Error(why(r));
        setSettings(r.data && typeof r.data === 'object' ? r.data : next);
      }
      viewer.setMuted(el.muted.checked);
      viewer.setTheater(el.theater.checked);
      const who = el.dlg.querySelector('input[name="setWho"]:checked');
      if (who) viewer.setWho(who.value);
      prefs.set('recordingDefault', el.recording.checked);
      prefs.set('startWithSteam', el.steam.checked);
      prefs.set('gameLines', el.gameLines.checked);
      const key = markBox.value(), severe = severeBox.value();
      const markChanged = key !== viewer.markKey() || severe !== viewer.severeKey() ||
        el.markSound.checked !== (prefs.get('markSound', true) !== false);
      if (key && !markKeyProblem(key) && key !== severe) prefs.set('markKey', key);
      if (severe && !markKeyProblem(severe) && key !== severe) prefs.set('severeKey', severe);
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
