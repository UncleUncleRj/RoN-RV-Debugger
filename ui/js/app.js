// RoN-RV-Debugger window: the wiring. It reads the host's state (/host/info, /host/settings, /host/prefs),
// shows the setup on the first run and the game otherwise, follows the host's events (engine, setup, agent,
// notice), shows the engine-failed banner, and starts the agent with a new game when Settings says so (never
// with a game the person plays themselves: You play keeps the agent's hands off).
// The page's own shortcuts (Space, -, =, T, F, M) live in viewer-core/shortcuts.js; Ctrl+` (the
// panel) in agent.js, and ? (the Guide, which shows by itself the first time the game screen opens) in guide.js.
// Opened by hand, the program first asks which model the agent uses (model-ask.js); a newer release shows in the
// header, to apply and restart or to open its page (update-notice.js).
// The page also runs in a browser without the program (mode "standalone", served by the engine for rondbg view): no
// setup, terminal, updates, mark keys or host events there, and the engine always runs when the page does.
import {prefs, request, hostEvents, openFolder, why} from './api.js';
import {startViewer} from './view.js';
import {startAgent} from './agent.js';
import {startSetup} from './setup.js';
import {startSettings} from './settings.js';
import {startGuide} from './guide.js';
import {startModelAsk} from './model-ask.js';
import {startUpdateNotice} from './update-notice.js';

const $ = (id) => document.getElementById(id);
// the page's mode from its <meta name="rvdbg-mode">; /host/info's mode replaces it once it answers
const modeMeta = document.querySelector('meta[name="rvdbg-mode"]');
document.documentElement.dataset.mode = (modeMeta && modeMeta.content) || 'window';

// waits for the promise, but settles after ms at the latest, so a slow part cannot hold the window back
function waitAtMost(promise, ms) {
  return Promise.race([promise, new Promise((ok) => setTimeout(ok, ms))]);
}

const isStandalone = () => document.documentElement.dataset.mode === 'standalone';

async function main() {
  const [infoR, settingsR] = await Promise.all([
    request('GET', '/host/info', undefined, 10000).catch((e) => ({ok: false, status: 0, data: {error: e.message}})),
    isStandalone() ? {ok: false, data: null}
      : request('GET', '/host/settings', undefined, 10000).catch(() => ({ok: false, data: null})),
    prefs.load(),
  ]);
  if (!infoR.ok || !infoR.data) {
    $('phTitle').textContent = 'The program did not answer';
    $('phSub').textContent = why(infoR) + '. Close RoN-RV-Debugger and open it again.';
    document.body.dataset.screen = 'main';
    document.body.dataset.ready = '1';
    return;
  }
  let info = infoR.data;
  let settings = settingsR.ok && settingsR.data ? settingsR.data : {};
  if (info.mode) document.documentElement.dataset.mode = info.mode;
  const standalone = isStandalone();

  let agent = null, setup = null;
  const viewer = startViewer({
    onAgentEvent: (ev) => { if (agent) agent.onAgentEvent(ev); },
    onAgentUsage: (u) => { if (agent) agent.setUsage(u); },
    // after a start: the agent comes too, when Settings says so and none runs, unless the person plays it
    // (and Please wait over the picture until the engine has the new game going)
    onGameStarting: (kind, player) => {
      viewer.holdWait(kind);
      if (player === 'you' || standalone) return;
      if (agent && settings.startAgentWithGame !== false) agent.startWithGame();
    },
    markKeys: !standalone,
    markKeyDefault: infoR.data && infoR.data.markKey,
    severeKeyDefault: infoR.data && infoR.data.severeKey,
    onLayout: () => { if (agent) agent.onLayout(); },
    isMainScreen: () => document.body.dataset.screen === 'main',
  });
  agent = startAgent({
    initial: info.agent,
    viewer,
    hasTerminal: !standalone,
    onClaude: (c) => { if (setup) setup.onClaude(c); },
  });

  const guide = startGuide({isMainScreen: () => document.body.dataset.screen === 'main'});
  const modelAsk = startModelAsk({getSettings: () => settings, setSettings: (s) => { settings = s; }});
  let askModel = !!info.askModel;
  // on the game screen: the model question first (once per start by hand), then the Guide's first showing
  const guideOnce = async () => {
    if (askModel && document.body.dataset.screen === 'main') {     // not over the first run's setup
      askModel = false;
      await modelAsk.ask();
    }
    requestAnimationFrame(() => requestAnimationFrame(guide.showOnce));
  };
  const updates = startUpdateNotice({say: (text, kind) => viewer.say(text, kind), relayout: () => viewer.relayout()});
  updates.show(info.update);

  // ---- the engine: the banner when it failed, the picture's stream while it runs ----------------------------
  const banner = $('engine-banner'), bannerErr = $('engineError'), restartBtn = $('engineRestart');
  function applyEngine(e) {
    const state = (e && e.state) || 'stopped';
    info = Object.assign({}, info, {engine: {state, error: e && e.error || null}});
    banner.hidden = state !== 'failed';
    if (state === 'failed') {
      bannerErr.textContent = e.error ? e.error.charAt(0).toUpperCase() + e.error.slice(1) + '.' : '';
      restartBtn.disabled = false;
      restartBtn.textContent = 'Restart engine';
    }
    viewer.setEngine(info.engine);
    viewer.relayout();
  }
  restartBtn.addEventListener('click', async () => {
    restartBtn.disabled = true;
    restartBtn.textContent = 'Restarting…';
    try {
      const r = await request('POST', '/host/engine/restart', {}, 15000);
      if (!r.ok) throw new Error(why(r));
    } catch (e) {
      restartBtn.disabled = false;
      restartBtn.textContent = 'Restart engine';
      bannerErr.textContent = 'The restart did not start: ' + e.message + '.';
    }
  });
  $('engineLogs').addEventListener('click', () => {
    openFolder('logs').catch((e) => { bannerErr.textContent = 'The logs did not open: ' + e.message + '.'; });
  });

  // ---- screens: the setup, or the game --------------------------------------------------------------------
  function showMain() {
    document.body.dataset.screen = 'main';
    setup.hide();
    agent.setSetup(false);
    viewer.relayout();
  }
  function showSetup(rerun) {
    document.body.dataset.screen = 'setup';
    agent.setSetup(true);
    return setup.show(rerun);
  }
  setup = startSetup({
    onFinished: async () => {
      settings = Object.assign({}, settings, {setupDone: true});
      const s = await request('GET', '/host/settings', undefined, 10000).catch(() => null);
      if (s && s.ok && s.data) settings = s.data;
      showMain();
      guideOnce();
    },
    onCancel: showMain,
  });
  const settingsUi = startSettings({
    getSettings: () => settings,
    setSettings: (s) => { settings = s; },
    info: () => info,
    viewer,
    openSetup: () => { showSetup(true); },
  });
  $('settingsBtn').addEventListener('click', () => settingsUi.open());
  $('reports').addEventListener('click', async () => {
    try {
      await openFolder('reports');
      viewer.say('Opened the reports folder in Explorer.', 'ok');
    } catch (e) {
      viewer.say('The reports folder did not open: ' + e.message, 'err');
    }
  });

  // ---- the host's events -----------------------------------------------------------------------------------
  // (a browser keeps six connections to one site: a tab without the program's events needs one less)
  if (!standalone) hostEvents((evt) => {
    if (evt.type === 'engine') applyEngine(evt);
    else if (evt.type === 'agent') { agent.setState(evt); setup.onAgentState(evt); }
    else if (evt.type === 'setup') setup.onEvent(evt);
    else if (evt.type === 'update') updates.show(evt);
    else if (evt.type === 'notice') {
      const text = evt.text || evt.message;
      if (text) viewer.say(text, evt.kind === 'err' ? 'err' : 'ok');
    }
  });

  applyEngine(info.engine);
  const gates = [waitAtMost(agent.helloSeen, 3000)];
  if (!info.setupDone) gates.push(waitAtMost(showSetup(false), 8000));
  else {
    showMain();
    if (info.engine && info.engine.state === 'running') gates.push(waitAtMost(viewer.firstStatus, 4000));
  }
  await Promise.all(gates);
  await waitAtMost(document.fonts.ready, 3000);
  requestAnimationFrame(() => { document.body.dataset.ready = '1'; });
  guideOnce();
}

main().catch((e) => {
  $('phTitle').textContent = 'The window did not start';
  $('phSub').textContent = String(e && e.message || e);
  document.body.dataset.ready = '1';
  throw e;
});
