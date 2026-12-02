// RoN-RV-Debugger window: Settings. The host's settings (contract C6, through GET/PUT /host/settings, without
// "window" and "prefs") and the window's own choices (sound and theater mode, kept in the prefs), plus the
// folders the host opens in Explorer and a way back into the setup.
import {request, why, openFolder} from './api.js';

const MODELS = ['default', 'sonnet', 'opus', 'haiku'];

export function startSettings({getSettings, setSettings, info, viewer, openSetup}) {
  const $ = (id) => document.getElementById(id);
  const el = {
    dlg: $('settingsDlg'), form: $('settingsForm'), about: $('aboutLine'), msg: $('settingsMsg'),
    gameDir: $('setGameDir'), workspace: $('setWorkspace'), rerun: $('setRerun'), autoPlay: $('setAutoPlay'),
    startAgent: $('setStartAgent'), model: $('setModel'), claudePath: $('setClaudePath'), ownSetup: $('setOwnSetup'),
    muted: $('setMuted'), theater: $('setTheater'), cancel: $('settingsCancel'), save: $('settingsSave'),
    opener: $('settingsBtn'),
  };
  let busy = false;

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
