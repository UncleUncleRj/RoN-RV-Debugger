// What a page supplies to the viewer core: each page (the standalone viewer, the app's window) calls definePage()
// once at boot, before any init; a hook it leaves out takes the default in brackets. The core reads everything
// through `page` and the wrappers below.
//
// Page functions, each page's own version:
//   renderStatus, renderPicState, renderLink, renderButtons, say(text, kind), setNewMenu(open), toggleTheater,
//   layoutPage, buildTile(n), fillTile(t, p), battleCatalog(force), savedSetup(cat), renderBattle, saveMuted(v)
// Requests: api(path, q) -> the URL of an engine route; streamSrc(n) -> the picture stream's URL.
// Texts: words.answered, words.controlFailed, words.pressFailed, words.postTimeout, words.soundBlocked,
//   words.soundOn, words.popupShown (null: a pop-up's `shown` is not reported); classes.rulesLegend.
// Hooks (default in brackets; every page supplies the ones without one):
//   savedNation() -> the CtW nation to start with          engineOff() -> true when no engine runs [false]
//   retryWanted() -> retry the picture after an error      pictureWanted() -> show the picture again when visible
//   soundYields() -> a hidden page stops its sound         soundOff() -> no sound stream now
//   shortcutsAllowed() [true]       placeFeed() [none]      onStage(box, w, hgt) [none]
//   onRoster(bySlot, players) [none]                         ownAction(ev, op) -> true when the page drew it [false]
//   describeMore(op, a) -> an op's words, or undefined [undefined]
//   messageLine(li, a, mine), checkAnswer(who, a, mine, ev), trackMessage(st, a), holdWait(kind), afterControl(),
//   ruleChanged(key), beforeOpenBattle(), beforeOpenCtw() [none]
//   focusCtw() -> focus in the opened CtW window [the nation list]     talkText(value) -> the text to send [value]
//   demo.audio(), demo.blocked(), demo.meterOn(), demo.resume(), demo.fullscreen(), demo.forceFsFallback() [false];
//   demo.startMeter(), demo.stopMeter() [none]: the demo page's fakes (devtools/rondbg/viewer/demo.js)
import {el} from './state.js';

const none = () => {};
const no = () => false;

const DEFAULTS = {
  engineOff: no,
  shortcutsAllowed: () => true,
  placeFeed: none,
  onStage: none,
  onRoster: none,
  ownAction: no,
  describeMore: () => undefined,
  messageLine: none,
  checkAnswer: none,
  trackMessage: none,
  holdWait: none,
  afterControl: none,
  ruleChanged: none,
  beforeOpenBattle: none,
  beforeOpenCtw: none,
  focusCtw: () => el.ctwNation.focus(),
  talkText: (value) => value,
};
const DEMO_DEFAULTS = {
  audio: no, blocked: no, meterOn: no, startMeter: none, stopMeter: none, resume: no, fullscreen: no,
  forceFsFallback: no,
};

export const page = {};

export function definePage(hooks) {
  Object.assign(page, DEFAULTS, hooks);
  page.demo = Object.assign({}, DEMO_DEFAULTS, hooks.demo);
}

export function renderStatus(...args) { return page.renderStatus(...args); }
export function renderPicState(...args) { return page.renderPicState(...args); }
export function renderLink(...args) { return page.renderLink(...args); }
export function renderButtons(...args) { return page.renderButtons(...args); }
export function say(...args) { return page.say(...args); }
export function setNewMenu(...args) { return page.setNewMenu(...args); }
export function toggleTheater(...args) { return page.toggleTheater(...args); }
export function layoutPage(...args) { return page.layoutPage(...args); }
export function buildTile(...args) { return page.buildTile(...args); }
export function fillTile(...args) { return page.fillTile(...args); }
export function battleCatalog(...args) { return page.battleCatalog(...args); }
export function savedSetup(...args) { return page.savedSetup(...args); }
export function renderBattle(...args) { return page.renderBattle(...args); }
export function saveMuted(...args) { return page.saveMuted(...args); }
