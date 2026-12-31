# --- FILE: tests/test_direct_messages.py ---
"""Direct messages (task 30.1): conversation, attachment cards, who may write, blocklist, delivery."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from src.models.game import Game, GameStatus
from src.models.puzzle import Puzzle
from src.models.social import DirectMessage, HiddenConversation
from src.models.user import User
from src.services import direct_messages as dm

API = "/api/v1/messages"
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_skipped_conversations_take_no_places_in_the_list(client, db_session, monkeypatch, test_user_1,
                                                                token_user_1):
    """
    Task 39.172 (independent review of 39.163): the list took the CONVERSATIONS freshest conversations and only then
    skipped a hidden one, a closed account and a child the viewer may not see, so older visible conversations fell out
    of it. The filters now apply before the limit.
    """
    monkeypatch.setattr(dm, "CONVERSATIONS", 2)
    names = ["older", "newer", "closed", "kid", "hidden"]
    people = {name: User(username=f"dm_{name}", hashed_password="x") for name in names}
    db_session.add_all(people.values())
    await db_session.flush()

    async def writes(name: str) -> None:
        db_session.add(DirectMessage(pair_key=dm.pair_key(test_user_1.id, people[name].id), sender_id=people[name].id,
                                     recipient_id=test_user_1.id, body=name))
        await db_session.flush()

    for name in names:  # oldest first: each conversation's message gets a larger id
        await writes(name)
    people["closed"].deletion_requested_at = datetime.now(UTC)
    people["kid"].kid_mode = True
    db_session.add(HiddenConversation(user_id=test_user_1.id, other_id=people["hidden"].id,
                                      up_to_id=await db_session.scalar(select(func.max(DirectMessage.id)))))
    await db_session.commit()

    listed = client.get(API, headers=auth(token_user_1)).json()["conversations"]
    assert [c["username"] for c in listed] == ["dm_newer", "dm_older"]
    # Task 39.243: the badge counts what the list can open - not the closed account, the child or the hidden one.
    assert client.get(f"{API}/unread", headers=auth(token_user_1)).json() == {"unread": 2}
    # The hidden correspondent writes again: their conversation comes back first and the oldest leaves the two.
    await writes("hidden")
    await db_session.commit()
    listed = client.get(API, headers=auth(token_user_1)).json()["conversations"]
    assert [c["username"] for c in listed] == ["dm_hidden", "dm_newer"]
    assert client.get(f"{API}/unread", headers=auth(token_user_1)).json() == {"unread": 3}


async def test_conversation_unread_and_read(client, token_user_1, token_user_2, monkeypatch):
    delivered = []

    async def fake_deliver(message, sender_name):
        delivered.append((message.recipient_id, sender_name, message.body))

    monkeypatch.setattr(dm, "deliver", fake_deliver)
    first = client.post(f"{API}/with/PLAYER2", json={"body": "  Hello!\n\n\n\nShall we play?  "}, headers=auth(token_user_1))
    assert first.status_code == 200
    assert first.json()["mine"] is True and first.json()["body"] == "Hello!\n\nShall we play?"
    client.post(f"{API}/with/player1", json={"body": "Sure"}, headers=auth(token_user_2))
    client.post(f"{API}/with/player1", json={"body": "5+3?"}, headers=auth(token_user_2))
    assert [d[1] for d in delivered] == ["player1", "player2", "player2"]

    inbox = client.get(API, headers=auth(token_user_1)).json()
    assert inbox["unread"] == 2
    [talk] = inbox["conversations"]
    assert (talk["username"], talk["unread"], talk["last"]["body"], talk["last"]["mine"]) == ("player2", 2, "5+3?", False)

    thread = client.get(f"{API}/with/player2", headers=auth(token_user_1)).json()
    assert [(m["body"], m["mine"]) for m in thread["messages"]] == [
        ("Hello!\n\nShall we play?", True), ("Sure", False), ("5+3?", False)]
    assert thread["can_write"] is True and thread["reason"] is None
    assert client.post(f"{API}/with/player2/read", headers=auth(token_user_1)).json() == {"unread": 0}
    # What I have read does not mark my message as read for the other party.
    assert client.get(f"{API}/unread", headers=auth(token_user_2)).json() == {"unread": 1}


async def test_empty_self_and_paging(client, token_user_1, token_user_2, monkeypatch):
    monkeypatch.setattr(dm, "PAGE", 2)
    empty = client.post(f"{API}/with/player2", json={"body": "   \n "}, headers=auth(token_user_1))
    assert empty.status_code == 400 and empty.json()["detail"]["code"] == "dm_empty"
    me = client.post(f"{API}/with/player1", json={"body": "hi"}, headers=auth(token_user_1))
    assert me.json()["detail"]["code"] == "cannot_message_self"
    assert client.post(f"{API}/with/nobody", json={"body": "hi"}, headers=auth(token_user_1)).status_code == 404
    for text in ("1", "2", "3"):
        client.post(f"{API}/with/player2", json={"body": text}, headers=auth(token_user_1))
    page = client.get(f"{API}/with/player2", headers=auth(token_user_1)).json()["messages"]
    assert [m["body"] for m in page] == ["2", "3"]
    earlier = client.get(f"{API}/with/player2", params={"before_id": page[0]["id"]}, headers=auth(token_user_1)).json()
    assert [m["body"] for m in earlier["messages"]] == ["1"]


async def test_attachments_are_cards(client, token_user_1, test_user_1, test_user_2, db_session):
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                result="1-0")
    puzzle = Puzzle(source="test", source_id="t1", fen=START, moves="e2e4", rating=1450)
    db_session.add_all([game, puzzle])
    await db_session.commit()

    def send(kind: str, ref: str, body: str = ""):
        return client.post(f"{API}/with/player2", json={"body": body, "attachment": {"kind": kind, "ref": ref}},
                           headers=auth(token_user_1))

    card = send("game", str(game.id), "Look").json()["attachment"]
    assert card == {"kind": "game", "ref": str(game.id), "public_id": game.public_id, "white": "player1",
                    "black": "player2", "white_hidden": False, "black_hidden": False, "result": "1-0",
                    "status": "COMPLETED"}
    assert send("puzzle", str(puzzle.id)).json()["attachment"] == {"kind": "puzzle", "ref": str(puzzle.id),
                                                                   "fen": START, "rating": 1450}
    assert send("position", START).json()["attachment"] == {"kind": "position", "ref": START}
    assert send("lesson", "fork-basics").json()["attachment"] == {"kind": "lesson", "ref": "fork-basics"}
    for kind, ref in (("game", "999999"), ("game", "abc"), ("position", "not a fen"),
                      ("position", "8/8/8/8/8/8/8/8 w - - 0 1"), ("lesson", "../etc"), ("tournament", "424242")):
        bad = send(kind, ref)
        assert bad.status_code == 400 and bad.json()["detail"]["code"] == "attachment_invalid", (kind, ref)
    assert send("video", "1").status_code == 422


async def test_policy_following_and_nobody(client, token_user_1, token_user_2):
    put = client.put(f"{API}/settings", json={"dm_policy": "following"}, headers=auth(token_user_2))
    assert put.json() == {"dm_policy": "following", "blocked": []}
    closed = client.post(f"{API}/with/player2", json={"body": "hi"}, headers=auth(token_user_1))
    assert closed.status_code == 403 and closed.json()["detail"]["code"] == "dm_closed"
    view = client.get(f"{API}/with/player2", headers=auth(token_user_1)).json()
    assert (view["can_write"], view["reason"]) == (False, "dm_closed")
    client.post("/api/v1/social/follow/player1", headers=auth(token_user_2))     # player2 follows player1
    assert client.post(f"{API}/with/player2", json={"body": "hi"}, headers=auth(token_user_1)).status_code == 200
    client.put(f"{API}/settings", json={"dm_policy": "nobody"}, headers=auth(token_user_2))
    assert client.post(f"{API}/with/player2", json={"body": "hi"}, headers=auth(token_user_1)).status_code == 403
    assert client.put(f"{API}/settings", json={"dm_policy": "friends"}, headers=auth(token_user_2)).status_code == 422


async def test_block_both_ways(client, token_user_1, token_user_2):
    client.post(f"{API}/with/player1", json={"body": "spam"}, headers=auth(token_user_2))
    blocked = client.post(f"{API}/block/player2", headers=auth(token_user_1)).json()
    assert blocked["blocked"] == ["player2"]
    assert client.post(f"{API}/block/player1", headers=auth(token_user_1)).json()["detail"]["code"] == "cannot_block_self"
    them = client.post(f"{API}/with/player1", json={"body": "spam"}, headers=auth(token_user_2))
    assert them.status_code == 403 and them.json()["detail"]["code"] == "dm_closed"   # do not reveal the user is blocked
    me = client.post(f"{API}/with/player2", json={"body": "hi"}, headers=auth(token_user_1))
    assert me.json()["detail"]["code"] == "dm_you_blocked"
    [talk] = client.get(API, headers=auth(token_user_1)).json()["conversations"]
    assert talk["blocked"] is True
    assert client.delete(f"{API}/block/player2", headers=auth(token_user_1)).json()["blocked"] == []
    assert client.post(f"{API}/with/player1", json={"body": "ok"}, headers=auth(token_user_2)).status_code == 200


async def test_chat_ban_stops_messages(client, token_user_1, test_user_1, test_user_2, db_session):
    until = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=1)
    test_user_1.chat_banned_until = until
    await db_session.commit()
    banned = client.post(f"{API}/with/player2", json={"body": "hi"}, headers=auth(token_user_1))
    assert banned.status_code == 403 and banned.json()["detail"]["code"] == "writing_banned"
    # The one refusal of every channel says when the ban ends (task 46.9).
    assert datetime.fromisoformat(banned.json()["detail"]["params"]["until"]) == until
    # The conversation page says the same, with the same end, before the player even tries.
    thread = client.get(f"{API}/with/player2", headers=auth(token_user_1)).json()
    assert (thread["can_write"], thread["reason"]) == (False, "writing_banned")
    assert datetime.fromisoformat(thread["reason_params"]["until"]) == until


async def test_messages_need_login(client):
    assert client.get(API).status_code == 401
