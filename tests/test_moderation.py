# --- FILE: tests/test_moderation.py ---
"""Moderation (task 17.4): complaints, the moderator queue, decisions, disabled chat, flag review and appeal."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.models.moderation import ModerationLogEntry, Report
from src.models.social import Notification
from src.models.user import User
from src.services import moderation
from tests.moderators import ACTING_MODERATOR
from tests.state_setup import add_move_row

API = "/api/v1/moderation"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def moderator(db_session):
    from src.core.security import create_user_token

    user = User(username="mod", hashed_password="x", **ACTING_MODERATOR)
    db_session.add(user)
    await db_session.commit()
    return user, create_user_token(user)


async def test_report_queue_and_chat_ban(client, db_session, token_user_1, token_user_2, test_user_1, test_user_2, moderator):
    mod, mod_token = moderator
    body = {"target": "PLAYER2", "kind": "message", "reason": "abuse", "comment": "rude", "message_text": "you are weak"}
    assert client.post(f"{API}/reports", json=body, headers=auth(token_user_1)).status_code == 201
    again = client.post(f"{API}/reports", json=body, headers=auth(token_user_1))
    assert again.status_code == 409 and again.json()["detail"]["code"] == "report_duplicate"
    self_report = client.post(f"{API}/reports", json={**body, "target": "player1"}, headers=auth(token_user_1))
    assert self_report.json()["detail"]["code"] == "report_self"

    assert client.get(f"{API}/queue", headers=auth(token_user_1)).status_code == 403
    queue = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"]
    assert [(r["reporter"], r["target"], r["message_text"], r["reports_on_target"]) for r in queue] == [
        ("player1", "player2", "you are weak", 1)]

    resolved = client.post(f"{API}/reports/{queue[0]['id']}/resolve", json={"action": "chat_ban"}, headers=auth(mod_token))
    assert resolved.json() == {"id": queue[0]["id"], "action": "chat_ban"}
    await db_session.refresh(test_user_2)
    assert moderation.chat_banned(test_user_2)
    status = client.get(f"{API}/me", headers=auth(token_user_2)).json()
    assert status["chat_banned_until"] is not None and status["is_moderator"] is False
    # The complaint's author received a "reply to the complaint".
    notes = (await db_session.execute(select(Notification).where(Notification.user_id == test_user_1.id))).scalars().all()
    assert [(n.kind, n.payload["action"]) for n in notes] == [("report_answer", "chat_ban")]
    assert client.post(f"{API}/reports/{queue[0]['id']}/resolve", json={"action": "dismiss"},
                       headers=auth(mod_token)).status_code == 404


async def test_a_chat_report_is_checked_against_the_servers_copy(client, db_session, token_user_1, test_user_1,
                                                                 test_user_2, moderator):
    """
    Task 39.14: the game chat is not stored, so a report quoted only the reporter's words. Now the quote is matched with
    the server's copy of the game chat; an invented text is kept but marked unverified for the moderator.
    """
    from src.models.game import Game, GameStatus
    from src.services import game_chat_log

    _, mod_token = moderator
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED, result="1-0")
    db_session.add(game)
    await db_session.commit()
    await game_chat_log.remember(game.id, test_user_2.id, "you play like a bot")
    body = {"target": "player2", "kind": "message", "reason": "abuse", "game_id": game.id}
    assert client.post(f"{API}/reports", json={**body, "message_text": "you play like a bot"},
                       headers=auth(token_user_1)).status_code == 201
    queue = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"]
    assert [r["message_verified"] for r in queue] == [True]
    await db_session.execute(Report.__table__.delete())
    await db_session.commit()

    invented = client.post(f"{API}/reports", json={**body, "message_text": "an insult never written"},
                           headers=auth(token_user_1))
    assert invented.status_code == 201
    queue = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"]
    assert [(r["message_text"], r["message_verified"]) for r in queue] == [("an insult never written", False)]


async def test_a_report_without_the_game_or_on_a_player_is_not_marked_verified(client, db_session, token_user_1,
                                                                              test_user_2, moderator):
    """Independent review of #512: no game - unverified; a player report keeps null; a long text matches its 140 cut."""
    from src.services import game_chat_log

    _, mod_token = moderator
    await game_chat_log.remember(5, test_user_2.id, "x" * 140)
    assert await game_chat_log.said(5, test_user_2.id, "x" * 140)
    body = {"target": "player2", "reason": "abuse", "message_text": "x" * 140}
    assert client.post(f"{API}/reports", json={**body, "kind": "message"}, headers=auth(token_user_1)).status_code == 201
    queue = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"]
    assert [r["message_verified"] for r in queue] == [False]  # no game_id: the server cannot have relayed it
    await db_session.execute(Report.__table__.delete())
    await db_session.commit()
    assert client.post(f"{API}/reports", json={**body, "kind": "player"}, headers=auth(token_user_1)).status_code == 201
    queue = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"]
    assert [r["message_verified"] for r in queue] == [None]


async def test_a_redis_failure_does_not_stop_the_chat_copy_caller(monkeypatch):
    """The copy is best effort: a Redis error is logged, never raised into the chat action."""
    from src.db import redis as redis_module
    from src.services import game_chat_log

    class Broken:
        def pipeline(self, transaction=True):
            raise ConnectionError("redis down")

    monkeypatch.setattr(redis_module, "redis_client", Broken())
    await game_chat_log.remember(1, 2, "hello")  # no exception


async def test_the_chat_copy_keeps_only_the_latest_messages_of_their_author():
    from src.services import game_chat_log

    for i in range(game_chat_log.KEEP + 5):
        await game_chat_log.remember(9, 1, f"line {i}")
    assert await game_chat_log.said(9, 1, f"line {game_chat_log.KEEP + 4}")
    assert not await game_chat_log.said(9, 1, "line 0")  # dropped beyond KEEP
    assert not await game_chat_log.said(9, 2, f"line {game_chat_log.KEEP + 4}")  # another author


def test_chat_ban_expires():
    user = User(username="x", hashed_password="x", chat_banned_until=datetime.now(UTC) - timedelta(minutes=1))
    assert moderation.chat_banned(user) is False
    user.chat_banned_until = datetime.now(UTC) + timedelta(hours=1)
    assert moderation.chat_banned(user) is True


async def test_auto_flag_review_and_appeal(client, db_session, test_user_1, token_user_1, moderator):
    mod, mod_token = moderator
    await moderation.flag_for_review(db_session, test_user_1, None)
    await moderation.flag_for_review(db_session, test_user_1, None)    # a second request is not duplicated
    test_user_1.is_cheater = True
    test_user_1.trust_factor = 20
    await db_session.commit()
    reviews = (await db_session.execute(select(Report).where(Report.kind == "cheat_review"))).scalars().all()
    assert len(reviews) == 1 and reviews[0].reporter_id is None

    assert client.post(f"{API}/appeal", json={"comment": "played myself"}, headers=auth(token_user_1)).status_code == 201
    assert client.get(f"{API}/me", headers=auth(token_user_1)).json()["open_appeal"] is True
    queue = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"]
    assert {r["kind"] for r in queue} == {"cheat_review", "appeal"}
    appeal_id = next(r["id"] for r in queue if r["kind"] == "appeal")
    client.post(f"{API}/reports/{appeal_id}/resolve", json={"action": "clear_cheater"}, headers=auth(mod_token))
    await db_session.refresh(test_user_1)
    assert test_user_1.is_cheater is False and test_user_1.trust_factor == 100
    # The automation request for the same flag is closed by the same decision.
    assert client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"] == []
    again = client.post(f"{API}/appeal", json={}, headers=auth(token_user_1))
    assert again.json()["detail"]["code"] == "appeal_not_flagged"


async def test_anticheat_files_review_but_never_flags(db_session):
    """The real path: game telemetry -> low trust -> a request in the moderator queue, no flag (task 35.5)."""
    from src.models.game import Game, GameStatus
    from src.services.game_state import state_manager

    cheater = User(username="ac_cheater", hashed_password="pw", trust_factor=100, is_cheater=False)
    other = User(username="ac_other", hashed_password="pw", trust_factor=100, is_cheater=False)
    db_session.add_all([cheater, other])
    await db_session.commit()
    game = Game(white_player_id=cheater.id, black_player_id=other.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=True)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(game.id, cheater.id, other.id, 180000, 0)
    for idx, uci in enumerate(["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "d2d3", "g8f6", "b1c3", "d7d6"], start=1):
        await add_move_row(game.id, {
            "player_id": cheater.id if idx % 2 == 1 else other.id, "move_number": idx, "notation": uci,
            "san": uci[:2] + "-" + uci[2:], "fen_after": "", "time_taken_ms": 4500,
            "window_blurred_before_move": True, "is_premove": False, "network_lag_ms": 5,
        })
    await state_manager.finish_game(db_session, game.id, "1-0", termination="checkmate")
    await db_session.refresh(cheater)
    await db_session.refresh(other)
    # Task 35.5: the automation never marks anyone; it files one review request per player whose trust fell below
    # the threshold, with the game it was seen in.
    assert cheater.is_cheater is False and other.is_cheater is False
    suspected = {u.id for u in (cheater, other) if u.trust_factor < settings.AC_THRESHOLDS.review_trust_below}
    assert cheater.id in suspected
    reviews = (await db_session.execute(select(Report).where(Report.kind == "cheat_review"))).scalars().all()
    assert {r.target_id for r in reviews} == suspected and len(reviews) == len(suspected)
    assert {r.game_id for r in reviews} == {game.id}


async def test_language_settings_and_translation_suggestion(client, db_session, token_user_1, test_user_1, moderator):
    """Task 17.7: profile language, the "translation helper" mode, a correction suggestion goes to the moderation queue."""
    _, mod_token = moderator
    me = client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()
    assert me["language"] is None and me["translation_helper"] is False

    body = {"language": "uk", "key": "chat.title", "current": "Чат", "suggestion": "Розмова", "context": "/play"}
    off = client.post(f"{API}/translations", json=body, headers=auth(token_user_1))
    assert off.status_code == 403 and off.json()["detail"]["code"] == "translation_helper_off"

    saved = client.patch("/api/v1/profile/me/settings", json={"language": "uk", "translation_helper": True},
                         headers=auth(token_user_1))
    assert saved.json() == {"language": "uk", "translation_helper": True, "theme_preset": None, "avatar": None,
                            "show_presence": True}
    assert client.patch("/api/v1/profile/me/settings", json={"language": "de"}, headers=auth(token_user_1)).status_code == 422
    me = client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()
    assert (me["language"], me["translation_helper"]) == ("uk", True)

    assert client.post(f"{API}/translations", json=body, headers=auth(token_user_1)).status_code == 201
    assert client.post(f"{API}/translations", json=body, headers=auth(token_user_1)).status_code == 409
    queue = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"]
    assert [(r["kind"], r["subject"], r["context"], r["message_text"], r["comment"]) for r in queue] == [
        ("translation", "uk:chat.title", "/play", "Чат", "Розмова")]
    done = client.post(f"{API}/reports/{queue[0]['id']}/resolve", json={"action": "accept"}, headers=auth(mod_token))
    assert done.json()["action"] == "accept"


def test_theme_preset_in_profile(client, token_user_1):
    """Task 18.3: the theme set is stored in the profile."""
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()["theme_preset"] is None
    saved = client.patch("/api/v1/profile/me/settings", json={"theme_preset": "marble_hall"}, headers=auth(token_user_1))
    assert saved.json()["theme_preset"] == "marble_hall"
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()["theme_preset"] == "marble_hall"
    bad = client.patch("/api/v1/profile/me/settings", json={"theme_preset": "<script>"}, headers=auth(token_user_1))
    assert bad.status_code == 422


def test_avatar_in_profile_and_leaderboard(client, token_user_1):
    """Task 18.4: an avatar from the built-in set is stored in the profile and visible to others."""
    saved = client.patch("/api/v1/profile/me/settings", json={"avatar": "bN-3"}, headers=auth(token_user_1))
    assert saved.json()["avatar"] == "bN-3"
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()["avatar"] == "bN-3"
    assert client.get("/api/v1/profile/player1").json()["avatar"] == "bN-3"
    board = client.get("/api/v1/profile/leaderboard").json()
    assert next(row for row in board if row["username"] == "player1")["avatar"] == "bN-3"
    for bad in ("xN-3", "bZ-1", "bN-9", "https://evil"):
        assert client.patch("/api/v1/profile/me/settings", json={"avatar": bad}, headers=auth(token_user_1)).status_code == 422


async def test_periodic_review_queues_old_flags_once(db_session, test_user_1, test_user_2):
    """Task 26.4: a flag undecided for over FLAG_REVIEW_AFTER_DAYS is requeued; a fresh or already open one is not."""
    now = datetime(2026, 11, 22, tzinfo=UTC)
    old, fresh = test_user_1, test_user_2
    clean = User(username="clean", hashed_password="x")
    db_session.add(clean)
    old.is_cheater = fresh.is_cheater = True
    db_session.add(Report(kind="cheat_review", target_id=old.id, reason="auto", status="resolved", action="dismiss",
                          resolved_at=now - timedelta(days=moderation.FLAG_REVIEW_AFTER_DAYS + 5)))
    db_session.add(Report(kind="cheat_review", target_id=fresh.id, reason="auto", status="resolved", action="dismiss",
                          resolved_at=now - timedelta(days=3)))
    await db_session.commit()

    assert await moderation.periodic_flag_review(db_session, now) == 1
    queued = (await db_session.execute(select(Report).where(Report.status == "open"))).scalars().all()
    assert [(r.target_id, r.kind, r.context) for r in queued] == [(old.id, "cheat_review", moderation.PERIODIC_CONTEXT)]
    assert clean.is_cheater is False and old.is_cheater is True      # the flag itself does not change; a human decides
    assert await moderation.periodic_flag_review(db_session, now) == 0  # an open review already exists


async def test_violations_summary_counts_and_is_moderator_only(
        client, db_session, token_user_1, test_user_1, test_user_2, moderator):
    _, mod_token = moderator
    now = datetime.now(UTC)

    def add(kind, target, status="open", action=None, days_ago=1):
        db_session.add(Report(kind=kind, reporter_id=test_user_1.id, target_id=target.id, reason="abuse", status=status,
                              action=action, created_at=now - timedelta(days=days_ago)))

    add("player", test_user_2)
    add("player", test_user_2, status="resolved", action="warn")
    add("cheat_review", test_user_2, status="resolved", action="dismiss")   # automation, not a complaint from people
    add("player", test_user_2, days_ago=40)                                 # outside the 30-day window but still open
    test_user_2.is_cheater = True
    await db_session.commit()

    assert client.get(f"{API}/summary", headers=auth(token_user_1)).status_code == 403
    body = client.get(f"{API}/summary", headers=auth(mod_token)).json()
    assert (body["opened"], body["resolved"], body["open_now"]) == (3, 2, 2)
    assert body["by_kind"] == {"player": 2, "cheat_review": 1}
    assert body["by_action"] == {"warn": 1, "dismiss": 1}
    assert body["cheaters"] == 1 and body["oldest_open_hours"] >= 39 * 24
    assert body["top_targets"] == [{"username": test_user_2.username, "reports": 2}]


async def test_mark_cheater_needs_a_reason_and_every_decision_is_logged(
        client, db_session, test_user_1, test_user_2, token_user_1, moderator):
    """
    Task 35.5, the client's path: the flag is set only by a moderator's decision with a written reason; the decision
    lands in the audit log (who, what, about whom, when, why) that only moderators read.
    """
    mod, mod_token = moderator
    await moderation.flag_for_review(db_session, test_user_2, None)
    await db_session.commit()
    review_id = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"][0]["id"]

    for note in (None, "   "):
        refused = client.post(f"{API}/reports/{review_id}/resolve", json={"action": "mark_cheater", "note": note},
                              headers=auth(mod_token))
        assert refused.status_code == 400 and refused.json()["detail"]["code"] == "moderation_note_required"
    await db_session.refresh(test_user_2)
    assert test_user_2.is_cheater is False

    done = client.post(f"{API}/reports/{review_id}/resolve",
                       json={"action": "mark_cheater", "note": "  engine   rhythm in 5 games "}, headers=auth(mod_token))
    assert done.status_code == 200
    await db_session.refresh(test_user_2)
    assert test_user_2.is_cheater is True

    assert client.get(f"{API}/log", headers=auth(token_user_1)).status_code == 403
    entries = client.get(f"{API}/log", headers=auth(mod_token)).json()["entries"]
    assert [(e["moderator"], e["action"], e["target"], e["report_id"], e["note"]) for e in entries] == [
        ("mod", "mark_cheater", "player2", review_id, "engine rhythm in 5 games")]
    assert entries[0]["created_at"]

    # A decision without a required reason is logged too, with an empty note; newest first.
    client.post(f"{API}/reports", json={"target": "player2", "kind": "player", "reason": "spam"}, headers=auth(token_user_1))
    report_id = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"][0]["id"]
    client.post(f"{API}/reports/{report_id}/resolve", json={"action": "dismiss"}, headers=auth(mod_token))
    entries = client.get(f"{API}/log", headers=auth(mod_token)).json()["entries"]
    assert [(e["action"], e["note"]) for e in entries] == [("dismiss", None), ("mark_cheater", "engine rhythm in 5 games")]
    rows = (await db_session.execute(select(ModerationLogEntry))).scalars().all()
    assert {r.moderator_id for r in rows} == {mod.id}


async def test_the_owners_script_actions_are_in_the_audit_log(client, db_session, test_user_1, moderator):
    """Gate G-9: the owner's actions through server scripts leave an audit row, shown as the owner's, not a moderator's."""
    _mod, mod_token = moderator
    moderation.log_owner_action(db_session, "reset_2fa", test_user_1, "reset_two_factor.py")
    await db_session.commit()
    entry = client.get(f"{API}/log", headers=auth(mod_token)).json()["entries"][0]
    assert (entry["action"], entry["target"], entry["by_owner"], entry["moderator"]) == ("reset_2fa", "player1", True,
                                                                                         None)
    assert entry["note"] == "owner: reset_two_factor.py"
    with pytest.raises(ValueError):
        moderation.log_owner_action(db_session, "chat_ban", test_user_1, "x")  # a moderator's decision is not the owner's


async def test_game_chat_copy_unavailable_is_best_effort(monkeypatch):
    """Task 39.58 (cold audit 09.12): with Redis down the history used to raise (internal_error) - now it is empty."""
    from src.db import redis as redis_module
    from src.services import game_chat_log

    async def down(*args, **kwargs):
        raise ConnectionError("redis down")

    monkeypatch.setattr(redis_module.redis_client, "lrange", down)
    assert await game_chat_log.history(5) == []
    assert await game_chat_log.said(5, 1, "hello") is False


def test_account_grace_outlives_the_game_chat_copy():
    """The anonymisation does not erase the game chat copy: it must have expired by then (task 39.58)."""
    from src.core.config import ACCOUNT_DELETION_MIN_GRACE_DAYS, Settings
    from src.services import game_chat_log

    assert ACCOUNT_DELETION_MIN_GRACE_DAYS * 24 * 60 * 60 > game_chat_log.TTL_S
    assert Settings.model_fields["ACCOUNT_DELETION_GRACE_DAYS"].metadata[0].ge == ACCOUNT_DELETION_MIN_GRACE_DAYS


async def test_the_queue_lists_a_page_of_the_oldest_and_counts_all(client, db_session, monkeypatch, test_user_1, test_user_2,
                                                                    moderator):
    """Task 39.93: every held text adds a request, so the queue answers QUEUE_PAGE of the oldest and the total of all open."""
    _mod, mod_token = moderator
    monkeypatch.setattr(moderation, "QUEUE_PAGE", 2)
    db_session.add_all([Report(kind="held", reporter_id=None, target_id=test_user_2.id, reason="auto", subject=f"dm:{i}")
                        for i in range(1, 4)])
    db_session.add(Report(kind="player", reporter_id=test_user_2.id, target_id=test_user_1.id, reason="spam",
                          status="resolved"))
    await db_session.commit()
    answer = client.get(f"{API}/queue", headers=auth(mod_token)).json()
    assert answer["total"] == 3 and [r["subject"] for r in answer["reports"]] == ["dm:1", "dm:2"]
    assert {r["reports_on_target"] for r in answer["reports"]} == {3}


async def _flag_through_the_queue(client, db_session, player: User, mod_token: str) -> None:
    """A moderator marks the player through the review queue - the client's path of the decision."""
    await moderation.flag_for_review(db_session, player, None)
    await db_session.commit()
    review_id = client.get(f"{API}/queue", headers=auth(mod_token)).json()["reports"][0]["id"]
    done = client.post(f"{API}/reports/{review_id}/resolve", json={"action": "mark_cheater", "note": "engine rhythm"},
                       headers=auth(mod_token))
    assert done.status_code == 200, done.text


@pytest.mark.parametrize(("rated", "stays"), [(True, False), (False, True)])
async def test_the_flag_takes_a_rated_lobby_challenge_out_and_leaves_a_casual_one(
        client, db_session, test_user_2, token_user_2, moderator, rated, stays):
    """
    The independent review of task 53.13: a rated challenge published before the flag would still show "rated" (and
    the stakes) while its game would start casual (rating.rated_game at the start), so setting the flag withdraws it.
    A casual challenge is unaffected by the flag and stays (forbid as little as possible).
    """
    _mod, mod_token = moderator
    joined = client.post("/api/v1/profile/matchmaking/join",
                         json={"base_time_ms": 180_000, "increment_ms": 0, "rated": rated}, headers=auth(token_user_2))
    assert joined.json() == {"active": False, "queued": True}

    await _flag_through_the_queue(client, db_session, test_user_2, mod_token)

    rows = client.get("/api/v1/profile/matchmaking/queue").json()
    assert [row["user_id"] for row in rows] == ([test_user_2.id] if stays else [])


@pytest.mark.parametrize(("rated", "told"), [(True, True), (False, False)])
async def test_the_flag_tells_the_players_tabs_their_rated_challenge_was_withdrawn(
        client, db_session, test_user_2, token_user_2, moderator, monkeypatch, rated, told):
    """
    Task 39.189: the withdrawal took the challenge out of the lobby and told no one, so the player's page went on
    showing "Your challenge" and waiting for an opponent who would never come. Their tabs now get the withdrawal with
    the challenge's terms; a casual challenge stays, and nothing is said about it.
    """
    from src.services.connection_manager import manager

    sent: list[tuple[int, dict]] = []

    async def record(message: dict, user_id: int) -> None:
        sent.append((int(user_id), message))

    monkeypatch.setattr(manager, "send_personal_message", record)
    _mod, mod_token = moderator
    joined = client.post("/api/v1/profile/matchmaking/join",
                         json={"base_time_ms": 180_000, "increment_ms": 2_000, "rated": rated},
                         headers=auth(token_user_2))
    assert joined.json() == {"active": False, "queued": True}

    await _flag_through_the_queue(client, db_session, test_user_2, mod_token)

    withdrawn = [(uid, m) for uid, m in sent if m.get("event") == "challenge_withdrawn"]
    expected = {"event": "challenge_withdrawn", "rated": True, "base_time_ms": 180_000, "increment_ms": 2_000}
    assert withdrawn == ([(test_user_2.id, expected)] if told else [])


async def test_a_casual_challenge_published_while_the_flag_withdraws_the_rated_one_stays(
        client, test_user_2, token_user_2, monkeypatch):
    """
    Task 39.189: the withdrawal read the challenge, then took down whatever leave_queue found there, so a casual
    challenge the player published in between went too. The replacement is forced between the read and the removal,
    and the double fails the watched transaction as a real Redis would; the real conflict is proved in
    tests/integration/test_flag_withdraw_races.py.
    """
    from src.services import matchmaker as matchmaker_module
    from src.services.matchmaker import matchmaker

    joined = client.post("/api/v1/profile/matchmaking/join",
                         json={"base_time_ms": 180_000, "increment_ms": 0, "rated": True}, headers=auth(token_user_2))
    assert joined.json() == {"active": False, "queued": True}
    uid = test_user_2.id
    key = f"queue:prefs:{uid}"
    mock = matchmaker.redis
    real_hgetall = mock.hgetall
    replaced = False

    async def read_then_replace(name):
        nonlocal replaced
        prefs = dict(await real_hgetall(name))  # a copy, as a real Redis answers: the double hands out its own dict
        if name == key and prefs and not replaced:
            replaced = True
            # The player cancels and publishes a casual challenge right after the withdrawal read the rated one.
            casual = matchmaker_module._queue_name(180_000, 0, False)
            await mock.zrem(matchmaker_module._queue_name(180_000, 0, True), str(uid))
            await mock.zadd(casual, {str(uid): 1500})
            await mock.sadd("active_queues", casual)
            await mock.hset(key, mapping={**prefs, "rated": "0"})
            mock.conflict_next_watched()
        return prefs

    monkeypatch.setattr(mock, "hgetall", read_then_replace)

    assert await matchmaker.withdraw_rated_challenge(uid) is False
    monkeypatch.setattr(mock, "hgetall", real_hgetall)
    listed = [p for p in await matchmaker.get_queue_players() if int(p["user_id"]) == uid]
    assert [p.get("rated") for p in listed] == [False]   # the casual challenge is still listed


@pytest.mark.parametrize(("offset", "withdrawn"), [(-1, True), (0, False)])
async def test_a_rated_challenge_changing_under_every_attempt_is_left_as_it_is(
        client, test_user_2, token_user_2, offset, withdrawn):
    """
    Task 39.189: a conflict makes the withdrawal read the challenge again, up to WITHDRAW_ATTEMPTS times. One attempt
    short of that still withdraws it; a challenge that changed under every attempt is being replaced by the player
    (a new one is casual) and is left as it is.
    """
    from src.services.matchmaker import WITHDRAW_ATTEMPTS, matchmaker

    joined = client.post("/api/v1/profile/matchmaking/join",
                         json={"base_time_ms": 180_000, "increment_ms": 0, "rated": True}, headers=auth(token_user_2))
    assert joined.json() == {"active": False, "queued": True}
    matchmaker.redis.conflict_next_watched(WITHDRAW_ATTEMPTS + offset)

    assert await matchmaker.withdraw_rated_challenge(test_user_2.id) is withdrawn
    listed = [int(p["user_id"]) for p in await matchmaker.get_queue_players()]
    assert listed == ([] if withdrawn else [test_user_2.id])


async def test_a_redis_failure_while_withdrawing_the_challenge_does_not_undo_the_decision(
        client, db_session, test_user_2, token_user_2, moderator, monkeypatch):
    # The decision is committed first; a failed withdrawal is logged and the game would start casual anyway.
    from redis.exceptions import ConnectionError as RedisConnectionError

    from src.services.matchmaker import matchmaker

    async def broken(_user_id: int) -> bool:
        raise RedisConnectionError("redis is down")

    monkeypatch.setattr(matchmaker, "withdraw_rated_challenge", broken)
    _mod, mod_token = moderator
    await _flag_through_the_queue(client, db_session, test_user_2, mod_token)
    await db_session.refresh(test_user_2)
    assert test_user_2.is_cheater is True
