# --- FILE: tests/test_account.py ---
"""Account (tasks 17.5, 23.1): export of own data, account deletion with a grace period, restoring, anonymisation."""

from datetime import UTC, datetime, timedelta

import chess
import pytest
from sqlalchemy import func, select

from src.core.config import settings
from src.core.errors import ApiError
from src.core.security import get_password_hash
from src.models.game import Game, GameStatus
from src.models.personality import BotPersonality
from src.models.social import DirectMessage, Follow, Post
from src.models.user import User
from src.services import account
from src.services import direct_messages as dm

API = "/api/v1/account"
PASSWORD = "secret-pass-1"


async def with_password(db_session, user: User) -> None:
    user.hashed_password = get_password_hash(PASSWORD)
    await db_session.commit()


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def me(client, token):
    return client.get("/api/v1/profile/me", headers=auth(token)).json()


def test_export_contains_profile_games_and_personalities(client, token_user_1):
    client.post("/api/v1/bots/personalities", headers=auth(token_user_1),
                json={"name": "Gambit", "config": {}})
    response = client.get(f"{API}/export", headers=auth(token_user_1))
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    data = response.json()
    assert data["format"] == account.EXPORT_FORMAT and data["profile"]["username"] == me(client, token_user_1)["username"]
    assert [p["name"] for p in data["personalities"]] == ["Gambit"]
    for key in ("games", "lessons", "puzzle_themes", "puzzle_attempts", "personal_puzzles", "tournaments"):
        assert isinstance(data[key], list)


def test_the_export_is_encoded_off_the_event_loop(client, token_user_1, monkeypatch):
    """Task 39.88: years of games are megabytes of JSON; encoding them on the loop held every other request."""
    import asyncio

    from fastapi.responses import JSONResponse

    on_loop: list[bool] = []
    real_render = JSONResponse.render

    def watching_render(self, content):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real_render(self, content)

    monkeypatch.setattr(JSONResponse, "render", watching_render)
    response = client.get(f"{API}/export", headers=auth(token_user_1))
    assert response.status_code == 200 and response.json()["format"] == account.EXPORT_FORMAT
    assert on_loop[-1] is False


def test_every_table_the_deletion_erases_is_exported():
    """Task 36.4: the export (GDPR access) returns everything anonymise erases; a new personal table must join the export
    or NOT_EXPORTED with a reason, otherwise this test fails."""
    erased = {model for model, _ in account.PERSONAL_TABLES} | {model for model, _ in account.SOCIAL_TABLES}
    exported = {model for model, _ in account.GENERIC_SECTIONS.values()} | set(account.HAND_EXPORTED)
    missing = {model.__name__ for model in erased - exported - set(account.NOT_EXPORTED)}
    assert missing == set()


async def test_export_has_messages_posts_follows_settings_consent_and_no_secrets(client, token_user_1, test_user_1,
                                                                                 test_user_2, db_session):
    """Task 36.4: the real path - GET /account/export - returns the social rows both ways, the settings and the consent
    record; secrets (password and guardian hashes, the session generation, the trust score) never appear."""
    db_session.add_all([DirectMessage(pair_key=dm.pair_key(test_user_1.id, test_user_2.id), sender_id=test_user_2.id,
                                      recipient_id=test_user_1.id, body="hi"),
                        Follow(follower_id=test_user_1.id, followee_id=test_user_2.id),
                        Post(author_id=test_user_1.id, body="my post")])
    test_user_1.terms_version = "2026-11"
    test_user_1.terms_accepted_at = datetime(2026, 11, 20, tzinfo=UTC)
    await db_session.commit()
    data = client.get(f"{API}/export", headers=auth(token_user_1)).json()
    assert [m["body"] for m in data["direct_messages"]] == ["hi"]
    assert [p["body"] for p in data["posts"]] == ["my post"]
    assert data["follows"][0]["followee_id"] == test_user_2.id
    assert data["consent"]["terms_version"] == "2026-11"
    assert set(data["settings"]) >= {"language", "dm_policy", "theme_preset"}
    text = str(data)
    for secret in account.SECRET_COLUMNS:
        assert f"'{secret}'" not in text


def test_export_requires_login(client):
    assert client.get(f"{API}/export").status_code == 401


def _login(client, name: str):
    return client.post("/api/v1/auth/login", data={"username": name, "password": PASSWORD})


GUARDIAN_CODE = "guardian-code-42"


async def test_a_childs_account_is_deleted_with_the_guardian_code(client, db_session, test_user_1, token_user_1):
    """
    Task 39.88: a child who signed up with Google has no usable password; the guardian code confirms the deletion of a
    child's account instead (the guardian may close it). A wrong code is guardian_code_wrong; the child's password still
    works too - nothing a child could do before is taken away.
    """
    user_id = test_user_1.id
    test_user_1.hashed_password = get_password_hash("unusable-random-" + "x" * 40)   # as a Google sign-up leaves it
    test_user_1.kid_mode = True
    test_user_1.kid_guardian_hash = get_password_hash(GUARDIAN_CODE)
    await db_session.commit()
    wrong = client.post(f"{API}/delete", headers=auth(token_user_1), json={"guardian_code": "not-the-code"})
    assert wrong.status_code == 400 and wrong.json()["detail"]["code"] == "guardian_code_wrong"
    done = client.post(f"{API}/delete", headers=auth(token_user_1), json={"guardian_code": GUARDIAN_CODE})
    assert done.status_code == 200 and done.json()["delete_after"]
    db_session.expire_all()
    assert (await db_session.get(User, user_id)).deletion_requested_at is not None


async def test_a_child_still_deletes_with_the_password_and_wrong_codes_meet_the_daily_limit(
        client, db_session, test_user_1, token_user_1, monkeypatch):
    # Nothing a child could do before is taken away; the guardian code's own daily limit (43.15) holds on this route too.
    monkeypatch.setattr(settings, "RATE_LIMIT_GUARDIAN_FAILURES_PER_DAY", 2)
    user_id = test_user_1.id
    await with_password(db_session, test_user_1)
    test_user_1.kid_mode = True
    test_user_1.kid_guardian_hash = get_password_hash(GUARDIAN_CODE)
    await db_session.commit()
    codes = [client.post(f"{API}/delete", headers=auth(token_user_1), json={"guardian_code": f"wrong-{n}"})
             for n in range(3)]
    assert [r.json()["detail"]["code"] for r in codes] == ["guardian_code_wrong", "guardian_code_wrong",
                                                           "too_many_guardian_attempts"]
    done = client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD})
    assert done.status_code == 200
    db_session.expire_all()
    assert (await db_session.get(User, user_id)).deletion_requested_at is not None


async def test_a_guardian_code_does_not_open_an_adult_account_and_one_secret_is_required(
        client, db_session, test_user_1, token_user_1):
    user_id = test_user_1.id
    await with_password(db_session, test_user_1)
    code = client.post(f"{API}/delete", headers=auth(token_user_1), json={"guardian_code": PASSWORD})
    assert code.status_code == 400 and code.json()["detail"]["code"] == "wrong_current_password"
    assert client.post(f"{API}/delete", headers=auth(token_user_1), json={}).status_code == 422
    both = client.post(f"{API}/delete", headers=auth(token_user_1),
                       json={"password": PASSWORD, "guardian_code": GUARDIAN_CODE})
    assert both.status_code == 422
    db_session.expire_all()
    assert (await db_session.get(User, user_id)).deletion_requested_at is None


async def test_delete_closes_the_account_and_login_offers_restore(client, db_session, test_user_1, token_user_1):
    await with_password(db_session, test_user_1)
    user_id, name = test_user_1.id, test_user_1.username

    wrong = client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": "nope-nope"})
    assert wrong.status_code == 400 and wrong.json()["detail"]["code"] == "wrong_current_password"

    response = client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD})
    assert response.status_code == 200
    when = datetime.fromisoformat(response.json()["delete_after"])
    expected = datetime.now(UTC) + timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS)
    assert abs((when - expected).total_seconds()) < 60

    # Closed at once: the token is revoked, the profile and the search hide the player, the data is still there.
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).status_code == 401
    assert client.get(f"/api/v1/profile/{name}").status_code == 404
    db_session.expire_all()
    user = await db_session.get(User, user_id)
    assert user.username == name and user.deleted_at is None and user.deletion_requested_at is not None

    # Logging in tells the date; restoring with the same password logs in and cancels the deletion.
    login = _login(client, name)
    assert login.status_code == 403
    assert login.json()["detail"]["code"] == "account_deletion_pending"
    assert login.json()["detail"]["params"]["delete_after"] == when.date().isoformat()
    wrong_restore = client.post("/api/v1/auth/restore", data={"username": name, "password": "nope-nope"})
    assert wrong_restore.status_code == 401
    restored = client.post("/api/v1/auth/restore", data={"username": name, "password": PASSWORD})
    assert restored.status_code == 200
    assert client.get("/api/v1/profile/me", headers=auth(restored.json()["access_token"])).status_code == 200
    assert client.get(f"/api/v1/profile/{name}").status_code == 200
    assert _login(client, name).status_code == 200


async def test_purge_anonymises_after_the_grace_period(client, db_session, test_user_1, test_user_2, token_user_1):
    await with_password(db_session, test_user_1)
    user_id, other = test_user_1.id, test_user_2.id
    name = test_user_1.username
    assert client.put("/api/v1/conferences/me", headers=auth(token_user_1), json={"country": "UA"}).status_code == 200
    client.post("/api/v1/bots/personalities", headers=auth(token_user_1), json={"name": "Gambit", "config": {}})
    db_session.add_all([
        Game(white_player_id=user_id, black_player_id=other, status=GameStatus.COMPLETED, result="1-0"),
        Follow(follower_id=other, followee_id=user_id),
        DirectMessage(pair_key=dm.pair_key(user_id, other), sender_id=other, recipient_id=user_id, body="hi"),
        Post(author_id=user_id, body="my game"),
    ])
    await db_session.commit()
    assert client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD}).status_code == 200

    # Inside the grace period nothing is erased.
    assert await account.purge_due(db_session) == 0
    later = datetime.now(UTC) + timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS, minutes=1)
    assert await account.purge_due(db_session, now=later) == 1

    db_session.expire_all()
    user = await db_session.get(User, user_id)
    assert user.username == f"deleted_{user_id}" and user.deleted_at is not None and user.email is None
    # No hash is computed while anonymising (review 2, C-14): a marker no password matches.
    assert user.hashed_password == account.ANONYMISED_PASSWORD_MARKER
    assert user.country is None                                                 # country from the profile — personal data
    for model, column in ((BotPersonality, BotPersonality.owner_id), (Follow, Follow.followee_id),
                          (DirectMessage, DirectMessage.recipient_id), (Post, Post.author_id)):
        assert await db_session.scalar(select(func.count()).select_from(model).where(column == user_id)) == 0
    # The game stays with the opponent.
    assert await db_session.scalar(select(func.count(Game.id)).where(Game.white_player_id == user_id)) == 1
    # The old name cannot log in or restore; the anonymous profile is not public.
    assert _login(client, name).status_code == 401
    assert client.post("/api/v1/auth/restore", data={"username": name, "password": PASSWORD}).status_code == 401
    assert client.get(f"/api/v1/profile/deleted_{user_id}").status_code == 404
    board = client.get("/api/v1/profile/leaderboard").json()
    assert all(row["username"] != f"deleted_{user_id}" for row in board)
    # A second run finds nothing left to do.
    assert await account.purge_due(db_session, now=later) == 0


async def test_cannot_delete_during_a_game(client, db_session, test_user_1, token_user_1, token_user_2):
    await with_password(db_session, test_user_1)
    user_id, other = me(client, token_user_1)["id"], me(client, token_user_2)["id"]
    db_session.add(Game(white_player_id=user_id, black_player_id=other, status=GameStatus.IN_PROGRESS))
    await db_session.commit()
    response = client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "account_in_game"


# --- Review 2 (03.12.2026), C-14 ------------------------------------------------------------------------------------

async def test_one_account_that_cannot_be_erased_does_not_stop_the_others(db_session, test_user_1, test_user_2,
                                                                          monkeypatch):
    long_ago = datetime.now(UTC) - timedelta(days=365)
    for user in (test_user_1, test_user_2):
        user.deletion_requested_at = long_ago
    await db_session.commit()
    real = account.anonymise
    broken_id = test_user_1.id

    async def anonymise(db, user, now=None):
        if user.id == broken_id:
            raise RuntimeError("a constraint refused this one")
        await real(db, user, now)

    monkeypatch.setattr(account, "anonymise", anonymise)
    assert await account.purge_due(db_session) == 1  # the other account is erased
    await db_session.refresh(test_user_2)
    assert test_user_2.deleted_at is not None
    await db_session.refresh(test_user_1)
    assert test_user_1.deleted_at is None and test_user_1.deletion_requested_at is not None   # retried tomorrow


async def test_a_failure_halfway_through_an_erasure_leaves_that_account_whole(db_session, test_user_1, monkeypatch):
    test_user_1.deletion_requested_at = datetime.now(UTC) - timedelta(days=365)
    email, name = test_user_1.email, test_user_1.username
    await db_session.commit()

    async def flush_then_fail(self, *args, **kwargs):   # the erasure's commit fails after its deletes and changes ran
        await self.flush()
        raise RuntimeError("the database refused the commit")

    monkeypatch.setattr(type(db_session), "commit", flush_then_fail)
    assert await account.purge_due(db_session) == 0
    monkeypatch.undo()
    await db_session.refresh(test_user_1)
    assert (test_user_1.email, test_user_1.username, test_user_1.deleted_at) == (email, name, None)


@pytest.mark.parametrize("name", ["deleted_42", "Deleted_fan", "DELETED_7"])
def test_a_name_like_an_anonymised_account_cannot_be_registered(client, name):
    refused = client.post("/api/v1/auth/register", json={
        "username": name, "password": "a-good-password-1", "accept_terms": True})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "username_reserved"


async def test_an_older_account_named_like_the_anonymised_name_does_not_block_the_purge(db_session, test_user_1,
                                                                                        test_user_2):
    # Registered before such names were refused: it holds exactly the name the purge would give test_user_1.
    test_user_2.username = test_user_2.username_key = f"deleted_{test_user_1.id}"
    test_user_1.deletion_requested_at = datetime.now(UTC) - timedelta(days=365)
    await db_session.commit()
    assert await account.purge_due(db_session) == 1
    await db_session.refresh(test_user_1)
    assert test_user_1.deleted_at is not None
    assert test_user_1.username == f"deleted_{test_user_1.id}_1"


async def test_a_deletion_request_erases_the_long_login_sessions(client, db_session, test_user_1, token_user_1,
                                                               monkeypatch):
    from src.services import auth_sessions

    await with_password(db_session, test_user_1)
    forgotten: list[int] = []

    async def forget_all(user_id):
        forgotten.append(user_id)

    monkeypatch.setattr(auth_sessions, "forget_all", forget_all)
    assert client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD}).status_code == 200
    assert forgotten == [test_user_1.id]


async def test_the_export_does_not_carry_a_held_message_to_its_recipient(client, token_user_1, test_user_1,
                                                                         test_user_2, db_session):
    """
    Task 45.16 (finding C-4 of the second cold pass): a message the insult filter held back is seen only by its sender
    until a moderator releases it; the recipient's data export used to carry it anyway. The sender's export keeps it.
    """
    pair = dm.pair_key(test_user_1.id, test_user_2.id)
    db_session.add_all([DirectMessage(pair_key=pair, sender_id=test_user_2.id, recipient_id=test_user_1.id,
                                      body="held insult", held=True),
                        DirectMessage(pair_key=pair, sender_id=test_user_2.id, recipient_id=test_user_1.id,
                                      body="a friendly line")])
    await db_session.commit()
    received = client.get(f"{API}/export", headers=auth(token_user_1)).json()["direct_messages"]
    assert [m["body"] for m in received] == ["a friendly line"]
    sent = await account.export_data(db_session, await db_session.get(User, test_user_2.id))
    assert {m["body"] for m in sent["direct_messages"]} == {"held insult", "a friendly line"}


# --- Task 42.11 (external review of 07.12): what a closing account leaves behind ------------------------------------

async def test_cannot_delete_during_a_correspondence_or_simul_game(client, db_session, test_user_1, token_user_1,
                                                                   token_user_2):
    """
    Only live games blocked the deletion: an opponent was left with a correspondence or simul game against
    deleted_<id>, which could never be moved again. Such a game is finished or resigned first, as a live one is.
    """
    from src.models.correspondence import CorrespondenceGame

    await with_password(db_session, test_user_1)
    user_id, other = me(client, token_user_1)["id"], me(client, token_user_2)["id"]
    game = CorrespondenceGame(white_id=other, black_id=user_id, days_per_move=3, fen=chess.STARTING_FEN)
    db_session.add(game)
    await db_session.commit()
    response = client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "account_in_correspondence"
    game.status, game.result = "finished", "1-0"
    await db_session.commit()
    assert client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD}).status_code == 200


async def test_a_deletion_request_leaves_the_lobby(client, db_session, test_user_1, token_user_1, monkeypatch):
    """The player's open challenge in the lobby went on after the account closed; now the request withdraws it."""
    from src.services.matchmaker import matchmaker

    left: list[int] = []

    async def leave_queue(user_id):
        left.append(int(user_id))

    monkeypatch.setattr(matchmaker, "leave_queue", leave_queue)
    await with_password(db_session, test_user_1)
    assert client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD}).status_code == 200
    assert left == [test_user_1.id]


async def test_an_invite_link_of_a_closed_account_cannot_start_a_game(db_session, test_user_1, test_user_2):
    """A private invite lived 15 minutes after its author closed the account: accepting it started a game they never saw."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, 180_000, 0)
    test_user_1.deletion_requested_at = datetime.now(UTC)
    await db_session.commit()
    with pytest.raises(MatchmakingError) as refused:
        await matchmaker.start_game_from_invite(invite["code"], test_user_2.id, db=db_session)
    assert refused.value.code == "invite_invalid"
    assert await matchmaker.get_private_invite(invite["code"]) is None   # not put back for anyone else


async def test_cannot_delete_while_a_game_of_the_player_is_starting(client, db_session, test_user_1, token_user_1):
    """External review 27.12 (task 39.214): the game check had no lock - a challenge accepted at that moment started a
    game against the closing account. A start in progress holds the player's reservation: the closing is refused - with
    its own code since task 39.218 (a game is only starting, so trying again a moment later is the answer)."""
    from src.services.matchmaker import matchmaker

    await with_password(db_session, test_user_1)
    token = await matchmaker._reserve_players(test_user_1.id)          # a start of theirs is under way
    response = client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD})
    await matchmaker._release_players(token, test_user_1.id)

    assert response.status_code == 409 and response.json()["detail"]["code"] == "account_game_starting"
    await db_session.refresh(test_user_1)
    assert test_user_1.deletion_requested_at is None


async def test_a_closing_slower_than_its_reservation_commits_nothing(db_session, test_user_1, monkeypatch):
    """Task 39.218: the closing's reservation lapses after 15 s, and a reserved start may take it then and read the
    account still open. A closing that finds its reservation gone before the commit commits nothing."""
    from src.services import web_push
    from src.services.matchmaker import RESERVATION_TTL_MS, _reserve_key, matchmaker

    async def slow_and_overtaken(db, user_id):
        # The reservation lapsed during a slow step and a start reserved the player.
        await matchmaker.redis.set(_reserve_key(user_id), "another-start", px=RESERVATION_TTL_MS)

    monkeypatch.setattr(web_push, "forget_all", slow_and_overtaken)
    with pytest.raises(ApiError) as refused:
        await account.request_deletion(db_session, test_user_1)
    assert refused.value.code == "account_game_starting"
    await db_session.refresh(test_user_1)
    assert test_user_1.deletion_requested_at is None
    assert await matchmaker.redis.get(_reserve_key(test_user_1.id)) in ("another-start", b"another-start")


async def test_an_invite_whose_author_closes_during_the_start_is_not_put_back(db_session, test_user_1, test_user_2,
                                                                              monkeypatch):
    """Task 39.218: the author closed the account after the link was checked, the start refused with player_not_found -
    and the link was put back for anyone to try again. It goes with the author now, as when the closing came first."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, 180_000, 0)

    async def closed_meanwhile(*args, **kwargs):
        test_user_1.deletion_requested_at = datetime.now(UTC)
        await db_session.commit()
        raise MatchmakingError("player_not_found")

    monkeypatch.setattr(matchmaker, "start_pvp_game", closed_meanwhile)
    with pytest.raises(MatchmakingError) as refused:
        await matchmaker.start_game_from_invite(invite["code"], test_user_2.id, db=db_session)
    assert refused.value.code == "invite_invalid"
    assert await matchmaker.get_private_invite(invite["code"]) is None


async def test_a_game_never_starts_against_a_closing_account(db_session, test_user_1, test_user_2):
    """Task 39.214: the start reads both accounts open with its reservations held, so a closing that committed before it
    reserved is seen - no game against a closing account."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    test_user_2.deletion_requested_at = datetime.now(UTC)
    await db_session.commit()
    with pytest.raises(MatchmakingError) as refused:
        await matchmaker.start_pvp_game(test_user_1.id, test_user_2.id, 180000, 0, db=db_session)

    assert refused.value.code == "player_not_found"
    assert await db_session.scalar(select(func.count(Game.id))) == 0


async def test_anonymise_clears_the_roles(db_session, test_user_1):
    """The moderator role, the verified-coach mark and the translation helper mode went on with deleted_<id>."""
    test_user_1.is_moderator = True
    test_user_1.coach_verified_at = datetime.now(UTC)
    test_user_1.translation_helper = True
    await db_session.commit()
    test_user_1.avatar = "fantasy.wQ-2"
    await db_session.commit()
    await account.anonymise(db_session, test_user_1)
    assert (test_user_1.is_moderator, test_user_1.coach_verified_at, test_user_1.translation_helper) == (False, None, False)
    assert test_user_1.avatar is None             # task 39.214: the chosen picture goes with the person


async def test_the_purge_postpones_an_account_in_a_game_and_erases_the_next(db_session, test_user_1, test_user_2):
    """
    An account somehow still in a game is skipped until the next run (its lock ends with a rollback, task 39.118); the
    account after it in the same run is erased all the same.
    """
    from src.services import account as account_service

    long_ago = datetime.now(UTC) - timedelta(days=365)
    for user in (test_user_1, test_user_2):
        user.deletion_requested_at = long_ago
    other = User(username="opponent_still_here", hashed_password="x")
    db_session.add(other)
    await db_session.flush()
    db_session.add(Game(white_player_id=test_user_1.id, black_player_id=other.id, status=GameStatus.IN_PROGRESS))
    await db_session.commit()
    playing, leaving = test_user_1.id, test_user_2.id

    assert await account_service.purge_due(db_session) == 1
    db_session.expire_all()
    assert (await db_session.get(User, playing)).deleted_at is None
    assert (await db_session.get(User, leaving)).deleted_at is not None


async def test_the_export_never_tells_who_blocked_the_player(client, db_session, token_user_1, token_user_2,
                                                            test_user_1, test_user_2):
    """External review 27.12 (task 39.203): the export carried every block row the player was on, also the other side's
    with blocker_id - while the block rule (contact_rules) is that the blocked player is never told."""
    from src.models.social import Block

    db_session.add_all([Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id),
                        Block(blocker_id=test_user_1.id, blocked_id=test_user_2.id)])
    await db_session.commit()
    mine = client.get(f"{API}/export", headers=auth(token_user_1)).json()["blocks"]
    assert [(row["blocker_id"], row["blocked_id"]) for row in mine] == [(test_user_1.id, test_user_2.id)]
    theirs = client.get(f"{API}/export", headers=auth(token_user_2)).json()["blocks"]
    assert [(row["blocker_id"], row["blocked_id"]) for row in theirs] == [(test_user_2.id, test_user_1.id)]


def test_the_export_has_its_own_limit(client, token_user_1, monkeypatch):
    """Task 39.203: the export loads every game with its PGN, and only the section's general limit stood before it."""
    from src.core.config import settings

    monkeypatch.setattr(settings, "RATE_LIMIT_EXPORT", 2)
    assert [client.get(f"{API}/export", headers=auth(token_user_1)).status_code for _ in range(3)] == [200, 200, 429]


async def test_a_third_export_waits_for_a_slot_without_holding_a_connection(db_session, test_user_1, test_user_2,
                                                                            monkeypatch):
    """Task 39.203 with two real parallel requests: with EXPORTS_AT_ONCE slots taken the next export waits, and while it
    waits its session holds no transaction (review of 39.203: a waiting export kept the user's read open)."""
    import asyncio

    from httpx import ASGITransport, AsyncClient

    from src.api import account as account_api
    from src.core.security import create_user_token
    from src.main import app

    monkeypatch.setattr(account_api, "_EXPORT_SLOTS", asyncio.Semaphore(1))
    release = asyncio.Event()
    first_started = asyncio.Event()
    started: list[int] = []
    real = account.export_data

    async def gated(db, user):
        started.append(user.id)
        first_started.set()
        if len(started) == 1:
            await release.wait()                   # the first export holds the only slot
        return await real(db, user)

    seen_in_transaction: list[bool] = []
    real_end_reads = account_api.end_reads

    async def watching_end_reads(db):
        await real_end_reads(db)
        seen_in_transaction.append(db.in_transaction())

    monkeypatch.setattr(account, "export_data", gated)
    monkeypatch.setattr(account_api, "end_reads", watching_end_reads)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        first = asyncio.ensure_future(ac.get(f"{API}/export", headers=auth(create_user_token(test_user_1))))
        await asyncio.wait_for(first_started.wait(), 5)
        second = asyncio.ensure_future(ac.get(f"{API}/export", headers=auth(create_user_token(test_user_2))))
        await asyncio.sleep(0.2)
        assert started == [test_user_1.id]          # the second waits for the slot
        assert seen_in_transaction[:2] == [False, False]   # and neither holds a transaction while waiting
        release.set()
        assert (await first).status_code == 200 and (await second).status_code == 200
    assert started == [test_user_1.id, test_user_2.id]


def test_an_export_is_built_inside_an_export_slot(client, token_user_1, monkeypatch):
    """At most EXPORTS_AT_ONCE exports are built at once in a process (task 39.203): the data is loaded and encoded
    while the export holds a slot of _EXPORT_SLOTS, and the slot is given back after."""
    from src.api import account as account_api

    events: list[str] = []

    class RecordingSlots:
        async def __aenter__(self):
            events.append("slot taken")

        async def __aexit__(self, *_):
            events.append("slot given back")

    real = account.export_data

    async def recording(db, user):
        events.append("data loaded")
        return await real(db, user)

    monkeypatch.setattr(account_api, "_EXPORT_SLOTS", RecordingSlots())
    monkeypatch.setattr(account, "export_data", recording)
    assert client.get(f"{API}/export", headers=auth(token_user_1)).status_code == 200
    assert events == ["slot taken", "data loaded", "slot given back"]
