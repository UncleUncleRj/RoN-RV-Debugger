// Talk to Agent: the message box under the picture. Enter sends, Shift+Enter keeps a new line; the agent reads the
// message with its next command.
import {el} from './state.js';
import {page} from './page.js';
import {post} from './requests.js';

let talkBusy = false;
function fitTalk() {
  el.talkText.style.height = 'auto';
  el.talkText.style.height = Math.min(el.talkText.scrollHeight + 2, 120) + 'px';
  el.talkSend.disabled = talkBusy || !el.talkText.value.trim() || page.engineOff();
}
export function talkHint(text, kind) {
  el.talkHint.textContent = text;
  if (kind) el.talkHint.dataset.kind = kind; else delete el.talkHint.dataset.kind;
}

export function initTalk() {
  el.talkText.addEventListener('input', fitTalk);
  el.talkText.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); el.talk.requestSubmit(); }
  });
  el.talk.addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = page.talkText(el.talkText.value).trim();
    if (!text || talkBusy) return;
    if (page.engineOff()) { talkHint('Not sent: the engine is not running.', 'err'); return; }
    talkBusy = true; fitTalk();
    try {
      const r = await post('api/say', {headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text})}, 8000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: page.words.answered + r.status}; }
      if (d && d.error) talkHint('Not sent: ' + d.error, 'err');
      else { el.talkText.value = ''; talkHint('Sent. The agent reads it with its next command.'); }
    } catch (err) {
      talkHint('Not sent: ' + (err && err.message || err), 'err');
    } finally {
      talkBusy = false; fitTalk();
      el.talkText.focus();
    }
  });
  fitTalk();
}
