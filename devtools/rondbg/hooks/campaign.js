// ---- Campaign (Play-by-Wire on the Conquer the World map; Python: campaign.py; docs/research/wire-ctw.md)
// The strategic map's actions as its clicks make them: each kind runs the click's own gates at the moment of the call,
// replays the UI state the click writes, and calls the function the click calls: ConquestWin::on_left_click 0x00779B90
// (the army pick-up and drop, then one branch per picking mode), ConquestIFace::on_left_click 0x00761FE0 (arming a
// card), ConquestWin::on_right_click 0x00779B20 (leaving a mode). They are deferred calls (DEFER_KINDS,
// deferred-calls.js): most can open a window (a BasePop question, ConquestWonderWin, ConquestNegotiateWin,
// ConquestRewardWin), which the next deferred call answers. A refusal the game shows as a timed line on the map
// (ConquestWin::add_error 0x0076C7B0: the String at win+0x59BC, its time at +0x59D0) comes back as the result's error.
// Function addresses come from Python (a.fn, by the map's names); layouts from rise.pdb: ConquestGame
// (GameAccess::conquest_game), ConquestWin (cg+0x1328), ConquestLeader (0x484 bytes, cg+0x198), ConquestNode
// (0xAC, cg+0x1E4), ConquestPiece (lists per tribe: count cg+0x324+tribe*0x1C, pointers cg+0x330+tribe*0x1C).
// The field offsets below: CW ConquestGame, then ConquestWin from win; CL ConquestLeader; CN ConquestNode;
// CP ConquestPiece.
const CW = {
  player: 0x4, gameEnd: 0x40, retFromScen: 0xBC, nextTribe: 0xC4, stepAi: 0xC8, attackingPiece: 0xDC,
  attackingTribe: 0xE0, allyMove: 0x130, foucheTribe: 0x154, teleport: 0x15C, levelCapAge: 0x180, leaders: 0x198,
  nodeCount: 0x1D8, nodes: 0x1E4, pieces: 0x31C, pieceCount: 0x324, pieceList: 0x330, noNegotiation: 0x7A8,
  cardTypes: 0xA50, win: 0x1328,
  // ConquestWin
  curCountry: 0xE30, curLink: 0xE34, nukeEffect: 0xE40, picking: 0xE48, selectedCard: 0xE4C, overrun: 0xE50,
  iface: 0x101C, diploWin: 0x19D8, wonderWin: 0x2E5C, invadeWin: 0x332C, cardWin: 0x4678, pickWin: 0x4B44,
  errText: 0x59BC, errTime: 0x59D0, stackCount: 0x5B48, dragPiece: 0x60EC, dragMove: 0x60F0, dragAttack: 0x60F4,
};
const CL = {bytes: 0x484, tribute: 0x20, vassalOf: 0x44, stances: 0x60, handCount: 0x3DC, hand: 0x3E8};
const CN = {bytes: 0xAC, owner: 0x0, level: 0x4, wonder: 0x14, target: 0xA8};
const CP = {dragging: 0x8, moved: 0x10, move: 0x18, attack: 0x1C, node: 0x20};
// the modes a territory click acts in while the diplomacy window is shown (on_left_click 0x00779BF0..0x00779C1C)
const CW_DIPLO_MODES = [3, 4, 5, 6, 8];
const cwFns = {};                     // NativeFunctions made by cwFn, one per map name and address

function cwFn(a, key, ret, args) {
  const v = (a.fn || {})[key];
  if (!v) throw new Error('campaign: no address for ' + key);
  const k = key + ':' + v;
  if (!cwFns[k]) cwFns[k] = new NativeFunction(va(v), ret, args, 'thiscall');
  return cwFns[k];
}

function cwI(p, off) { return p.add(off).readS32(); }

function cwCtx(a) {
  const cg = va(a.cg).readPointer();
  if (cg.isNull()) throw new Error('no campaign is loaded');
  const win = cg.add(CW.win).readPointer();
  if (win.isNull()) throw new Error('the campaign map is not up');
  const me = cwI(cg, CW.player);
  return {cg: cg, win: win, me: me, L: cg.add(CW.leaders).readPointer().add(me * CL.bytes),
          nodeCount: cwI(cg, CW.nodeCount)};
}

function cwNode(c, n) {
  if (!(n >= 0 && n < c.nodeCount)) throw new Error('no territory ' + n + ' (the map has ' + c.nodeCount + ')');
  return c.cg.add(CW.nodes).readPointer().add(n * CN.bytes);
}

function cwOwner(c, n) {
  // owner', the click's own rule: the node's owner, or its overlord when the owner is a vassal
  const o = cwI(cwNode(c, n), CN.owner);
  if (o < 0) return o;
  const over = cwI(c.cg.add(CW.leaders).readPointer().add(o * CL.bytes), CL.vassalOf);
  return over < 0 ? o : over;
}

function cwPiece(c, tribe, i) {
  const n = cwI(c.cg, CW.pieceCount + tribe * 0x1C);
  if (!(i >= 0 && i < n)) throw new Error('no army ' + i + ' (you have ' + n + ')');
  return c.cg.add(CW.pieceList + tribe * 0x1C).readPointer().add(i * 4).readPointer();
}

function cwShown(w) {
  // Window::is_visible 0x00A54740: flags bit 0 on the window and every parent
  for (let i = 0; !w.isNull() && i < 16; i++) {
    if (!(w.add(W_FLAGS).readU32() & 1)) return false;
    w = w.add(W_PARENT).readPointer();
  }
  return true;
}

function cwSafe(c) {
  // the safe point (docs/research/wire-ctw.md section 1): the map is the top modal window and its post-turn step is
  // not running (stack_count is raised only around ConquestWin::post_turn_processing)
  const m = st.modalPtr ? st.modalPtr.readPointer() : NULL;
  if (!m.equals(c.win)) throw new Error('a window is up over the map: answer it first (modal reads it, modal --press answers it)');
  if (cwI(c.win, CW.stackCount) !== 0) throw new Error('the map is busy with the turn (its post-turn step runs): try again in a moment');
}

function cwMapGate(c, mode) {
  // ConquestWin::on_left_click's own gate (0x00779BB7..0x00779C61), with mode the picking mode the click acts in
  if (cwI(c.cg, CW.retFromScen) >= 0 && mode !== 1 && mode !== 7 && mode !== 10) {
    throw new Error('the turn is being played (the other nations move): wait for your turn (campaign wait)');
  }
  if (cwI(c.cg, CW.gameEnd) !== 0) throw new Error('the campaign has ended');
  if (cwI(c.win, CW.nukeEffect) !== 0) throw new Error('a nuclear strike is playing on the map: wait for it');
  if (cwShown(c.win.add(CW.diploWin)) && CW_DIPLO_MODES.indexOf(mode) < 0) {
    throw new Error('the diplomacy window is open: campaign cancel closes it');
  }
  if (cwShown(c.win.add(CW.invadeWin))) {
    throw new Error('You are being invaded. You must resolve the battle before proceeding. (modal --press start, or bribe)');
  }
}

function cwPanelGate(c) {
  // ConquestIFace::on_button_clicked's gate (0x00762830, pseudocode lines 1-5) and its game_end test
  if (cwI(c.cg, CW.retFromScen) >= 0) throw new Error('the turn is being played (the other nations move): wait for your turn (campaign wait)');
  if (cwI(c.win, CW.picking) >= 0) throw new Error('a picking mode is on (' + cwI(c.win, CW.picking) + '): campaign cancel leaves it');
  if (cwI(c.win, CW.nukeEffect) !== 0) throw new Error('a nuclear strike is playing on the map: wait for it');
  if (cwI(c.cg, CW.gameEnd) !== 0) throw new Error('the campaign has ended');
}

function cwErrMark(c) { return c.win.add(CW.errTime).readU32(); }

function cwErrSince(c, mark) {
  // the line ConquestWin::add_error put on the map since mark, or null
  if (c.win.add(CW.errTime).readU32() === mark) return null;
  try { return stringText(c.win.add(CW.errText)) || null; } catch (e) { return null; }
}

function cwWithString(name, fn) {
  // a game String holding name, for the handlers that compare a button's name (on_button_clicked(String const &))
  const s = Memory.alloc(0x40);
  F.ctor(s, Memory.allocAnsiString(name));
  try { return fn(s); } finally { F.dtor(s); }
}

function cwPieceState(c, i) {
  const p = cwPiece(c, c.me, i);
  return {piece: i, node: cwI(p, CP.node), move: cwI(p, CP.move), attack: cwI(p, CP.attack), moved: cwI(p, CP.moved)};
}

function ctwMove(a) {
  // the two clicks of a move: pick the army up (on_left_click 0x00779FA2..0x0077A107: refused while moved != 0; else
  // piece.dragging = 1, win.dragging_piece = piece, win.dragging_move_node = piece.move_node, piece.move_node = -1,
  // and for the attacking piece the attack fields too) and drop it on the target (0x00779CC7..0x00779CFC:
  // ConquestPieces::drop_piece(tribe, piece, node, 0), thiscall on cg+0x31C, ret 0x10; then, unless a Teleport card
  // is being played, win.dragging_piece = -1). Dropping on the army's own node clears its move or attack (drop_piece's
  // LAB_007add28 path). drop_piece may ask (a war declaration, a truce, the dangerous-attack advice): a BasePop.
  const c = cwCtx(a);
  cwSafe(c);
  const mode = cwI(c.win, CW.picking);
  if (mode >= 0) throw new Error('a picking mode is on (' + mode + '): campaign cancel leaves it, or finish it');
  cwMapGate(c, mode);
  const target = a.node;
  cwNode(c, target);
  const piece = a.piece;
  const p = cwPiece(c, c.me, piece);
  const dp = cwI(c.win, CW.dragPiece);
  const teleport = cwI(c.cg, CW.teleport) !== 0;
  if (dp >= 0 && dp !== piece) {
    throw new Error(teleport ? 'a Teleport card waits for army ' + dp + ': move that army'
                             : 'army ' + dp + ' is picked up: campaign cancel puts it back');
  }
  if (dp < 0) {
    if (cwI(p, CP.moved) !== 0) {
      throw new Error('this army may not move this turn: armies gained during the current turn, or that performed an ' +
                      'overrun, may not move or support (the game\'s rule)');
    }
    p.add(CP.dragging).writeS32(1);
    c.win.add(CW.dragPiece).writeS32(piece);
    c.win.add(CW.dragMove).writeS32(cwI(p, CP.move));
    p.add(CP.move).writeS32(-1);
    if (piece === cwI(c.cg, CW.attackingPiece)) {
      c.win.add(CW.dragAttack).writeS32(cwI(p, CP.attack));
      p.add(CP.attack).writeS32(-1);
      c.cg.add(CW.attackingPiece).writeS32(-1);
      c.cg.add(CW.attackingTribe).writeS32(-1);
      c.win.add(CW.curCountry).writeS32(-1);
      c.win.add(CW.curLink).writeS32(-1);
    }
  }
  const mark = cwErrMark(c);
  // can_drop_army's answer code before the drop (ConquestNode::can_drop_army 0x007A6540, read-only: Atlas
  // conquest.html#moving), for the reply
  let code = null;
  try {
    code = cwFn(a, 'can_drop_army', 'int', ['pointer', 'int', 'int', 'int'])(
      cwNode(c, target), c.me, piece, piece === cwI(c.cg, CW.attackingPiece) ? 1 : 0);
  } catch (e) { code = null; }
  cwFn(a, 'drop_piece', 'int', ['pointer', 'int', 'int', 'int', 'int'])(c.cg.add(CW.pieces), c.me, piece, target, 0);
  if (cwI(c.cg, CW.teleport) === 0) c.win.add(CW.dragPiece).writeS32(-1);
  return Object.assign(cwPieceState(c, piece), {code: code, target: target, error: cwErrSince(c, mark),
                                                 arrow: cwI(c.win, CW.curLink) >= 0});
}

function cwEnter(a, c) {
  // turn a picking mode on as its button does: build_button through ConquestIFace::on_button_clicked 0x00762830
  // (ECX = win+0x101C: picking_node = 2), the diplomacy window's territory, vassal, peace, war and negotiate through
  // ConquestDiploWin::on_button_clicked 0x00748B30 (ECX = win+0x19D8: picking_node = 3..6 or 8 and
  // ConquestGame::set_diplo_targets(player, mode), which marks the targets' ConquestNode::card_target +0xA8)
  cwPanelGate(c);
  if (a.enter === 'build') {
    cwWithString('build_button', (s) => cwFn(a, 'iface_clicked', 'void', ['pointer', 'pointer'])(c.win.add(CW.iface), s));
    return;
  }
  if (a.enter === 'negotiate' && c.cg.add(CW.noNegotiation + 8).readU16() !== 0) {
    // ConquestDiploWin::update_visibility 0x007496D0 disables the negotiate button while no_negotiation_text is set
    throw new Error('this campaign has no negotiation (the diplomacy window\'s Negotiate button is disabled)');
  }
  cwWithString(a.enter, (s) => cwFn(a, 'diplo_clicked', 'void', ['pointer', 'pointer'])(c.win.add(CW.diploWin), s));
}

function cwTargetOf(c, nation) {
  // a marked territory of the nation (owner' as the click reads it), for the deals made on a nation
  for (let n = 0; n < c.nodeCount; n++) {
    if (cwI(cwNode(c, n), CN.target) !== 0 && cwOwner(c, n) === nation) return n;
  }
  return -1;
}

function ctwClick(a) {
  // a territory click in a picking mode (ConquestWin::on_left_click's switch, 0x0077A128 on): a.enter turns the mode
  // on first (cwEnter), a.mode is the mode the caller expects, a.node the territory or a.nation the nation whose marked
  // territory takes the click. The calls and their ECX are on_left_click's (disassembly 0x0077A18C..0x0077A9BF).
  const c = cwCtx(a);
  cwSafe(c);
  const before = cwI(c.win, CW.picking);
  let entered = false;
  if (a.enter && !(a.enter === 'build' && before === 2)) {
    if (before >= 0) throw new Error('a picking mode is on (' + before + '): campaign cancel leaves it first');
    cwEnter(a, c);
    entered = true;
  }
  const mode = cwI(c.win, CW.picking);
  const reset = () => { if (entered && cwI(c.win, CW.picking) === mode) c.win.add(CW.picking).writeS32(-1); };
  try {
    if (a.mode !== undefined && mode !== a.mode) {
      throw new Error(mode < 0 ? 'the game is not asking for this now (no picking mode is on)'
                              : 'the game is in picking mode ' + mode + ', not ' + a.mode);
    }
    cwMapGate(c, mode);
    let node = a.node;
    if (a.nation !== undefined && a.nation !== null) {
      node = cwTargetOf(c, a.nation);
      if (node < 0) throw new Error('no territory of that nation is highlighted for this: the game does not offer it now');
    }
    const N = cwNode(c, node);
    const marked = cwI(N, CN.target) !== 0;
    const over = cwOwner(c, node);
    const L = c.L;
    const mark = cwErrMark(c);
    const out = {mode: mode, node: node};
    const refuse = (msg) => { throw new Error(msg); };
    switch (mode) {
      case 1: {    // place an army: own (or ally's with ally_move) territory without one
        const own = over === c.me || (cwI(c.cg, CW.allyMove) !== 0 && over >= 0 &&
                    cwI(c.cg.add(CW.leaders).readPointer().add(over * CL.bytes), CL.stances + c.me * 4) === 2);
        const has = cwFn(a, 'has_army', 'int', ['pointer'])(N);
        if (!own) refuse('You must place armies in your own territories');
        if (has) refuse('Only one army may occupy a territory');
        cwFn(a, 'add_army', 'void', ['pointer', 'int', 'int'])(c.cg.add(CW.pieces), node, cwI(c.win, CW.overrun) === 0 ? 1 : 0);
        cwFn(a, 'find_links', 'int', ['pointer', 'int', 'int'])(c.cg, c.me, 0);
        if (!cwFn(a, 'need_new_armies', 'int', ['pointer'])(L)) {
          c.win.add(CW.picking).writeS32(-1);
          if (cwI(c.cg, CW.stepAi) !== 0) c.cg.add(CW.nextTribe).writeS32(1);
          out.done = true;
        }
        break;
      }
      case 7: {    // remove an army from an own territory
        if (over !== c.me) refuse('You must remove an army from your own territory');
        if (!cwFn(a, 'has_army', 'int', ['pointer'])(N)) refuse('You must select a territory with an army');
        cwFn(a, 'remove_army', 'void', ['pointer', 'int'])(c.cg.add(CW.pieces), node);
        c.win.add(CW.picking).writeS32(-1);
        if (cwI(c.cg, CW.stepAi) !== 0) c.cg.add(CW.nextTribe).writeS32(1);
        else cwFn(a, 'find_links', 'int', ['pointer', 'int', 'int'])(c.cg, c.me, 0);
        out.done = true;
        break;
      }
      case 2: {    // build: raise the level (the click's popup for too little tribute is given as the refusal line)
        if (!cwFn(a, 'can_buy_infra', 'int', ['pointer', 'int'])(L, node)) {
          if (over !== c.me) refuse('You may only upgrade your own territories.');
          const cost = cwFn(a, 'get_build_cost', 'int', ['pointer', 'int'])(L, node);
          if (cwI(L, CL.tribute) < cost) {
            refuse('You do not have enough Tribute to upgrade this territory\'s strength.  You need ' + cost + ' Tribute.');
          }
          refuse('Territories may not be upgraded beyond level ' + (cwI(c.cg, CW.levelCapAge) + 1) + '.');
        }
        out.cost = cwFn(a, 'get_build_cost', 'int', ['pointer', 'int'])(L, node);
        cwFn(a, 'buy_build', 'int', ['pointer', 'int'])(L, node);
        c.win.add(CW.picking).writeS32(-1);
        break;
      }
      case 3:      // buy a territory (its own refusal lines when not marked come from add_error)
        if (!marked) refuse('the game does not offer this territory for sale (it is not highlighted): a barbarian ' +
                            'one, another nation\'s capital, or not on your border');
        cwFn(a, 'propose_buy_territory', 'int', ['pointer', 'int', 'int'])(L, node, over);
        break;
      case 4:
        if (!marked) refuse('that nation is not highlighted for a vassal offer');
        cwFn(a, 'propose_buy_vassal', 'int', ['pointer', 'int'])(L, over);
        break;
      case 5:
        if (!marked) refuse('that nation is not highlighted for peace or an alliance');
        cwFn(a, 'propose_peace', 'int', ['pointer', 'int'])(L, over);
        c.win.add(CW.picking).writeS32(-1);
        break;
      case 6:
        if (!marked) refuse('that nation is not highlighted for a declaration of war');
        cwFn(a, 'declare_war', 'int', ['pointer', 'int', 'int'])(L, over, 0);
        c.win.add(CW.picking).writeS32(-1);
        break;
      case 8: {    // negotiate: the diplomacy window hides (vtable +0x14), then ConquestNegotiateWin::exec(owner', 0)
        if (!marked) refuse('that nation is not highlighted for negotiation');
        const dw = c.win.add(CW.diploWin);
        new NativeFunction(dw.readPointer().add(0x14).readPointer(), 'void', ['pointer'], 'thiscall')(dw);
        c.win.add(CW.picking).writeS32(-1);
        cwFn(a, 'negotiate_exec', 'int', ['pointer', 'int', 'pointer'])(c.win.add(0x1E84), over, NULL);
        break;
      }
      case 9:
        if (!cwFn(a, 'can_buy_nuke', 'int', ['pointer', 'int'])(L, node)) {
          if (over !== c.me) refuse('You may only place nuclear missiles in your own territory.');
          refuse('the game does not let you place a nuclear missile there now');
        }
        cwFn(a, 'buy_nuke', 'int', ['pointer', 'int'])(L, node);
        c.win.add(CW.picking).writeS32(-1);
        break;
      default:
        throw new Error(mode < 0 ? 'no picking mode is on: nothing to click a territory for'
                                 : 'picking mode ' + mode + ' has no engine route here (10 nuclear targets: a click)');
    }
    out.error = cwErrSince(c, mark);
    out.after = cwI(c.win, CW.picking);
    return out;
  } finally {
    // a mode this call turned on is left as the window's Close (or the build button again) leaves it: the panel and
    // the army clicks work only with no picking mode on
    reset();
  }
}

function ctwCard(a) {
  // play a strategic card from the hand: the hover (ConquestMouseover::set_bonus_card 0x0076BD80 ->
  // ConquestGame::set_card_targets(player, index, 0), ECX = cg, which marks card_target), the card click
  // (ConquestIFace::on_left_click 0x00761FE0: refused while ret_from_scen >= 0, game_end, or picking mode 1 or 10;
  // a strategic card (type data +0x3C) is armed only while no_negotiation_text is empty: picking_node = 0,
  // selected_card = index), then the territory click in mode 0 (marked: ConquestGame::play_strategic_card(player,
  // index, node), ret 0xC). Build Wonder opens ConquestWonderWin, Talleyrand and Fouche pop-ups, after them
  // ConquestRewardWin. A card already armed (Fouche's second territory) skips the hover and the arming.
  const c = cwCtx(a);
  cwSafe(c);
  const mode = cwI(c.win, CW.picking);
  const idx = a.card;
  const n = cwI(c.L, CL.handCount);
  if (!(idx >= 0 && idx < n)) throw new Error('no card ' + idx + ' in your hand (you hold ' + n + ')');
  const type = cwI(c.L.add(CL.hand).readPointer().add(idx * 0x10), 4);
  const data = c.cg.add(CW.cardTypes).readPointer().add(type * 0x58);
  const armed = mode === 0 && cwI(c.win, CW.selectedCard) === idx;
  if (!armed) {
    if (cwI(c.cg, CW.retFromScen) >= 0) throw new Error('the turn is being played (the other nations move): wait for your turn');
    if (cwI(c.cg, CW.gameEnd) !== 0) throw new Error('the campaign has ended');
    if (mode === 1 || mode === 10) throw new Error('the game is asking for something else first (picking mode ' + mode + ')');
    if (cwI(data, 0x3C) === 0) throw new Error('not a strategic card: it is played in a battle (campaign pick in the cards window before one)');
    if (c.cg.add(CW.noNegotiation + 8).readU16() !== 0) throw new Error('this campaign does not let strategic cards be played');
    c.win.add(CW.picking).writeS32(-1);
    c.win.add(CW.selectedCard).writeS32(-1);
    cwFn(a, 'set_card_targets', 'int', ['pointer', 'int', 'int', 'pointer'])(c.cg, c.me, idx, NULL);
    c.win.add(CW.picking).writeS32(0);
    c.win.add(CW.selectedCard).writeS32(idx);
  }
  const disarm = () => { c.win.add(CW.picking).writeS32(-1); c.win.add(CW.selectedCard).writeS32(-1); };
  try {
    cwMapGate(c, 0);
  } catch (e) { disarm(); throw e; }
  const node = a.node;
  const N = cwNode(c, node);
  if (cwI(N, CN.target) === 0) {
    const over = cwOwner(c, node);
    disarm();
    if (type === 1 && over === c.me && cwI(N, CN.wonder) >= 0) throw new Error('Only one Wonder can be built in a territory.');
    throw new Error('Card must be played in a highlighted territory');
  }
  const mark = cwErrMark(c);
  cwFn(a, 'play_strategic_card', 'void', ['pointer', 'int', 'int', 'int'])(c.cg, c.me, idx, node);
  return {card: idx, type: type, node: node, error: cwErrSince(c, mark), after: cwI(c.win, CW.picking),
          teleport: cwI(c.cg, CW.teleport) !== 0, drag: cwI(c.win, CW.dragPiece)};
}

function ctwPick(a) {
  // a choice in the window the game opened, which only a pointer makes there, then its OK:
  // - ConquestPickCardWin (win+0x4B44, a bought card): index +0x4DC = 0..2 (on_left_click 0x007583E0 writes it), then
  //   on_button_clicked 0x00758270 ("okay" closes when index >= 0);
  // - ConquestWonderWin (win+0x2E5C, the Build Wonder card): t +0x4AC = avail_wonders[i] (SimpleArray +0x4B0: count
  //   +0x4B4, data +0x4C0; on_left_click 0x0075B3D0 writes it), then on_button_clicked 0x0075B1D0 ("okay");
  // - ConquestCardWin (win+0x4678, tactical cards before a battle): the hand card i moves between the available list
  //   (avail_cards +0x480: count +0x484, data +0x490; scroll cur_avail +0x4C0) and the chosen one (select_cards +0x49C:
  //   count +0x4A0, data +0x4AC; cur_select +0x4C4) by the two spot calls a double click makes, slot indices, no
  //   pixels: on_spot_left_click 0x00746E70 then on_spot_left_double_click 0x00746DA0 (thiscall(slot, list, rect)).
  //   The single click is ignored for 350 ms after a double click (double_click_time +0x4C8).
  const c = cwCtx(a);
  const m = st.modalPtr.readPointer();
  const i = a.choice;
  if (m.equals(c.win.add(CW.pickWin))) {
    if (!(i >= 0 && i < 3)) throw new Error('choose card 0, 1 or 2');
    m.add(0x4DC).writeS32(i);
    cwWithString('okay', (s) => cwFn(a, 'pick_clicked', 'void', ['pointer', 'pointer'])(m, s));
    return {window: 'ConquestPickCardWin', choice: i};
  }
  if (m.equals(c.win.add(CW.wonderWin))) {
    const n = cwI(m, 0x4B4);
    if (!(i >= 0 && i < n)) throw new Error('choose a wonder 0..' + (n - 1));
    m.add(0x4AC).writeS32(cwI(m.add(0x4C0).readPointer(), i * 4));
    cwWithString('okay', (s) => cwFn(a, 'wonder_clicked', 'void', ['pointer', 'pointer'])(m, s));
    return {window: 'ConquestWonderWin', choice: i, wonder: cwI(m, 0x4AC)};
  }
  if (m.equals(c.win.add(CW.cardWin))) {
    const find = (cnt, data) => {
      const k = cwI(m, cnt);
      const p = m.add(data).readPointer();
      for (let j = 0; j < k; j++) if (cwI(p, j * 4) === i) return j;
      return -1;
    };
    let list = 0;
    let at = find(0x484, 0x490);
    if (at < 0) { list = 1; at = find(0x4A0, 0x4AC); }
    if (at < 0) throw new Error('card ' + i + ' of your hand is not in this window\'s lists (only tactical cards are)');
    if (cwI(m, 0x478) >= 0) m.add(0x478).writeS32(-1);
    const tg = findExport(['winmm.dll', 'kernel32.dll'], 'timeGetTime');
    if (tg && ((new NativeFunction(tg, 'uint', [], 'stdcall')() - m.add(0x4C8).readU32()) | 0) <= 0x15D) {
      throw new Error('too soon after the last card: try again in half a second');
    }
    const slot = at - cwI(m, list === 0 ? 0x4C0 : 0x4C4);
    cwFn(a, 'card_spot', 'int', ['pointer', 'int', 'int', 'pointer'])(m, slot, list, NULL);
    cwFn(a, 'card_spot_double', 'int', ['pointer', 'int', 'int', 'pointer'])(m, slot, list, NULL);
    const moved = list === 0 ? find(0x4A0, 0x4AC) >= 0 : find(0x484, 0x490) >= 0;
    return {window: 'ConquestCardWin', choice: i, chosen: list === 0 ? moved : !moved, moved: moved};
  }
  throw new Error('no choice to make: the window up is not a card, wonder or battle-card choice');
}

function ctwCancel(a) {
  // the right click (ConquestWin::on_right_click 0x00779B20, thiscall(x, y), ret 8: leaves modes 0, 2, 8, 9 and puts
  // a picked-up army back), the diplomacy window's Close (ConquestDiploWin::on_button_clicked "close": hide,
  // pending_close, picking_node = -1) when that window is shown, and picking_node = -1 for modes 3..6 (what Close
  // writes). Modes 1 and 7 are the game's own questions: the right click leaves them too, so they stay.
  const c = cwCtx(a);
  cwSafe(c);
  const before = {mode: cwI(c.win, CW.picking), drag: cwI(c.win, CW.dragPiece)};
  cwFn(a, 'right_click', 'void', ['pointer', 'int', 'int'])(c.win, 0, 0);
  let closed = false;
  if (cwShown(c.win.add(CW.diploWin))) {
    cwWithString('close', (s) => cwFn(a, 'diplo_clicked', 'void', ['pointer', 'pointer'])(c.win.add(CW.diploWin), s));
    closed = true;
  }
  const m = cwI(c.win, CW.picking);
  if (m >= 3 && m <= 6) c.win.add(CW.picking).writeS32(-1);
  return {before: before, after: {mode: cwI(c.win, CW.picking), drag: cwI(c.win, CW.dragPiece)}, closed: closed};
}
// ---- end of Campaign
