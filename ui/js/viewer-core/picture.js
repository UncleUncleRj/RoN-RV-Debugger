// The live picture: its letterbox in the pane, the MJPEG stream and its retries, and the 500 ms ticker that marks a
// stale status and a late first frame. The picture pane is 16:9 out of full screen; each page's layoutPage sizes it.
import {el, S, RETRY_MS} from './state.js';
import {isNum} from './format.js';
import {page, layoutPage, renderLink, renderPicState} from './page.js';
import {streamSrc} from './requests.js';
import {stopAudioStream, syncAudioStream} from './sound.js';

export const PANE_AR = 16 / 9;
export const NARROW = window.matchMedia('(max-width: 900px)');
export function layoutStage() {
  const box = el.screen.getBoundingClientRect();
  const ar = S.capW / S.capH;
  let w = box.width, hgt = w / ar;
  if (hgt > box.height) { hgt = box.height; w = hgt * ar; }
  el.stage.style.width = Math.floor(w) + 'px';
  el.stage.style.height = Math.floor(hgt) + 'px';
  page.onStage(box, w, hgt);
}
export function setCaptureSize(w, hgt) {
  if (!isNum(w) || !isNum(hgt) || w <= 0 || hgt <= 0) return;
  if (w === S.capW && hgt === S.capH) return;
  S.capW = w; S.capH = hgt;
  document.documentElement.style.setProperty('--ar', `${w} / ${hgt}`);
  el.trails.setAttribute('viewBox', `0 0 ${w} ${hgt}`);
  layoutStage();
}
let layoutQueued = 0;
export function queueLayout() {
  if (layoutQueued) return;
  layoutQueued = requestAnimationFrame(() => { layoutQueued = 0; layoutPage(); });
}

export function startStream() {
  clearTimeout(S.retryTimer); S.retryTimer = 0;
  S.hasFrame = false; S.streamOn = true; S.streamSince = Date.now();
  el.pic.removeAttribute('src');
  S.streamN++;
  const n = S.streamN;
  setTimeout(() => { if (n === S.streamN) el.pic.src = streamSrc(n); }, 0);
  renderPicState();
}
export function stopStream() {
  clearTimeout(S.retryTimer); S.retryTimer = 0;
  S.streamOn = false; S.hasFrame = false; S.streamN++;
  el.pic.removeAttribute('src');
  renderPicState();
}
export function scheduleRetry() {
  S.streamOn = false; S.hasFrame = false;
  if (!S.retryTimer) S.retryTimer = setTimeout(() => { S.retryTimer = 0; if (page.retryWanted()) startStream(); }, RETRY_MS);
  renderPicState();
}

export function initPicture() {
  el.trails.setAttribute('viewBox', `0 0 ${S.capW} ${S.capH}`);
  // A browser keeps at most 6 connections to one site and every viewer tab holds 2-3 (picture, events, sound).
  // A hidden page gives its picture back, and its sound when the page says so (soundYields).
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (S.streamOn || S.retryTimer) stopStream();
      if (S.audioOn && page.soundYields()) stopAudioStream();
    } else {
      if (page.pictureWanted() && !S.streamOn) startStream();
      syncAudioStream();
    }
  });
  el.pic.addEventListener('load', () => { if (el.pic.naturalWidth) { S.hasFrame = true; renderPicState(); } });
  el.pic.addEventListener('error', () => { if (el.pic.getAttribute('src')) scheduleRetry(); });
}

// staleness and late first frames
export function startTicker() {
  setInterval(() => {
    if (!S.hasFrame && S.streamOn && el.pic.naturalWidth > 0) S.hasFrame = true;
    renderLink();
    renderPicState();
  }, 500);
}
