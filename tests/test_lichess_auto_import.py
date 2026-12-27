"""
After signing in with Lichess (task 55.3, lichess_oauth.start_import, game_import_schedule.subscribe_verified): a new
account made with Lichess and a Lichess account linked from the settings turn on the daily import of that player's
Lichess games with the user name Lichess itself confirmed, so the games reach the mentor's review and the personal
puzzles without the player typing anything. A Lichess subscription the player chose before stays as it is; the
player sees it on the import page and turns it off there; the next hourly run takes it first.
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


async def test_linking_lichess_turns_the_import_on(client, lichess, db_session, test_user_1):  # noqa: F811
    await _owned(db_session, test_user_1)
    assert "oauth_linked" in _query(_callback(client, _link(client, test_user_1)))
    assert await _subscriptions(db_session) == [(test_user_1.id, "lichess", "KnightRider")]


async def test_a_subscription_the_player_chose_stays(client, lichess, db_session, test_user_1):  # noqa: F811
    await _owned(db_session, test_user_1)
    db_session.add(ImportSubscription(user_id=test_user_1.id, source="lichess", username="MyOtherName", last_added=0))
    await db_session.commit()
    assert "oauth_linked" in _query(_callback(client, _link(client, test_user_1)))
    assert await _subscriptions(db_session) == [(test_user_1.id, "lichess", "MyOtherName")]


async def test_a_refused_link_turns_nothing_on(client, lichess, db_session, test_user_1, test_user_2):  # noqa: F811
    await _owned(db_session, test_user_1, test_user_2)
    assert "oauth_linked" in _query(_callback(client, _link(client, test_user_1)))
    taken = _callback(client, _link(client, test_user_2))
    assert _query(taken)["oauth_error"] == ["oauth_identity_taken"]
    assert await _subscriptions(db_session) == [(test_user_1.id, "lichess", "KnightRider")]


async def test_the_next_run_takes_the_new_subscription_first(db_session, test_user_1, test_user_2, monkeypatch):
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
