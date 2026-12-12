// Talking to the engine's routes: their URLs (the page's api and streamSrc), POST with a time limit, GET of JSON,
// and the events stream's helpers.
import {page} from './page.js';
import {S} from './state.js';
import {isNum} from './format.js';

export function api(path, q) { return page.api(path, q); }
export function streamSrc(n) { return page.streamSrc(n); }

// POST with a time limit: a request the browser cannot send (no free connection) must not hang a button
export async function post(path, init, ms) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), ms);
  try {
    return await fetch(api(path), Object.assign({method: 'POST', cache: 'no-store', signal: ctl.signal}, init || {}));
  } catch (err) {
    if (err && err.name === 'AbortError')
      throw new Error('no answer in ' + Math.round(ms / 1000) + page.words.postTimeout);
    throw err;
  } finally {
    clearTimeout(timer);
  }
}
export async function getJson(path) {
  const r = await fetch(api(path), {cache: 'no-store'});
  return r.json();
}

export function parse(e) { try { return JSON.parse(e.data); } catch (_) { return null; } }
export function fresh(type, ev) {
  // after a reconnect the server replays its recent events: skip the ones already shown
  if (!ev || !isNum(ev.t)) return true;
  if (ev.t < S.lastSeen[type] || (S.reconnecting && ev.t === S.lastSeen[type])) return false;
  if (ev.t > S.lastSeen[type]) S.reconnecting = false;
  S.lastSeen[type] = ev.t;
  return true;
}
