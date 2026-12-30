"""
The tournament chat (owner request of 13.12.2026), through the client's real requests: participants of an arena write and
everyone signed in reads (a custom tournament with a closed audience - only its audience, participants and
organiser), one chat across divisions; a page asks only for new lines (since); a child neither reads nor
writes; a chat-banned player, a non-participant, a player the organiser removed and an insult are refused; a block
hides the other side's lines; a hidden child's name is masked; a report on a line is checked against the chat's copy; a
write is rate-limited.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.core.config import settings
from src.core.security import create_user_token
from src.models.arena import Arena
from src.models.club import Club, ClubMember
from src.models.event import Event
from src.models.moderation import Report
from src.models.social import Block
from src.models.user import User
from src.services import arena, arena_chat, civility, moderation

API = "/api/v1/arenas"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def running(db_session) -> Arena:
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                 ends_at=now + timedelta(minutes=55))
    db_session.add(item)
    await db_session.commit()
    return item


async def test_participants_write_and_everyone_reads_only_what_is_new(client, db_session, token_user_1, token_user_2):
    item = await running(db_session)
    client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))

    first = client.post(f"{API}/{item.id}/chat", json={"text": "  good   luck all "}, headers=auth(token_user_1))
    assert first.status_code == 200, first.text
    assert (first.json()["text"], first.json()["mine"]) == ("good luck all", True)
    client.post(f"{API}/{item.id}/chat", json={"text": "second"}, headers=auth(token_user_1))

    seen = client.get(f"{API}/{item.id}/chat", headers=auth(token_user_2)).json()
    assert [(line["from"], line["text"], line["mine"]) for line in seen["lines"]] == [
        ("player1", "good luck all", False), ("player1", "second", False)]
    assert "from_id" not in seen["lines"][0]                     # the writer's id never leaves the server
    assert seen["can_write"] is False                             # player2 is not a participant
    newer = client.get(f"{API}/{item.id}/chat", params={"since": seen["lines"][0]["id"]},
                       headers=auth(token_user_2)).json()["lines"]
    assert [line["text"] for line in newer] == ["second"]
    assert client.get(f"{API}/{item.id}/chat", headers=auth(token_user_1)).json()["can_write"] is True
    assert client.get(f"{API}/{item.id}/chat").status_code == 401


async def test_one_chat_across_divisions(client, db_session, test_user_1, token_user_1, monkeypatch):
    monkeypatch.setattr(arena, "DIVISION_SIZE", 1)
    item = await running(db_session)
    filler = User(username="filler0", hashed_password="x")
    db_session.add(filler)
    await db_session.commit()
    await arena.join(db_session, item, filler)
    second = client.post(f"{API}/{item.id}/join", headers=auth(token_user_1)).json()["arena_id"]
    assert second != item.id

    sent = client.post(f"{API}/{second}/chat", json={"text": "from division two"}, headers=auth(token_user_1))
    assert sent.status_code == 200

    assert [line["text"] for line in (await arena_chat.lines(item.id))] == ["from division two"]


async def test_refusals(client, db_session, test_user_1, token_user_1, token_user_2, monkeypatch):
    item = await running(db_session)
    client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))

    def code(token: str, text: str = "hello") -> tuple[int, str]:
        answer = client.post(f"{API}/{item.id}/chat", json={"text": text}, headers=auth(token))
        return answer.status_code, answer.json()["detail"]["code"]

    assert code(token_user_2) == (403, "arena_chat_participants_only")
    assert code(token_user_1, "   ") == (422, "arena_chat_empty")
    monkeypatch.setattr(civility, "offensive", lambda text: "rude" in (text or ""))
    assert code(token_user_1, "you are rude") == (422, "arena_chat_flagged")
    test_user_1.chat_banned_until = datetime.now(UTC) + timedelta(days=1)
    await db_session.commit()
    assert code(token_user_1) == (403, "writing_banned")
    test_user_1.chat_banned_until = None
    test_user_1.kid_mode = True
    await db_session.commit()
    assert code(token_user_1) == (403, "arena_chat_kid_mode")
    assert await arena_chat.lines(item.id) == []


async def test_a_child_gets_no_chat(client, db_session, test_user_1, test_user_2, token_user_1, token_user_2):
    item = await running(db_session)
    client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))
    client.post(f"{API}/{item.id}/chat", json={"text": "hi everyone"}, headers=auth(token_user_1))
    test_user_2.kid_mode = True
    await db_session.commit()

    seen = client.get(f"{API}/{item.id}/chat", headers=auth(token_user_2)).json()

    assert seen == {"lines": [], "can_write": False, "kid_mode": True}


async def test_a_block_hides_the_other_sides_lines(client, db_session, test_user_1, test_user_2, token_user_1,
                                                   token_user_2):
    item = await running(db_session)
    for token in (token_user_1, token_user_2):
        client.post(f"{API}/{item.id}/join", headers=auth(token))
    client.post(f"{API}/{item.id}/chat", json={"text": "from one"}, headers=auth(token_user_1))
    client.post(f"{API}/{item.id}/chat", json={"text": "from two"}, headers=auth(token_user_2))
    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()

    for token, expected in ((token_user_2, ["from two"]), (token_user_1, ["from one"])):
        lines = client.get(f"{API}/{item.id}/chat", headers=auth(token)).json()["lines"]
        assert [line["text"] for line in lines] == expected              # either way: neither sees the other


async def test_a_report_on_a_line_is_checked_against_the_chat(client, db_session, token_user_1, token_user_2):
    item = await running(db_session)
    client.post(f"{API}/{item.id}/join", headers=auth(token_user_2))
    client.post(f"{API}/{item.id}/chat", json={"text": "  rude   words "}, headers=auth(token_user_2))

    said = client.post("/api/v1/moderation/reports", headers=auth(token_user_1), json={
        "target": "player2", "kind": "message", "reason": "abuse", "message_text": "rude words", "arena_id": item.id})
    assert said.status_code == 201, said.text
    report = await db_session.scalar(select(Report).where(Report.id == said.json()["id"]))
    assert (report.message_verified, report.context) == (True, f"{moderation.ARENA_CHAT_CONTEXT}{item.id}")

    report.status = "resolved"
    await db_session.commit()
    made_up = client.post("/api/v1/moderation/reports", headers=auth(token_user_1), json={
        "target": "player2", "kind": "message", "reason": "abuse", "message_text": "never said", "arena_id": item.id})
    assert made_up.status_code == 201, made_up.text
    assert (await db_session.scalar(select(Report.message_verified).where(Report.id == made_up.json()["id"]))) is False


async def test_writing_is_rate_limited(client, db_session, token_user_1, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_ARENA_CHAT", 2)
    item = await running(db_session)
    client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))
    answers = [client.post(f"{API}/{item.id}/chat", json={"text": f"line {i}"}, headers=auth(token_user_1)).status_code
               for i in range(3)]
    assert answers == [200, 200, 429]


async def test_the_chat_keeps_the_last_lines(db_session):
    for i in range(arena_chat.KEEP + 5):
        await arena_chat.post(77, 1, "player1", f"line {i}")
    kept = await arena_chat.lines(77)
    assert len(kept) == arena_chat.KEEP and (kept[0]["text"], kept[-1]["text"]) == ("line 5", f"line {arena_chat.KEEP + 4}")


async def test_a_bad_cursor_is_refused(client, db_session, token_user_1):
    item = await running(db_session)
    assert client.get(f"{API}/{item.id}/chat", params={"since": "1; DROP"}, headers=auth(token_user_1)).status_code == 422
    # The lifetime itself is checked on a real Redis (tests/integration/test_arena_chat_redis.py): the mock keeps no TTL.


async def test_a_report_from_a_division_page_is_checked_against_the_tournament_chat(client, db_session, test_user_2,
                                                                                    token_user_1, token_user_2,
                                                                                    monkeypatch):
    monkeypatch.setattr(arena, "DIVISION_SIZE", 1)
    item = await running(db_session)
    filler = User(username="filler9", hashed_password="x")
    db_session.add(filler)
    await db_session.commit()
    await arena.join(db_session, item, filler)
    second = client.post(f"{API}/{item.id}/join", headers=auth(token_user_2)).json()["arena_id"]
    client.post(f"{API}/{second}/chat", json={"text": "rude words"}, headers=auth(token_user_2))

    said = client.post("/api/v1/moderation/reports", headers=auth(token_user_1), json={
        "target": "player2", "kind": "message", "reason": "abuse", "message_text": "rude words", "arena_id": second})
    assert said.status_code == 201, said.text
    report = await db_session.scalar(select(Report).where(Report.id == said.json()["id"]))
    assert (report.message_verified, report.context) == (True, f"{moderation.ARENA_CHAT_CONTEXT}{item.id}")


async def test_a_report_on_an_arena_that_does_not_exist_is_refused(client, token_user_1, token_user_2):
    answer = client.post("/api/v1/moderation/reports", headers=auth(token_user_1), json={
        "target": "player2", "kind": "message", "reason": "abuse", "message_text": "x", "arena_id": 999999})
    assert answer.status_code >= 400 and answer.json()["detail"]["code"] == "report_invalid"


async def test_a_damaged_entry_does_not_break_the_chat(db_session):
    from src.db import redis as redis_module
    await arena_chat.post(88, 1, "player1", "before")
    await redis_module.redis_client.xadd("arena_chat:88", {"line": "not json"})
    await arena_chat.post(88, 1, "player1", "after")
    assert [line["text"] for line in await arena_chat.lines(88)] == ["before", "after"]



def _custom(client, token: str, **audience) -> int:
    """Announce a custom tournament (src/api/events.py) and return the id of the arena its chat lives on."""
    body = {"format": "swiss", "title": "Niche cup", "base_time_ms": 180_000, "increment_ms": 2_000,
            "starts_at": (datetime.now(UTC) + timedelta(hours=2)).isoformat(), "max_players": 16, "rounds": 5, **audience}
    made = client.post("/api/v1/events", json=body, headers=auth(token))
    assert made.status_code == 201, made.text
    return made.json()["arena"]["id"]


async def test_a_player_the_organiser_removed_no_longer_writes_one_who_left_still_does(client, db_session, monkeypatch,
                                                                                       token_user_1):
    """
    Task 39.169 (cold audit 24.12): a player the organiser removes after the start keeps the entry for the results, and
    the chat let them write as a participant. Now they read but do not write; a player who left by themselves still
    writes, as before.
    """
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    removed, left = User(username="removed1", hashed_password="x"), User(username="left1", hashed_password="x")
    db_session.add_all([removed, left])
    await db_session.commit()
    tokens = {user.username: create_user_token(user) for user in (removed, left)}
    arena_id = _custom(client, token_user_1)
    event_id = (await db_session.scalar(select(Event).where(Event.arena_id == arena_id))).id
    for token in tokens.values():
        assert client.post(f"/api/v1/events/{event_id}/join", headers=auth(token)).status_code == 200
    row = await db_session.get(Arena, arena_id)
    row.starts_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    await arena.advance_swiss(db_session, row)
    await db_session.commit()
    players = client.get(f"/api/v1/events/{event_id}/players", headers=auth(token_user_1)).json()["players"]
    entry = next(p["entry"] for p in players if p["username"] == "removed1")
    done = client.post(f"/api/v1/events/{event_id}/remove", json={"entry": entry, "reason": "conduct"},
                       headers=auth(token_user_1))
    assert done.status_code == 200, done.text
    assert client.post(f"/api/v1/events/{event_id}/leave", headers=auth(tokens["left1"])).status_code == 200

    view = client.get(f"{API}/{arena_id}/chat", headers=auth(tokens["removed1"]))
    assert (view.status_code, view.json()["can_write"]) == (200, False)
    refused = client.post(f"{API}/{arena_id}/chat", json={"text": "still here"}, headers=auth(tokens["removed1"]))
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "arena_chat_participants_only")
    assert client.get(f"{API}/{arena_id}/chat", headers=auth(tokens["left1"])).json()["can_write"] is True
    wrote = client.post(f"{API}/{arena_id}/chat", json={"text": "gg all"}, headers=auth(tokens["left1"]))
    assert wrote.status_code == 200, wrote.text


async def test_a_closed_custom_tournament_chat_is_read_only_by_its_audience(client, db_session, monkeypatch, test_user_2,
                                                                            token_user_1, token_user_2):
    """
    Audit 39.79 (cold audit 14.12.2026): the chat of a tournament with a closed audience was read by any signed-in
    player. Now the audience, the participants and the organiser read it; anyone else is refused, and an open custom
    tournament stays readable by all.
    """
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    outsider = User(username="player3", hashed_password="x")
    db_session.add(outsider)
    await db_session.commit()
    outsider_token = create_user_token(outsider)

    def read(arena_id: int, token: str) -> tuple[int, str | None]:
        answer = client.get(f"{API}/{arena_id}/chat", headers=auth(token))
        return answer.status_code, answer.json()["detail"]["code"] if answer.status_code != 200 else None

    invited = _custom(client, token_user_1, audience="invited", invites=["player2"])
    assert read(invited, outsider_token) == (403, "arena_chat_audience_only")
    assert read(invited, token_user_2) == (200, None)             # invited, not entered yet
    assert read(invited, token_user_1) == (200, None)             # the organiser

    by_code = _custom(client, outsider_token, audience="code")     # one tournament ahead per new organiser
    assert read(by_code, token_user_2) == (403, "arena_chat_audience_only")
    event_id = (await db_session.scalar(select(Event).where(Event.arena_id == by_code))).id
    code = (await db_session.get(Event, event_id)).entry_code
    assert client.post(f"/api/v1/events/{event_id}/join", json={"code": code}, headers=auth(token_user_2)).status_code == 200
    assert read(by_code, token_user_2) == (200, None)             # a participant now

    assert read(_custom(client, token_user_2), token_user_1) == (200, None)   # open: anyone reads


async def test_a_club_tournament_chat_is_read_by_the_club_and_its_former_participant(client, db_session, monkeypatch,
                                                                                    test_user_1, test_user_2,
                                                                                    token_user_1, token_user_2):
    """
    Audit 39.79, the review of #998: a club audience reads through the club registry (clubs.is_inside); a player who
    entered while a student keeps reading after leaving the club - their entry, not the audience, lets them in.
    """
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    club = Club(coach_id=test_user_1.id, name="Rooks", invite_code="ROOKS234")
    db_session.add(club)
    await db_session.flush()
    member = ClubMember(club_id=club.id, user_id=test_user_2.id)
    outsider = User(username="player3", hashed_password="x")
    db_session.add_all([member, outsider])
    await db_session.commit()
    arena_id = _custom(client, token_user_1, audience="club", audience_ref=club.id, max_players=64)

    def status_of(token: str) -> int:
        return client.get(f"{API}/{arena_id}/chat", headers=auth(token)).status_code

    assert (status_of(token_user_2), status_of(create_user_token(outsider))) == (200, 403)
    event_id = (await db_session.scalar(select(Event).where(Event.arena_id == arena_id))).id
    assert client.post(f"/api/v1/events/{event_id}/join", headers=auth(token_user_2)).status_code == 200
    await db_session.delete(member)
    await db_session.commit()
    assert status_of(token_user_2) == 200


async def test_the_chat_holds_no_database_transaction_across_redis(client, db_session, token_user_1, monkeypatch):
    """Task 39.236: reading and writing the chat went to Redis inside the open read transaction of the request."""
    from src.db.session import get_db
    from src.main import app
    item = await running(db_session)
    assert client.post(f"{API}/{item.id}/join", headers=auth(token_user_1)).status_code == 200
    original = app.dependency_overrides[get_db]
    opened, seen = [], []

    async def tracked():
        async for session in original():
            opened.append(session)
            yield session

    real_lines, real_post = arena_chat.lines, arena_chat.post

    async def lines(*args, **kwargs):
        seen.append(("lines", opened[-1].in_transaction()))
        return await real_lines(*args, **kwargs)

    async def post(*args, **kwargs):
        seen.append(("post", opened[-1].in_transaction()))
        return await real_post(*args, **kwargs)

    monkeypatch.setitem(app.dependency_overrides, get_db, tracked)
    monkeypatch.setattr(arena_chat, "lines", lines)
    monkeypatch.setattr(arena_chat, "post", post)
    assert client.post(f"{API}/{item.id}/chat", json={"text": "hello"}, headers=auth(token_user_1)).status_code == 200
    assert client.get(f"{API}/{item.id}/chat", headers=auth(token_user_1)).status_code == 200
    assert seen == [("post", False), ("lines", False)]
