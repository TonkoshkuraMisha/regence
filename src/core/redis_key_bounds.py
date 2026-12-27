"""
Redis key bounds (task 39.202, external review 27.12): for every place in src/ that writes a Redis key, what ends the
key (its TTL or the event that deletes it) and what bounds how many such keys there are. Redis runs with maxmemory and
noeviction, so a key family a player's requests can multiply without bound fills it and stops the site for everyone -
the review found one (the replaced refresh tokens). The guard tests/test_redis_key_bounds.py finds every Redis write
by reading the syntax tree and fails on a write without an entry here, or an entry without its write: a new write
has to answer both questions in review. Key: `path: function: command: key expression`; value: (lifetime, count).
No runtime code reads this table.
"""

KEY_BOUNDS: dict[str, tuple[str, str]] = {
    "src/api/auth.py: issue_ws_ticket: set: f'{WS_TICKET_PREFIX}{ticket}'":
        ('TTL WS_TICKET_TTL_S (30 s); GETDEL on WebSocket connect',
         'one per ticket; RATE_LIMIT_WS_TICKETS (30/min) per user -> <=~15 alive per user'),
    'src/api/fair_play.py: _record_engine_signal: hincrby: key':
        ('TTL ENGINE_SIGNAL_TTL_S (1 day), set in the same MULTI on every write',
         'one per (live game, player at the address); fields = other accounts requesting engine from that IP'),
    'src/api/fair_play.py: remember_player_ip: zadd: key':
        ('TTL PLAYER_IP_TTL_S (12 h) in the same MULTI; members older than 12 h pruned on each write',
         'one per IP a player opened a game socket from; members = accounts seen at that IP in 12 h'),
    'src/api/rate_limit.py: _count_in_window: incr: key':
        ('TTL window+1 (SET NX EX before INCR)',
         'one per (scope, identity, window); identities behind per-IP/per-user limits; IDENTITY_KEY_MAX caps key size'),
    'src/api/rate_limit.py: _count_in_window: set: key':
        ('TTL window+1 (SET NX EX)',
         'one per (scope, identity, window); same key as the INCR'),
    'src/api/rate_limit.py: _give_back: set: self._key':
        ('TTL window+1 (SET NX EX before DECR)',
         "the guard's own key (scope, identity, window); no new identity"),
    'src/core/observability.py: note_active_player: pfadd: key':
        ('TTL ACTIVE_PLAYERS_TTL_S (3 days), EXPIRE only when PFADD changed the HLL (separate call)',
         'one HLL per UTC day, <=12 KB'),
    'src/db/redis.py: hset_if_absent: hset: key':
        ('no TTL; deleted by leave_queue / accept / prune_absent_challengers',
         'one queue:prefs:{user_id} per player (fixed-size hash); one challenge per player'),
    'src/db/redis.py: keep_latest_owned: lpush: index_key':
        ('TTL ttl_s of the caller, renewed on each push',
         "one list per owner, trimmed to the caller's keep in the same MULTI"),
    "src/services/anticheat.py: _claim_first_evaluation: set: f'anticheat:evaluated:{int(game_id)}'":
        ('TTL EVALUATED_MARKER_TTL_S (90 days); deleted on a failed evaluation',
         'one per finished rated game with moves (~100 B), grows with games played; 39.212(d) moves it to the game row'),
    'src/services/arena.py: _mark_waiting: hset: key':
        ('TTL WAIT_KEY_TTL_S (240 s) set in the same MULTI, renewed per write; leave_waiting/waiting_ids HDEL fields',
         'one hash per running arena; one field per joined participant (route checks running+joined)'),
    'src/services/arena.py: _restore_waiting: hsetnx: key':
        ('TTL WAIT_KEY_TTL_S (240 s) renewed right after; the same hash as _mark_waiting (task 39.207)',
         'one hash per running arena; one field per participant a failed start took off the line'),
    'src/services/arena.py: cancel_waiting: set: _wait_cancel_key(arena_id, user_id)':
        ('TTL WAIT_CANCEL_TTL_S (20 s) set with the write (task 39.207)',
         'per user at most the arenas section rate limit x 20 s (the route checks no membership)'),
    'src/services/arena_chat.py: post: xadd: _key(root_id)':
        ('TTL_S (2 days) after last line, EXPIRE in the same MULTI as XADD',
         'one stream per root arena (DB rows; custom events CREATED_PER_DAY=10); XADD maxlen=KEEP (100) exact'),
    'src/services/auth_sessions.py: _remember_device: hset: _sessions_key(user_id)':
        ('TTL _ttl_s (REFRESH_TOKEN_EXPIRE_DAYS 30 d) refreshed on each sign-in',
         'one hash per user; fields capped by SESSION_DEVICES_MAX (30) via _sign_out_least_used'),
    'src/services/auth_sessions.py: _rotate: hset: _sessions_key(user_id)':
        ('TTL _ttl_s (30 d) refreshed in the rotation MULTI',
         "same hash; rotation keeps the sid, 'r' list capped at REPLACED_TOKENS_KEPT (48)"),
    'src/services/auth_sessions.py: _rotate: set: _key(fresh)':
        ('TTL _ttl_s (30 d); deleted by revoke_session / forget_all / devices() / eviction',
         'one current token per device; devices capped by SESSION_DEVICES_MAX'),
    'src/services/auth_sessions.py: _rotate: set: key':
        ('TTL OLD_TOKEN_MEMORY_S (24 h); dropped past REPLACED_TOKENS_KEPT in the same MULTI; erased on sign-out',
         '<=REPLACED_TOKENS_KEPT (48) per device, ROTATIONS_PER_HOUR (2) -> <=30x48=1440 per user'),
    'src/services/auth_sessions.py: issue: set: _key(token)':
        ('TTL _ttl_s (30 d); deleted by revoke/eviction/forget_all',
         'one per sign-in; devices capped by SESSION_DEVICES_MAX, surplus signed out (<=20 per sign-in)'),
    'src/services/connection_manager.py: _heartbeat_once: zadd: key_of(uid)':
        ('EXPIRE PRESENCE_STALE_MS*2 (70 s) after each ZADD; ZREM on disconnect; zremrangebyscore stale on reads',
         'one zset per connected user; members = conn ids, capped by WS_MAX_SOCKETS_PER_USER per worker'),
    'src/services/connection_manager.py: _presence_add: zadd: _presence_key(uid)':
        ('EXPIRE PRESENCE_STALE_MS*2 (70 s) right after ZADD; _presence_remove ZREM; stale pruned on reads',
         'one zset per connected user; members bounded by WS_MAX_SOCKETS_PER_USER/IP socket caps'),
    'src/services/connection_manager.py: add_spectator: sadd: _spectators_key(gid)':
        ('EXPIRE SPECTATING_TTL_S (6 h) later in add_spectator; SREM on leave (empty set vanishes)',
         'one set per game watched (validated game); MAX_SPECTATORS_PER_GAME 500 members; one game per spectator'),
    'src/services/connection_manager.py: add_spectator: set: _spectating_key(uid)':
        ('ex=SPECTATING_TTL_S (6 h); delete_if_equal on remove_spectator / switch',
         'one key per spectating user (one game at a time)'),
    'src/services/connection_manager.py: set_board: zadd: _board_key(uid)':
        ('EXPIRE PRESENCE_STALE_MS*2 (70 s) after ZADD; _board_mark_remove ZREM on leaving board',
         'one zset per user with a board; members = board conn ids, socket caps bound them'),
    'src/services/defense_drills.py: _remember_recent: lpush: key':
        ('TTL RECENT_TTL_S (30 d) in the same MULTI',
         'one list per user; LTRIM to RECENT_KEPT (200) elements'),
    'src/services/defense_drills.py: _save_session: set: _session_key(user_id)':
        ('TTL SESSION_TTL_S (2 h)',
         'one defense:session:{user_id} per signed-in player'),
    'src/services/defense_drills.py: answer: set: key':
        ('TTL SESSION_TTL_S (2 h), SET NX restore of the same key',
         'one per signed-in player (same session key)'),
    'src/services/drain.py: start: set: DRAIN_KEY':
        ('ex=drain length (drain_length_s); stop() deletes',
         'fixed single key (admin/deploy action)'),
    'src/services/game_chat_log.py: remember: rpush: key':
        ('EXPIRE TTL_S (2 days) in the same MULTI as RPUSH',
         'one list per game (players only, finished games too); LTRIM to KEEP (100), 140-char text'),
    'src/services/game_import.py: _pause_source: set: _cooldown_key(source)':
        ('TTL SOURCE_COOLDOWN_S (60 s)',
         'one per import source; SOURCES fixed (2)'),
    'src/services/game_state.py: _apply_move: hset: game_key':
        ('no TTL while in_progress; deleted by clear_game_state after the record (PENDING_FINISH_KEY + reconcile retry)',
         'one per live game; one live game per player (active_game_players PK); WATCH: existing in_progress hash only'),
    'src/services/game_state.py: _apply_move: rpush: moves_key':
        ('no TTL; deleted by clear_game_state at finish/abort',
         'one list per live game, one row per accepted move (game length bounded by rules)'),
    'src/services/game_state.py: _apply_move: sadd: cmd_key':
        ('EXPIRE 86400 refreshed per non-final move; deleted by clear_game_state',
         'one set per live game, one id per accepted move (command_id <= MAX_CODE_CHARS)'),
    'src/services/game_state.py: _apply_move: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game'),
    'src/services/game_state.py: _apply_move: zadd: PENDING_FINISH_KEY':
        ('fixed key; member removed by _mark_finished_in_db after the record, or by _finish_pending_game',
         'one member per game finished in Redis but not yet recorded'),
    'src/services/game_state.py: _check_game_timeout: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game; re-added only after reading in_progress, stale re-add dropped next tick'),
    'src/services/game_state.py: _hold_timeouts_leadership: set: TIMEOUTS_LEADER_KEY':
        ('PX TIMEOUTS_LEADER_TTL_MS (3 s), renewed only by the leader (pexpire_if_equal)',
         'fixed single key'),
    'src/services/game_state.py: _postpone_deadline: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game; XX GT: only updates an existing member'),
    'src/services/game_state.py: _recover_state_from_db: hset: key':
        ('finished: EXPIRE FINISHED_STATE_TTL_S (6 h) in the same MULTI; in_progress: until clear_game_state',
         "one per game; finished only for its own players (viewer_id) - bounded by the player's DB games"),
    "src/services/game_state.py: _recover_state_from_db: sadd: 'active_games'":
        ("fixed key; member srem'd by clear_game_state, abort_game, _check_game_timeout",
         'one member per in_progress game (only for a DB in_progress game)'),
    "src/services/game_state.py: _recover_state_from_db: set: f'user:{db_game.black_player_id}:current_game'":
        ('no TTL; delete_if_equal at game end (forget_current_game); stale link dropped by get_active_game_id',
         'one key per user, overwritten by the next game'),
    "src/services/game_state.py: _recover_state_from_db: set: f'user:{db_game.white_player_id}:current_game'":
        ('no TTL; delete_if_equal at game end (forget_current_game); stale link dropped by get_active_game_id',
         'one key per user, overwritten by the next game'),
    'src/services/game_state.py: _recover_state_from_db: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game'),
    'src/services/game_state.py: _shift_game_clock: hset: key':
        ('no TTL while in_progress; deleted by clear_game_state after the record (PENDING_FINISH_KEY + reconcile retry)',
         'one per live game; one live game per player (active_game_players PK); WATCH: existing in_progress hash only'),
    'src/services/game_state.py: _shift_game_clock: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game'),
    'src/services/game_state.py: _update_if_in_progress: hset: game_key':
        ('no TTL while in_progress; deleted by clear_game_state after the record (PENDING_FINISH_KEY + reconcile retry)',
         'one per live game; one live game per player (active_game_players PK); WATCH: existing in_progress hash only'),
    'src/services/game_state.py: _update_if_in_progress: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game'),
    'src/services/game_state.py: apply_berserk: hset: game_key':
        ('no TTL while in_progress; deleted by clear_game_state after the record (PENDING_FINISH_KEY + reconcile retry)',
         'one per live game; one live game per player (active_game_players PK); WATCH: existing in_progress hash only'),
    'src/services/game_state.py: apply_berserk: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game'),
    'src/services/game_state.py: claim_game_end: hset: game_key':
        ('no TTL while in_progress; deleted by clear_game_state after the record (PENDING_FINISH_KEY + reconcile retry)',
         'one per live game; one live game per player (active_game_players PK); WATCH: existing in_progress hash only'),
    'src/services/game_state.py: claim_game_end: zadd: PENDING_FINISH_KEY':
        ('fixed key; member removed by _mark_finished_in_db after the record, or by _finish_pending_game',
         'one member per game finished in Redis but not yet recorded'),
    'src/services/game_state.py: compensate_outage: set: HEARTBEAT_KEY':
        ('no TTL, overwritten every HEARTBEAT_EVERY_S',
         'fixed single key'),
    'src/services/game_state.py: _take_outage_lock: rpush: OUTAGE_PENDING_KEY':
        ('LREM of each entry once a pass went over every game (task 39.208)',
         'fixed single list; one entry per outage of OUTAGE_MIN_MS or more, each starting after the last owed one'),
    'src/services/game_state.py: _take_outage_lock: set: OUTAGE_LOCK_KEY':
        ('PX OUTAGE_LOCK_TTL_MS (30 s); delete_if_equal in finally',
         'fixed single key (taken under WATCH only when absent)'),
    'src/services/game_state.py: initialize_game: hset: self._get_key(game_id)':
        ('no TTL while in_progress; deleted by clear_game_state after the record (PENDING_FINISH_KEY + reconcile retry)',
         'one per live game; one live game per player (active_game_players PK)'),
    "src/services/game_state.py: initialize_game: sadd: 'active_games'":
        ("fixed key; member srem'd by clear_game_state, abort_game, _check_game_timeout",
         'one member per in_progress game'),
    "src/services/game_state.py: initialize_game: set: f'user:{black_id}:current_game'":
        ('no TTL; delete_if_equal at game end (forget_current_game); stale link dropped by get_active_game_id',
         'one key per user, overwritten by the next game'),
    "src/services/game_state.py: initialize_game: set: f'user:{white_id}:current_game'":
        ('no TTL; delete_if_equal at game end (forget_current_game); stale link dropped by get_active_game_id',
         'one key per user, overwritten by the next game'),
    'src/services/game_state.py: initialize_game: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game'),
    'src/services/game_state.py: mark_db_sync_pending: zadd: DB_SYNC_PENDING_KEY':
        ('fixed key; member removed by sync_pending_games once copied or when the hash is gone',
         'one member per live game (NX)'),
    "src/services/game_state.py: reconcile_unfinished_games: sadd: 'active_games'":
        ("fixed key; member srem'd by clear_game_state, abort_game, _check_game_timeout",
         'one member per in_progress game (DB in_progress with an in_progress hash)'),
    'src/services/game_state.py: reconcile_unfinished_games: zadd: GAME_DEADLINES_KEY':
        ("fixed key; member zrem'd at game end (claim/clear_game_state) or by _check_game_timeout if not in_progress",
         'one member per live game'),
    'src/services/game_state.py: reconcile_unfinished_games: zadd: PENDING_FINISH_KEY':
        ('fixed key; member removed by _mark_finished_in_db after the record, or by _finish_pending_game',
         'one member per game finished in Redis but not yet recorded (NX; DB in_progress games only)'),
    'src/services/game_state.py: record_rtt: hset: key':
        ('no TTL while in_progress; deleted by clear_game_state after the record (PENDING_FINISH_KEY + reconcile retry)',
         'one field per side in an existing hash; WATCH: existing in_progress hash only'),
    'src/services/game_state.py: save_move_telemetry: rpush: key':
        ('no TTL; deleted by clear_game_state',
         'one list per game; no caller in src (tests/fixtures only)'),
    'src/services/game_state.py: set_rematch_offer: hset: key':
        ('existing hash only; HSET keeps the FINISHED_STATE_TTL_S of a restored hash',
         'one field per game hash; WATCH: existing in_progress hash only'),
    'src/services/game_state.py: take_rematch_offer: hset: key':
        ('existing hash only; HSET keeps the FINISHED_STATE_TTL_S of a restored hash',
         'one field per game hash (WATCH, only after reading an offer)'),
    'src/services/game_state.py: update_game_state: hset: self._get_key(game_id)':
        ('no TTL, no status check; deleted by clear_game_state',
         'one hash per game; no caller in src (test setup only)'),
    'src/services/generated_drills.py: _save_run: set: _run_key(user_id)':
        ('TTL RUN_SECONDS + RUN_KEEP_S',
         'one drills:run:{user_id} per signed-in player'),
    'src/services/generated_drills.py: _score: set: name':
        ('TTL RUN_SECONDS + RUN_KEEP_S',
         'same per-user run key'),
    'src/services/house_bots.py: lead: set: HOUSE_BOTS_LEADER_KEY':
        ('px=LEADER_TTL_MS (10 s), renewed by holder via pexpire',
         'fixed single key'),
    'src/services/ladder.py: _apply: set: key':
        ('ex=LADDER_SESSION_TTL_S (4 h) in the MULTI; step may delete',
         'one per user per scope (SCOPES: ladder, tournament); replies capped by MAX_REPLY_PLY 1000 and rate'),
    'src/services/ladder.py: _store: set: _key(user_id, scope)':
        ('ex=LADDER_SESSION_TTL_S (4 h); take_session getdel / clear_session delete',
         'one per user per scope (2 scopes)'),
    'src/services/lag_probe.py: new_ping: set: _key(user_id, nonce)':
        ('ex=PING_TTL_S (30 s); getdel on pong',
         'server-driven: one per PING_EVERY_S (5 s) per open socket (~6 live per socket); socket caps'),
    'src/services/league.py: cached_season_points: set: cache_key':
        ('ex=STANDING_TTL_S (300 s)',
         'one per season with games (season_bounds normalises; empty standings not stored)'),
    'src/services/league.py: standing_changed: incr: STANDING_VERSION_KEY':
        ('no TTL, never deleted (version counter)',
         'fixed single key'),
    'src/services/lichess_oauth.py: _answer: set: PAUSE_KEY':
        ('TTL PAUSE_S (60 s)',
         'fixed single key'),
    'src/services/lichess_oauth.py: _revoke: set: PAUSE_KEY':
        ('TTL PAUSE_S (60 s)',
         'fixed single key'),
    'src/services/live_bot_games.py: note_reply: set: ROW_KEY.format(user_id=int(user_id))':
        ('ex=LIVE_TTL_S (300 s); finish() deletes',
         'one per signed-in user playing a bot'),
    'src/services/live_bot_games.py: note_reply: zadd: INDEX_KEY':
        ('no TTL on the index key; members zremrangebyscore older than LIVE_TTL_S on every write/read; finish ZREMs',
         'fixed single zset; members = users with a bot move in last LIVE_TTL_S'),
    'src/services/matchmaker.py: _keep_live_invites_capped: zadd: index':
        ('EXPIRE INVITE_TTL_S (900 s) in the same MULTI; zremrangebyscore expired; accept/cancel ZREM',
         'one zset per author; trimmed to INVITE_MAX_LIVE (20) live codes'),
    "src/services/matchmaker.py: _put_back_invite: set: f'invite:{code}'":
        ('ex=remaining time left_s (<= INVITE_TTL_S), nx; deleted if withdrawn',
         'one per previously created invite (per-author INVITE_MAX_LIVE 20)'),
    'src/services/matchmaker.py: _put_back_invite: zadd: index':
        ('EXPIRE INVITE_TTL_S in the same MULTI',
         'one zset per author; INVITE_MAX_LIVE trimming at next create'),
    'src/services/matchmaker.py: _reserve_players: set: _reserve_key(uid)':
        ('px=RESERVATION_TTL_MS (15 s); _release_players delete_if_equal',
         'one per user being started into a game'),
    "src/services/matchmaker.py: _restore_challenge: hset_if_absent: f'queue:prefs:{c_id}'":
        ('no TTL; deleted by leave_queue / withdraw / accept; prune_absent_challengers drops orphans',
         'one per user in the lobby (written only if absent)'),
    "src/services/matchmaker.py: _restore_challenge: sadd: 'active_queues'":
        ('no TTL; _prune_queue SREMs queues that became empty',
         'fixed single set; members = non-empty queues (<= challenges in the lobby)'),
    'src/services/matchmaker.py: _restore_challenge: zadd: queue_name':
        ('no TTL; ZREM on leave/accept (empty zset vanishes); prune_absent_challengers drops orphans',
         'one zset per time control with challenges; one member per challenger'),
    'src/services/matchmaker.py: address_invite: set: key':
        ('ex=int(left_s) (remaining, <= INVITE_TTL_S); only an existing live invite of the author (WATCH)',
         'same invite key; target_ids grows per direct challenge sent (rate-limited send), dies in <=15 min'),
    'src/services/matchmaker.py: cancel_private_invite: sadd: withdrawn':
        ('EXPIRE INVITE_TTL_S (900 s) in the same MULTI',
         'one set per cancelled code (len 4-16); route rate RATE_LIMIT_MATCHMAKING_JOIN 20/min -> <=300 per account'),
    "src/services/matchmaker.py: create_private_invite: set: f'invite:{code}'":
        ('ex=INVITE_TTL_S (900 s); deleted on accept/cancel',
         'per author INVITE_MAX_LIVE (20): oldest withdrawn past it'),
    "src/services/matchmaker.py: join_queue: hset: f'queue:prefs:{uid}'":
        ('no TTL; deleted by leave_queue / withdraw_rated_challenge / accept; prune_absent_challengers drops orphans',
         'one per user (join_queue leaves the previous challenge first)'),
    "src/services/matchmaker.py: join_queue: sadd: 'active_queues'":
        ('no TTL; _prune_queue removes queue names when empty',
         'fixed single set; members = non-empty queues'),
    'src/services/matchmaker.py: join_queue: zadd: queue_name':
        ('no TTL; ZREM on leave/accept; empty zset vanishes; prune_absent_challengers',
         'one member per challenger (previous challenge left first)'),
    'src/services/matchmaker.py: withdraw: set: _withdrawn_key(user_id)':
        ('ex=WITHDRAWN_TTL_S (60 s); deleted on next join',
         'one per user'),
    'src/services/mate_course.py: task_ids: set: _tasks_key(theme)':
        ('TTL TASK_CACHE_S (1 h)',
         'one per theme; theme checked against COURSE (fixed set)'),
    'src/services/mini_game_rooms.py: __aenter__: set: self.key':
        ('ex=LOCK_TTL_S (5 s), nx; delete_if_equal on exit',
         'one per room under an action; rate-limited'),
    "src/services/mini_game_rooms.py: _save: set: _key(room['code'])":
        ('ex=ROOM_TTL_S (2 h), renewed per action; closed when its creator opens one past ROOMS_PER_USER',
         'at most ROOMS_PER_USER (5) per creator (task 39.202)'),
    "src/services/mini_game_rooms.py: create: keep_latest_owned: f'minigame:rooms:{user.id}'":
        ('TTL ROOM_TTL_S (2 h), renewed by each create',
         'one per player, at most ROOMS_PER_USER (5) codes'),
    'src/services/move_check.py: evaluate_cached: set: _cache_key(board, version)':
        ('TTL CACHE_TTL_S (10 min)',
         'one per position evaluated; each new key costs an engine run (pool budget, move-check limits)'),
    'src/services/move_check.py: record_dispute: lpush: DISPUTES_KEY':
        ('no TTL, fixed single key',
         'LTRIM to DISPUTES_KEEP (2000) elements after each LPUSH'),
    "src/services/notifications.py: claim_once: set: f'notified:{kind}:{period}:{int(user_id)}'":
        ('ex=ONCE_MARKER_TTL_S (8 days)',
         'one per eligible user per kind per period (scheduled jobs: ~8 daily + 2 weekly markers per user)'),
    'src/services/oauth_flow.py: save_pending: set: _pending_key(provider, state)':
        ('TTL PENDING_TTL_S (10 min); GETDEL in the callback',
         'one per OAuth start; rate_limit oauth (240/min per IP) -> <=~2400 alive per IP (~1 MB)'),
    'src/services/oauth_flow.py: save_signup: set: _signup_key(provider, token)':
        ('TTL SIGNUP_TTL_S (15 min); GETDEL on use',
         'one per provider-confirmed new identity callback (needs a valid pending state)'),
    'src/services/personal_puzzles.py: answer: set: claim':
        ('TTL ANSWER_CLAIM_S (5 s)',
         'one per own personal puzzle answered (ownership checked first)'),
    "src/services/product_metrics.py: first_mark_today: set: f'product:active:{utc_today().isoformat()}:{user_id}'":
        ('TTL ACTIVE_MARK_TTL_S (2 days)',
         'one per (UTC day, active user) -> <=2x daily active users'),
    'src/services/puzzles.py: _finish: set: _session_key(owner)':
        ('TTL SESSION_TTL_S (2 h), SET NX restore',
         'one per solver (user id or guest UUID)'),
    'src/services/puzzles.py: _save_run: set: _run_key(user_id)':
        ('TTL run end + 600 s (min 60)',
         'one puzzle:run:{user_id} per signed-in player'),
    'src/services/puzzles.py: _save_session: set: _session_key(owner)':
        ('TTL SESSION_TTL_S (2 h)',
         'one per solver; guests keyed by any client UUID - bounded only by RATE_LIMIT_PUZZLES 240/min per IP'),
    'src/services/puzzles.py: _update_session: set: key':
        ('TTL SESSION_TTL_S (2 h)',
         'same session key, updated in place'),
    'src/services/study_room.py: _mutate: set: key':
        ('ex=ROOM_TTL_S (6 h) in the WATCH/MULTI',
         'same room key; contents capped (CHAT_KEEP 50, MAX_ARROWS/HIGHLIGHTS/OPTIONS, MAX_TEXT)'),
    'src/services/study_room.py: _save: set: _key(code)':
        ('ex=ROOM_TTL_S (6 h), renewed by every change; closed when its host opens one past ROOMS_PER_HOST',
         'at most ROOMS_PER_HOST (5) per host created within ROOM_TTL_S (task 39.202)'),
    "src/services/study_room.py: create: keep_latest_owned: f'study:host:{host_id}'":
        ('TTL ROOM_TTL_S (6 h), renewed by each create',
         'one per host, at most ROOMS_PER_HOST (5) codes'),
    'src/services/study_room.py: poll: hset: seen':
        ('EXPIRE ROOM_TTL_S (6 h) right after HSET; only for an existing room; HDEL only on admit refusal',
         'one hash per room; one field per distinct username ever polling (stale fields kept until TTL)'),
    'src/services/switches.py: announce: set: MAINTENANCE_KEY':
        ('TTL until the moment + 1 day (min 60 s); admin only',
         'fixed single key'),
    'src/services/switches.py: pause: hset: PAUSED_KEY':
        ('no TTL; HDEL on resume',
         'fixed single hash; fields limited to SWITCHES registry'),
    'src/services/two_factor.py: begin_setup: set: _pending_key(user.id)':
        ('TTL PENDING_SETUP_S',
         'one two_factor:pending:{user_id} per player'),
    'src/worker/tasks.py: _beat_heartbeat_async: set: BEAT_HEARTBEAT_KEY':
        ('TTL BEAT_HEARTBEAT_TTL_S (1 day)',
         'fixed single key'),
}
