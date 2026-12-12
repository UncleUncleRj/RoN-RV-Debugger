// RoN-RV-Debugger window: the setup screens (docs/design.md section 7), shown on the first run and again from Settings.
// They run before the engine, in five steps: the game, the warm-up, Claude Code, the workspace, done. Each step
// shows what it found and what it will change; nothing touches the game folder. The host does the work
// (/host/setup and its actions; progress comes as setup events), and the Claude Code installer
// runs in the agent pane beside the steps.
import {request, why} from './api.js';

const FOUND_BY = {
  argument: 'the folder you chose', RON_DIR: 'the RON_DIR setting', 'steam-default': 'Steam\u2019s default folder',
  'steam-library': 'one of Steam\u2019s library folders', none: 'nothing',
};
const CLAUDE_FOUND_BY = {
  setting: 'the path in Settings', path: 'on PATH', 'local-bin': 'in .local\\bin', winget: 'a WinGet link',
  npm: 'npm\u2019s folder',
};
const WARM_STEPS = {symbols: 'the symbol map', types: 'the type database'};

export function startSetup({onFinished, onCancel}) {
  const $ = (id) => document.getElementById(id);
  const el = {
    setup: $('setup'), lede: $('setupLede'), cancel: $('setupCancel'),
    game: $('stepGame'), gameBody: $('stepGameBody'), warm: $('stepWarm'), warmBody: $('stepWarmBody'),
    claude: $('stepClaude'), claudeBody: $('stepClaudeBody'), ws: $('stepWorkspace'), wsBody: $('stepWorkspaceBody'),
    done: $('stepDone'), doneBody: $('stepDoneBody'),
  };
  // the setup screen's state: data is what the host reported (/host/setup answers and setup events, per step);
  // busy names the step at work; msg holds each step's message line; gameDir and wsDir are what the person typed
  // in the folder boxes; askEnd is the host's question when Done would end a running game (another game folder)
  const setupState = {
    data: {game: null, warm: {state: 'idle', step: null}, claude: null, workspace: {dir: null, state: 'missing'},
      done: false},
    busy: null, rerun: false, msg: {}, installing: false, picking: false, gameDir: '', wsDir: '', askEnd: null,
  };
  let markReady;
  const ready = new Promise((ok) => { markReady = ok; });

  // a new element: h(tag, class or null, text or nothing)
  function h(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function button(id, label, cls, onClick, disabled) {
    const b = h('button', 'btn ' + (cls || 'btn-quiet'), label);
    b.type = 'button';
    if (id) b.id = id;
    b.disabled = !!disabled;
    b.addEventListener('click', onClick);
    return b;
  }
  function facts(rows) {
    const dl = h('dl', 'step-facts');
    for (const [label, value] of rows) {
      dl.append(h('dt', null, label));
      const dd = h('dd');
      if (Array.isArray(value)) dd.append(...value); else dd.append(value);
      dl.append(dd);
    }
    return dl;
  }
  const ok = (text) => h('span', 'mark-ok', text);
  const bad = (text) => h('span', 'mark-bad', text);
  const info = (text) => h('span', 'mark-info', text);
  const path = (p) => h('code', 'path', p || '–');
  function msgLine(key) {
    const m = setupState.msg[key];
    if (!m) return null;
    const p = h('p', 'step-msg', m.text);
    if (m.kind) p.dataset.kind = m.kind;
    return p;
  }
  function folderRow(inputId, value, placeholder, label, onUse, disabled, browse) {
    const row = h('div', 'folder-row');
    const inp = h('input', 'rule-v');
    inp.id = inputId;
    inp.type = 'text';
    inp.spellcheck = false;
    inp.placeholder = placeholder;
    inp.value = value;
    inp.setAttribute('aria-label', placeholder);
    inp.addEventListener('input', () => {
      if (inputId === 'setupGameDir') setupState.gameDir = inp.value; else setupState.wsDir = inp.value;
    });
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); onUse(); } });
    row.append(inp);
    // The Windows folder window exists only in the program's own window, not in a browser (--browser).
    if (browse && document.documentElement.dataset.mode !== 'browser') {
      row.append(button(browse.id, 'Browse…', 'btn-quiet btn-small', () => pickFolder(browse),
        disabled || setupState.picking));
    }
    row.append(button(null, label, 'btn-quiet btn-small', onUse, disabled));
    return row;
  }
  // Opens the folder window (POST /host/pick-folder) at the typed folder or the current one; the choice fills the field.
  async function pickFolder({key, title, current}) {
    setupState.picking = true;
    setupState.msg[key] = null;
    render();
    try {
      const r = await request('POST', '/host/pick-folder', {title, start: current() || null}, 30 * 60000);
      if (!r.ok) throw new Error(why(r));
      const picked = r.data && r.data.path;
      if (picked) {
        if (key === 'game') setupState.gameDir = picked; else setupState.wsDir = picked;
      }
    } catch (e) {
      setupState.msg[key] = {text: 'The folder window did not open: ' + e.message, kind: 'err'};
    } finally {
      setupState.picking = false;
      render();
    }
  }

  // ---- the steps -------------------------------------------------------------------------------------------
  const gameOk = () => !!(setupState.data.game && setupState.data.game.ok);
  const wsOk = () => !!(setupState.data.workspace && setupState.data.workspace.state === 'ok');

  function renderGame() {
    const g = setupState.data.game, body = [];
    let state;
    if (setupState.busy === 'game' || (!g && !setupState.msg.game)) {
      state = 'running';
      body.push(h('p', null, 'Looking for Rise of Nations: Extended Edition and checking it…'));
    } else if (!g) {
      state = 'problem';
      body.push(h('p', null, 'The game has not been checked.'));
    } else {
      state = g.ok ? 'done' : 'problem';
      const exe = g.exe || {};
      const variant = !exe.present ? bad('riseofnations.exe is missing')
        : exe.variant === 'stock' ? ok('The stock Extended Edition')
        : exe.variant === 'stock+4gb' ? ok('The stock Extended Edition, with the 4 GB flag')
        : bad('Not supported: a patched exe or another build');
      const sbl = g.sbl || {};
      const missing = Object.keys(sbl).filter((k) => !sbl[k]);
      const rows = [
        ['Folder', [path(g.game_dir), info(g.found_by && FOUND_BY[g.found_by] ? '  found through ' + FOUND_BY[g.found_by] : '')]],
        ['The game', variant],
        ['Symbols', missing.length ? bad('Missing in sbl: ' + missing.join(', '))
          : ok('rise_z.map, rise.pdb and d3dgl.map are in sbl')],
        ['Settings', g.rise2_ini ? ok('rise2.ini found') : bad('rise2.ini is missing: start the game once')],
        ['RON Revived', g.revived ? info('Version ' + (g.revived.version || '?') + (g.revived.play_button
          ? '. Its PLAY button is on; the debugger presses it for you.' : '. Its PLAY button is off.'))
          : info('Not installed')],
        ['Plugin loader', g.loader ? info('Version ' + (g.loader.version || '?')) : info('Not installed')],
      ];
      body.push(facts(rows));
      if (Array.isArray(g.problems) && g.problems.length) {
        const ul = h('ul', 'problems');
        for (const p of g.problems) {
          const li = h('li', 'problem', p.text || p.code);
          li.dataset.code = p.code || '';
          ul.append(li);
        }
        body.push(ul);
      }
      body.push(h('p', 'step-note', 'Before each game, RoN-RV-Debugger backs up the game\u2019s settings (rise2.ini, ' +
        'autostart.ini, rise.ini' + (g.user_dir ? ' in ' + g.user_dir : '') + ') and puts them back after it. It ' +
        'never writes into the game folder.'));
    }
    const actions = h('div', 'step-actions');
    actions.append(button('setupRecheck', 'Check again', 'btn-quiet btn-small', () => checkGame(null),
      setupState.busy === 'game'));
    body.push(actions);
    body.push(folderRow('setupGameDir', setupState.gameDir, 'Another game folder, for example D:\\Games\\Rise of Nations',
      'Check this folder', () => { if (setupState.gameDir.trim()) checkGame(setupState.gameDir.trim()); },
      setupState.busy === 'game',
      {id: 'setupGameBrowse', key: 'game', title: 'Choose the Rise of Nations folder',
        current: () => setupState.gameDir.trim() || (g && g.game_dir) || ''}));
    const m = msgLine('game');
    if (m) body.push(m);
    return {state, body};
  }

  function renderWarm() {
    const w = setupState.data.warm || {state: 'idle'}, body = [];
    let state;
    body.push(h('p', null, 'Reads the game\u2019s symbols once and keeps them, so every game starts quickly. ' +
      'About 10 seconds; it writes only into RoN-RV-Debugger\u2019s own folder.'));
    const actions = h('div', 'step-actions');
    if (w.state === 'running' || setupState.busy === 'warm') {
      state = 'running';
      actions.append(h('span', 'progress', 'Building ' + (WARM_STEPS[w.step] || 'the caches') + '…'));
    } else if (w.state === 'done') {
      state = 'done';
      actions.append(ok('Built.'));
    } else if (w.state === 'failed') {
      state = 'problem';
      actions.append(bad('Not built' + (w.error ? ': ' + w.error : '.')));
      actions.append(button('setupWarm', 'Try again', 'btn-go btn-small', warm, !gameOk()));
    } else {
      state = gameOk() ? 'todo' : 'waiting';
      actions.append(button('setupWarm', 'Build the caches', 'btn-go btn-small', warm, !gameOk()));
      if (!gameOk()) actions.append(info('The game check has to pass first.'));
    }
    body.push(actions);
    const m = msgLine('warm');
    if (m) body.push(m);
    return {state, body};
  }

  function renderClaude() {
    const c = setupState.data.claude, body = [];
    let state;
    const actions = h('div', 'step-actions');
    if (setupState.installing) {
      state = 'running';
      body.push(h('p', null, 'Anthropic\u2019s installer is running in the panel on the right.'));
      actions.append(h('span', 'progress', 'Installing Claude Code…'));
    } else if (c && c.path) {
      state = 'done';
      body.push(facts([['Found', [ok('Claude Code ' + (c.version || '')), info(c.foundBy && CLAUDE_FOUND_BY[c.foundBy]
        ? '  ' + CLAUDE_FOUND_BY[c.foundBy] : '')]], ['Path', path(c.path)]]));
      actions.append(button('setupDetect', 'Look again', 'btn-quiet btn-small', detect, setupState.busy === 'claude'));
    } else {
      state = 'todo';
      body.push(h('p', null, 'Claude Code isn\u2019t on this PC. Install runs Anthropic\u2019s official installer ' +
        '(irm https://claude.ai/install.ps1 | iex) in the panel on the right, then looks again.'));
      actions.append(button('setupInstall', 'Install Claude Code', 'btn-go btn-small', install,
        setupState.busy === 'claude'));
      actions.append(button('setupDetect', 'Look again', 'btn-quiet btn-small', detect, setupState.busy === 'claude'));
    }
    body.push(actions);
    body.push(h('p', 'step-note', 'You sign in to Claude Code in that panel the first time the agent starts, with your ' +
      'Claude plan or a Console account; RoN-RV-Debugger never sees the login. Git for Windows is optional: ' +
      'without it Claude Code uses PowerShell.'));
    const m = msgLine('claude');
    if (m) body.push(m);
    return {state, body};
  }

  function renderWorkspace() {
    const w = setupState.data.workspace || {state: 'missing'}, body = [];
    let state;
    body.push(h('p', null, 'The agent\u2019s own folder: its instructions, play notes and skills, and the bug ' +
      'reports it writes. Updates never overwrite what you or the agent added there.'));
    const rows = [['Folder', path(w.dir)]];
    const actions = h('div', 'step-actions');
    if (setupState.busy === 'workspace') {
      state = 'running';
      actions.append(h('span', 'progress', 'Writing the workspace…'));
    } else if (w.state === 'ok') {
      state = 'done';
      rows.push(['State', ok('Up to date')]);
    } else if (w.state === 'outdated') {
      state = 'todo';
      rows.push(['State', info('From an older version. Updating keeps your notes and reports.')]);
      actions.append(button('setupWorkspace', 'Update the workspace', 'btn-go btn-small', () => writeWorkspace(null)));
    } else {
      state = 'todo';
      rows.push(['State', info('Not written yet')]);
      actions.append(button('setupWorkspace', 'Write the workspace', 'btn-go btn-small', () => writeWorkspace(null)));
    }
    body.push(facts(rows));
    if (actions.childElementCount) body.push(actions);
    body.push(folderRow('setupWsDir', setupState.wsDir, 'Another folder for the workspace', 'Use this folder',
      () => { if (setupState.wsDir.trim()) writeWorkspace(setupState.wsDir.trim()); }, setupState.busy === 'workspace',
      {id: 'setupWsBrowse', key: 'workspace', title: 'Choose a folder for the agent’s workspace',
        current: () => setupState.wsDir.trim() || w.dir || ''}));
    const m = msgLine('workspace');
    if (m) body.push(m);
    return {state, body};
  }

  function renderDone() {
    const body = [];
    const can = gameOk() && wsOk() && !setupState.busy && !setupState.installing;
    body.push(h('p', null, 'The window opens with the game viewer, Claude Code in the panel under it, and Talk to Agent beside it; ' +
      'its Guide shows what each part is for. The first time you ' +
      'start the agent, Claude Code asks whether you trust the workspace folder: choose \u201c1. Yes, I trust this ' +
      'folder\u201d, because its marker starts on \u201cNo, exit\u201d. Then sign in if it asks.'));
    if (can && (setupState.data.warm || {}).state !== 'done') {
      body.push(h('p', 'step-note', 'The caches are not built yet: the first game start builds them instead ' +
        '(about 10 seconds).'));
    }
    const actions = h('div', 'step-actions');
    if (setupState.askEnd) {
      // the new game folder restarts the engine, and the engine's stop ends the game: the person decides
      const ask = h('p', 'step-ask', setupState.askEnd + ' Ending it puts the game\u2019s settings back first.');
      ask.setAttribute('role', 'alert');
      body.push(ask);
      actions.append(button('setupEndGame', 'End the game and finish', 'btn-danger', () => finish(true), !!setupState.busy),
        button('setupKeepGame', 'Keep playing', 'btn-quiet', () => { setupState.askEnd = null; render(); },
          !!setupState.busy));
    } else {
      actions.append(button('setupFinish', setupState.rerun ? 'Done' : 'Open RoN-RV-Debugger', 'btn-go', () => finish(false),
        !can));
      if (!can && !setupState.busy) actions.append(info(!gameOk() ? 'The game check has to pass first.'
        : !wsOk() ? 'The workspace has to be written first.' : ''));
    }
    body.push(actions);
    const m = msgLine('done');
    if (m) body.push(m);
    return {state: can ? 'todo' : 'waiting', body};
  }

  function render() {
    const keep = document.activeElement && document.activeElement.id;
    for (const [li, bodyEl, fn] of [[el.game, el.gameBody, renderGame], [el.warm, el.warmBody, renderWarm],
      [el.claude, el.claudeBody, renderClaude], [el.ws, el.wsBody, renderWorkspace], [el.done, el.doneBody, renderDone]]) {
      const {state, body} = fn();
      li.dataset.state = state;
      bodyEl.replaceChildren(...body.filter(Boolean));
    }
    if (keep) {
      const again = document.getElementById(keep);
      if (again && again !== document.activeElement && !again.disabled) again.focus();
    }
    el.cancel.hidden = !setupState.rerun;
    el.lede.textContent = setupState.rerun
      ? 'Check the game and the folders again. Done saves them and starts the engine again with them; it asks first before that ends a running game.'
      : 'Five steps before the first game. Nothing here writes into the game folder.';
  }

  // ---- actions ---------------------------------------------------------------------------------------------
  async function act(key, fn) {
    setupState.busy = key;
    setupState.msg[key] = null;
    render();
    try {
      await fn();
    } catch (e) {
      setupState.msg[key] = {text: (e && e.message) || String(e), kind: 'err'};
    } finally {
      if (setupState.busy === key) setupState.busy = null;
      render();
    }
  }
  function checkGame(dir) {
    return act('game', async () => {
      const r = await request('POST', '/host/setup/game', {dir}, 60000);
      if (!r.ok || !r.data) throw new Error('The check did not run: ' + why(r));
      setupState.data.game = r.data;
      if (dir) setupState.gameDir = '';
    });
  }
  function warm() {
    return act('warm', async () => {
      const r = await request('POST', '/host/setup/warm', {}, 20000);
      if (!r.ok) throw new Error('Not started: ' + why(r));
      setupState.data.warm = {state: 'running', step: null};
    });
  }
  function install() {
    return act('claude', async () => {
      const r = await request('POST', '/host/setup/claude', {action: 'install'}, 20000);
      if (!r.ok) throw new Error('The installer did not start: ' + why(r));
      setupState.installing = true;
    });
  }
  function detect() {
    return act('claude', async () => {
      const r = await request('POST', '/host/setup/claude', {action: 'detect'}, 30000);
      if (!r.ok) throw new Error('Not checked: ' + why(r));
      setupState.data.claude = r.data && r.data.path ? r.data : null;
      if (!setupState.data.claude) setupState.msg.claude = {text: 'Claude Code is still not found.', kind: 'err'};
    });
  }
  function writeWorkspace(dir) {
    return act('workspace', async () => {
      const r = await request('POST', '/host/setup/workspace', {dir}, 60000);
      if (!r.ok || !r.data) throw new Error('Not written: ' + why(r));
      setupState.data.workspace = r.data;
      if (dir) setupState.wsDir = '';
    });
  }
  function finish(endGame) {
    return act('done', async () => {
      const r = await request('POST', '/host/setup/finish', endGame ? {end_game: true} : {}, 30000);
      setupState.askEnd = null;
      if (r.status === 409 && r.data && r.data.game_running) {
        setupState.askEnd = r.data.error;               // nothing saved yet: ask, then Done again with end_game
        return;
      }
      if (!r.ok) throw new Error('Not finished: ' + why(r));
      setupState.data.done = true;
      onFinished();
    });
  }
  el.cancel.addEventListener('click', () => onCancel());

  async function load() {
    try {
      const r = await request('GET', '/host/setup', undefined, 15000);
      if (r.ok && r.data) Object.assign(setupState.data, r.data);
      else setupState.msg.game = {text: 'The setup state did not load: ' + why(r), kind: 'err'};
    } catch (e) {
      setupState.msg.game = {text: 'The setup state did not load: ' + e.message, kind: 'err'};
    }
    render();
    if (!setupState.data.game) await checkGame(null);     // the first look runs by itself
  }

  return {
    ready,
    async show(rerun) {
      setupState.rerun = !!rerun;
      el.setup.hidden = false;
      render();
      await load();
      markReady();
    },
    hide() { el.setup.hidden = true; },
    // host events {"type":"setup", ...}: the keys they carry replace the step's state
    onEvent(evt) {
      for (const k of ['game', 'warm', 'claude', 'workspace', 'done']) if (k in evt) setupState.data[k] = evt[k];
      if ('claude' in evt && evt.claude && evt.claude.path) setupState.installing = false;
      if (!el.setup.hidden) render();
    },
    // the agent pane's session: the installer ends there
    onAgentState(s) {
      if (!s || s.kind !== 'installer') return;
      const active = s.state === 'starting' || s.state === 'running';
      if (setupState.installing !== active) {
        setupState.installing = active;
        if (!el.setup.hidden) render();
      }
    },
    onClaude(c) {
      setupState.data.claude = c && c.path ? c : setupState.data.claude;
      setupState.installing = false;
      if (!el.setup.hidden) render();
    },
  };
}
