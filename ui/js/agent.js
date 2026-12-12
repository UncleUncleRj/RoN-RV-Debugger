// RoN-RV-Debugger window: the panel under the game viewer, as VS Code's panel sits under its editor. Its
// Claude Code tab is the person's own Claude Code, which runs on the host in a ConPTY: its terminal (xterm.js
// over the host's terminal WebSocket /host/term), the session's state, and the buttons that start, resume,
// restart and stop it, or install Claude Code. Its Game output tab is the game's debug output and pop-ups
// (viewer-core/output-feed.js fills it). The panel collapses to its tabs, resizes from its top edge, maximizes
// over the game column, and Ctrl+` opens it on Claude Code (or collapses it from there). In setup it stands on
// the right, where the installer runs.
// The panel starts collapsed at every program start; within a run it stays as the person leaves it. A running
// session is never fully hidden: the collapsed panel keeps the state (working, waiting for you, idle). When
// Claude Code waits for the person (its Notification hook tells the engine, which sends the wait on as an agent
// event), the panel does not open by itself: a honey marker on its tab strip stays until the wait ends or the
// person opens it. In theater mode and full screen a chip on the picture shows the state, and a wait brings up a
// banner that opens it.
import {prefs, request, why} from './api.js';

// the Notification kinds that wait for the person, and how the pane names them
const WAITS = {
  permission_prompt: 'Asks your permission',
  elicitation_dialog: 'Asks you a question',
  agent_needs_input: 'Waiting for you',
  idle_prompt: 'Waiting for your next message',
};
const FRESH_S = 60;           // an older agent event (replayed after a reconnect) opens nothing
const WORK_MS = 2500;         // output this recent means Claude Code is working
const ARM_MS = 4000;          // Restart and Stop wait this long for the second click
const FRESH_MS = 20000;       // a new session's trust hint shows this long unless the question is on the screen
const SCAN_MS = 180000;       // the screen is searched for the trust question this long after a start
const QUICK_END_MS = 60000;   // a session ending this soon, with no hook event, may have been told No
// what to choose at Claude Code's trust question (its marker starts on "No, exit")
const TRUST_CHOICE = 'choose “1. Yes, I trust this folder”';
const SIDE_MIN = 320;          // the agent's side (Talk to Agent and its actions) keeps this width
const GAME_MIN = 440;          // and the game column this one
const PANEL_MIN = 150;         // the open panel keeps this height
const PIC_MIN = 220;           // and leaves the picture this much above it, besides the Players strip
const WIDE_SIDE = 420;         // a window this much wider than its full-height picture (two seats of the Players
                               // strip) moves the players to the side
const SIDE_ROOM = 300;         // and only when the side keeps this height for Talk to Agent and its actions
const SIDE_FIT = 420;          // the most a tall window keeps for the side before the picture grows
// what each tab is for, in the panel's head
const ABOUT = {
  claude: 'Watch the agent work, answer its questions, or type to it directly.',
  output: "The game's own debug messages, and the pop-ups it showed.",
};

export function startAgent({initial, viewer, onClaude}) {
  const $ = (id) => document.getElementById(id);
  const el = {
    pane: $('agent-pane'), lamp: $('agentLamp'), state: $('agentState'), toggle: $('paneToggle'), body: $('paneBody'),
    term: $('term'), empty: $('paneEmpty'), output: $('output'), about: $('paneAbout'),
    tabClaude: $('tabClaude'), tabOutput: $('tabOutput'), max: $('paneMax'), sash: $('paneSash'), install: $('paneInstall'), setupNote: $('paneSetup'), msg: $('agentMsg'),
    start: $('agentStart'), resume: $('agentResume'), installBtn: $('agentInstall'), detect: $('agentDetect'),
    headStart: $('headStart'), headResume: $('headResume'), restart: $('agentRestart'), stop: $('agentStop'),
    chip: $('agentChip'), chipLamp: $('chipLamp'), chipText: $('chipText'),
    banner: $('agentBanner'), bannerTitle: $('agentBannerTitle'), bannerMsg: $('agentBannerMsg'),
    bannerOpen: $('agentBannerOpen'), trust: $('agentTrust'),
    usage: $('agentUsage'), usageModel: $('agentModel'), usageTokens: $('agentTokens'),
    splitter: $('splitter'), desk: $('desk'), players: $('players'), game: $('game'), side: $('side'),
  };
  // the pane's state: s is the host's session record (state, pid, exitCode, kind, claude), wait the person's open
  // wait, armed the running timer of each two-click button after its first click (0: not armed)
  const paneState = {
    s: normal(initial), wait: null, lastOut: 0, output: false, needInstall: false, busy: false, inSetup: false,
    ws: null, wsTimer: 0, armed: {restart: 0, stop: 0},
    // a new session: began (ms), fresh (the trust hint shows), trustAsk (the question is on the screen)
    began: 0, fresh: false, trustAsk: false, sawEvent: false, userStop: false, scanUntil: 0, freshTimer: 0,
  };
  let term = null, fit = null, gotHello;
  const helloSeen = new Promise((ok) => { gotHello = ok; });

  function normal(s) {
    const out = Object.assign({state: 'none', pid: null, exitCode: null, kind: null, claude: null}, s || {});
    delete out.type;
    return out;
  }
  function setMsg(text, kind) {
    el.msg.textContent = text || '';
    if (kind) el.msg.dataset.kind = kind; else delete el.msg.dataset.kind;
  }

  // ---- the terminal --------------------------------------------------------------------------------------
  const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  function theme() {
    const t = {
      background: cssVar('--term-bg'), foreground: cssVar('--term-fg'), cursor: cssVar('--term-cursor'),
      cursorAccent: cssVar('--term-bg'), selectionBackground: cssVar('--term-selection'),
      scrollbarSliderBackground: 'rgba(236, 227, 210, 0.16)',
      scrollbarSliderHoverBackground: 'rgba(236, 227, 210, 0.28)',
      scrollbarSliderActiveBackground: 'rgba(111, 179, 165, 0.5)',
    };
    for (const c of ['black', 'red', 'green', 'yellow', 'blue', 'magenta', 'cyan', 'white']) {
      t[c] = cssVar('--term-' + c);
      t['bright' + c[0].toUpperCase() + c.slice(1)] = cssVar('--term-bright-' + c);
    }
    return t;
  }
  // A terminal opened while its pane was collapsed or hidden (theater) stays at xterm's 80 x 24 until it is fitted.
  // The fit add-on proposes nothing while the pane has no size or xterm has not measured its cell size yet, which
  // can come a frame or more after the pane shows; so the fit is tried again every 50 ms (up to 3 s) until it
  // proposes a real size. (.pane-body clips a terminal that is still too wide meanwhile.)
  let fitQueued = 0, fitRetry = 0, fitTries = 0;
  function queueFit(again) {
    if (!again) { fitTries = 0; clearTimeout(fitRetry); fitRetry = 0; }
    if (fitQueued) return;
    fitQueued = requestAnimationFrame(() => {
      fitQueued = 0;
      if (!term || !fit) return;
      const r = el.term.getBoundingClientRect();
      if (r.width < 60 || r.height < 40) return;           // collapsed or hidden: fit when it shows again
      let dims = null;
      try { dims = fit.proposeDimensions(); } catch (_) { /* the renderer is not ready yet */ }
      if (!dims || !(dims.cols > 0) || !(dims.rows > 0)) {
        if (fitTries++ < 60) fitRetry = setTimeout(() => { fitRetry = 0; queueFit(true); }, 50);
        return;
      }
      if (dims.cols !== term.cols || dims.rows !== term.rows) {
        try { fit.fit(); } catch (_) { /* the renderer is not ready yet */ }
      }
    });
  }
  async function makeTerm() {
    if (typeof window.Terminal !== 'function') {
      setMsg('The terminal did not load. Close the window and open it again.', 'err');
      return;
    }
    try { await document.fonts.load('13px "JetBrains Mono"'); } catch (_) { /* the fallback font measures too */ }
    term = new window.Terminal({
      fontFamily: '"JetBrains Mono", "Cascadia Mono", Consolas, "Segoe UI Symbol", monospace',
      fontSize: 13, lineHeight: 1.15, cursorBlink: true, scrollback: 5000, theme: theme(),
    });
    if (window.FitAddon && window.FitAddon.FitAddon) {
      fit = new window.FitAddon.FitAddon();
      term.loadAddon(fit);
    }
    // Ctrl+C with text selected copies it, as Windows Terminal does; without a selection it reaches Claude Code
    term.attachCustomKeyEventHandler((e) => {
      if (e.type === 'keydown' && e.ctrlKey && !e.altKey && (e.key === 'c' || e.key === 'C') && term.hasSelection()) {
        if (navigator.clipboard) navigator.clipboard.writeText(term.getSelection()).catch(() => {});
        term.clearSelection();
        return false;
      }
      return true;
    });
    term.open(el.term);
    term.onData((data) => {
      send({type: 'input', data});
      let changed = false;
      if (paneState.wait) { paneState.wait = null; changed = true; }  // the person answered in the pane
      // any key ends the new-session hint; Enter answers the trust question (a scan finds it again if it stays)
      if (paneState.fresh) { paneState.fresh = false; changed = true; }
      if (paneState.trustAsk && /[\r12]/.test(data)) { paneState.trustAsk = false; changed = true; }
      if (changed) render();
    });
    term.onResize(({cols, rows}) => send({type: 'resize', cols, rows}));
    new ResizeObserver(() => queueFit()).observe(el.term);
    queueFit();
  }
  // the trust question is found on the terminal's screen while a session is new (no hook fires before it)
  const TRUST_RE = /trust this folder|trust the files in this folder|one you trust/i;
  let scanQueued = 0;
  function queueTrustScan() {
    if (scanQueued || !term || Date.now() > paneState.scanUntil) return;
    scanQueued = setTimeout(() => {
      scanQueued = 0;
      if (!term) return;
      const buf = term.buffer.active;
      let text = '';
      for (let y = buf.viewportY, end = Math.min(buf.length, buf.viewportY + term.rows); y < end; y++) {
        const line = buf.getLine(y);
        if (line) text += line.translateToString(true) + '\n';
      }
      const ask = TRUST_RE.test(text) && (paneState.s.state === 'running' || paneState.s.state === 'starting');
      if (ask === paneState.trustAsk) return;
      paneState.trustAsk = ask;
      render();
    }, 150);
  }

  // ---- the terminal WebSocket: hello, the scrollback as output, live output, exit; input and resize go back ---
  function connect() {
    clearTimeout(paneState.wsTimer);
    let ws;
    try {
      ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/host/term');
    } catch (_) {
      paneState.wsTimer = setTimeout(connect, 2000);
      return;
    }
    paneState.ws = ws;
    ws.onopen = () => { if (term) send({type: 'resize', cols: term.cols, rows: term.rows}); };
    ws.onmessage = (e) => {
      let m = null;
      try { m = JSON.parse(e.data); } catch (_) { return; }
      if (m && typeof m === 'object') onTermMessage(m);
    };
    ws.onclose = () => {
      if (paneState.ws === ws) paneState.ws = null;
      paneState.wsTimer = setTimeout(connect, 2000);
    };
  }
  function send(m) {
    if (paneState.ws && paneState.ws.readyState === WebSocket.OPEN) paneState.ws.send(JSON.stringify(m));
  }
  function onTermMessage(m) {
    if (m.type === 'hello') {
      if (term) term.reset();
      paneState.output = false;
      if (m.state) setState(m.state);
      gotHello();
    } else if (m.type === 'output') {
      if (typeof m.data !== 'string' || !m.data) return;
      if (term) term.write(m.data, queueTrustScan);
      paneState.output = true;
      paneState.lastOut = Date.now();
      // Claude Code at its prompt printing again means it took the next turn by itself (a Talk message)
      if (paneState.wait && paneState.wait.kind === 'idle_prompt' &&
          Date.now() - paneState.wait.at > 1500) paneState.wait = null;
      render();
    } else if (m.type === 'exit') {
      const who = paneState.s.kind === 'installer' ? 'The installer' : 'Claude Code';
      if (term) term.write('\r\n\x1b[2m[' + who + ' ended with code ' + m.code + ']\x1b[0m\r\n');
      setState(Object.assign({}, paneState.s, {state: 'exited', exitCode: m.code, pid: null}));
    }
  }

  // ---- state ---------------------------------------------------------------------------------------------
  const isActive = (s) => s.state === 'running' || s.state === 'starting';
  function setState(s) {
    const prev = paneState.s;
    paneState.s = normal(s);
    if (paneState.s.state !== 'running') paneState.wait = null;
    if (paneState.s.claude) paneState.needInstall = false;
    const installerEnded = prev.kind === 'installer' && isActive(prev) && paneState.s.state === 'exited';
    if (isActive(paneState.s) && paneState.s.kind !== 'installer' &&
        (!isActive(prev) || prev.kind === 'installer')) sessionBegan();
    if (!isActive(paneState.s) && isActive(prev) && prev.kind !== 'installer') sessionEnded();
    render();
    if (installerEnded) afterInstall();
  }
  // A new Claude Code session: its first question may be whether to trust the workspace, which no hook reports
  // and whose marker starts on "No, exit". The pane says what to choose, and in theater mode and full screen the
  // banner shows over the picture, until the person types, a hook event arrives, or 20 s pass without the question.
  function sessionBegan() {
    const born = Date.parse(paneState.s.startedAt || '');
    const age = Number.isFinite(born) ? Date.now() - born : 0;
    if (age > FRESH_MS) return;                       // a session that ran before this page loaded
    paneState.began = Date.now() - Math.max(0, age);
    paneState.userStop = false;
    paneState.fresh = true;
    paneState.sawEvent = false;
    paneState.trustAsk = false;
    paneState.scanUntil = paneState.began + SCAN_MS;
    clearTimeout(paneState.freshTimer);
    const settle = () => {
      if (!paneState.fresh) return;
      if (paneState.trustAsk) { paneState.freshTimer = setTimeout(settle, 1000); return; }
      paneState.fresh = false;
      render();
    };
    paneState.freshTimer = setTimeout(settle, FRESH_MS - Math.max(0, age));
    queueTrustScan();
  }
  function sessionEnded() {
    const quick = paneState.began && !paneState.sawEvent && Date.now() - paneState.began < QUICK_END_MS;
    clearTimeout(paneState.freshTimer);
    paneState.fresh = false;
    paneState.trustAsk = false;
    paneState.began = 0;
    if (quick && !paneState.userStop) {
      setMsg('Claude Code ended right after it started. If you answered No to the trust question, press Start ' +
        'and ' + TRUST_CHOICE + '.', 'err');
    }
  }
  function describe() {
    const s = paneState.s.state;
    const active = s === 'running' || s === 'starting';
    if (active && paneState.s.kind === 'installer') return {lamp: 'work', text: 'Installing Claude Code'};
    if (active && paneState.trustAsk) return {lamp: 'wait', text: 'Asks whether you trust this folder'};
    if (s === 'starting') return {lamp: 'work', text: 'Starting'};
    if (s === 'running') {
      if (paneState.wait) {
        return {lamp: 'wait', text: WAITS[paneState.wait.kind] || 'Waiting for you', title: paneState.wait.message};
      }
      if (paneState.fresh) return {lamp: 'work', text: 'Starting'};
      if (Date.now() - paneState.lastOut < WORK_MS) return {lamp: 'work', text: 'Working'};
      return {lamp: 'idle', text: 'Idle'};
    }
    if (paneState.needInstall) return {lamp: 'off', text: 'Not installed'};
    if (s === 'exited') {
      return {lamp: 'off', text: paneState.s.exitCode != null ? 'Ended, code ' + paneState.s.exitCode : 'Ended'};
    }
    return {lamp: 'off', text: 'Not started'};
  }
  function render() {
    const s = paneState.s.state;
    const active = s === 'running' || s === 'starting';
    const info = describe();
    el.lamp.dataset.kind = info.lamp;
    if (el.state.textContent !== info.text) el.state.textContent = info.text;
    el.state.title = info.title || '';
    el.pane.dataset.state = s;
    if (info.lamp === 'wait') el.pane.dataset.attention = '1'; else delete el.pane.dataset.attention;
    // the marker: a wait the person cannot see because the panel is collapsed (or hidden behind the picture)
    const flag = info.lamp === 'wait' && (!!el.pane.dataset.collapsed || viewer.isImmersive());
    if (flag) el.pane.dataset.flag = '1'; else delete el.pane.dataset.flag;
    el.toggle.title = el.pane.dataset.collapsed
      ? (flag ? 'Claude Code needs you: open the panel (Ctrl+`)' : 'Open the panel (Ctrl+`)')
      : 'Collapse the panel (Ctrl+`)';
    // during the setup the agent cannot start yet (no workspace, no engine): the pane waits for the installer
    const showSetup = paneState.inSetup && !active && !paneState.output;
    const showInstall = !showSetup && paneState.needInstall && !active;
    const showEmpty = !showSetup && !showInstall && s === 'none' && !paneState.output;
    el.setupNote.hidden = !showSetup;
    el.install.hidden = !showInstall;
    el.empty.hidden = !showEmpty;
    if (showSetup || showInstall || showEmpty) el.term.dataset.blank = '1'; else delete el.term.dataset.blank;
    const newSession = active && paneState.s.kind !== 'installer' && (paneState.fresh || paneState.trustAsk);
    el.trust.hidden = !newSession;
    if (paneState.trustAsk) el.trust.dataset.kind = 'ask'; else delete el.trust.dataset.kind;
    el.headStart.hidden = el.headResume.hidden = !(s === 'exited' && !showInstall && !paneState.inSetup);
    el.restart.hidden = !(active && paneState.s.kind !== 'installer');
    el.stop.hidden = !active;
    for (const b of [el.start, el.resume, el.headStart, el.headResume, el.installBtn, el.detect]) {
      b.disabled = paneState.busy;
    }
    el.restart.disabled = el.stop.disabled = paneState.busy || s === 'starting';
    for (const k of ['restart', 'stop']) {
      const b = el[k], on = !!paneState.armed[k];
      b.textContent = on ? 'Click again' : (k === 'restart' ? 'Restart' : 'Stop');
      if (on) b.dataset.armed = '1'; else delete b.dataset.armed;
    }
    renderImmersive(info);
  }
  // the chip and the banner on the picture, in theater mode and full screen
  function renderImmersive(info) {
    info = info || describe();
    const on = viewer.isImmersive();
    el.chip.hidden = !on;
    el.chipLamp.dataset.kind = info.lamp;
    el.chipText.textContent = 'Claude Code: ' + info.text.charAt(0).toLowerCase() + info.text.slice(1);
    el.chip.dataset.kind = info.lamp;
    // a wait from a hook, the trust question on the screen, or a session that has just started
    const active = paneState.s.state === 'running' || paneState.s.state === 'starting';
    const starting = active && paneState.s.kind !== 'installer' && paneState.fresh;
    let title = '', msg = '';
    if (paneState.wait) {
      title = 'Claude Code is waiting for you.';
      msg = paneState.wait.message || WAITS[paneState.wait.kind] || '';
    } else if (active && paneState.trustAsk) {
      title = 'Claude Code asks whether you trust this folder.';
      msg = TRUST_CHOICE.charAt(0).toUpperCase() + TRUST_CHOICE.slice(1) + ': its marker starts on “No, exit”.';
    } else if (starting) {
      title = 'Claude Code is starting.';
      msg = 'If it asks whether you trust this folder, ' + TRUST_CHOICE + '.';
    }
    el.banner.hidden = !(on && title);
    el.bannerTitle.textContent = title;
    el.bannerMsg.textContent = msg;
  }
  setInterval(() => { if (paneState.s.state === 'running' && !paneState.wait) render(); }, 1000);   // Working turns Idle

  // ---- the panel: collapse, tabs, maximize, Ctrl+` --------------------------------------------------------------
  // collapsed at every start; the person's choice holds for the rest of the run (not saved: the next start is
  // collapsed again)
  let keepCollapsed = true;
  function setCollapsed(on, save = true) {
    if (on && el.desk.dataset.panelMax) setMax(false);
    if (on) el.pane.dataset.collapsed = '1'; else delete el.pane.dataset.collapsed;
    el.toggle.setAttribute('aria-expanded', on ? 'false' : 'true');
    el.toggle.setAttribute('aria-label', on ? 'Open the panel' : 'Collapse the panel');
    if (save) keepCollapsed = on;
    queueDesk();
    queueFit();
    viewer.relayout();
    render();
  }
  el.toggle.addEventListener('click', () => setCollapsed(!el.pane.dataset.collapsed));
  function setTab(tab, save = true) {
    if (tab !== 'output') tab = 'claude';
    el.pane.dataset.tab = tab;
    for (const b of [el.tabClaude, el.tabOutput]) {
      const on = b.dataset.tab === tab;
      b.setAttribute('aria-selected', on ? 'true' : 'false');
      b.tabIndex = on ? 0 : -1;
    }
    el.body.hidden = tab !== 'claude';
    el.output.hidden = tab !== 'output';
    el.about.textContent = ABOUT[tab];
    if (save) prefs.set('panelTab', tab);
    queueFit();
  }
  // a tab opens a collapsed panel, as in VS Code; Claude Code's tab also takes the keyboard
  for (const b of [el.tabClaude, el.tabOutput]) {
    b.addEventListener('click', () => {
      setTab(b.dataset.tab);
      if (el.pane.dataset.collapsed) setCollapsed(false);
      if (b.dataset.tab === 'claude' && term && !el.term.dataset.blank) term.focus();
    });
  }
  el.tabClaude.parentElement.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') return;
    e.preventDefault();
    const next = el.pane.dataset.tab === 'claude' ? el.tabOutput : el.tabClaude;
    setTab(next.dataset.tab);
    next.focus();
  });
  function setMax(on) {
    if (on) el.desk.dataset.panelMax = '1'; else delete el.desk.dataset.panelMax;
    el.max.setAttribute('aria-pressed', on ? 'true' : 'false');
    el.max.title = el.max.ariaLabel = on ? 'Restore the panel' : 'Maximize the panel';
    if (on && el.pane.dataset.collapsed) setCollapsed(false);
    queueDesk();
    queueFit();
    viewer.relayout();
  }
  el.max.addEventListener('click', () => setMax(!el.desk.dataset.panelMax));
  // the person asks for Claude Code (Start, Install, Ctrl+`, the chip or the banner): the panel opens on its tab
  function reveal() {
    if (el.pane.dataset.tab !== 'claude') setTab('claude');
    if (el.pane.dataset.collapsed) setCollapsed(false);
  }
  // the keyboard goes to Claude Code, or, with no session on the screen, to the panel's first button (Start)
  function focusClaude() {
    if (term && !el.term.dataset.blank) { term.focus(); return; }
    const b = [...el.body.querySelectorAll('.pane-empty:not([hidden]) button')].find((x) => !x.disabled);
    if (b) b.focus();
  }
  async function openPane() {
    await viewer.leaveImmersive();
    reveal();
    focusClaude();
  }
  // Ctrl+` as in VS Code: open the panel on Claude Code and give it the keyboard (the terminal, or Start when no
  // session runs); pressed again while the keyboard is in the panel, collapse it. The keys never reach the
  // terminal (this listener runs first, in the capture phase).
  window.addEventListener('keydown', (e) => {
    if (e.code !== 'Backquote' || !e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    e.stopPropagation();
    if (document.querySelector('dialog[open]')) return;
    const inPanel = el.pane.contains(document.activeElement);
    if (!paneState.inSetup && inPanel && !el.pane.dataset.collapsed && el.pane.dataset.tab === 'claude' &&
        !viewer.isImmersive()) {
      setCollapsed(true);
      document.activeElement.blur();
      return;
    }
    if (viewer.isImmersive()) { openPane(); return; }
    reveal();
    focusClaude();
  }, true);
  el.chip.addEventListener('click', openPane);
  el.bannerOpen.addEventListener('click', openPane);
  // a wait for the person (an agent event from the engine): the marker on the collapsed panel, or the banner over
  // the picture
  function onAgentEvent(ev) {
    if (!ev) return;
    if (typeof ev.t === 'number' && Date.now() / 1000 - ev.t > FRESH_S) return;
    // a hook fired, so the workspace is trusted: the new-session hint has done its job
    if (paneState.began && typeof ev.t === 'number' && ev.t * 1000 >= paneState.began) {
      paneState.sawEvent = true;
      paneState.fresh = false;
      paneState.trustAsk = false;
      clearTimeout(paneState.freshTimer);
    }
    if (!WAITS[ev.kind]) { render(); return; }
    paneState.wait = {kind: ev.kind, message: String(ev.message || ''), at: Date.now()};
    render();
  }

  // ---- the session's model and tokens -------------------------------------------------------------------------
  // The engine reads the session's transcript (agentuse.py; the hooks name it) and sends the sum with each status:
  // every reply's input, output, cache reads and cache writes, the helper agents' included. Hidden until the first.
  const num = (n) => (Number(n) || 0).toLocaleString('en-US');
  function shortTokens(n) {
    n = Number(n) || 0;
    if (n < 1000) return String(n);
    if (n < 9950) return (n / 1000).toFixed(1) + 'k';
    if (n < 999500) return Math.round(n / 1000) + 'k';
    if (n < 9995000) return (n / 1e6).toFixed(2) + 'M';
    return (n / 1e6).toFixed(1) + 'M';
  }
  function setUsage(u) {
    if (!el.usage) return;
    if (!u || !(u.replies > 0)) { el.usage.hidden = true; return; }
    el.usageModel.textContent = u.model_name || '';
    el.usageModel.hidden = !u.model_name;
    el.usageTokens.textContent = shortTokens(u.total) + ' tokens';
    const since = u.since > 0
      ? ' since the program started at ' +
        new Date(u.since * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      : '';
    const lines = ['This Claude Code session' + since + (u.model_name ? ', on ' + u.model_name : ''),
      'Input: ' + num(u.input), 'Output: ' + num(u.output),
      'Cache reads: ' + num(u.cache_read), 'Cache writes: ' + num(u.cache_write)];
    const hp = u.helpers || {};
    if (hp.replies > 0) {
      lines.push('Helper agents: ' + num(hp.total) + ' tokens in ' + num(hp.replies) + ' replies' +
        (hp.models && hp.models.length ? ' (' + hp.models.join(', ') + ')' : ''));
    }
    lines.push('Total: ' + num(u.total) + ' tokens in ' + num(u.replies) + ' replies');
    el.usage.title = lines.join('\n');
    el.usage.hidden = false;
  }

  // ---- the desk fills the window ------------------------------------------------------------------------------
  // The picture is 16:9 and meets its column on every side: no bars beside it, no empty band under the players.
  // One pass shares the room. The open panel keeps the height the person chose (0: a share of the window). The
  // side then takes the width the picture cannot use: a wide window widens it, a tall one narrows it (down to a
  // quarter of the window, at least SIDE_MIN) so the picture grows. A width the person set with the splitter is a floor: the side never goes
  // narrower, and grows past it rather than leave bars. Height still left over goes to the open panel; with the
  // panel collapsed, the Players strip takes it (css/players.css). Both kept in the prefs: panelHeight, sideFloor.
  // A wide window (the side would keep WIDE_SIDE beside a picture as tall as the column) moves the Players strip
  // under Agent actions, so the picture takes the column's whole height; Talk to Agent stays where it is.
  const PANE_AR = 16 / 9;
  const NARROW = window.matchMedia('(max-width: 900px)');
  // the desk's own layout: not setup, the maximized panel, theater, full screen or the one-column page
  const deskFits = () => !paneState.inSetup && !el.desk.dataset.panelMax && !viewer.isImmersive() && !NARROW.matches;
  const defaultHeight = () => Math.round(Math.max(PANEL_MIN, el.desk.clientHeight * 0.4));
  const maxHeight = () => Math.max(PANEL_MIN, el.desk.clientHeight - PIC_MIN - viewer.rosterHeight());
  const maxWidth = () => Math.max(SIDE_MIN, el.desk.clientWidth - GAME_MIN - el.splitter.offsetWidth);
  let height = Number(prefs.get('panelHeight', 0)) || 0;   // 0: a share of the window
  let floor = Number(prefs.get('sideFloor', 0)) || 0;      // 0: the side fits the picture alone
  const lastDesk = {panel: 0, side: 0};                     // the panel height and side width the last pass set
  function layoutDesk() {
    const open = !el.pane.dataset.collapsed;
    const chosen = Math.round(Math.max(PANEL_MIN, Math.min(maxHeight(), height || defaultHeight())));
    const deskW = el.desk.clientWidth, deskH = el.desk.clientHeight, split = el.splitter.offsetWidth;
    const above = Math.max(0, deskH - (open ? chosen : el.pane.offsetHeight));   // the room above the panel
    const wideSide = deskW - split - Math.floor(above * PANE_AR);
    const wide = deskFits() && wideSide >= Math.max(WIDE_SIDE, floor) &&
      deskH >= viewer.rosterHeight() + SIDE_ROOM;
    if (wide !== (el.players.parentElement === el.side)) {
      if (wide) el.side.append(el.players); else el.game.append(el.players);
      if (wide) el.desk.dataset.wide = '1'; else delete el.desk.dataset.wide;
      viewer.relayout();
    }
    const roster = wide ? 0 : viewer.rosterHeight();
    // the width the picture takes with all the height between the panel and the players
    const picW = Math.floor(Math.max(0, above - roster) * PANE_AR);
    // fitting alone, the side keeps a quarter of the window (SIDE_MIN to SIDE_FIT): a few percent more picture is
    // not worth a cramped list of actions
    const least = floor || Math.max(SIDE_MIN, Math.min(SIDE_FIT, deskW * 0.25));
    const side = Math.round(Math.max(SIDE_MIN, Math.min(maxWidth(), Math.max(least, deskW - split - picW))));
    let panel = chosen;
    if (open && deskFits()) panel = Math.max(chosen, Math.floor(deskH - roster - (deskW - split - side) / PANE_AR));
    lastDesk.panel = panel; lastDesk.side = side;
    el.desk.style.setProperty('--panel-h', panel + 'px');
    el.desk.style.setProperty('--side-w', side + 'px');
    el.sash.setAttribute('aria-valuemin', String(PANEL_MIN));
    el.sash.setAttribute('aria-valuemax', String(Math.round(maxHeight())));
    el.sash.setAttribute('aria-valuenow', String(panel));
    el.splitter.setAttribute('aria-valuemin', String(SIDE_MIN));
    el.splitter.setAttribute('aria-valuemax', String(Math.round(maxWidth())));
    el.splitter.setAttribute('aria-valuenow', String(side));
  }
  let deskQueued = 0;
  function queueDesk() {
    if (deskQueued) return;
    deskQueued = requestAnimationFrame(() => { deskQueued = 0; layoutDesk(); });
  }
  function applyHeight(h, save) {
    if (h !== undefined) height = Math.round(h);
    layoutDesk();
    if (save) {
      if (height) height = Math.round(Math.max(PANEL_MIN, Math.min(maxHeight(), height)));
      prefs.set('panelHeight', height);
    }
  }
  function applyWidth(w, save) {
    if (w !== undefined) floor = w ? Math.round(Math.max(SIDE_MIN, Math.min(maxWidth(), w))) : 0;
    layoutDesk();
    if (save) prefs.set('sideFloor', floor);
  }

  // the panel's top edge: drag it, or focus it and use the arrow keys; a double click gives the window's share back
  el.sash.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    el.sash.setPointerCapture(e.pointerId);
    el.sash.dataset.drag = '1';
    const bottom = el.desk.getBoundingClientRect().bottom;
    const move = (ev) => applyHeight(bottom - ev.clientY, false);
    const up = () => {
      delete el.sash.dataset.drag;
      el.sash.removeEventListener('pointermove', move);
      el.sash.removeEventListener('pointerup', up);
      el.sash.removeEventListener('pointercancel', up);
      applyHeight(undefined, true);
    };
    el.sash.addEventListener('pointermove', move);
    el.sash.addEventListener('pointerup', up);
    el.sash.addEventListener('pointercancel', up);
  });
  el.sash.addEventListener('dblclick', () => applyHeight(0, true));
  el.sash.addEventListener('keydown', (e) => {
    const step = e.shiftKey ? 96 : 32;
    const now = lastDesk.panel || defaultHeight();
    let h = null;
    if (e.key === 'ArrowUp') h = now + step;            // the panel grows upwards
    else if (e.key === 'ArrowDown') h = now - step;
    else if (e.key === 'Home') h = maxHeight();
    else if (e.key === 'End') h = PANEL_MIN;
    else if (e.key === 'Enter') h = 0;
    if (h === null) return;
    e.preventDefault();
    applyHeight(h, true);
  });

  // the splitter between the game column and the side: drag it for a wider side (a floor; it widens by itself
  // in a wide window), or use the arrow keys; a double click or Enter goes back to fitting the picture
  el.splitter.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    el.splitter.setPointerCapture(e.pointerId);
    el.splitter.dataset.drag = '1';
    const right = el.desk.getBoundingClientRect().right;
    const move = (ev) => applyWidth(right - ev.clientX - el.splitter.offsetWidth / 2, false);
    const up = () => {
      delete el.splitter.dataset.drag;
      el.splitter.removeEventListener('pointermove', move);
      el.splitter.removeEventListener('pointerup', up);
      el.splitter.removeEventListener('pointercancel', up);
      applyWidth(undefined, true);
    };
    el.splitter.addEventListener('pointermove', move);
    el.splitter.addEventListener('pointerup', up);
    el.splitter.addEventListener('pointercancel', up);
  });
  el.splitter.addEventListener('dblclick', () => applyWidth(0, true));
  el.splitter.addEventListener('keydown', (e) => {
    const step = e.shiftKey ? 96 : 24;
    const now = lastDesk.side || SIDE_MIN;
    let w = null;
    if (e.key === 'ArrowLeft') w = now + step;          // the side grows to the left
    else if (e.key === 'ArrowRight') w = Math.max(SIDE_MIN, now - step);
    else if (e.key === 'Home') w = maxWidth();
    else if (e.key === 'End') w = SIDE_MIN;
    else if (e.key === 'Enter') w = 0;
    if (w === null) return;
    e.preventDefault();
    applyWidth(w, true);
  });
  const deskObserver = new ResizeObserver(queueDesk);
  deskObserver.observe(el.desk);
  deskObserver.observe(el.players);               // Hide and Show on the Players strip change the room
  NARROW.addEventListener('change', queueDesk);
  layoutDesk();

  // ---- start, resume, restart, stop, install ---------------------------------------------------------------
  async function start(resume, quiet) {
    if (paneState.busy) return;
    paneState.busy = true;
    setMsg('');
    render();
    try {
      const r = await request('POST', '/host/agent/start', {resume: !!resume}, 20000);
      if (r.status === 404 && r.data && r.data.install) {
        paneState.needInstall = true;
        setMsg('Claude Code is not installed on this PC. Install it here, or set its path in Settings.', 'err');
      } else if (!r.ok) {
        setMsg('Not started: ' + why(r), 'err');
      } else {
        paneState.needInstall = false;
        if (r.data && r.data.state) setState(r.data);
        if (!quiet) reveal();
      }
    } catch (e) {
      setMsg('Not started: ' + e.message, 'err');
    } finally {
      paneState.busy = false;
      render();
    }
  }
  async function stop() {
    paneState.userStop = true;
    const r = await request('POST', '/host/agent/stop', {}, 20000);
    if (!r.ok) throw new Error(why(r));
    if (r.data && r.data.state) setState(r.data);
  }
  function arm(k, then) {
    if (!paneState.armed[k]) {
      for (const o of Object.keys(paneState.armed)) { clearTimeout(paneState.armed[o]); paneState.armed[o] = 0; }
      paneState.armed[k] = setTimeout(() => { paneState.armed[k] = 0; render(); }, ARM_MS);
      render();
      return;
    }
    clearTimeout(paneState.armed[k]); paneState.armed[k] = 0;
    then();
  }
  el.restart.addEventListener('click', () => arm('restart', async () => {
    paneState.busy = true; render();
    try {
      await stop();
      for (let i = 0; i < 20 && (paneState.s.state === 'running' || paneState.s.state === 'starting'); i++) {
        await new Promise((ok) => setTimeout(ok, 250));
      }
    } catch (e) {
      setMsg('Not restarted: ' + e.message, 'err');
      paneState.busy = false; render();
      return;
    }
    paneState.busy = false;
    await start(false);
  }));
  el.stop.addEventListener('click', () => arm('stop', async () => {
    paneState.busy = true; render();
    try { await stop(); setMsg(''); } catch (e) { setMsg('Not stopped: ' + e.message, 'err'); }
    finally { paneState.busy = false; render(); }
  }));
  el.start.addEventListener('click', () => start(false));
  el.headStart.addEventListener('click', () => start(false));
  el.resume.addEventListener('click', () => start(true));
  el.headResume.addEventListener('click', () => start(true));
  async function install() {
    if (paneState.busy) return;
    paneState.busy = true; render();
    setMsg('Running Anthropic’s installer here…');
    try {
      const r = await request('POST', '/host/setup/claude', {action: 'install'}, 20000);
      if (!r.ok) setMsg('The installer did not start: ' + why(r), 'err');
      else reveal();
    } catch (e) {
      setMsg('The installer did not start: ' + e.message, 'err');
    } finally {
      paneState.busy = false; render();
    }
  }
  async function detect(quiet) {
    try {
      const r = await request('POST', '/host/setup/claude', {action: 'detect'}, 20000);
      const info = r.ok ? r.data : null;
      if (info && info.path) {
        paneState.needInstall = false;
        paneState.s.claude = {path: info.path, version: info.version};
        setMsg('Claude Code ' + (info.version || '') + ' is installed. Start the agent when you are ready.', 'ok');
      } else if (!quiet) {
        setMsg('Claude Code is still not found.', 'err');
      }
      if (onClaude) onClaude(info);
    } catch (e) {
      if (!quiet) setMsg('Not checked: ' + e.message, 'err');
    }
    render();
  }
  function afterInstall() {
    if (paneState.s.exitCode === 0) detect(false);
    else setMsg('The installer ended with code ' + paneState.s.exitCode + '. Its output is above.', 'err');
  }
  el.installBtn.addEventListener('click', install);
  el.detect.addEventListener('click', () => detect(false));

  setTab(prefs.get('panelTab', 'claude'), false);
  setCollapsed(true, false);
  applyHeight(undefined, false);
  render();
  makeTerm().then(connect);

  return {
    helloSeen,
    setState,
    onAgentEvent,
    setUsage,
    onLayout: () => { renderImmersive(); queueDesk(); queueFit(); },
    state: () => paneState.s,
    install,
    // app.js: the setup screen is shown (on) or the game is (off)
    // (in setup the panel stands on the right with Claude Code alone; back on the game it is as the person left it)
    setSetup: (on) => {
      paneState.inSetup = !!on;
      if (on) { setMax(false); setTab('claude', false); setCollapsed(false, false); }
      else { setTab(prefs.get('panelTab', 'claude'), false); setCollapsed(keepCollapsed, false); }
      queueDesk();
      render();
    },
    // a new game from the window starts the agent too when it isn't running (the setting is checked by app.js)
    startWithGame: () => {
      if ((paneState.s.state === 'none' || paneState.s.state === 'exited') &&
          !paneState.needInstall && !paneState.busy) start(false, true);
    },
  };
}
