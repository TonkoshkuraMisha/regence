"""
After signing up with Lichess (task 55.3, lichess_oauth.start_import, game_import_schedule.subscribe_verified): a new
account made with Lichess turns on the daily import of that player's Lichess games with the user name Lichess itself
confirmed, so the games reach the mentor's review and the personal puzzles without the player typing anything; the
player sees it on the import page and turns it off there; the next hourly run takes it. A link from the settings does
not (an existing account's own choice, and a link returns after every password change); a Lichess subscription the
player chose stays as it is, also when it appears while the subscription is being written.
"""

from sqlalchemy import select

from src.models.imported_game import ImportSubscription
from src.services import game_import_schedule, lichess_oauth
from tests.test_lichess_oauth import API, _callback, _link, _owned, _query, _start, lichess  # noqa: F401

IMPORTS = "/api/v1/imports/subscriptions"


async def _subscriptions(db) -> list[tuple[int, str, str]]:
    rows = (await db.execute(select(ImportSubscription))).scalars().all()
    return [(row.user_id, row.source, row.username) for row in rows]


async def test_a_new_lichess_account_imports_its_lichess_games(client, lichess, db_session):  # noqa: F811
    token = _query(_callback(client, _start(client)))["oauth_signup"][0]
    done = client.post(f"{API}/lichess/signup", json={"token": token, "username": "rider", "accept_terms": True})
    assert done.status_code == 200, done.text
    headers = {"Authorization": f"Bearer {done.json()['access_token']}"}
    listed = client.get(IMPORTS, headers=headers).json()["subscriptions"]
    assert [(s["source"], s["username"], s["last_run_at"]) for s in listed] == [("lichess", "KnightRider", None)]
    # The player turns it off like any subscription.
    assert client.delete(f"{IMPORTS}/lichess", headers=headers).status_code == 204
    assert await _subscriptions(db_session) == []


async def test_linking_lichess_does_not_turn_the_import_on(client, lichess, db_session, test_user_1):  # noqa: F811
    """An existing account chose its imports; a link also returns after every password change (review of 55.3)."""
    await _owned(db_session, test_user_1)
    assert "oauth_linked" in _query(_callback(client, _link(client, test_user_1)))
    assert await _subscriptions(db_session) == []


async def test_a_subscription_the_player_chose_stays(db_session, test_user_1):
    db_session.add(ImportSubscription(user_id=test_user_1.id, source="lichess", username="MyOtherName", last_added=0))
    await db_session.commit()
    assert await game_import_schedule.subscribe_verified(db_session, test_user_1, "lichess", "KnightRider") is False
    assert await _subscriptions(db_session) == [(test_user_1.id, "lichess", "MyOtherName")]


async def test_a_subscription_made_meanwhile_never_costs_the_callers_transaction(db_session, test_user_1, monkeypatch):
    """The check missed a subscription another request wrote: the unique key rolls back only the savepoint."""
    db_session.add(ImportSubscription(user_id=test_user_1.id, source="lichess", username="MyOtherName", last_added=0))
    await db_session.commit()
    test_user_1.bullet_rating = 1337
    real_scalar = db_session.scalar
    calls = {"n": 0}

    async def missing_once(statement, *args, **kwargs):
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "scalar", missing_once)
    assert await game_import_schedule.subscribe_verified(db_session, test_user_1, "lichess", "KnightRider") is False
    monkeypatch.undo()
    await db_session.commit()  # the caller's own change still commits
    await db_session.refresh(test_user_1)
    assert test_user_1.bullet_rating == 1337
    assert await _subscriptions(db_session) == [(test_user_1.id, "lichess", "MyOtherName")]


async def test_the_next_run_takes_the_new_subscription(db_session, test_user_1, test_user_2, monkeypatch):
    db_session.add(ImportSubscription(user_id=test_user_2.id, source="chesscom", username="older", last_added=0,
                                      last_run_at=None))
    await db_session.commit()
    await lichess_oauth.start_import(db_session, test_user_1, "KnightRider")
    await db_session.commit()
    asked: list[tuple[str, str]] = []

    async def import_from_site(db, user, source, username, limit):
        asked.append((source, username))
        return {"added": [], "skipped": 0}

    monkeypatch.setattr(game_import_schedule.game_import, "import_from_site", import_from_site)
    await game_import_schedule.run_due(db_session)
    assert ("lichess", "KnightRider") in asked


async def test_a_name_lichess_would_not_give_is_not_subscribed(db_session, test_user_1):
    assert await game_import_schedule.subscribe_verified(db_session, test_user_1, "lichess", "not a name") is False
    assert await _subscriptions(db_session) == []


async def test_a_lichess_sign_up_is_counted_for_the_owners_funnel(client, lichess, db_session):  # noqa: F811
    """Task 55.4: the sign-up writes its method beside the registration, with the account."""
    from src.models.product_event import ProductEvent
    from src.services import product_metrics

    token = _query(_callback(client, _start(client)))["oauth_signup"][0]
    assert client.post(f"{API}/lichess/signup", json={"token": token, "username": "rider",
                                                       "accept_terms": True}).status_code == 200
    kinds = set((await db_session.execute(select(ProductEvent.kind))).scalars())
    assert {product_metrics.REGISTERED, product_metrics.SIGNED_UP_LICHESS} <= kinds
