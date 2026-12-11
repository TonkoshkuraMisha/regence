"""
Ban evasion goes to a moderator (task 49.8): a new account registered from an address where a marked cheater or a
chat-banned player was recently seen (the fair-play address memory) gets a review request - the registration itself is
never refused, since a school, a family or a cafe shares one address.
"""

from sqlalchemy import select

from src.db import redis as redis_module
from src.models.moderation import Report
from src.models.user import User

REGISTER = "/api/v1/auth/register"


def _register(client, name: str):
    return client.post(REGISTER, json={"username": name, "password": "a-long-unique-password", "accept_terms": True})


async def test_an_account_from_a_banned_players_address_is_reviewed_not_refused(client, db_session):
    cheater = User(username="old_cheater", hashed_password="x", is_cheater=True)
    db_session.add(cheater)
    await db_session.commit()
    await redis_module.redis_client.sadd("fairplay:ip:testclient", str(cheater.id))

    response = _register(client, "fresh_face")
    assert response.status_code in (200, 201), response.text
    new_id = response.json()["id"]
    reviews = (await db_session.execute(select(Report).where(Report.target_id == new_id))).scalars().all()
    assert [(r.kind, r.context) for r in reviews] == [("cheat_review", f"banned_same_address:{cheater.id}")]


async def test_an_address_of_ordinary_players_opens_no_review(client, db_session):
    honest = User(username="honest_one", hashed_password="x")
    db_session.add(honest)
    await db_session.commit()
    await redis_module.redis_client.sadd("fairplay:ip:testclient", str(honest.id))
    response = _register(client, "another_face")
    assert response.status_code in (200, 201), response.text
    assert (await db_session.execute(select(Report).where(Report.target_id == response.json()["id"]))).first() is None
