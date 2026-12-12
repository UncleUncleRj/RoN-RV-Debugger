// The window's host (app.js): its callbacks (onLayout, onAgentUsage, onAgentEvent, onGameStarting, isMainScreen and
// the mark keys' defaults), and requests to the host's own routes and to the engine's routes, which it passes on.
import {request, why} from '../api.js';
import {post} from '../viewer-core/requests.js';

// the host startViewer was given, set once at boot
export let host = null;
export function useHost(given) { host = given; }
export async function hostPost(path, body) {
  const r = await request('POST', path, body || {}, 8000);
  if (!r.ok || (r.data && r.data.error)) throw new Error(why(r));
  return r.data;
}
export async function engineJson(path, body, ms) {
  const r = await post(path, {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})}, ms || 10000);
  let d = null;
  try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
  if (!r.ok && !d.error) d.error = 'the engine answered ' + r.status;
  return d;
}
