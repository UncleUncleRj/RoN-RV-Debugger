// "Update available: <version>" in the header when the host found a newer release on GitHub (/host/info update, the
// host event {"type":"update"}); a press opens the release page in the browser (POST /host/open {"what":"update"}).
import {request, why} from './api.js';

const $ = (id) => document.getElementById(id);

export function startUpdateNotice({say}) {
  const btn = $('updateBtn'), ver = $('updateVer');

  function show(update) {
    if (!update || !update.version) return;
    ver.textContent = update.version;
    btn.hidden = false;
  }

  btn.addEventListener('click', async () => {
    try {
      const r = await request('POST', '/host/open', {what: 'update'}, 10000);
      if (!r.ok) throw new Error(why(r));
      say('Opened the release page of version ' + ver.textContent + ' in your browser.', 'ok');
    } catch (e) {
      say('The release page did not open: ' + e.message, 'err');
    }
  });

  return {show};
}
