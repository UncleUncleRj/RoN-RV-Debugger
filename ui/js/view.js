// The RoN-RV-Debugger window's game side: the live picture of the headless game with the agent's marks over it,
// the sound, the play controls, the players, the agent's actions and the game's output, the match buttons, the
// setup windows, the debug status and the You card. It runs on the viewer core (./viewer-core, shared with the
// standalone viewer page) and this window's own parts (./viewer-app). The markup is in index.html; requests go to
// the host, which passes the engine's routes on unchanged; preferences go to the host (/host/prefs).
// startViewer hands the core this window's functions and hooks, fills the element map and the state, starts each
// part in order and returns what app.js, agent.js and settings.js use.
import {prefs} from './api.js';
import {definePage} from './viewer-core/page.js';
import {$, el, S} from './viewer-core/state.js';
import {clip} from './viewer-core/format.js';
import {api} from './viewer-core/requests.js';
import {initPicture, queueLayout, startTicker} from './viewer-core/picture.js';
import {initFullscreen, isFullscreen, syncFullscreenUI, toggleFullscreen} from './viewer-core/fullscreen.js';
import {initSound, setMuted} from './viewer-core/sound.js';
import {initShortcuts} from './viewer-core/shortcuts.js';
import {OP_NAMES, SAY_KIND} from './viewer-core/action-feed.js';
import {initPlayers} from './viewer-core/players.js';
import {initMatchButtons} from './viewer-core/match-buttons.js';
import {battle, initSetupWindows} from './viewer-core/setup-windows.js';
import {initTransport} from './viewer-core/transport.js';
import {initTalk} from './viewer-core/talk.js';
import {initStanding} from './viewer-core/standing-orders.js';
import {useHost} from './viewer-app/host.js';
import {initLayout, layoutPage, placeFeed, rosterNeed, setTheater, syncTheater, theaterOn, toggleTheater} from
  './viewer-app/layout.js';
import {firstStatus, renderLink, renderPicState, renderStatus} from './viewer-app/status.js';
import {setEngine} from './viewer-app/events.js';
import {initDebugStatus} from './viewer-app/debug-status.js';
import {initGameKind} from './viewer-app/game-kind.js';
import {initRevivedSwitch} from './viewer-app/revived-switch.js';
import {buildTile, fillTile, syncFlags} from './viewer-app/players.js';
import {initAfterBattle} from './viewer-app/after-battle.js';
import {initSwitches} from './viewer-app/switches.js';
import {holdWait, initToolbar, renderButtons, say} from './viewer-app/toolbar.js';
import {initYouPlay, markKey, renderYou, severeKey, syncMarkKey, wantStream} from './viewer-app/you-play.js';
import {initNewGame, recordingDefault, setNewMenu, setWho} from './viewer-app/new-game.js';
import {AGENT_DEFAULT, battleCatalog, initBattleWindow, renderBattle, renderPlayers, savedSetup} from
  './viewer-app/battle-window.js';
import {beforeOpenCtw, initCtwWindow} from './viewer-app/ctw-window.js';
import {addCheck, checkAnswer, messageLine, trackMessage} from './viewer-app/messages.js';

// mute is kept in the host's prefs
function saveMuted(v) {
  S.muted = !!v;
  prefs.set('muted', S.muted);
}

export function startViewer(host) {
  useHost(host);
  definePage({
    api: (path, q) => '/' + path + (q ? '?' + q : ''),
    streamSrc: (n) => api('stream.mjpg', 'r=' + n),
    renderStatus, renderPicState, renderLink, renderButtons, say, setNewMenu, toggleTheater, layoutPage,
    buildTile, fillTile, battleCatalog, savedSetup, renderBattle, saveMuted,
    words: {
      answered: 'the engine answered ',
      controlFailed: 'Not done: the engine did not answer (',
      pressFailed: 'The engine did not answer (',
      postTimeout: ' s',
      // the window plays sound without a click; a browser may still hold it until one
      soundBlocked: 'The page holds the sound until you click: click to hear the game (M)',
      soundOn: 'Sound plays when the game runs. Click to mute (M)',
      popupShown: 'Shown in the game',
    },
    classes: {rulesLegend: 'dlg-h'},
    savedNation: () => String(prefs.get('ctwNation', 'Americans') || 'Americans'),
    engineOff: () => S.engine !== 'running',
    retryWanted: () => wantStream() && S.engine === 'running',
    pictureWanted: () => wantStream(),
    // a minimised window (the host hides its WebView) gives its picture and sound back
    soundYields: () => true,
    soundOff: () => !wantStream() || S.engine !== 'running' || document.hidden,
    // the setup screens have no shortcuts
    shortcutsAllowed: () => host.isMainScreen(),
    placeFeed,
    onStage: (box, w, hgt) => { S.bars = box.width - w > 6 || box.height - hgt > 6; },
    onRoster: (bySlot, players) => { S.roster = bySlot; syncFlags(players); },
    ownAction: (ev, op) => { if (op === 'play_check') { addCheck(ev); return true; } return false; },
    // RON Revived's ally request, as the agent got it
    describeMore: (op, a) => (op === 'ally_request' ? clip(a.text, 200) : undefined),
    messageLine, checkAnswer, trackMessage,
    holdWait,
    afterControl: renderStatus,
    // the Team column follows Teams & allies
    ruleChanged: (key) => { if (key === 'gamestyles') renderPlayers(); },
    beforeOpenBattle: () => { battle.agent = Object.assign({}, AGENT_DEFAULT); battle.recording = recordingDefault(); },
    beforeOpenCtw,
    focusCtw: () => { if (S.who === 'you') el.ctwStart.focus(); else el.ctwNation.focus(); },
    talkText: (value) => value.replace(/\r\n?/g, '\n'),
  });
  Object.assign(el, {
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
    standing: $('standing'), standingCount: $('standingCount'), standingNote: $('standingNote'), planHold: $('planHold'), planGo: $('planGo'),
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
  });

  Object.assign(S, {
    engine: 'stopped', engineError: null,   // the host's engine state: the stream opens only while running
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
  });
  // the window's own entries in the core's tables
  Object.assign(OP_NAMES, {ally_request: 'Ally'});
  Object.assign(SAY_KIND, {quick: 'You started a Random Quick Match', sight: 'You switched Matrix Vision',
    revived: 'You switched RoN: Revived'});
  Object.assign(battle, {loading: false, agent: null});

  // The parts start in this order, which fixes the order of the listeners they add to a shared target (window,
  // document): full screen's document listeners come before the picture's visibilitychange.
  initLayout();
  // in the window the host turns the WebView's full-screen request into a borderless full-monitor window
  initFullscreen();
  initPicture();
  initSound();
  initShortcuts();
  initDebugStatus();
  initGameKind();
  initRevivedSwitch();
  initPlayers();
  initAfterBattle();
  initSwitches();
  initToolbar();
  initYouPlay();
  initMatchButtons();
  initSetupWindows();
  initNewGame();
  initBattleWindow();
  initCtwWindow();
  initTransport();
  initTalk();
  initStanding();
  startTicker();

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
