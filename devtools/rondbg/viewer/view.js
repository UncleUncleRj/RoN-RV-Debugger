// rondbg viewer: the live picture of a headless game, the agent's pointer drawn over it, and the
// feeds of what the agent did and what the game printed. View-only; no external requests.
// demo.html sets window.RONDBG_STREAM_SRC and a fake EventSource/fetch.
(function () {
  'use strict';

  // no access token (the user's choice); the server checks Host and Origin. q: a query string without its '?'
  const api = (path, q) => (q ? path + '?' + q : path);
  const FPS = 15;               // game frames per second of game time
  const MAX_ACTIONS = 200;
  const MAX_LOG = 300;
  const STALE_MS = 3000;
  const LAG_FRAMES = 45;        // a picture 3 s of game time behind the game is called frozen
  const ARM_MS = 4000;          // End game / Restart game wait this long for the second click
  const RETRY_MS = 2000;
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  // ---- markup ------------------------------------------------------------------------------
  document.getElementById('app').outerHTML = `
<header class="bar">
  <div class="clock" title="Game time (frame / ${FPS})">
    <span class="clock-time" id="clock">--:--</span>
    <span class="clock-frame" id="frameno">no game</span>
  </div>
  <div class="who">
    <span class="state" id="state" data-kind="idle">Connecting</span>
    <span class="exe" id="exe" data-kind="unknown">exe unknown</span>
    <span class="exe" id="online" data-kind="online" hidden
      title="Online multiplayer: Steam is on and the agent joins games through the game's own lobby">Online</span>
    <div class="playmode" id="playmode" role="group" aria-labelledby="pmName" data-mode="hybrid">
      <span class="pm-name" id="pmName">Play</span>
      <span class="pm-seg">
        <button type="button" class="pm-label" data-mode="wire" aria-pressed="false"
          title="Play-by-Wire: in a match and on the Conquer the World map the agent acts only through the engine: orders, button presses, the camera and pause. The mouse and keys are refused">Wire</button>
        <button type="button" class="pm-label" data-mode="hybrid" aria-pressed="true"
          title="Hybrid: the agent acts by orders first, and uses the mouse and keys only when no order can do it. Each such step is logged by hand, with its reason">Hybrid</button>
        <button type="button" class="pm-label" data-mode="lmh" aria-pressed="false"
          title="Play-by-LMH (Look, Mouse, Hotkeys): in a match the agent acts only by the mouse and the keys, as a person does. The menus and the lobby take any command">LMH</button>
      </span>
    </div>
  </div>
  <dl class="facts" id="facts"></dl>
  <div class="tools">
    <span class="link" id="link" data-kind="connecting">Connecting</span>
    <button type="button" class="btn btn-sound" id="mute" data-audio="standby"
      title="Mute game sound (M)">
      <svg class="snd-ico" viewBox="0 0 16 16" aria-hidden="true">
        <path class="snd-cone" d="M2.4 6.1h2.5L8.7 3v10L4.9 9.9H2.4z"/>
        <path class="snd-wave" d="M11 5.4a3.9 3.9 0 0 1 0 5.2M13 3.6a6.6 6.6 0 0 1 0 8.8"/>
        <path class="snd-slash" d="M2.2 2.2l11.6 11.6"/>
      </svg>
      <span class="snd-meter" id="sndMeter" aria-hidden="true"><i></i><i></i><i></i></span>
      <span id="muteLabel">Mute</span>
    </button>
    <button type="button" class="btn" id="shot" disabled>Save screenshot</button>
    <span class="tool-sep" aria-hidden="true"></span>
    <button type="button" class="btn btn-quiet" id="restart" disabled
      title="Start this same match again from the beginning: same settings, nations and map">Restart game</button>
    <span class="newgame" id="newGame">
      <button type="button" class="btn btn-new" id="newBtn" disabled aria-haspopup="menu" aria-expanded="false"
        aria-controls="newMenu" title="Close any running game and start another: a battle or a Conquer the World campaign">
        <span id="newLabel">Start new game</span>
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m6 9 6 6 6-6"/></svg>
      </button>
      <div class="newgame-menu" id="newMenu" role="menu" aria-label="Start new game" hidden>
        <button type="button" role="menuitem" class="ng-item" data-new="battle" tabindex="-1">
          <span class="ng-title">New battle…</span>
          <span class="ng-sub">A match on a map, set up as in the game's setup screen</span>
        </button>
        <button type="button" role="menuitem" class="ng-item" data-new="ctw" tabindex="-1">
          <span class="ng-title">New Conquer the World campaign…</span>
          <span class="ng-sub">The Entire World, as the nation you pick</span>
        </button>
      </div>
    </span>
    <button type="button" class="btn btn-danger" id="end" disabled
      title="Stop the game and close it">End game</button>
  </div>
  <output class="shotmsg" id="shotmsg" aria-live="polite"></output>
</header>
<main class="layout" id="layout">
  <section class="screen" id="screen" aria-label="Game picture">
    <div class="stage" id="stage">
      <img id="pic" alt="Live picture of the game" decoding="async" draggable="false">
      <svg class="trails" id="trails" preserveAspectRatio="none" aria-hidden="true"></svg>
      <div class="fx" id="fx" aria-hidden="true"></div>
      <div class="pointer" id="pointer" hidden aria-hidden="true"><span class="pointer-tag">agent</span></div>
      <div class="caption" id="caption" aria-live="polite"></div>
    </div>
    <div class="placeholder" id="placeholder">
      <p class="ph-title" id="phTitle">Connecting to rondbg</p>
      <p class="ph-sub" id="phSub"></p>
    </div>
    <div class="transport" id="transport" role="group" aria-label="Play controls" hidden>
      <button type="button" class="tp-btn tp-step" id="slower" aria-label="Slower" title="Game speed slower (−)" disabled>
        <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10.5 5 5.5 10l5 5M15.5 5l-5 5 5 5"/></svg>
      </button>
      <button type="button" class="tp-btn tp-play" id="play" aria-label="Pause" title="Pause (Space)" disabled data-state="running">
        <svg viewBox="0 0 20 20" aria-hidden="true">
          <path class="ico-pause" d="M7 5v10M13 5v10"/>
          <path class="ico-play" d="M7 4.6v10.8L15.6 10z"/>
        </svg>
      </button>
      <button type="button" class="tp-btn tp-step" id="faster" aria-label="Faster" title="Game speed faster (=)" disabled>
        <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M9.5 5l5 5-5 5M4.5 5l5 5-5 5"/></svg>
      </button>
      <span class="tp-gauge" id="gauge">
        <span class="tp-notches" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
        <span class="tp-name" id="speedName" aria-live="polite">–</span>
      </span>
    </div>
    <div class="corner" id="corner">
      <button type="button" class="pic-btn" id="theater" aria-label="Theater mode" aria-pressed="false"
        title="Theater mode (T)">
        <svg class="pic-ico" viewBox="0 0 16 16" aria-hidden="true">
          <rect class="th-wide" x="1.5" y="4" width="13" height="8" rx="1"/>
          <path class="th-narrow" d="M1.5 4.5h8.5v7H1.5zM12 4.5h2.5M12 8h2.5M12 11.5h2.5"/>
        </svg>
      </button>
      <button type="button" class="pic-btn fs-btn" id="fs" aria-label="Full screen" aria-pressed="false"
        title="Full screen (F)">
        <svg class="pic-ico" viewBox="0 0 16 16" aria-hidden="true">
          <path class="fs-expand" d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10"/>
          <path class="fs-exit" d="M2 5.2h3.2V2M10.8 2v3.2H14M14 10.8h-3.2V14M5.2 14v-3.2H2"/>
        </svg>
      </button>
    </div>
  </section>
  <details class="roster" id="roster" open>
    <summary class="roster-head"><span class="roster-title">Players</span>
      <span class="count" id="rosterCount">no match</span>
      <span class="roster-toggle" aria-hidden="true"><span class="rt-hide">Hide</span><span class="rt-show">Show</span></span></summary>
    <ol class="tiles" id="tiles"></ol>
  </details>
  <div class="feeds">
    <form class="talk" id="talk" autocomplete="off">
      <label class="talk-label" for="talkText">Talk to Agent</label>
      <div class="talk-row">
        <textarea id="talkText" rows="1" maxlength="2000"
          placeholder="For example: build a church"></textarea>
        <button type="submit" class="btn" id="talkSend" disabled>Send</button>
      </div>
      <p class="talk-hint" id="talkHint" aria-live="polite">Enter sends. The agent reads it with its next command.</p>
    </form>
    <section class="feed feed-actions" aria-labelledby="actHead">
      <h2 class="feed-head" id="actHead">Agent actions <span class="count" id="actCount">0</span></h2>
      <ol class="acts" id="acts"></ol>
      <p class="empty" id="actEmpty">The agent hasn't done anything yet.</p>
    </section>
    <details class="feed feed-log" id="logBox" open>
      <summary class="feed-head">Game output <span class="count" id="logCount">0</span>
        <span class="popcount" id="popCount" hidden></span></summary>
      <ol class="logs" id="logs"></ol>
      <p class="empty" id="logEmpty">No debug output or pop-ups yet.</p>
    </details>
  </div>
</main>
<dialog class="setup" id="battleDlg" aria-labelledby="battleTitle">
  <form class="setup-form" id="battleForm" method="dialog" novalidate>
    <header class="setup-head">
      <h2 class="setup-title" id="battleTitle">New battle</h2>
      <p class="setup-sub">The game's own setup choices. The agent plays player 1, and the match starts unpaused.</p>
    </header>
    <div class="setup-body" id="battleBody">
      <section class="setup-players" aria-labelledby="plHead">
        <h3 class="setup-h" id="plHead">Players <span class="count" id="plCount"></span></h3>
        <table class="pl-table">
          <thead><tr><th scope="col" class="pl-n"><span class="vh">Player</span></th><th scope="col">Name</th>
            <th scope="col">Nation</th><th scope="col">Colour</th><th scope="col">Handicap</th>
            <th scope="col"><span class="vh">Remove</span></th></tr></thead>
          <tbody id="plRows"></tbody>
        </table>
        <button type="button" class="btn btn-quiet btn-small" id="plAdd">Add a computer player</button>
        <p class="setup-note">Teams follow Teams &amp; allies. Computer players take a leader's name in the game.</p>
      </section>
      <section class="setup-rules" id="ruleGroups" aria-label="Rules"></section>
    </div>
    <footer class="setup-foot">
      <p class="setup-msg" id="battleMsg" aria-live="polite"></p>
      <button type="button" class="btn btn-link" id="battleReset"
        title="Back to the settings in the game's autostart.ini">Reset</button>
      <button type="button" class="btn btn-quiet" id="battleCancel">Cancel</button>
      <button type="submit" class="btn btn-go" id="battleStart">Start battle</button>
    </footer>
  </form>
</dialog>
<dialog class="setup setup-small" id="ctwDlg" aria-labelledby="ctwTitle">
  <form class="setup-form" id="ctwForm" method="dialog" novalidate>
    <header class="setup-head">
      <h2 class="setup-title" id="ctwTitle">New Conquer the World campaign</h2>
      <p class="setup-sub">The Entire World, from the first turn. The agent plays the nation you pick.</p>
    </header>
    <div class="setup-body">
      <div class="rule-row">
        <label class="rule-l" for="ctwNation">Nation</label>
        <select class="rule-v" id="ctwNation"></select>
      </div>
    </div>
    <footer class="setup-foot">
      <p class="setup-msg" id="ctwMsg" aria-live="polite"></p>
      <button type="button" class="btn btn-quiet" id="ctwCancel">Cancel</button>
      <button type="submit" class="btn btn-go" id="ctwStart">Start campaign</button>
    </footer>
  </form>
</dialog>`;

  const $ = (id) => document.getElementById(id);
  const el = {
    clock: $('clock'), frameno: $('frameno'), state: $('state'), exe: $('exe'), online: $('online'), facts: $('facts'),
    playmode: $('playmode'),
    link: $('link'), mute: $('mute'), muteLabel: $('muteLabel'), sndMeter: $('sndMeter'),
    shot: $('shot'), shotmsg: $('shotmsg'), screen: $('screen'), stage: $('stage'), fs: $('fs'),
    pic: $('pic'), trails: $('trails'), fx: $('fx'), pointer: $('pointer'), caption: $('caption'),
    placeholder: $('placeholder'), phTitle: $('phTitle'), phSub: $('phSub'),
    acts: $('acts'), actCount: $('actCount'), actEmpty: $('actEmpty'),
    end: $('end'), restart: $('restart'), newGame: $('newGame'), newBtn: $('newBtn'), newLabel: $('newLabel'),
    newMenu: $('newMenu'), talk: $('talk'), talkText: $('talkText'), talkSend: $('talkSend'),
    talkHint: $('talkHint'),
    logs: $('logs'), logCount: $('logCount'), logEmpty: $('logEmpty'), popCount: $('popCount'),
    tiles: $('tiles'), rosterCount: $('rosterCount'), roster: $('roster'), layout: $('layout'),
    theater: $('theater'), corner: $('corner'),
    transport: $('transport'), play: $('play'), slower: $('slower'), faster: $('faster'), gauge: $('gauge'),
    speedName: $('speedName'),
    battleDlg: $('battleDlg'), battleForm: $('battleForm'), battleBody: $('battleBody'), plRows: $('plRows'),
    plCount: $('plCount'), plAdd: $('plAdd'), ruleGroups: $('ruleGroups'), battleMsg: $('battleMsg'),
    battleReset: $('battleReset'), battleCancel: $('battleCancel'), battleStart: $('battleStart'),
    ctwDlg: $('ctwDlg'), ctwForm: $('ctwForm'), ctwNation: $('ctwNation'), ctwMsg: $('ctwMsg'),
    ctwCancel: $('ctwCancel'), ctwStart: $('ctwStart'),
  };

  const MUTE_KEY = 'rondbg-muted';
  function initialMuted() {
    const qm = new URLSearchParams(location.search).get('muted');
    if (qm === '1') return true;
    if (qm === '0') return false;
    try { return localStorage.getItem(MUTE_KEY) === '1'; } catch (_) { return false; }
  }

  // ---- state -------------------------------------------------------------------------------
  const S = {
    connected: false, lastStatus: 0, status: null, game: null, runKey: null,
    capW: 1280, capH: 720,
    streamOn: false, streamSince: 0, hasFrame: false, retryTimer: 0, streamN: 0,
    muted: initialMuted(), audioOn: false, audioRetry: 0, audioN: 0,
    pointer: null,            // {x, y} in game client pixels
    lastSeen: {action: 0, log: 0, popup: 0},   // newest event time per type (skip replays after a reconnect)
    reconnecting: false, actions: 0, logs: 0, popups: 0,
  };

  // ---- formatting --------------------------------------------------------------------------
  const nf = new Intl.NumberFormat('en-US');
  const num = (n) => (typeof n === 'number' && isFinite(n)) ? nf.format(n) : '–';
  function gameTime(frame) {
    if (typeof frame !== 'number' || frame < 0) return '--:--';
    const s = Math.floor(frame / FPS), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, sec = s % 60;
    const mm = String(m).padStart(2, '0'), ss = String(sec).padStart(2, '0');
    return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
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

  // ---- picture: letterbox and stream -------------------------------------------------------
  // The picture pane is always 16:9 (out of full screen). Its column is as wide as the height allows; the feeds
  // take the rest of the width. In theater mode the pane spans the page, capped at the window's height.
  const PANE_AR = 16 / 9;
  const FEED_MIN = 340;         // the feeds column never gets narrower than this
  const PIC_MIN = 420;          // nor the picture, on a short window (the column scrolls instead)
  const NARROW = window.matchMedia('(max-width: 900px)');
  function layoutStage() {
    const box = el.screen.getBoundingClientRect();
    const ar = S.capW / S.capH;
    let w = box.width, hgt = w / ar;
    if (hgt > box.height) { hgt = box.height; w = hgt * ar; }
    el.stage.style.width = Math.floor(w) + 'px';
    el.stage.style.height = Math.floor(hgt) + 'px';
  }
  function rosterNeed() {
    // the player bar's own height, without the tiles' sideways scroll bar (so it cannot feed back into the width)
    const head = el.roster.querySelector('summary');
    const tiles = el.roster.open ? el.tiles.clientHeight : 0;
    return (head ? head.offsetHeight : 0) + tiles + (el.roster.open ? 14 : 0) + 1;
  }
  function layoutPage() {
    const L = el.layout;
    if (NARROW.matches || isFullscreen()) {
      L.style.removeProperty('--pic-w');
      L.style.removeProperty('--theater-h');
    } else if (theaterOn) {
      const w = L.clientWidth, hAvail = L.clientHeight;
      L.style.setProperty('--theater-h', Math.floor(Math.min(w / PANE_AR, hAvail)) + 'px');
      L.style.removeProperty('--pic-w');
    } else {
      const box = L.getBoundingClientRect();
      const byHeight = (box.height - rosterNeed()) * PANE_AR;
      let w = Math.min(box.width - FEED_MIN, byHeight);
      w = Math.max(w, Math.min(box.width - FEED_MIN, PIC_MIN));
      L.style.setProperty('--pic-w', Math.max(0, Math.floor(w)) + 'px');
      L.style.removeProperty('--theater-h');
    }
    layoutStage();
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
  new ResizeObserver(queueLayout).observe(el.tiles);
  NARROW.addEventListener('change', queueLayout);
  el.trails.setAttribute('viewBox', `0 0 ${S.capW} ${S.capH}`);

  // ---- theater mode and the player bar: the user's choice, kept between visits ---------------
  const THEATER_KEY = 'rondbg-theater', ROSTER_KEY = 'rondbg-roster';
  const stored = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };
  const store = (k, v) => { try { localStorage.setItem(k, v); } catch (_) { /* private mode */ } };
  let theaterOn = stored(THEATER_KEY) === '1' || new URLSearchParams(location.search).get('theater') === '1';
  function syncTheater() {
    if (theaterOn) el.layout.dataset.theater = '1'; else delete el.layout.dataset.theater;
    el.theater.setAttribute('aria-pressed', theaterOn ? 'true' : 'false');
    const label = theaterOn ? 'Default view' : 'Theater mode';
    el.theater.setAttribute('aria-label', label);
    el.theater.title = label + ' (T)';
    layoutPage();
  }
  function toggleTheater() {
    if (isFullscreen()) return;
    theaterOn = !theaterOn;
    store(THEATER_KEY, theaterOn ? '1' : '0');
    syncTheater();
    if (theaterOn) el.layout.scrollTop = 0;
  }
  el.theater.addEventListener('click', toggleTheater);
  if (stored(ROSTER_KEY) === '0') el.roster.open = false;
  el.roster.addEventListener('toggle', () => { store(ROSTER_KEY, el.roster.open ? '1' : '0'); queueLayout(); });

  // ---- fullscreen toggle on the picture pane -----------------------------------------------
  const FS_IDLE_MS = 2400;
  let fsFallback = window.RONDBG_DEMO_FS === true;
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
      (!navigator.userActivation || navigator.userActivation.isActive) && !window.RONDBG_FORCE_FS_FALLBACK;
    if (canNative) {
      fsPending = true;
      try {
        await req.call(el.screen, {navigationUI: 'hide'});
        syncFullscreenUI();
        return;
      } catch (_) {
        /* fall back to viewport fill when Fullscreen API is blocked */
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

  const streamSrc = window.RONDBG_STREAM_SRC || ((n) => api('stream.mjpg', 'r=' + n));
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
    if (!S.retryTimer) S.retryTimer = setTimeout(() => { S.retryTimer = 0; if (S.game || !S.status) startStream(); }, RETRY_MS);
    renderPicState();
  }
  // A browser keeps at most 6 connections to one site and every viewer tab holds 2-3 (picture, events, sound).
  // A hidden tab gives its picture back, and yields sound if another tab is already playing it.
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (S.streamOn || S.retryTimer) stopStream();
      if (S.audioOn && S.status && S.status.audio_streams > 1) stopAudioStream();
    } else {
      if (S.game && !S.streamOn) startStream();
      syncAudioStream();
    }
  });

  // ---- live sound (Web Audio over /audio.pcm) ----------------------------------------------
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const meterBars = Array.from(el.sndMeter.children);
  let audioCtx = null, gainNode = null, audioAbort = null, nextPlayAt = 0, meterDecay = 0, demoMeter = 0;

  function setMeter(l, m, r) {
    const vals = [l, m, r];
    for (let i = 0; i < meterBars.length; i++) {
      meterBars[i].style.setProperty('--lvl', Math.max(0, Math.min(1, vals[i] || 0)).toFixed(2));
    }
  }
  function clearMeter() { clearTimeout(meterDecay); meterDecay = 0; setMeter(0, 0, 0); }

  function ensureAudioCtx() {
    if (audioCtx || !AudioCtx || window.RONDBG_DEMO_AUDIO) return audioCtx;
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
    if (window.RONDBG_DEMO_BLOCKED) return true;
    return !!(audioCtx && audioCtx.state === 'suspended');
  }

  function renderSoundBtn() {
    let mode, label, tip;
    if (S.muted) {
      mode = 'muted'; label = 'Unmute'; tip = 'Unmute game sound (M)';
    } else if (audioBlocked()) {
      mode = 'blocked'; label = 'Enable sound';
      tip = 'Browser paused audio until you click: click to hear game sound (M)';
    } else if (S.game && (S.audioOn || window.RONDBG_DEMO_AUDIO)) {
      mode = 'live'; label = 'Mute'; tip = 'Mute game sound (M)';
    } else {
      mode = 'standby'; label = 'Mute'; tip = 'Sound plays when the game runs — click to mute (M)';
    }
    if (el.mute.dataset.audio !== mode) el.mute.dataset.audio = mode;
    if (el.muteLabel.textContent !== label) el.muteLabel.textContent = label;
    if (el.mute.title !== tip) el.mute.title = tip;
  }

  function stopAudioStream() {
    clearTimeout(S.audioRetry); S.audioRetry = 0;
    clearInterval(demoMeter); demoMeter = 0;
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
    if (!S.audioRetry && !S.muted && S.game) {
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
    if (S.muted || !S.game) {
      if (S.audioOn || S.audioRetry || demoMeter) stopAudioStream();
      else renderSoundBtn();
      return;
    }
    if (window.RONDBG_DEMO_AUDIO) {
      if (!window.RONDBG_DEMO_BLOCKED && !demoMeter) {
        S.audioOn = true;
        let tick = 0;
        demoMeter = setInterval(() => {
          tick++;
          setMeter(0.28 + 0.45 * Math.abs(Math.sin(tick * 0.7)),
                   0.38 + 0.50 * Math.abs(Math.cos(tick * 0.5)),
                   0.24 + 0.42 * Math.abs(Math.sin(tick * 0.9 + 1)));
        }, 120);
      }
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

  function tryResumeAudio() {
    if (S.muted) return;
    if (window.RONDBG_DEMO_BLOCKED) {
      window.RONDBG_DEMO_BLOCKED = false;
      syncAudioStream();
      renderStatus();
      return;
    }
    const ctx = ensureAudioCtx();
    if (ctx && ctx.state === 'suspended') ctx.resume().then(() => syncAudioStream()).catch(() => {});
    else syncAudioStream();
  }

  function saveMuted(v) {
    S.muted = !!v;
    try { localStorage.setItem(MUTE_KEY, S.muted ? '1' : '0'); } catch (_) {}
  }

  function toggleMute() {
    if (!S.muted && audioBlocked()) {
      tryResumeAudio();
      renderSoundBtn();
      renderStatus();
      return;
    }
    saveMuted(!S.muted);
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

  el.mute.addEventListener('click', toggleMute);
  window.addEventListener('pointerdown', (e) => {
    if (!S.muted && !el.mute.contains(e.target)) tryResumeAudio();
  }, true);
  window.addEventListener('keydown', (e) => {
    if (!S.muted && audioBlocked() && e.key !== 'm' && e.key !== 'M') tryResumeAudio();
    if (document.querySelector('dialog[open]')) return;          // the setup windows keep their own keys
    if (e.key === 'Escape' && fsFallback) { e.preventDefault(); fsFallback = false; syncFullscreenUI(); return; }
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing) return;
    const tag = e.target && e.target.tagName;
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
  // POST with a time limit: a request the browser cannot send (no free connection) must not hang a button
  async function post(path, init, ms) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), ms);
    try {
      return await fetch(api(path), Object.assign({method: 'POST', cache: 'no-store', signal: ctl.signal}, init || {}));
    } catch (err) {
      if (err && err.name === 'AbortError')
        throw new Error('no answer in ' + Math.round(ms / 1000) + ' s. Is another viewer tab open? ' +
                        'Close it and keep only this one');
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
    if (!S.connected && !S.status) {
      title = 'Connecting to rondbg';
      sub = 'Retrying every 2 s.';
    } else if (S.status && !g) {
      title = 'No game running';
      sub = 'The picture appears when rondbg starts the game. Checking every 2 s.';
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

  // ---- overlay: pointer and effects --------------------------------------------------------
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

  // ---- action feed -------------------------------------------------------------------------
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
    restart: 'Restarted the match', ctw: 'Started a new Conquer the World campaign', stop: 'Stopped the game', start: 'Started the game', pause: 'Paused',
    resume: 'Resumed', step: 'Ran a step'};
  const QUIET_ARGS = {look: true, screenshot: true};   // a sentence of their own: no arguments, no file names
  // ---- conversation: the user's messages and the agent's replies ---------------------------
  const saidById = new Map();
  const SAY_KIND = {end: 'You pressed End game', restart: 'You pressed Restart game',
    ctw: 'You started a new Conquer the World campaign', battle: 'You started a new battle',
    pause: 'You paused the match', resume: 'You resumed the match', speed: 'You changed the game speed',
    playmode: 'You switched the play mode'};
  function addSaid(ev) {
    const a = ev.args || {};
    const mine = ev.op === 'say';
    const li = h('li', 'act said ' + (mine ? 'from-user' : 'from-agent'));
    li.dataset.op = ev.op;
    if (mine && a.kind && a.kind !== 'say') li.classList.add('button-msg');
    const when = h('span', 'when', isNum(ev.frame) ? gameTime(ev.frame) : '–');
    when.title = (isNum(ev.frame) ? 'frame ' + num(ev.frame) : 'no frame') + (ev.t ? ', ' + wall(ev.t) : '');
    const body = h('span', 'act-body');
    const who = h('span', 'op', mine ? (SAY_KIND[a.kind] || 'You') : 'Agent');
    // typed messages carry their number, which the agent answers by (reply --to 12)
    if (mine && (!a.kind || a.kind === 'say') && isNum(a.id)) who.append(h('span', 'said-id', ' #' + a.id));
    if (!mine && Array.isArray(a.to) && a.to.length) who.append(h('span', 'said-id', ' to #' + a.to.join(', #')));
    body.append(who);
    body.append(h('span', 'said-text', clip(a.text, 2000)));
    const meta = h('span', 'act-meta');
    if (mine) {
      const st = h('span', 'said-state', 'Not read yet');
      meta.append(st);
      if (isNum(a.id)) {
        saidById.set(a.id, st);
        if (readIds.has(a.id)) markRead(a.id, readIds.get(a.id));
        if (answeredIds.has(a.id)) markAnswered(a.id, answeredIds.get(a.id));
      }
    }
    li.append(when, body, meta);
    el.acts.prepend(li);
    while (el.acts.childElementCount > MAX_ACTIONS) el.acts.lastElementChild.remove();
    el.actEmpty.hidden = true;
  }
  const readIds = new Map(), answeredIds = new Map();
  function markRead(id, t) {
    readIds.set(id, t);
    const st = saidById.get(id);
    if (!st || st.dataset.answered) return;
    st.textContent = 'Read, no answer yet';
    st.dataset.read = '1';
    if (isNum(t)) st.title = 'Read at ' + wall(t);
  }
  // the agent replied after reading it (rondbg reminds it of a read message until it does)
  function markAnswered(id, t) {
    answeredIds.set(id, t);
    const st = saidById.get(id);
    if (!st) return;
    st.textContent = 'Answered';
    st.dataset.answered = '1';
    if (isNum(t)) st.title = 'Answered at ' + wall(t);
  }

  // the user's own play controls (pause, play, speed) are told by the message each one leaves for the agent
  const USER_SPEED = {SLOWER: 1, FASTER: 1};
  function addAction(ev) {
    const op = String(ev.op || '?');
    if (op === 'say' || op === 'reply') { addSaid(ev); return; }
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

  // ---- log feed ----------------------------------------------------------------------------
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
    box.append(h('p', 'pop-ans', ev.answer ? 'Answered: ' + clip(ev.answer, 80) : 'Not answered'));
    li.append(when, box);
    el.logs.prepend(li);
    S.popups++;
    el.popCount.hidden = false;
    el.popCount.textContent = S.popups === 1 ? '1 pop-up' : num(S.popups) + ' pop-ups';
    trimLogs();
  }

  // ---- status line -------------------------------------------------------------------------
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
      el.frameno.textContent = st ? 'no game' : 'waiting for rondbg';
      setState(st ? 'No game' : 'Connecting', 'idle');
      setExe(null);
    } else {
      el.clock.textContent = gameTime(g.frame);
      el.frameno.textContent = isNum(g.frame) ? 'frame ' + num(g.frame) : 'frame –';
      if (g.paused) setState('Paused', 'paused');
      else if (g.playing) setState(g.mp ? 'Playing, multiplayer' : 'Playing', 'playing');
      else setState('In the menus', 'menu');
      setExe(g.exe_variant);
    }
    el.online.hidden = !(st && st.online);
    const f = [];
    if (g) {
      const mode = g.mode === 'headless' ? 'Headless' : g.mode === 'headless-nodraw' ? 'Headless, no drawing'
        : g.mode === 'visible' ? 'Visible window' : (g.mode || '–');
      f.push(fact('Mode', mode + (g.activation ? ', activation by ' + g.activation : ''),
        g.headlessError ? 'err' : null, g.headlessError ? 'Headless error: ' + g.headlessError : null));
      if (g.headlessError) f.push(fact('Headless error', clip(g.headlessError, 80), 'err'));
      if (g.modal) f.push(fact('Window', 'A modal window is open', 'warn'));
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
          : (S.audioOn || window.RONDBG_DEMO_AUDIO) ? khz + ', live' : khz;
        f.push(fact('Sound', sText, audioBlocked() ? 'warn' : null,
          num(a.callbacks) + ' callbacks, ' + num(a.active_cbs) + ' with sound'));
      } else if (g.mode === 'headless-nodraw' || (a && a.state === 'off')) {
        f.push(fact('Sound', 'off'));
      }
      f.push(fact('Drawn', num(g.drawn) + ' drawn, ' + num(g.presented) + ' shown', null,
        num(g.flips) + ' flips'));
      const cleared = g.activeCleared || 0;
      f.push(fact('Activation cleared', cleared === 1 ? 'once' : num(cleared) + ' times', cleared > 0 ? 'warn' : null,
        'How often the game cleared its activation flag and rondbg set it again'));
    }
    if (st && isNum(st.streams)) f.push(fact('Viewers', num(st.streams)));
    el.facts.replaceChildren(...f);
    el.shot.disabled = !g || shotBusy;
    renderSoundBtn();
    renderButtons();
    renderTransport();
    renderPlayMode();
    renderLink();
  }
  function setState(text, kind) { el.state.textContent = text; el.state.dataset.kind = kind; }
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
    if (!S.lastStatus) { text = S.connected ? 'Connected' : 'Connecting'; kind = 'connecting'; }
    else {
      const age = (Date.now() - S.lastStatus) / 1000;
      if (age > STALE_MS / 1000) { text = 'Disconnected, last update ' + Math.round(age) + ' s ago'; kind = 'down'; }
      else { text = 'Live'; kind = 'live'; }
    }
    if (el.link.textContent !== text) el.link.textContent = text;
    el.link.dataset.kind = kind;
  }

  function onStatus(st) {
    // the page's files changed on the server (a rondbg update): load them, instead of running the old script
    if (st && st.page) {
      if (!S.pageVersion) S.pageVersion = st.page;
      else if (st.page !== S.pageVersion) { location.reload(); return; }
    }
    S.status = st;
    S.lastStatus = Date.now();
    const g = st && st.game ? st.game : null;
    const key = g ? (g.pid || '') + '/' + (g.run || '') : null;
    S.game = g;
    if (st && st.capture) setCaptureSize(st.capture.width, st.capture.height);
    if (g && g.input && isNum(g.input.x) && !S.pointer) placePointer(g.input.x, g.input.y);
    else if (g && g.input && isNum(g.input.x) && !g.input.busy &&
             (Math.abs(g.input.x - S.pointer.x) > 1 || Math.abs(g.input.y - S.pointer.y) > 1)) placePointer(g.input.x, g.input.y);
    if (!g) {
      el.pointer.hidden = true; S.pointer = null;
      if (S.streamOn || S.hasFrame || S.retryTimer) stopStream();
      if (S.audioOn || S.audioRetry || demoMeter) stopAudioStream();
    } else if (key !== S.runKey) {
      startStream();          // a new game: fresh stream, no stale picture
      syncAudioStream(true);
    } else {
      if (!S.streamOn && !S.retryTimer) startStream();
      else if (S.streamOn && S.hasFrame && st.streams === 0 && Date.now() - S.streamSince > STALE_MS) startStream();
      if (!S.muted && !S.audioOn && !S.audioRetry) syncAudioStream();
    }
    S.runKey = key;
    renderStatus();
    renderPicState();
    renderRoster(g && g.playing && Array.isArray(st.players) ? st.players : null, g);
  }

  // ---- the players under the picture: one tile per player number, 8 in all -----------------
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
    const name = h('span', 'tile-name', 'N/A');
    const tag = h('span', 'tile-tag');
    tag.hidden = true;
    head.append(name, tag);
    const who = h('p', 'tile-who');
    const age = h('p', 'tile-age');
    const score = h('p', 'tile-score');
    // multiplayer: the game shows the others' age and score, not their resources, army or research
    const priv = h('p', 'tile-private', 'Resources, army and research are private');
    priv.hidden = true;
    const res = h('dl', 'tile-res');
    const resCells = {};
    for (const [k, label] of RES) {
      const v = h('dd', 'res-v'), r = h('dd', 'res-r');
      res.append(h('dt', null, label), v, r);
      resCells[k] = [v, r];
    }
    const counts = h('p', 'tile-counts');
    const cities = h('span', 'cnt'), mil = h('span', 'cnt');
    counts.append(cities, mil);
    const techs = h('ul', 'tile-techs');
    const techCells = {};
    for (const [k, label] of LINES) {
      const row = h('li', 'tech');
      row.dataset.line = k;
      const pips = h('span', 'pips');
      for (let i = 0; i < MAX_TECH; i++) pips.append(h('i'));
      const val = h('span', 'tech-n');
      row.append(h('span', 'tech-l', label), pips, val);
      techs.append(row);
      techCells[k] = {row, pips, val};
    }
    const body = h('div', 'tile-body');
    body.append(who, age, score, priv, res, counts, techs);
    li.append(head, body);
    li.setAttribute('aria-label', 'Player ' + (n + 1) + ': no player');
    el.tiles.append(li);
    return {li, name, tag, who, age, score, priv, resCells, cities, mil, techCells, key: null};
  }
  for (let i = 0; i < SLOTS; i++) tiles.push(buildTile(i));

  function setText(e, t) { if (e.textContent !== t) e.textContent = t; }
  function fillTile(t, p) {
    if (!p) {
      if (t.li.dataset.empty === '1') return;
      t.li.dataset.empty = '1';
      delete t.li.dataset.you; delete t.li.dataset.defeated; delete t.li.dataset.shared;
      setText(t.name, 'N/A');
      t.name.title = '';
      t.tag.hidden = true;
      t.li.setAttribute('aria-label', 'No player in this slot');
      return;
    }
    delete t.li.dataset.empty;
    const name = p.name || 'Player ' + p.player;
    setText(t.name, name);
    t.name.title = name;
    if (p.you) t.li.dataset.you = '1'; else delete t.li.dataset.you;
    if (p.defeated) t.li.dataset.defeated = '1'; else delete t.li.dataset.defeated;
    t.tag.hidden = !p.defeated;
    setText(t.tag, p.defeated ? 'Defeated' : '');
    // the local player is the agent's seat
    const team = !isNum(p.team) ? '' : p.team >= 1 ? 'Team ' + p.team : 'no team';
    setText(t.who, [p.nation, p.you ? 'Agent' : p.human ? 'human' : 'computer', team].filter(Boolean).join(', ')
      .replace(/^./, (c) => c.toUpperCase()));
    setText(t.age, (p.age || '–') + ' Age');
    t.age.title = isNum(p.age_index) ? 'Age ' + (p.age_index + 1) + ' of 8' : '';
    const teamScore = isNum(p.team_score) ? ', team ' + num(p.team_score) : '';
    setText(t.score, isNum(p.score) ? 'Score ' + num(p.score) + teamScore : '');
    t.score.title = teamScore ? "Team score: the average of the team's scores, as the score list shows it" : '';
    if (p.shared) t.li.dataset.shared = '1'; else delete t.li.dataset.shared;
    t.priv.hidden = !p.shared;
    for (const [k] of RES) {
      const [v, r] = t.resCells[k];
      const amount = p.treasury ? p.treasury[k] : null, rate = p.rate ? p.rate[k] : null;
      setText(v, num(amount));
      setText(r, isNum(rate) && rate ? (rate > 0 ? '+' : '−') + num(Math.abs(rate)) : '');
      r.title = isNum(rate) ? 'Income rate ' + num(rate) : '';
    }
    setText(t.cities, isNum(p.cities) ? num(p.cities) + (p.cities === 1 ? ' city' : ' cities') : '– cities');
    setText(t.mil, isNum(p.military) ? num(p.military) + ' military' : '– military');
    t.mil.title = 'Military units: everything but citizens and other civilians, counted as the game counts them';
    for (const [k, label] of LINES) {
      const c = t.techCells[k], n = p.techs && isNum(p.techs[k]) ? p.techs[k] : 0;
      const pips = c.pips.children;
      for (let i = 0; i < pips.length; i++) pips[i].className = i < n ? 'on' : '';
      setText(c.val, String(n));
      c.row.title = label + ': ' + n + ' of ' + MAX_TECH + ' technologies';
    }
    t.li.setAttribute('aria-label', 'Player ' + p.player + ', ' + name + ', ' + (p.age || '') + ' Age' +
      (p.defeated ? ', defeated' : ''));
  }
  // each player in their lobby slot (the setup row); one whose slot is unread takes their player number's seat or the
  // first free one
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
    for (let i = 0; i < SLOTS; i++) fillTile(tiles[i], bySlot[i]);
    const n = (players || []).length;
    const shared = (players || []).some((p) => p && p.shared);
    setText(el.rosterCount, !g ? 'no game' : !g.playing ? 'not in a match'
      : (n === 1 ? '1 player' : num(n) + ' players') + (shared ? ', what every player sees' : ''));
  }

  // ---- events ------------------------------------------------------------------------------
  let es = null, esTimer = 0;
  function parse(e) { try { return JSON.parse(e.data); } catch (_) { return null; } }
  function fresh(type, ev) {
    // after a reconnect the server replays its recent events: skip the ones already shown
    if (!ev || !isNum(ev.t)) return true;
    if (ev.t < S.lastSeen[type] || (S.reconnecting && ev.t === S.lastSeen[type])) return false;
    if (ev.t > S.lastSeen[type]) S.reconnecting = false;
    S.lastSeen[type] = ev.t;
    return true;
  }
  function connect() {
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

  // ---- play mode: Wire | Hybrid | LMH -------------------------------------------------------
  // Only the user switches. Every start is on Hybrid; no position gives the agent more online than Hybrid, so the
  // switch changes at once. (Matrix Vision is a switch in the app's toolbar; this page has none.)
  let pmBusy = false;
  const PM_DONE = {
    wire: 'Switched to Play-by-Wire: in a match the agent acts only through the engine; the mouse and keys are refused.',
    hybrid: 'Switched to Hybrid: the agent gives orders first and uses the mouse and keys only when no order can do it.',
    lmh: 'Switched to Play-by-LMH: in a match the agent acts by mouse and hotkeys only.',
  };
  function pmMode() { const m = (S.status || {}).play_mode; return PM_DONE[m] ? m : 'hybrid'; }
  function renderPlayMode() {
    const mode = pmMode();
    el.playmode.dataset.mode = mode;
    for (const b of el.playmode.querySelectorAll('button')) {
      b.setAttribute('aria-pressed', b.dataset.mode === mode ? 'true' : 'false');
      b.disabled = pmBusy || !S.connected;
    }
  }
  function pmSay(text, kind) { el.shotmsg.dataset.kind = kind; el.shotmsg.textContent = text; }
  async function setPlayMode(want) {
    if (want === pmMode() || pmBusy || !PM_DONE[want]) return;
    pmBusy = true; renderPlayMode();
    try {
      const r = await post('api/playmode', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({mode: want})}, 10000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
      if (d.error) pmSay('Play mode not changed: ' + d.error, 'err');
      else {
        S.status = Object.assign({}, S.status, {play_mode: d.play_mode});
        pmSay(PM_DONE[d.play_mode] || 'Play mode changed.', 'ok');
      }
    } catch (e) {
      pmSay('Play mode not changed: rondbg did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      pmBusy = false; renderPlayMode();
    }
  }
  for (const b of el.playmode.querySelectorAll('.pm-label')) b.addEventListener('click', () => setPlayMode(b.dataset.mode));

  // ---- screenshot --------------------------------------------------------------------------
  let shotBusy = false;
  el.shot.addEventListener('click', async () => {
    if (shotBusy) return;
    shotBusy = true; el.shot.disabled = true;
    el.shotmsg.dataset.kind = 'busy';
    el.shotmsg.textContent = 'Saving a screenshot…';
    try {
      const r = await post('api/screenshot', null, 30000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status + ' without JSON'}; }
      if (!r.ok && !d.error) d.error = 'the server answered ' + r.status;
      if (d.error) {
        el.shotmsg.dataset.kind = 'err';
        el.shotmsg.textContent = 'Screenshot not saved: ' + d.error;
      } else {
        el.shotmsg.dataset.kind = 'ok';
        el.shotmsg.replaceChildren('Saved ', h('code', null, d.path || '(no path given)'),
          isNum(d.width) ? ` (${d.width} × ${d.height}${isNum(d.game_frame) ? ', frame ' + num(d.game_frame) : ''})` : '');
      }
    } catch (e) {
      el.shotmsg.dataset.kind = 'err';
      el.shotmsg.textContent = 'Screenshot not saved: rondbg did not answer (' + (e && e.message || e) + ')';
    } finally {
      shotBusy = false;
      el.shot.disabled = !S.game;
    }
  });

  // ---- End game / Restart game: the second click within 4 s does it ----------------------------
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
    // online mode: no restart, no new game; End game stays as the user's stop button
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
    const starting = busy === 'battle' || busy === 'ctw';
    el.newBtn.disabled = !!busy || !S.connected;
    el.newBtn.setAttribute('aria-busy', starting ? 'true' : 'false');
    setText(el.newLabel, starting ? (busy === 'battle' ? 'Starting the battle…' : 'Starting the campaign…')
      : 'Start new game');
    if (el.newBtn.disabled) setNewMenu(false);
  }
  function disarm(k) { clearTimeout(armed[k]); armed[k] = 0; renderButtons(); }
  function say(text, kind) { el.shotmsg.dataset.kind = kind; el.shotmsg.textContent = text; }
  async function press(k) {
    if (!armed[k]) {
      for (const o of Object.keys(armed)) if (o !== k) disarm(o);
      armed[k] = setTimeout(() => disarm(k), ARM_MS);
      renderButtons();
      return;
    }
    disarm(k);
    posting = k;
    renderButtons();
    say(BUTTONS[k].going, 'busy');
    try {
      const r = await post(BUTTONS[k].path, null, 90000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
      if (d.error) say(BUTTONS[k].failed + d.error, 'err');
      else say(BUTTONS[k].done, 'ok');
    } catch (e) {
      say('rondbg did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      posting = null;
      renderButtons();
    }
  }
  el.end.addEventListener('click', () => press('end'));
  el.restart.addEventListener('click', () => press('restart'));

  // ---- Start new game: a menu of two, each opening its setup window ----------------------------
  const menuItems = () => [...el.newMenu.querySelectorAll('[role=menuitem]')];
  function setNewMenu(open) {
    if (!open) {
      if (el.newMenu.hidden) return;
      el.newMenu.hidden = true;
      el.newBtn.setAttribute('aria-expanded', 'false');
      return;
    }
    for (const o of Object.keys(armed)) disarm(o);
    el.newMenu.hidden = false;
    el.newBtn.setAttribute('aria-expanded', 'true');
    const items = menuItems();
    items.forEach((b, i) => { b.tabIndex = i ? -1 : 0; });
    items[0].focus();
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
    else if (e.key === 'Escape') { e.preventDefault(); setNewMenu(false); el.newBtn.focus(); return; }
    else if (e.key === 'Tab') { setNewMenu(false); return; }
    e.stopPropagation();          // M, F, T and Space inside the menu are not the page's shortcuts
    if (j === null) return;
    e.preventDefault();
    items.forEach((b) => { b.tabIndex = -1; });
    items[j].tabIndex = 0;
    items[j].focus();
  });
  for (const b of menuItems()) {
    b.addEventListener('click', () => {
      setNewMenu(false);
      if (b.dataset.new === 'battle') openBattle(); else openCtw();
    });
  }
  document.addEventListener('click', (e) => { if (!el.newGame.contains(e.target)) setNewMenu(false); });

  // ---- the setup windows (shared) ----------------------------------------------------------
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

  // ---- New battle: the game's setup screen, as autostart keys ----------------------------------
  const BATTLE_KEY = 'rondbg.battle';
  const showName = (v) => String(v).replace(/^#ICON\d+/, '');          // map names carry their icon code
  const B = {cat: null, setup: null, busy: false};
  async function battleCatalog(force) {
    if (B.cat && !force) return B.cat;
    const d = await getJson('api/battle-options');
    if (!d || d.error || !d.lists) throw new Error(d && d.error || 'no setup lists');
    B.cat = d;
    speedNames = (d.lists.gamespeeds || speedNames).slice(0, 4);
    renderTransport();
    return d;
  }
  function freshSetup(cat) {
    return {options: Object.assign({}, cat.defaults), players: cat.players.map((p) => Object.assign({}, p)),
      seed: ''};
  }
  function savedSetup(cat) {
    // the last setup the user started, with any value the game no longer offers put back to its default
    let s = null;
    try { s = JSON.parse(stored(BATTLE_KEY) || 'null'); } catch (_) { s = null; }
    if (!s || !Array.isArray(s.players) || !s.players.length) return freshSetup(cat);
    const out = freshSetup(cat);
    for (const [k, v] of Object.entries(s.options || {})) if ((cat.lists[k] || []).includes(v)) out.options[k] = v;
    const hcs = cat.lists['PLAYER#_HANDICAP'] || ['Standard'];
    out.players = s.players.slice(0, cat.max_players).map((p, i) => ({
      tribe: cat.nations.includes(p.tribe) ? p.tribe : 'Random',
      who: isNum(p.who) && p.who >= 0 && p.who < cat.colours ? p.who : i,
      handicap: hcs.includes(p.handicap) ? p.handicap : hcs[0],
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
  function renderPlayers() {
    const cat = B.cat, st = B.setup;
    const hcs = cat.lists['PLAYER#_HANDICAP'] || ['Standard'];
    const rows = st.players.map((p, i) => {
      const tr = h('tr', i === 0 ? 'pl-agent' : null);
      const n = h('th', 'pl-n', String(i + 1));
      n.scope = 'row';
      const nameCell = h('td', 'pl-name');
      if (i === 0) {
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
      const tdH = h('td'); tdH.append(hc);
      tr.append(n, nameCell, tdN, tdC, tdH, del);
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
      handicap: (cat.lists['PLAYER#_HANDICAP'] || ['Standard'])[0], name: null});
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
      fs.append(h('legend', 'setup-h', title));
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
  function renderBattle() {
    renderPlayers();
    renderRules();
    dlgMsg(el.battleMsg, runningNote());
    el.battleStart.disabled = B.busy;
  }
  async function openBattle() {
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
    const setup = {options: st.options, players: st.players.map((p, i) => ({tribe: p.tribe, who: p.who,
      handicap: p.handicap, name: i === 0 ? p.name : undefined})), seed: st.seed || null};
    B.busy = true; el.battleStart.disabled = true;
    dlgMsg(el.battleMsg, 'Starting…');
    try {
      const r = await post('api/battle', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({setup})}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
      if (d.error) { dlgMsg(el.battleMsg, 'Not started: ' + d.error, 'err'); return; }
      store(BATTLE_KEY, JSON.stringify(st));
      closeDialog(el.battleDlg);
      say('Starting a new battle. It takes about 20 s; the agent has been told.', 'busy');
    } catch (err) {
      dlgMsg(el.battleMsg, 'Not started: rondbg did not answer (' + (err && err.message || err) + ')', 'err');
    } finally {
      B.busy = false; el.battleStart.disabled = false;
    }
  });

  // ---- New Conquer the World campaign: the nation, from the game's own list ----------------------
  // (rondbg reads the names the game wrote, so a mod's nations appear; Random first, then A to Z)
  const NATION_KEY = 'rondbg.ctwNation';
  let ctwNation = stored(NATION_KEY) || 'Americans', nations = null, ctwBusy = false;
  async function loadNations() {
    if (nations) return nations;
    try {
      const d = await getJson('api/ctw-nations');
      if (d && Array.isArray(d.nations) && d.nations.length) nations = d.nations;
    } catch (_) { /* below */ }
    return nations || ['Random', 'Americans'];
  }
  async function openCtw() {
    openDialog(el.ctwDlg);
    dlgMsg(el.ctwMsg, runningNote());
    const list = await loadNations();
    if (!list.includes(ctwNation)) ctwNation = list.includes('Americans') ? 'Americans' : list[0];
    el.ctwNation.replaceChildren(...list.map((n) => option(n, n, n === ctwNation)));
    el.ctwNation.focus();
  }
  el.ctwNation.addEventListener('change', () => { ctwNation = el.ctwNation.value; });
  el.ctwCancel.addEventListener('click', () => closeDialog(el.ctwDlg));
  el.ctwForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (ctwBusy) return;
    ctwBusy = true; el.ctwStart.disabled = true;
    dlgMsg(el.ctwMsg, 'Starting…');
    try {
      const r = await post('api/ctw', {headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({nation: ctwNation})}, 15000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
      if (d.error) { dlgMsg(el.ctwMsg, 'Not started: ' + d.error, 'err'); return; }
      store(NATION_KEY, ctwNation);
      closeDialog(el.ctwDlg);
      say('Starting a new Conquer the World campaign as ' + (ctwNation === 'Random' ? 'a random nation'
        : 'the ' + ctwNation) + '. It takes about 12 s; the agent has been told.', 'busy');
    } catch (err) {
      dlgMsg(el.ctwMsg, 'Not started: rondbg did not answer (' + (err && err.message || err) + ')', 'err');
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

  // ---- play controls on the picture: pause / play and the game speed (solo matches only) ---------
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
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
      if (d.error) say('Not done: ' + d.error, 'err');
      else if (S.game) {
        S.game = Object.assign({}, S.game, {paused: d.paused, speed: isNum(d.speed) ? d.speed : S.game.speed});
        if (el.shotmsg.dataset.kind === 'err') say('', '');
      }
    } catch (e) {
      say('Not done: rondbg did not answer (' + (e && e.message || e) + ')', 'err');
    } finally {
      ctlBusy = false; renderTransport();
    }
  }
  el.play.addEventListener('click', () => control('toggle'));
  el.slower.addEventListener('click', () => control('slower'));
  el.faster.addEventListener('click', () => control('faster'));

  // ---- Talk to Agent -------------------------------------------------------------------------
  let talkBusy = false;
  function fitTalk() {
    el.talkText.style.height = 'auto';
    el.talkText.style.height = Math.min(el.talkText.scrollHeight + 2, 120) + 'px';
    el.talkSend.disabled = talkBusy || !el.talkText.value.trim();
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
    const text = el.talkText.value.trim();
    if (!text || talkBusy) return;
    talkBusy = true; fitTalk();
    try {
      const r = await post('api/say', {headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text})}, 8000);
      let d = null;
      try { d = await r.json(); } catch (_) { d = {error: 'the server answered ' + r.status}; }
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

  // ---- ticker: staleness and late first frames --------------------------------------------
  setInterval(() => {
    if (!S.hasFrame && S.streamOn && el.pic.naturalWidth > 0) S.hasFrame = true;
    renderLink();
    renderPicState();
  }, 500);

  syncTheater();
  syncFullscreenUI();
  renderStatus();
  renderPicState();
  connect();
  battleCatalog().catch(() => { /* the speed names stay English until the setup window loads them */ });
})();
