# --- FILE: tests/test_game_state_paths.py ---
"""
Game state in Redis (src/services/game_state.py): rare branches: retry on a WATCH conflict, timeout loop leadership,
reconciliation, abort on the first move, berserk, game result with non-standard data. Time and sleep are stubbed,
the engine is not used. Complements test_game_state.py, test_timeouts_loop.py and test_game_end_reconciliation.py.
"""

import time

import chess
import pytest
from redis.exceptions import WatchError

from src.core.instance import WORKER_ID
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import game_state as gs
from src.services.game_state import (
    GAME_DEADLINES_KEY,
    PENDING_FINISH_KEY,
    abandon_timeout_ms,
    evaluate_clock_expiry,
    state_manager,
)
from tests.state_setup import add_move_row, set_state_fields

KVK = "8/8/8/8/8/8/8/K1k5 w - - 0 1"  # bare kings: nobody can deliver mate


class Recorder:
    """Connection manager stub: records broadcasts."""

    def __init__(self):
        self.sent: list[tuple[int, dict]] = []
        self.spectators: list[dict] = []

    async def send_personal_message(self, message, user_id):
        self.sent.append((user_id, message))

    async def broadcast_to_spectators(self, game_id, message):
        self.spectators.append(message)


async def _db_users(db_session, n=2) -> list[User]:
    users = [User(username=f"gsp_{i}", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                  rapid_rating=1500, classical_rating=1500) for i in range(n)]
    db_session.add_all(users)
    await db_session.commit()
    return users


def _watch_error_once(monkeypatch):
    """The first execute() of a WATCH/MULTI transaction fails with WatchError; the code must retry."""
    real = state_manager.redis.pipeline
    seen = {"failed": False}

    def pipeline(transaction=True):
        pipe = real(transaction)
        original = pipe.execute

        async def execute():
            if not seen["failed"]:
                seen["failed"] = True
                raise WatchError("changed")
            return await original()

        pipe.execute = execute
        return pipe

    monkeypatch.setattr(state_manager.redis, "pipeline", pipeline)
    return seen


# --- Pure rules -----------------------------------------------------------------------

async def test_abandon_rules_for_white_and_for_dead_draw():
    await state_manager.initialize_game(8001, 1, 2, 600000, 0)
    now = int(time.time() * 1000)
    state = await state_manager.get_game_state(8001)
    limit = abandon_timeout_ms(state)  # 10+0 is rapid: 5 minutes since the owner decision of 06.12.2026 (task 41.33)
    state.update(white_disconnected="true", white_disconnect_started_at=str(now - limit - 1))
    assert evaluate_clock_expiry(state, now) == ("0-1", 2, "abandoned")

    state.update(white_disconnected="false", black_disconnected="true",
                 black_disconnect_started_at=str(now - limit - 1))
    assert evaluate_clock_expiry(state, now) == ("1-0", 1, "abandoned")

    state["board_fen"] = KVK  # the remaining player has no mating material: a draw, not a win
    result, winner, _ = evaluate_clock_expiry(state, now)
    assert (result, winner) == ("1/2-1/2", None)


# --- WATCH conflicts ----------------------------------------------------------------------

async def test_update_if_in_progress_retries_and_refuses_finished(monkeypatch):
    await state_manager.initialize_game(8002, 1, 2, 600000, 0)
    seen = _watch_error_once(monkeypatch)
    before = await state_manager.update_if_in_progress(8002, {"draw_offer": "1"})
    assert seen["failed"] and before is not None
    assert (await state_manager.get_game_state(8002))["draw_offer"] == "1"

    await set_state_fields(8002, {"status": "completed"})
    assert await state_manager.update_if_in_progress(8002, {"draw_offer": ""}) is None
    assert await state_manager.update_if_in_progress(424242, {"draw_offer": ""}) is None


async def test_claim_game_end_retries_on_watch_error(monkeypatch):
    await state_manager.initialize_game(8003, 1, 2, 600000, 0)
    seen = _watch_error_once(monkeypatch)
    assert await state_manager.claim_game_end(8003, "1-0", "resignation") is not None
    assert seen["failed"]
    # a repeated claim and a claim rejected by the guard give None
    assert await state_manager.claim_game_end(8003, "1-0", "resignation") is None
    await state_manager.initialize_game(8004, 1, 2, 600000, 0)
    assert await state_manager.claim_game_end(8004, "1-0", "x", guard=lambda fresh: False) is None


# --- Berserk ------------------------------------------------------------------------------

async def test_apply_berserk_error_codes_and_retry(monkeypatch):
    assert (await state_manager.apply_berserk(404, 1))["code"] == "game_not_in_progress"

    await state_manager.initialize_game(8005, 1, 2, 600000, 0)
    assert (await state_manager.apply_berserk(8005, 1))["code"] == "berserk_unavailable"  # not an arena game

    await set_state_fields(8005, {"berserk_allowed": "1"})
    assert (await state_manager.apply_berserk(8005, 99))["code"] == "berserk_unavailable"  # not a player of the game

    seen = _watch_error_once(monkeypatch)
    ok = await state_manager.apply_berserk(8005, 1)
    assert seen["failed"] and ok["status"] == "ok" and ok["state"]["white_time_ms"] == 300000
    assert (await state_manager.apply_berserk(8005, 1))["status"] == "ignored"

    # Black is already too late after two plies
    await set_state_fields(8005, {"state_version": "2"})
    assert (await state_manager.apply_berserk(8005, 2))["code"] == "berserk_too_late"


# --- Disconnect and return -------------------------------------------------------------

async def test_disconnect_reconnect_ignore_players_without_live_game():
    manager = Recorder()
    await state_manager.handle_player_disconnect(1, manager)  # no game
    await state_manager.handle_player_reconnect(1, manager)
    await state_manager.initialize_game(8006, 1, 2, 600000, 0)
    await set_state_fields(8006, {"status": "completed"})
    await state_manager.handle_player_disconnect(1, manager)
    await state_manager.handle_player_reconnect(1, manager)
    assert manager.sent == []

    # the game exists but finished between read and write: the opponent is not notified
    await set_state_fields(8006, {"status": "in_progress"})
    real = state_manager._update_if_in_progress

    async def gone(*args, **kwargs):
        return None

    state_manager._update_if_in_progress = gone  # type: ignore[method-assign]
    try:
        await state_manager.handle_player_disconnect(1, manager)
        await set_state_fields(8006, {"white_disconnected": "true"})
        await state_manager.handle_player_reconnect(1, manager)
    finally:
        state_manager._update_if_in_progress = real  # type: ignore[method-assign]
    assert manager.sent == []


# --- Leadership and the timeout loop -----------------------------------------------------------

async def test_timeouts_leadership_variants(monkeypatch):
    redis = state_manager.redis
    assert await state_manager._hold_timeouts_leadership() is True  # free: take it
    assert await state_manager._hold_timeouts_leadership() is True  # already ours: extend it

    await redis.set(gs.TIMEOUTS_LEADER_KEY, "other-worker")
    assert await state_manager._hold_timeouts_leadership() is False

    async def boom(*args, **kwargs):
        raise RuntimeError("redis down")

    monkeypatch.setattr(redis, "set", boom)
    assert await state_manager._hold_timeouts_leadership() is True  # the pass still runs when Redis fails
    assert WORKER_ID


async def test_timeouts_loop_runs_pass_survives_errors_and_sleeps(monkeypatch):
    calls: list[str] = []

    async def leader():
        calls.append("leader")
        return True

    async def once(manager):
        calls.append("once")
        if calls.count("once") == 1:
            raise RuntimeError("redis down")  # a failed pass does not kill the loop

    async def reconcile(manager):
        calls.append("reconcile")

    sleeps = {"n": 0}
    real_sleep = gs.asyncio.sleep

    class Stop(BaseException):
        pass

    async def fake_sleep(seconds):
        await real_sleep(0)  # the reconciliation is its own task (task 39.105): it runs while the loop sleeps
        sleeps["n"] += 1
        if sleeps["n"] >= 2:
            raise Stop

    monkeypatch.setattr(state_manager, "_hold_timeouts_leadership", leader)
    monkeypatch.setattr(state_manager, "check_timeouts_once", once)
    monkeypatch.setattr(state_manager, "_maybe_reconcile", reconcile)
    monkeypatch.setattr(gs.asyncio, "sleep", fake_sleep)
    with pytest.raises(Stop):
        await state_manager.check_timeouts_loop(Recorder())
    assert calls == ["leader", "once", "leader", "once", "reconcile"]
    assert state_manager._reconcile_task is not None and state_manager._reconcile_task.done()


async def test_maybe_reconcile_is_throttled(monkeypatch):
    runs: list[int] = []

    async def fake_reconcile(now_ms, manager=None):
        runs.append(now_ms)

    monkeypatch.setattr(state_manager, "reconcile_unfinished_games", fake_reconcile)
    monkeypatch.setattr(state_manager, "_last_reconcile_ms", 0)
    await state_manager._maybe_reconcile(Recorder())
    await state_manager._maybe_reconcile(Recorder())  # too early
    assert len(runs) == 1


# --- Deadline check of a single game ----------------------------------------------------------

async def test_malformed_deadline_ids_and_vanished_games_are_cleaned():
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"not-a-number": 1, "9999": 1})
    await state_manager.redis.sadd("active_games", "9999")
    await state_manager.check_timeouts_once(Recorder(), now_ms=10_000)
    assert await state_manager.redis.zcard(GAME_DEADLINES_KEY) == 0
    assert "9999" not in await state_manager.redis.smembers("active_games")


async def test_stale_failure_counters_are_dropped(monkeypatch):
    monkeypatch.setattr(state_manager, "_timeout_failures", {777: (3, 5)})
    await state_manager.check_timeouts_once(Recorder(), now_ms=10_000)
    assert state_manager._timeout_failures == {}


async def test_due_game_with_time_left_gets_new_deadline():
    await state_manager.initialize_game(8010, 1, 2, 600000, 0)
    await set_state_fields(8010, {"state_version": "4"})
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"8010": 1})  # the deadline is "due" while plenty of time remains
    await state_manager.check_timeouts_once(Recorder(), now_ms=int(time.time() * 1000))
    assert await state_manager.redis.zscore(GAME_DEADLINES_KEY, "8010") > 1


async def test_flag_claim_lost_to_a_move_changes_nothing(monkeypatch):
    await state_manager.initialize_game(8011, 1, 2, 60000, 0)
    now = int(time.time() * 1000)
    await set_state_fields(8011, {"state_version": "4", "white_time_ms": "1000",
                                                 "last_move_at": str(now - 60000)})
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"8011": 1})

    async def lost(*args, **kwargs):
        return None

    monkeypatch.setattr(state_manager, "claim_game_end", lost)
    manager = Recorder()
    await state_manager.check_timeouts_once(manager, now_ms=now)
    assert manager.sent == []


async def test_first_move_timeout_aborts_and_notifies(db_session):
    white, black = await _db_users(db_session)
    game = Game(id=8012, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(8012, white.id, black.id, 180000, 0)
    now = int(time.time() * 1000)
    await set_state_fields(8012, {"last_move_at": str(now - 31_000)})
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"8012": 1})

    manager = Recorder()
    await state_manager.check_timeouts_once(manager, now_ms=now)
    assert {uid for uid, _ in manager.sent} == {white.id, black.id}
    assert manager.sent[0][1]["reason"] == "aborted" and manager.spectators
    assert "no_show" not in manager.sent[0][1]          # outside an arena an abort is only an abort (task 46.5)
    await db_session.refresh(game)
    assert game.status == GameStatus.ABORTED


async def test_check_first_move_abort_guards(db_session):
    white, black = await _db_users(db_session)
    manager = Recorder()
    assert await state_manager.check_first_move_abort_timeout(db_session, 404, manager) is False  # no game

    await state_manager.initialize_game(8013, white.id, black.id, 180000, 0)
    assert await state_manager.check_first_move_abort_timeout(db_session, 8013, manager) is False  # too early
    await set_state_fields(8013, {"state_version": "2", "last_move_at": "0"})
    assert await state_manager.check_first_move_abort_timeout(db_session, 8013, manager) is False  # moves already made
    await set_state_fields(8013, {"state_version": "0"})
    # abort without a manager: same result, no broadcast
    assert await state_manager.check_first_move_abort_timeout(db_session, 8013, None) is True


async def test_abort_game_error_codes(db_session):
    white, black = await _db_users(db_session)
    assert (await state_manager.abort_game(db_session, 404))["code"] == "game_not_in_progress"

    await state_manager.initialize_game(8014, white.id, black.id, 180000, 0)
    await set_state_fields(8014, {"state_version": "2"})
    assert (await state_manager.abort_game(db_session, 8014))["code"] == "abort_too_late"

    await set_state_fields(8014, {"state_version": "0"})
    refused = await state_manager.abort_game(db_session, 8014, guard=lambda fresh: False)
    assert refused["code"] == "game_not_in_progress"

    # between the read and the claim the game "grew" to two plies
    real = state_manager.claim_game_end

    async def claim_after_move(game_id, *args, **kwargs):
        await set_state_fields(game_id, {"state_version": "2"})
        return await real(game_id, *args, **kwargs)

    state_manager.claim_game_end = claim_after_move  # type: ignore[method-assign]
    try:
        late = await state_manager.abort_game(db_session, 8014)
    finally:
        del state_manager.claim_game_end
    assert late["code"] == "game_not_in_progress"


# --- Reconciliation -------------------------------------------------------------------------------

async def test_finish_pending_game_without_state_just_drops_registry_entry():
    await state_manager.redis.zadd(PENDING_FINISH_KEY, {"8020": 1})
    assert await state_manager._finish_pending_game(8020) is None
    assert await state_manager.redis.zcard(PENDING_FINISH_KEY) == 0


async def test_game_over_without_a_manager_only_runs_the_follow_up():
    ran: list[str] = []

    async def then():
        ran.append("then")

    await state_manager._deliver_game_over(None, 1, (1, 2), {"event": "game_over", "game_id": 1}, then)
    assert ran == ["then"]


# --- Restoring from the DB and the game result ---------------------------------------------------

async def test_recover_finished_game_gets_ttl_and_db_failure_returns_none(db_session, monkeypatch):
    white, black = await _db_users(db_session)
    game = Game(id=8030, white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED,
                base_time_ms=180000, increment_ms=0, result="1-0")
    db_session.add(game)
    await db_session.commit()

    state = await state_manager._recover_state_from_db(8030)
    assert state["status"] == "completed"

    class BrokenSession:
        async def __aenter__(self):
            raise RuntimeError("db down")

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(gs, "AsyncSessionLocal", BrokenSession)
    assert await state_manager._recover_state_from_db(8031) is None


async def test_finish_game_missing_game_and_bad_moves_and_failures(db_session, monkeypatch):
    white, black = await _db_users(db_session)
    assert await state_manager.finish_game(db_session, 404, "1-0", "resignation") == {}

    game = Game(id=8040, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=True)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(8040, white.id, black.id, 180000, 0)

    # telemetry with an illegal and a garbage move: the PGN stops at the first one
    for notation in ("e2e4", "e2e4", "zzzz"):
        await add_move_row(8040, {
            "player_id": white.id, "move_number": 1, "notation": notation, "san": notation, "fen_after": "",
            "time_taken_ms": 500, "window_blurred_before_move": False, "is_premove": False, "network_lag_ms": 0,
        })

    async def boom(*args, **kwargs):
        raise RuntimeError("anticheat down")

    monkeypatch.setattr(gs, "evaluate_game_telemetry", boom)
    from src.services import arena as arena_service
    monkeypatch.setattr(arena_service, "advance_after_game", boom)
    monkeypatch.setattr(gs, "schedule_game_analysis_in_background", lambda game_id: None)

    result = await state_manager.finish_game(db_session, 8040, "1-0", termination="resignation")
    assert "white_delta" in result
    await db_session.refresh(game)
    # A line that does not replay is never written truncated (review 2, C-01): the record the game kept stays.
    assert game.status == GameStatus.COMPLETED and "Nf3" not in (game.pgn or "")


async def test_finish_game_with_final_pgn_copies_metadata(db_session, monkeypatch):
    white, black = await _db_users(db_session)
    game = Game(id=8041, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False)
    db_session.add(game)
    await db_session.commit()
    # no state in Redis and no telemetry moves: the PGN is taken from final_pgn together with the headers
    pgn = '[Event "x"]\n[Site "Somewhere"]\n[Date "2026.01.02"]\n[ECO "C20"]\n[Result "1-0"]\n\n1. e4 e5 1-0'
    monkeypatch.setattr(gs, "schedule_game_analysis_in_background", lambda game_id: None)
    await state_manager.finish_game(db_session, 8041, "1-0", termination="checkmate", final_pgn=pgn)
    await db_session.refresh(game)
    assert game.pgn == pgn


async def test_finished_game_pgn_has_round_standard_termination_and_clocks(db_session, monkeypatch):
    white, black = await _db_users(db_session)
    game = Game(id=8042, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=2000, is_rated=False)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(8042, white.id, black.id, 180000, 2000)
    for player, notation, clock in ((white, "e2e4", 179_500), (black, "e7e5", 181_250), (white, "g1f3", None)):
        await add_move_row(8042, {
            "player_id": player.id, "move_number": 1, "notation": notation, "san": notation, "fen_after": "",
            "time_taken_ms": 500, "window_blurred_before_move": False, "is_premove": False, "network_lag_ms": 0,
            "clock_after_ms": clock,
        })
    monkeypatch.setattr(gs, "schedule_game_analysis_in_background", lambda game_id: None)

    await state_manager.finish_game(db_session, 8042, "0-1", termination="timeout")
    await db_session.refresh(game)

    assert '[Round "-"]' in game.pgn
    assert '[Termination "time forfeit"]' in game.pgn and game.termination == "timeout"
    assert "[%clk 0:02:59.5]" in game.pgn and "[%clk 0:03:01.25]" in game.pgn
    assert game.pgn.count("%clk") == 2  # the move without a recorded clock has no comment


@pytest.mark.parametrize("initial_fen, eco", [
    (None, "C60"),
    ("rnb1kbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", None),    # queen odds: no "Ruy Lopez" without a queen
])
async def test_an_opening_code_is_only_for_a_game_from_the_standard_start(db_session, monkeypatch, initial_fen, eco):
    """External review 27.12 (task 39.209): the code was read from the moves alone, so a game with odds (or Chess960)
    got the name of a line from the standard start in its PGN and games.eco."""
    white, black = await _db_users(db_session)
    game = Game(id=8043, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False, initial_fen=initial_fen)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(8043, white.id, black.id, 180000, 0)
    await set_state_fields(8043, {"moves_uci": "e2e4 e7e5 g1f3 b8c6 f1b5"})
    monkeypatch.setattr(gs, "schedule_game_analysis_in_background", lambda game_id: None)

    await state_manager.finish_game(db_session, 8043, "1-0", termination="resignation")
    await db_session.refresh(game)

    assert game.eco == eco
    assert f'[ECO "{eco or ""}"]' in game.pgn


async def test_a_stored_start_that_no_longer_validates_never_breaks_the_finish(db_session, monkeypatch):
    """Opus review of 39.209: the opening-code check rebuilt the start board, which refuses an impossible position - the
    finish failed inside the row lock and the reconciliation retried it for ever. Such a start just gets no code."""
    white, black = await _db_users(db_session)
    kings_only = "8/8/8/8/8/8/8/Kk6 w - - 0 1"       # adjacent kings: parses, but is not a valid position
    game = Game(id=8044, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False, initial_fen=kings_only)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(8044, white.id, black.id, 180000, 0)
    monkeypatch.setattr(gs, "schedule_game_analysis_in_background", lambda game_id: None)

    await state_manager.finish_game(db_session, 8044, "1/2-1/2", termination="agreement")
    await db_session.refresh(game)

    assert game.status == GameStatus.COMPLETED and game.eco is None


def test_every_termination_has_a_standard_pgn_word():
    from src.models.game_outcome import PGN_TERMINATION, Termination

    standard = {"abandoned", "adjudication", "death", "emergency", "normal", "rules infraction", "time forfeit",
                "unterminated"}
    assert set(PGN_TERMINATION) == set(Termination)
    assert set(PGN_TERMINATION.values()) <= standard


def test_built_pgn_of_bot_correspondence_and_simulated_games_has_round_and_standard_termination():
    from src.services.pgn_export import build_pgn

    pgn, _ = build_pgn(["f2f3", "e7e5", "g2g4", "d8h4"], white_name="a", black_name="b", result="0-1",
                       termination="checkmate")
    assert '[Round "-"]' in pgn and '[Termination "normal"]' in pgn
    legacy, _ = build_pgn([], white_name="a", black_name="b", result="1/2-1/2", termination="agreement")
    assert '[Termination "normal"]' in legacy  # a legacy spelling is normalised first
    unknown, _ = build_pgn([], white_name="a", black_name="b", result="*")
    assert "Termination" not in unknown



async def test_a_partial_telemetry_list_never_truncates_the_record(db_session, monkeypatch):
    """Review 2, C-01: after a Redis loss the telemetry holds only the moves since the recovery; the record is built
    from the state's full line (moves_uci), and the clocks are added only when the telemetry is that same line."""
    white, black = await _db_users(db_session)
    game = Game(id=8043, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(8043, white.id, black.id, 180000, 0)
    line = "f2f3 e7e5 g2g4 d8h4"  # the fool's mate, seven... four plies, all in the state
    await set_state_fields(8043, {"moves_uci": line})
    for notation in ("g2g4", "d8h4"):  # only the last two survived in the telemetry
        await add_move_row(8043, {
            "player_id": white.id, "move_number": 2, "notation": notation, "san": notation, "fen_after": "",
            "time_taken_ms": 500, "window_blurred_before_move": False, "is_premove": False, "network_lag_ms": 0,
            "clock_after_ms": 170_000,
        })
    monkeypatch.setattr(gs, "schedule_game_analysis_in_background", lambda game_id: None)

    await state_manager.finish_game(db_session, 8043, "0-1", termination="checkmate")
    await db_session.refresh(game)
    assert "1. f3 e5 2. g4 Qh4#" in game.pgn and game.eco  # the whole game, with its opening code
    assert "%clk" not in game.pgn  # the telemetry is not this line, so no clock is guessed


def test_recorded_pgn_refuses_a_line_that_does_not_replay():
    assert gs.recorded_pgn({"Result": "*"}, None, ["e2e4", "e2e4"], []) is None
    assert gs.recorded_pgn({"Result": "*"}, None, ["zzzz"], []) is None
    assert "1. e4" in gs.recorded_pgn({"Result": "*"}, None, ["e2e4"], [])


# --- Task 42.4: a no-show on the first move is an abort, never a rated flag - also in controls under 30 s ----------------

async def _short_game(db_session, game_id: int, base_ms: int = 15_000):
    white, black = await _db_users(db_session) if not hasattr(_short_game, "users") else _short_game.users
    game = Game(id=game_id, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=base_ms, increment_ms=0, is_rated=True)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(game_id, white.id, black.id, base_ms, 0)
    return game, white, black


async def test_a_15_second_game_without_a_first_move_is_aborted_not_lost(db_session):
    # External review 07.12: the first-move window was a literal 30 s while the clock was 15 s, so at 15.3 s the flag
    # fell first - a rated loss at ply 0.
    game, white, black = await _short_game(db_session, 8101)
    now = int(time.time() * 1000)
    await set_state_fields(8101, {"last_move_at": str(now - 15_400)})
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"8101": 1})

    manager = Recorder()
    await state_manager.check_timeouts_once(manager, now_ms=now)

    await db_session.refresh(game)
    assert game.status == GameStatus.ABORTED and game.result in (None, "*")
    assert manager.sent and manager.sent[0][1]["reason"] == "aborted"


async def test_the_first_move_deadline_is_never_later_than_the_clock():
    state = {"turn": "white", "state_version": 0, "last_move_at": 1_000, "white_time_ms": 15_000,
             "black_time_ms": 15_000, "white_id": 1, "black_id": 2}
    flag_at = 15_000 + gs.lag_allowance_ms(state, "white")
    assert gs.first_move_abort_ms(state) == flag_at                         # the abort falls when the flag would
    assert gs.next_timeout_deadline_ms(state) == 1_000 + flag_at
    assert gs.first_move_abort_ms({**state, "white_time_ms": 180_000}) == gs.FIRST_MOVE_ABORT_MS
    berserked = {**state, "white_time_ms": 15_000, "base_time_ms": 30_000}  # a berserk 30+0 before the first move
    assert gs.first_move_abort_ms(berserked) == flag_at


async def test_a_first_move_after_its_window_is_refused_and_the_game_aborted(db_session):
    game, white, black = await _short_game(db_session, 8102)
    now = int(time.time() * 1000)
    await set_state_fields(8102, {"last_move_at": str(now - 15_400)})

    late = await state_manager.process_atomic_move(8102, white.id, "c-late", "e2e4")
    assert late["status"] == "error" and late["reason"] == "game_inactive"
    assert late["fen"] and "state_version" in late                            # the client takes its shown move back
    state = await state_manager.get_game_state(8102)
    assert state["status"] == "in_progress" and not state.get("result")      # no flag result written

    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"8102": 1})
    await state_manager.check_timeouts_once(Recorder(), now_ms=int(time.time() * 1000))
    await db_session.refresh(game)
    assert game.status == GameStatus.ABORTED


async def test_a_game_recovered_from_the_db_keeps_its_moves_and_finishes_with_a_full_record(db_session):
    """
    Task 42.13 (external review of 07.12): after Redis lost a running game the state was rebuilt without moves_uci, and
    the move telemetry of the game is gone too. A game that then ended without a new move (a draw by agreement, a
    resignation) was recorded with line=[]: an arena draw counted as an "early draw" with 0 points, and the PGN lost the
    Seven Tag Roster, the clocks and the ECO. The moves are in games.pgn - the recovery now replays them.
    """
    white, black = await _db_users(db_session)
    played = "e2e4 e7e5 g1f3 b8c6 f1b5 a7a6"
    board = chess.Board()
    for uci in played.split():
        board.push_uci(uci)
    game = Game(id=8040, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False, board_fen=board.fen(), state_version=6,
                pgn="1. e4 e5 2. Nf3 Nc6 3. Bb5 a6")
    db_session.add(game)
    await db_session.commit()

    state = await state_manager._recover_state_from_db(8040)
    assert state["moves_uci"] == played

    await state_manager.finish_game(db_session, 8040, "1/2-1/2", termination="agreement")
    await db_session.refresh(game)
    assert '[White "' in game.pgn and "3. Bb5 a6" in game.pgn and '[ECO "' in game.pgn


async def test_a_recovered_game_with_unreplayable_history_keeps_the_old_fallback(db_session):
    """A stored PGN that does not lead to the stored position gives no moves_uci: the PGN replay stays the fallback."""
    white, black = await _db_users(db_session)
    game = Game(id=8041, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False, board_fen=chess.Board().fen(), state_version=2,
                pgn="1. e4 e5")
    db_session.add(game)
    await db_session.commit()
    state = await state_manager._recover_state_from_db(8041)
    assert "moves_uci" not in state


def test_a_finished_game_with_a_full_pgn_rebuilds_its_move_list_without_an_error(caplog):
    """
    Production 15.12.2026 (the first house bot games): a finished game is brought back from its row, whose PGN is the full
    document with headers but no FEN header (an ordinary start). restore_board split it into tokens, choked on "[Event",
    and logged "Move history lost" as an error on every such restoration.
    """
    board = chess.Board()
    for san in ("e4", "e5", "Nf3", "Nc6", "Bb5"):
        board.push_san(san)
    pgn = ('[Event "Arena"]\n[Site "regence.club"]\n[White "RookBot_W"]\n[Black "BishopBot_W"]\n[Result "*"]\n\n'
           '1. e4 e5 2. Nf3 Nc6 3. Bb5 *\n')
    with caplog.at_level("WARNING"):
        assert gs.recovered_moves_uci(board.fen(), pgn, None, 5) == "e2e4 e7e5 g1f3 b8c6 f1b5"
    assert "Move history lost" not in caplog.text and "Cannot replay" not in caplog.text


def test_a_start_that_cannot_be_set_up_leaves_the_move_list_unrebuilt():
    """Review of 42.13: a corrupt initial_fen must not make the whole recovery fail - the list is simply not rebuilt."""
    assert gs.recovered_moves_uci(chess.Board().fen(), "1. e4", "not a fen", 1) is None


async def test_recording_a_result_reads_redis_before_the_locks_and_replays_off_the_event_loop(db_session, monkeypatch):
    """
    Task 42.15 (external review of 07.12): _record_finish took FOR UPDATE on the game and both players, then read the
    Redis state and the move telemetry and replayed the whole game for the PGN on the event loop - network I/O and CPU
    while three rows were locked (bug classes 1 and 3). Now Redis is read before the first lock, and the replay runs in a
    worker thread.
    """
    import threading

    white, black = await _db_users(db_session)
    game = Game(id=8050, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=True)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(8050, white.id, black.id, 180000, 0)
    for uci in ("e2e4", "e7e5"):
        state = await state_manager.get_game_state(8050)
        await state_manager.process_atomic_move(8050, white.id if uci == "e2e4" else black.id, f"cmd-{uci}", uci,
                                                int(state["state_version"]))

    order: list[str] = []
    real_hgetall, real_read, real_get = state_manager.redis.hgetall, state_manager.read_all_moves, db_session.get

    async def hgetall(key):
        order.append("redis")
        return await real_hgetall(key)

    async def read_all_moves(game_id):
        order.append("redis")
        return await real_read(game_id)

    async def get(model, ident, **kwargs):
        if kwargs.get("with_for_update"):
            order.append("lock")
        return await real_get(model, ident, **kwargs)

    real_commit = db_session.commit

    async def commit():
        order.append("commit")
        await real_commit()

    replay_threads: list[bool] = []
    real_recorded = gs.recorded_pgn

    def recorded(*args, **kwargs):
        replay_threads.append(threading.current_thread() is threading.main_thread())
        return real_recorded(*args, **kwargs)

    monkeypatch.setattr(state_manager.redis, "hgetall", hgetall)
    monkeypatch.setattr(state_manager, "read_all_moves", read_all_moves)
    monkeypatch.setattr(db_session, "get", get)
    monkeypatch.setattr(db_session, "commit", commit)
    monkeypatch.setattr(gs, "recorded_pgn", recorded)
    await state_manager.finish_game(db_session, 8050, "1-0", termination="resignation")
    first_lock = order.index("lock")
    locked = order[first_lock:order.index("commit", first_lock)]   # from the first FOR UPDATE to the commit
    assert "redis" not in locked, order
    assert replay_threads == [False]
    await db_session.refresh(game)
    assert "1. e4 {" in game.pgn and "1... e5 {" in game.pgn and '[ECO "C20"]' in game.pgn


async def test_a_pending_finish_with_a_broken_end_code_is_recorded_once_not_retried_forever(db_session):
    """
    Task 42.17 (external review of 07.12): a pending finish whose hash lost its termination became "unknown", which the
    outcome registry refuses - InvalidOutcome on every reconciliation pass, every 30 s, forever, with the game stuck in
    progress. An end the registry refuses is now recorded as an adjudication (logged as an error) and leaves the queue.
    """
    white, black = await _db_users(db_session)
    game = Game(id=8060, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(8060, white.id, black.id, 180000, 0)
    assert await state_manager.claim_game_end(8060, "1-0", "resignation")
    await state_manager.redis.hdel(state_manager._get_key(8060), "termination")
    await state_manager.redis.zadd(PENDING_FINISH_KEY, {"8060": 1})
    assert await state_manager._finish_pending_game(8060) == "finished"
    await db_session.refresh(game)
    assert (game.status, game.result, game.termination) == (GameStatus.COMPLETED, "1-0", "adjudication")
    assert await state_manager.redis.zscore(PENDING_FINISH_KEY, "8060") is None


@pytest.mark.parametrize(("result", "termination", "recorded"), [
    ("1-0", None, ("1-0", "adjudication")),                       # the termination lost
    (None, "resignation", ("1/2-1/2", "adjudication")),           # the result lost: a draw, logged
    ("garbage", "checkmate", ("1/2-1/2", "adjudication")),        # a result that is not a finished one
    ("1/2-1/2", "agreement", ("1/2-1/2", "draw_agreement")),      # a legacy alias is a valid end, not a fallback
    ("1/2-1/2", gs.FLAG_DRAW_TERMINATION, ("1/2-1/2", gs.FLAG_DRAW_TERMINATION)),   # a flag draw stays itself
])
def test_recorded_end_falls_back_only_for_a_pair_the_registry_refuses(result, termination, recorded):
    """Review of 42.17: the fallback covers the broken pairs and never a valid one (aliases, flag draws)."""
    assert gs.recorded_end(1, result, termination) == recorded
