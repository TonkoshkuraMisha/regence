"""
A deleted account's name leaves every stored copy (task 51.2, GDPR): the PGN tags of the games it played, other players'
notifications and the game and tournament cards in other players' posts and messages - and users.invite_id goes too.

- The real path: the account is deleted over HTTP, the daily purge anonymises it, then the opponent downloads the game's
  PGN (profile, public API, account export and PGN export), reads the notification bell, a post and a conversation -
  the real name is nowhere, deleted_<id> is where it stood.
- The pure rules (account_names.rename_in_pgn / rename_in_payload / rename_in_card): the name is matched ignoring case
  but exactly, never a longer name that starts with it; only PGN tag values change, so a player named like a comment
  command or a move ("clk", "eval", "e4") leaves the [%clk] clocks and the moves intact; escaped tag values are read
  correctly.
- The rewrite reads the games in batches (account_names.BATCH); a second run changes nothing; a failure in the middle
  of it rolls the whole account back (the purge retries it the next day).
- Guards (what they prove is listed in the account_names docstring): every name-like or JSON column is in NAME_COPIES
  with a handling the deletion really applies; every notification payload key filled from a username - directly or
  through a local variable or a payload held in a variable - is in notifications.NAME_KEYS, and no notification call
  carries a username under a kind that is not a constant; every card kind is covered by the attachments registries.
"""

import ast
import io
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import chess
import chess.pgn
import pytest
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
        # Names are unique ignoring case: a copy in another case is the same player.
        Notification(user_id=opponent.id, kind="post_comment", payload={"from": real.upper(), "post_id": 5}),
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




def _games(user, other, count: int) -> list[Game]:
    real = user.username
    return [Game(white_player_id=user.id if i % 2 else other.id, black_player_id=other.id if i % 2 else user.id,
                 status=GameStatus.COMPLETED, result="1-0",
                 pgn=_pgn(real, other.username) if i % 2 else _pgn(other.username, real)) for i in range(count)]


async def test_the_games_are_rewritten_in_batches(db_session, test_user_1, test_user_2, monkeypatch):
    db = db_session
    real, user_id = test_user_1.username, test_user_1.id
    db.add_all(_games(test_user_1, test_user_2, 5))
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


async def test_a_second_run_changes_nothing(db_session, test_user_1, test_user_2):
    db = db_session
    real, user_id = test_user_1.username, test_user_1.id
    db.add_all([*_games(test_user_1, test_user_2, 2),
                Notification(user_id=test_user_2.id, kind="rematch", payload={"from": real, "game_id": "g"})])
    await db.commit()
    await account.anonymise(db, test_user_1)
    db.expire_all()
    before = (await db.execute(select(Game.pgn).order_by(Game.id))).scalars().all()
    assert await account_names.scrub(db, user_id, real, f"deleted_{user_id}") == 0
    await db.commit()
    db.expire_all()
    assert (await db.execute(select(Game.pgn).order_by(Game.id))).scalars().all() == before


async def test_a_failure_in_the_middle_of_the_rewrite_leaves_nothing_renamed(db_session, test_user_1, test_user_2,
                                                                            monkeypatch):
    db = db_session
    user_id, real = test_user_1.id, test_user_1.username
    test_user_1.deletion_requested_at = datetime.now(UTC) - timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS + 1)
    db.add_all([*_games(test_user_1, test_user_2, 3),
                Notification(user_id=test_user_2.id, kind="rematch", payload={"from": real, "game_id": "g"})])
    await db.commit()
    original, calls = account_names._renamed_pgns, []

    def second_batch_fails(rows, old, new):
        calls.append(len(rows))
        if len(calls) == 2:
            raise RuntimeError("disk full")
        return original(rows, old, new)

    monkeypatch.setattr(account_names, "BATCH", 2)
    monkeypatch.setattr(account_names, "_renamed_pgns", second_batch_fails)
    assert await account.purge_due(db) == 0          # the account is rolled back whole and retried the next day
    db.expire_all()
    assert calls == [2, 1]
    assert all(real in pgn for pgn in (await db.execute(select(Game.pgn))).scalars())   # the first batch is undone
    assert (await db.get(User, user_id)).username == real
    payload = (await db.execute(select(Notification.payload))).scalar_one()
    assert payload["from"] == real


def test_only_tag_values_that_are_the_name_are_replaced():
    pgn = ('[Event "Casual"]\n[White "Anna"]\n[Black "anna2"]\n[WhiteElo "1500"]\n[Annotator "ANNA"]\n\n'
           '1. e4 { anna thinks } e5 1-0')
    out = account_names.rename_in_pgn(pgn, "anna", "deleted_9")
    assert '[White "deleted_9"]' in out and '[Black "anna2"]' in out and '[Annotator "deleted_9"]' in out
    assert "{ anna thinks }" in out and '[WhiteElo "1500"]' in out   # the movetext is never touched
    assert account_names.rename_in_pgn(pgn, "nobody", "deleted_9") == pgn


@pytest.mark.parametrize("nick", ["clk", "eval", "e4", "cl", "Nf3", "deleted"])
def test_a_name_like_a_comment_word_or_a_move_keeps_the_record_valid(nick):
    """A record with [%clk] comments, as game_state.recorded_pgn writes it: the clocks and the moves stay intact."""
    game = chess.pgn.Game()
    game.headers["White"], game.headers["Black"] = nick, "other"
    node = game
    for index, san in enumerate(("e4", "e5", "Nf3")):
        node = node.add_variation(node.board().parse_san(san))
        node.set_clock(180 - index)
    pgn = str(game)
    out = account_names.rename_in_pgn(pgn, nick, "deleted_9")
    parsed = chess.pgn.read_game(io.StringIO(out))
    assert parsed is not None and not parsed.errors
    assert parsed.headers["White"] == "deleted_9" and parsed.headers["Black"] == "other"
    assert [n.clock() for n in parsed.mainline()] == [180, 179, 178]
    assert [m.uci() for m in parsed.mainline_moves()] == ["e2e4", "e7e5", "g1f3"]
    assert out == pgn.replace(f'[White "{nick}"]', '[White "deleted_9"]')


def test_an_escaped_tag_value_is_compared_unescaped():
    pgn = '[White "a\\"b"]\n[Black "x"]\n\n1. e4 *'
    assert '[White "deleted_1"]' in account_names.rename_in_pgn(pgn, 'a"b', "deleted_1")


def test_payload_and_card_rules():
    assert account_names.rename_in_payload("rematch", {"from": "Anna", "game_id": "g"}, "anna", "d") == {
        "from": "d", "game_id": "g"}
    assert account_names.rename_in_payload("rematch", {"from": "anna2"}, "anna", "d") == {"from": "anna2"}
    assert account_names.rename_in_payload("workout_reminder", {"streak": 3}, "anna", "d") == {"streak": 3}
    library = {"kind": "library", "white": "anna", "black": "b"}
    assert account_names.rename_in_card(library, "anna", "d") == library
    assert account_names.rename_in_card({"kind": "game", "white": "ANNA", "black": "b"}, "anna", "d")["white"] == "d"


# --- Guards -----------------------------------------------------------------------------------------------------------

def _name_like_columns() -> set[str]:
    return {f"{table.name}.{column.name}" for table in Base.metadata.sorted_tables for column in table.columns
            if account_names.NAME_LIKE_COLUMN.search(column.name) or isinstance(column.type, JSON)}


def test_every_column_that_can_hold_a_name_is_in_the_registry():
    found = _name_like_columns()
    assert found - set(account_names.NAME_COPIES) == set(), "add the column to account_names.NAME_COPIES"
    assert set(account_names.NAME_COPIES) - found == set(), "a stale entry in account_names.NAME_COPIES"
    assert all(why.strip() for _, why in account_names.NAME_COPIES.values())


def test_each_handling_in_the_registry_is_what_the_deletion_does():
    by_handling: dict[account_names.Handling, set[str]] = {}
    for column, (handling, _) in account_names.NAME_COPIES.items():
        by_handling.setdefault(handling, set()).add(column)
    # Rewritten: exactly the columns scrub rewrites.
    assert by_handling[account_names.Handling.REWRITTEN] == set(account_names.REWRITTEN_COLUMNS)
    # Erased: a table the deletion empties of the player's rows.
    erased_tables = {model.__table__.name for model, _ in (*account.PERSONAL_TABLES, *account.SOCIAL_TABLES)}
    assert {column.split(".")[0] for column in by_handling[account_names.Handling.ERASED]} <= erased_tables
    # Renamed: the users row only.
    assert {column.split(".")[0] for column in by_handling[account_names.Handling.RENAMED]} == {"users"}


# Calls that record a notification, directly or through a forwarder whose kind is a parameter.
_NOTIFY_CALLS = {"record", "push", "_notify"}
_FORWARDERS = {("outbox", "add")}


def _callee(call: ast.Call) -> tuple[str, str]:
    func = call.func
    if isinstance(func, ast.Attribute):
        owner = func.value.id if isinstance(func.value, ast.Name) else ""
        return owner, func.attr
    return "", func.id if isinstance(func, ast.Name) else ""


def _tainted_names(function: ast.AST) -> tuple[set[str], dict[str, ast.Dict]]:
    """
    In one function: the local names whose value comes from a username (a `.username` attribute, a name containing
    "username", or another such name - to a fixpoint), and the local names bound to a dict literal.
    """
    tainted: set[str] = set()
    dicts: dict[str, ast.Dict] = {}
    assigns = [n for n in ast.walk(function) if isinstance(n, (ast.Assign, ast.AnnAssign))]
    changed = True
    while changed:
        changed = False
        for node in assigns:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            if value is None:
                continue
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                if isinstance(value, ast.Dict):
                    dicts[target.id] = value
                if target.id not in tainted and _mentions_username(value, tainted):
                    tainted.add(target.id)
                    changed = True
    return tainted, dicts


def _mentions_username(node: ast.AST, tainted: set[str]) -> bool:
    return any((isinstance(sub, ast.Attribute) and sub.attr == "username")
               or (isinstance(sub, ast.Name) and ("username" in sub.id or sub.id in tainted)) for sub in ast.walk(node))


def scan_notification_payloads(source: str) -> tuple[set[tuple[str, str]], set[int]]:
    """
    The (kind, key) pairs of notification payloads whose value comes from a username, and the line numbers of
    notification calls that carry a username under a kind that is not a constant (unresolvable here).
    """
    named: set[tuple[str, str]] = set()
    unresolved: set[int] = set()
    tree = ast.parse(source)
    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] or [tree]
    for function in functions:
        tainted, dicts = _tainted_names(function)
        for call in (n for n in ast.walk(function) if isinstance(n, ast.Call)):
            args = list(call.args)
            payloads = [a if isinstance(a, ast.Dict) else dicts[a.id] for a in args
                        if isinstance(a, ast.Dict) or (isinstance(a, ast.Name) and a.id in dicts)]
            keys = {str(key.value) for payload in payloads
                    for key, value in zip(payload.keys, payload.values, strict=True)
                    if isinstance(key, ast.Constant) and _mentions_username(value, tainted)}
            if not keys:
                continue
            kinds = [a.value for a in args if isinstance(a, ast.Constant) and a.value in notifications.KINDS]
            if kinds:
                named |= {(str(kind), key) for kind in kinds for key in keys}
            elif _callee(call)[1] in _NOTIFY_CALLS or _callee(call) in _FORWARDERS:
                unresolved.add(call.lineno)
    return named, unresolved


def test_the_payload_scan_follows_local_variables():
    named, unresolved = scan_notification_payloads(
        "async def a(db, user):\n"
        "    name = user.username\n"
        "    await notifications.record(db, 1, 'rematch', {'from': name})\n"
        "async def b(db, sender_username):\n"
        "    payload = {'who': sender_username, 'n': 1}\n"
        "    await notifications.push(db, 1, 'challenge', payload)\n"
        "async def c(db, user, kind):\n"
        "    await notifications.record(db, 1, kind, {'from': user.username})\n"
        "async def d(db, club):\n"
        "    payload = {'club': club.name}\n"
        "    await notifications.record(db, 1, 'club_assignment', payload)\n")
    assert named == {("rematch", "from"), ("challenge", "who")}
    assert unresolved == {8}


def test_every_notification_name_key_is_scrubbed():
    named: set[tuple[str, str]] = set()
    unresolved: dict[str, set[int]] = {}
    for path in SRC.rglob("*.py"):
        found, lines = scan_notification_payloads(path.read_text(encoding="utf-8"))
        named |= found
        if lines:
            unresolved[str(path.relative_to(SRC))] = lines
    assert {("rematch", "from"), ("club_joined", "username")} <= named   # the scan sees the known payloads
    assert {item for item in named if item[1] not in notifications.NAME_KEYS.get(item[0], ())} == set(), \
        "add the key to notifications.NAME_KEYS"
    assert unresolved == {}, "a notification with a username under a kind that is not a constant"
    assert set(notifications.NAME_KEYS) <= set(notifications.KINDS)


async def test_every_card_kind_is_covered(db_session, test_user_1, test_user_2):
    """
    Every card kind is either in CARD_NAME_KEYS or in CARD_KINDS_WITHOUT_ACCOUNT_NAMES; the cards built for an account
    kind (a game, a tournament) and for the kinds needing no record (a position, a lesson) store an account's name only
    under CARD_NAME_KEYS. The puzzle, library and achievement cards are covered by the registry's reasons alone.
    """
    assert set(attachments.CARD_NAME_KEYS) | set(attachments.CARD_KINDS_WITHOUT_ACCOUNT_NAMES) == set(
        attachments.POST_KINDS)
    assert not set(attachments.CARD_NAME_KEYS) & set(attachments.CARD_KINDS_WITHOUT_ACCOUNT_NAMES)
    db = db_session
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                result="1-0")
    tournament = Tournament(owner_id=test_user_1.id, format="swiss", size=8, base_time_ms=60_000)
    db.add_all([game, tournament])
    await db.commit()
    names = {test_user_1.username, test_user_2.username}
    for kind, ref in (("game", game.id), ("tournament", tournament.id), ("position", chess.STARTING_FEN),
                      ("lesson", "basics.1")):
        card = await attachments.build_attachment(db, kind, str(ref), author=test_user_1)
        keys = {key for key, value in card.items() if value in names}
        assert keys <= set(attachments.CARD_NAME_KEYS.get(kind, ())), kind
        assert bool(keys) == (kind in attachments.CARD_NAME_KEYS), kind


async def test_messages_older_than_the_account_are_not_walked(db_session, test_user_1, test_user_2, monkeypatch):
    """
    Task 39.72: the rewrite of direct messages walked by id from the table's first row, reading every message older than
    the account too (no index on created_at); on a large table it hit the statement timeout. It now starts at the first
    message created since the registration.
    """
    db = db_session
    old_name, registered = test_user_1.username, datetime(2026, 12, 1, tzinfo=UTC)
    pair = dm.pair_key(test_user_1.id, test_user_2.id)
    older = [DirectMessage(pair_key=pair, sender_id=test_user_2.id, recipient_id=test_user_1.id, body="old",
                           created_at=registered - timedelta(days=30)) for _ in range(3)]
    db.add_all(older)
    await db.flush()
    card = {"kind": "game", "ref": "1", "white": old_name, "black": "b", "white_hidden": False, "black_hidden": False,
            "result": "1-0", "status": "COMPLETED"}
    newer = DirectMessage(pair_key=pair, sender_id=test_user_2.id, recipient_id=test_user_1.id, body="new",
                          attachment=card, created_at=registered + timedelta(days=1))
    db.add(newer)
    await db.commit()
    lower_bounds: list[int] = []
    real_execute = db.execute

    async def watching(statement, *args, **kwargs):
        if getattr(statement, "is_select", False) and "direct_messages" in str(statement) and "LIMIT" in str(statement):
            lower_bounds.extend(v for k, v in statement.compile().params.items() if k.startswith("id_"))
        return await real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", watching)
    assert await account_names.scrub(db, test_user_1.id, old_name, "deleted_x", registered_at=registered) >= 1
    assert lower_bounds and lower_bounds[0] == newer.id - 1 >= max(m.id for m in older)
    assert DirectMessage.__table__.c.created_at.index is True
