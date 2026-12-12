"""What a session writes about the game: installed.txt, match.txt and the Recorder's status line."""
import os
import struct

from common import VERSION
from daemonutil import _log
from startops import AUTOSTART_KEYS, PLAYER_BYTES, PLAYER_TEAM, STORED_PLUS


class SessionInfoOps:
    """Daemon mixin: what a session writes about the game (installed.txt, match.txt, the Recorder's status line)."""
    def _write_installed(self, run):
        """installed.txt in the session folder, once at its start (docs/debug-sessions.md). A failure is logged."""
        try:
            (run / 'installed.txt').write_text(self.installed_text(), encoding='utf-8', newline='\r\n')
        except Exception as e:
            _log('installed.txt not written: %s: %s' % (type(e).__name__, e))

    def installed_text(self):
        """installed.txt's text (installed.py): the plugins (loaded or not), the game's own mod list (read from
        the running game, rpc modlist), mod-status.txt, the Workshop items on disk, the exe, the versions and
        Steam. Reads files and game memory only; never raises (a part that cannot be read says so)."""
        import game as game_mod
        import gamefind
        import installed
        from common import GAME
        g = self.game
        running = bool(g and g.rpc and g.alive())
        info = (getattr(g, 'info', None) or {}) if g else {}
        log = installed.read_loader_log(GAME)
        try:
            plugins = installed.plugins(GAME, g.mod_paths() if running else None, log)
        except Exception as e:
            _log('installed: plugins not read: %s: %s' % (type(e).__name__, e))
            plugins = []
        game_mods, why = None, None
        if running:
            try:
                game_mods = list(g.rpc.modlist(self.sym.addr(installed.MOD_MANAGER),
                                               installed.modlist_layout(self.types())))
            except Exception as e:
                why = 'the read failed: %s: %s' % (type(e).__name__, e)
        workshop, seen = [], set()
        for lib in gamefind.steam_libraries():
            key = os.path.normcase(os.path.normpath(str(lib)))
            if key not in seen:
                seen.add(key)
                workshop += installed.workshop_items(lib)
        exe = {'variant': info.get('exe_variant'), 'sha256': info.get('exe_sha256'), 'folder': str(GAME)}
        if not exe['sha256']:
            try:
                exe['sha256'], exe['variant'] = game_mod.current_variant()
            except Exception:
                pass
        signed = info.get('steam_signed_in')
        if running and signed is None:
            try:
                signed = g.rpc.status().get('steamInit')
            except Exception:
                signed = None
        return installed.text(plugins=plugins, game_mods=game_mods, mods_why=why,
                              mod_status=installed.read_mod_status(GAME / 'mods' / 'mod-status.txt'),
                              workshop=workshop, exe=exe, versions=installed.versions(GAME, VERSION, log),
                              steam={'on': bool(info['steam']) if 'steam' in info else None, 'signed_in': signed})

    def match_text(self):
        """match.txt's text (matchinfo.py): the type of game, every setup option and each player with who controls
        it, read from the running game once: its status (the setup's option bytes), the Players strip's readers
        (leaderdata.shared_view in multiplayer, so nothing hidden is read) and the setup's teams. Reads only. Never
        raises: what cannot be read gives the line 'match details not read: <reason>'."""
        import gamekind
        import matchinfo
        g = self.game
        try:
            if not g or not g.rpc or not g.alive():
                return matchinfo.failure('no game is running')
            st = g.rpc.status() or {}
            if not st.get('playing'):
                return matchinfo.failure('no match is playing (the game is at its menus)')
            kind = gamekind.describe(st, online=self.online, quick=(self.last_start or {}).get('quick'))
            from common import USER_DIR
            ap = USER_DIR / 'autostart.ini'
            data = ap.read_bytes() if ap.exists() else b''
            options = matchinfo.setup_options(st.get('opts') or [], AUTOSTART_KEYS,
                                              gamekind.option_lists(data, keys=AUTOSTART_KEYS), STORED_PLUS)
            online = bool(self.online or (kind or {}).get('where') == 'online')
            shared = bool(st.get('mp') or online)
            # multiplayer: reads only, no game call (the income terms only when already read: PlayerOps._income_terms)
            rows = self.players(g, shared=shared, calls=not shared)
            players = matchinfo.player_rows(rows, self._match_teams(g), player=self.player,
                                            difficulty=options.get(matchinfo.LABELS['difficulties']))
            return matchinfo.text(kind, options, players, online=online)
        except Exception as e:
            return matchinfo.failure('%s: %s' % (type(e).__name__, e))

    @staticmethod
    def _match_teams(g):
        """{leader: Player::team} from the setup's rows (GameInfo::player[]: flags bit 0 a seat in use, 0x50 not
        a player; Player::who the leader), as PlayerOps._player_name finds a leader's row."""
        from paths import evaluate
        from leaderdata import GAME_PLAYERS, PLAYER_FLAGS, PLAYER_WHO
        raw = g.read(evaluate(g.ctx(), GAME_PLAYERS).addr, 8 * PLAYER_BYTES)
        out = {}
        for n in range(8):
            o = n * PLAYER_BYTES
            flags = struct.unpack_from('<H', raw, o + PLAYER_FLAGS)[0]
            if flags & 1 and not flags & 0x50:
                out.setdefault(raw[o + PLAYER_WHO], raw[o + PLAYER_TEAM])
        return out

    def _you_status_line(self):
        """The Recorder's status line, every 60 s of game time: your player's stock, income per minute, population,
        age, score and units, then each other player as the Players strip shows them (leaderdata.shared_view). None
        outside a match."""
        from leaderdata import score_text, shared_view, treasury_line
        g = self.game
        if not g or not g.rpc or not g.alive():
            return None
        try:
            if not g.rpc.status().get('playing'):
                return None
            rows = self.players(g)
        except Exception:
            return None
        parts = []
        for r in shared_view(rows):
            if r.get('you'):
                txt = 'you (player %d, %s): %s age, %s' % (r['player'], r.get('nation') or '?', r.get('age'),
                                                          score_text(r))
                if r.get('pop_cap') is not None:
                    txt += ', population %s of %s' % (r.get('pop'), r.get('pop_cap'))
                if r.get('military') is not None:
                    txt += ', %s military' % r['military']
                if r.get('cities') is not None:
                    txt += ', %s cities' % r['cities']
                if r.get('treasury'):
                    txt += '; ' + treasury_line(r)
                parts.insert(0, txt)
            else:
                parts.append('player %d %s (%s, %s): %s age, %s%s' % (
                    r['player'], r.get('name') or '?', r.get('nation') or '?',
                    'human' if r.get('human') else 'computer', r.get('age'), score_text(r),
                    ', defeated' if r.get('defeated') else ''))
        return ' | '.join(parts) or None
