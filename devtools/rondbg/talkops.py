"""The game's text for the player, chat, and the messages between the person and the agent."""
import time

import gametext
import winproc
from talk import message_lines


class TalkOps:
    """Daemon mixin: the game's text for the player, chat, and the messages between the person and the agent."""
    # -- the game's text for the player, and chat (gametext.py; docs/notices-and-chat.md) ----------------------------
    def _gametext_sync(self):
        """The Game text hooks on in a new game process (every mode: what they pass is on the player's screen)."""
        g = self.game
        rpc = getattr(g, 'rpc', None) if g is not None else None
        if rpc is None or rpc is self._gt_rpc:
            return
        self._gt_rpc = rpc
        self.notices.clear()
        rpc.gametext_on(gametext.agent_config(getattr(g, 'sym', None) or self.sym))

    def _on_gametext(self, ev):
        """One line from the Game text hooks (the Frida thread: no calls to the game here)."""
        kind, text, frame = ev.get('kind'), gametext.clean(ev.get('text')), ev.get('frame')
        if not text or gametext.is_ours(text):        # our own message log lines (dbgline): not notices
            return
        frame = frame if isinstance(frame, int) and frame >= 0 else None
        if kind == 'chat':
            x = {k: ev.get(k) for k in ('from', 'me', 'bits', 'room', 'name') if ev.get(k) is not None}
            if x.get('room') == 'setup':
                now = time.time()
                self._gt_sent = [(t, s) for t, s in self._gt_sent if now - t < 15]
                if any(s == text for _t, s in self._gt_sent):
                    return              # the setup room's echo of the agent's own line
            elif isinstance(x.get('from'), int):
                x['name'] = self._chat_name(x['from'])
            m = self.inbox.post(text, kind='chat', frame=frame, extra={'chat': x})
            self.actions.record('game', 'chat', {'text': text, 'chat': x, 'id': m['id']}, {}, 0, frame)
            return
        if kind not in gametext.NOTICE_KINDS:
            return
        self.notices.add(kind, text, frame)
        self.actions.record('game', 'notice', {'kind': kind, 'text': text}, {}, 0, frame, quiet=True)
        rec = self.recorder
        if rec is not None:
            rec.after_notice(kind, text, frame)     # the after-battle report keeps the game's last words

    def _chat_name(self, who):
        """A player's name from the roster kept by the last players read (no game call), else None."""
        try:
            return ((getattr(self, '_roster', None) or {}).get('names') or {}).get(who)
        except Exception:
            return None

    def _chat_names(self, msgs):
        """Fill the sender's name into chat messages that have none (the roster was not read yet): one players read,
        on this request's thread."""
        need = [m for m in msgs if m.get('kind') == 'chat' and not (m.get('chat') or {}).get('name')
                and isinstance((m.get('chat') or {}).get('from'), int)]
        if not need:
            return
        try:
            self.players(self.game)
        except Exception:
            return
        for m in need:
            name = self._chat_name(m['chat']['from'])
            if name:
                m['chat'] = dict(m['chat'], name=name)

    def op_notices(self, max=20):
        """The game's latest lines for the player (red warnings, the log, instructions, centre notices), repeats
        folded; read again without handing them out (they come with every reply anyway)."""
        got = self.notices.recent(int(max or 20))
        return {'notices': got, 'lines': gametext.notice_lines(got) or ['no game notices yet']}

    def _chat_command(self, g, text, to):
        """A chat line by the game's own chat command, in a match (LeaderOut::issue_chat on your leader, as the chat
        box's Enter: its flood check, taunt numbers and chat commands) -> the result line; RuntimeError when the game
        refuses it. text and to as op_chat has checked them."""
        import orders
        res = g.job('chat', {'text': text, 'mode': gametext.CHAT_MODES[to], 'who': self._me(g) - 1,
                             'command_manager': orders.COMMAND_MANAGER, 'check_accept': orders.CHECK_ACCEPT,
                             'package_size': orders.PACKAGE_SIZE, 'leaders_va': gametext.LEADERS_VA,
                             'leader_bytes': gametext.LEADER_BYTES,
                             'issue_chat': g.sym.addr(gametext.SYMBOLS['issue_chat']),
                             'string_wctor': g.sym.addr(gametext.SYMBOLS['string_wctor']),
                             'string_default': g.sym.addr(gametext.SYMBOLS['string_default']),
                             'string_dup': g.sym.addr(gametext.SYMBOLS['string_dup'])}, 5000) or {}
        if not res.get('sent'):
            why = {'not_accepted': 'the game takes no commands now (a replay, or not playing)',
                   'not_sent': 'the game did not send it (its flood check: wait a few seconds; or a chat '
                               'command)'}.get(res.get('refused'), str(res.get('refused')))
            raise RuntimeError('chat refused: ' + why)
        return 'said to %s (the chat command): %s' % (gametext.AUDIENCE_WORDS[to], text.strip())

    def op_chat(self, text, to='all'):
        """Say a line in the game's chat. In a match on Play-by-Wire: the game's own chat command (LeaderOut::
        issue_chat, as the chat box's Enter: flood check, taunt numbers); on Play-by-LMH: the chat hotkey (to all
        Shift+Enter, allies Ctrl+Enter, enemies Alt+Enter), the text typed, Enter. In the setup room (no match yet):
        typed into the room's chat line and Enter, in both modes. to: all | allies | enemies."""
        text, to = gametext.chat_check(text, to)
        if text[0] in gametext.CHAT_PREFIXES:
            text = ' ' + text                       # the game would read the first character as a mode or command
        g = self._game()
        t0 = time.time()
        playing = self._in_match() is not None
        if playing and self.play_mode in ('wire', 'hybrid'):
            line = self._chat_command(g, text, to)
            how = 'command'
        else:
            if playing:
                self.op_key(command=gametext.CHAT_COMMANDS[to])
            else:
                self._gt_sent.append((time.time(), gametext.clean(text)))
            self.op_type(text)
            self.op_key(key='Enter')
            line = 'typed into the %s chat and sent with Enter: %s' % (
                'match' if playing else 'setup room', text.strip())
            how = 'keys'
        frame = self._frame_now()
        self._record('chat_send', {'text': text.strip(), 'to': to, 'how': how}, {'lines': [line]}, t0, frame)
        return {'sent': True, 'how': how, 'lines': [line]}

    # -- talking with the person ------------------------------------------------------------------
    def op_inbox(self, wait=0, peek=False, watch=None):
        """Messages the person wrote in the viewer (and the buttons they pressed). wait: block up to that many
        seconds for one, so `rondbg inbox --wait 3600` run in the background wakes the agent when they write.
        watch: the waiting client's parent processes (rondbg.py sends them). Once one is gone the wait ends and
        takes nothing: stopping a background command can kill its shell and leave this client running, which
        would take the next message and print it to nobody."""
        handles = winproc.watch(watch) if watch and wait and not peek else []
        try:
            if peek:
                msgs = self.inbox.unread()
            else:
                msgs = self.inbox.take(float(wait or 0), stop=lambda: self.exiting,
                                       abandon=(lambda: winproc.any_exited(handles)) if handles else None)
        finally:
            winproc.close(handles)
        self.last = time.time()
        if not msgs:
            return {'messages': [], 'lines': ['no messages from the user' + (' within %g s' % float(wait)
                                                                              if wait else '')]}
        self._chat_names(msgs)
        return {'messages': msgs, 'lines': message_lines(msgs)}

    def op_reply(self, text, to=None, check=False):
        """Show the agent's answer to the person in the viewer's feed. to: the message number(s) it answers
        (12, "12,14", "#12" or a list); without it every message read so far counts as answered. check: it answers
        the last PLAY CHECK block instead (shown under it in the feed); messages count as answered only with to."""
        text = ' '.join(str(text or '').split())
        if not text:
            raise ValueError('reply needs text')
        ids = None
        if to not in (None, '', []):
            parts = to if isinstance(to, (list, tuple)) else str(to).replace(',', ' ').split()
            try:
                ids = sorted({int(str(p).strip().lstrip('#')) for p in parts if str(p).strip()})
            except ValueError:
                raise ValueError('--to wants message numbers such as 12 or 12,14, not %r' % (to,))
            known = {m['id'] for m in self.inbox.msgs if m['kind'] == 'say'}
            unknown = [i for i in ids if i not in known]
            if unknown:
                raise ValueError('no message #%s from the user' % ', #'.join(str(i) for i in unknown))
        label = self._play_check_answer() if check else None     # ValueError when no check came yet
        frame = self._frame_now()
        args = {'text': text[:2000]}
        if ids:
            args['to'] = ids
        if label:
            args['check'] = label
        self._record('reply', args, {}, time.time(), frame)
        done = self.inbox.answer(ids) if ids or not check else []
        left = [m['id'] for m in self.inbox.pending()]
        lines = ['shown in the viewer: ' + text[:120]]
        if label:
            lines.append('answers the play check at %s' % label)
        if ids:
            lines.append('answers message %s' % ', '.join('#%d' % i for i in ids))
        if left:
            lines.append('still to answer: %s' % ', '.join('#%d' % i for i in left))
        return {'answered': done, 'lines': lines}

    def op_say(self, text, kind='say'):
        """A message from the person (the viewer's Talk to Agent box); kept for the agent's next reply."""
        frame = self._frame_now()
        m = self.inbox.post(text, kind=kind, frame=frame)
        self._record('say', {'id': m['id'], 'text': m['text'], 'kind': kind}, {}, time.time(), frame)
        return {'id': m['id'], 'lines': ['message %d kept for the agent' % m['id']]}
