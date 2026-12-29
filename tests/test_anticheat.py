# --- FILE: tests/test_anticheat.py ---

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.move import Move
from src.models.user import User
from src.services import anticheat
from src.services.anticheat import evaluate_game_telemetry
from src.services.game_state import state_manager
from tests.state_setup import add_move_row


@pytest.mark.asyncio
async def test_human_telemetry_keeps_high_trust_factor(db_session):
    """On a series of "human" moves (varied time, no leaving the tab) trust_factor stays 100."""
    human = User(
        username="honest_gm", hashed_password="pw", bullet_rating=1850, blitz_rating=1850,
        rapid_rating=1850, classical_rating=1850, trust_factor=100, is_cheater=False
    )
    opponent = User(
        username="honest_opp", hashed_password="pw", bullet_rating=1840, blitz_rating=1840,
        rapid_rating=1840, classical_rating=1840, trust_factor=100, is_cheater=False
    )
    db_session.add_all([human, opponent])
    await db_session.commit()
    await db_session.refresh(human)
    await db_session.refresh(opponent)

    game = Game(
        white_player_id=human.id,
        black_player_id=opponent.id,
        status=GameStatus.COMPLETED,
        is_rated=True,
        result="1-0",
    )
    db_session.add(game)
    await db_session.commit()
    await db_session.refresh(game)

    human_times = [900, 1400, 3200, 8500, 2100, 14200, 1700, 6400, 950, 11800, 2800, 5100]
    moves = [
        Move(
            game_id=game.id,
            player_id=human.id if idx % 2 == 1 else opponent.id,
            move_number=idx + 4,
            notation="e2e4" if idx % 2 == 1 else "e7e5",
            san="e4" if idx % 2 == 1 else "e5",
            time_taken_ms=t_ms,
            window_blurred_before_move=False,
            is_premove=(idx == 9),
            network_lag_ms=15,
        )
        for idx, t_ms in enumerate(human_times, start=1)
    ]
    db_session.add_all(moves)
    await db_session.commit()

    report = await evaluate_game_telemetry(db_session, game.id)
    await db_session.refresh(human)

    assert report[human.id]["penalty"] == 0
    assert human.trust_factor == 100
    assert human.is_cheater is False


@pytest.mark.asyncio
async def test_robotic_blurred_telemetry_sends_to_review_without_flag(db_session):
    """
    A constant window_blurred_before_move=True and a monotonic time of 4500 ms lower trust_factor below 30: a review
    request goes to the moderator, but the flag stays off - only a moderator sets it (task 35.5).
    """
    cheater = User(
        username="tab_switcher_bot", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
        rapid_rating=1500, classical_rating=1500, trust_factor=100, is_cheater=False
    )
    victim = User(
        username="fair_victim", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
        rapid_rating=1500, classical_rating=1500, trust_factor=100, is_cheater=False
    )
    db_session.add_all([cheater, victim])
    await db_session.commit()
    await db_session.refresh(cheater)
    await db_session.refresh(victim)

    game = Game(
        white_player_id=cheater.id,
        black_player_id=victim.id,
        status=GameStatus.COMPLETED,
        is_rated=True,
        result="1-0",
    )
    db_session.add(game)
    await db_session.commit()
    await db_session.refresh(game)

    cheater_moves = [
        Move(
            game_id=game.id,
            player_id=cheater.id if move_num % 2 == 1 else victim.id,
            move_number=move_num,
            notation="g1f3" if move_num % 2 == 1 else "g8f6",
            san="Nf3" if move_num % 2 == 1 else "Nf6",
            time_taken_ms=4500,
            window_blurred_before_move=True,
            is_premove=False,
            network_lag_ms=10,
        )
        for move_num in range(1, 16)
    ]
    db_session.add_all(cheater_moves)
    await db_session.commit()

    report = await evaluate_game_telemetry(db_session, game.id)
    await db_session.refresh(cheater)

    assert report[cheater.id]["blur_ratio"] == 1.0
    assert report[cheater.id]["timing_cv"] == 0.0
    assert cheater.trust_factor < 30
    # Task 35.5: the automation only asks a moderator; the mark is a human decision.
    assert cheater.is_cheater is False
    review = await db_session.scalar(select(Report).where(
        Report.target_id == cheater.id, Report.kind == "cheat_review", Report.status == "open"))
    assert review is not None and review.reason == "auto"


@pytest.mark.asyncio
async def test_finish_game_triggers_telemetry_anticheat(db_session):
    """Checks the automatic launch of evaluate_game_telemetry inside state_manager.finish_game."""
    cheater = User(
        username="auto_ac_cheater", hashed_password="pw", bullet_rating=1400, blitz_rating=1400,
        rapid_rating=1400, classical_rating=1400, trust_factor=100, is_cheater=False
    )
    other = User(
        username="auto_ac_other", hashed_password="pw", bullet_rating=1400, blitz_rating=1400,
        rapid_rating=1400, classical_rating=1400, trust_factor=100, is_cheater=False
    )
    db_session.add_all([cheater, other])
    await db_session.commit()
    await db_session.refresh(cheater)
    await db_session.refresh(other)

    game = Game(
        white_player_id=cheater.id,
        black_player_id=other.id,
        status=GameStatus.IN_PROGRESS,
        base_time_ms=180000,
        increment_ms=0,
        is_rated=True,
    )
    db_session.add(game)
    await db_session.commit()
    await db_session.refresh(game)

    await state_manager.initialize_game(game.id, cheater.id, other.id, 180000, 0)

    # Use a valid sequence of short moves to build the PGN
    valid_uci_moves = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "d2d3", "g8f6", "b1c3", "d7d6"]
    for idx, uci in enumerate(valid_uci_moves, start=1):
        await add_move_row(game.id, {
            "player_id": cheater.id if idx % 2 == 1 else other.id,
            "move_number": idx,
            "notation": uci,
            "san": uci[:2] + "-" + uci[2:],
            "fen_after": "",
            "time_taken_ms": 4500,
            "window_blurred_before_move": True,
            "is_premove": False,
            "network_lag_ms": 5,
        })

    await state_manager.finish_game(db_session, game.id, "1-0", termination="checkmate")
    await db_session.refresh(cheater)

    assert cheater.trust_factor < 30
    assert cheater.is_cheater is False  # task 35.5: a review request, the mark is a moderator's decision


# --- Pure rules and refusal branches (added for coverage) ---

def _move(num, ms, blurred=False, premove=False):
    """An in-memory move (no database) for testing pure functions."""
    return Move(
        game_id=1, player_id=1, move_number=num, notation="e2e4", san="e4",
        time_taken_ms=ms, window_blurred_before_move=blurred, is_premove=premove,
    )


def test_blur_ratio_empty_and_short_post_opening():
    from src.services.anticheat import calculate_blur_ratio

    assert calculate_blur_ratio([]) == 0.0
    # fewer than three moves after the opening — all of the player's moves count
    moves = [_move(1, 1000, blurred=True), _move(2, 1000), _move(3, 1000), _move(4, 1000)]
    assert calculate_blur_ratio(moves) == 0.25


def test_timing_cv_needs_three_timed_non_premove_moves():
    from src.services.anticheat import calculate_timing_cv

    assert calculate_timing_cv([_move(1, 1000), _move(2, 0), _move(3, 1000, premove=True)]) == (1.0, 0.0)
    cv, mean = calculate_timing_cv([_move(1, 1000), _move(2, 1000), _move(3, 1000)])
    assert (cv, mean) == (0.0, 1000.0)


def test_penalty_tiers_for_blur_and_rhythm():
    from src.core.config import settings
    from src.services.anticheat import compute_telemetry_penalty

    n = max(settings.AC_THRESHOLDS.min_moves, 12)
    # steady 4 s rhythm without losing focus: only the rhythm penalty
    flat = [_move(i + 10, 4000) for i in range(n)]
    assert compute_telemetry_penalty(flat)["penalty"] == 40
    # a focus-loss share of 0.4 adds a penalty of 12
    some_blur = [_move(i + 10, 4000, blurred=(i % 5 < 2)) for i in range(10)]  # 4 of 10
    assert compute_telemetry_penalty(some_blur)["penalty"] == 40 + 12
    # share 0.5 -> +25
    half = [_move(i + 10, 4000, blurred=(i % 2 == 0)) for i in range(n)]
    assert compute_telemetry_penalty(half)["penalty"] == 40 + 25
    # too few moves — no penalty
    assert compute_telemetry_penalty(flat[:2])["penalty"] == 0


@pytest.mark.asyncio
async def test_evaluate_missing_game_and_missing_user(db_session):
    # no game
    assert await evaluate_game_telemetry(db_session, 424242) == {}

    # the game's player was deleted: they are skipped without crashing
    keeper = User(username="ac_keeper", hashed_password="pw")
    db_session.add(keeper)
    await db_session.commit()
    game = Game(white_player_id=keeper.id, black_player_id=999_999, status=GameStatus.COMPLETED, result="1-0")
    db_session.add(game)
    await db_session.commit()
    db_session.add_all([
        Move(game_id=game.id, player_id=keeper.id, move_number=1, notation="e2e4", san="e4", time_taken_ms=900),
        Move(game_id=game.id, player_id=999_999, move_number=2, notation="e7e5", san="e5", time_taken_ms=900),
    ])
    await db_session.commit()
    report = await evaluate_game_telemetry(db_session, game.id, force=True)
    assert set(report) == {keeper.id}


def test_trusted_premove_requires_fast_server_side_move():
    from src.core.config import settings
    from src.services.anticheat import trusted_premove

    assert trusted_premove(True, 0) is True
    assert trusted_premove(True, settings.AC_PREMOVE_MAX_ELAPSED_MS + 1) is False
    assert trusted_premove(False, 0) is False


def test_penalty_for_moderately_regular_rhythm():
    from src.services.anticheat import compute_telemetry_penalty

    # CV between 0.12 and 0.22 at an "engine-like" mean: rhythm penalty 22
    times = [3000, 4000, 3500, 4500, 3200, 3800, 4200, 3600]
    moves = [_move(i + 10, t) for i, t in enumerate(times)]
    metrics = compute_telemetry_penalty(moves)
    assert 0.12 < metrics["timing_cv"] <= 0.22
    assert metrics["penalty"] == 22


@pytest.mark.asyncio
async def test_evaluate_game_without_moves_returns_empty(db_session):
    a = User(username="ac_a", hashed_password="pw")
    b = User(username="ac_b", hashed_password="pw")
    db_session.add_all([a, b])
    await db_session.commit()
    game = Game(white_player_id=a.id, black_player_id=b.id, status=GameStatus.COMPLETED, result="1-0")
    db_session.add(game)
    await db_session.commit()
    assert await evaluate_game_telemetry(db_session, game.id) == {}


async def _human_game(db_session, prefix: str) -> tuple[User, Game]:
    """A finished game with a human rhythm on both sides: no penalty of its own, so only the same-IP signal acts."""
    player = User(username=f"{prefix}_player", hashed_password="pw", trust_factor=100)
    opponent = User(username=f"{prefix}_opp", hashed_password="pw", trust_factor=100)
    db_session.add_all([player, opponent])
    await db_session.commit()
    game = Game(white_player_id=player.id, black_player_id=opponent.id, status=GameStatus.COMPLETED, is_rated=True,
                result="1-0")
    db_session.add(game)
    await db_session.commit()
    times = [900, 1400, 3200, 8500, 2100, 14200, 1700, 6400, 950, 11800, 2800, 5100]
    db_session.add_all([Move(game_id=game.id, player_id=player.id if i % 2 else opponent.id, move_number=i + 4,
                             notation="e2e4", san="e4", time_taken_ms=t, window_blurred_before_move=False,
                             network_lag_ms=15) for i, t in enumerate(times, start=1)])
    await db_session.commit()
    return player, game


@pytest.mark.asyncio
async def test_engine_requests_from_the_players_address_reach_a_moderator(db_session, monkeypatch):
    """
    Task 42.12 (external review of 07.12): engine requests from another account at the player's address during the game
    were only logged. Now the count is kept in the game's telemetry summary, and from
    review_same_ip_engine_requests on, a moderator gets a review request saying why (context same_ip_engine:N).
    """
    from src.api import fair_play

    player, game = await _human_game(db_session, "same_ip")

    async def requests(game_id, player_id):
        return {777: 5} if player_id == player.id else {}

    monkeypatch.setattr(fair_play, "engine_requesters_during_game", requests)
    await evaluate_game_telemetry(db_session, game.id)
    await db_session.refresh(game)
    assert game.telemetry_summary["white"]["engine_requests_same_ip"] == 5
    assert game.telemetry_summary["black"]["engine_requests_same_ip"] == 0
    review = (await db_session.execute(select(Report).where(Report.target_id == player.id,
                                                            Report.kind == "cheat_review"))).scalar_one()
    assert review.context == "same_ip_engine:5" and review.game_id == game.id


@pytest.mark.asyncio
async def test_a_single_engine_request_from_the_address_is_only_recorded(db_session, monkeypatch):
    """Below the threshold - different people may share a network - the count is kept, nobody is reported."""
    from src.api import fair_play

    player, game = await _human_game(db_session, "one_ip")

    async def requests(game_id, player_id):
        return {777: 1} if player_id == player.id else {}

    monkeypatch.setattr(fair_play, "engine_requesters_during_game", requests)
    await evaluate_game_telemetry(db_session, game.id)
    await db_session.refresh(game)
    assert game.telemetry_summary["white"]["engine_requests_same_ip"] == 1
    assert (await db_session.execute(select(Report).where(Report.target_id == player.id))).first() is None


@pytest.mark.asyncio
async def test_a_class_behind_one_address_does_not_reach_a_moderator(db_session, monkeypatch):
    """
    Task 39.58 (cold audit 09.12): requests used to add up across accounts, so a school class behind one address, each
    pupil analysing a little, filed a review request on every game of every pupil. Now one account's requests count.
    """
    from src.api import fair_play

    player, game = await _human_game(db_session, "school")

    async def requests(game_id, player_id):
        return {pupil: 1 for pupil in range(1000, 1012)} if player_id == player.id else {}

    monkeypatch.setattr(fair_play, "engine_requesters_during_game", requests)
    await evaluate_game_telemetry(db_session, game.id)
    await db_session.refresh(game)
    summary = game.telemetry_summary["white"]
    assert (summary["engine_requests_same_ip"], summary["engine_accounts_same_ip"]) == (12, 12)
    assert (await db_session.execute(select(Report).where(Report.target_id == player.id))).first() is None


@pytest.mark.asyncio
async def test_rotating_accounts_reach_a_moderator_at_the_total(db_session, monkeypatch):
    """Independent review of #777: accounts rotated below the per-account bar still add up to the higher total bar."""
    from src.api import fair_play

    player, game = await _human_game(db_session, "rotation")

    async def requests(game_id, player_id):
        return {helper: 4 for helper in range(2000, 2008)} if player_id == player.id else {}

    monkeypatch.setattr(fair_play, "engine_requesters_during_game", requests)
    await evaluate_game_telemetry(db_session, game.id)
    review = (await db_session.execute(select(Report).where(Report.target_id == player.id,
                                                            Report.kind == "cheat_review"))).scalar_one()
    assert review.context == "same_ip_engine_total:32:8"


# --- The retry sweep (task 39.230) -----------------------------------------------------------------------------------

SWEEP_NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


async def _trust(db_session, user_id: int) -> int:
    """The player's trust factor read afresh: the sweep detaches the session's objects after each game."""
    return await db_session.scalar(select(User.trust_factor).where(User.id == user_id))


async def _marked(db_session, game_id: int) -> bool:
    """Whether the game carries the evaluation mark and its summary, read afresh."""
    row = (await db_session.execute(select(Game.telemetry_evaluated_at, Game.telemetry_summary)
                                    .where(Game.id == game_id))).one()
    return row[0] is not None and row[1] is not None


async def _robotic_game(db_session, prefix: str, *, finished_ago: timedelta = timedelta(hours=1), is_rated: bool = True,
                        status: GameStatus = GameStatus.COMPLETED, simulation: bool = False, summary: dict | None = None,
                        marked: bool = False, moves: bool = True) -> tuple[User, Game]:
    """A finished game whose white side plays an even, blurred engine rhythm (a penalty), left unevaluated: the state a
    failed follow-up leaves (no mark, no summary) unless the keywords say otherwise."""
    cheater = User(username=f"{prefix}_cheater", hashed_password="pw", trust_factor=100)
    victim = User(username=f"{prefix}_victim", hashed_password="pw", trust_factor=100)
    db_session.add_all([cheater, victim])
    await db_session.commit()
    game = Game(white_player_id=cheater.id, black_player_id=victim.id, status=status, is_rated=is_rated,
                result="1-0" if status == GameStatus.COMPLETED else None,
                is_simulation=simulation, finished_at=SWEEP_NOW - finished_ago,
                telemetry_evaluated_at=SWEEP_NOW - finished_ago if marked else None)
    if summary is not None:
        game.telemetry_summary = summary
    db_session.add(game)
    await db_session.commit()
    if moves:
        db_session.add_all([Move(game_id=game.id, player_id=cheater.id if n % 2 else victim.id, move_number=n,
                                 notation="g1f3", san="Nf3", time_taken_ms=4500, window_blurred_before_move=True,
                                 is_premove=False, network_lag_ms=10) for n in range(1, 16)])
        await db_session.commit()
    return cheater, game


@pytest.mark.asyncio
async def test_the_sweep_evaluates_a_rated_game_whose_follow_up_failed_and_only_once(db_session):
    """Task 39.229/39.230: a failed evaluation (a deadlock, a lost connection) left the game unmarked and nothing came
    back to it - the penalty was lost. The hourly sweep evaluates it; its second run finds the mark and penalises nobody."""
    cheater, game = await _robotic_game(db_session, "sweep_once")
    cheater_id, game_id = cheater.id, game.id

    assert await anticheat.evaluate_missed(db_session, now=SWEEP_NOW) == (1, 0)
    penalised = await _trust(db_session, cheater_id)
    assert penalised < 100 and await _marked(db_session, game_id)

    assert await anticheat.evaluate_missed(db_session, now=SWEEP_NOW) == (0, 0)
    assert await _trust(db_session, cheater_id) == penalised


@pytest.mark.asyncio
@pytest.mark.parametrize(("case", "options"), [
    ("unrated: the follow-up does not evaluate it either", {"is_rated": False}),
    ("aborted", {"status": GameStatus.ABORTED}),
    ("a simulation", {"simulation": True}),
    ("evaluated before the mark existed: its summary is there", {"summary": {"white": {"moves": 8}}}),
    ("already marked", {"marked": True}),
    ("no moves", {"moves": False}),
    ("inside the grace: the follow-up's turn", {"finished_ago": anticheat.RETRY_GRACE - timedelta(seconds=1)}),
    ("past the window", {"finished_ago": anticheat.RETRY_WINDOW + timedelta(seconds=1)}),
])
async def test_the_sweep_leaves_games_the_evaluation_is_not_owed(db_session, case, options):
    """Only a rated, completed, real game with moves, no mark and no summary, finished between RETRY_GRACE and
    RETRY_WINDOW ago is evaluated again; a game evaluated before 28.12 (no mark yet, but a summary) is never penalised
    twice."""
    cheater, _ = await _robotic_game(db_session, "sweep_skip", **options)
    cheater_id = cheater.id

    assert await anticheat.evaluate_missed(db_session, now=SWEEP_NOW) == (0, 0), case
    assert await _trust(db_session, cheater_id) == 100, case


@pytest.mark.asyncio
@pytest.mark.parametrize("finished_ago", [anticheat.RETRY_GRACE + timedelta(seconds=1),
                                          anticheat.RETRY_WINDOW - timedelta(seconds=1)])
async def test_the_sweep_takes_a_game_just_inside_its_window(db_session, finished_ago):
    """The edges of the window by an injected clock: a second past the grace and a second before the window ends."""
    cheater, _ = await _robotic_game(db_session, "sweep_edge", finished_ago=finished_ago)
    cheater_id = cheater.id

    assert await anticheat.evaluate_missed(db_session, now=SWEEP_NOW) == (1, 0)
    assert await _trust(db_session, cheater_id) < 100


@pytest.mark.asyncio
async def test_one_failed_game_does_not_stop_the_sweep(db_session, monkeypatch):
    """A failure of one game is logged and counted; the next game is still evaluated, and the failed one stays unmarked
    for the next run."""
    _, first = await _robotic_game(db_session, "sweep_fail_a", finished_ago=timedelta(hours=2))
    second_cheater, second = await _robotic_game(db_session, "sweep_fail_b")
    first_id, second_cheater_id = first.id, second_cheater.id   # the sweep detaches the loaded rows: read ids first
    real = anticheat.evaluate_game_telemetry

    async def failing_first(db, game_id, force=False):
        if game_id == first_id:
            raise ConnectionError("lost")
        return await real(db, game_id, force)

    monkeypatch.setattr(anticheat, "evaluate_game_telemetry", failing_first)
    assert await anticheat.evaluate_missed(db_session, now=SWEEP_NOW) == (1, 1)
    assert await _trust(db_session, second_cheater_id) < 100 and not await _marked(db_session, first_id)


def test_the_sweep_is_scheduled_hourly_on_the_analysis_queue():
    from src.worker.celery_app import ACKS_LATE_TASKS, celery_app

    assert "evaluate_missed_telemetry" in {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert celery_app.conf.task_routes["evaluate_missed_telemetry"] == {"queue": "analysis"}
    assert "evaluate_missed_telemetry" in ACKS_LATE_TASKS
