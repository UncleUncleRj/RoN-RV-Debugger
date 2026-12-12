// The state of the person's numbered messages in the feed (Not read yet, Read, Answered), by message number. A
// read or answer that comes before its message is kept and shown once the message arrives.
import {isNum, wall} from './viewer-core/format.js';

// message number -> its state element; number -> when it was read or answered
const saidById = new Map();
const readIds = new Map(), answeredIds = new Map();
// the agent has read message id (t: when, in server seconds)
export function markRead(id, t) {
  readIds.set(id, t);
  const st = saidById.get(id);
  if (!st || st.dataset.answered) return;
  st.textContent = 'Read, no answer yet';
  st.dataset.read = '1';
  if (isNum(t)) st.title = 'Read at ' + wall(t);
}
// the agent replied after reading it (rondbg reminds it of a read message until it does)
export function markAnswered(id, t) {
  answeredIds.set(id, t);
  const st = saidById.get(id);
  if (!st) return;
  st.textContent = 'Answered';
  st.dataset.answered = '1';
  if (isNum(t)) st.title = 'Answered at ' + wall(t);
}

// addSaid's hook: the state element of message a.id, with any read or answer that came first
export function trackMessage(st, a) {
  saidById.set(a.id, st);
  if (readIds.has(a.id)) markRead(a.id, readIds.get(a.id));
  if (answeredIds.has(a.id)) markAnswered(a.id, answeredIds.get(a.id));
}
