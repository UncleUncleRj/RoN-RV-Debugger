// The model question when the program was opened by hand (/host/info askModel): Haiku 5.5 (the default, medium
// token use), Sonnet 5.5 (heavy) or Opus 5.5 (extreme), one above the other. A pick saves the agentModel setting as
// its own model, as Settings does; Escape keeps the current one. Either way the host is told (POST
// /host/model-asked), so the question comes once per start.
import {request, why} from './api.js';

const $ = (id) => document.getElementById(id);

export function startModelAsk({getSettings, setSettings}) {
  const dlg = $('modelDlg'), form = $('modelForm'), msg = $('modelMsg');
  const picks = [$('modelHaiku'), $('modelSonnet'), $('modelOpus')];
  let done = null;

  function finish() {
    request('POST', '/host/model-asked', {}, 10000).catch(() => {});
    if (dlg.open) dlg.close();
    const d = done;
    done = null;
    if (d) d();
  }

  async function choose(model) {
    for (const b of picks) b.disabled = true;
    msg.textContent = '';
    try {
      const r = await request('PUT', '/host/settings', {agentModel: model}, 10000);
      if (!r.ok || !r.data) throw new Error(why(r));
      setSettings(r.data);
      finish();
    } catch (e) {
      msg.textContent = 'The choice was not saved: ' + e.message + '.';
      msg.dataset.kind = 'err';
      for (const b of picks) b.disabled = false;
    }
  }

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const pick = e.submitter && e.submitter.value;
    if (pick) choose(pick);
  });
  dlg.addEventListener('cancel', (e) => {           // Escape: the current setting stays
    e.preventDefault();
    if (!picks[0].disabled) finish();
  });

  // Opens the question; resolves once it is answered or closed.
  function ask() {
    // an earlier setting's "default" runs Opus; an unknown or missing one means the default, Haiku
    const stored = getSettings().agentModel;
    const current = stored === 'default' ? 'opus' : picks.some((b) => b.value === stored) ? stored : 'haiku';
    for (const b of picks) {
      b.disabled = false;
      if (b.value === current) b.dataset.current = ''; else delete b.dataset.current;
    }
    msg.textContent = '';
    return new Promise((ok) => {
      done = ok;
      dlg.showModal();
      (picks.find((b) => b.value === current) || picks[0]).focus();
    });
  }

  return {ask};
}
