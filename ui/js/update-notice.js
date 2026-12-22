// A newer release on GitHub, in the header's upper right (/host/info update, the host event {"type":"update"}).
// With a state, the program installs it: "New Update Available: <version>", the download's gauge and Apply & Restart
// (POST /host/update/apply). Without one, this copy cannot: "Update available: <version>" opens the release page in
// the browser (POST /host/open {"what":"update"}), as the offer of a failed download does.
import {request, why} from './api.js';

const $ = (id) => document.getElementById(id);
const BUSY = ['waiting', 'restarting'];          // pressed: the ring turns and more presses do nothing

export function startUpdateNotice({say, relayout}) {
  const link = $('updateBtn'), ver = $('updateVer');
  const box = $('appUpdate'), title = $('auTitle'), gauge = $('auGauge'), fill = $('auFill'),
    reason = $('auWhy'), apply = $('auApply'), page = $('auPage');
  let version = '';

  function show(update) {
    if (!update || !update.version) return;
    version = update.version;
    const state = update.state;
    link.hidden = !!state;
    box.hidden = !state;
    if (!state) {
      ver.textContent = version;
      return;
    }
    const failed = state === 'download-failed';
    const stuck = state === 'apply-stuck';       // the reason says what to do by hand; nothing is left to press
    box.dataset.state = state;
    const text = state === 'restarting' ? 'Restarting…' : 'New Update Available: ' + version;
    if (title.textContent !== text) title.textContent = text;      // announced only when it changes
    const broke = state === 'apply-failed' || stuck;
    title.hidden = broke;                        // the reason takes the sentence's place, so the header barely grows
    gauge.hidden = failed || stuck;
    gauge.setAttribute('aria-valuenow', update.progress);
    fill.style.width = update.progress + '%';
    const problem = failed ? 'The download failed.' : broke ? update.error || '' : '';
    reason.hidden = !problem;
    if (reason.textContent !== problem) reason.textContent = problem;
    apply.hidden = failed || stuck;
    page.hidden = !failed;
    const busy = BUSY.includes(state);
    apply.setAttribute('aria-disabled', busy);   // not disabled: it keeps the focus
    apply.setAttribute('aria-busy', busy);
    relayout();
  }

  async function openPage() {
    try {
      const r = await request('POST', '/host/open', {what: 'update'}, 10000);
      if (!r.ok) throw new Error(why(r));
      say('Opened the release page of version ' + version + ' in your browser.', 'ok');
    } catch (e) {
      say('The release page did not open: ' + e.message, 'err');
    }
  }
  link.addEventListener('click', openPage);
  page.addEventListener('click', openPage);
  apply.addEventListener('click', async () => {
    if (apply.getAttribute('aria-disabled') === 'true') return;
    try {
      const r = await request('POST', '/host/update/apply', {}, 10000);
      if (!r.ok) throw new Error(why(r));
    } catch (e) {
      say('The update did not start: ' + e.message, 'err');
    }
  });

  return {show};
}
