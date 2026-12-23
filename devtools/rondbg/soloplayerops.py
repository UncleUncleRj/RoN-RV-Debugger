"""The op of the stand-alone players' runner and the main agent's `tell` (playercli.py, rondbg.py)."""


class SoloPlayerOps:
    """Daemon mixin: player_event, sent with the source 'hook' (rules.HOOK_OPS)."""

    def op_player_event(self, kind, session=None, text=None):
        """started: a stand-alone player begins with this Claude Code session id, whose transcript the token meter
        reads. tell: text becomes a message for the player, as the person's Talk box sends one: the main agent passes
        on what the person typed in its terminal. overdue: whether that player was asked to hand over and played on
        (agentuse.HANDOVER_SOLO_END), so its runner ends it."""
        if kind == 'started':
            if not self.agent_use.add_player(session):
                raise ValueError('started needs the session id of the player (a UUID)')
            self.agent_use.start()      # outside the program nothing else starts the meter that asks for a handover
            return {}
        if kind == 'overdue':
            return {'overdue': self.agent_use.handover_overdue(session)}
        if kind == 'tell':
            rep = self.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': text or ''}})
            if not rep['ok']:
                raise ValueError(rep['error'])
            n = rep['data']['id']
            return {'id': n, 'lines': ['message %d kept for the player' % n]}
        raise ValueError('player_event knows started, overdue and tell, not %r' % (kind,))
