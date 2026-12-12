// Live sound: Web Audio over /audio.pcm (16-byte 'RPKT' headers, then s16le PCM), the level meter in the sound
// button, and mute. A browser may hold the sound until the first click; any click or key (M aside) resumes it.
import {el, S, RETRY_MS} from './state.js';
import {page, renderStatus, saveMuted} from './page.js';
import {api} from './requests.js';

const AudioCtx = window.AudioContext || window.webkitAudioContext;
let meterBars = [];
let audioCtx = null, gainNode = null, audioAbort = null, nextPlayAt = 0, meterDecay = 0;

export function setMeter(l, m, r) {
  const vals = [l, m, r];
  for (let i = 0; i < meterBars.length; i++) {
    meterBars[i].style.setProperty('--lvl', Math.max(0, Math.min(1, vals[i] || 0)).toFixed(2));
  }
}
function clearMeter() { clearTimeout(meterDecay); meterDecay = 0; setMeter(0, 0, 0); }

function ensureAudioCtx() {
  if (audioCtx || !AudioCtx || page.demo.audio()) return audioCtx;
  try {
    audioCtx = new AudioCtx();
    gainNode = audioCtx.createGain();
    gainNode.gain.value = S.muted ? 0 : 1;
    gainNode.connect(audioCtx.destination);
    audioCtx.addEventListener('statechange', () => { renderSoundBtn(); renderStatus(); syncAudioStream(); });
  } catch (_) {
    audioCtx = null;
  }
  return audioCtx;
}

export function audioBlocked() {
  if (S.muted || !S.game) return false;
  if (page.demo.blocked()) return true;
  return !!(audioCtx && audioCtx.state === 'suspended');
}

export function renderSoundBtn() {
  let mode, label, tip;
  if (S.muted) {
    mode = 'muted'; label = 'Unmute'; tip = 'Unmute game sound (M)';
  } else if (audioBlocked()) {
    mode = 'blocked'; label = 'Enable sound';
    tip = page.words.soundBlocked;
  } else if (S.game && (S.audioOn || page.demo.audio())) {
    mode = 'live'; label = 'Mute'; tip = 'Mute game sound (M)';
  } else {
    mode = 'standby'; label = 'Mute'; tip = page.words.soundOn;
  }
  if (el.mute.dataset.audio !== mode) el.mute.dataset.audio = mode;
  if (el.muteLabel.textContent !== label) el.muteLabel.textContent = label;
  if (el.mute.title !== tip) el.mute.title = tip;
}

export function stopAudioStream() {
  clearTimeout(S.audioRetry); S.audioRetry = 0;
  page.demo.stopMeter();
  S.audioOn = false; S.audioN++;
  if (audioAbort) { try { audioAbort.abort(); } catch (_) {} audioAbort = null; }
  nextPlayAt = 0;
  clearMeter();
  renderSoundBtn();
}

function scheduleAudioRetry() {
  S.audioOn = false;
  clearMeter();
  renderSoundBtn();
  if (!S.audioRetry && !S.muted && S.game && !page.engineOff()) {
    S.audioRetry = setTimeout(() => { S.audioRetry = 0; syncAudioStream(); }, RETRY_MS);
  }
}

function playPcmPacket(rate, ch, bytes, offset, byteLen) {
  if (!audioCtx || audioCtx.state !== 'running' || !gainNode || S.muted) return;
  const frames = Math.floor(byteLen / (2 * ch));
  if (frames <= 0) return;
  const abuf = audioCtx.createBuffer(ch, frames, rate);
  const dv = new DataView(bytes.buffer, bytes.byteOffset + offset, byteLen);
  let sumL = 0, sumR = 0;
  const c0 = abuf.getChannelData(0);
  const c1 = ch > 1 ? abuf.getChannelData(1) : null;
  for (let i = 0, p = 0; i < frames; i++, p += ch * 2) {
    const l = dv.getInt16(p, true) / 32768;
    const r = ch > 1 ? dv.getInt16(p + 2, true) / 32768 : l;
    c0[i] = l;
    if (c1) c1[i] = r;
    sumL += l * l;
    sumR += r * r;
  }
  const rmsL = Math.sqrt(sumL / frames), rmsR = Math.sqrt(sumR / frames);
  const boost = (v) => Math.min(1, Math.pow(v * 3.4, 0.65));
  setMeter(boost(rmsL), boost((rmsL + rmsR) * 0.55), boost(rmsR));
  clearTimeout(meterDecay);
  meterDecay = setTimeout(() => setMeter(0, 0, 0), 180);

  const now = audioCtx.currentTime;
  if (nextPlayAt < now + 0.01) nextPlayAt = now + 0.055;
  else if (nextPlayAt > now + 0.24) nextPlayAt = now + 0.07;
  const src = audioCtx.createBufferSource();
  src.buffer = abuf;
  src.connect(gainNode);
  src.start(nextPlayAt);
  nextPlayAt += abuf.duration;
}

async function runAudioStream(n, ctl) {
  try {
    const res = await fetch(api('audio.pcm', 'r=' + n), {cache: 'no-store', signal: ctl.signal});
    if (!res.ok || !res.body) throw new Error('HTTP ' + res.status);
    const reader = res.body.getReader();
    let carry = new Uint8Array(0);
    while (n === S.audioN && !S.muted) {
      const {value, done} = await reader.read();
      if (done) break;
      if (!value || !value.byteLength) continue;
      if (carry.byteLength === 0) {
        carry = value;
      } else {
        const merged = new Uint8Array(carry.byteLength + value.byteLength);
        merged.set(carry, 0);
        merged.set(value, carry.byteLength);
        carry = merged;
      }
      let off = 0;
      while (carry.byteLength - off >= 16) {
        const dv = new DataView(carry.buffer, carry.byteOffset + off, carry.byteLength - off);
        const magic = dv.getUint32(0, true);
        if (magic !== 0x544B5052) throw new Error('bad audio frame');
        const rate = dv.getUint32(4, true) || 48000;
        const ch = Math.max(1, Math.min(2, dv.getUint16(8, true) || 2));
        const len = dv.getUint32(12, true);
        if (len > (1 << 20)) throw new Error('oversized audio frame');
        if (carry.byteLength - off < 16 + len) break;
        if (len > 0) playPcmPacket(rate, ch, carry, off + 16, len);
        off += 16 + len;
      }
      if (off > 0) carry = off === carry.byteLength ? new Uint8Array(0) : carry.subarray(off);
    }
  } catch (err) {
    if (ctl.signal.aborted) return;
  }
  if (n === S.audioN) scheduleAudioRetry();
}

export function syncAudioStream(restart) {
  if (S.muted || page.soundOff()) {
    if (S.audioOn || S.audioRetry || page.demo.meterOn()) stopAudioStream();
    else renderSoundBtn();
    return;
  }
  if (page.demo.audio()) {
    page.demo.startMeter();
    renderSoundBtn();
    return;
  }
  const ctx = ensureAudioCtx();
  if (!ctx) { renderSoundBtn(); return; }
  if (ctx.state === 'suspended') {
    ctx.resume().catch(() => {});
    renderSoundBtn();
    return;
  }
  if (ctx.state !== 'running') { renderSoundBtn(); return; }
  if (S.audioOn && !restart) { renderSoundBtn(); return; }
  stopAudioStream();
  S.audioOn = true;
  S.audioN++;
  const ctl = new AbortController();
  audioAbort = ctl;
  nextPlayAt = 0;
  if (gainNode) gainNode.gain.setTargetAtTime(1, ctx.currentTime, 0.01);
  renderSoundBtn();
  runAudioStream(S.audioN, ctl);
}

export function tryResumeAudio() {
  if (S.muted) return;
  if (page.demo.resume()) return;
  const ctx = ensureAudioCtx();
  if (ctx && ctx.state === 'suspended') ctx.resume().then(() => syncAudioStream()).catch(() => {});
  else syncAudioStream();
}

export function setMuted(on) {
  if (!!on === S.muted) return;
  saveMuted(on);
  if (S.muted) {
    if (gainNode && audioCtx) {
      try { gainNode.gain.setTargetAtTime(0, audioCtx.currentTime, 0.008); } catch (_) {}
    }
    stopAudioStream();
  } else {
    tryResumeAudio();
  }
  renderSoundBtn();
  renderStatus();
}

export function toggleMute() {
  if (!S.muted && audioBlocked()) {
    tryResumeAudio();
    renderSoundBtn();
    renderStatus();
    return;
  }
  setMuted(!S.muted);
}

export function initSound() {
  meterBars = Array.from(el.sndMeter.children);
  el.mute.addEventListener('click', toggleMute);
  window.addEventListener('pointerdown', (e) => {
    if (!S.muted && !el.mute.contains(e.target)) tryResumeAudio();
  }, true);
}
