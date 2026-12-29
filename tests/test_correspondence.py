"""
Correspondence games (task 17.2, src/services/correspondence.py): a challenge by name and an open one, accepting it,
moves checked on the server against the stored line, the end on the board with a finished copy in games, resignation,
draw offers, the deadline task, and the refusals (days, self, blocks, an old page, not your move).
"""

import datetime as dt
import random

import chess
import pytest
from sqlalchemy import func, select

from src.core.errors import DomainValueError
from src.core.security import create_user_token
from src.models.correspondence import CorrespondenceGame
from src.models.game import Game
from src.models.social import Block, Notification
from src.models.user import User
from src.services import correspondence, correspondence_rules
from src.services.game_engine import FLAG_DRAW_TERMINATION

API = "/api/v1/correspondence"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _start(client, author_token, acceptor_token, color="white", days=3) -> dict:
    challenge = client.post(f"{API}/challenges", json={"opponent": "player2", "days": days, "color": color},
                            headers=_auth(author_token))
    assert challenge.status_code == 200, challenge.text
    game = client.post(f"{API}/challenges/{challenge.json()['id']}/accept", headers=_auth(acceptor_token))
    assert game.status_code == 200, game.text
    return game.json()


def _move(client, token, game_id, uci, ply):
    return client.post(f"{API}/games/{game_id}/move", json={"move": uci, "ply": ply}, headers=_auth(token))


async def test_a_challenge_by_name_starts_a_game_and_mate_ends_it_into_the_archive(
        client, token_user_1, token_user_2, test_user_1, test_user_2, db_session):
    game = _start(client, token_user_1, token_user_2)
    assert game["white"]["username"] == "player1" and game["my_color"] == "black" and not game["my_turn"]
    assert game["status"] == "active" and game["days_per_move"] == 3 and game["turn_deadline"]
    kinds = set((await db_session.execute(select(Notification.kind))).scalars())
    assert {"correspondence_challenge", "correspondence_accepted"} <= kinds

    # Fool's mate: the moves alternate, each checked against the line the player saw.
    line = [("f2f3", token_user_1), ("e7e5", token_user_2), ("g2g4", token_user_1), ("d8h4", token_user_2)]
    for ply, (uci, token) in enumerate(line):
        response = _move(client, token, game["id"], uci, ply)
        assert response.status_code == 200, response.text
    final = response.json()
    assert (final["status"], final["result"], final["termination"]) == ("finished", "0-1", "checkmate")
    archived = await db_session.get(Game, final["game_id"])
    assert archived is not None and archived.result == "0-1" and archived.is_rated is False
    assert archived.site == correspondence.SITE and "Qh4#" in archived.pgn
    assert archived.winner_id == test_user_2.id


async def test_refusals_on_moves(client, token_user_1, token_user_2):
    game = _start(client, token_user_1, token_user_2)
    assert _move(client, token_user_2, game["id"], "e7e5", 0).json()["detail"]["code"] == "not_your_turn"
    assert _move(client, token_user_1, game["id"], "e2e5", 0).status_code == 400  # illegal
    assert _move(client, token_user_1, game["id"], "e2e4", 0).status_code == 200
    # The same move again from the old page: the line has moved on.
    stale = _move(client, token_user_1, game["id"], "d2d4", 0)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "move_out_of_sync"


async def test_open_challenge_resignation_and_draws(client, token_user_1, token_user_2, db_session):
    open_one = client.post(f"{API}/challenges", json={"days": 1, "color": "black"}, headers=_auth(token_user_1)).json()
    assert open_one["to"] is None
    seen = client.get(API, headers=_auth(token_user_2)).json()
    assert [c["id"] for c in seen["open"]] == [open_one["id"]] and seen["days_options"] == [1, 2, 3, 5, 7, 14]
    assert client.get(API, headers=_auth(token_user_1)).json()["open"] == []  # one's own is under "outgoing"
    game = client.post(f"{API}/challenges/{open_one['id']}/accept", headers=_auth(token_user_2)).json()
    assert game["white"]["username"] == "player2"  # the author wanted Black

    offered = client.post(f"{API}/games/{game['id']}/draw", headers=_auth(token_user_2)).json()
    assert offered["draw_offer"] == "white"
    declined = client.post(f"{API}/games/{game['id']}/draw/decline", headers=_auth(token_user_1)).json()
    assert declined["draw_offer"] is None
    client.post(f"{API}/games/{game['id']}/draw", headers=_auth(token_user_1))
    agreed = client.post(f"{API}/games/{game['id']}/draw", headers=_auth(token_user_2)).json()
    assert (agreed["result"], agreed["termination"]) == ("1/2-1/2", "draw_agreement")

    second = _start(client, token_user_1, token_user_2)
    resigned = client.post(f"{API}/games/{second['id']}/resign", headers=_auth(token_user_2)).json()
    assert (resigned["result"], resigned["termination"]) == ("1-0", "resignation")
    after = client.post(f"{API}/games/{second['id']}/resign", headers=_auth(token_user_1))
    assert after.json()["detail"]["code"] == "game_not_in_progress"


async def test_a_move_declines_the_opponents_draw_offer(client, token_user_1, token_user_2):
    game = _start(client, token_user_1, token_user_2)
    client.post(f"{API}/games/{game['id']}/draw", headers=_auth(token_user_2))
    assert _move(client, token_user_1, game["id"], "e2e4", 0).json()["draw_offer"] is None


async def test_challenge_refusals(client, token_user_1, token_user_2, test_user_1, test_user_2, db_session):
    def challenge(body):
        return client.post(f"{API}/challenges", json=body, headers=_auth(token_user_1))

    assert challenge({"opponent": "player2", "days": 4}).json()["detail"]["code"] == "correspondence_days_invalid"
    assert challenge({"opponent": "player1", "days": 3}).json()["detail"]["code"] == "self_play"
    assert challenge({"opponent": "nobody", "days": 3}).status_code == 404
    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()
    blocked = challenge({"opponent": "player2", "days": 3})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "challenge_closed"

    own = challenge({"days": 3}).json()
    assert client.post(f"{API}/challenges/{own['id']}/accept", headers=_auth(token_user_1)).json()["detail"]["code"] \
        == "own_challenge"
    assert client.delete(f"{API}/challenges/{own['id']}", headers=_auth(token_user_2)).status_code == 409
    assert client.delete(f"{API}/challenges/{own['id']}", headers=_auth(token_user_1)).status_code == 204
    assert client.get(API).status_code == 401


async def test_the_deadline_task_ends_overdue_games_on_time(client, token_user_1, token_user_2, db_session):
    game = _start(client, token_user_1, token_user_2, days=1)
    _move(client, token_user_1, game["id"], "e2e4", 0)
    later = dt.datetime.now(dt.UTC) + dt.timedelta(days=1, minutes=1)
    assert await correspondence.expire_overdue(db_session, dt.datetime.now(dt.UTC)) == 0
    assert await correspondence.expire_overdue(db_session, later) == 1
    row = await db_session.get(CorrespondenceGame, game["id"])
    await db_session.refresh(row)
    assert (row.status, row.result, row.termination) == ("finished", "1-0", "timeout")  # Black missed the move
    assert row.turn_deadline is None and row.game_id is not None


async def test_the_side_to_move_is_reminded_once_per_deadline(
        client, token_user_1, token_user_2, test_user_1, test_user_2, db_session):
    """Task 35.19: a day before the deadline (12 h in a one-day game) the side to move gets one reminder; a move sets a
    new deadline, which is reminded again."""
    game = _start(client, token_user_1, token_user_2, days=3)  # player1 has White and moves first
    now = dt.datetime.now(dt.UTC)
    assert await correspondence.remind_due(db_session, now) == 0  # three days ahead: too early
    near = now + dt.timedelta(days=2, hours=1)  # 23 h before the deadline
    assert await correspondence.remind_due(db_session, near) == 1
    assert await correspondence.remind_due(db_session, near + dt.timedelta(hours=1)) == 0  # once per deadline
    reminder = (await db_session.execute(select(Notification).where(
        Notification.user_id == test_user_1.id, Notification.kind == "correspondence_reminder"))).scalar_one()
    assert reminder.payload == {"game_id": game["id"], "opponent": test_user_2.username, "hours": 22}

    _move(client, token_user_1, game["id"], "e2e4", 0)  # Black's deadline now runs
    later = dt.datetime.now(dt.UTC) + dt.timedelta(days=2, hours=1)
    assert await correspondence.remind_due(db_session, later) == 1
    assert await db_session.scalar(select(Notification.id).where(
        Notification.user_id == test_user_2.id, Notification.kind == "correspondence_reminder")) is not None


def test_reminder_rules():
    now = dt.datetime(2026, 12, 3, 12, tzinfo=dt.UTC)
    assert correspondence_rules.reminder_lead(1) == dt.timedelta(hours=12)
    assert correspondence_rules.reminder_lead(7) == dt.timedelta(hours=24)
    assert not correspondence_rules.reminder_due(now + dt.timedelta(hours=13), 1, now)
    assert correspondence_rules.reminder_due(now + dt.timedelta(hours=12), 1, now)
    assert not correspondence_rules.reminder_due(now - dt.timedelta(minutes=1), 1, now)  # past: expiry, not a reminder
    assert correspondence_rules.hours_left(now + dt.timedelta(minutes=30), now) == 1


def test_pure_rules():
    assert correspondence_rules.colors("white", 1, 2) == (1, 2)
    assert correspondence_rules.colors("black", 1, 2) == (2, 1)
    assert correspondence_rules.colors("random", 1, 2, random.Random(0)) in ((1, 2), (2, 1))
    board, line, outcome = correspondence_rules.play("e2e4", "e7e5")
    assert line == "e2e4 e7e5" and outcome is None and board.turn == chess.WHITE
    with pytest.raises(DomainValueError):
        correspondence_rules.play("", "e2e5")
    with pytest.raises(DomainValueError):
        correspondence_rules.play("", "nonsense")
    assert correspondence_rules.resignation("white") == "0-1"
    # A lone king cannot mate: the side that missed its deadline against it draws (FIDE 6.9).
    lone = chess.Board("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1")
    assert correspondence_rules.timeout(lone) == ("1/2-1/2", FLAG_DRAW_TERMINATION)


async def test_a_bot_or_archive_row_cannot_be_challenged(client, token_user_1, db_session):
    db_session.add(User(username="morphy_bot", hashed_password="x", is_bot=True))
    await db_session.commit()
    response = client.post(f"{API}/challenges", json={"opponent": "morphy_bot", "days": 3}, headers=_auth(token_user_1))
    assert response.status_code == 404


async def test_a_stranger_cannot_send_a_child_a_personal_challenge(client, token_user_1, token_user_2, test_user_2,
                                                                  db_session):
    """Task 36.1 (contact_rules.may_invite): a challenge by name to a child in kid mode needs the child to follow the
    sender; an open challenge stays open to everyone."""
    test_user_2.kid_mode = True
    await db_session.commit()
    personal = client.post(f"{API}/challenges", json={"opponent": "player2", "days": 3, "color": "white"},
                           headers=_auth(token_user_1))
    # Unknown to a stranger, like a missing name (owner decision 08.12.2026, task 44.5), not just closed.
    assert personal.status_code == 404 and personal.json()["detail"]["code"] == "player_not_found"
    client.post("/api/v1/social/follow/player1", headers=_auth(token_user_2))
    allowed = client.post(f"{API}/challenges", json={"opponent": "player2", "days": 3, "color": "white"},
                          headers=_auth(token_user_1))
    assert allowed.status_code == 200


async def test_a_challenge_by_name_is_checked_again_when_it_is_accepted(client, db_session, token_user_1, token_user_2,
                                                                       test_user_1, test_user_2):
    """
    Task 39.164 (cold audit 24.12): the rule of personal invitations holds at the answer too, as for direct challenges
    (task 51.5). A stranger's challenge waits and the addressee turns kid mode on: accepting it is refused
    (challenge_closed) and no game starts; once the child follows the author, the same challenge is accepted. The other
    way round, an author who turned kid mode on and does not follow the addressee cannot be accepted either. An open
    challenge stays public: a child accepts a stranger's open challenge as before.
    """
    third = User(username="player3", hashed_password="x")
    db_session.add(third)
    await db_session.commit()
    token_user_3 = create_user_token(third)

    def challenge(token, opponent=None):
        body = {"days": 3, "color": "white"} | ({"opponent": opponent} if opponent else {})
        response = client.post(f"{API}/challenges", json=body, headers=_auth(token))
        assert response.status_code == 200, response.text
        return response.json()["id"]

    def accept(token, challenge_id):
        return client.post(f"{API}/challenges/{challenge_id}/accept", headers=_auth(token))

    async def games() -> int:
        return len((await db_session.execute(select(CorrespondenceGame.id))).all())

    to_child = challenge(token_user_1, "player2")
    from_child = challenge(token_user_2, "player3")
    test_user_2.kid_mode = True
    await db_session.commit()

    for token, waiting in ((token_user_2, to_child), (token_user_3, from_child)):
        closed = accept(token, waiting)
        assert closed.status_code == 403 and closed.json()["detail"]["code"] == "challenge_closed", closed.text
    assert await games() == 0
    # The child follows both: the same challenges are accepted.
    for name in ("player1", "player3"):
        assert client.post(f"/api/v1/social/follow/{name}", headers=_auth(token_user_2)).status_code == 200
    assert accept(token_user_2, to_child).status_code == 200
    assert accept(token_user_3, from_child).status_code == 200
    assert await games() == 2

    # An open challenge is public, like a lobby seek: the child accepts a stranger's (player1 unfollowed).
    assert client.delete("/api/v1/social/follow/player1", headers=_auth(token_user_2)).status_code == 200
    assert accept(token_user_2, challenge(token_user_1)).status_code == 200


def test_the_reminder_task_is_scheduled():
    from src.worker.celery_app import celery_app

    assert celery_app.conf.beat_schedule["remind-correspondence"]["task"] == "remind_correspondence"


# --- Vacation (task 35.19, owner decision 03.12.2026: 14 days a year) -------------------------------------------

async def test_a_vacation_moves_the_running_deadline_and_the_next_one_starts_after_it(
        client, token_user_1, token_user_2, db_session):
    game = _start(client, token_user_1, token_user_2, days=3)  # player1 is White and moves first
    before = dt.datetime.fromisoformat(game["turn_deadline"])
    booked = client.post(f"{API}/vacation", json={"days": 5}, headers=_auth(token_user_1))
    assert booked.status_code == 200, booked.text
    assert booked.json()["days_left"] == 9 and booked.json()["until"] is not None
    page = client.get(f"{API}/games/{game['id']}", headers=_auth(token_user_1)).json()
    moved = dt.datetime.fromisoformat(page["turn_deadline"])
    assert moved - before == dt.timedelta(days=5)  # White's own deadline moved by the vacation

    # player2 books a vacation too; White's move then starts Black's three days only after it ends.
    assert client.post(f"{API}/vacation", json={"days": 2}, headers=_auth(token_user_2)).status_code == 200
    after_move = _move(client, token_user_1, game["id"], "e2e4", 0).json()
    black_deadline = dt.datetime.fromisoformat(after_move["turn_deadline"])
    assert black_deadline > dt.datetime.now(dt.UTC) + dt.timedelta(days=4, hours=23)


async def test_vacation_refusals_and_the_yearly_allowance(client, token_user_1):
    status = client.get(API, headers=_auth(token_user_1)).json()["vacation"]
    assert status == {"days_per_year": 14, "days_left": 14, "until": None}
    too_long = client.post(f"{API}/vacation", json={"days": 15}, headers=_auth(token_user_1))
    assert too_long.status_code == 400 and too_long.json()["detail"]["code"] == "vacation_days_invalid"
    assert client.post(f"{API}/vacation", json={"days": 14}, headers=_auth(token_user_1)).status_code == 200
    again = client.post(f"{API}/vacation", json={"days": 1}, headers=_auth(token_user_1))
    assert again.status_code == 409 and again.json()["detail"]["code"] == "vacation_active"


async def test_a_booking_stamped_by_an_earlier_clock_still_sees_the_first_vacation(db_session, test_user_1, monkeypatch):
    """#1829: the second of two bookings may read an earlier moment than the first (a double click whose requests take
    the row lock in the other order than they read the clock, two hosts, an NTP step). The first vacation then starts
    after that moment - not "in progress" - yet it must still refuse a second one."""
    from src.models.correspondence import CorrespondenceVacation

    first = dt.datetime(2026, 12, 29, 12, tzinfo=dt.UTC)
    clock = iter([first, first - dt.timedelta(milliseconds=200)])
    monkeypatch.setattr(correspondence, "_now", lambda: next(clock))
    await correspondence.start_vacation(db_session, test_user_1, 3)
    with pytest.raises(correspondence.DomainError) as refused:
        await correspondence.start_vacation(db_session, test_user_1, 3)
    assert refused.value.code == "vacation_active"
    booked = await db_session.scalar(select(func.count(CorrespondenceVacation.id)).where(
        CorrespondenceVacation.user_id == test_user_1.id))
    assert booked == 1


async def test_the_allowance_counts_this_year_only(db_session, test_user_1):
    from src.models.correspondence import CorrespondenceVacation

    now = dt.datetime(2026, 12, 3, 12, tzinfo=dt.UTC)
    db_session.add_all([CorrespondenceVacation(user_id=test_user_1.id, starts_at=now - dt.timedelta(days=60), days=10),
                        CorrespondenceVacation(user_id=test_user_1.id, starts_at=dt.datetime(2025, 12, 20, tzinfo=dt.UTC),
                                               days=14)])
    await db_session.commit()
    assert (await correspondence.vacation_status(db_session, test_user_1, now))["days_left"] == 4
    with pytest.raises(correspondence.DomainError):
        await correspondence.start_vacation(db_session, test_user_1, 5, now)


def test_vacation_rules():
    now = dt.datetime(2026, 12, 3, 12, tzinfo=dt.UTC)
    assert correspondence_rules.vacation_days_left(3) == 11 and correspondence_rules.vacation_days_left(20) == 0
    assert correspondence_rules.deadline_after(now, 2, None) == now + dt.timedelta(days=2)
    assert correspondence_rules.deadline_after(now, 2, now + dt.timedelta(days=5)) == now + dt.timedelta(days=7)
    assert correspondence_rules.deadline_after(now, 2, now - dt.timedelta(days=1)) == now + dt.timedelta(days=2)


# --- A deadline that has passed is final (cold audit 03.12.2026, task 39.3) -------------------------------------------

async def _overdue(db_session, game_id: int) -> CorrespondenceGame:
    """Puts the running deadline one minute in the past, as if the deadline task has not run yet."""
    row = await db_session.get(CorrespondenceGame, game_id)
    await db_session.refresh(row)
    row.turn_deadline = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
    await db_session.commit()
    return row


async def _finished_on_time(db_session, row: CorrespondenceGame) -> tuple:
    await db_session.refresh(row)
    return row.status, row.result, row.termination


async def test_a_vacation_does_not_revive_a_game_lost_on_time(client, token_user_1, token_user_2, db_session):
    game = _start(client, token_user_1, token_user_2, days=1)  # player1 is White and must move
    row = await _overdue(db_session, game["id"])
    assert client.post(f"{API}/vacation", json={"days": 1}, headers=_auth(token_user_1)).status_code == 200
    assert await _finished_on_time(db_session, row) == ("finished", "0-1", "timeout")


async def test_no_move_or_accepted_draw_after_the_deadline(client, token_user_1, token_user_2, db_session):
    game = _start(client, token_user_1, token_user_2, days=1)
    row = await _overdue(db_session, game["id"])
    late = _move(client, token_user_1, game["id"], "e2e4", 0)
    assert late.status_code == 409 and late.json()["detail"]["code"] == "game_not_in_progress"
    assert await _finished_on_time(db_session, row) == ("finished", "0-1", "timeout")

    # A draw agreed after the deadline would turn a loss on time into a draw.
    other = _start(client, token_user_1, token_user_2, days=1)
    assert client.post(f"{API}/games/{other['id']}/draw", headers=_auth(token_user_2)).status_code == 200
    late_row = await _overdue(db_session, other["id"])
    accepted = client.post(f"{API}/games/{other['id']}/draw", headers=_auth(token_user_1))
    assert accepted.json()["detail"]["code"] == "game_not_in_progress"
    assert await _finished_on_time(db_session, late_row) == ("finished", "0-1", "timeout")


async def test_no_resignation_or_declined_draw_after_the_deadline(client, token_user_1, token_user_2, db_session):
    # Black is past the deadline: a resignation after it would turn a loss on time into a loss by resignation.
    game = _start(client, token_user_1, token_user_2, days=1)
    _move(client, token_user_1, game["id"], "e2e4", 0)
    row = await _overdue(db_session, game["id"])
    late = client.post(f"{API}/games/{game['id']}/resign", headers=_auth(token_user_2))
    assert late.json()["detail"]["code"] == "game_not_in_progress"
    assert await _finished_on_time(db_session, row) == ("finished", "1-0", "timeout")

    other = _start(client, token_user_1, token_user_2, days=1)
    assert client.post(f"{API}/games/{other['id']}/draw", headers=_auth(token_user_2)).status_code == 200
    late_row = await _overdue(db_session, other["id"])
    declined = client.post(f"{API}/games/{other['id']}/draw/decline", headers=_auth(token_user_1))
    assert declined.json()["detail"]["code"] == "game_not_in_progress"
    assert await _finished_on_time(db_session, late_row) == ("finished", "0-1", "timeout")


async def test_a_vacation_also_ends_the_opponents_overdue_game(client, token_user_1, token_user_2, db_session):
    game = _start(client, token_user_1, token_user_2, days=1)
    _move(client, token_user_1, game["id"], "e2e4", 0)  # now Black (player2) must move
    row = await _overdue(db_session, game["id"])
    assert client.post(f"{API}/vacation", json={"days": 1}, headers=_auth(token_user_1)).status_code == 200
    assert await _finished_on_time(db_session, row) == ("finished", "1-0", "timeout")


def test_overdue_rule():
    now = dt.datetime(2026, 12, 3, 12, tzinfo=dt.UTC)
    assert correspondence_rules.overdue(now - dt.timedelta(seconds=1), now)
    assert not correspondence_rules.overdue(now, now) and not correspondence_rules.overdue(None, now)
    assert not correspondence_rules.overdue(now + dt.timedelta(days=1), now)


async def test_an_acceptor_whose_account_closed_starts_no_game(db_session, test_user_1, test_user_2):
    """Task 39.218: accept read only the author open - an acceptor whose closing committed while the request ran (the
    token was still valid when it arrived) got a game against their closed account. Both accounts are read open again
    under the players' row locks: no game, and the challenge waits for someone else."""
    from datetime import UTC, datetime

    from sqlalchemy import func, select

    from src.core.errors import DomainError
    from src.models.correspondence import CorrespondenceChallenge, CorrespondenceGame

    challenge = await correspondence.create_challenge(db_session, test_user_1, opponent=None, days=3, color="white")
    test_user_2.deletion_requested_at = datetime.now(UTC)
    await db_session.commit()
    with pytest.raises(DomainError) as refused:
        await correspondence.accept(db_session, test_user_2, challenge["id"])
    assert refused.value.code == "challenge_gone"
    await db_session.rollback()
    assert await db_session.scalar(select(func.count()).select_from(CorrespondenceGame)) == 0
    assert await db_session.get(CorrespondenceChallenge, challenge["id"]) is not None
