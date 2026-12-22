// The behaviour checks of scenario ready (?scenario=ready of the fake backend), run once at 1600 px.
// Each check is [name, async (p, out) => ...]: p is the page (lib/edge.mjs Page), out the folder for pictures.
import {join} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {checkGuide, expect, fakeRevived, termFits, termSize, termText, visible} from '../lib/probes.mjs';

export default [
    ['RoN: Revived switch: no game, a flip saves at once; locked and hidden states', async (p, out) => {
      await p.waitFor(visible('#revived'), 'the RoN: Revived switch shown');
      expect(await p.eval("document.querySelector('#mods').contains(document.querySelector('#revived'))"),
        'the switch lives with the plugins pill, in the status row');
      expect(await p.visibility('#revived .rv-name') === 'visible', 'no game, no pill: the switch names itself');
      const alone = await p.eval("document.querySelector('#revived .rv-name').innerText");
      expect(alone === 'RoN: Revived 2026.12.08', 'alone it reads like the pill, the installed version included (got "' +
        alone + '")');
      expect((await p.eval("document.querySelector('#revived').title")).startsWith('RoN: Revived 2026.12.08 is on'),
        'the tooltip names the version');
      await p.shot(join(out, 'ready-1600-revived-alone.png'));
      expect(await p.eval("document.querySelector('#rvSwitch').getAttribute('aria-checked')") === 'true', 'on at first');
      await p.click('#rvSwitch');
      const c = await p.waitCall((x) => x.path === '/api/revived', 'POST /api/revived');
      expect(c.body.on === false && c.body.action === 'write' && !('goodbye' in c.body),
        'off, write, no goodbye (got ' + JSON.stringify(c.body) + ')');
      expect(!(await p.eval("document.querySelector('#rvDlg').open")), 'no popup without a game');
      await p.waitFor("document.querySelector('#revived').dataset.on === '0'", 'the switch shows Off');
      expect((await p.text('#shotmsg')).includes('RoN: Revived is off'), 'the message says off');
      expect(!(await p.eval("document.querySelector('#revived').dataset.pending")), 'nothing pending without a game');
      await p.shot(join(out, 'ready-1600-revived-off.png'));
      await p.eval(fakeRevived({available: false, reason: 'The plugin loader (shfolder.dll) is not installed'}));
      await p.waitFor("document.querySelector('#rvSwitch').disabled", 'the switch locked');
      expect((await p.eval("document.querySelector('#revived').title")).includes('shfolder.dll'), 'the reason as its title');
      await p.eval(fakeRevived({installed: false}));
      await p.waitFor("document.querySelector('#revived').hidden", 'the switch hidden when RoN: Revived is not installed');
      await p.eval(fakeRevived({installed: true, available: true, reason: null, on: true}));     // as it was
    }],
    ['with no session, Ctrl+` gives Start the keyboard, and pressed again collapses the panel', async (p) => {
      await p.blur();
      await p.chord('`', 2);
      await p.waitFor("document.activeElement && document.activeElement.id === 'agentStart'", 'Start focused');
      await p.chord('`', 2);
      await p.waitFor("!!document.querySelector('#agent-pane').dataset.collapsed", 'the panel collapsed');
      await p.chord('`', 2);
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed", 'the panel open again');
    }],
    ['the pane offers Start', async (p) => {
      expect(await p.visibility('#agentStart') === 'visible', 'Start agent is shown');
    }],
    ['Settings opens with the host settings', async (p, out) => {
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      expect(await p.eval("document.querySelector('#setStartAgent').checked"), 'start with every game is on');
      await p.shot(join(out, 'ready-1600-settings.png'));
      await p.click('#settingsCancel');
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings window closed');
    }],
    ['the switches: Play Wire | Hybrid | LMH on Hybrid, Matrix Vision on, and the pair named', async (p, out) => {
      expect(await p.visibility('#sightmode') === 'visible', 'the Matrix Vision switch is in the toolbar');
      expect((await p.text('#sightmode')).includes('Matrix Vision'), 'the switch names Matrix Vision');
      expect(await p.eval("document.querySelector('#smSwitch').getAttribute('aria-checked')") === 'true',
        'Matrix Vision is on (knob right) in a single-player window');
      // Play: three positions in the order Wire | Hybrid | LMH, Hybrid pressed
      const order = await p.eval("[...document.querySelectorAll('#playmode .seg-btn')].map((b) => b.dataset.mode).join()");
      expect(order === 'wire,hybrid,lmh', 'Play reads Wire | Hybrid | LMH (got ' + order + ')');
      expect(await p.eval("document.querySelector('#playmode .seg-btn[data-mode=\"hybrid\"]')" +
        ".getAttribute('aria-pressed')") === 'true', 'Hybrid is pressed in a single-player window');
      // every part of both switches names the pair, after its own text
      const now = 'The agent now gives orders, uses the mouse when it must; sees everything.';
      const tips = await p.eval("[...document.querySelectorAll('#playmode, #playmode button, #sightmode, #sightmode button')]" +
        ".map((b) => b.title)");
      expect(tips.length === 7 && tips.every((t) => t.includes(now)),
        'every part of the switches names the pair (got ' + JSON.stringify(tips) + ')');
      expect(tips[1].startsWith('Play-by-Wire: ') && tips[3].startsWith('Play-by-LMH ') &&
        tips[5].startsWith('Matrix Vision on: '), 'each part keeps its own text first');
      // Play is how the agent acts; what it knows is the Matrix Vision switch's
      const wireTip = await p.eval("document.querySelector('.seg-btn[data-mode=\"wire\"]').title");
      expect(wireTip.includes('only through the engine') && !/read|every command/.test(wireTip.split('The agent now')[0]),
        'the Wire button is about acting, not reading (got "' + wireTip + '")');
      const lmhTip = await p.eval("document.querySelector('.seg-btn[data-mode=\"lmh\"]').title");
      expect(!/picture|look,|only by the picture/.test(lmhTip.split('The agent now')[0]),
        'the LMH button leaves knowing to Matrix Vision (got "' + lmhTip + '")');
      await p.click('#playmode .seg-btn[data-mode="wire"]');
      await p.waitCall((c) => c.path === '/api/playmode' && c.body && c.body.mode === 'wire', 'POST /api/playmode wire');
      await p.waitFor("document.querySelector('#playmode').dataset.mode === 'wire'", 'Wire shown');
      expect((await p.text('#shotmsg')).includes('The agent now gives orders only; sees everything.'),
        'the message names the pair after a Play change');
      await p.click('#smSwitch');
      await p.waitCall((c) => c.path === '/api/knowledge' && c.body && c.body.sight === 'insight',
        'POST /api/knowledge insight');
      await p.waitFor("document.querySelector('#sightmode').dataset.sight === 'insight'", 'Matrix Vision off shown');
      await p.waitFor("document.querySelector('#smName').title" +
        ".includes('The agent now gives orders only; knows only what you can see.')", 'the tooltip follows');
      expect(await p.eval("document.querySelector('#smSwitch').getAttribute('aria-checked')") === 'false',
        'the switch is unchecked (knob left) when off');
      expect((await p.text('#shotmsg')).includes('The agent now gives orders only; knows only what you can see.'),
        'the message names the pair');
      expect(!(await p.text('#shotmsg')).includes('online game'), 'no online warning in a single-player game');
      await p.shot(join(out, 'ready-1600-wire-off.png'));
      await p.click('#smName');
      await p.waitCall((c) => c.path === '/api/knowledge' && c.body && c.body.sight === 'engine',
        'POST /api/knowledge engine at once (not online), from the name');
      await p.waitFor("document.querySelector('#sightmode').dataset.sight === 'engine'", 'on again');
      await p.click('#playmode .seg-btn[data-mode="hybrid"]');
      await p.waitFor("document.querySelector('#playmode').dataset.mode === 'hybrid'", 'Hybrid again');
    }],
    ['who plays remembered: Agent | You heads the menu of four, and Settings shows it', async (p, out) => {
      await p.click('#newBtn');
      await p.waitFor("!document.querySelector('#newMenu').hidden", 'the menu open');
      const starts = await p.eval("[...document.querySelectorAll('#newMenu [role=menuitem]')].map((b) => b.dataset.new).join()");
      expect(starts === 'battle,ctw,quick,menu', 'four starts, Main Menu last (got ' + starts + ')');
      expect((await p.text('#newMenu [data-new="menu"] .ng-title')) === 'Start the Game (Main Menu)', 'the Main Menu item');
      expect(await p.eval("document.querySelector('#newMenu [data-who=\"agent\"]').getAttribute('aria-checked')") === 'true',
        'Agent is the default');
      expect(await p.eval("document.activeElement && document.activeElement.dataset.new === 'battle'"),
        'the first start has the focus, not Who plays');
      await p.click('#newMenu [data-who="you"]');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.whoPlays === 'you',
        'PUT /host/prefs whoPlays you');
      expect(await p.visibility('#newMenu') === 'visible', 'the menu stays open after Who plays');
      expect(await p.visibility('#newMenu [data-new="ctw"] .ng-sub[data-for="you"]') === 'visible' &&
        await p.visibility('#newMenu [data-new="ctw"] .ng-sub[data-for="agent"]') === 'hidden',
        'each start says what You means');
      await sleep(250);
      await p.shot(join(out, 'ready-1600-newmenu-you.png'));
      // the arrows: Left and Right switch Who plays where it has the focus
      await p.key('ArrowLeft');
      await p.waitFor("document.querySelector('#newMenu').dataset.who === 'agent'", 'ArrowLeft picks Agent');
      await p.key('ArrowRight');
      await p.waitFor("document.querySelector('#newMenu').dataset.who === 'you'", 'ArrowRight picks You');
      await p.key('Escape');
      await p.waitFor("document.querySelector('#newMenu').hidden", 'the menu closed');
      await p.click('#settingsBtn');
      await p.waitFor("document.querySelector('#settingsDlg').open", 'the settings window');
      expect(await p.eval("document.querySelector('input[name=\"setWho\"][value=\"you\"]').checked"),
        'Settings shows Who plays: You');
      expect(await p.eval("document.querySelector('#setRecording').checked && document.querySelector('#setMarkSound').checked"),
        'Recording default and the mark sound are on');
      expect(await p.eval("document.querySelector('#setMarkKey').value") === 'Ctrl+Shift+F9', 'the default mark key');
      // Start with Steam: on by default; turned off here, it is kept and every start sends it (the battle below)
      expect(await p.eval("document.querySelector('#setSteam').checked"), 'Start with Steam on by default');
      expect((await p.text('#setSteam + span')).includes('Off: no mods load'), 'the Steam note');
      await p.click('#setSteam');
      // Show errors in the game: on by default; turned off here, every start sends it (the battle below)
      expect(await p.eval("document.querySelector('#setGameLines').checked"), 'Show errors in the game on by default');
      expect((await p.text('#setGameLines + span')).includes('message log'), 'the Show errors note');
      await p.click('#setGameLines');
      await p.click('#settingsSave');
      await p.waitFor("!document.querySelector('#settingsDlg').open", 'the settings window closed');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.startWithSteam === false,
        'PUT /host/prefs startWithSteam false');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.gameLines === false,
        'PUT /host/prefs gameLines false');
    }],
    ['battle with You hides agent options and shows recording; no agent comes with it', async (p, out) => {
      const before = (await p.calls()).length;
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="battle"]');
      await p.waitFor("document.querySelector('#battleDlg').open && document.querySelectorAll('#plRows tr').length >= 2",
        'the New battle window');
      expect(await p.eval("document.querySelector('input[name=\"battleWho\"][value=\"you\"]').checked"),
        'the window shows Who plays: You');
      expect(await p.visibility('#agentGroup') === 'hidden', 'no Agent group with You');
      expect(await p.visibility('#battleRecGroup') === 'visible', 'the Recording switch with You');
      expect(await p.eval("document.querySelector('input[name=\"battleRec\"][value=\"on\"]').checked"), 'Recording On by default');
      expect(await p.eval("!document.querySelector('#plRows tr:first-child .pl-input')"), 'no name box: the profile names you');
      expect((await p.text('#plRows tr:first-child .pl-tag')) === 'You', 'player 1 is tagged You');
      expect((await p.text('#battleSub')).includes('You play player 1'), 'the window says you play');
      await p.shot(join(out, 'ready-1600-battle-you.png'));
      // Agent in the window brings the Agent group back, and You again hides it
      await p.click('input[name="battleWho"][value="agent"]');
      await p.waitFor("document.querySelector('#agentGroup').checkVisibility() && " +
        "document.querySelector('#battleRecGroup').checkVisibility() && " +
        "!document.querySelector('#battleRecNote').checkVisibility()",
        'Agent shows the Agent group, and Recording without the You note');
      expect((await p.text('#battleRecLegend')) === 'Debug session', 'the group is the session for the agent');
      expect((await p.text('#plRows tr:first-child .pl-tag')) === 'Agent', 'player 1 is the agent again');
      await p.click('input[name="battleWho"][value="you"]');
      await p.waitFor("document.querySelector('#battleRecGroup').checkVisibility()", 'You shows Recording again');
      await p.click('input[name="battleRec"][value="off"]');
      await p.click('#battleStart');
      const sent = await p.waitCall((c) => c.path === '/api/battle', 'POST /api/battle');
      expect(sent.body.player === 'you' && sent.body.recording === false, 'player you, recording off sent (got ' +
        JSON.stringify({player: sent.body.player, recording: sent.body.recording}) + ')');
      expect(sent.body.steam === false, 'Start with Steam off in Settings is sent (got ' + sent.body.steam + ')');
      expect(sent.body.game_lines === false, 'Show errors in the game off is sent (got ' + sent.body.game_lines + ')');
      expect(!sent.body.setup.agent, 'no Agent choices sent for You');
      expect(sent.body.setup.players[0].name === undefined, 'no player 1 name sent for You');
      const calls = (await p.calls()).slice(before);
      const fg = calls.findIndex((c) => c.path === '/host/foreground'), bt = calls.findIndex((c) => c.path === '/api/battle');
      expect(fg >= 0 && fg < bt, 'foreground rights asked before the start');
      await p.waitFor(visible('#youCard'), 'the You card once the game runs', 8000);
      await p.waitCall((c) => c.path === '/host/markkey' && c.body && c.body.on === true, 'POST /host/markkey on');
      await sleep(600);
      expect(!(await p.calls()).slice(before).some((c) => c.path === '/host/agent/start'), 'no agent started for You');
      expect((await p.text('#youRecText')) === 'Not recording', 'the card says Recording is off');
      expect(await p.visibility('#transport') === 'hidden', 'no play controls on the card');
      expect(await p.eval("[...document.querySelectorAll('#playmode .seg-btn')].every((x) => x.disabled) && " +
        "document.querySelector('#smSwitch').disabled"), 'Play and Matrix Vision rest while you play');
      // back to Agent for the checks after this one
      await p.click('#newBtn');
      await p.click('#newMenu [data-who="agent"]');
      await p.key('Escape');
      await p.waitFor("document.querySelector('#newMenu').dataset.who === 'agent'", 'Who plays back on Agent');
    }],
    ['New battle starts the game and the agent with it', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="battle"]');
      await p.waitFor("document.querySelector('#battleDlg').open && document.querySelectorAll('#plRows tr').length >= 2",
        'the New battle window with its players');
      // the Agent group: Play and Matrix Vision, Hybrid and on preselected
      expect(await p.visibility('#agentGroup') === 'visible', 'the Agent group in the New battle window');
      expect(await p.eval("document.querySelector('input[name=\"agentPlay\"][value=\"hybrid\"]').checked && " +
        "document.querySelector('input[name=\"agentSight\"][value=\"engine\"]').checked"),
        'Hybrid and Matrix Vision on preselected');
      expect(await p.eval("[...document.querySelectorAll('input[name=\"agentPlay\"]')].map((x) => x.value).join()") ===
        'wire,hybrid,lmh', 'the three Play positions');
      await p.click('input[name="agentPlay"][value="lmh"]');
      await p.click('input[name="agentSight"][value="insight"]');
      expect((await p.text('#agentCombo')).includes('Plays by mouse and keys; knows only the screen'),
        'the group names the pair');
      // Survival of the Fittest: everyone alone, no Team column
      expect(await p.eval("document.querySelector('#plTeamHead').hidden && !document.querySelector('#plRows .pl-team')"),
        'no Team column for a style without teams');
      // Teams of 2 with four players: a Team select per row, Random by default
      await p.eval("(() => { const s = document.querySelector('#rule-gamestyles'); s.value = 'Teams of 2';" +
        " s.dispatchEvent(new Event('change')); })()");
      await p.click('#plAdd');
      await p.click('#plAdd');
      await p.waitFor("document.querySelectorAll('#plRows .pl-teamsel').length === 4 && " +
        "!document.querySelector('#plTeamHead').hidden", 'a Team select in each of the four rows');
      expect(await p.eval("[...document.querySelectorAll('#plRows .pl-teamsel')].every((s) => s.value === 'Random')"),
        'every team starts at Random');
      await p.eval("[...document.querySelectorAll('#plRows .pl-teamsel')].forEach((s, i) => { s.value = String(i % 2 + 1);" +
        " s.dispatchEvent(new Event('change')); })");
      expect(await p.eval("document.querySelector('#plNote').textContent.startsWith('Pick a team')"), 'the note on teams');
      await p.shot(join(out, 'ready-1600-battle.png'));
      // a narrow window folds each player row in two, the team beside the name
      await p.send('Emulation.setDeviceMetricsOverride', {width: 700, height: 900, deviceScaleFactor: 1, mobile: false});
      await sleep(300);
      await p.shot(join(out, 'ready-700-battle.png'));
      await p.send('Emulation.setDeviceMetricsOverride', {width: 1600, height: 900, deviceScaleFactor: 1, mobile: false});
      await sleep(300);
      // Barbarians: the game's own teams, read-only
      await p.eval("(() => { const s = document.querySelector('#rule-gamestyles'); s.value = 'Barbarians at the Gates!';" +
        " s.dispatchEvent(new Event('change')); })()");
      expect(await p.eval("[...document.querySelectorAll('#plRows .pl-teamfix')].map((s) => s.textContent).join() === " +
        "'1,2,2,2'"), 'Barbarians shows the agent on team 1, the computers on team 2');
      await p.eval("(() => { const s = document.querySelector('#rule-gamestyles'); s.value = 'Teams of 2';" +
        " s.dispatchEvent(new Event('change')); })()");
      await p.click('#battleStart');
      const sent = await p.waitCall((c) => c.path === '/api/battle' && c.body && c.body.player === 'agent',
        'POST /api/battle as the agent');
      expect(sent.body && sent.body.setup && sent.body.setup.players.map((x) => x.team).join() === '1,2,1,2',
        'the picked teams are sent');
      const ag = sent.body.setup.agent || {};
      expect(ag.play === 'lmh' && ag.sight === 'insight', 'the Agent choices are sent (got ' + JSON.stringify(ag) + ')');
      expect(sent.body.recording === true, 'Recording sent for the agent too (got ' + sent.body.recording + ')');
      await p.waitFor("document.querySelector('#playmode').dataset.mode === 'lmh' && " +
        "document.querySelector('#sightmode').dataset.sight === 'insight'",
        'the toolbar follows the battle\'s Agent choices', 8000);
      await p.waitCall((c) => c.path === '/host/agent/start' && c.body && c.body.resume === false,
        'POST /host/agent/start {"resume":false}');
      await p.waitFor(`(${termText}).includes('Welcome to Claude Code')`, 'the Claude Code banner in the pane');
      await p.waitFor("document.querySelector('#placeholder').hidden", 'the first frame of the picture', 8000);
    }],
    ['New CtW campaign lists the nations', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="ctw"]');
      await p.waitFor("document.querySelector('#ctwDlg').open && document.querySelectorAll('#ctwNation option').length > 3",
        'the CtW window with nations');
      await p.shot(join(out, 'ready-1600-ctw.png'));
      await p.click('#ctwCancel');
    }],
    ['Random Quick Match starts at once', async (p, out) => {
      await p.click('#newBtn');
      await p.waitFor("!document.querySelector('#newMenu').hidden", 'the menu open');
      expect((await p.text('#newMenu [data-new="quick"]')).includes('Random Quick Match'), 'the menu offers it');
      await sleep(250);
      await p.shot(join(out, 'ready-1600-newmenu.png'));
      const before = (await p.calls()).length;
      await p.click('#newMenu [data-new="quick"]');
      await p.waitCall((c) => c.path === '/api/quick' && c.method === 'POST', 'POST /api/quick');
      expect(!(await p.eval("document.querySelector('dialog[open]')")), 'no window opens');
      await p.waitFor("!document.querySelector('#waitover').hidden", 'Please wait over the picture');
      expect((await p.text('#waitWhat')) === 'Starting the match…', 'it says the match is starting');
      expect((await p.calls()).slice(before).filter((c) => c.path === '/api/quick').length === 1, 'one request');
      await p.waitFor("document.querySelector('#waitover').hidden", 'the overlay gone once the match runs', 8000);
      await p.waitFor("document.querySelector('#playmode').dataset.mode === 'hybrid' && " +
        "document.querySelector('#sightmode').dataset.sight === 'engine'",
        'a quick match plays Hybrid, Matrix Vision on', 4000);
    }],
    ['ctw with You has no nation: the game opens at the campaign screen', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-new="ctw"]');
      await p.waitFor("document.querySelector('#ctwDlg').open && document.querySelectorAll('#ctwNation option').length > 3",
        'the CtW window');
      expect(await p.visibility('#ctwNationRow') === 'visible' && await p.visibility('#ctwYou') === 'hidden',
        'Agent: the nation');
      await p.click('input[name="ctwWho"][value="you"]');
      await p.waitFor("!document.querySelector('#ctwNationRow').checkVisibility() && " +
        "document.querySelector('#ctwYou').checkVisibility()", 'You: no nation, the campaign screen note');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.whoPlays === 'you',
        'Who plays in the window is the same choice');
      expect((await p.text('#ctwYou')).includes('campaign screen'), 'the note names the campaign screen');
      expect((await p.text('#ctwStart')) === 'Open the campaign screen', 'the start button says what happens');
      await p.shot(join(out, 'ready-1600-ctw-you.png'));
      await p.click('#ctwStart');
      const sent = await p.waitCall((c) => c.path === '/api/ctw', 'POST /api/ctw');
      expect(sent.body.player === 'you' && sent.body.recording === true, 'player you, recording on (got ' +
        JSON.stringify(sent.body) + ')');
      await p.waitFor(visible('#youCard'), 'the You card', 8000);
      await p.waitFor("document.querySelector('#youTitle').textContent.includes('menus')", 'the card says the menus');
    }],
    ['menu item starts main menu; play switch locked at menus for the agent', async (p, out) => {
      await p.click('#newBtn');
      await p.click('#newMenu [data-who="agent"]');
      await p.click('#newMenu [data-new="menu"]');
      const sent = await p.waitCall((c) => c.path === '/api/menu', 'POST /api/menu');
      // every start is recorded as Settings has it, the agent's too (docs/debug-sessions.md)
      expect(sent.body.player === 'agent' && sent.body.recording === true,
        'player agent, Recording sent (got ' + JSON.stringify(sent.body) + ')');
      expect(!(await p.eval("document.querySelector('dialog[open]')")), 'no window opens');
      await p.waitFor("!!document.querySelector('#playmode').dataset.locked", 'Play locked at the menus', 8000);
      expect(await p.eval("[...document.querySelectorAll('#playmode .seg-btn')].every((x) => x.disabled)"),
        'the Play switch is disabled');
      expect((await p.eval("document.querySelector('#playmode').title")).includes('until a battle starts'),
        'the switch says why');
      expect(await p.eval("document.querySelector('#playmode').dataset.mode") === 'lmh', 'Play-by-LMH');
      expect(!(await p.eval("document.querySelector('#smSwitch').disabled")), 'Matrix Vision stays the person\'s');
      expect((await p.text('#state')).includes('until a battle starts'), 'the status line says why');
      await p.shot(join(out, 'ready-1600-menu-locked.png'));
      // the person's Main Menu start: the game at its menus, theirs
      await p.click('#newBtn');
      await p.click('#newMenu [data-who="you"]');
      await p.click('#newMenu [data-new="menu"]');
      const mine = await p.waitCall((c) => c.path === '/api/menu' && c.body && c.body.player === 'you',
        'POST /api/menu as you');
      expect(mine.body.recording === true, 'the Recording default goes with it');
      await p.waitFor(visible('#youCard'), 'the You card', 8000);
      expect(!(await p.eval("document.querySelector('#playmode').dataset.locked")), 'no Play lock while you play');
      await p.click('#newBtn');
      await p.click('#newMenu [data-who="agent"]');
      await p.key('Escape');
    }],
    ['Open reports asks the host to open the folder', async (p) => {
      await p.click('#reports');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'reports', 'POST /host/open reports');
    }],
    ['T toggles theater mode and keeps it in the prefs', async (p) => {
      await p.blur();
      await p.key('t');
      await p.waitFor("document.querySelector('#desk').dataset.theater === '1'", 'theater mode on');
      await p.waitCall((c) => c.path === '/host/prefs' && c.body && c.body.theater === true, 'PUT /host/prefs theater');
      await p.key('t');
      await p.waitFor("!document.querySelector('#desk').dataset.theater", 'theater mode off');
    }],
    ['typing in the terminal reaches the session', async (p) => {
      await p.eval("document.querySelector('#term textarea').focus(), true");
      await p.type('hello');
      await p.key('Enter');
      await p.waitFor(`(${termText}).includes('You said: hello')`, 'the echo of the typed line');
    }],
    ['Ctrl+` collapses and reopens the panel, and Claude Code never gets the keys', async (p) => {
      const sent = async () => (await p.calls()).filter((c) => c.method === 'WS' && c.body && c.body.type === 'input')
        .length;
      await p.eval("document.querySelector('#term textarea').focus(), true");
      const before = await sent();
      await p.chord('`', 2);
      await p.waitFor("!!document.querySelector('#agent-pane').dataset.collapsed", 'the panel collapsed');
      expect(await p.visibility('#agentState') === 'visible', 'the collapsed panel still shows the state');
      await p.chord('`', 2);
      await p.waitFor("!document.querySelector('#agent-pane').dataset.collapsed && " +
        "document.querySelector('#term').contains(document.activeElement)", 'the panel open, Claude Code focused');
      await sleep(300);
      expect(await sent() === before, 'Ctrl+` reached Claude Code');
    }],
    ['the Game output tab shows the game\'s messages, and the tab is kept', async (p) => {
      await p.click('#tabOutput');
      await p.waitFor("document.querySelector('#agent-pane').dataset.tab === 'output'", 'the Game output tab');
      expect(await p.visibility('#output') === 'visible', 'the game output is shown');
      expect(await p.visibility('#term') !== 'visible', 'the terminal is hidden behind its tab');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body && c.body.panelTab === 'output',
        'PUT /host/prefs panelTab output');
      await p.click('#tabClaude');
      await p.waitFor("document.querySelector('#agent-pane').dataset.tab === 'claude'", 'the Claude Code tab');
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its panel (' + await p.eval(termSize) + ')');
      }
    }],
    ['maximize gives the panel the game column, and restores it', async (p, out) => {
      await p.click('#paneMax');
      await p.waitFor("document.querySelector('#desk').dataset.panelMax === '1'", 'the panel maximized');
      expect(await p.visibility('#picture') !== 'visible', 'the picture is hidden while the panel is maximized');
      expect(await p.eval("Math.abs(document.querySelector('#agent-pane').getBoundingClientRect().top - " +
        "document.querySelector('#desk').getBoundingClientRect().top) < 2"), 'the panel reaches the top');
      try { await p.waitFor(termFits, 'the terminal to fit', 4000); } catch {
        throw new Error('the terminal does not fit its panel (' + await p.eval(termSize) + ')');
      }
      await p.shot(join(out, 'ready-1600-maximized.png'));
      await p.click('#paneMax');
      await p.waitFor("!document.querySelector('#desk').dataset.panelMax", 'the panel restored');
      await p.waitFor(visible('#picture') + " && document.querySelector('#picture').getBoundingClientRect().height > 100",
        'the picture back at its height');
    }],
    ['Guide lays a frame on every region, Escape closes it and ? opens it again', async (p, out) => {
      await p.blur();
      await p.click('#guideBtn');
      await p.waitFor("!document.querySelector('#guide').hidden", 'the guide open');
      await checkGuide(p);
      const tag = await p.text('#guide .guide-frame[data-region="toolbar"] .guide-text');
      expect(tag.includes('Hybrid') && tag.includes('Matrix Vision'),
        'the Guide names Hybrid and the Matrix Vision switch (got "' + tag + '")');
      await p.shot(join(out, 'ready-1600-guide.png'));
      await p.key('Escape');
      await p.waitFor("document.querySelector('#guide').hidden", 'the guide closed');
      expect(await p.eval("document.activeElement && document.activeElement.id === 'guideBtn'"),
        'the focus went back to Guide');
      await p.blur();
      await p.key('?');
      await p.waitFor("!document.querySelector('#guide').hidden", 'the guide open again on ?');
      await p.key('Escape');
      await p.waitFor("document.querySelector('#guide').hidden", 'the guide closed again');
    }],
    ['the sash resizes the panel and the height is kept', async (p) => {
      const h = "document.querySelector('#agent-pane').getBoundingClientRect().height";
      const h0 = await p.eval(h);
      await p.eval("document.querySelector('#paneSash').focus(), true");
      await p.chord('ArrowUp', 0);
      await p.waitFor(`${h} > ${h0} + 8`, 'the panel taller');
      await p.waitCall((c) => c.method === 'PUT' && c.path === '/host/prefs' && c.body &&
        typeof c.body.panelHeight === 'number', 'PUT /host/prefs panelHeight');
    }],
    ['an update the program installs: downloading, waiting, ready, restarting and the two failures', async (p, out) => {
      const set = (state) => p.eval(`fetch('/__fake/update', {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: ${JSON.stringify(JSON.stringify(state))}})
        .then((r) => r.ok)`);
      const applies = async () => (await p.calls()).filter((c) => c.path === '/host/update/apply').length;
      const busy = () => p.eval("document.querySelector('#auApply').getAttribute('aria-busy') === 'true'");
      // at both widths: the block inside the window, on the header's right, and the switches where they were
      const fits = async (name) => {
        for (const [w, h] of [[1600, 900], [944, 600]]) {
          await p.size(w, h);
          await sleep(250);
          const bad = await p.eval(`(() => { const bad = [];
            for (const s of ['#appUpdate', '#playmode', '#sightmode', '#settingsBtn', '#mute']) {
              const r = document.querySelector(s).getBoundingClientRect();
              if (r.width && (r.left < 0 || r.right > innerWidth + 0.5)) bad.push(s + ' runs out of the window');
            }
            if (document.documentElement.scrollWidth > innerWidth) bad.push('the page scrolls sideways');
            // on the right: in the window's right half, only the tool buttons between it and the right edge
            const box = (s) => document.querySelector(s).getBoundingClientRect();
            const u = box('#appUpdate'), mute = box('#mute'), last = box('#settingsBtn');
            if (u.right < innerWidth / 2 || innerWidth - last.right > 20 || mute.left < u.right ||
                mute.left - u.right > 20 || mute.top > u.bottom || u.top > mute.bottom) bad.push('not on the right');
            return bad.join('; '); })()`);
          expect(!bad, name + ' at ' + w + ': ' + bad);
          await p.shot(join(out, 'ready-update-' + name + '-' + w + '.png'));
        }
        await p.size(1600, 900);
      };
      expect(await p.visibility('#appUpdate') === 'hidden', 'no update, no block');

      await set({state: 'downloading', progress: 42});
      await p.waitFor(visible('#appUpdate'), 'the update shows');
      expect((await p.text('#auTitle')) === 'New Update Available: 1.4.0', 'the words (got "' + await p.text('#auTitle') + '")');
      expect((await p.text('#auApply')).trim() === 'Apply & Restart', 'the button');
      expect(await p.visibility('#updateBtn') === 'hidden', 'not the link too');
      expect(await p.eval("document.querySelector('#auFill').style.width") === '42%', 'the gauge at 42 %');
      await fits('downloading');
      await p.click('#auApply');
      await p.waitCall((c) => c.path === '/host/update/apply' && c.method === 'POST', 'POST /host/update/apply');

      await set({state: 'waiting', progress: 70});
      await p.waitFor("document.querySelector('#auApply').getAttribute('aria-busy') === 'true'", 'waiting');
      expect(await p.visibility('#auApply .au-ring') === 'visible', 'the ring turns');
      await p.click('#auApply');
      await sleep(150);
      expect(await applies() === 1, 'a second press sends nothing');
      await fits('waiting');

      await set({state: 'ready', progress: 100});
      await p.waitFor("document.querySelector('#auApply').getAttribute('aria-busy') === 'false'", 'ready');
      expect(await p.visibility('#auApply .au-ring') === 'hidden', 'no ring');
      expect((await p.text('#auTitle')) === 'New Update Available: 1.4.0', 'the same words when ready');
      await fits('ready');

      await set({state: 'restarting', progress: 100});
      await p.waitFor("document.querySelector('#auTitle').textContent === 'Restarting…'", 'restarting');
      expect(await busy(), 'restarting: presses do nothing');
      await fits('restarting');

      const why = 'RoN-RV-Debugger could not be updated: its folder cannot be written. Move RoN-Debugger.exe to a ' +
        'folder you can write to, or download the new version from GitHub.';
      await set({state: 'apply-failed', progress: 100, error: why});
      await p.waitFor(visible('#auWhy'), 'the reason shows');
      expect((await p.text('#auWhy')) === why, 'the reason');
      expect(!(await busy()), 'it may be pressed again');
      await fits('apply-failed');
      await p.click('#auApply');
      await p.waitFor(`fetch('/__fake/calls').then((r) => r.json())
        .then((j) => j.calls.filter((c) => c.path === '/host/update/apply').length === 2)`, 'the second apply');

      const stuck = 'RoN-RV-Debugger could not be updated: the old version could not be put back. Close the program, ' +
        'delete RoN-Debugger.exe if there is a broken one, then rename RoN-Debugger.exe.old to RoN-Debugger.exe.';
      await set({state: 'apply-stuck', progress: 100, error: stuck});
      await p.waitFor("document.querySelector('#auWhy').textContent.includes('put back')", 'what to do shows');
      expect((await p.text('#auWhy')) === stuck, 'the whole instruction');
      expect(await p.visibility('#auApply') === 'hidden' && await p.visibility('#auPage') === 'hidden' &&
        await p.visibility('#auGauge') === 'hidden' && await p.visibility('#auTitle') === 'hidden', 'nothing to press');
      await p.size(944, 600);
      await sleep(250);
      expect(await p.eval("document.documentElement.scrollWidth <= innerWidth"), 'no sideways scroll at 944');
      await p.shot(join(out, 'ready-update-apply-stuck-944.png'));
      await p.size(1600, 900);

      await set({state: 'download-failed', progress: 30});
      await p.waitFor(visible('#auPage'), 'the release page offered');
      expect((await p.text('#auWhy')) === 'The download failed.', 'it says so');
      expect(await p.visibility('#auApply') === 'hidden' && await p.visibility('#auGauge') === 'hidden',
        'no apply, no gauge');
      await fits('download-failed');
      await p.click('#auPage');
      await p.waitCall((c) => c.path === '/host/open' && c.body && c.body.what === 'update', 'POST /host/open update');
    }],
];
