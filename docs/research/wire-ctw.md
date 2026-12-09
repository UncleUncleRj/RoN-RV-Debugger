# Play-by-Wire on the Conquer the World map: the engine facts (2026-12-09)

For Play-by-Wire. Static reading of the stock exe (0x6674863F) with `ron.py` (pseudocode, disassembly) and rise.pdb
(`pdb_types.py`), starting from the Atlas (`re/conquest.html`, `re/conquest-map.html`), cited, not repeated. Each line
names its evidence. "Live" marks what a run must confirm. Names are rise_z.map's.

## 1. The loop while the campaign map is up, and where a job runs

- The map is a modal window on run_solo's stack: `Game::run_solo` 0x00587830 constructs a `ConquestWin` (0x6F24 bytes)
  as a local and calls `ConquestWin::exec` 0x0077B770 (pseudocode). No exe global names it, but
  `ConquestGame::conquest_win` (`[GameAccess::conquest_game 0x00C0617C] + 0x1328`, pdb) points at it; windows read it
  that way (`ConquestDiploWin::on_button_clicked` 0x00748B6E..0x00748B76, disassembly).
- `ConquestWin::exec` sets `Window::modal_idle_func = ConquestWin::modal_idle` (exec line 44), runs
  `Window::set_modal(Window*)` 0x0043C6F0 (twice: an intro window, then the map, exec lines 223 and 265), and puts back
  `System::modal_idle` on return (line 267) (pseudocode).
- The modal loop is `Window::set_modal(int,std::function<int(void)>,Window*)` 0x00A55460: it pushes the window on
  `Window::modal_stack` (count `Window::modal_count`, at most 4), sets `Window::modal`, and loops calling
  `Window::modal_idle_func` until `quit` or the window leaves the stack (pseudocode lines 24-99).
- `ConquestWin::modal_idle` 0x00775D70 -> `ConquestWin::on_modal_idle` 0x00775BE0 (fastcall, ECX = the map window),
  each pass, only while `ConquestGame+0x840` != 0 (the map's territory count, `conquest_countries.countries` length;
  pdb) (pseudocode):
  1. if `invade_win` (ConquestGame+0xEC) is set: clears it and runs `ConquestInvadeWin::exec` (a nested modal loop);
  2. `check_mouseover`, `check_scroll`, then **`System::modal_idle` 0x005994A0**: rondbg's pump point
     (agent.js 1290-1292) already runs here, so jobs run on the CtW map with no new hook;
  3. `stack_count` (ConquestWin+0x5B48, pdb) += 1; if it is now > 1 (a nested modal loop inside step 4) it drops back
     and returns;
  4. the once-per-campaign ConquestDirectionWin (instructions_shown +0xF0), then **`ConquestWin::post_turn_processing`
     0x00775830** every pass (it acts only when the turn has been ended, section 3), then `stack_count` -= 1, `did_draw`
     (+0x5B44) = 1.
- Every nested campaign window (diplomacy, negotiate, card, reward, news, ...) runs its own `Window::set_modal` loop
  with the same `modal_idle_func` still installed, so `System::modal_idle` (the pump) keeps running under them too
  (inferred from the single global `Window::modal_idle_func`; exec does not change it for nested windows).
- `Game::loop` does not run on the map (it runs only inside `Game::run`, the battle; run_solo line 377). agent.js's
  `Game::loop` hook is silent here; `System::modal_idle` is the one pump (pseudocode).
- **Safe point for a job**: in the pump (System::modal_idle) when `Window::modal == [ConquestGame+0x1328]` (the map
  itself is the top modal window, no nested window open) and `ConquestWin.stack_count (+0x5B48) == 0` (not inside
  post_turn_processing's nested windows; the outer on_modal_idle increments it only after the pump returns) and
  `picking_node (+0xE48) == -1` and `dragging (+0x60E8) == 0`. **Corrected 2026-12-09:** a job that opens a window
  (a game prompt) runs that window's modal loop with **no pump at all**: a job runs inside our System::modal_idle hook,
  and Frida hooks do not fire inside a hook callback (agent.js says so twice), so nothing could answer the window.
  Such a call must be a **deferred call** (agent.js "Deferred calls"): it runs from a one-shot thread timer that the
  game's own message loop dispatches, outside every hook, so the window it opens pumps as usual and the next deferred
  call (a button press) runs nested inside that window's loop and answers it. Live 2026-12-09: TopMenu Exit, then the
  nested "Exit to Windows" pop-up's Cancel; in a battle, the game menu's Resign Game, then the "Resign" pop-up's Cancel.
- Window globals for the checks: `Window::modal`, `Window::modal_stack`, `Window::modal_count` (rise_z.map; addresses:
  `ron.py name`), already read by rondbg's `isModal()`.

## 2. The game's own popups (BasePop): how a job answers one

- Every Yes/No question on the map (declare war, break a truce, the dangerous-attack questions, quit) is a `BasePop`:
  `Popup::init(0x40)` 0x007C1C10, button texts set by `ConquestWin::set_popups_yes` 0x00777890 ("Yes"/"No") or
  `set_popups_ok` 0x007777F0 ("Ok"/"Cancel"), then `BasePop::exec` 0x0052D970 (`?exec@BasePop@@QAEJHP6AHXZ@Z`,
  thiscall, ret 8, returns long `[popup+0x288]`) (pseudocode, disassembly 0x0052EA6D/0x0052EA92).
- `BasePop::exec` runs a modal loop (vtable+0x3C0, the set_modal entry) and keeps `BasePop::current_popup` 0x00E33530
  (rise_z.map) pointing at the open popup; `Window::modal_idle_func` stays `ConquestWin::modal_idle`, so the pump keeps
  running while the popup is up. `current_popup = this` is stored at 0x0052E974 just before the modal call
  (0x0052E9D4) and the previous value put back at 0x0052E9DF (disassembly), so it names the open popup during its loop.
- Buttons (disassembly 0x0052E307, 0x0052E623): the OK/first button has id -1, the cancel/second button id -2, extra
  buttons ids from a table. `BasePop::on_button_clicked` 0x0052F730 (`?on_button_clicked@BasePop@@UAEXH@Z`,
  thiscall, `this` = popup, one int = the button id, ret 4) sets `[+0x288]` (0 with no list box; -1 for id -2 when
  flag 0x40 is set, which `Popup::init(0x40)` gives) and ends the modal loop (vtable+0x3C4) (pseudocode).
- So from a job: `BasePop::on_button_clicked(current_popup, -1)` = Yes/Ok (exec returns 0, callers test `< 0` for No);
  `(current_popup, -2)` = No/Cancel (exec returns -1) (pseudocode; inferred mapping of the 0x40 flag, Live).
- Sequence for a call that opens a popup (**corrected 2026-12-09**): run it as a deferred call (section 1), not a job.
  The call blocks inside BasePop::exec; that loop's System::modal_idle pump runs (we are outside every hook), so a
  second deferred call, a press of the popup's button (agent.js `press`: the button's on_left_click, which ends in
  `on_button_clicked` with its id), answers it; then the first call returns. A popup opened from inside a job has no
  pump, so a job must never make a call that can prompt. Where the game has a quiet path (below), prefer it.

## 3. Move or attack with an army

Atlas: `conquest.html#moving` (can_drop_army's codes and texts, the two dangerous-attack questions, truce break,
process_moves after the turn), `conquest-map.html#picking` (picking_node), `#pieces` (ConquestPiece).

- Data: the nation's armies are `PtrArray<ConquestPiece>` at `ConquestPieces::lists[tribe]`; the piece pointer is
  `[[cg + tribe*0x1C + 0x330] + piece*4]` (cg = `[0x00C0617C]`; ConquestPieces at cg+0x31C, lists at +4, the array's
  data pointer at +0x10; pdb + drop_piece pseudocode). `ConquestPiece` 0x30 (pdb): `type` +4, `dragging` +8,
  `visible` +0xC, `moved` +0x10 (an army gained or that overran this turn: may not move), `dir` +0x14, `move_node`
  +0x18, `attack_node` +0x1C, `node` +0x20, `loc` +0x24. The chosen attack: `ConquestGame.attacking_piece` +0xDC,
  `attacking_tribe` +0xE0; the window keeps the arrow in `+0xE30` and its link index in `+0xE34`.
- The click does two halves (ConquestWin::on_left_click 0x00779B90, pseudocode lines 69-131):
  1. **Pick up** (first click on an own army, `ConquestPieces::check_mouse` 0x007AE450 finds it): refused while
     `moved` != 0 ("Armies gained during the current turn may not move or support." or "...performed an overrun...");
     else `piece.dragging = 1`, `win.dragging_piece (+0x60EC) = piece`, `win.dragging_move_node (+0x60F0) =
     piece.move_node`, `piece.move_node = -1`; if it is the attacking piece also `win.dragging_attack_node (+0x60F4) =
     piece.attack_node`, `piece.attack_node = -1`, `cg.attacking_piece/attacking_tribe = -1`, `win+0xE30/+0xE34 = -1`;
     sound 0xCC.
  2. **Drop** (second click on a territory, `ConquestCountries::country_pick`): `ConquestPieces::drop_piece`
     0x007AD6C0 (`?drop_piece@ConquestPieces@@QAEHHHHH@Z`, thiscall, ECX = cg+0x31C, args (tribe = cg.player_tribe
     [cg+4], piece index, target node, 0), ret 0x10, returns 1); then, unless a teleport card is being played
     (cg+0x15C), sound 0xCD and `dragging_piece = -1` (disassembly 0x00779CC7..0x00779CFC).
- drop_piece reads the window's `dragging_move_node`/`dragging_attack_node` (+0x60F0/+0x60F4, refs census: only
  on_left_click writes them besides drop_piece itself, which clears both), and `ConquestNode::can_drop_army` 0x007A6540
  (`?can_drop_army@ConquestNode@@QAEHHHH@Z`, thiscall on the target node, args (tribe, piece, piece ==
  cg.attacking_piece), ret 0xC) reads them too (refs 0x007A6584, 0x007A6593). So **a wire move must do both halves**:
  replay the pick-up writes exactly as on_left_click does (they are the click's own state, not a shortcut), then call
  drop_piece. Calling drop_piece without the pick-up would test can_drop_army against a stale drag state (code-read).
  `ConquestWin::on_left_click` itself takes pixels (mouse_to_xy_plane, country_pick), so it is not the wire entry.
- Refusals: can_drop_army's code (Atlas table); drop_piece shows each as `ConquestWin::add_error` 0x0076C7B0 (a timed
  line on the map, no popup) and returns 1 with the piece put back (LAB_007add28 path: dropped on its own node). A
  wire job can call can_drop_army first (read-only per the Atlas: answer codes) for a one-line refusal.
- Results: code 1 (move): `piece.move_node = target` (+0x18); the move happens at the end of the turn
  (`ConquestPieces::process_moves` 0x007AD340, Atlas). Code 2 (attack): `piece.attack_node = target` (+0x1C),
  `piece.move_node = -1`, `cg.attacking_tribe = player`, `cg.attacking_piece = piece`, `win+0xE30 = target`,
  `win+0xE34 = ConquestGame::find_link_index(...)` (pseudocode lines ~340-360). Read these to confirm.
- Questions: for codes 2, -7, -8 and only when arg 4 == 0 and tribe == player, `ConquestPieces::dangerous_attack_checks`
  0x007AC180 (thiscall, (tribe, piece, target)) may ask the two Atlas questions (BasePop Yes/No; a nonzero return
  cancels). **Arg 4 = 1 skips them** (the game itself passes 1 when it re-enters after a declared war or a broken
  truce); they are advice, not rules, so the wire may pass 1 and do its own check (but it then also skips the
  once-per-campaign `shown_dangerous_attack` +0xD8 flag; harmless).
- Code -7 (not at war): drop_piece calls `ConquestLeader::declare_war` 0x007A1110 (`?declare_war@ConquestLeader@@QAEHHH@Z`,
  thiscall on the player's ConquestLeader `[cg+0x198] + tribe*0x484`, args (target tribe, 0), ret 8). With arg 2 == 0
  and the caller the player it **always asks** "Do you wish to declare war on the $TRIBE0? ... cost $NUM0 tribute"
  (or the ally / police-action / superpower variants; or an OK-only "You do not have enough tribute ..." and returns 0)
  (pseudocode lines 21-115). Yes: pays `get_war_cost`, `ConquestLeader::set_war`, returns 1; drop_piece then re-runs
  with arg 4 = 1. Arg 2 != 0 declares war **free and silent**: never use it (it skips the price).
  Wire options: (a) call declare_war(target, 0) as its own action, answering its popup Yes (section 2), then the
  drop finds war (code 2); (b) let drop_piece ask and answer the popup. Both are the click's path.
- Code -8 (tribute truce): a Yes/No BasePop "...may be broken for a tribute payment of $NUM1. Do you wish to break
  it?" (or an add_error line when the player cannot pay); Yes pays 3x, clears the truce both ways
  (`ConquestLeaders::adjust_attitudes`) and re-runs with arg 4 = 1 (pseudocode). No: nothing changes.
- What the click does that the call does not: only sounds (0xCC pick, 0xCD drop) and `hide_help_pointer`; no news
  item for a move or attack choice (the news records the battle, process_results). Nothing the game needs later.
- Undo an attack or move: pick the piece up and drop it on its own node (the drop-on-origin path clears move/attack).

## 4. The side panel's buttons: one entry point for most actions

- The panel is `ConquestIFace` embedded in the map window at `ConquestWin+0x101C` (`iface`, pdb). Its handler
  `ConquestIFace::on_button_clicked` 0x00762830 (`?on_button_clicked@ConquestIFace@@UAEXABVString@@@Z`, thiscall,
  ECX = win+0x101C, one arg = `const String&` the button's name, ret 4) dispatches by name (Atlas
  `conquest-map.html#panel` lists the names). **Calling it with a `String` holding the name is exactly the click**:
  same function, same checks. rondbg already constructs game Strings (agent.js `F.ctor`/`F.dtor`, `string_ctor`).
- Its gate (pseudocode lines 20-25): nothing happens unless `picking_node (win+0xE48) < 0` and `nuke_effect
  (win+0xE40) == 0` and (`cg.ret_from_scen (+0xBC) < 0` or the name is `options_button`). start/diplo/build/card also
  need `cg.game_end (+0x40) == 0`. A wire job can test the same fields first for a one-line refusal.
- Every branch plays a UI sound (SoundGlobal::play 0xD9, 0x146/0x147, ...): harmless.

## 5. End the turn

- Button `start_button` with no attack chosen (`win+0xE30 < 0` or `win+0xE34 < 0`) calls `ConquestGame::end_turn`
  0x00792700 (`?end_turn@ConquestGame@@QAEXXZ`, thiscall, ECX = cg, no args, ret 0) (pseudocode IFace lines ~250).
  ConquestWin::on_button_clicked (the brief's guess) is not the path; the panel is.
- end_turn **always asks** (BasePop Yes/No): "Are you sure you wish to end this turn without fighting a battle?  If
  you do not fight, you will gain $NUM0 tribute from your surplus military budget." Answer with
  `BasePop::on_button_clicked(current_popup, -1)` (section 2). No: nothing changes.
- Yes: the player's tribute (`ConquestLeader+0x20`) += min((turns_skipped+1) x ctw_no_attack_bonus, cap), doubled
  with card 0x14 (Antipater); `cg.turns_skipped (+0x28)` += 1; `cg.ret_from_scen (+0xBC) = 0`; `cg.return_to_node
  (+0x104) = -1`; `cg+0x5EC/+0x604/+0x638 = 0`; arrow `win+0xE30/+0xE34 = -1` (pseudocode lines 55-75).
- The turn itself runs on the **next** idle pass, not in end_turn: `ConquestWin::post_turn_processing` (from
  on_modal_idle) sees `ret_from_scen >= 0`: places new armies, process_moves, check_elimination,
  check_continent_capture, the post_turn script, check_income, then `ConquestGame::return_from_scen` (the computer
  nations' turns), post_ai script, then `ret_from_scen = -1`, `post_turn_proc (+0xC0) = 1`, which next pass saves the
  campaign (`ConquestGame::save_game(1,1)`, skipped while picking_node is 1 or 7) and opens `ConquestNewsWin::exec(1)`
  when the news preference is on (pseudocode post_turn_processing lines 14-131).
- **"The player's turn is ready"** = `cg.ret_from_scen == -1` and `cg.post_turn_proc == 0` and no nested window
  (`Window::modal == win`) and `picking_node == -1`. A job ending the turn should wait for that (several idle passes,
  and the windows of section 10 in between).
- Computer attack on the player: return_from_scen sets `cg.invade_win (+0xEC)`; on_modal_idle opens
  `ConquestInvadeWin::exec` 0x0074E900 (section 9).

## 6. Territory clicks: what each picking mode calls

Atlas: `conquest-map.html#picking` (the modes and who sets them). The territory click is `ConquestWin::on_left_click`
0x00779B90 (thiscall, (x, y) pixels: `RenderWindow::mouse_to_xy_plane` + `ConquestCountries::country_pick`), so a wire
job calls the function each mode's branch calls, with the node index, after the same test (pseudocode lines 215-560,
ECX setups from disassembly). `L` = the player's leader `[cg+0x198] + cg.player_tribe*0x484`; `owner'` = the node's
owner, or its overlord when the owner is a vassal (the click's own rule); `marked` = `ConquestNode+0xA8` != 0.

| Mode | Test the click makes | Call | After |
|---|---|---|---|
| 0 card | marked | `ConquestGame::play_strategic_card` 0x0078F3C0 (ECX = cg; tribe, `win.selected_card` +0xE4C, node; ret 0xC) | section 7 |
| 1 place army | owner' == player (or ally with ally_move), `ConquestNode::has_army` == 0 | `ConquestPieces::add_army` 0x007AE6A0 (ECX = cg+0x31C; node, `win+0xE50 == 0`; ret 8), then `ConquestGame::find_available_links`, `ConquestLeader::need_new_armies` 0x007A01E0 (ECX = L) | while armies remain the mode stays 1; else `picking_node = -1` and `cg.next_tribe (+0xC4) = 1` (resumes the post-turn) |
| 2 build | `ConquestLeader::can_buy_infra` 0x007A1770 (ECX = L; node; ret 4) | `ConquestLeader::buy_build` 0x007A0260 (ECX = L; node; ret 4) | `picking_node = -1`; refusals: an OK popup "You do not have enough Tribute ... You need $NUM0" (get_build_cost 0x007A1B30), or add_error lines (level cap, not own) |
| 3 buy territory | marked | `ConquestLeader::propose_buy_territory` 0x007A0800 (ECX = L; node, owner'; ret 8) | its own popups (section 8) |
| 4 vassal | marked | `ConquestLeader::propose_buy_vassal` 0x007A03C0 (ECX = L; owner'; ret 4) | section 8 |
| 5 peace/ally | marked | `ConquestLeader::propose_peace` 0x007A0C20 (ECX = L; owner'; ret 4) | `picking_node = -1` |
| 6 war | marked | `ConquestLeader::declare_war` 0x007A1110 (ECX = L; owner', 0; ret 8) | `picking_node = -1`; asks Yes/No (section 3) |
| 7 remove army | owner' == player and has_army | `ConquestPieces::remove_army` 0x007AE8E0 (ECX = cg+0x31C; node; ret 4) | `picking_node = -1`, find_available_links, `cg.next_tribe = 1` |
| 8 negotiate | marked | hide diplo_win (win+0x19D8 vtable+0x14), `picking_node = -1`, `ConquestNegotiateWin::exec` 0x00751F00 (ECX = win+0x1E84; owner', 0; ret 8) | section 8 |
| 9 buy nuke | `ConquestLeader::can_buy_nuke` 0x007A1550 | `ConquestLeader::buy_nuke` 0x007A15E0 (ECX = L; node) | `picking_node = -1`, sound 0x16D |
| 10 nuke target | `ConquestGame::can_target_nuke` 0x00794540 == 0 | inline bookkeeping (adds the node to the target list, decrements a stored nuke, may set `nuke_effect` +0xE40 = 1) | open: the launch is inline in on_left_click, no single callee; a wire nuke needs that block replayed or a click |

- Modes 3-6 and 8 are entered by the diplomacy window's buttons (section 8), which also mark targets
  (`ConquestGame::set_diplo_targets` 0x007956C0); mode 2 by `build_button`, mode 8 by `diplo_button`, mode 0 by a click
  on a card in the panel (section 7), mode 1 by the post-turn `place_new_armies`, mode 7 by code computing it.
- Before calling, a wire job sets nothing itself: it presses the button (section 4) that turns the mode on and marks
  targets, checks `marked` on its node, then makes the mode's call and the same `picking_node = -1` write the click
  makes after it (that write is the click's own UI state; mode 1's continuation write `cg.next_tribe = 1` likewise).
- The map click's own gate (on_left_click lines 36-54): while `ret_from_scen >= 0` only modes 1, 7, 10 work; nothing
  while `game_end` or `nuke_effect`; while diplo_win is visible only modes 3-6 and 8. A wire job tests the same.
- Leaving a mode without choosing: right click (`ConquestWin::on_right_click` 0x00779B20) or the same button again
  (build_button toggles mode 2). open: on_right_click's exact reset not read.

## 7. Bonus cards

Atlas: `conquest.html#cards` (prices, deck, PickCardWin), `#strategic-cards` (each type's effect), `#tactical-cards`.

- **Hand**: `ConquestLeader.bonus_cards` +0x3D8 (`ObjectArray<ConquestBonusCard>`: count +0x3DC, list pointer +0x3E8;
  each card 0x10: `type` +4, `max_amt` +8, `amount`/`tribe`/`tech_cat` +0xC) and `bonus_cards_selected` +0x424
  (`DynamicBitMask`, bits +0x424, ptr +0x42C) (pdb).
- **Buy** (if the campaign allows): button `random_card` -> `ConquestLeader::buy_bonus_card` 0x007A1B60
  (`?buy_bonus_card@ConquestLeader@@QAEHXZ`, ECX = L, ret 0) -> `ConquestPickCardWin::exec` 0x00758A80 (modal) with 3
  cards in `pick_win.choices` (ConquestWin+0x4B44, choices +0x4AC, 3 x 0x10); the choice is `pick_win.index` +0x4DC;
  `ConquestPickCardWin::on_button_clicked` 0x00758270 (String) "okay" closes when index >= 0, "cancel" sets -1. The price
  is taken after the window closes (buy_bonus_card line 59: tribute -= cost) (pseudocode). The index is set by a click
  on a card (on_left_click 0x007583E0, pixels): open: a wire pick must write `index` (0..2, UI selection state) or
  replay the click's rect test; flag for the design. Earning cards: only from battles/territories (VictoryWin), no
  player action.
- **Play a strategic card** (three clicks: hover, card, territory):
  1. hover: `ConquestGame::set_card_targets` 0x00791310 (`?set_card_targets@ConquestGame@@QAEHHHPAV?$SimpleArray@H@@@Z`,
     ECX = cg; player tribe, hand index, 0; ret 0xC) marks `ConquestNode+0xA8` (ConquestMouseover::set_bonus_card
     0x0076BD80 calls it only while picking_node < 0);
  2. click on the card (`ConquestIFace::on_left_click` 0x00761FE0, pixels): refused while `ret_from_scen >= 0`,
     `game_end`, or picking_node 1 or 10; a strategic card (category DATA +0x3C != 0, `is_strategic`) is armed only
     when the campaign's `no_negotiation_text` is empty (`*(short*)(cg+0x7A8)`, its curr_len; pdb): writes
     `picking_node = 0`, `selected_card = index` (pseudocode lines 130-140). A wire job makes the same two writes.
  3. territory: mode 0 row above. play_strategic_card checks nothing about marks itself: the click checks `marked`.
     Refusals from the click: "Only one Wonder can be built in a territory.", the Treachery (type 6) texts, "Card must
     be played in a highlighted territory" (add_error lines).
- After any card: removed from the hand, news `ConquestNews::add_bonus_card`, `selected_card = -1`, `picking_node =
  -1` (unless 1) (pseudocode 440-465). Sounds per type.
- **Second picks**:
  - BUILD_WONDER (1): for the player opens `ConquestWonderWin::exec` 0x0075C0A0 (modal; `wonder_win` = ConquestWin+0x2E5C);
    the choice is `wonder_win.t` +0x4AC (read back as win+0x3308); `ConquestWonderWin::on_button_clicked` 0x0075B1D0
    "okay" closes when t >= 0, "cancel" sets -1; the list is `avail_wonders` +0x4B0. Then the node's wonder (+0x14) is
    set and ConquestRewardWin opens ("Wonder Built!"). The selection is a click in the list (pixels): open: write t from
    avail_wonders (UI state) or replay the list click.
  - TELEPORT (15): play_strategic_card itself does the pick-up (same writes as section 3's pick-up for the army on that
    node), sets `playing_teleport_card` +0x15C = 1 and `free_move` +0x134 = 1; the next territory click is a normal
    drop (`drop_piece`, section 3), which on the drop-on-target path clears both, takes the card from the hand and adds
    the news item (drop_piece lines 200-260). So teleport = play_strategic_card(node with own army) then drop_piece.
  - FOUCHE (34): first call stores `fouche_tribe` +0x154 = owner', re-marks targets and leaves picking_node 0; the
    second call (another nation's territory) sets war between them and shows an OK-only popup (`Popup::init(0)`,
    "Advisor Fouch has manipulated ...") to answer with id -1.
  - TALLEYRAND (35): a BasePop with custom buttons (`BasePop::button` 0x0052CBD0, ids 1, 2, 3 in the order added) read
    back from `popup+0x1764` (the global `popup` 0x00EB4FD0, +0x1764 = the id passed to on_button_clicked): at war: 1
    "Ally", 2 "Cancel"; at peace: 1 "Pick a fight!", 2 "Ally", 3 "Cancel"; allied: 1 "Pick a fight!", 2 "Cancel".
    Ally -> `ConquestLeader::set_ally(tribe,1)`, fight -> `set_war(tribe,1)`, remembered in `talleyrand_diplo_tribe`
    +0x14C / `talleyrand_diplo_state` +0x150 for the undo next round (pseudocode 332-400). Answer:
    `BasePop::on_button_clicked(current_popup, n)`.
- **Tactical cards before a battle**: `ConquestCardWin::exec` 0x00748470 (modal; `card_win` = ConquestWin+0x4678; opened
  by start_button, section 9; skipped when the campaign has no tactical cards, cg+0x34 == 0). Lists `avail_cards`
  +0x480 and `select_cards` +0x49C (`SimpleArray<int>` of hand indices; data +0x490 / +0x4AC, counts +0x484 / +0x4A0),
  scroll `cur_avail` +0x4C0 / `cur_select` +0x4C4. Moving a card is two calls with **slot indices, no pixels**:
  `ConquestCardWin::on_spot_left_click` 0x00746E70 (thiscall; slot, list 0 avail / 1 selected; ret 8) sets
  `dragging_card` +0x478, then `on_spot_left_double_click` 0x00746DA0 (same args) moves it, avail -> selected only if
  `ConquestCardWin::can_drop_card` 0x00746A90 allows ("You may only play one $NAME0 bonus card per battle.", Atlas).
  The single click is ignored for 350 ms (0x15D) after a double click (`double_click_time` +0x4C8 = timeGetTime): one
  card per >350 ms. Slot = index - cur_avail (visible slot). Then `ConquestCardWin::on_button_clicked` 0x00746F10
  (String): "ok" -> `result` +0x47C = 0, `set_cards_selected` 0x00746A30 (ORs the selected hand indices into
  `L.bonus_cards_selected`), closes; "cancel" -> result 1 (the battle is not started, section 9) (pseudocode).

## 8. Diplomacy

Atlas: `conquest.html#diplomacy`, `#asking` (prices, propose_peace, offer scripts, NegotiateWin, NegResults),
`#tribute` (price formulas), `conquest-map.html#windows` (ConquestDiploWin).

- Entry: panel `diplo_button` (section 4): `picking_node = 8`, `ConquestGame::set_diplo_targets(player, 8)` marks the
  nations the player may negotiate with; the diplomacy window `diplo_win` (ConquestWin+0x19D8) is the button row.
  `ConquestDiploWin::on_button_clicked` 0x00748B30 (String, ret 4; vtable slot +0x2AC) names: `territory` (mode 3),
  `vassal` (4), `peace` (5, peace when at war, alliance when at peace: Atlas), `war` (6), `negotiate` (8), each with
  set_diplo_targets(player, mode); `world_status` (ConquestInfoWin), `close` (hides it, `picking_node = -1`)
  (pseudocode lines 15-58). Then the territory click of section 6 (modes 3-6, 8) with a node of the nation wanted.
- Each deal's own questions (BasePop, answer per section 2):
  - peace/ally (`propose_peace`): Yes/No "The $TRIBE0 will sign a peace treaty for $NUM0 tribute.  Do you accept?" /
    "... will join in alliance for $NUM0 tribute. Do you accept?", then an OK "Peace Treaty signed ..." / alliance
    text, or an OK "You do not have enough tribute ..." (outline strings). Refusals by script/attitude: an OK line.
  - vassal (`propose_buy_vassal`): Yes/No "... will become your vassal nation for $NUM0 tribute. Do you accept?" (or
    client state), then OK; or OK "The $TRIBE0 have refused your offer." / not enough tribute.
  - territory (`propose_buy_territory`): Yes/No "The $TRIBE0 will sell $TERRITORY1 for $NUM0 tribute. Do you accept?",
    or OK-only refusals ("cannot afford to part with", "Nothing you could offer", "no interest in selling", "demand
    $NUM0 ... not enough tribute").
  - war (`declare_war`): section 3.
- After: stances `ConquestLeader+0x60 + other*4` (0 war, 1 peace, 2 ally, 3 vassal), overlord +0x44, tribute +0x20,
  node owner `ConquestNode+0`; the news item is written by the game function itself (`ConquestLeader::set_war`,
  `set_peace`, `set_ally`, `propose_buy_vassal` call `ConquestNews::add_*`; xref), so a wire deal gets the same news.
- **Negotiate window** (mode 8 click -> `ConquestNegotiateWin::exec` 0x00751F00, modal, `negotiate_win` =
  ConquestWin+0x1E84; Atlas: fill_offer, confirm_offer, make_player_offer). `ConquestNegotiateWin::on_button_clicked`
  0x00753F20 (String, ret 4) names: `close`, `propose`, `accept`, `counter`, `exchange`, `vassal`, `reset`,
  `set_player_trib` / `set_opp_trib` (a BasePop with an edit box, "Enter tribute amount:" via `BasePop::edit`,
  `EditGroup::get_text`), the list movers `territories_/colonies_/cards_` + `player_/opp_` + `in/out`, and the toggles
  `territory_player(_off)`, `colony_opp(_off)` ... (outline strings). It first looks the button up by name
  (vtable+0x60 find_button) and **returns if the button is disabled or hidden** (`Window::is_enabled`, flags +8 &
  0x18) (pseudocode lines 45-58): calling it by name keeps the UI's own enable rules.
  open: the movers act on the list boxes' current selection (`on_listbox_selected` 0x00753C10, a UI selection), and
  the tribute amount needs text in the popup's edit box; a wire exchange needs both designed (select an entry by
  index, fill the edit text) before `propose`. Simple stance deals do not need this window (use modes 3-6).
- **A computer nation's offer to the player**:
  - built-in turn (`ConquestLeader::do_diplomacy` -> `propose_peace` with the player as target, during
    `return_from_scen` inside post_turn_processing): Yes/No "The $TRIBE0 have offered $NUM0 tribute in exchange for
    peace.  Do you accept?" or "... an alliance and $NUM0 tribute.  Do you accept?" (outline strings). Answer the
    BasePop.
  - offer scripts (Napoleon, New World, Cold War; Atlas): opens ConquestNegotiateWin with the offer; answer with its
    `accept` (`ConquestDiploOffer::transfer` + `set_stances`, then ConquestNegResults: `close`), `counter`, or `close`
    (decline) (pseudocode lines 62-110).
  - the defender's offer when the player attacks (start_button -> `ConquestLeader::demand_tribute` 0x007A2460;
    Atlas `#bribes`): a Yes/No popup; Yes undoes the attack's moves (`ConquestPieces::reset_moves`).

## 9. Battles: starting one, the invasion window

- **Player's attack** (after section 3 chose it): panel `start_button` with the arrow set (`win+0xE30` and `+0xE34`
  >= 0). ConquestIFace::on_button_clicked then (pseudocode lines ~255-300): `ConquestGame::check_overrun`,
  `ConquestLeader::demand_tribute(defender, target, overrun, 0)` (the defender may offer tribute: popup), the style
  (`ConquestStyles::pick_style`); an overrun resolves at once (`ConquestGame::resolve_overrun` 0x00792260, no
  battle); otherwise `ConquestGame::find_num_player_cards`, `ConquestCardWin::exec` (section 7; if
  `card_win.result` != 0, Cancel, nothing more), then `cg.link (+0x1C) = link index`, `win+0xE10 = 0`, arrow cleared,
  and the map's modal loop ends (ConquestWin vtable+0x3C4); `Game::run_solo` then builds the battle
  (`ConquestGame::setup_scenario`) and runs it (`Game::run`), which first shows `ConquestStartWin::exec`
  0x00785610 (Atlas; buttons `close` starts, `intro`/`info`/card arrows browse) (run_solo lines 221-377).
- **Invasion** (a computer nation attacks the player): `cg.invade_win (+0xEC)` -> `ConquestInvadeWin::exec`
  0x0074E900 from on_modal_idle; window = ConquestWin+0x332C. `ConquestInvadeWin::on_button_clicked` 0x0074E9E0
  (String, ret 4; pseudocode lines 30-110):
  - `start`: `win+0xE10 = 0`, arrow cleared, the invade window closes and the map's modal loop ends (vtable+0x3C4):
    the defensive battle runs as above. No retreat exists for the defender.
  - `bribe`: `ConquestLeader::demand_tribute(invader, node, 0, 1)` (Atlas `#bribes`: odds, refusal texts as an OK
    popup); accepted: `cg.step_ai (+0xC8) = 0`, the window closes, `link_mode (+0xE64) = 0`, the computer turns go on;
    refused: the button is **disabled** (find_button + `Window::set_enabled(0)`). InvadeWin's handler does not test
    the enabled state itself (unlike NegotiateWin), so a wire job must check `Window::is_enabled` on the `bribe`
    button before calling, or it would ask again where a click could not. Hidden in nuke campaigns
    (update_visibility 0x0074EF80): check `Window::is_visible` too.
  - `quit`: Yes/No "Are you sure you wish to quit this campaign? ..." then saves (`save_game(1,0)`) and leaves.
  - `center`: camera only.
  - While it is up, map clicks answer "You are being invaded. You must resolve the battle before proceeding."
    (on_left_click line 57).
- During the battle the map's loop is not running; rondbg's Game::loop pump takes over (section 1). After it:
  `ConquestVictoryWin` / `ConquestSpecialCardWin` (section 10), then run_solo calls ConquestWin::exec again.

## 10. Windows to dismiss or answer, and pressing a button from code

- Recipe for any campaign window (all are GraphicWinXML windows; pseudocode of the framework):
  1. the window: the top modal (`Window::modal`) or its slot in the map window (ConquestWin offsets below, pdb);
  2. the button: the window's `find_button` (vtable+0x60, `GraphicWinXML::find_button(String const&,int,int*)`
     0x00517940, called as (name, -1, 0) by NegotiateWin) -> `Button*`, 0 if absent;
  3. the click's own gates: `Window::is_visible` 0x00A54740 and `Window::is_enabled` 0x0042A390 (flags +8 & 0x18 == 0,
     and the parent's) on that button;
  4. the window's own handler through its vtable: slot **+0x2AC** `on_button_clicked(const String&)` (most windows),
     slot +0x2A8 `on_button_clicked(Button*)` (ConquestNewsWin 0x00756B50, ConquestSetupWin 0x00780F70: they read the
     name at Button+0x10, an id at +0xC). `Window::on_button_clicked` 0x0041D520 / 0x0041D550 (the defaults) forward to
     the parent (+0x74) at those slots when flag 0x400000 is set (pseudocode).
  Most handlers end with `Window::release_modal` 0x00A552C0 or `Window::pending_close`: the window's exec returns on the
  next loop pass, so the pump after the call sees the window gone.
- Button names per window (pseudocode string compares) and what closes it:

| Window (ConquestWin offset) | Opens | Names | Close / answer |
|---|---|---|---|
| ConquestNewsWin (+0x14DC) | end of turn (news preference), news_button | `close`, `tab*`, `item_but`, `arrow_up/down` | `close` (Button* handler) |
| ConquestRewardWin (+0x3CC0) | end of turn, elimination, wonder, overrun, card | `close` | `close` (hide + pending_close) |
| ConquestVictoryWin (+0x5028) | after a battle won, overrun, card | `quit` | `quit` |
| ConquestSpecialCardWin (in run_solo) | after a battle | `quit` | `quit` |
| ConquestInfoWin (+0x37D8) | status_button, world_status | `close`, `stats`, `colonies` | `close` |
| ConquestDirectionWin (+0x54DC) | first idle, a map spot | `okay` | `okay`; exec's return 0 sets `instructions_avail` (+0xF4) |
| ConquestRulesWin (+0x2968) | rules_button | `close`, `more` | `close` |
| ConquestIntroWin | campaign start | `close`, `more` | `close` |
| ConquestStartWin | before each battle (Game::run) | `close`, `intro`, `info`, `player_/opp_card_left/right` | `close` starts the battle |
| ConquestFinalWin (+0x41B8) | campaign end | `close` (examine the map), `menu` (`win+0xE10 = 1`, the map's loop ends: leave the campaign) | either |
| ConquestNegResults (+0x23FC) | an accepted deal | `close` | `close` |
| ConquestDiploWin (+0x19D8) | diplo_button | section 8 | `close` |
| ConquestNegotiateWin (+0x1E84) | mode 8, a computer offer | section 8 | `close` declines |
| ConquestInvadeWin (+0x332C) | a computer attack | section 9 | `start` or `bribe` |
| ConquestCardWin (+0x4678) | start_button | section 7 | `ok` / `cancel` |
| ConquestPickCardWin (+0x4B44) | random_card | `okay`, `cancel` | needs `index` (section 7) |
| ConquestWonderWin (+0x2E5C) | BUILD_WONDER card | `okay`, `cancel` | needs `t` (section 7) |
| ConquestMainMenu (+0x5B5C) | options_button | menu entries (`on_modal_end` 0x0074F5C0) | Esc/F10 (on_key_click 0x0074F8A0); options_button again |
| BasePop popups | questions | ids -1 / -2 / 1..n | section 2 |

- Order after an ended turn (post_turn_processing and return_from_scen; Atlas `#round`): RewardWin (continent,
  defence bonus `need_defensive_bonus` +0x108), BasePop offers from computer nations, InvadeWin (stops the queue),
  NewsWin (after the save), FinalWin at the end. A wire "end turn" loop: after each pump pass, if `Window::modal` is
  not the map, identify it by its vtable (rondbg's modal class) and answer it by the table, until section 5's "turn
  ready" holds.

## 11. CommandPackage, saves and news

- No Conquest function sends a command: a grep of all `Conquest*` pseudocode for CommandPackage/Command/net finds
  0 lines (ron.py grep, bounds: pseudocode text, calls through registers invisible). The map is single-player state
  changed in place; the multiplayer save is refused by the loader (Atlas `#state`).
- News items are written by the game functions, not by the clicks: `ConquestNews::add_declare_war` <- `set_war`,
  `add_buy_infra` <- `buy_build`, `add_buy_card` <- `buy_bonus_card`, `add_declare_peace` <- `set_peace` /
  `propose_buy_vassal`, `add_declare_ally` <- `set_ally`, `add_bonus_card` <- `play_strategic_card` / `drop_piece`
  (xref, one caller set each). So code-driven actions make the same news.
- Saving: `ConquestGame::save_game` 0x007953A0 walks the campaign state (Atlas `#state`); nothing in it reads input
  or window state that a wire call would leave different. The only "marked" flag is `cg.cheater` (+0xE4), set by the
  cheat paths (ConquestWin::exec_cheats, victory_cheat, ...), never by the functions above. Inferred from the callers;
  open: a census of every +0xE4 writer was not run.

## 12. Design notes for Play-by-Wire (what a direct call would skip or block)

- **A call that opens a modal window must be a deferred call, never a job** (corrected 2026-12-09). A job runs inside
  our pump hook, where hooks do not fire, so the window's loop (BasePop::exec / ConquestCardWin::exec / WonderWin /
  PickCardWin / NegotiateWin / InvadeWin) would get no pump at all. agent.js "Deferred calls" runs such a call from a
  timer the game's message loop dispatches; the window then pumps, and the next deferred call (a press, or a window's
  own setter) answers it. Calls that can open one: end_turn,
  declare_war, drop_piece (codes -7, -8, attack questions), every propose_*, buy_build (not enough tribute),
  buy_bonus_card, play_strategic_card (1, 34, 35, and RewardWin/VictoryWin after it), start_button (CardWin, tribute
  offer), InvadeWin's bribe and quit.
- **UI state the click sets that a wire call must replay**: the army pick-up (section 3), `picking_node` /
  `selected_card` for a card, `set_card_targets` (the hover), the post-click `picking_node = -1` and mode 1/7's
  `cg.next_tribe = 1`. These are what the click itself writes; without them drop_piece/can_drop_army read a stale drag
  and the post-turn does not resume after placing armies.
- **Selections only a pointer makes**: PickCardWin `index`, WonderWin `t`, NegotiateWin list selections and its
  tribute edit box. No index-based function was found for them (open); CardWin does have one (spot clicks).
- **Disabled buttons**: InvadeWin's `bribe` after a refusal is disabled but its handler does not check; ConquestIFace
  checks only its own gates. Always run the recipe's step 3.
- **No drag-only action**: moves use pick-up + drop (two clicks in the game too); nothing found that only a drag does.
- Sounds: every handler plays its own; a direct call to the deeper function (end_turn, drop_piece) skips the button's
  click sound only.
- open: Live checks still needed: the BasePop id mapping (-1 Yes, -2 No, 1..n custom), the safe-point test
  in a real campaign, and nuke targeting (mode 10).

## 13. Found while building `campaign` (2026-12-09)

Static reading again (ron.py pseudocode and disassembly, pdb_types.py); what `devtools/rondbg/campaign.py` and agent.js
"Campaign" rest on. "Live" marks what a run must confirm.

- **The game's refusal line**: `ConquestWin::add_error` 0x0076C7B0 stores the text in the String at `ConquestWin+0x59BC`
  and `timeGetTime()` at `+0x59D0` (disassembly 0x0076C7B9..0x0076C7CA). A changed `+0x59D0` after a call means the game
  refused with that text: the wire act reports it word for word.
- **Territory links**: `ConquestNode::links` (+0x90, ObjectArray<ConquestLink>): count +0x94, list +0xA0, 0xA4 bytes an
  entry, +0 the node it leads to (`ConquestNode::has_link_to` 0x007A6350). `ConquestNode+0xA8` (the "marked" flag of
  sections 6-8) is `card_target` in rise.pdb.
- **The attacks offered this turn**: `ConquestGame::find_available_links` 0x00794D80 (thiscall on cg, 2 stack args, ret
  8; the second is never read) fills the PtrArray at cg+0x8C4 (count +0x8C8, pointers +0x8D4); each entry is
  `{int to, int from}`, read so by `ConquestIFace::on_button_clicked` and `drop_piece` (`find_link_index(from, to)`).
  Inferred order (Live: `campaign` after `campaign move` onto an enemy).
- **Leaders**: their count is at cg+0x18C (`ConquestLeader::need_new_armies` 0x007A01E0 loops on it).
- **The right click** (`ConquestWin::on_right_click` 0x00779B20, thiscall(x, y), ret 8) does nothing while a Teleport card
  plays; else it leaves picking modes 0, 2, 8 and 9 (also `fouche_tribe` +0x154 = -1) and puts a picked-up army back
  (`drop_piece(player, piece, -1, 0)`). Modes 3-6 are left only by the diplomacy window's `close` (picking_node = -1).
- **The diplomacy window's buttons** do not test any state themselves (`ConquestDiploWin::on_button_clicked`
  0x00748B30); `negotiate` is disabled while `no_negotiation_text` is set (`ConquestDiploWin::update_visibility`
  0x007496D0 and `on_redraw`). The map click refuses every mode but 3-6 and 8 while that window is shown, so the army
  clicks need it closed.
- **Arming a card** (`ConquestIFace::on_left_click` 0x00761FE0) first writes `picking_node = -1`, `selected_card = -1`
  and stops there when the mode was 0: clicking a card while one is armed only disarms it.
- **Card data**: `[cg+0xA50] + type x 0x58`: +0x0 and +0x14 the two name Strings (`ConquestBonusCard::get_name`
  0x00788D20, with `$` parts filled per type), +0x3C strategic (`is_strategic` 0x007888A0), +0x40 tactical
  (`is_tactical` 0x00788550). Types: the `ConquestBonusCardType` enum (rise.pdb, 38 values).
- **Prices** (`GameAccess::constants`): a card `min(+0xA28 + +0xA2C x ConquestLeader::num_cards_purchased (+0x34),
  +0xA30)` (`can_buy_bonus_card` 0x007A1740, `buy_bonus_card` 0x007A1B60, which returns quietly when the player cannot
  pay); a level `+0xA20 + +0xA24 x level`, refused above level 6 (`can_buy_infra` 0x007A1770, pure).
- **ConquestWonderWin**: `avail_wonders` (+0x4B0) count +0x4B4, data +0x4C0; its click writes `t` (+0x4AC) =
  `avail_wonders[i]` (`on_left_click` 0x0075B3D0). `t` is a global type index: the name is
  `[[types+0x14] + 4t] + 0x74` (TypeData::display_name; `ConquestWonderWin::on_redraw` 0x0075B520, `types` 0x00E85DC8).
- **ConquestPickCardWin**: `index` (+0x4DC) is 0..2 into `choices` (+0x4AC); `buy_bonus_card` copies
  `ConquestWin+0x4FF0 + 0x10 x index` (pick_win+0x4AC) into the hand.
- **ConquestCardWin spot calls** take three arguments (slot, list, `RectTemplate<short>*`), ret 0xC (rise_z.map
  `?on_spot_left_click@ConquestCardWin@@UAEHHHPAU?$RectTemplate@F@@@Z`); the slot is not bounds-checked below, so
  `slot = position - cur_avail` works for any position. A refused card (`can_drop_card` 0x00746A90) shows a BasePop.
- **Calling conventions checked** (rise_z.map `QAE`/`UAE` = thiscall): `set_card_targets(tribe, index, SimpleArray*)`
  ret 0xC (ConquestMouseover::set_bonus_card passes 0); `play_strategic_card` never reads ECX (it loads cg itself);
  `ConquestNegotiateWin::exec(int, ScriptConquestDiploOffer*)` ret 8.
- **The map is up** (`campaign.map_up`): `[cg+0x1328]` set, the country count (cg+0x840) nonzero, and that window is
  `Window::modal` or on `Window::modal_stack` (an inline `Window*[4]` at 0x00E3339C, count `Window::modal_count`
  0x00E33504; `Window::set_modal` 0x00A55460 pushes the window itself there, then makes it `Window::modal`; corrected 2026-12-09).
