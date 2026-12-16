"""
Ban evasion goes to a moderator (task 49.8): a new account registered from an address where a marked cheater or a
chat-banned player was recently seen (the fair-play address memory) gets a review request - the registration itself is
never refused, since a school, a family or a cafe shares one address.
"""

from sqlalchemy import select

from src.api import fair_play
from src.models.moderation import Report
from src.models.user import User

REGISTER = "/api/v1/auth/register"


def _register(client, name: str):
    return client.post(REGISTER, json={"username": name, "password": "a-long-unique-password", "accept_terms": True})


async def test_an_account_from_a_banned_players_address_is_reviewed_not_refused(client, db_session):
    cheater = User(username="old_cheater", hashed_password="x", is_cheater=True)
    db_session.add(cheater)
    await db_session.commit()
    await fair_play.remember_player_ip(cheater.id, "testclient")

    response = _register(client, "fresh_face")
    assert response.status_code in (200, 201), response.text
    new_id = response.json()["id"]
    reviews = (await db_session.execute(select(Report).where(Report.target_id == new_id))).scalars().all()
    assert [(r.kind, r.context) for r in reviews] == [("cheat_review", f"banned_same_address:{cheater.id}")]


async def test_an_address_of_ordinary_players_opens_no_review(client, db_session):
    honest = User(username="honest_one", hashed_password="x")
    db_session.add(honest)
    await db_session.commit()
    await fair_play.remember_player_ip(honest.id, "testclient")
    response = _register(client, "another_face")
    assert response.status_code in (200, 201), response.text
    assert (await db_session.execute(select(Report).where(Report.target_id == response.json()["id"]))).first() is None


async def test_a_failed_review_still_returns_the_new_account(client, db_session, monkeypatch):
    """The review's failure rolls the request's session back, which expires the new account the route returns: it is
    read again, not lazily loaded (MissingGreenlet - a 500 for an account that was already created)."""
    from src.services import moderation

    cheater = User(username="old_cheater_2", hashed_password="x", is_cheater=True)
    db_session.add(cheater)
    await db_session.commit()
    await fair_play.remember_player_ip(cheater.id, "testclient")

    async def broken(*args, **kwargs):
        raise RuntimeError("the report table is unreachable")

    monkeypatch.setattr(moderation, "flag_for_review", broken)
    response = _register(client, "fresh_face_2")
    assert response.status_code in (200, 201), response.text
    assert response.json()["username"] == "fresh_face_2"
