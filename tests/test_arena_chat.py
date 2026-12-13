"""
The tournament chat (owner request of 13.12.2026), through the client's real requests: participants of an arena write and
everyone signed in reads, one chat across divisions; a page asks only for new lines (since); a child neither reads nor
writes; a chat-banned player, a non-participant and an insult are refused; a block hides the other side's lines; a hidden
child's name is masked; a report on a line is checked against the chat's copy; a write is rate-limited.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.core.config import settings
from src.models.arena import Arena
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
    assert code(token_user_1) == (403, "chat_banned")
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

