// RoN-RV-Debugger window: the game side and the engine's feeds. From rondbg's viewer page
// (devtools/rondbg/viewer/view.js at RoN 3308b26: rondbg 2.5.0 plus the numbered messages), with the same
// sections and function names so later viewer fixes can be ported. It shows the live picture of the headless
// game with the agent's marks over it, the sound, the play controls, the players, the agent's actions, the
// game's output, the match buttons and the New battle and CtW windows.
// What changed for the window: the markup is in index.html; the requests go to the host, which proxies the
// engine's routes unchanged; preferences go to the host (/host/prefs) instead of localStorage; the message
// states follow the engine's talk-state event as well as message-read/-answered, and button messages never
// read "Read, no answer yet"; agent events (C4) and new games are handed to app.js; the layout leaves room
// for the agent's side; and the events stream opens only while the host says the engine runs.
// You play (0.4.0): Who plays (Agent | You) before every start, Start the Game (Main Menu), and while the person
// plays a game themselves the You card in the picture's place (no picture or sound stream), the host's mark key,
// and the agent's switches at rest; a Main Menu start for the agent locks Play on LMH until a battle starts.
import {prefs, request, why} from './api.js';
import {severeKeyFor} from './settings.js';

export function startViewer(host) {
  const FPS = 15;               // game frames per second of game time
  const MAX_ACTIONS = 200;
  const MAX_LOG = 300;
  const STALE_MS = 3000;
  const LAG_FRAMES = 45;        // a picture 3 s of game time behind the game is called frozen
  const ARM_MS = 4000;          // End game / Restart game and an online switch toward more wait this long for the second click
  const RETRY_MS = 2000;
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const api = (path, q) => '/' + path + (q ? '?' + q : '');

  const $ = (id) => document.getElementById(id);
  const el = {
    waitover: $('waitover'), waitWhat: $('waitWhat'),
    clock: $('clock'), frameno: $('frameno'), state: $('state'), exe: $('exe'), facts: $('facts'),
    kind: $('kind'), kindWhere: $('kindWhere'), kindWhat: $('kindWhat'), modBtn: $('modBtn'), modName: $('modName'),
    modCount: $('modCount'), modPop: $('modPop'), modPopSub: $('modPopSub'), modPopList: $('modPopList'),
    playmode: $('playmode'), sightmode: $('sightmode'), smSwitch: $('smSwitch'),
    link: $('link'), mute: $('mute'), muteLabel: $('muteLabel'), sndMeter: $('sndMeter'),
    shot: $('shot'), shotmsg: $('shotmsg'), screen: $('picture'), stage: $('stage'), ambient: $('ambient'), fs: $('fs'),
    pic: $('pic'), trails: $('trails'), fx: $('fx'), pointer: $('pointer'), caption: $('caption'),
    placeholder: $('placeholder'), phTitle: $('phTitle'), phSub: $('phSub'), frozen: $('frozen'),
    acts: $('acts'), actCount: $('actCount'), actEmpty: $('actEmpty'), feed: $('feed'),
    end: $('end'), restart: $('restart'), newGame: $('newGame'), newBtn: $('newBtn'), newLabel: $('newLabel'),
    newMenu: $('newMenu'), talk: $('talk'), talkText: $('talkText'), talkSend: $('talkSend'),
    talkHint: $('talkHint'),
    logs: $('logs'), logCount: $('logCount'), logEmpty: $('logEmpty'), popCount: $('popCount'), output: $('output'),
    tiles: $('tiles'), rosterCount: $('rosterCount'), roster: $('players'), layout: $('desk'), game: $('game'),
    theater: $('theater'), corner: $('corner'),
    transport: $('transport'), play: $('play'), slower: $('slower'), faster: $('faster'), gauge: $('gauge'),
    speedName: $('speedName'),
    battleDlg: $('battleDlg'), battleForm: $('battleForm'), battleBody: $('battleBody'), plRows: $('plRows'),
    plCount: $('plCount'), plAdd: $('plAdd'), plTable: $('plTable'), plTeamHead: $('plTeamHead'), plNote: $('plNote'), ruleGroups: $('ruleGroups'), battleMsg: $('battleMsg'),
    agentGroup: $('agentGroup'), agentCombo: $('agentCombo'),
    battleReset: $('battleReset'), battleCancel: $('battleCancel'), battleStart: $('battleStart'),
    ctwDlg: $('ctwDlg'), ctwForm: $('ctwForm'), ctwNation: $('ctwNation'), ctwMsg: $('ctwMsg'),
    ctwCancel: $('ctwCancel'), ctwStart: $('ctwStart'),
    revived: $('revived'), rvVer: $('rvVer'), rvSwitch: $('rvSwitch'), rvDlg: $('rvDlg'), rvForm: $('rvForm'), rvTitle: $('rvTitle'), rvByeRow: $('rvByeRow'),
    rvBye: $('rvBye'), rvMsg: $('rvMsg'), rvRestart: $('rvRestart'), rvWait: $('rvWait'), rvCancel: $('rvCancel'),
    battleSub: $('battleSub'), battleRecGroup: $('battleRecGroup'), battleRecLegend: $('battleRecLegend'),
    battleRecNote: $('battleRecNote'), ctwSub: $('ctwSub'), ctwNationRow: $('ctwNationRow'),
    ctwYou: $('ctwYou'),
    youCard: $('youCard'), youRec: $('youRec'), youRecText: $('youRecText'), youTitle: $('youTitle'), youSub: $('youSub'),
    youLines: $('youLines'), youWarnings: $('youWarnings'), youWarnBox: $('youWarnBox'), youShots: $('youShots'),
    youLast: $('youLast'), youLastText: $('youLastText'), youKey: $('youKey'), youKeyName: $('youKeyName'),
    youPlayActs: $('youPlayActs'), youEndActs: $('youEndActs'), youFront: $('youFront'), youMark: $('youMark'),
    youEnd: $('youEnd'), youReview: $('youReview'), youOpen: $('youOpen'), youClose: $('youClose'),
    youRun: $('youRun'), youRunLine: $('youRunLine'), youSevere: $('youSevere'), youSevereKeyName: $('youSevereKeyName'),
    dbg: $('dbg'), dbgBtn: $('dbgBtn'), dbgPop: $('dbgPop'), dbgPopSub: $('dbgPopSub'), dbgNone: $('dbgNone'),
    dbgMode: $('dbgMode'), dbgModeText: $('dbgModeText'), dbgProblems: $('dbgProblems'),
    dbgProblemsL: $('dbgProblemsL'), dbgSevere: $('dbgSevere'), dbgSevereBox: $('dbgSevereBox'), dbgLast: $('dbgLast'),
    dbgLastText: $('dbgLastText'), dbgLastOpen: $('dbgLastOpen'), dbgOpen: $('dbgOpen'), dbgMark: $('dbgMark'),
    dbgRecent: $('dbgRecent'), dbgRecentL: $('dbgRecentL'), dbgList: $('dbgList'), dbgMore: $('dbgMore'),
  };

  // ---- state -------------------------------------------------------------------------------------------
  const S = {
    engine: 'stopped', engineError: null,   // the host's engine state (C7): the stream opens only while running
    connected: false, lastStatus: 0, status: null, game: null, runKey: null,
    capW: 1280, capH: 720,
    streamOn: false, streamSince: 0, hasFrame: false, retryTimer: 0, streamN: 0,
    muted: !!prefs.get('muted', false), audioOn: false, audioRetry: 0, audioN: 0,
    pointer: null,            // {x, y} in game client pixels
    lastSeen: {action: 0, log: 0, popup: 0, agent: 0},   // newest event time per type (skip replays)
    reconnecting: false, actions: 0, logs: 0, popups: 0,
    // You play: who plays the next start (Agent | You, prefs whoPlays), the card of the person's run
    who: prefs.get('whoPlays', 'agent') === 'you' ? 'you' : 'agent',
    youShown: false, youLast: null, youDismissed: null,
  };
  let gotFirstStatus;
  const firstStatus = new Promise((ok) => { gotFirstStatus = ok; });

  // ---- formatting --------------------------------------------------------------------------------------
  const nf = new Intl.NumberFormat('en-US');
  const num = (n) => (typeof n === 'number' && isFinite(n)) ? nf.format(n) : '–';
  function gameTime(frame) {
    if (typeof frame !== 'number' || frame < 0) return '--:--';
    const s = Math.floor(frame / FPS), hh = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, sec = s % 60;
    const mm = String(m).padStart(2, '0'), ss = String(sec).padStart(2, '0');
    return hh ? `${hh}:${mm}:${ss}` : `${mm}:${ss}`;
  }
  function wall(t) {
    if (typeof t !== 'number') return '';
    return new Date(t * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
  }
  const clip = (s, n) => { s = String(s == null ? '' : s); return s.length > n ? s.slice(0, n - 1) + '…' : s; };
  function h(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function keyCombo(a) {
    const parts = [];
    if (a.ctrl) parts.push('Ctrl');
    if (a.alt) parts.push('Alt');
    if (a.shift) parts.push('Shift');
    let k = a.key != null ? String(a.key) : (a.command != null ? String(a.command) : '?');
    if (k.length === 1) k = k.toUpperCase();
    else k = k.charAt(0).toUpperCase() + k.slice(1);
    parts.push(k);
    return parts.join('+');
  }
  const xy = (x, y) => `${Math.round(x)}, ${Math.round(y)}`;
  const isNum = (v) => typeof v === 'number' && isFinite(v);

  // ---- picture: letterbox and stream ---------------------------------------------------------------------
  // The picture is 16:9 and as tall as the game column allows once the players have their room (view.js sets
  // --pic-h); the panel under the column (agent.js) and the agent's side take the rest. In theater mode the
  // picture spans the window, capped at the height left under Talk to Agent's bar (--theater-h).
  const PANE_AR = 16 / 9;
  const PIC_MIN = 220;          // the picture keeps at least this height when the width allows
  const NARROW = window.matchMedia('(max-width: 900px)');
  function layoutStage() {
    const box = el.screen.getBoundingClientRect();
    const ar = S.capW / S.capH;
    let w = box.width, hgt = w / ar;
    if (hgt > box.height) { hgt = box.height; w = hgt * ar; }
    el.stage.style.width = Math.floor(w) + 'px';
    el.stage.style.height = Math.floor(hgt) + 'px';
    S.bars = box.width - w > 6 || box.height - hgt > 6;
  }
  // ---- the well: the picture's colours, sampled small, light the bars beside it (styles.css blurs them) -------
  const ambientCtx = el.ambient.getContext('2d', {alpha: false});
  setInterval(() => {
    const on = S.bars && S.hasFrame && !document.hidden && !el.stage.classList.contains('blank');
    if (on) {
      try { ambientCtx.drawImage(el.pic, 0, 0, el.ambient.width, el.ambient.height); } catch { return; }
    }
    if (on) el.screen.dataset.ambient = '1'; else delete el.screen.dataset.ambient;
  }, 500);
  function rosterNeed() {
    // the player bar's own height (its tiles scroll sideways, so this cannot feed back into the width)
    const head = el.roster.querySelector('summary');
    return (head ? head.offsetHeight : 0) + (el.roster.open ? el.tiles.offsetHeight : 0) + 1;
  }
  function layoutPage() {
    const L = el.layout;
    if (NARROW.matches || isFullscreen()) {
      el.game.style.removeProperty('--pic-h');
      L.style.removeProperty('--theater-h');
    } else if (theaterOn) {
      const room = L.clientHeight - el.talk.offsetHeight;     // Talk to Agent's bar sits above the picture
      L.style.setProperty('--theater-h', Math.floor(Math.max(0, Math.min(L.clientWidth / PANE_AR, room))) + 'px');
      el.game.style.removeProperty('--pic-h');
    } else if (el.game.clientWidth > 0) {      // (hidden under the maximized panel: keep the last height)
      const w = el.game.clientWidth, hAvail = el.game.clientHeight;
      // (a wide window has the players in the side, agent.js: the picture takes the column's whole height)
      const roster = el.roster.parentElement === el.game ? rosterNeed() : 0;
      let picH = Math.min(w / PANE_AR, hAvail - roster);
      picH = Math.max(picH, Math.min(w / PANE_AR, PIC_MIN));
      el.game.style.setProperty('--pic-h', Math.max(0, Math.floor(picH)) + 'px');
      L.style.removeProperty('--theater-h');
    }
    layoutStage();
    if (host.onLayout) host.onLayout();
  }
  function setCaptureSize(w, hgt) {
    if (!isNum(w) || !isNum(hgt) || w <= 0 || hgt <= 0) return;
    if (w === S.capW && hgt === S.capH) return;
    S.capW = w; S.capH = hgt;
    document.documentElement.style.setProperty('--ar', `${w} / ${hgt}`);
    el.trails.setAttribute('viewBox', `0 0 ${w} ${hgt}`);
    layoutStage();
  }
  let layoutQueued = 0;
  function queueLayout() {
    if (layoutQueued) return;
    layoutQueued = requestAnimationFrame(() => { layoutQueued = 0; layoutPage(); });
  }
  new ResizeObserver(layoutStage).observe(el.screen);
  new ResizeObserver(queueLayout).observe(el.layout);
  new ResizeObserver(queueLayout).observe(el.game);
  new ResizeObserver(queueLayout).observe(el.tiles);
  new ResizeObserver(queueLayout).observe(el.talk);
  NARROW.addEventListener('change', () => { placeFeed(); queueLayout(); });
  el.trails.setAttribute('viewBox', `0 0 ${S.capW} ${S.capH}`);

  // ---- theater mode and the player bar: the person's choice, kept in the prefs ----------------------------
  let theaterOn = !!prefs.get('theater', false);
  function syncTheater() {
    if (theaterOn) el.layout.dataset.theater = '1'; else delete el.layout.dataset.theater;
    el.theater.setAttribute('aria-pressed', theaterOn ? 'true' : 'false');
    const label = theaterOn ? 'Default view' : 'Theater mode';
    el.theater.setAttribute('aria-label', label);
    el.theater.title = label + ' (T)';
    placeFeed();
    layoutPage();
  }
  function setTheater(on) {
    if (isFullscreen() && on) return;
    theaterOn = !!on;
    prefs.set('theater', theaterOn);
    syncTheater();
    if (theaterOn) el.layout.scrollTop = 0;
  }
  function toggleTheater() {
    if (isFullscreen()) return;
    setTheater(!theaterOn);
  }
  el.theater.addEventListener('click', toggleTheater);

  // ---- the agent's actions on the picture, in theater mode and full screen ------------------------------------
  // The feed itself moves onto the game picture's top-right corner (so its message states keep updating), and back to
  // the side when both end. Resting, it shows the two newest entries and fades the older ones; hovered or focused
  // it lies on glass and scrolls through the whole list (styles.css). A one-column window keeps theater's page as
  // it is, so there it moves only for full screen.
  function placeFeed() {
    const over = isFullscreen() || (theaterOn && !NARROW.matches);
    if (over === (el.feed.parentElement === el.stage)) return;
    if (over) {
      el.stage.append(el.feed);
      el.feed.dataset.overlay = '1';
      el.acts.tabIndex = 0;
      el.acts.setAttribute('aria-label', 'Agent actions, newest first');
    } else {
      el.talk.after(el.feed);
      delete el.feed.dataset.overlay;
      el.acts.removeAttribute('tabindex');
      el.acts.removeAttribute('aria-label');
    }
    el.acts.scrollTop = 0;
  }
  // back to the newest entries once the pointer and the keyboard leave it
  const feedRest = () => { if (el.feed.dataset.overlay && !el.feed.matches(':focus-within')) el.acts.scrollTop = 0; };
  el.feed.addEventListener('pointerleave', feedRest);
  el.feed.addEventListener('focusout', () => requestAnimationFrame(() => {
    if (!el.feed.matches(':hover')) feedRest();
  }));
  if (prefs.get('players', true) === false) el.roster.open = false;
  el.roster.addEventListener('toggle', () => { prefs.set('players', el.roster.open); queueLayout(); });

  // ---- full screen on the picture --------------------------------------------------------------------------
  // In the window the host turns the WebView's full-screen request into a borderless full-monitor window.
  const FS_IDLE_MS = 2400;
  let fsFallback = false;
  let fsIdleTimer = 0;

  function nativeFsElement() {
    return document.fullscreenElement || document.webkitFullscreenElement || null;
  }
  function isFullscreen() {
    return nativeFsElement() === el.screen || fsFallback;
  }
  // the controls on the picture (play, speed, theater, full screen) dim when the pointer rests or leaves it
  const onControls = () => el.transport.matches(':hover, :focus-within') || el.corner.matches(':hover, :focus-within');
  function clearFsIdle() {
    clearTimeout(fsIdleTimer);
    fsIdleTimer = 0;
    delete el.screen.dataset.idle;
  }
  function armFsIdle() {
    clearFsIdle();
    fsIdleTimer = setTimeout(() => { if (!onControls()) el.screen.dataset.idle = '1'; }, FS_IDLE_MS);
  }
  function syncFullscreenUI() {
    const full = isFullscreen();
    if (full) el.screen.dataset.fullscreen = '1';
    else delete el.screen.dataset.fullscreen;
    if (fsFallback) document.body.dataset.fsFallback = '1';
    else delete document.body.dataset.fsFallback;
    el.fs.setAttribute('aria-pressed', full ? 'true' : 'false');
    const label = full ? 'Exit full screen' : 'Full screen';
    const tip = full ? 'Exit full screen (F or Esc)' : 'Full screen (F)';
    if (el.fs.getAttribute('aria-label') !== label) el.fs.setAttribute('aria-label', label);
    if (el.fs.title !== tip) el.fs.title = tip;
    el.theater.hidden = full;
    placeFeed();
    armFsIdle();
    layoutPage();
  }
  let fsPending = false;
  async function toggleFullscreen() {
    if (fsPending) return;
    if (isFullscreen()) {
      const hadFallback = fsFallback;
      fsFallback = false;
      if (nativeFsElement()) {
        const exit = document.exitFullscreen || document.webkitExitFullscreen;
        if (exit) {
          fsPending = true;
          try { await exit.call(document); } catch (_) {} finally { fsPending = false; }
        }
      }
      if (hadFallback || !nativeFsElement()) syncFullscreenUI();
      return;
    }
    const req = el.screen.requestFullscreen || el.screen.webkitRequestFullscreen;
    const canNative = req && document.fullscreenEnabled !== false &&
      (!navigator.userActivation || navigator.userActivation.isActive);
    if (canNative) {
      fsPending = true;
      try {
        await req.call(el.screen, {navigationUI: 'hide'});
        syncFullscreenUI();
        return;
      } catch (_) {
        /* fall back to filling the page when the Fullscreen API is blocked */
      } finally {
        fsPending = false;
      }
    }
    fsFallback = true;
    syncFullscreenUI();
  }
  el.fs.addEventListener('click', () => { toggleFullscreen(); });
  document.addEventListener('fullscreenchange', () => {
    if (!nativeFsElement() && fsFallback) fsFallback = false;
    syncFullscreenUI();
  });
  document.addEventListener('webkitfullscreenchange', syncFullscreenUI);
  el.screen.addEventListener('pointermove', armFsIdle);
  el.screen.addEventListener('pointerleave', () => { if (!onControls()) { clearFsIdle(); el.screen.dataset.idle = '1'; } });
  for (const box of [el.transport, el.corner]) {
    box.addEventListener('pointerenter', clearFsIdle);
    box.addEventListener('focusin', clearFsIdle);
    box.addEventListener('focusout', armFsIdle);
  }

  // the picture and sound streams: for a game the agent plays, not for one the person plays in its own window
  function youPlays() { return !!S.game && !!S.status && S.status.player === 'you'; }
  function wantStream() { return !!S.game && !youPlays(); }
  const streamSrc = (n) => api('stream.mjpg', 'r=' + n);
  function startStream() {
    clearTimeout(S.retryTimer); S.retryTimer = 0;
    S.hasFrame = false; S.streamOn = true; S.streamSince = Date.now();
    el.pic.removeAttribute('src');
    S.streamN++;
    const n = S.streamN;
    setTimeout(() => { if (n === S.streamN) el.pic.src = streamSrc(n); }, 0);
    renderPicState();
  }
  function stopStream() {
    clearTimeout(S.retryTimer); S.retryTimer = 0;
    S.streamOn = false; S.hasFrame = false; S.streamN++;
    el.pic.removeAttribute('src');
    renderPicState();
  }
  function scheduleRetry() {
    S.streamOn = false; S.hasFrame = false;
    if (!S.retryTimer) {
      S.retryTimer = setTimeout(() => { S.retryTimer = 0; if (wantStream() && S.engine === 'running') startStream(); }, RETRY_MS);
    }
    renderPicState();
  }
  // a minimised window (the host hides its WebView) gives its picture and sound back
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (S.streamOn || S.retryTimer) stopStream();
      if (S.audioOn) stopAudioStream();
    } else {
      if (wantStream() && !S.streamOn) startStream();
      syncAudioStream();
    }
  });

  // ---- live sound (Web Audio over /audio.pcm) ----------------------------------------------------------------
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const meterBars = Array.from(el.sndMeter.children);
  let audioCtx = null, gainNode = null, audioAbort = null, nextPlayAt = 0, meterDecay = 0;

  function setMeter(l, m, r) {
    const vals = [l, m, r];
    for (let i = 0; i < meterBars.length; i++) {
      meterBars[i].style.setProperty('--lvl', Math.max(0, Math.min(1, vals[i] || 0)).toFixed(2));
    }
  }
  function clearMeter() { clearTimeout(meterDecay); meterDecay = 0; setMeter(0, 0, 0); }

  function ensureAudioCtx() {
    if (audioCtx || !AudioCtx) return audioCtx;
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

  function audioBlocked() {
    if (S.muted || !S.game) return false;
    return !!(audioCtx && audioCtx.state === 'suspended');
  }

  function renderSoundBtn() {
    let mode, label, tip;
    if (S.muted) {
      mode = 'muted'; label = 'Unmute'; tip = 'Unmute game sound (M)';
    } else if (audioBlocked()) {
      // the window plays sound without a click; a browser may still hold it until one
      mode = 'blocked'; label = 'Enable sound';
      tip = 'The page holds the sound until you click: click to hear the game (M)';
    } else if (S.game && S.audioOn) {
      mode = 'live'; label = 'Mute'; tip = 'Mute game sound (M)';
    } else {
      mode = 'standby'; label = 'Mute'; tip = 'Sound plays when the game runs. Click to mute (M)';
    }
    if (el.mute.dataset.audio !== mode) el.mute.dataset.audio = mode;
    if (el.muteLabel.textContent !== label) el.muteLabel.textContent = label;
    if (el.mute.title !== tip) el.mute.title = tip;
  }

  function stopAudioStream() {
    clearTimeout(S.audioRetry); S.audioRetry = 0;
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
    if (!S.audioRetry && !S.muted && S.game && S.engine === 'running') {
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

  function syncAudioStream(restart) {
    if (S.muted || !wantStream() || S.engine !== 'running' || document.hidden) {
      if (S.audioOn || S.audioRetry) stopAudioStream();
      else renderSoundBtn();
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

  function tryResumeAudio() {
    if (S.muted) return;
    const ctx = ensureAudioCtx();
    if (ctx && ctx.state === 'suspended') ctx.resume().then(() => syncAudioStream()).catch(() => {});
    else syncAudioStream();
  }

  function saveMuted(v) {
    S.muted = !!v;
    prefs.set('muted', S.muted);
  }

  function setMuted(on) {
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

  function toggleMute() {
    if (!S.muted && audioBlocked()) {
      tryResumeAudio();
      renderSoundBtn();
      renderStatus();
      return;
    }
    setMuted(!S.muted);
  }

  el.mute.addEventListener('click', toggleMute);
  window.addEventListener('pointerdown', (e) => {
    if (!S.muted && !el.mute.contains(e.target)) tryResumeAudio();
  }, true);
  window.addEventListener('keydown', (e) => {
    if (!S.muted && audioBlocked() && e.key !== 'm' && e.key !== 'M') tryResumeAudio();
    if (document.querySelector('dialog[open]')) return;          // the windows over the page keep their keys
    if (!host.isMainScreen()) return;                            // the setup screens have no shortcuts
    if (e.key === 'Escape' && fsFallback) { e.preventDefault(); fsFallback = false; syncFullscreenUI(); return; }
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing) return;
    const tag = e.target && e.target.tagName;
    // the terminal's own input is a textarea too, so typing to Claude Code never reaches these shortcuts
    if (tag === 'TEXTAREA' || tag === 'INPUT' || tag === 'SELECT' || (e.target && e.target.isContentEditable)) return;
    if (e.key === 'm' || e.key === 'M') { e.preventDefault(); toggleMute(); }
    else if (e.key === 'f' || e.key === 'F') { e.preventDefault(); toggleFullscreen(); }
    else if (e.key === 't' || e.key === 'T') { e.preventDefault(); toggleTheater(); }
    else if (e.key === ' ' && tag !== 'BUTTON' && tag !== 'SUMMARY') {
      e.preventDefault();
      if (!el.play.disabled) control('toggle');
    } else if (e.key === '-' || e.key === '_') { e.preventDefault(); if (!el.slower.disabled) control('slower'); }
    else if (e.key === '=' || e.key === '+') { e.preventDefault(); if (!el.faster.disabled) control('faster'); }
  });
  // POST with a time limit, so a request that gets no answer cannot hang a button
  async function post(path, init, ms) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), ms);
    try {
      return await fetch(api(path), Object.assign({method: 'POST', cache: 'no-store', signal: ctl.signal}, init || {}));
    } catch (err) {
      if (err && err.name === 'AbortError') throw new Error('no answer in ' + Math.round(ms / 1000) + ' s');
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }
  el.pic.addEventListener('load', () => { if (el.pic.naturalWidth) { S.hasFrame = true; renderPicState(); } });
  el.pic.addEventListener('error', () => { if (el.pic.getAttribute('src')) scheduleRetry(); });

  function renderPicState() {
    let title = '', sub = '';
    const g = S.game;
    if (S.youShown) {
      // the You card holds the picture's place: no placeholder, no picture under it
      el.placeholder.hidden = true;
      el.stage.classList.add('blank');
      el.stage.classList.remove('stale');
      return;
    }
    if (S.engine === 'starting') {
      title = 'Starting the engine';
      sub = 'It loads the game’s symbols first. This takes a few seconds.';
    } else if (S.engine === 'failed') {
      title = 'The engine stopped';
      sub = (S.engineError ? S.engineError + '. ' : '') + 'Restart it with the button above.';
    } else if (S.engine !== 'running') {
      title = 'The engine is not running';
      sub = 'It starts once the setup is done.';
    } else if (!S.connected && !S.status) {
      title = 'Connecting to the engine';
      sub = 'Retrying every 2 s.';
    } else if (S.status && !g) {
      title = 'No game running';
      sub = 'Start one with Start new game, or ask the agent to start one.';
    } else if (!S.hasFrame) {
      title = 'Waiting for the first frame';
      const c = S.status && S.status.capture;
      if (g && g.captureDll && /^failed/.test(g.captureDll)) sub = 'The capture DLL ' + g.captureDll + '.';
      else if (c && c.error) sub = 'Capture error: ' + c.error;
      else if (g && g.mode === 'headless-nodraw') sub = 'This run doesn’t draw, so there is no picture to show.';
      else if (c && !c.ready) sub = 'Capture is starting. The game draws its first frame once it is past loading.';
      else if (!S.streamOn) sub = 'The picture stream stopped. Reconnecting in 2 s.';
      else sub = 'The game draws its first frame once it is past loading.';
    }
    el.placeholder.hidden = !title;
    el.phTitle.textContent = title;
    el.phSub.textContent = sub;
    el.stage.classList.toggle('blank', !!title);
    el.stage.classList.toggle('stale', !title && isStale());
  }

  // ---- overlay: pointer and effects ------------------------------------------------------------------------
  const pctX = (x) => (x / S.capW * 100) + '%';
  const pctY = (y) => (y / S.capH * 100) + '%';
  function placePointer(x, y) {
    if (!isNum(x) || !isNum(y)) return;
    x = Math.max(0, Math.min(S.capW, x)); y = Math.max(0, Math.min(S.capH, y));
    S.pointer = {x, y};
    el.pointer.hidden = false;
    el.pointer.style.left = pctX(x);
    el.pointer.style.top = pctY(y);
  }
  function fx(cls, x, y, life, inner) {
    const e = h('div', 'mark ' + cls);
    e.style.left = pctX(x); e.style.top = pctY(y);
    if (inner) e.appendChild(inner);
    el.fx.appendChild(e);
    setTimeout(() => e.remove(), life);
    while (el.fx.childElementCount > 24) el.fx.firstElementChild.remove();
    return e;
  }
  function rippleClick(a) {
    const right = a.button === 'right';
    const cls = right ? 'ripple right' : 'ripple left';
    fx(cls, a.x, a.y, 900);
    if (a.double) setTimeout(() => fx(cls + ' second', a.x, a.y, 900), reducedMotion.matches ? 0 : 140);
  }
  const SVGNS = 'http://www.w3.org/2000/svg';
  function dragTrail(a) {
    const g = document.createElementNS(SVGNS, 'g');
    g.setAttribute('class', 'trail' + (a.button === 'right' ? ' right' : ''));
    const line = document.createElementNS(SVGNS, 'line');
    line.setAttribute('x1', a.x1); line.setAttribute('y1', a.y1);
    line.setAttribute('x2', a.x2); line.setAttribute('y2', a.y2);
    line.setAttribute('vector-effect', 'non-scaling-stroke');
    g.appendChild(line);
    el.trails.appendChild(g);
    fx('dot start' + (a.button === 'right' ? ' right' : ''), a.x1, a.y1, 1800);
    fx('dot end' + (a.button === 'right' ? ' right' : ''), a.x2, a.y2, 1800);
    setTimeout(() => g.remove(), 1800);
    while (el.trails.childElementCount > 8) el.trails.firstElementChild.remove();
  }
  function wheelMark(a) {
    const notches = Math.max(1, Math.min(3, Math.round(Math.abs(a.delta || 120) / 120)));
    const up = (a.delta || 0) > 0;
    const wrap = h('span', 'wheel-in');
    for (let i = 0; i < notches; i++) wrap.appendChild(h('span', 'chev'));
    fx('wheel ' + (up ? 'up' : 'down'), a.x, a.y, 1100, wrap);
  }
  let captionTimer = 0;
  function showCaption(parts) {
    el.caption.replaceChildren(...parts);
    el.caption.classList.remove('show');
    void el.caption.offsetWidth;
    el.caption.classList.add('show');
    clearTimeout(captionTimer);
    captionTimer = setTimeout(() => el.caption.classList.remove('show'), 1800);
  }
  function animateAction(op, a) {
    if (!a) return;
    switch (op) {
      case 'move': placePointer(a.x, a.y); break;
      case 'click': placePointer(a.x, a.y); if (isNum(a.x) && isNum(a.y)) rippleClick(a); break;
      case 'drag':
        if ([a.x1, a.y1, a.x2, a.y2].every(isNum)) { placePointer(a.x1, a.y1); dragTrail(a); setTimeout(() => placePointer(a.x2, a.y2), 30); }
        break;
      case 'wheel': placePointer(a.x, a.y); if (isNum(a.x) && isNum(a.y)) wheelMark(a); break;
      case 'key': showCaption([h('kbd', null, keyCombo(a))]); break;
      case 'type': showCaption([h('span', 'cap-label', 'typed '), h('q', null, clip(a.text, 48))]); break;
      default: break;
    }
  }

  // ---- action feed -------------------------------------------------------------------------------------------
  function describeArgs(op, a) {
    a = a || {};
    switch (op) {
      case 'move': return isNum(a.x) ? 'to ' + xy(a.x, a.y) : '';
      case 'click': return [a.button === 'right' ? 'right' : 'left', a.double ? 'double' : '', isNum(a.x) ? 'at ' + xy(a.x, a.y) : '']
        .filter(Boolean).join(' ');
      case 'drag': return (a.button === 'right' ? 'right ' : '') + (isNum(a.x1) ? xy(a.x1, a.y1) + ' to ' + xy(a.x2, a.y2) : '');
      case 'wheel': return ((a.delta || 0) > 0 ? 'up' : 'down') + (isNum(a.delta) ? ' ' + Math.abs(a.delta) : '') +
        (isNum(a.x) ? ' at ' + xy(a.x, a.y) : '');
      case 'key': return keyCombo(a);
      case 'type': return '“' + clip(a.text, 60) + '”';
      case 'ally_request': return clip(a.text, 200);     // RON Revived's ally request, as the agent got it
      default: {
        const bits = [];
        for (const k of Object.keys(a)) {
          const v = a[k];
          if (v == null || typeof v === 'object') continue;
          bits.push(Object.keys(a).length === 1 ? String(v) : k + ' ' + v);
          if (bits.length >= 3) break;
        }
        return clip(bits.join(', '), 80);
      }
    }
  }
  const OP_NAMES = {click: 'Click', move: 'Move', drag: 'Drag', wheel: 'Scroll', key: 'Key', type: 'Type',
    look: 'Agent is looking at the game', screenshot: 'Agent kept a picture', console: 'Console',
    restart: 'Restarted the match', ctw: 'Started a new Conquer the World campaign', stop: 'Stopped the game',
    start: 'Started the game', pause: 'Paused', resume: 'Resumed', step: 'Ran a step',
    ally_request: 'Ally'};
  const QUIET_ARGS = {look: true, screenshot: true};   // a sentence of their own: no arguments, no file names
  // ---- conversation: the person's messages and the agent's replies -------------------------------------------
  // A message's state comes from message-read / message-answered and, after a (re)connect, from the engine's
  // talk-state event (C4), so an answered message stays answered across reconnects. Button messages (End game,
  // Pause...) need no answer: they read "Not read yet", then "Read".
  const SAY_KIND = {end: 'You pressed End game', restart: 'You pressed Restart game',
    ctw: 'You started a new Conquer the World campaign', battle: 'You started a new battle',
    quick: 'You started a Random Quick Match',
    pause: 'You paused the match', resume: 'You resumed the match', speed: 'You changed the game speed',
    playmode: 'You switched the play mode', sight: 'You switched Matrix Vision', revived: 'You switched RoN: Revived'};
  const msgs = new Map();       // message number -> {kind, state, read, answered, el}
  const checks = new Map();     // a play check's time (M:SS) -> its answer state (addCheck, addSaid)
  function msgFor(id) {
    let m = msgs.get(id);
    if (!m) { m = {kind: null, state: null, read: null, answered: null, el: null}; msgs.set(id, m); }
    return m;
  }
  function renderMsg(id) {
    const m = msgs.get(id);
    if (!m || !m.el) return;
    const button = !!m.kind && m.kind !== 'say';
    let text = 'Not read yet', state = 'unread', at = null;
    if (!button && (m.answered || m.state === 'answered')) {
      text = 'Answered'; state = 'answered'; at = isNum(m.answered) ? 'Answered at ' + wall(m.answered) : '';
    } else if (m.read || m.state === 'read' || m.state === 'answered') {
      text = button ? 'Read' : 'Read, no answer yet'; state = button ? 'seen' : 'read';
      at = isNum(m.read) ? 'Read at ' + wall(m.read) : '';
    }
    if (m.el.textContent !== text) m.el.textContent = text;
    m.el.dataset.state = state;
    m.el.title = at || '';
  }
  function addSaid(ev) {
    const a = ev.args || {};
    const mine = ev.op === 'say';
    const li = h('li', 'act said ' + (mine ? 'from-user' : 'from-agent'));
    li.dataset.op = ev.op;
    if (mine && a.kind && a.kind !== 'say') li.classList.add('button-msg');
    if (mine && isNum(a.id)) li.dataset.msg = String(a.id);
    const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
    when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
    const body = h('span', 'act-body');
    const who = h('span', 'op', mine ? (SAY_KIND[a.kind] || 'You') : 'Agent');
    // typed messages carry their number, which the agent answers by (reply --to 12)
    if (mine && (!a.kind || a.kind === 'say') && isNum(a.id)) who.append(h('span', 'said-id', ' #' + a.id));
    if (!mine && Array.isArray(a.to) && a.to.length) who.append(h('span', 'said-id', ' to #' + a.to.join(', #')));
    if (!mine && a.check) {
      who.append(h('span', 'said-id', ' on the play check at ' + a.check));
      const st = checks.get(a.check);
      if (st) { st.textContent = 'Answered'; st.dataset.state = 'answered'; st.title = ev.t ? 'Answered at ' + wall(ev.t) : ''; }
    }
    body.append(who);
    body.append(h('span', 'said-text', clip(a.text, 2000)));
    const meta = h('span', 'act-meta');
    if (mine) {
      const st = h('span', 'said-state', 'Not read yet');
      meta.append(st);
      if (isNum(a.id)) {
        const m = msgFor(a.id);
        m.kind = a.kind || 'say';
        m.el = st;
        renderMsg(a.id);
      }
    }
    li.append(when, body, meta);
    el.acts.prepend(li);
    while (el.acts.childElementCount > MAX_ACTIONS) el.acts.lastElementChild.remove();
    el.actEmpty.hidden = true;
  }
  // the engine's play check (every 2 game minutes): the rules broken now, which the agent answers in the feed
  function addCheck(ev) {
    const a = ev.args || {};
    const items = Array.isArray(a.items) ? a.items : [];
    const li = h('li', 'act check' + (items.length ? ' warn' : ''));
    li.dataset.op = 'play_check';
    const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
    when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
    const body = h('span', 'act-body');
    const line = h('span', 'act-line');
    line.append(h('span', 'op', 'Play check'));
    body.append(line);
    const res = h('span', 'act-res');
    for (const it of items) res.append(h('span', 'res res-warn', clip(it.text, 240)));
    const old = isNum(a.old) && a.old > 0 ? a.old : 0;
    if (a.why) res.append(h('span', 'res res-note', 'Reminders only: ' + clip(a.why, 200)));
    else if (!items.length) res.append(h('span', 'res res-note', old
      ? 'Nothing new broken (' + old + ' misplaced building' + (old === 1 ? '' : 's') + ' named before)'
      : 'The checked rules hold'));
    else if (old) res.append(h('span', 'res res-note', 'And ' + old + ' misplaced building' + (old === 1 ? '' : 's') + ' named before'));
    body.append(res);
    const meta = h('span', 'act-meta');
    if (items.length && a.at) {                     // the agent answers it with reply --check (addSaid marks it)
      const st = h('span', 'said-state', 'Waiting for the agent\'s answer');
      st.dataset.state = 'read';
      meta.append(st);
      checks.set(a.at, st);
      while (checks.size > 40) checks.delete(checks.keys().next().value);
    }
    li.append(when, body, meta);
    el.acts.prepend(li);
    while (el.acts.childElementCount > MAX_ACTIONS) el.acts.lastElementChild.remove();
    el.actEmpty.hidden = true;
  }
  function markRead(id, t) {
    const m = msgFor(id);
    m.read = isNum(t) ? t : (m.read || true);
    renderMsg(id);
  }
  // the agent replied after reading it (the engine reminds it of a read message until it does)
  function markAnswered(id, t) {
    const m = msgFor(id);
    m.answered = isNum(t) ? t : (m.answered || true);
    renderMsg(id);
  }
  // The engine's talk-state lists every message it keeps, so it is the truth: a listed message takes its state
  // from it (a read or answered mark from before does not outlive it), and a message it no longer lists is from
  // an earlier engine run or too old to change, so its line keeps what it last showed.
  function applyTalkState(list) {
    const listed = new Set();
    for (const x of Array.isArray(list) ? list : []) {
      if (!x || !isNum(x.n)) continue;
      listed.add(x.n);
      const m = msgFor(x.n);
      if (x.kind) m.kind = x.kind;
      m.state = x.state;
      if (x.state === 'unread') { m.read = null; m.answered = null; } else if (x.state === 'read') m.answered = null;
      renderMsg(x.n);
    }
    for (const id of [...msgs.keys()]) if (!listed.has(id)) forgetMessage(id);
  }
  // message numbers start at 1 again in every engine process: an earlier run's lines stop answering to them
  function forgetMessage(id) {
    const m = msgs.get(id);
    msgs.delete(id);
    if (!m || !m.el) return;
    const li = m.el.closest('li');
    if (li) delete li.dataset.msg;
    m.el.title = 'From an earlier engine run' + (m.el.title ? ' (' + m.el.title + ')' : '');
  }
  function forgetMessages() {
    checks.clear();
    for (const id of [...msgs.keys()]) forgetMessage(id);
  }

  // the person's own play controls (pause, play, speed) are told by the message each one leaves for the agent
  const USER_SPEED = {SLOWER: 1, FASTER: 1};
  function addAction(ev) {
    const op = String(ev.op || '?');
    if (op === 'say' || op === 'reply') { addSaid(ev); return; }
    if (op === 'play_check') { addCheck(ev); return; }
    const mine = ev.source === 'viewer' && (op === 'pause' || op === 'resume' ||
      (op === 'key' && USER_SPEED[(ev.args || {}).command]));
    if (mine && !(ev.result || {}).error && !ev.error) return;
    const r = ev.result || {};
    const err = r.error || ev.error;
    const li = h('li', 'act');
    li.dataset.op = op;
    const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
    when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
    const body = h('span', 'act-body');
    const line = h('span', 'act-line');
    const opEl = h('span', 'op', OP_NAMES[op] || op);
    if (op === 'click' && (ev.args || {}).button === 'right') opEl.classList.add('right');
    if (QUIET_ARGS[op]) line.append(opEl); else line.append(opEl, ' ', h('span', 'args', describeArgs(op, ev.args)));
    body.append(line);
    const flags = [];
    if (err) { li.classList.add('err'); flags.push(h('span', 'res res-err', clip(err, 200))); }
    if (r.modal_before) { li.classList.add('warn'); flags.push(h('span', 'res res-warn', 'A modal window was already open: it may have taken the input')); }
    else if (r.modal) flags.push(h('span', 'res res-note', 'Opened a modal window'));
    if (r.paused) { li.classList.add('warn'); flags.push(h('span', 'res res-warn', 'The game is paused')); }
    if (r.stale) { li.classList.add('warn'); flags.push(h('span', 'res res-warn', clip(r.warning || 'An old picture', 240))); }
    for (const c of (Array.isArray(r.changes) ? r.changes : [])) {
      const moved = /CAMERA MOVED/.test(c);
      if (moved) li.classList.add('warn');
      flags.push(h('span', 'res ' + (moved ? 'res-warn' : 'res-note'),
        clip(moved ? 'The camera moved' : c.replace(' -> ', ' → '), 160)));
    }
    if (r.no_change) flags.push(h('span', 'res res-note', 'Nothing changed: the click may have hit nothing'));
    if (!err && r.path && !QUIET_ARGS[op]) flags.push(h('span', 'res res-path', clip(r.path, 160)));
    if (flags.length) { const fl = h('span', 'act-res'); fl.append(...flags); body.append(fl); }
    const meta = h('span', 'act-meta');
    meta.append(h('span', 'src src-' + (ev.source === 'mcp' ? 'mcp' : 'cli'), ev.source || '?'));
    if (isNum(ev.ms)) meta.append(h('span', 'ms', ev.ms + ' ms'));
    li.append(when, body, meta);
    el.acts.prepend(li);
    while (el.acts.childElementCount > MAX_ACTIONS) el.acts.lastElementChild.remove();
    S.actions++;
    el.actCount.textContent = num(Math.min(S.actions, MAX_ACTIONS)) + (S.actions > MAX_ACTIONS ? '+' : '');
    el.actEmpty.hidden = true;
    if (!err) animateAction(op, ev.args);   // a refused action never reached the game
  }

  // ---- log feed ------------------------------------------------------------------------------------------------
  const SRC_NAMES = {A: 'debug', W: 'debug', H: 'headless', C: 'capture', P: 'pop-up', L: 'load'};
  const SRC_TITLES = {A: 'OutputDebugStringA', W: 'OutputDebugStringW', H: 'headless mode', C: 'capture DLL',
    P: 'pop-up', L: 'library load'};
  function trimLogs() {
    while (el.logs.childElementCount > MAX_LOG) el.logs.lastElementChild.remove();
    el.logCount.textContent = num(Math.min(S.logs + S.popups, MAX_LOG)) + (S.logs + S.popups > MAX_LOG ? '+' : '');
    el.logEmpty.hidden = true;
  }
  function addLog(ev) {
    const src = String(ev.src || '?');
    const li = h('li', 'log');
    li.dataset.src = src;
    const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
    when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
    const tag = h('span', 'tag', SRC_NAMES[src] || src);
    tag.title = SRC_TITLES[src] || 'source ' + src;
    li.append(when, tag, h('span', 'text', clip(ev.text, 600)));
    el.logs.prepend(li);
    S.logs++;
    trimLogs();
  }
  function addPopup(ev) {
    const li = h('li', 'popup');
    const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
    when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
    const box = h('div', 'pop-body');
    box.append(h('strong', 'pop-cap', ev.caption ? clip(ev.caption, 120) : 'Pop-up'));
    if (ev.text) box.append(h('p', 'pop-text', clip(ev.text, 600)));
    box.append(h('p', 'pop-ans', ev.shown ? 'Shown in the game' :
      ev.answer ? 'Answered: ' + clip(ev.answer, 80) : 'Not answered'));
    li.append(when, box);
    el.logs.prepend(li);
    S.popups++;
    el.popCount.hidden = false;
    el.popCount.textContent = S.popups === 1 ? '1 pop-up' : num(S.popups) + ' pop-ups';
    trimLogs();
  }

  // ---- status line -----------------------------------------------------------------------------------------
  function isStale() { return !S.lastStatus || Date.now() - S.lastStatus > STALE_MS; }
  function fact(label, value, kind, title) {
    const wrap = h('div', 'fact');
    if (kind) wrap.dataset.kind = kind;
    if (title) wrap.title = title;
    wrap.append(h('dt', null, label), h('dd', null, value));
    return wrap;
  }
  function renderStatus() {
    const st = S.status, g = S.game;
    const c = st && st.capture;
    if (!g) {
      el.clock.textContent = '--:--';
      el.frameno.textContent = S.engine !== 'running' ? 'no engine' : st ? 'no game' : 'waiting for the engine';
      if (S.engine === 'failed') setState('Engine stopped', 'down');
      else if (S.engine === 'starting') setState('Starting the engine', 'idle');
      else if (S.engine !== 'running') setState('No engine', 'idle');
      else setState(st ? 'No game' : 'Connecting', 'idle');
      setExe(null);
    } else {
      el.clock.textContent = gameTime(g.frame);
      el.frameno.textContent = isNum(g.frame) ? 'frame ' + num(g.frame) : 'frame –';
      const you = st && st.player === 'you';
      if (g.paused) setState(you ? 'You paused' : 'Paused', 'paused');
      else if (g.playing) setState((you ? 'You are playing' : 'Playing') + (g.mp ? ', multiplayer' : ''), 'playing');
      else if (st && st.play_locked) setState('In the menus: Play-by-LMH until a battle starts', 'menu');
      else setState(you ? 'You are in the menus' : 'In the menus', 'menu');
      setExe(g.exe_variant);
    }
    renderKind(g ? st.kind : null);
    renderMods(g ? st.mods : null);
    renderRevived();
    renderDebug(st && st.debug);
    const f = [];
    let frozen = '';
    if (g) {
      const mode = g.mode === 'headless' ? 'Headless' : g.mode === 'headless-nodraw' ? 'Headless, no drawing'
        : g.mode === 'visible' ? 'Visible window' : (g.mode || '–');
      f.push(fact('Mode', mode + (g.activation ? ', activation by ' + g.activation : ''),
        g.headlessError ? 'err' : null, g.headlessError ? 'Headless error: ' + g.headlessError : null));
      if (g.headlessError) f.push(fact('Headless error', clip(g.headlessError, 80), 'err'));
      if (g.modal) f.push(fact('Window', 'A modal window is open', 'warn'));
      if (g.playing && !g.mp && !(st && st.online) && isNum(g.speed)) {
        f.push(fact('Speed', speedNames[g.speed] || 'Speed ' + g.speed));
      }
    }
    if (c) {
      f.push(fact('Picture', isNum(c.width) ? c.width + ' × ' + c.height : '–'));
      let cap, kind = null;
      if (c.error) { cap = clip(c.error, 60); kind = 'err'; }
      else if (c.ready) cap = 'live' + (isNum(c.encode_ms) ? ', ' + c.encode_ms + ' ms encode' : '');
      else if (c.wanted) cap = 'starting';
      else cap = 'idle';
      f.push(fact('Capture', cap, kind, c.error ? c.error : (isNum(c.seq) ? 'frame ' + num(c.seq) + ' captured' : null)));
      if (isNum(c.lag) && c.lag > LAG_FRAMES && S.streamOn && S.hasFrame && !c.error) {
        frozen = 'Picture frozen, ' + Math.round(c.lag / FPS) + ' s behind the game';
        f.push(fact('Picture', 'frozen, ' + Math.round(c.lag / FPS) + ' s behind the game', 'warn',
          'The newest picture is from frame ' + num(c.game_frame) + '; the game is at frame ' + num(g && g.frame)));
      }
    } else if (g) {
      const failed = g.captureDll && /^failed/.test(g.captureDll);
      f.push(fact('Capture', failed ? 'DLL ' + clip(g.captureDll, 60) : (g.captureDll || 'off'), failed ? 'err' : null));
    }
    if (g) {
      const a = st && st.audio;
      if (a && a.error) {
        f.push(fact('Sound', clip(a.error, 60), 'err', a.error));
      } else if (a && a.state === 'hooked') {
        const khz = a.sample_rate ? (a.sample_rate / 1000).toFixed(a.sample_rate % 1000 ? 1 : 0) + ' kHz' : 'ready';
        const sText = S.muted ? khz + ', muted' : audioBlocked() ? khz + ', click to hear'
          : S.audioOn ? khz + ', live' : khz;
        f.push(fact('Sound', sText, audioBlocked() ? 'warn' : null,
          num(a.callbacks) + ' callbacks, ' + num(a.active_cbs) + ' with sound'));
      } else if (g.mode === 'headless-nodraw' || (a && a.state === 'off')) {
        f.push(fact('Sound', 'off'));
      }
      f.push(fact('Drawn', num(g.drawn) + ' drawn, ' + num(g.presented) + ' shown', null,
        num(g.flips) + ' flips'));
      const cleared = g.activeCleared || 0;
      f.push(fact('Activation cleared', cleared === 1 ? 'once' : num(cleared) + ' times', cleared > 0 ? 'warn' : null,
        'How often the game cleared its activation flag and the engine set it again'));
    }
    if (st && isNum(st.streams)) f.push(fact('Viewers', num(st.streams)));
    el.facts.replaceChildren(...f);
    el.frozen.hidden = !frozen;
    if (frozen) el.frozen.textContent = frozen;
    el.shot.disabled = !g || shotBusy;
    renderSoundBtn();
    renderButtons();
    renderTransport();
    renderPlayMode();
    renderLink();
  }
  function setState(text, kind) { el.state.textContent = text; el.state.dataset.kind = kind; }
  // ---- the toolbar's game kind (single player or online, and which match) and which game (the mods) ----------
  function renderKind(k) {
    el.kind.hidden = !k;
    if (!k) return;
    el.kind.dataset.where = k.where || 'single';
    setText(el.kindWhere, k.where_label || 'Single player');
    const what = [k.kind, k.detail].filter(Boolean).join(': ');
    setText(el.kindWhat, what);
    el.kind.title = k.where_label + (what ? ', ' + what : '');
  }
  // the debug status (docs/debug-sessions.md "The window"): the session's mode and counts on one pill, which opens a
  // card with the last severe problem (Open folder), Open session folder, and Severe mark in the agent's games. No
  // toast: a severe problem the person has not looked at yet fills its count in madder until the card is opened.
  const dbgSeen = {folder: '', severe: 0};
  function renderDebug(d) {
    const on = !!(d && d.folder);
    el.dbg.hidden = !on;
    if (!on) { setDbgPop(false); return; }
    if (d.folder !== dbgSeen.folder) { dbgSeen.folder = d.folder; dbgSeen.severe = 0; }
    const mp = d.mode === 'multiplayer';
    el.dbg.dataset.mode = mp ? 'multiplayer' : 'single';
    setText(el.dbgModeText, mp ? 'Multiplayer debug' : '');
    const problems = isNum(d.problems) ? d.problems : 0, severe = isNum(d.severe) ? d.severe : 0;
    setText(el.dbgProblems, num(problems));
    setText(el.dbgProblemsL, problems === 1 ? 'problem' : 'problems');
    setText(el.dbgSevere, num(severe));
    if (severe > 0) el.dbgSevereBox.dataset.some = '1'; else delete el.dbgSevereBox.dataset.some;
    if (!el.dbgPop.hidden) dbgSeen.severe = severe;
    if (severe > dbgSeen.severe) el.dbgSevereBox.dataset.new = '1'; else delete el.dbgSevereBox.dataset.new;
    dbgSeen.shown = severe;
    setText(el.dbgPopSub, mp ? 'Multiplayer debug: the debugger only reads the game, so every player stays in step.'
      : 'Single player. Every game the debugger starts is recorded, whoever plays.');
    renderDebugRecent(problems, Array.isArray(d.recent) ? d.recent : null);
    const last = d.last;
    el.dbgLast.hidden = !last;
    el.dbgNone.hidden = !!last;
    // the count the pill shows is every problem line in the timeline, severe or not: say which of them is severe
    setText(el.dbgNone, problems === 0 ? 'No problem so far.'
      : problems === 1 ? 'It is not severe.' : 'None of them is severe so far.');
    let lastText = '';
    if (last) {
      lastText = (last.at ? last.at + ' ' : '') + [last.kind, last.text].filter(Boolean).join(': ');
      setText(el.dbgLastText, lastText);
      el.dbgLastOpen.dataset.path = last.folder || '';
    }
    el.dbgBtn.title = 'This game\'s debug session: ' + num(problems) + ' ' + (problems === 1 ? 'problem' : 'problems') +
      ' in its timeline, ' + num(severe) + ' severe, each saved in a folder of its own' +
      (lastText ? '. Last: ' + lastText : '') + (mp ? '. Multiplayer debug: reads only' : '');
    el.dbgOpen.dataset.path = d.folder;
    // Severe mark here in the agent's games; in the person's own game it is on the You card
    el.dbgMark.hidden = !S.game || !S.status || S.status.player === 'you';
  }
  // the problem lines behind the count (status.debug.recent: the latest few, oldest first, {at, kind, text, n}), newest
  // last as in the timeline; the rest are named by count and by where they are. An engine without the list: the
  // count and where it is recorded, in words.
  const DBG_KINDS = {warning: 'Game warning', script: 'Script error', plugin: 'Plugin log', severe: 'Severe'};
  let dbgRecentKey = '';
  function renderDebugRecent(problems, recent) {
    const key = problems + '|' + JSON.stringify(recent);
    if (key === dbgRecentKey) return;
    dbgRecentKey = key;
    el.dbgRecent.hidden = problems === 0;
    if (problems === 0) return;
    const rows = recent || [];
    const shown = rows.reduce((a, p) => a + (isNum(p.n) && p.n > 0 ? p.n : 1), 0);
    setText(el.dbgRecentL, problems === 1 ? 'The problem' : rows.length > 1 ? 'Latest problems' : 'Latest problem');
    el.dbgList.replaceChildren(...rows.map((p) => {
      const li = h('li');
      li.dataset.kind = p.kind || '';
      li.append(h('span', 'dbg-at', p.at || '--:--'));
      const line = h('span', 'dbg-line');
      // a game warning's text repeats its level word ("WARNING: ..."): the kind says it already
      const text = p.kind === 'warning' ? String(p.text || '').replace(/^WARNING:\s*/, '') : String(p.text || '');
      line.append(h('span', 'dbg-kind', DBG_KINDS[p.kind] || p.kind || 'Problem'), ' ' + text);
      if (isNum(p.n) && p.n > 1) {
        const rep = h('span', 'dbg-rep', '×' + num(p.n));
        rep.title = num(p.n) + ' times in a row';
        line.append(rep);
      }
      li.append(line);
      return li;
    }));
    el.dbgList.hidden = !rows.length;
    const rest = problems - shown;
    el.dbgMore.hidden = rest <= 0;
    if (rest > 0) {
      setText(el.dbgMore, rows.length
        ? num(rest) + ' earlier ' + (rest === 1 ? 'problem is' : 'problems are') + ' in timeline.txt in the session folder.'
        : (problems === 1 ? 'One problem is' : num(problems) + ' problems are') +
          ' recorded in timeline.txt in the session folder.');
    }
  }
  function setDbgPop(open) {
    if (el.dbgPop.hidden === !open) return;
    // the card opens leftwards from the pill's right end; when the row wraps the pill to its start (narrow windows),
    // there is no room to the left, so it opens rightwards from the pill's left end
    if (open) {
      const r = el.dbgBtn.getBoundingClientRect();
      if (r.right - Math.min(380, innerWidth - 24) < 8) el.dbgPop.dataset.side = 'right';
      else delete el.dbgPop.dataset.side;
    }
    el.dbgPop.hidden = !open;
    el.dbgBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) {
      dbgSeen.severe = dbgSeen.shown || 0;
      delete el.dbgSevereBox.dataset.new;
    }
  }
  el.dbgBtn.addEventListener('click', () => setDbgPop(el.dbgPop.hidden));
  document.addEventListener('pointerdown', (e) => {
    if (!el.dbgPop.hidden && !el.dbgPop.contains(e.target) && !el.dbgBtn.contains(e.target)) setDbgPop(false);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !el.dbgPop.hidden) { setDbgPop(false); el.dbgBtn.focus(); }
  });
  let modsKey = '';
  function renderMods(m) {
    el.modBtn.hidden = !m;
    if (!m) { setModPop(false); modsKey = ''; return; }
    const key = JSON.stringify(m);
    if (key === modsKey) return;
    modsKey = key;
    const n = (m.plugins || []).length;
    el.modBtn.dataset.kind = m.kind;
    const revived = m.kind === 'revived' && m.plugins[0];
    setText(el.modName, m.label + (revived && revived.version ? ' ' + revived.version : ''));
    el.modCount.hidden = m.kind !== 'modded';
    setText(el.modCount, n === 1 ? '1 plugin' : num(n) + ' plugins');
    if (m.kind === 'vanilla') {
      el.modBtn.setAttribute('aria-disabled', 'true');
      el.modBtn.title = 'The stock game: no plugin is loaded' +
        (m.loader ? ' (the plugin loader is there, ' + (m.loader.version || 'version unknown') + ')' : '');
      setModPop(false);
    } else {
      el.modBtn.removeAttribute('aria-disabled');
      el.modBtn.title = 'Show the plugins the game loaded';
    }
    setText(el.modPopSub, (n === 1 ? 'One plugin is' : num(n) + ' plugins are') + ' loaded in the running game' +
      (m.loader ? ', through the plugin loader ' + (m.loader.version || '') : '') + '.');
    el.modPopList.replaceChildren(...(m.plugins || []).map((p) => {
      const li = h('li');
      const head = h('div', 'mp-head');
      head.append(h('span', 'mp-name', p.name || p.file));
      if (p.version) head.append(h('span', 'mp-ver', p.version));
      li.append(head);
      if (p.author) li.append(h('p', 'mp-by', 'By ' + p.author));
      if (p.description) li.append(h('p', 'mp-desc', p.description));
      li.append(h('p', 'mp-file', p.file));
      return li;
    }));
  }
  function setModPop(open) {
    if (open && el.modBtn.dataset.kind === 'vanilla') open = false;
    if (el.modPop.hidden === !open) return;
    el.modPop.hidden = !open;
    el.modBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  el.modBtn.addEventListener('click', () => setModPop(el.modPop.hidden));
  document.addEventListener('pointerdown', (e) => {
    if (!el.modPop.hidden && !el.modPop.contains(e.target) && !el.modBtn.contains(e.target)) setModPop(false);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !el.modPop.hidden) { setModPop(false); el.modBtn.focus(); }
  });
  // ---- the RoN: Revived switch (docs/revived-switch.md) ------------------------------------------------------------
  // The setting the next start uses, from status.revived (the engine reads plugins\load-order.txt); the person's alone.
  // With no game a flip saves it at once. With a game running the window asks first: Apply & Restart, Apply & Wait or
  // Cancel; in a multiplayer game Apply & Restart says the goodbye in the chat before the game closes.
  let rvBusy = false, rvWant = null;
  function rvState() { return (S.status || {}).revived || null; }
  function renderRevived() {
    const st = S.status || {}, r = rvState();
    el.revived.hidden = !(r && r.installed);
    if (el.revived.hidden) return;
    const on = r.on !== false;
    el.revived.dataset.on = on ? '1' : '0';
    el.rvSwitch.setAttribute('aria-checked', on ? 'true' : 'false');
    el.rvSwitch.setAttribute('aria-label', 'RoN: Revived ' + (on ? 'on' : 'off') + ' at the next start');
    if (r.pending) el.revived.dataset.pending = '1'; else delete el.revived.dataset.pending;
    // the installed version: shown while the switch stands alone (no game, so no plugins pill to name it)
    setText(el.rvVer, r.version ? ' ' + r.version : '');
    const why = !r.available ? (r.reason || 'RoN: Revived is not installed as a plugin')
      : !S.connected ? 'The engine is not connected'
      : st.busy ? 'Wait until the debugger has finished what it is doing' : '';
    el.rvSwitch.disabled = !!why || rvBusy;
    el.revived.title = why || 'RoN: Revived' + (r.version ? ' ' + r.version : '') + ' is ' + (on ? 'on' : 'off') +
      ' for the next start' +
      (r.pending ? ': the running game started with it ' + (on ? 'off' : 'on') + ' and keeps that until it restarts'
        : '') + '. Click to turn it ' + (on ? 'off' : 'on') + '.';
  }
  function flipRevived(want) {
    const r = rvState();
    if (!r || !r.available || rvBusy || (S.status || {}).busy || want === (r.on !== false)) return;
    if (!S.game) { applyRevived(want, 'write'); return; }
    rvWant = want;
    setText(el.rvTitle, (want ? 'Enable' : 'Disable') + ' RoN: Revived');
    el.rvByeRow.hidden = !r.multiplayer;
    el.rvBye.value = r.goodbye || '';
    dlgMsg(el.rvMsg, '');
    openDialog(el.rvDlg);
    el.rvCancel.focus();        // a held Enter on the switch repeats into here: never onto Apply & Restart
  }
  function rvDialogButtons(disabled) {
    for (const b of [el.rvRestart, el.rvWait, el.rvCancel]) b.disabled = disabled;
  }
  async function applyRevived(want, action) {
    if (rvBusy) return;
    const r = rvState() || {};
    const inDialog = el.rvDlg.open;
    const word = want ? 'on' : 'off';
    const body = {on: want, action};
    const bye = action === 'restart' && r.multiplayer;
    if (bye) body.goodbye = el.rvBye.value;
    rvBusy = true; rvDialogButtons(true); renderRevived();
    if (inDialog) dlgMsg(el.rvMsg, action === 'restart' ? 'Applying and restarting…' : 'Applying…');
    try {
      if (action === 'restart' && youPlays()) await grantFront();
      const res = await post('api/revived', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)}, 15000);
      let d = null;
      try { d = await res.json(); } catch (_) { d = {error: 'the engine answered ' + res.status}; }
      if (d.error) {
        if (inDialog) dlgMsg(el.rvMsg, 'Not applied: ' + d.error, 'err');
        else say('RoN: Revived not changed: ' + d.error, 'err');
        return;
      }
      if (S.status && S.status.revived) {
        const loaded = S.status.revived.loaded;
        S.status.revived = Object.assign({}, S.status.revived, {on: want,
          pending: !!S.game && loaded !== null && loaded !== undefined && loaded !== want});
      }
      if (inDialog) closeRevived();
      if (action === 'restart') {
        holdWait('revived');
        say((bye && String(body.goodbye || '').trim() ? 'Saying goodbye in the chat, then restarting'
          : 'Restarting') + ' the game with RoN: Revived ' + word + '…', 'busy');
      } else if (S.game) {
        say('RoN: Revived is ' + word + ' for the next start. The running game keeps going until you end or ' +
          'restart it.', 'ok');
      } else {
        say('RoN: Revived is ' + word + '. The next start ' + (want ? 'loads it.' : 'loads the stock game.'), 'ok');
      }
    } catch (e) {
      const text = 'RoN: Revived not changed: the engine did not answer (' + (e && e.message || e) + ')';
      if (inDialog) dlgMsg(el.rvMsg, text, 'err'); else say(text, 'err');
    } finally {
      rvBusy = false; rvDialogButtons(false); renderRevived();
    }
  }
  function closeRevived() {
    rvWant = null;
    if (typeof el.rvDlg.close === 'function') el.rvDlg.close(); else el.rvDlg.removeAttribute('open');
  }
  el.rvSwitch.addEventListener('click', () => flipRevived((rvState() || {}).on === false));
  // the tail's name is part of the control, as a label is: a click on it flips the switch (the switch keeps the focus)
  el.revived.querySelector('.rv-name').addEventListener('click', () => {
    if (!el.rvSwitch.disabled) { el.rvSwitch.focus(); el.rvSwitch.click(); }
  });
  el.rvForm.addEventListener('submit', (e) => { e.preventDefault(); if (rvWant !== null) applyRevived(rvWant, 'restart'); });
  el.rvWait.addEventListener('click', () => { if (rvWant !== null) applyRevived(rvWant, 'write'); });
  el.rvCancel.addEventListener('click', () => { if (!rvBusy) closeRevived(); });
  el.rvDlg.addEventListener('cancel', (e) => { if (rvBusy) e.preventDefault(); });
  // the close event comes a moment after close(): when the popup has opened again by then (Cancel, then the switch at
  // once), this event belongs to the earlier popup and must not clear the new one's choice
  el.rvDlg.addEventListener('close', () => {
    if (el.rvDlg.open) return;
    rvWant = null;
    if (!el.rvSwitch.disabled) el.rvSwitch.focus();
  });
  el.rvDlg.addEventListener('click', (e) => {
    // a click on the backdrop (outside the window's box) cancels, as Esc does
    if (e.target !== el.rvDlg || rvBusy) return;
    const b = el.rvDlg.getBoundingClientRect();
    if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom) closeRevived();
  });
  function setExe(v) {
    el.exe.hidden = !S.game;
    if (!v) { el.exe.textContent = 'exe unknown'; el.exe.dataset.kind = 'unknown'; el.exe.title = ''; return; }
    const big = /4\s*gb/i.test(v);
    el.exe.replaceChildren(h('span', 'exe-name', v), h('span', 'exe-mem', big ? '4 GB' : '2 GB only'));
    el.exe.dataset.kind = big ? 'big' : 'small';
    el.exe.title = big ? 'The exe has the 4 GB (large address aware) flag' : 'The exe lacks the 4 GB flag: the game can use only 2 GB';
  }
  function renderLink() {
    let text, kind;
    if (S.engine !== 'running') { text = S.engine === 'starting' ? 'Engine starting' : 'Engine not running'; kind = 'connecting'; }
    else if (!S.lastStatus) { text = S.connected ? 'Connected' : 'Connecting'; kind = 'connecting'; }
    else {
      const age = (Date.now() - S.lastStatus) / 1000;
      const link = S.status && S.status.link;
      if (age > STALE_MS / 1000) { text = 'Disconnected, last update ' + Math.round(age) + ' s ago'; kind = 'down'; }
      // the game runs but stopped answering the engine (rpclink.py): End game ends it at once
      else if (link && link.dead) { text = 'Game not answering for ' + Math.round(link.silent_s || 0) + ' s: press End game'; kind = 'down'; }
      else { text = 'Live'; kind = 'live'; }
    }
    if (el.link.textContent !== text) el.link.textContent = text;
    el.link.dataset.kind = kind;
  }

  function onStatus(st) {
    S.status = st;
    S.lastStatus = Date.now();
    if (host.onAgentUsage) host.onAgentUsage(st ? st.agent_usage : null);    // the agent pane's model and tokens
    const g = st && st.game ? st.game : null;
    const key = g ? (g.pid || '') + '/' + (g.run || '') : null;
    S.game = g;
    if (st && st.capture) setCaptureSize(st.capture.width, st.capture.height);
    if (g && g.input && isNum(g.input.x) && !S.pointer) placePointer(g.input.x, g.input.y);
    else if (g && g.input && isNum(g.input.x) && !g.input.busy &&
             (Math.abs(g.input.x - S.pointer.x) > 1 || Math.abs(g.input.y - S.pointer.y) > 1)) placePointer(g.input.x, g.input.y);
    // a game the person plays draws in its own window, with its own sound: no picture or sound stream here
    // (each would cost them frame rate for a picture nobody watches)
    const youPlay = !!g && st.player === 'you';
    if (!g || youPlay) {
      el.pointer.hidden = true; S.pointer = null;
      if (S.streamOn || S.hasFrame || S.retryTimer) stopStream();
      if (S.audioOn || S.audioRetry) stopAudioStream();
    } else if (key !== S.runKey) {
      if (!document.hidden) startStream();          // a new game: fresh stream, no stale picture
      syncAudioStream(true);
    } else if (!document.hidden) {
      if (!S.streamOn && !S.retryTimer) startStream();
      else if (S.streamOn && S.hasFrame && st.streams === 0 && Date.now() - S.streamSince > STALE_MS) startStream();
      if (!S.muted && !S.audioOn && !S.audioRetry) syncAudioStream();
    }
    S.runKey = key;
    afterOnStatus(g);
    renderYou();
    syncMarkKey();
    renderStatus();
    renderPicState();
    renderRoster(g && g.playing && Array.isArray(st.players) ? st.players : null, g);
    if (!B.cat && !B.loading) battleCatalog().catch(() => { /* the speed names stay English until it loads */ });
    gotFirstStatus();
  }

  // ---- the players under the picture: one column per seat, 8 in all -------------------------------------------
  const SLOTS = 8;
  const RES = [['food', 'Food'], ['timber', 'Timber'], ['wealth', 'Wealth'], ['knowledge', 'Knowledge'],
    ['metal', 'Metal'], ['oil', 'Oil']];
  const LINES = [['military', 'Military'], ['civic', 'Civic'], ['commerce', 'Commerce'], ['science', 'Science']];
  const MAX_TECH = 7;
  const tiles = [];
  function buildTile(n) {
    const li = h('li', 'tile');
    li.dataset.empty = '1';
    const head = h('div', 'tile-head');
    // the player's colour: a small pennant hanging from the seat's top edge (an SVG, so white and yellow keep an edge)
    const banner = document.createElementNS(SVGNS, 'svg');
    banner.setAttribute('class', 'tile-banner');
    banner.setAttribute('viewBox', '0 0 10 20');
    banner.setAttribute('aria-hidden', 'true');
    const cloth = document.createElementNS(SVGNS, 'path');
    cloth.setAttribute('d', 'M0.5 0 H9.5 V19.5 L5 15 L0.5 19.5 Z');
    banner.append(cloth);
    banner.style.display = 'none';
    const flag = h('img', 'tile-flag');
    flag.alt = '';
    flag.width = 22; flag.height = 22;
    flag.decoding = 'async';
    flag.hidden = true;
    const seat = h('span', 'tile-seat', String(n + 1));
    seat.title = 'Lobby slot ' + (n + 1);
    const name = h('span', 'tile-name', 'No player');
    const tag = h('span', 'tile-tag');
    tag.hidden = true;
    head.append(flag, seat, name, tag);
    li.append(banner);
    const whoRow = h('p', 'tile-whorow');
    const who = h('span', 'tile-who');
    const team = h('span', 'tile-team');
    whoRow.append(who, team);
    const line = h('p', 'tile-line');
    const age = h('span', 'tile-age');
    const score = h('span', 'tile-score');
    line.append(age, score);
    // multiplayer: the game shows the others' age and score, not their resources, army or research
    const priv = h('p', 'tile-private', 'Resources, army and research are private');
    priv.hidden = true;
    const res = h('dl', 'tile-res');
    const resCells = {};
    for (const [k, label] of RES) {
      // one cell per resource: its name over its stock and income, three cells to a row
      const v = h('dd', 'res-v'), r = h('dd', 'res-r');
      const cell = h('div', 'res-cell');
      cell.append(h('dt', null, label), v, r);
      res.append(cell);
      resCells[k] = [v, r];
    }
    const foot = h('div', 'tile-foot');
    const counts = h('p', 'tile-counts');
    const cities = h('span', 'cnt'), mil = h('span', 'cnt');
    counts.append(cities, mil);
    const techs = h('ul', 'tile-techs');
    techs.setAttribute('aria-label', 'Library');
    const techCells = {};
    for (const [k, label] of LINES) {
      const row = h('li', 'tech');
      row.dataset.line = k;
      const pips = h('span', 'pips');
      pips.setAttribute('aria-hidden', 'true');
      for (let i = 0; i < MAX_TECH; i++) pips.append(h('i'));
      const val = h('span', 'vh');
      row.append(pips, val);
      techs.append(row);
      techCells[k] = {row, pips, val, label};
    }
    foot.append(counts, techs);
    const body = h('div', 'tile-body');
    body.append(whoRow, line, priv, res, foot);
    li.append(head, body);
    li.setAttribute('aria-label', 'Seat ' + (n + 1) + ': no player');
    li.title = 'Seat ' + (n + 1) + ': no player';
    el.tiles.append(li);
    return {n, li, banner, flag, seat, name, tag, who, team, age, score, priv, resCells, cities, mil, techCells};
  }
  for (let i = 0; i < SLOTS; i++) tiles.push(buildTile(i));

  function setText(e, t) { if (e.textContent !== t) e.textContent = t; }
  function fillTile(t, p) {
    if (!p) {
      if (t.li.dataset.empty === '1') return;
      t.li.dataset.empty = '1';
      delete t.li.dataset.you; delete t.li.dataset.defeated; delete t.li.dataset.shared;
      setText(t.name, 'No player');
      t.name.title = '';
      t.tag.hidden = true;
      setBanner(t, null);
      setFlag(t, null, '');
      setText(t.team, '');
      setTitle(t.seat, 'Lobby slot ' + (t.n + 1));
      t.li.setAttribute('aria-label', 'Seat ' + (t.n + 1) + ': no player');
      t.li.title = 'Seat ' + (t.n + 1) + ': no player';
      return;
    }
    delete t.li.dataset.empty;
    t.li.removeAttribute('title');
    const name = p.name || 'Player ' + p.player;
    setText(t.name, name);
    t.name.title = name;
    if (p.you) t.li.dataset.you = '1'; else delete t.li.dataset.you;
    if (p.defeated) t.li.dataset.defeated = '1'; else delete t.li.dataset.defeated;
    t.tag.hidden = !p.defeated;
    setText(t.tag, p.defeated ? 'Defeated' : '');
    // the local player is the agent's seat, or the person's in a game they play themselves
    const mine = (S.status || {}).player === 'you' ? 'You' : 'Agent';
    setText(t.who, [p.nation, p.you ? mine : p.human ? 'human' : 'computer'].filter(Boolean).join(', ')
      .replace(/^./, (c) => c.toUpperCase()));
    const team = teamText(p.team);
    setText(t.team, team);
    setBanner(t, typeof p.colour === 'string' && /^#[0-9a-f]{6}$/i.test(p.colour) ? p.colour : null);
    setFlag(t, flagFor(p), p.nation ? p.nation + ' flag' : '');
    // the seat is the lobby slot; the game's own number (F1-F8, the scripts' player N) is the colour's
    setTitle(t.seat, 'Lobby slot ' + (t.n + 1) + (isNum(p.player) ? '; the game\'s player ' + p.player : ''));
    setText(t.age, (p.age || '–') + ' Age');
    t.age.title = isNum(p.age_index) ? 'Age ' + (p.age_index + 1) + ' of 8' : '';
    setText(t.score, isNum(p.score) ? 'Score ' + num(p.score) : '');
    if (p.shared) t.li.dataset.shared = '1'; else delete t.li.dataset.shared;
    t.priv.hidden = !p.shared;
    for (const [k] of RES) {
      const [v, r] = t.resCells[k];
      const amount = p.treasury ? p.treasury[k] : null, rate = p.rate ? p.rate[k] : null;
      setText(v, num(amount));
      setText(r, isNum(rate) && rate ? (rate > 0 ? '+' : '−') + num(Math.abs(rate)) : '');
      if (isNum(rate) && rate < 0) r.dataset.neg = '1'; else delete r.dataset.neg;
      r.title = isNum(rate) ? 'Income rate ' + num(rate) : '';
    }
    setText(t.cities, isNum(p.cities) ? num(p.cities) + (p.cities === 1 ? ' city' : ' cities') : '– cities');
    setText(t.mil, isNum(p.military) ? num(p.military) + ' military' : '– military');
    t.mil.title = 'Military units: everything but citizens and other civilians, counted as the game counts them';
    for (const [k] of LINES) {
      const c = t.techCells[k], n = p.techs && isNum(p.techs[k]) ? p.techs[k] : 0;
      const pips = c.pips.children;
      for (let i = 0; i < pips.length; i++) pips[i].className = i < n ? 'on' : '';
      const say = c.label + ': ' + n + ' of ' + MAX_TECH + ' technologies';
      setText(c.val, say);
      c.row.title = say;
    }
    t.li.setAttribute('aria-label', 'Seat ' + (t.n + 1) + ', ' + name + (team ? ', ' + team : '') + ', ' +
      (p.age || '') + ' Age' + (p.defeated ? ', defeated' : ''));
  }
  function teamText(team) {
    return !isNum(team) ? '' : team >= 1 ? 'Team ' + team : 'No team';
  }
  // the status comes every second: these write only what changed, as setText does, so a tick costs no layout work
  function setTitle(e, v) { if (e.title !== v) e.title = v; }
  function setBanner(t, colour) {
    if (t.colour === colour) return;
    t.colour = colour;
    if (colour) t.banner.style.color = colour;
    t.banner.style.display = colour ? '' : 'none';
  }
  function setFlag(t, url, label) {
    if (t.flagUrl !== url) {
      t.flagUrl = url;
      if (url) t.flag.src = url; else t.flag.removeAttribute('src');
      t.flag.hidden = !url;
    }
    setTitle(t.flag, url ? label : '');
  }

  // ---- nation flags: the art the game's mod declares (the engine's /api/flags), asked once per game ---------
  // A nation's flag is the cell for its index, else the one for its name, so a nation a mod adds brings its own.
  const FLAGS = {key: null, tribes: {}, names: {}, asking: false};
  function flagFor(p) {
    const byTribe = isNum(p.tribe) ? FLAGS.tribes[p.tribe] : null;
    if (byTribe) return byTribe;
    const name = String(p.nation || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    return (name && FLAGS.names[name]) || null;
  }
  function syncFlags(players) {
    const st = S.status || {};
    const mods = ((st.mods || {}).plugins || []).map((x) => x.file).join('|');
    const key = (S.runKey || '') + '#' + mods;
    if (!players || !players.length || FLAGS.asking || key === FLAGS.key) return;
    FLAGS.asking = true;
    request('GET', '/api/flags', undefined, 15000).then((r) => {
      const d = (r && r.ok && r.data) || {};
      FLAGS.tribes = d.tribes || {};
      FLAGS.names = d.names || {};
      FLAGS.key = key;
      for (let i = 0; i < SLOTS; i++) {
        const p = S.roster[i];
        if (p) setFlag(tiles[i], flagFor(p), p.nation ? p.nation + ' flag' : '');
      }
    }).catch(() => { /* no flags this time: the next status asks again */ }).finally(() => { FLAGS.asking = false; });
  }

  // Each player sits in their lobby slot (the setup row the engine reads), as in the game's own setup screen; a
  // player whose slot could not be read takes their player number's seat when it is free, else the first free one.
  function renderRoster(players, g) {
    const bySlot = new Array(SLOTS).fill(null);
    const rest = [];
    for (const p of players || []) {
      if (!p) continue;
      if (isNum(p.slot) && p.slot >= 1 && p.slot <= SLOTS && !bySlot[p.slot - 1]) bySlot[p.slot - 1] = p;
      else rest.push(p);
    }
    for (const p of rest) {
      const own = isNum(p.player) && p.player >= 1 && p.player <= SLOTS && !bySlot[p.player - 1] ? p.player - 1 : -1;
      const i = own >= 0 ? own : bySlot.indexOf(null);
      if (i >= 0) bySlot[i] = p;
    }
    S.roster = bySlot;
    syncFlags(players);
    for (let i = 0; i < SLOTS; i++) fillTile(tiles[i], bySlot[i]);
    const n = (players || []).length;
    const shared = (players || []).some((p) => p && p.shared);
    setText(el.rosterCount, !g ? 'no game' : !g.playing ? 'not in a match'
      : (n === 1 ? '1 player' : num(n) + ' players') + (shared ? ', what every player sees' : ''));
  }

  // ---- the after-battle report: an automation match's end screen ------------------------------------------------
  // With -automation the game quits the moment a match is won or lost, so the picture just stops. The engine's
  // Recorder writes aftermatch.json and aftermatch.txt in the session folder and sends the report as the 'aftermatch'
  // event (devtools/rondbg/aftermatch.py, docs/aftermatch.md; /api/aftermatch on a reconnect). This sheet over the
  // picture's place shows it: the result and why, every player's score over time, the players at the end, the
  // moments and our side's counts. It stays until Close (or Esc) or the next game; a report once closed (its
  // session and match) does not come back.
  const AF = {rep: null, drawn: '', ro: null, frame: 0};
  const AF_WORD = {victory: 'Victory', defeat: 'Defeat', ended: 'Ended', crash: 'The game crashed', over: 'Match over'};
  const AF_COUNTS = [['trained', 'Units trained'], ['built', 'Buildings finished'], ['researched', 'Research done'],
    ['killed', 'Enemy units killed'], ['destroyed', 'Enemy buildings destroyed'], ['cities_taken', 'Cities captured'],
    ['units_lost', 'Units lost'], ['buildings_lost', 'Buildings lost'], ['cities_lost', 'Cities lost'],
    ['attacks', 'Times under attack'], ['captured', 'Units captured or converted']];
  const AF_H = 232, AF_LABELS = 4;
  const afEl = {after: $('after'), sheet: $('afSheet'), word: $('afWord'), length: $('afLength'),
    reason: $('afReason'), setup: $('afSetup'), plot: $('afPlot'), note: $('afNote'), rows: $('afRows'),
    moments: $('afMoments'), sideH: $('afSideH'), counts: $('afCounts'), problems: $('afProblems'),
    rules: $('afRules'), open: $('afOpen'), close: $('afClose'), file: $('afFile')};
  const afBase = (p) => String(p || '').split(/[\\/]/).filter(Boolean).pop() || '';
  const afKey = (r) => afBase(r.run) + '#' + String(isNum(r.match) ? r.match : 1);
  const afColour = (c) => typeof c === 'string' && /^#[0-9a-f]{6}$/i.test(c) ? c : '#a39883';
  const afName = (p) => String(p && p.name || (p && isNum(p.player) ? 'Player ' + p.player : 'A player'));
  function afClosed(r) {
    try { return sessionStorage.getItem('rvdbg.afterClosed') === afKey(r); } catch (_) { return false; }
  }
  function onAfter(r) {
    if (!r || typeof r !== 'object' || !r.automation || !r.result || afClosed(r)) return;
    // a replayed or late report of an earlier game never covers the next one
    if (S.game && S.game.run && afBase(S.game.run) !== afBase(r.run)) return;
    if (S.game && S.game.playing && isNum(S.game.frame) && isNum(r.end) && S.game.frame + FPS < r.end) return;
    const fresh = !AF.rep || afKey(AF.rep) !== afKey(r);
    AF.rep = r;
    renderAfter(r, fresh);
    afEl.after.hidden = false;
    el.screen.dataset.after = '1';
    if (!AF.ro && 'ResizeObserver' in window) {
      AF.ro = new ResizeObserver(() => {
        cancelAnimationFrame(AF.frame);
        AF.frame = requestAnimationFrame(() => { if (AF.rep && !afEl.after.hidden) afChart(AF.rep, false); });
      });
      AF.ro.observe(afEl.plot);
    }
  }
  function hideAfter(closed) {
    if (closed && AF.rep) { try { sessionStorage.setItem('rvdbg.afterClosed', afKey(AF.rep)); } catch (_) { /* kept until the next game */ } }
    AF.rep = null;
    afEl.after.hidden = true;
    delete el.screen.dataset.after;
  }
  // the next game (another session, or a new match of this one) puts the sheet away
  function afterOnStatus(g) {
    if (!AF.rep || !g) return;
    if ((g.run && afBase(g.run) !== afBase(AF.rep.run)) ||
        (g.playing && isNum(g.frame) && isNum(AF.rep.end) && g.frame + FPS < AF.rep.end)) hideAfter(false);
  }
  async function afterFetch() {
    try {
      const r = await fetch(api('api/aftermatch'), {cache: 'no-store'});
      if (r.ok) onAfter(await r.json());
    } catch (_) { /* the event brings the next one */ }
  }
  afEl.close.addEventListener('click', () => hideAfter(true));
  afEl.open.addEventListener('click', () => { if (AF.rep) openIn('run', AF.rep.run, 'session folder'); });
  afEl.after.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); hideAfter(true); } });

  function renderAfter(r, fresh) {
    const result = AF_WORD[r.result] ? r.result : 'over';
    afEl.sheet.dataset.result = result;
    setText(afEl.word, AF_WORD[result]);
    setText(afEl.length, r.length ? r.length + ' played' : '');
    setText(afEl.reason, String(r.reason || ''));
    setText(afEl.setup, String(r.setup || ''));
    afEl.setup.hidden = !r.setup;
    const players = (Array.isArray(r.players) ? r.players : []).filter((p) => p && typeof p === 'object');
    afChart(r, fresh);
    const order = players.slice().sort((a, b) => (isNum(b.score) ? b.score : -1) - (isNum(a.score) ? a.score : -1));
    afEl.rows.replaceChildren(...order.map((p) => afRow(p, r.player)));
    const moments = (Array.isArray(r.moments) ? r.moments : []).filter((m) => m && m.text);
    afEl.moments.replaceChildren(...(moments.length ? moments.map((m) => {
      const li = h('li');
      li.dataset.kind = String(m.kind || '');
      li.append(h('span', 'af-at', gameTime(m.frame)), h('span', 'af-what', String(m.text)));
      return li;
    }) : [h('li', 'af-none', 'No moments were noted in this match.')]));
    setText(afEl.sideH, r.player === 'you' ? 'Your side' : 'The agent\u2019s side');
    const c = r.counts || {};
    afEl.counts.replaceChildren(...AF_COUNTS.map(([k, label]) => {
      const v = isNum(c[k]) ? c[k] : 0;
      const box = h('div', 'af-count');
      if (!v) box.dataset.zero = '1';
      box.append(h('dt', null, label), h('dd', null, num(v)));
      return box;
    }));
    const pr = r.problems || {};
    const total = isNum(pr.total) ? pr.total : 0, severe = isNum(pr.severe) ? pr.severe : 0;
    setText(afEl.problems, total
      ? (total === 1 ? '1 problem' : num(total) + ' problems') + ' recorded in this session' +
        (severe ? ', ' + num(severe) + ' severe' : '') + '. Each has its own folder in the session folder.'
      : 'No problems recorded in this session.');
    if (total) afEl.problems.dataset.some = severe ? 'severe' : '1'; else delete afEl.problems.dataset.some;
    const rules = (Array.isArray(r.rules) ? r.rules : []).filter((x) => x && x.label);
    afEl.rules.replaceChildren(...rules.map((x) => {
      const row = h('div');
      row.append(h('dt', null, String(x.label)), h('dd', null, String(x.value == null ? '' : x.value)));
      return row;
    }));
    setText(afEl.file, r.file ? r.file + ' in the session folder' : '');
    afEl.open.disabled = !r.run;
  }

  function afRow(p, who) {
    const tr = h('tr');
    if (p.you) tr.dataset.you = '1';
    if (isNum(p.out)) tr.dataset.out = '1';
    const cell = h('td', 'af-who');
    const sw = h('span', 'af-sw');
    sw.style.background = afColour(p.colour);
    sw.setAttribute('aria-hidden', 'true');
    const name = h('span', 'af-name', afName(p));
    cell.append(sw, name);
    if (p.you) cell.append(h('span', 'af-tag', who === 'you' ? 'you' : 'agent'));
    if (p.nation) cell.append(h('span', 'af-nation', String(p.nation)));
    tr.append(cell, h('td', null, isNum(p.team) && p.team > 0 ? String(p.team) : '\u2013'),
      h('td', 'n', num(p.score)), h('td', 'n', num(p.peak)), h('td', null, p.age ? String(p.age) : '\u2013'),
      h('td', 'n', num(p.cities)), h('td', 'n', num(p.military)), h('td', 'n', isNum(p.out) ? gameTime(p.out) : '\u2013'));
    return tr;
  }

  // a player's score at a frame: the last one read at or before it (null before the first)
  function afScoreAt(pts, f) {
    let v = null;
    for (const q of pts) { if (q[0] <= f) v = q[1]; else break; }
    return v;
  }
  function afNice(max) {
    const raw = Math.max(1, max) / 4, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) || 10 * mag;
    return {top: Math.max(step, Math.ceil(max / step) * step), step: Math.max(1, step)};
  }
  const sv = (tag, attrs) => {
    const e = document.createElementNS(SVGNS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  };
  // Score over time, one 2 px line per player in their colour (the Players strip's), a ring where a player went out,
  // dashed lines at the Musical Chairs checks; names at the line ends for up to four players, the table below is the
  // legend; a crosshair with every score at that moment under the pointer.
  function afChart(r, fresh) {
    const box = afEl.plot;
    const start = isNum(r.start) ? r.start : 0;
    const end = isNum(r.end) && r.end > start ? r.end : start + FPS;
    const series = (Array.isArray(r.players) ? r.players : []).filter((p) => p && typeof p === 'object').map((p) => ({
      p, colour: afColour(p.colour),
      pts: (Array.isArray(p.scores) ? p.scores : []).filter((q) => Array.isArray(q) && isNum(q[0]) && isNum(q[1]))
        .sort((a, b) => a[0] - b[0])})).filter((s) => s.pts.length);
    afEl.note.hidden = true;
    if (!series.length) {
      box.replaceChildren(h('p', 'af-empty', 'No scores were read in this match.'));
      return;
    }
    const W = Math.max(300, Math.round(box.clientWidth || 640)), H = AF_H;
    const named = series.length <= AF_LABELS;
    const pad = {l: 48, r: named ? 112 : 14, t: 12, b: 28};
    const top = Math.max(1, ...series.flatMap((s) => s.pts.map((q) => q[1])));
    const ny = afNice(top);
    const x = (f) => pad.l + (Math.min(Math.max(f, start), end) - start) / (end - start) * (W - pad.l - pad.r);
    const y = (v) => pad.t + (1 - Math.max(0, v) / ny.top) * (H - pad.t - pad.b);
    const svg = sv('svg', {viewBox: `0 0 ${W} ${H}`, class: 'af-svg' + (fresh ? ' af-drawn' : ''), role: 'img',
      'aria-label': 'Score over time for ' + series.length + ' players. The table below lists every final score.'});
    for (let v = 0; v <= ny.top + 1e-9; v += ny.step) {
      const yy = Math.round(y(v)) + 0.5;
      svg.append(sv('line', {x1: pad.l, x2: W - pad.r, y1: yy, y2: yy, class: v ? 'af-grid' : 'af-base'}));
      const t = sv('text', {x: pad.l - 8, y: yy + 4, class: 'af-tick', 'text-anchor': 'end'});
      t.textContent = num(v);
      svg.append(t);
    }
    const FPM = FPS * 60, span = end - start;
    const stepM = [0.5, 1, 2, 5, 10, 15, 20, 30, 60, 120].find((m) => span / (m * FPM) <= 6) || 240;
    for (let f = Math.ceil(start / (stepM * FPM)) * stepM * FPM; f <= end; f += stepM * FPM) {
      const t = sv('text', {x: x(f), y: H - 9, class: 'af-tick', 'text-anchor': 'middle'});
      t.textContent = gameTime(f);
      svg.append(t);
    }
    const chair = isNum(r.chairs) && r.chairs > 0 ? Math.round(r.chairs * FPM) : 0;
    if (chair) {
      let n = 0;
      for (let f = chair; f <= end && n < 60; f += chair, n++) {
        if (f <= start) continue;
        const xx = Math.round(x(f)) + 0.5;
        svg.append(sv('line', {x1: xx, x2: xx, y1: pad.t, y2: H - pad.b, class: 'af-chair'}));
      }
      afEl.note.hidden = false;
      setText(afEl.note, 'Dashed lines: the Musical Chairs checks, every ' +
        (r.chairs === 1 ? 'minute' : num(r.chairs) + ' minutes') + '. At each one the lowest score is out.');
    }
    const lines = sv('g', {class: 'af-lines'});
    for (const s of series) {
      if (s.pts.length === 1) {
        lines.append(sv('circle', {cx: x(s.pts[0][0]), cy: y(s.pts[0][1]), r: 3, fill: s.colour}));
      } else {
        const d = s.pts.map((q, i) => (i ? 'L' : 'M') + x(q[0]).toFixed(1) + ' ' + y(q[1]).toFixed(1)).join(' ');
        lines.append(sv('path', {d, class: 'af-halo'}), sv('path', {d, class: 'af-line', stroke: s.colour, pathLength: 1}));
      }
    }
    for (const s of series) {
      if (!isNum(s.p.out)) continue;
      const v = afScoreAt(s.pts, s.p.out);
      lines.append(sv('circle', {cx: x(s.p.out), cy: y(v == null ? 0 : v), r: 4.5, class: 'af-out', stroke: s.colour}));
    }
    svg.append(lines);
    if (named) {
      const ends = series.map((s) => ({s, yy: y(s.pts[s.pts.length - 1][1])})).sort((a, b) => a.yy - b.yy);
      for (let i = 1; i < ends.length; i++) ends[i].yy = Math.max(ends[i].yy, ends[i - 1].yy + 15);
      const over = ends[ends.length - 1].yy - (H - pad.b);
      if (over > 0) ends.forEach((e) => { e.yy -= over; });
      for (const e of ends) {
        svg.append(sv('line', {x1: W - pad.r + 6, x2: W - pad.r + 16, y1: e.yy, y2: e.yy, stroke: e.s.colour,
          class: 'af-key'}));
        const t = sv('text', {x: W - pad.r + 21, y: e.yy + 4, class: 'af-end'});
        const name = afName(e.s.p);
        t.textContent = name.length > 13 ? name.slice(0, 12) + '\u2026' : name;
        svg.append(t);
      }
    }
    const cross = sv('line', {x1: pad.l, x2: pad.l, y1: pad.t, y2: H - pad.b, class: 'af-cross', visibility: 'hidden'});
    const hit = sv('rect', {x: pad.l, y: 0, width: Math.max(1, W - pad.l - pad.r), height: H, class: 'af-hit'});
    svg.append(cross, hit);
    const tip = h('div', 'af-tip');
    tip.hidden = true;
    box.replaceChildren(svg, tip);
    hit.addEventListener('pointermove', (e) => {
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const px = (e.clientX - rect.left) * (W / rect.width);
      const at = Math.round(start + Math.min(Math.max((px - pad.l) / (W - pad.l - pad.r), 0), 1) * (end - start));
      cross.setAttribute('x1', x(at));
      cross.setAttribute('x2', x(at));
      cross.setAttribute('visibility', 'visible');
      const list = series.map((s) => ({s, v: afScoreAt(s.pts, at)})).filter((o) => o.v != null)
        .sort((a, b) => b.v - a.v);
      tip.replaceChildren(h('p', 'af-tip-t', gameTime(at)), ...list.map((o) => {
        const row = h('p', 'af-tip-r');
        const sw = h('span', 'af-sw');
        sw.style.background = o.s.colour;
        const out = isNum(o.s.p.out) && o.s.p.out <= at;
        row.append(sw, h('span', 'af-tip-n', afName(o.s.p)), h('span', 'af-tip-v', num(o.v) + (out ? ', out' : '')));
        return row;
      }));
      tip.hidden = false;
      const left = x(at) / W * rect.width, tw = tip.offsetWidth;
      tip.style.left = Math.round(left + 14 + tw > rect.width ? Math.max(0, left - 14 - tw) : left + 14) + 'px';
    });
    hit.addEventListener('pointerleave', () => {
      tip.hidden = true;
      cross.setAttribute('visibility', 'hidden');
    });
  }

  // ---- events ----------------------------------------------------------------------------------------------
  let es = null, esTimer = 0;
  function parse(e) { try { return JSON.parse(e.data); } catch (_) { return null; } }
  function fresh(type, ev) {
    // after a reconnect the engine replays its recent events: skip the ones already shown
    if (!ev || !isNum(ev.t)) return true;
    if (ev.t < S.lastSeen[type] || (S.reconnecting && ev.t === S.lastSeen[type])) return false;
    if (ev.t > S.lastSeen[type]) S.reconnecting = false;
    S.lastSeen[type] = ev.t;
    return true;
  }
  const onAgent = (d) => { if (d && fresh('agent', d) && host.onAgentEvent) host.onAgentEvent(d); };
  function connect() {
    clearTimeout(esTimer);
    if (S.engine !== 'running' || es) return;
    try { es = new EventSource(api('events')); } catch (_) { esTimer = setTimeout(connect, RETRY_MS); return; }
    const mine = es;
    es.onopen = () => { S.connected = true; renderLink(); afterFetch(); };
    es.addEventListener('status', (e) => { const d = parse(e); if (d) onStatus(d); });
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
    // an event without a name carries its type in the data (the C4 shapes)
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
  // the host's engine state (C7): running opens the stream; anything else closes it
  function setEngine(e) {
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

  // ---- the two switches: Play (Wire | Hybrid | LMH) and Matrix Vision (on | off) ------------------------
  // Play is how the agent acts: Play-by-Wire only through the engine (orders, button presses, the camera, pause;
  // in a match and on the Conquer the World map the mouse and keys are refused), Hybrid by orders first and the
  // mouse and keys only when no order can do it (each such step marked by hand), Play-by-LMH only by the mouse and
  // keys. Matrix Vision is what it may know: on, everything the engine knows; off, only what the player's
  // side could see. Only the person switches. Every start is on Hybrid; single player with Matrix Vision
  // on, online with it off. Online, turning Matrix Vision on takes a second click within ARM_MS after a
  // warning, and the switch shows honey while it stays on; a game that stops being online disarms it. Play has no
  // such guard: no position gives the agent more online than Hybrid, where online games start. What the two make
  // together (CAPTIONS, the engine's rules.CAPTIONS word for word: tests/test_ui_captions.py) is in the tooltip of
  // every part of both, in the message after a change, and in the New battle window (a line in the toolbar would
  // cost the status line a row once a game's facts show).
  const CAPTIONS = {
    'wire-insight': 'Gives orders only; knows only what you can see',
    'wire-engine': 'Gives orders only; sees everything',
    'hybrid-insight': 'Gives orders, uses the mouse when it must; knows only what you can see',
    'hybrid-engine': 'Gives orders, uses the mouse when it must; sees everything',
    'lmh-insight': 'Plays by mouse and keys; knows only the screen',
    'lmh-engine': 'Plays by mouse and keys; may read the whole engine',
  };
  const PLAY_DONE = {
    wire: 'Switched to Play-by-Wire: in a match the agent acts only through the engine; the mouse and keys are refused.',
    hybrid: 'Switched to Hybrid: the agent gives orders first and uses the mouse and keys only when no order can do it.',
    lmh: 'Switched to Play-by-LMH: in a match the agent acts by mouse and hotkeys only.',
  };
  const SIGHT_DONE = {
    engine: 'Turned Matrix Vision on: the agent may know everything the engine knows.',
    insight: 'Turned Matrix Vision off: in a match the agent knows only what the player could see.',
  };
  const SIGHT_WARN = 'This is an online game: Matrix Vision lets the agent know what the other players ' +
    'cannot see. Keep it off. Click again within 4 s to turn it on anyway.';
  const playNow = () => { const m = (S.status || {}).play_mode; return CAPTIONS[m + '-engine'] ? m : 'hybrid'; };
  const sightNow = () => ((S.status || {}).sight === 'insight' ? 'insight' : 'engine');
  const caption = (play, sight) => CAPTIONS[(play || playNow()) + '-' + (sight || sightNow())];
  const lower = (t) => t.charAt(0).toLowerCase() + t.slice(1);
  let playBusy = false, sightBusy = false, sightArmed = 0;
  function sightDisarm() {
    clearTimeout(sightArmed); sightArmed = 0;
    if (el.shotmsg.textContent === SIGHT_WARN) say('', '');
  }
  // one switch's request: the engine answers with the field's new value, or an error that says why not
  async function sendSwitch(path, body, field, what, done) {
    try {
      const r = await post(path, {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}, 10000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
      if (d.error) { say(what + ' not changed: ' + d.error, 'err'); return; }
      S.status = Object.assign({}, S.status, {[field]: d[field]});
      say((done[d[field]] || '') + ' The agent now ' + lower(caption()) + '.', 'ok');
    } catch (e) {
      say(what + ' not changed: the engine did not answer (' + (e && e.message || e) + ')', 'err');
    }
  }
  async function setPlay(want) {
    if (want === playNow() || playBusy || !PLAY_DONE[want]) return;
    playBusy = true; renderPlayMode();
    try { await sendSwitch('api/playmode', {mode: want}, 'play_mode', 'Play', PLAY_DONE); }
    finally { playBusy = false; renderPlayMode(); }
  }
  async function setSight(want) {
    if (want === sightNow() || sightBusy) return;
    if (want === 'engine' && (S.status || {}).online && !sightArmed) {
      sightArmed = setTimeout(() => { sightDisarm(); renderPlayMode(); }, ARM_MS);
      say(SIGHT_WARN, 'err');
      renderPlayMode();
      return;
    }
    clearTimeout(sightArmed); sightArmed = 0;      // the second click: the warning has done its work
    sightBusy = true; renderPlayMode();
    try { await sendSwitch('api/knowledge', {sight: want}, 'sight', 'Matrix Vision', SIGHT_DONE); }
    finally { sightBusy = false; renderPlayMode(); }
  }
  for (const b of el.playmode.querySelectorAll('.seg-btn')) b.addEventListener('click', () => setPlay(b.dataset.mode));
  for (const b of el.sightmode.querySelectorAll('button')) {
    b.addEventListener('click', () => setSight(sightNow() === 'engine' ? 'insight' : 'engine'));
  }
  // every part of both switches says what the two make together: its own text first, then the combination
  const switchParts = [el.playmode, el.sightmode].flatMap((g) => [g, ...g.querySelectorAll('button')]);
  for (const b of switchParts) b.dataset.tip = b.title || b.getAttribute('aria-label') || '';
  // A Main Menu start for the agent locks Play on LMH while no battle runs (the engine's play_locked); while the
  // person plays (You), neither switch applies: both rest, disabled, and say why
  const PLAY_LOCK_REASON = 'Play-by-LMH until a battle starts (a Main Menu start)';
  const YOU_SWITCH_REASON = 'You are playing this game yourself: the agent’s switches do not apply';
  function renderPlayMode() {
    const st = S.status || {}, online = !!st.online, play = playNow(), sight = sightNow();
    if (sightArmed && !online) sightDisarm();
    el.playmode.dataset.mode = play;
    for (const b of el.playmode.querySelectorAll('.seg-btn')) {
      b.setAttribute('aria-pressed', b.dataset.mode === play ? 'true' : 'false');
      b.disabled = playBusy || !S.connected;
    }
    el.sightmode.dataset.sight = sight;
    if (online && sight === 'engine') el.sightmode.dataset.warn = '1'; else delete el.sightmode.dataset.warn;
    if (sightArmed) el.sightmode.dataset.armed = '1'; else delete el.sightmode.dataset.armed;
    el.smSwitch.setAttribute('aria-checked', sight === 'engine' ? 'true' : 'false');
    for (const b of el.sightmode.querySelectorAll('button')) b.disabled = sightBusy || !S.connected;
    const now = 'The agent now ' + lower(caption()) + '.';
    for (const b of switchParts) b.title = b.dataset.tip ? b.dataset.tip + '. ' + now : now;
    const you = youPlays();
    const locked = !you && !!st.play_locked;
    if (locked) el.playmode.dataset.locked = '1'; else delete el.playmode.dataset.locked;
    for (const g of [el.playmode, el.sightmode]) {
      if (you) g.dataset.you = '1'; else delete g.dataset.you;
    }
    if (locked || you) {
      for (const b of [el.playmode, ...el.playmode.querySelectorAll('button')]) {
        if (b.tagName === 'BUTTON') b.disabled = true;
        b.title = locked ? PLAY_LOCK_REASON : YOU_SWITCH_REASON;
      }
    }
    if (you) {
      for (const b of [el.sightmode, ...el.sightmode.querySelectorAll('button')]) {
        if (b.tagName === 'BUTTON') b.disabled = true;
        b.title = YOU_SWITCH_REASON;
      }
    }
  }

  // ---- screenshot ------------------------------------------------------------------------------------------
  let shotBusy = false;
  el.shot.addEventListener('click', async () => {
    if (shotBusy) return;
    shotBusy = true; el.shot.disabled = true;
    say('Saving a screenshot…', 'busy');
    try {
      const r = await post('api/screenshot', null, 30000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status + ' without JSON'}; }
      if (!r.ok && !d.error) d.error = 'the engine answered ' + r.status;
      if (d.error) {
        say('Screenshot not saved: ' + d.error, 'err');
      } else {
        el.shotmsg.dataset.kind = 'ok';
        el.shotmsg.replaceChildren('Saved ', h('code', null, d.path || '(no path given)'),
          isNum(d.width) ? ` (${d.width} × ${d.height}${isNum(d.game_frame) ? ', frame ' + num(d.game_frame) : ''})` : '');
      }
    } catch (e) {
      say('Screenshot not saved: the engine did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      shotBusy = false;
      el.shot.disabled = !S.game;
    }
  });

  // ---- You play: the card in the picture's place, and the mark key --------------------------------------------
  // While the person plays a game themselves (status.player 'you'), the engine's Recorder card (status.you) shows
  // what is being kept. After the end the card stays with where it all went, until the next game or Back to the
  // viewer; an engine that drops the card at the end leaves the last one we saw, marked as ended.
  const MARK_DEFAULT = 'Ctrl+Shift+F9', SEVERE_DEFAULT = 'Ctrl+Shift+F10';
  const markKey = () => String(prefs.get('markKey', host.markKeyDefault || MARK_DEFAULT) || MARK_DEFAULT);
  const severeKey = () => severeKeyFor(markKey(), prefs.get('severeKey', ''), host.severeKeyDefault || SEVERE_DEFAULT);
  const markSound = () => prefs.get('markSound', true) !== false;
  function lastText(last) {
    if (!last) return 'None yet';
    if (typeof last === 'string') return last;
    const at = isNum(last.frame) ? gameTime(last.frame) + ' ' : '';
    return at + [last.kind, last.text].filter(Boolean).join(': ');
  }
  function renderYou() {
    const st = S.status || {};
    let c = st.you || null;
    if (c) S.youLast = c;
    else if (S.youLast && !S.game) {
      // the engine dropped the card: keep the last one, ended
      if (!S.youLast.ended) S.youLast = Object.assign({}, S.youLast, {ended: 'the game closed'});
      c = S.youLast;
    } else if (S.game) S.youLast = null;
    const runKey = c ? String(c.run || '') : null;
    const show = !!c && runKey !== S.youDismissed && (st.player === 'you' ? !!S.game || !!c.ended : !!c.ended && !S.game);
    const was = S.youShown;
    S.youShown = show;
    el.youCard.hidden = !show;
    if (show) el.screen.dataset.you = '1'; else delete el.screen.dataset.you;
    if (!show) { if (was) renderPicState(); return; }
    const ended = !!c.ended;
    el.youCard.dataset.state = ended ? 'ended' : 'playing';
    el.youRec.dataset.on = c.recording ? '1' : '0';
    setText(el.youRecText, ended ? (c.recording ? 'Recorded' : 'Not recorded') : (c.recording ? 'Recording' : 'Not recording'));
    el.youRec.title = c.recording ? 'The game’s own recording of each match goes into the run folder'
      : 'Recording is off: no replay; the timeline, the logs and the screenshots are kept all the same';
    const atMenu = S.game && !S.game.playing;
    setText(el.youTitle, ended ? 'Your game ended' : atMenu ? 'The game is yours, at its menus'
      : 'You are playing in the game window');
    setText(el.youSub, ended
      ? 'It ended: ' + c.ended + '. The agent has been told where the logs are; it reviews them when you ask.'
      : atMenu ? 'It runs in its own window. Start a match there; the debugger records each one, and the agent keeps ' +
        'its hands off.'
        : 'The agent keeps its hands off. Everything about the match goes into its run folder, for the agent to ' +
          'review when you ask.');
    setText(el.youLines, num(c.lines));
    setText(el.youWarnings, num(c.warnings));
    if (isNum(c.warnings) && c.warnings > 0) el.youWarnBox.dataset.some = '1'; else delete el.youWarnBox.dataset.some;
    setText(el.youShots, num(c.shots));
    const lt = lastText(c.last);
    setText(el.youLastText, lt);
    el.youLast.title = c.last ? lt : '';
    setText(el.youKeyName, markKey());
    setText(el.youSevereKeyName, severeKey());
    el.youKey.hidden = ended;
    el.youPlayActs.hidden = ended;
    el.youEndActs.hidden = !ended;
    el.youRunLine.hidden = !c.run;
    setText(el.youRun, c.run || '');
    if (!was) renderPicState();
  }
  // the mark keys (the mark key and the severe mark key): registered by the host while a game the person plays
  // runs, and given back once it ends. markOn: 'mark|severe' as registered, or null.
  let markOn = null, markBusy = false, markFailed = null;
  const markWant = () => (youPlays() ? markKey() + '|' + severeKey() : null);
  async function syncMarkKey(force) {
    const want = markWant();
    if (markBusy || (want === markOn && !force)) return;
    markBusy = true;
    try {
      if (markOn && (force || want !== markOn)) {
        const [k, sk] = markOn.split('|');
        await request('POST', '/host/markkey', {on: false, key: k, severeKey: sk, sound: markSound()}, 8000).catch(() => null);
        markOn = null;
      }
      if (want) {
        const [k, sk] = want.split('|');
        const r = await request('POST', '/host/markkey', {on: true, key: k, severeKey: sk, sound: markSound()}, 8000);
        markOn = want;          // a refused key is not tried again until it changes: the card's buttons still work
        const d = r.data || {};
        if (!r.ok || !r.data || d.ok === false || d.error) {
          markFailed = want;
          say('The mark key ' + k + ' did not register: ' + (d.error || why(r)) +
            '. Choose another in Settings; Mark now on the card still works.', 'err');
        } else if (d.severeError) {
          markFailed = want;
          say('The severe mark key ' + sk + ' did not register: ' + d.severeError +
            ' Choose another in Settings; Severe mark on the card still works.', 'err');
        } else markFailed = null;
      }
    } catch (e) {
      markOn = want;
      say('The mark keys did not register: ' + (e && e.message || e) + '. The card\'s Mark now and Severe mark still work.', 'err');
    } finally {
      markBusy = false;
      if (markWant() !== markOn) setTimeout(syncMarkKey, 0);
    }
  }
  async function hostPost(path, body) {
    const r = await request('POST', path, body || {}, 8000);
    if (!r.ok || (r.data && r.data.error)) throw new Error(why(r));
    return r.data;
  }
  async function engineJson(path, body, ms) {
    const r = await post(path, {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})}, ms || 10000);
    let d = null;
    try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
    if (!r.ok && !d.error) d.error = 'the engine answered ' + r.status;
    return d;
  }
  // foreground rights for the game before a You start or Bring game to front (Windows refuses a window that
  // takes the front unasked); a refusal here only means the game may open behind this window
  async function grantFront() {
    try { await hostPost('/host/foreground'); return true; } catch (_) { return false; }
  }
  el.youFront.addEventListener('click', async () => {
    el.youFront.disabled = true;
    try {
      await grantFront();
      const d = await engineJson('api/front');
      if (d.error) say('The game window did not come to the front: ' + d.error, 'err');
      else say('', '');
    } catch (e) {
      say('The game window did not come to the front: ' + (e && e.message || e), 'err');
    } finally {
      el.youFront.disabled = false;
    }
  });
  el.youMark.addEventListener('click', async () => {
    el.youMark.disabled = true;
    try {
      const d = await engineJson('api/mark', {}, 15000);
      if (d.error) say('Not marked: ' + d.error, 'err');
      else say('Marked: a screenshot of this moment, with the seconds before it, and a line in the timeline.', 'ok');
    } catch (e) {
      say('Not marked: the engine did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      el.youMark.disabled = false;
    }
  });
  // Severe mark (the You card; the debug status in the agent's games): an incident folder with a dump, and the
  // agent's guess. The answer shows in the status line and the debug status, never as a toast.
  async function severeMark(btn) {
    btn.disabled = true;
    try {
      const d = await engineJson('api/mark', {severe: true}, 20000);
      if (d.error) say('Not saved: ' + d.error, 'err');
      else {
        const where = (d.lines || []).find((l) => /^saved in /.test(l));
        say('Severe mark ' + (where || 'saved') + ': a folder with a dump; the agent writes its guess there.', 'ok');
      }
    } catch (e) {
      say('Not saved: the engine did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      btn.disabled = false;
    }
  }
  el.youSevere.addEventListener('click', () => severeMark(el.youSevere));
  el.dbgMark.addEventListener('click', () => severeMark(el.dbgMark));
  async function openIn(what, path, label) {
    if (!path) return;
    try {
      await hostPost('/host/open', {what, path});
      say('Opened the ' + label + ' in Explorer.', 'ok');
    } catch (e) {
      el.shotmsg.dataset.kind = 'err';
      el.shotmsg.replaceChildren('The ' + label + ' did not open (' + (e && e.message || e) + '). It is ', h('code', null, path));
    }
  }
  el.dbgOpen.addEventListener('click', () => openIn('run', el.dbgOpen.dataset.path, 'session folder'));
  el.dbgLastOpen.addEventListener('click', () => openIn('incident', el.dbgLastOpen.dataset.path, 'problem\'s folder'));
  el.youEnd.addEventListener('click', () => press('end'));
  el.youReview.addEventListener('click', async () => {
    if (isFullscreen()) await toggleFullscreen();       // full screen has no Talk box
    el.talkText.value = 'Review my last match';
    el.talkText.dispatchEvent(new Event('input'));
    el.talkText.focus();
    el.talkText.setSelectionRange(el.talkText.value.length, el.talkText.value.length);
    talkHint('Press Enter to send it. The agent reads summary.txt in the run folder first.');
  });
  el.youOpen.addEventListener('click', async () => {
    const run = S.youLast && S.youLast.run;
    if (!run) return;
    try {
      await hostPost('/host/open', {what: 'run', path: run});
      say('Opened the run folder in Explorer.', 'ok');
    } catch (e) {
      el.shotmsg.dataset.kind = 'err';
      el.shotmsg.replaceChildren('The run folder did not open (' + (e && e.message || e) + '). It is ',
        h('code', null, run));
    }
  });
  el.youClose.addEventListener('click', () => {
    S.youDismissed = S.youLast ? String(S.youLast.run || '') : null;
    renderYou();
    el.newBtn.focus();
  });

  // ---- End game / Restart game: the second click within 4 s does it --------------------------------------------
  // (Start new game opens a setup window instead: the window is the confirmation)
  const BUTTONS = {
    end: {label: 'End game', armed: 'Click again to end', busy: 'Ending…', path: 'api/end',
      going: 'Ending the game…', done: 'The game is ending. The agent has been told.', failed: 'Game not ended: '},
    restart: {label: 'Restart game', armed: 'Click again to restart', busy: 'Restarting…', path: 'api/restart',
      going: 'Restarting the match. It takes about 20 s.',
      done: 'Restarting the same match. The agent has been told.', failed: 'Match not restarted: '},
  };
  const armed = {end: 0, restart: 0};
  let posting = null;
  function renderButtons() {
    const st = S.status || {};
    const busy = st.busy || posting;
    // online mode: no restart, no new game; End game stays as the person's stop button
    el.newGame.hidden = el.restart.hidden = !!st.online;
    for (const k of Object.keys(BUTTONS)) {
      const b = el[k], spec = BUTTONS[k];
      const can = k === 'end' ? !!S.game : !!(st.can_restart || S.game);
      b.disabled = !!busy || !can || !S.connected;
      const isArmed = armed[k] && !busy;
      b.textContent = busy === k ? spec.busy : isArmed ? spec.armed : spec.label;
      if (isArmed) b.dataset.armed = '1'; else delete b.dataset.armed;
      b.setAttribute('aria-busy', busy === k ? 'true' : 'false');
    }
    // the You card's End game is the toolbar's, in the same state
    el.youEnd.disabled = el.end.disabled;
    el.youEnd.textContent = el.end.textContent;
    if (el.end.dataset.armed) el.youEnd.dataset.armed = '1'; else delete el.youEnd.dataset.armed;
    const starting = busy === 'battle' || busy === 'ctw' || busy === 'quick' || busy === 'menu';
    el.newBtn.disabled = !!busy || !S.connected;
    el.newBtn.setAttribute('aria-busy', starting ? 'true' : 'false');
    setText(el.newLabel, starting ? WAIT_WHAT[busy] : 'Start new game');
    if (el.newBtn.disabled) setNewMenu(false);
    renderWait();
  }
  // ---- Please wait over the picture: while End, Restart, a new battle or a new campaign is under way ----------
  // The engine's busy flag decides; a click's own request (and the moment before the next status names the
  // engine's work) holds it up too, so the overlay never blinks off in between.
  const WAIT_WHAT = {end: 'Ending the game…', restart: 'Restarting the game…', battle: 'Starting the battle…',
    ctw: 'Starting the campaign…', quick: 'Starting the match…', menu: 'Starting the game…',
    revived: 'Restarting the game…'};
  const WAIT_HOLD_MS = 4000;
  let waitHold = null, waitTimer = 0;
  function holdWait(kind) {
    if (!WAIT_WHAT[kind]) return;
    waitHold = {kind, until: Date.now() + WAIT_HOLD_MS};
    clearTimeout(waitTimer);
    waitTimer = setTimeout(renderWait, WAIT_HOLD_MS + 50);
    renderWait();
  }
  function renderWait() {
    const st = S.status || {};
    if (st.busy && waitHold && st.busy === waitHold.kind) waitHold = null;   // the engine has taken over
    let kind = st.busy || posting;
    if (!kind && waitHold && Date.now() < waitHold.until) kind = waitHold.kind;
    const on = !!WAIT_WHAT[kind] && S.connected;
    if (el.waitover.hidden === on) el.waitover.hidden = !on;
    if (on) setText(el.waitWhat, WAIT_WHAT[kind]);
  }
  function disarm(k) { clearTimeout(armed[k]); armed[k] = 0; renderButtons(); }
  function say(text, kind) {
    el.shotmsg.textContent = text || '';
    if (kind) el.shotmsg.dataset.kind = kind; else delete el.shotmsg.dataset.kind;
  }
  async function press(k) {
    if (!armed[k]) {
      for (const o of Object.keys(armed)) if (o !== k) disarm(o);
      armed[k] = setTimeout(() => disarm(k), ARM_MS);
      renderButtons();
      return;
    }
    disarm(k);
    posting = k;
    holdWait(k);
    renderButtons();
    say(BUTTONS[k].going, 'busy');
    try {
      const r = await post(BUTTONS[k].path, null, 90000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
      if (d.error) say(BUTTONS[k].failed + d.error, 'err');
      else say(BUTTONS[k].done, 'ok');
    } catch (e) {
      say('The engine did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      posting = null;
      renderButtons();
    }
  }
  el.end.addEventListener('click', () => press('end'));
  el.restart.addEventListener('click', () => press('restart'));

  // ---- Start new game: Who plays (Agent | You) heads a menu of four: two open a setup window, Random Quick Match
  // and Start the Game (Main Menu) start at once. Who plays is one choice, remembered (prefs whoPlays), shown
  // in the menu, in both setup windows and in Settings, and every start sends it.
  const startItems = () => [...el.newMenu.querySelectorAll('[role=menuitem]')];
  const whoItems = () => [...el.newMenu.querySelectorAll('[role=menuitemradio]')];
  // the arrows walk the checked Who plays choice, then the starts; Left and Right switch Who plays
  const menuItems = () => [whoItems().find((b) => b.dataset.who === S.who), ...startItems()];
  function setWho(v, save = true) {
    S.who = v === 'you' ? 'you' : 'agent';
    if (save) prefs.set('whoPlays', S.who);
    el.newMenu.dataset.who = S.who;
    for (const b of whoItems()) b.setAttribute('aria-checked', b.dataset.who === S.who ? 'true' : 'false');
    for (const i of document.querySelectorAll('input[name="battleWho"], input[name="ctwWho"]')) i.checked = i.value === S.who;
    if (el.battleDlg.open && B.cat && B.setup) renderBattle();
    if (el.ctwDlg.open) renderCtw();
  }
  const recordingDefault = () => prefs.get('recordingDefault', true) !== false;
  // Settings' Start with Steam, sent by every start (Restart keeps the start's); the online start always has Steam
  const steamOn = () => prefs.get('startWithSteam', true) !== false;
  // Settings' Show errors in the game: the problems' lines in the game's message log (every start sends it)
  const gameLinesOn = () => prefs.get('gameLines', true) !== false;
  function setNewMenu(open) {
    if (!open) {
      if (el.newMenu.hidden) return;
      el.newMenu.hidden = true;
      el.newBtn.setAttribute('aria-expanded', 'false');
      return;
    }
    for (const o of Object.keys(armed)) disarm(o);
    setWho(S.who, false);
    el.newMenu.hidden = false;
    el.newBtn.setAttribute('aria-expanded', 'true');
    for (const b of [...whoItems(), ...startItems()]) b.tabIndex = -1;
    const first = startItems()[0];
    first.tabIndex = 0;
    first.focus();
  }
  el.newBtn.addEventListener('click', () => setNewMenu(el.newMenu.hidden));
  el.newBtn.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' && el.newMenu.hidden) { e.preventDefault(); setNewMenu(true); }
  });
  el.newMenu.addEventListener('keydown', (e) => {
    const items = menuItems();
    const i = items.indexOf(document.activeElement);
    let j = null;
    if (e.key === 'ArrowDown') j = (i + 1) % items.length;
    else if (e.key === 'ArrowUp') j = (i - 1 + items.length) % items.length;
    else if (e.key === 'Home') j = 0;
    else if (e.key === 'End') j = items.length - 1;
    else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && i === 0) {
      setWho(e.key === 'ArrowLeft' ? 'agent' : 'you');
      j = 0;
    }
    else if (e.key === 'Escape') { e.preventDefault(); setNewMenu(false); el.newBtn.focus(); return; }
    else if (e.key === 'Tab') { setNewMenu(false); return; }
    e.stopPropagation();          // M, F, T and Space inside the menu are not the page's shortcuts
    if (j === null) return;
    e.preventDefault();
    const now = menuItems();
    for (const b of [...whoItems(), ...startItems()]) b.tabIndex = -1;
    now[j].tabIndex = 0;
    now[j].focus();
  });
  for (const b of whoItems()) {
    b.addEventListener('click', (e) => {
      e.stopPropagation();        // the menu stays open: Who plays is chosen before a start
      setWho(b.dataset.who);
      for (const x of [...whoItems(), ...startItems()]) x.tabIndex = -1;
      b.tabIndex = 0;
      b.focus();
    });
  }
  for (const b of startItems()) {
    b.addEventListener('click', () => {
      setNewMenu(false);
      if (b.dataset.new === 'battle') openBattle();
      else if (b.dataset.new === 'quick') startNow('quick');
      else if (b.dataset.new === 'menu') startNow('menu');
      else openCtw();
    });
  }
  document.addEventListener('click', (e) => { if (!el.newGame.contains(e.target)) setNewMenu(false); });

  // ---- Random Quick Match and Start the Game (Main Menu): no window, the engine starts at once ------------------
  // Quick: the engine rolls the match (Hybrid, Matrix Vision on, for the agent). Main Menu: the game opens at its main menu;
  // for the agent, Play stays on LMH until a battle starts. With You either opens in the game's own window,
  // Recording as Settings has it.
  const NOW = {
    quick: {path: 'api/quick', name: 'Random Quick Match', going: 'Starting a Random Quick Match…',
      agent: 'Starting a Random Quick Match; the agent has been told.',
      you: 'Starting a Random Quick Match in the game’s own window; the debugger records it.'},
    menu: {path: 'api/menu', name: 'The game', going: 'Starting the game at its main menu…',
      agent: 'Starting the game at its main menu; the agent has been told. Play-by-LMH until a battle starts.',
      you: 'Starting the game at its main menu, in its own window. It is yours from there.'},
  };
  async function startNow(kind) {
    if (posting) return;
    const spec = NOW[kind], player = S.who;
    posting = kind;
    holdWait(kind);
    renderButtons();
    say(spec.going, 'busy');
    let ok = false;
    try {
      // every start is recorded as Settings has it, whoever plays (the agent's games too)
      const body = {player, steam: steamOn(), recording: recordingDefault(), game_lines: gameLinesOn()};
      if (player === 'you') await grantFront();
      const d = await engineJson(spec.path, body, 15000);
      if (d.error) say(spec.name + ' not started: ' + d.error, 'err');
      else {
        ok = true;
        say(spec[player], 'busy');
        if (host.onGameStarting) host.onGameStarting(kind, player);
      }
    } catch (e) {
      say(spec.name + ' not started: the engine did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      posting = null;
      if (!ok) waitHold = null;
      renderButtons();
    }
  }

  // ---- the setup windows (shared) -----------------------------------------------------------------------------
  function openDialog(dlg) {
    if (dlg.open) return;
    if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', '');
  }
  function closeDialog(dlg) {
    if (typeof dlg.close === 'function') dlg.close(); else dlg.removeAttribute('open');
    el.newBtn.focus();
  }
  function dlgMsg(node, text, kind) {
    node.textContent = text || '';
    if (kind) node.dataset.kind = kind; else delete node.dataset.kind;
  }
  function runningNote() {
    return S.game ? 'The running game closes when the new one starts.' : '';
  }
  async function getJson(path) {
    const r = await fetch(api(path), {cache: 'no-store'});
    return r.json();
  }
  const option = (value, text, selected) => {
    const o = h('option', null, text);
    o.value = value;
    if (selected) o.selected = true;
    return o;
  };

  // ---- New battle: the game's setup screen, as autostart keys ----------------------------------------------------
  const showName = (v) => String(v).replace(/^#ICON\d+/, '');          // map names carry their icon code
  const B = {cat: null, setup: null, busy: false, loading: false, agent: null};
  async function battleCatalog(force) {
    if (B.cat && !force) return B.cat;
    B.loading = true;
    try {
      const d = await getJson('api/battle-options');
      if (!d || d.error || !d.lists) throw new Error(d && d.error || 'no setup lists');
      B.cat = d;
      speedNames = (d.lists.gamespeeds || speedNames).slice(0, 4);
      renderTransport();
      return d;
    } finally {
      B.loading = false;
    }
  }
  function freshSetup(cat) {
    return {options: Object.assign({}, cat.defaults), players: cat.players.map((p) => Object.assign({}, p)),
      seed: ''};
  }
  function savedSetup(cat) {
    // the last setup the person started, with any value the game no longer offers put back to its default
    const s = prefs.get('battle', null);
    if (!s || typeof s !== 'object' || !Array.isArray(s.players) || !s.players.length) return freshSetup(cat);
    const out = freshSetup(cat);
    for (const [k, v] of Object.entries(s.options || {})) if ((cat.lists[k] || []).includes(v)) out.options[k] = v;
    const hcs = cat.lists['PLAYER#_HANDICAP'] || ['Standard'];
    out.players = s.players.slice(0, cat.max_players).map((p, i) => ({
      tribe: cat.nations.includes(p.tribe) ? p.tribe : 'Random',
      who: isNum(p.who) && p.who >= 0 && p.who < cat.colours ? p.who : i,
      handicap: hcs.includes(p.handicap) ? p.handicap : hcs[0],
      team: TEAM_ALL.includes(String(p.team)) ? String(p.team) : 'Random',
      name: i === 0 ? (p.name || cat.agent_name) : null}));
    const used = new Set();
    for (const p of out.players) {               // one colour each
      if (used.has(p.who)) p.who = [...Array(cat.colours).keys()].find((c) => !used.has(c));
      used.add(p.who);
    }
    out.seed = /^\d+$/.test(String(s.seed || '')) ? String(s.seed) : '';
    return out;
  }
  function isStandard() {
    const rules = (B.cat.lists.gamerules || [])[0];
    return B.setup.options.gamerules === rules;
  }
  // Teams & allies decides the Team column (battle.team_style): 'pick' = a team per player (Random deals them as
  // the game's setup screen does), 'fixed' = the game deals them (Barbarians), 'none' = everyone alone: no column
  const TEAM_ALL = ['Random', '1', '2', '3', '4', 'None'];
  function teamStyle() {
    const ts = (B.cat.team_styles || {})[B.setup.options.gamestyles];
    return B.setup.players.length < 2 || !ts ? {kind: 'none'} : ts;
  }
  function teamNote(ts) {
    const names = 'Computer players take a leader’s name in the game.';
    if (ts.kind === 'pick') {
      return 'Pick a team for each player. Random lets the game deal teams out, as its own setup screen does' +
        (ts.choices.includes('None') ? '; None leaves a player on no team. ' : '. ') + names;
    }
    if (ts.kind === 'fixed') return B.setup.options.gamestyles + ' sets the teams: ' +
      (S.who === 'you' ? 'you' : 'the agent') + ' on team ' + ts.fixed.agent + ', the computers on team ' +
      ts.fixed.computers + '. ' + names;
    return (B.setup.players.length < 2 ? '' : 'Every player plays alone in this style. ') + names;
  }
  function teamCell(p, i, ts) {
    const td = h('td', 'pl-team');
    if (ts.kind === 'fixed') {
      const t = ts.fixed[i === 0 ? 'agent' : 'computers'];
      const s = h('span', 'pl-teamfix', t);
      s.dataset.team = t;
      s.title = 'Set by ' + B.setup.options.gamestyles;
      td.append(s);
      return td;
    }
    if (!ts.choices.includes(p.team)) p.team = 'Random';
    const sel = h('select', 'pl-sel pl-teamsel');
    sel.setAttribute('aria-label', 'Player ' + (i + 1) + ' team');
    for (const v of ts.choices) sel.append(option(v, v, v === p.team));
    sel.dataset.team = p.team;
    sel.addEventListener('change', () => { p.team = sel.value; sel.dataset.team = p.team; });
    td.append(sel);
    return td;
  }
  function renderPlayers() {
    const cat = B.cat, st = B.setup;
    const hcs = cat.lists['PLAYER#_HANDICAP'] || ['Standard'];
    const ts = teamStyle(), withTeam = ts.kind !== 'none';
    el.plTable.classList.toggle('has-team', withTeam);
    el.plTeamHead.hidden = !withTeam;
    setText(el.plNote, teamNote(ts));
    const rows = st.players.map((p, i) => {
      const tr = h('tr', i === 0 ? (S.who === 'you' ? 'pl-you' : 'pl-agent') : null);
      const n = h('th', 'pl-n', String(i + 1));
      n.scope = 'row';
      const nameCell = h('td', 'pl-name');
      if (i === 0 && S.who === 'you') {
        // the game names the person's seat from their own profile
        nameCell.append(h('span', 'pl-cpu', 'Your profile name'), h('span', 'pl-tag pl-tag-you', 'You'));
      } else if (i === 0) {
        const inp = h('input', 'pl-input');
        inp.type = 'text'; inp.maxLength = 30; inp.value = p.name || cat.agent_name; inp.spellcheck = false;
        inp.setAttribute('aria-label', 'Player 1 name');
        inp.addEventListener('input', () => { p.name = inp.value; });
        nameCell.append(inp, h('span', 'pl-tag', 'Agent'));
      } else {
        nameCell.append(h('span', 'pl-cpu', 'Computer'));
      }
      const nation = h('select', 'pl-sel');
      nation.setAttribute('aria-label', 'Player ' + (i + 1) + ' nation');
      for (const nm of cat.nations) nation.append(option(nm, nm, nm === p.tribe));
      nation.addEventListener('change', () => { p.tribe = nation.value; });
      const colour = h('select', 'pl-sel pl-colour');
      colour.setAttribute('aria-label', 'Player ' + (i + 1) + ' colour');
      for (let c = 0; c < cat.colours; c++) colour.append(option(String(c), String(c + 1), c === p.who));
      colour.dataset.c = String(p.who);
      colour.addEventListener('change', () => {
        const want = Number(colour.value), other = st.players.find((q) => q !== p && q.who === want);
        if (other) other.who = p.who;           // the game gives each player a colour of its own: swap
        p.who = want;
        renderPlayers();
      });
      const hc = h('select', 'pl-sel');
      hc.setAttribute('aria-label', 'Player ' + (i + 1) + ' handicap');
      for (const v of hcs) hc.append(option(v, v, v === p.handicap));
      hc.addEventListener('change', () => { p.handicap = hc.value; });
      const del = h('td', 'pl-del');
      if (i > 0) {
        const x = h('button', 'pl-x');
        x.type = 'button';
        x.setAttribute('aria-label', 'Remove player ' + (i + 1));
        x.title = 'Remove this player';
        x.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>';
        x.addEventListener('click', () => { st.players.splice(i, 1); renderPlayers(); el.plAdd.focus(); });
        del.append(x);
      }
      const tdN = h('td'); tdN.append(nation);
      const tdC = h('td'); tdC.append(colour);
      const tdH = h('td', 'pl-hc'); tdH.append(hc);
      tr.append(n, nameCell, tdN, tdC);
      if (withTeam) tr.append(teamCell(p, i, ts));
      tr.append(tdH, del);
      return tr;
    });
    el.plRows.replaceChildren(...rows);
    const n = st.players.length;
    setText(el.plCount, n === 1 ? 'the agent alone, no opponent' : n + ' players');
    el.plAdd.disabled = n >= cat.max_players;
  }
  el.plAdd.addEventListener('click', () => {
    const cat = B.cat, st = B.setup;
    if (!cat || st.players.length >= cat.max_players) return;
    const used = new Set(st.players.map((p) => p.who));
    st.players.push({tribe: 'Random', who: [...Array(cat.colours).keys()].find((c) => !used.has(c)),
      handicap: (cat.lists['PLAYER#_HANDICAP'] || ['Standard'])[0], team: 'Random', name: null});
    renderPlayers();
  });
  const GROUPS = [['game', 'Game'], ['rules', 'Rules'], ['victory', 'Victory'], ['uneven', 'Uneven teams']];
  function renderRules() {
    const cat = B.cat, st = B.setup;
    const fixed = new Set(isStandard() ? cat.standard_fixed : []);
    let noted = false;
    const groups = GROUPS.map(([g, title]) => {
      const fs = h('fieldset', 'rule-group');
      fs.dataset.group = g;
      fs.append(h('legend', 'dlg-h', title));
      const rules = cat.rules.filter((r) => r.group === g);
      if (!noted && rules.some((r) => fixed.has(r.key))) {
        noted = true;             // once, above the first rule Standard fixes
        fs.append(h('p', 'rule-note', 'Standard rules play the rules below at the game’s defaults. ' +
          'Choose Custom or another rule set to change them.'));
      }
      for (const r of rules) {
        const row = h('div', 'rule-row');
        const id = 'rule-' + r.key;
        const lab = h('label', 'rule-l', r.label);
        lab.htmlFor = id;
        if (fixed.has(r.key)) {
          row.classList.add('fixed');
          lab.removeAttribute('for');
          row.append(lab, h('span', 'rule-fixed', 'Set by Standard rules'));
        } else {
          const sel = h('select', 'rule-v');
          sel.id = id;
          for (const v of cat.lists[r.key]) sel.append(option(v, showName(v), v === st.options[r.key]));
          sel.addEventListener('change', () => {
            st.options[r.key] = sel.value;
            if (r.key === 'gamerules') { renderRules(); document.getElementById(id).focus(); }
            if (r.key === 'gamestyles') renderPlayers();         // the Team column follows Teams & allies
          });
          row.append(lab, sel);
        }
        fs.append(row);
      }
      if (g === 'game') {
        const row = h('div', 'rule-row');
        const lab = h('label', 'rule-l', 'Map seed');
        lab.htmlFor = 'rule-seed';
        const inp = h('input', 'rule-v rule-seed');
        inp.id = 'rule-seed'; inp.type = 'text'; inp.inputMode = 'numeric'; inp.autocomplete = 'off';
        inp.placeholder = 'New map each start';
        inp.value = st.seed || '';
        inp.title = 'Leave empty for a new map; a number builds that same map again';
        inp.addEventListener('input', () => { st.seed = inp.value.trim(); });
        row.append(lab, inp);
        fs.append(row);
      }
      return fs;
    });
    el.ruleGroups.replaceChildren(...groups);
  }
  // the Agent group: Play and Matrix Vision for this battle, Hybrid with it on at every opening (the
  // single-player default)
  const AGENT_DEFAULT = {play: 'hybrid', sight: 'engine'};
  function renderAgent() {
    const ag = B.agent;
    for (const i of el.agentGroup.querySelectorAll('input[name="agentPlay"]')) i.checked = i.value === ag.play;
    for (const i of el.agentGroup.querySelectorAll('input[name="agentSight"]')) i.checked = i.value === ag.sight;
    setText(el.agentCombo, caption(ag.play, ag.sight) +
      '. The toolbar’s switches still change both during the match.');
  }
  el.agentGroup.addEventListener('change', (e) => {
    const t = e.target;
    if (t.name === 'agentPlay') B.agent.play = t.value;
    else if (t.name === 'agentSight') B.agent.sight = t.value;
    renderAgent();
  });
  // With You: no Agent group (Play and Sight describe how the agent plays). The Recording switch is there for both
  for (const i of el.battleRecGroup.querySelectorAll('input[name="battleRec"]')) {
    i.addEventListener('change', () => { B.recording = i.value === 'on'; });
  }
  for (const i of el.battleDlg.querySelectorAll('input[name="battleWho"]')) {
    i.addEventListener('change', () => { if (i.checked) setWho(i.value); });
  }
  function renderBattle() {
    const you = S.who === 'you';
    el.battleDlg.dataset.who = S.who;
    setText(el.battleSub, you ? 'The game’s own setup choices. You play player 1 in the game’s own window; the ' +
      'debugger records the match.' : 'The game’s own setup choices. The agent plays player 1, and the match ' +
      'starts unpaused.');
    el.agentGroup.hidden = you;
    setText(el.battleRecLegend, you ? 'You play' : 'Debug session');
    el.battleRecNote.hidden = !you;
    for (const i of el.battleRecGroup.querySelectorAll('input[name="battleRec"]')) i.checked = (i.value === 'on') === B.recording;
    for (const i of el.battleDlg.querySelectorAll('input[name="battleWho"]')) i.checked = i.value === S.who;
    renderPlayers();
    renderRules();
    renderAgent();
    dlgMsg(el.battleMsg, runningNote());
    el.battleStart.disabled = B.busy;
  }
  async function openBattle() {
    B.agent = Object.assign({}, AGENT_DEFAULT);
    B.recording = recordingDefault();
    openDialog(el.battleDlg);
    if (!B.cat) {
      el.battleDlg.dataset.loading = '1';
      dlgMsg(el.battleMsg, 'Reading the game’s setup lists…');
      el.battleStart.disabled = true;
    }
    try {
      const cat = await battleCatalog(!B.cat);
      if (!B.setup) B.setup = savedSetup(cat);
      delete el.battleDlg.dataset.loading;
      renderBattle();
      const first = el.battleDlg.querySelector('.pl-input');
      if (first) first.focus();
    } catch (e) {
      dlgMsg(el.battleMsg, 'The setup lists did not load: ' + (e && e.message || e) + '. Close and try again.', 'err');
    }
  }
  el.battleReset.addEventListener('click', async () => {
    try {
      const cat = await battleCatalog(true);
      B.setup = freshSetup(cat);
      B.agent = Object.assign({}, AGENT_DEFAULT);
      renderBattle();
      dlgMsg(el.battleMsg, 'Back to the settings in autostart.ini.');
    } catch (e) {
      dlgMsg(el.battleMsg, 'Not reset: ' + (e && e.message || e), 'err');
    }
  });
  el.battleCancel.addEventListener('click', () => closeDialog(el.battleDlg));
  el.battleForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (B.busy || !B.cat) return;
    const st = B.setup;
    if (st.seed && !/^\d+$/.test(st.seed)) { dlgMsg(el.battleMsg, 'The map seed must be a whole number, or empty.', 'err'); return; }
    const player = S.who, you = player === 'you';
    const setup = {options: st.options, players: st.players.map((p, i) => ({tribe: p.tribe, who: p.who,
      handicap: p.handicap, team: p.team || 'Random', name: i === 0 && !you ? p.name : undefined})),
      seed: st.seed || null};
    if (!you) setup.agent = {play: B.agent.play, sight: B.agent.sight};
    B.busy = true; el.battleStart.disabled = true;
    dlgMsg(el.battleMsg, 'Starting…');
    try {
      const body = {setup, player, steam: steamOn(), recording: B.recording, game_lines: gameLinesOn()};
      if (you) await grantFront();
      const r = await post('api/battle', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
      if (d.error) { dlgMsg(el.battleMsg, 'Not started: ' + d.error, 'err'); return; }
      prefs.set('battle', JSON.parse(JSON.stringify(st)));
      closeDialog(el.battleDlg);
      say(you ? 'Starting your battle. It opens in the game’s own window in about 20 s; the debugger records it.'
        : 'Starting a new battle. It takes about 20 s; the agent has been told.', 'busy');
      if (host.onGameStarting) host.onGameStarting('battle', player);
    } catch (err) {
      dlgMsg(el.battleMsg, 'Not started: the engine did not answer (' + (err && err.message || err) + ')', 'err');
    } finally {
      B.busy = false; el.battleStart.disabled = false;
    }
  });

  // ---- New Conquer the World campaign: the nation, from the game's own list --------------------------------------
  // (the engine reads the names the game wrote, so a mod's nations appear; Random first, then A to Z)
  let ctwNation = String(prefs.get('ctwNation', 'Americans') || 'Americans'), nations = null, ctwBusy = false;
  async function loadNations() {
    if (nations) return nations;
    try {
      const d = await getJson('api/ctw-nations');
      if (d && Array.isArray(d.nations) && d.nations.length) nations = d.nations;
    } catch (_) { /* below */ }
    return nations || ['Random', 'Americans'];
  }
  let ctwRecording = true;
  function renderCtw() {
    const you = S.who === 'you';
    el.ctwDlg.dataset.who = S.who;
    for (const i of el.ctwDlg.querySelectorAll('input[name="ctwWho"]')) i.checked = i.value === S.who;
    for (const i of el.ctwDlg.querySelectorAll('input[name="ctwRec"]')) i.checked = (i.value === 'on') === ctwRecording;
    setText(el.ctwSub, you ? 'The game opens at its Conquer the World campaign screen, in its own window, and it ' +
      'is yours from there.' : 'The Entire World, from the first turn. The agent plays the nation you pick.');
    el.ctwNationRow.hidden = you;
    el.ctwYou.hidden = !you;
    setText(el.ctwStart, you ? 'Open the campaign screen' : 'Start campaign');
  }
  for (const i of el.ctwDlg.querySelectorAll('input[name="ctwWho"]')) {
    i.addEventListener('change', () => { if (i.checked) setWho(i.value); });
  }
  for (const i of el.ctwDlg.querySelectorAll('input[name="ctwRec"]')) {
    i.addEventListener('change', () => { ctwRecording = i.value === 'on'; });
  }
  async function openCtw() {
    ctwRecording = recordingDefault();
    renderCtw();
    openDialog(el.ctwDlg);
    dlgMsg(el.ctwMsg, runningNote());
    const list = await loadNations();
    if (!list.includes(ctwNation)) ctwNation = list.includes('Americans') ? 'Americans' : list[0];
    el.ctwNation.replaceChildren(...list.map((n) => option(n, n, n === ctwNation)));
    if (S.who === 'you') el.ctwStart.focus(); else el.ctwNation.focus();
  }
  el.ctwNation.addEventListener('change', () => { ctwNation = el.ctwNation.value; });
  el.ctwCancel.addEventListener('click', () => closeDialog(el.ctwDlg));
  el.ctwForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (ctwBusy) return;
    ctwBusy = true; el.ctwStart.disabled = true;
    dlgMsg(el.ctwMsg, 'Starting…');
    const player = S.who, you = player === 'you';
    try {
      // the agent's campaign: Recording as Settings has it (the window's switch is the person's)
      const body = {nation: ctwNation, player, steam: steamOn(), recording: you ? ctwRecording : recordingDefault(),
                    game_lines: gameLinesOn()};
      if (you) await grantFront();
      const r = await post('api/ctw', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
      if (d.error) { dlgMsg(el.ctwMsg, 'Not started: ' + d.error, 'err'); return; }
      if (!you) prefs.set('ctwNation', ctwNation);
      closeDialog(el.ctwDlg);
      say(you ? 'Opening the game at the Conquer the World campaign screen, in its own window. Pick your ' +
        'campaign there; the debugger records from the start.'
        : 'Starting a new Conquer the World campaign as ' + (ctwNation === 'Random' ? 'a random nation'
        : 'the ' + ctwNation) + '. It takes about 12 s; the agent has been told.', 'busy');
      if (host.onGameStarting) host.onGameStarting('ctw', player);
    } catch (err) {
      dlgMsg(el.ctwMsg, 'Not started: the engine did not answer (' + (err && err.message || err) + ')', 'err');
    } finally {
      ctwBusy = false; el.ctwStart.disabled = false;
    }
  });
  for (const dlg of [el.battleDlg, el.ctwDlg]) {
    // a click on the backdrop (outside the window's box) cancels, as Esc does
    dlg.addEventListener('click', (e) => {
      if (e.target !== dlg) return;
      const r = dlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) closeDialog(dlg);
    });
    dlg.addEventListener('close', () => el.newBtn.focus());
  }

  // ---- play controls on the picture: pause / play and the game speed (solo matches only) --------------------------
  let speedNames = ['Very Slow', 'Slow', 'Normal', 'Fast'];
  let ctlBusy = false;
  function renderTransport() {
    const g = S.game, st = S.status || {};
    el.transport.hidden = !g;
    if (!g) return;
    const mp = !!g.mp || !!st.online;
    const playing = !!g.playing;
    const speed = isNum(g.speed) ? g.speed : null;
    const can = playing && !mp && !ctlBusy && !st.busy && S.connected;
    el.play.disabled = !can;
    el.slower.disabled = !can || speed === null || speed <= 0;
    el.faster.disabled = !can || speed === null || speed >= speedNames.length - 1;
    const paused = !!g.paused;
    el.play.dataset.state = paused ? 'paused' : 'running';
    const label = paused ? 'Play' : 'Pause';
    if (el.play.getAttribute('aria-label') !== label) el.play.setAttribute('aria-label', label);
    el.play.title = label + ' (Space)';
    el.transport.dataset.lock = mp ? 'mp' : !playing ? 'menu' : '';
    let name;
    if (mp) name = 'Multiplayer';
    else if (!playing) name = 'Not in a match';
    else name = speed === null ? '–' : (speedNames[speed] || 'Speed ' + speed);
    setText(el.speedName, name);
    el.gauge.title = mp ? 'Pause and game speed are off in multiplayer: every player keeps the same pace'
      : !playing ? 'Pause and game speed work once a match plays'
      : 'Game speed ' + name + (speed !== null ? ', ' + (speed + 1) + ' of ' + speedNames.length : '');
    const notches = el.gauge.querySelectorAll('.tp-notches i');
    notches.forEach((n, i) => { n.className = playing && !mp && speed !== null && i <= speed ? 'on' : ''; });
    el.transport.dataset.paused = paused && playing ? '1' : '';
  }
  async function control(action) {
    if (ctlBusy) return;
    ctlBusy = true; renderTransport();
    try {
      const r = await post('api/control', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action})}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
      if (d.error) say('Not done: ' + d.error, 'err');
      else if (S.game) {
        S.game = Object.assign({}, S.game, {paused: d.paused, speed: isNum(d.speed) ? d.speed : S.game.speed});
        if (el.shotmsg.dataset.kind === 'err') say('', '');
      }
    } catch (e) {
      say('Not done: the engine did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      ctlBusy = false; renderTransport(); renderStatus();
    }
  }
  el.play.addEventListener('click', () => control('toggle'));
  el.slower.addEventListener('click', () => control('slower'));
  el.faster.addEventListener('click', () => control('faster'));

  // ---- Talk to Agent: numbered messages through the engine's inbox; Shift+Enter keeps a new line --------------------
  let talkBusy = false;
  function fitTalk() {
    el.talkText.style.height = 'auto';
    el.talkText.style.height = Math.min(el.talkText.scrollHeight + 2, 120) + 'px';
    el.talkSend.disabled = talkBusy || !el.talkText.value.trim() || S.engine !== 'running';
  }
  function talkHint(text, kind) {
    el.talkHint.textContent = text;
    if (kind) el.talkHint.dataset.kind = kind; else delete el.talkHint.dataset.kind;
  }
  el.talkText.addEventListener('input', fitTalk);
  el.talkText.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); el.talk.requestSubmit(); }
  });
  el.talk.addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = el.talkText.value.replace(/\r\n?/g, '\n').trim();
    if (!text || talkBusy) return;
    if (S.engine !== 'running') { talkHint('Not sent: the engine is not running.', 'err'); return; }
    talkBusy = true; fitTalk();
    try {
      const r = await post('api/say', {headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text})}, 8000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the engine answered ' + r.status}; }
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

  // ---- ticker: staleness and late first frames --------------------------------------------------------------------
  setInterval(() => {
    if (!S.hasFrame && S.streamOn && el.pic.naturalWidth > 0) S.hasFrame = true;
    renderLink();
    renderPicState();
  }, 500);

  syncTheater();
  syncFullscreenUI();
  setWho(S.who, false);
  renderStatus();
  renderPicState();

  return {
    // Who plays the next start, as Settings shows and sets it; the mark key's choices after Settings saved them
    getWho: () => S.who,
    setWho: (v) => setWho(v),
    markKey,
    severeKey,
    markKeyChanged: () => { syncMarkKey(true); renderYou(); },
    setEngine,
    firstStatus,
    say,
    relayout: queueLayout,
    rosterHeight: rosterNeed,       // the Players strip's own height (agent.js shares the desk's room by it)
    holdWait,
    isTheater: () => theaterOn,
    setTheater,
    isMuted: () => S.muted,
    setMuted,
    isImmersive: () => theaterOn || isFullscreen(),
    leaveImmersive: async () => {
      if (isFullscreen()) await toggleFullscreen();
      if (theaterOn) setTheater(false);
    },
  };
}
