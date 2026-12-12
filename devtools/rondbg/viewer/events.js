// The events stream (/events): status, the agent's actions, the game's output and pop-ups, and the message states.
// It reconnects every RETRY_MS after an error.
import {S, RETRY_MS} from './viewer-core/state.js';
import {isNum} from './viewer-core/format.js';
import {api, fresh, parse} from './viewer-core/requests.js';
import {addAction} from './viewer-core/action-feed.js';
import {addLog, addPopup} from './viewer-core/output-feed.js';
import {onStatus, renderLink} from './status.js';
import {markAnswered, markRead} from './messages.js';

let es = null, esTimer = 0;
export function connect() {
  clearTimeout(esTimer);
  try { es = new EventSource(api('events')); } catch (_) { esTimer = setTimeout(connect, RETRY_MS); return; }
  es.onopen = () => { S.connected = true; renderLink(); };
  es.addEventListener('status', (e) => { const d = parse(e); if (d) onStatus(d); });
  es.addEventListener('action', (e) => { const d = parse(e); if (d && fresh('action', d)) addAction(d); });
  es.addEventListener('log', (e) => { const d = parse(e); if (d && fresh('log', d)) addLog(d); });
  es.addEventListener('popup', (e) => { const d = parse(e); if (d && fresh('popup', d)) addPopup(d); });
  es.addEventListener('message-read', (e) => { const d = parse(e); if (d && isNum(d.id)) markRead(d.id, d.read); });
  es.addEventListener('message-answered', (e) => {
    const d = parse(e);
    if (d && Array.isArray(d.ids)) d.ids.forEach((id) => { if (isNum(id)) markAnswered(id, d.answered); });
  });
  es.onerror = () => {
    S.connected = false;
    try { es.close(); } catch (_) { /* closed already */ }
    S.reconnecting = true;
    renderLink();
    esTimer = setTimeout(connect, RETRY_MS);
  };
}
