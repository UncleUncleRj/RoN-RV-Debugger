// The engine's events stream (/events), open only while the host says the engine runs: status, the agent's
// actions, the game's output and pop-ups, the message states, the agent pane's events and the after-battle report.
import {el, S, RETRY_MS} from '../viewer-core/state.js';
import {isNum} from '../viewer-core/format.js';
import {api, fresh, parse} from '../viewer-core/requests.js';
import {stopStream} from '../viewer-core/picture.js';
import {stopAudioStream} from '../viewer-core/sound.js';
import {addAction} from '../viewer-core/action-feed.js';
import {addLog, addPopup} from '../viewer-core/output-feed.js';
import {renderRoster} from '../viewer-core/players.js';
import {host} from './host.js';
import {gotFirstStatus, onStatus, renderLink, renderPicState, renderStatus} from './status.js';
import {afterFetch, onAfter} from './after-battle.js';
import {applyTalkState, forgetMessages, markAnswered, markRead} from './messages.js';
import {renderYou, syncMarkKey} from './you-play.js';

let es = null, esTimer = 0;
let engineStarted = null;     // which engine the messages on the page belong to (status.engine_started)
function fromEngine(st) {
  // a browser tab outlives its engine, and the next one numbers its messages from 1 again
  if (engineStarted && st.engine_started && st.engine_started !== engineStarted) forgetMessages();
  engineStarted = st.engine_started || engineStarted;
  onStatus(st);
}
const onAgent = (d) => { if (d && fresh('agent', d) && host.onAgentEvent) host.onAgentEvent(d); };
function connect() {
  clearTimeout(esTimer);
  if (S.engine !== 'running' || es) return;
  try { es = new EventSource(api('events')); } catch (_) { esTimer = setTimeout(connect, RETRY_MS); return; }
  const mine = es;
  es.onopen = () => { S.connected = true; renderLink(); afterFetch(); };
  es.addEventListener('status', (e) => { const d = parse(e); if (d) fromEngine(d); });
  es.addEventListener('action', (e) => { const d = parse(e); if (d && fresh('action', d)) addAction(d); });
  es.addEventListener('log', (e) => { const d = parse(e); if (d && fresh('log', d)) addLog(d); });
  es.addEventListener('popup', (e) => { const d = parse(e); if (d && fresh('popup', d)) addPopup(d); });
  es.addEventListener('message-read', (e) => { const d = parse(e); if (d && isNum(d.id)) markRead(d.id, d.read); });
  es.addEventListener('message-answered', (e) => {
    const d = parse(e);
    if (d && Array.isArray(d.ids)) d.ids.forEach((id) => { if (isNum(id)) markAnswered(id, d.answered); });
  });
  es.addEventListener('talk-state', (e) => { const d = parse(e); if (d) applyTalkState(d.messages); });
  es.addEventListener('agent', (e) => onAgent(parse(e)));
  es.addEventListener('aftermatch', (e) => onAfter(parse(e)));
  // an event without a name carries its type in the data
  es.onmessage = (e) => {
    const d = parse(e);
    if (!d || !d.type) return;
    if (d.type === 'talk-state') applyTalkState(d.messages);
    else if (d.type === 'agent') onAgent(d);
  };
  es.onerror = () => {
    if (es !== mine) return;
    S.connected = false;
    try { es.close(); } catch (_) { /* closed already */ }
    es = null;
    S.reconnecting = true;
    renderLink();
    if (S.engine === 'running') esTimer = setTimeout(connect, RETRY_MS);
  };
}
function disconnect() {
  clearTimeout(esTimer);
  if (es) { try { es.close(); } catch (_) { /* closed already */ } es = null; }
  S.connected = false;
  S.reconnecting = true;
  S.status = null; S.game = null; S.lastStatus = 0; S.runKey = null;
  el.pointer.hidden = true; S.pointer = null;
  forgetMessages();             // the next engine numbers its messages from 1 again
  stopStream();
  stopAudioStream();
  renderRoster(null, null);
  renderYou();
  syncMarkKey();
}
// the host's engine state: running opens the stream; anything else closes it
export function setEngine(e) {
  const state = (e && e.state) || 'stopped';
  const was = S.engine;
  S.engine = state;
  S.engineError = e && e.error || null;
  if (state === 'running' && was !== 'running') connect();
  else if (state !== 'running' && was === 'running') disconnect();
  if (state !== 'running') gotFirstStatus();
  renderStatus();
  renderPicState();
}
