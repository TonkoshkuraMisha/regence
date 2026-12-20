"""
Withdrawing one's own invitation by link or direct challenge (owner's report of 11.12.2026: a challenge had no cancel
button). Rules: only the author withdraws; someone else's, an unknown or an accepted code is the same 404
challenge_gone; a withdrawn link cannot be accepted. The race with an accept on a real Redis is in
tests/integration/test_invite_cancel_races.py.
"""

from src.services.matchmaker import matchmaker

API = "/api/v1/profile"
TC = (180000, 0)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_author_withdraws_the_link_and_nobody_can_accept_it(client, test_user_1, test_user_2, token_user_1):
    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)

    response = client.post(f"{API}/matchmaking/invite/{invite['code']}/cancel", headers=_auth(token_user_1))

    assert response.status_code == 200 and response.json() == {"status": "cancelled"}
    assert await matchmaker.get_private_invite(invite["code"]) is None
    assert await matchmaker.accept_private_invite(invite["code"], test_user_2.id) is None


async def test_someone_elses_link_stays_and_the_answer_is_as_for_an_unknown_code(
        client, test_user_1, token_user_2,
):
    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)

    foreign = client.post(f"{API}/matchmaking/invite/{invite['code']}/cancel", headers=_auth(token_user_2))
    unknown = client.post(f"{API}/matchmaking/invite/ZZZZ9999/cancel", headers=_auth(token_user_2))

    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json() == unknown.json()
    assert await matchmaker.get_private_invite(invite["code"]) is not None


async def test_an_accepted_link_is_not_withdrawn(client, test_user_1, test_user_2, token_user_1):
    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)
    assert await matchmaker.accept_private_invite(invite["code"], test_user_2.id) is not None

    response = client.post(f"{API}/matchmaking/invite/{invite['code']}/cancel", headers=_auth(token_user_1))

    assert response.status_code == 404


def test_a_guest_cannot_withdraw(client):
    assert client.post(f"{API}/matchmaking/invite/ABCD1234/cancel").status_code == 401


async def test_a_link_withdrawn_while_a_start_holds_it_does_not_come_back(test_user_1, test_user_2):
    """The opponent's start took the link and was refused; the author withdrew it in between - the put-back drops it."""
    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)
    held = await matchmaker.accept_private_invite(invite["code"], test_user_2.id)
    assert held is not None

    assert await matchmaker.cancel_private_invite(invite["code"], test_user_1.id) is False
    await matchmaker._put_back_invite(invite["code"], held["_raw"])

    assert await matchmaker.get_private_invite(invite["code"]) is None


async def test_only_the_authors_withdrawal_stops_a_put_back(test_user_1, test_user_2):
    """The addressee knows the code; their 'withdrawal' must not kill the author's link."""
    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)
    held = await matchmaker.accept_private_invite(invite["code"], test_user_2.id)
    assert held is not None

    await matchmaker.cancel_private_invite(invite["code"], test_user_2.id)
    await matchmaker._put_back_invite(invite["code"], held["_raw"])

    assert await matchmaker.get_private_invite(invite["code"]) is not None


async def test_a_withdrawn_challenge_leaves_the_addressees_bell(client, db_session, test_user_1, test_user_2,
                                                                token_user_1, token_user_2):
    """48.6: the challenge notification goes with the link; another notification of the addressee stays."""
    from src.services import notifications

    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)
    sent = client.post(f"/api/v1/social/challenge/{test_user_2.username}", headers=_auth(token_user_1),
                       json={"code": invite["code"]})
    assert sent.status_code == 200, sent.text
    await notifications.record(db_session, test_user_2.id, "challenge", {"from": "someone", "code": "OTHER123"},
                               actor_id=test_user_1.id)

    def challenge_codes() -> list[str]:
        bell = client.get("/api/v1/social/notifications", headers=_auth(token_user_2)).json()
        return [n["payload"].get("code") for n in bell["items"] if n["kind"] == "challenge"]

    assert set(challenge_codes()) == {invite["code"], "OTHER123"}
    assert client.post(f"{API}/matchmaking/invite/{invite['code']}/cancel",
                       headers=_auth(token_user_1)).status_code == 200
    assert challenge_codes() == ["OTHER123"]


async def test_someone_elses_withdrawal_removes_nothing(client, db_session, test_user_1, test_user_2, token_user_2):
    from src.services import direct_challenge, notifications

    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)
    await matchmaker.address_invite(invite["code"], test_user_1.id, test_user_2.id)
    await notifications.record(db_session, test_user_2.id, "challenge", {"from": "x", "code": invite["code"]},
                               actor_id=test_user_1.id)

    assert await direct_challenge.withdraw(db_session, test_user_2.id, invite["code"]) is False
    assert (await notifications.latest(db_session, test_user_2.id))["unread"] == 1
