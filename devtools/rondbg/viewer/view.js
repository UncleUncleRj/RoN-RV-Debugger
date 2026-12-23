// The standalone viewer page (rondbg view): the live picture of a headless game with the agent's pointer drawn
// over it, the feeds of what the agent did and what the game printed, the players, Talk to Agent and the match
// buttons. It runs on the shared viewer core (ui/js/viewer-core, served as /viewer-core/); this entry module
// hands the core this page's functions and hooks, inserts the markup, fills the element map and the state, and
// starts each part in order. demo.html sets window.RONDBG_STREAM_SRC and a fake EventSource/fetch first.
import {definePage} from './viewer-core/page.js';
import {$, el, S} from './viewer-core/state.js';
import {api} from './viewer-core/requests.js';
import {initPicture, startTicker} from './viewer-core/picture.js';
import {initFullscreen, syncFullscreenUI} from './viewer-core/fullscreen.js';
import {initSound} from './viewer-core/sound.js';
import {initShortcuts} from './viewer-core/shortcuts.js';
import {initPlayers} from './viewer-core/players.js';
import {initMatchButtons} from './viewer-core/match-buttons.js';
import {initSetupWindows} from './viewer-core/setup-windows.js';
import {initTransport} from './viewer-core/transport.js';
import {initTalk} from './viewer-core/talk.js';
import {initStanding} from './viewer-core/standing-orders.js';
import {insertMarkup} from './markup.js';
import {initLayout, layoutPage, syncTheater, toggleTheater} from './layout.js';
import {renderLink, renderPicState, renderStatus} from './status.js';
import {connect} from './events.js';
import {buildTile, fillTile} from './players.js';
import {initControls, renderButtons, say, setNewMenu} from './controls.js';
import {battleCatalog, initWindows, renderBattle, savedSetup} from './windows.js';
import {trackMessage} from './messages.js';
import {demo} from './demo.js';
import {NATION_KEY, initialMuted, saveMuted, stored} from './storage.js';

function boot() {
  definePage({
    // no access token: the server checks Host and Origin. q: a query string without its '?'
    api: (path, q) => (q ? path + '?' + q : path),
    streamSrc: window.RONDBG_STREAM_SRC || ((n) => api('stream.mjpg', 'r=' + n)),
    renderStatus, renderPicState, renderLink, renderButtons, say, setNewMenu, toggleTheater, layoutPage,
    buildTile, fillTile, battleCatalog, savedSetup, renderBattle, saveMuted,
    words: {
      answered: 'the server answered ',
      controlFailed: 'Not done: rondbg did not answer (',
      pressFailed: 'rondbg did not answer (',
      postTimeout: ' s. Is another viewer tab open? ' +
                   'Close it and keep only this one',
      soundBlocked: 'Browser paused audio until you click: click to hear game sound (M)',
      soundOn: 'Sound plays when the game runs — click to mute (M)',
      popupShown: null,
    },
    classes: {rulesLegend: 'setup-h'},
    savedNation: () => stored(NATION_KEY) || 'Americans',
    retryWanted: () => S.game || !S.status,
    pictureWanted: () => S.game,
    // A hidden tab yields its sound only if another tab is already playing it
    soundYields: () => S.status && S.status.audio_streams > 1,
    soundOff: () => !S.game,
    trackMessage,
    demo,
  });
  insertMarkup();
  Object.assign(el, {
    clock: $('clock'), frameno: $('frameno'), state: $('state'), exe: $('exe'), online: $('online'), facts: $('facts'),
    playmode: $('playmode'),
    link: $('link'), mute: $('mute'), muteLabel: $('muteLabel'), sndMeter: $('sndMeter'),
    shot: $('shot'), shotmsg: $('shotmsg'), screen: $('screen'), stage: $('stage'), fs: $('fs'),
    pic: $('pic'), trails: $('trails'), fx: $('fx'), pointer: $('pointer'), caption: $('caption'),
    placeholder: $('placeholder'), phTitle: $('phTitle'), phSub: $('phSub'),
    acts: $('acts'), actCount: $('actCount'), actEmpty: $('actEmpty'),
    standing: $('standing'), standingCount: $('standingCount'), standingNote: $('standingNote'), planHold: $('planHold'), planGo: $('planGo'),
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
  });
  Object.assign(S, {
    connected: false, lastStatus: 0, status: null, game: null, runKey: null,
    capW: 1280, capH: 720,
    streamOn: false, streamSince: 0, hasFrame: false, retryTimer: 0, streamN: 0,
    muted: initialMuted(), audioOn: false, audioRetry: 0, audioN: 0,
    pointer: null,            // {x, y} in game client pixels
    lastSeen: {action: 0, log: 0, popup: 0},   // newest event time per type (skip replays after a reconnect)
    reconnecting: false, actions: 0, logs: 0, popups: 0,
  });
  initLayout();
  // full screen first: the document's fullscreenchange listeners come before its visibilitychange listener
  initFullscreen();
  initPicture();
  initSound();
  initShortcuts();
  initPlayers();
  initControls();
  initMatchButtons();
  initSetupWindows();
  initWindows();
  initTransport();
  initTalk();
  initStanding();
  startTicker();

  syncTheater();
  syncFullscreenUI();
  renderStatus();
  renderPicState();
  connect();
  battleCatalog().catch(() => { /* the speed names stay English until the setup window loads them */ });
}

boot();
