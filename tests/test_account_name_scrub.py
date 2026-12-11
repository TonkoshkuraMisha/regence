"""
A deleted account's name leaves every stored copy (task 51.2, GDPR): the PGN tags of the games it played, other players'
notifications and the game and tournament cards in other players' posts and messages - and users.invite_id goes too.

- The real path: the account is deleted over HTTP, the daily purge anonymises it, then the opponent downloads the game's
  PGN (profile, public API, account export and PGN export), reads the notification bell, a post and a conversation -
  the real name is nowhere, deleted_<id> is where it stood.
- The pure rules (account_names.rename_in_pgn / rename_in_payload / rename_in_card): only an exact name is replaced,
  never a longer name that starts with it, and escaped tag values are read correctly.
- The rewrite reads the games in batches (account_names.BATCH), so a long history is never loaded at once.
- Guards: every name-like or JSON column of the models is in account_names.NAME_COPIES with how it is scrubbed, and
  every notification payload key the code fills from a username is in notifications.NAME_KEYS for its kind.
"""

import ast
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import JSON, select

import src.models  # noqa: F401 - every model registered on the metadata
from src.core.config import settings
from src.core.security import get_password_hash
from src.models.base import Base
from src.models.beta import Invite
from src.models.game import Game, GameStatus
from src.models.social import DirectMessage, Notification, Post
from src.models.tournament import Tournament
from src.models.user import User
from src.services import account, account_names, attachments, notifications
from src.services import direct_messages as dm
from src.services.pgn_export import build_pgn

PASSWORD = "secret-pass-1"
SRC = Path(__file__).resolve().parents[1] / "src"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _pgn(white: str, black: str) -> str:
    text, _ = build_pgn(["e2e4", "e7e5", "g1f3"], white_name=white, black_name=black, result="1-0",
                        white_elo=1500, black_elo=1400, termination="resignation")
    return text


async def _delete_and_purge(client, db, user: User, token: str) -> str:
    """Deletes the account over HTTP and runs the daily purge past the grace period; returns the anonymous name."""
    user_id = user.id
    user.hashed_password = get_password_hash(PASSWORD)
    await db.commit()
    assert client.post("/api/v1/account/delete", headers=auth(token), json={"password": PASSWORD}).status_code == 200
    later = datetime.now(UTC) + timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS, minutes=1)
    assert await account.purge_due(db, now=later) == 1
    db.expire_all()
    return (await db.get(User, user_id)).username


async def test_the_deleted_name_leaves_pgn_notifications_and_cards(client, db_session, test_user_1, test_user_2,
                                                                  token_user_1, token_user_2):
    db = db_session
    leaver, opponent = test_user_1, test_user_2
    real, leaver_id, opponent_name = leaver.username, leaver.id, opponent.username
    reader = User(username="third_reader", hashed_password="pw")
    invite = Invite(code="SCRUB-ME-1", max_uses=5, created_by=opponent.id)
    db.add_all([reader, invite])
    await db.commit()
    leaver.invite_id = invite.id
    game = Game(white_player_id=leaver.id, black_player_id=opponent.id, status=GameStatus.COMPLETED, result="1-0",
                pgn=_pgn(real, opponent.username), finished_at=datetime.now(UTC))
    db.add(game)
    await db.commit()
    card = {"kind": "game", "ref": str(game.id), "white": real, "black": opponent.username, "white_hidden": False,
            "black_hidden": False, "result": "1-0", "status": "COMPLETED"}
    tournament_card = {"kind": "tournament", "ref": "7", "format": "swiss", "owner": real, "owner_hidden": False}
    db.add_all([
        Notification(user_id=opponent.id, kind="rematch", payload={"from": real, "game_id": "g1"}),
        Notification(user_id=opponent.id, kind="correspondence_move", payload={"game_id": 3, "opponent": real}),
        Notification(user_id=opponent.id, kind="club_joined", payload={"club_id": 1, "club": "C", "username": real}),
        Notification(user_id=opponent.id, kind="simul_started", payload={"simul_id": 2, "host": real}),
        Notification(user_id=opponent.id, kind="post_comment", payload={"from": real, "post_id": 5}),
        # A longer name that starts with the deleted one is another player: it stays.
        Notification(user_id=opponent.id, kind="challenge", payload={"from": real + "x", "code": "c"}),
        Post(author_id=opponent.id, body="look", attachment=card),
        Post(author_id=opponent.id, body="cup", attachment=tournament_card),
        DirectMessage(pair_key=dm.pair_key(opponent.id, reader.id), sender_id=opponent.id, recipient_id=reader.id,
                      body="see", attachment=card),
    ])
    await db.commit()
    game_id = game.id

    anonymous = await _delete_and_purge(client, db, leaver, token_user_1)
    assert anonymous == f"deleted_{leaver_id}"
    assert (await db.get(User, leaver_id)).invite_id is None

    # The PGN of the game, on every road out: profile download, public API, the opponent's export and PGN export.
    profile_pgn = client.get(f"/api/v1/profile/games/{game_id}/pgn").text
    public_pgn = client.get(f"/api/v1/public/games/{game_id}.pgn").text
    export = client.get("/api/v1/account/export", headers=auth(token_user_2)).json()
    games_pgn = client.get("/api/v1/account/games.pgn", headers=auth(token_user_2)).text
    for text in (profile_pgn, public_pgn, json.dumps(export), games_pgn):
        assert real not in re.sub(rf"{re.escape(real)}x", "", text)
    assert f'[White "{anonymous}"]' in profile_pgn and f'[Black "{opponent_name}"]' in profile_pgn
    assert f'[White "{anonymous}"]' in public_pgn and f'[White "{anonymous}"]' in games_pgn

    # The opponent's notifications: every name key of the deleted player now holds the anonymous name.
    bell = client.get("/api/v1/social/notifications", headers=auth(token_user_2)).json()
    payloads = {item["kind"]: item["payload"] for item in bell["items"]}
    assert payloads["rematch"]["from"] == anonymous and payloads["post_comment"]["from"] == anonymous
    assert payloads["correspondence_move"]["opponent"] == anonymous
    assert payloads["club_joined"]["username"] == anonymous and payloads["simul_started"]["host"] == anonymous
    assert payloads["challenge"]["from"] == real + "x"

    # Cards in the opponent's posts and in a conversation between two other players.
    cards = [p.attachment for p in (await db.execute(select(Post).order_by(Post.id))).scalars()]
    assert cards[0]["white"] == anonymous and cards[0]["black"] == opponent_name
    assert cards[1]["owner"] == anonymous
    message = (await db.execute(select(DirectMessage))).scalars().one()
    assert message.attachment["white"] == anonymous


async def test_the_games_are_rewritten_in_batches(db_session, test_user_1, test_user_2, monkeypatch):
    db = db_session
    real, user_id = test_user_1.username, test_user_1.id
    db.add_all([Game(white_player_id=test_user_1.id if i % 2 else test_user_2.id,
                     black_player_id=test_user_2.id if i % 2 else test_user_1.id, status=GameStatus.COMPLETED,
                     result="1-0", pgn=_pgn(real, test_user_2.username) if i % 2 else _pgn(test_user_2.username, real))
                for i in range(5)])
    await db.commit()
    reads: list[int] = []
    original = account_names._renamed_pgns

    def counting(rows, old, new):
        reads.append(len(rows))
        return original(rows, old, new)

    monkeypatch.setattr(account_names, "BATCH", 2)
    monkeypatch.setattr(account_names, "_renamed_pgns", counting)
    await account.anonymise(db, test_user_1)
    db.expire_all()
    assert reads == [2, 2, 1]
    pgns = (await db.execute(select(Game.pgn))).scalars().all()
    assert all(real not in pgn and f"deleted_{user_id}" in pgn for pgn in pgns)


def test_only_the_exact_name_is_replaced_in_a_pgn():
    pgn = ('[Event "Casual"]\n[White "anna"]\n[Black "anna2"]\n[WhiteElo "1500"]\n[Annotator "anna"]\n\n'
           '1. e4 { anna thinks; anna2 waits } e5 1-0')
    out = account_names.rename_in_pgn(pgn, "anna", "deleted_9")
    assert '[White "deleted_9"]' in out and '[Black "anna2"]' in out and '[Annotator "deleted_9"]' in out
    assert "{ deleted_9 thinks; anna2 waits }" in out and '[WhiteElo "1500"]' in out
    assert account_names.rename_in_pgn(pgn, "nobody", "deleted_9") == pgn


def test_an_escaped_tag_value_is_compared_unescaped():
    pgn = '[White "a\\"b"]\n[Black "x"]\n\n1. e4 *'
    assert '[White "deleted_1"]' in account_names.rename_in_pgn(pgn, 'a"b', "deleted_1")


def test_payload_and_card_rules():
    assert account_names.rename_in_payload("rematch", {"from": "anna", "game_id": "g"}, "anna", "d") == {
        "from": "d", "game_id": "g"}
    assert account_names.rename_in_payload("workout_reminder", {"streak": 3}, "anna", "d") == {"streak": 3}
    # A library card names masters of the archive, not accounts: never rewritten.
    library = {"kind": "library", "white": "anna", "black": "b"}
    assert account_names.rename_in_card(library, "anna", "d") == library
    assert account_names.rename_in_card({"kind": "game", "white": "anna", "black": "b"}, "anna", "d")["white"] == "d"


# --- Guards -----------------------------------------------------------------------------------------------------------

def _name_like_columns() -> set[str]:
    return {f"{table.name}.{column.name}" for table in Base.metadata.sorted_tables for column in table.columns
            if account_names.NAME_LIKE_COLUMN.search(column.name) or isinstance(column.type, JSON)}


def test_every_column_that_can_hold_a_name_is_in_the_registry():
    found = _name_like_columns()
    assert found - set(account_names.NAME_COPIES) == set(), "add the column to account_names.NAME_COPIES"
    assert set(account_names.NAME_COPIES) - found == set(), "a stale entry in account_names.NAME_COPIES"
    assert all(how.strip() for how in account_names.NAME_COPIES.values())


def _mentions_username(node: ast.AST) -> bool:
    return any(isinstance(sub, ast.Attribute) and sub.attr == "username" for sub in ast.walk(node))


def _payloads_with_names() -> set[tuple[str, str, str]]:
    """(file, kind, key) of every notification payload literal whose value is taken from a username."""
    found: set[tuple[str, str, str]] = set()
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            args = list(call.args)
            kinds = [i for i, a in enumerate(args) if isinstance(a, ast.Constant) and a.value in notifications.KINDS]
            for index in kinds:
                for payload in (a for a in args[index + 1:] if isinstance(a, ast.Dict)):
                    for key, value in zip(payload.keys, payload.values, strict=True):
                        if isinstance(key, ast.Constant) and _mentions_username(value):
                            found.add((path.name, str(args[index].value), str(key.value)))
    return found


def test_every_notification_name_key_is_scrubbed():
    found = _payloads_with_names()
    assert found, "the scan must see the known payloads (rematch, challenge...)"
    missing = {item for item in found if item[2] not in notifications.NAME_KEYS.get(item[1], ())}
    assert missing == set(), "add the key to notifications.NAME_KEYS"
    assert set(notifications.NAME_KEYS) <= set(notifications.KINDS)


async def test_every_card_name_key_is_scrubbed(db_session, test_user_1, test_user_2):
    """The cards built from accounts (a game, a tournament) store a name only under the keys of CARD_NAME_KEYS."""
    db = db_session
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                result="1-0")
    tournament = Tournament(owner_id=test_user_1.id, format="swiss", size=8, base_time_ms=60_000)
    db.add_all([game, tournament])
    await db.commit()
    names = {test_user_1.username, test_user_2.username}
    for kind, ref in (("game", game.id), ("tournament", tournament.id)):
        card = await attachments.build_attachment(db, kind, str(ref), author=test_user_1)
        keys = {key for key, value in card.items() if value in names}
        assert keys and keys <= set(attachments.CARD_NAME_KEYS[kind]), kind
    assert set(attachments.CARD_NAME_KEYS) <= set(attachments.POST_KINDS)
