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


async def test_someone_elses_withdrawal_during_a_start_does_not_erase_the_link_put_back(test_user_1, test_user_2,
                                                                                         monkeypatch):
    """External review 27.12 (task 39.210): with the code missing for a moment (a start holds it) the author check was
    skipped, and the DELETE of anyone with the code erased the link the refused start had just put back."""
    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)
    held = await matchmaker.accept_private_invite(invite["code"], test_user_2.id)
    assert held is not None
    real_get = matchmaker.redis.get
    reads = [0]

    async def get_then_put_back(name):
        value = await real_get(name)
        reads[0] += 1
        if reads[0] == 1:                                   # the code read as missing; the start puts it back now
            await matchmaker._put_back_invite(invite["code"], held["_raw"])
        return value

    monkeypatch.setattr(matchmaker.redis, "get", get_then_put_back)
    assert await matchmaker.cancel_private_invite(invite["code"], test_user_2.id) is False
    monkeypatch.setattr(matchmaker.redis, "get", real_get)

    assert await matchmaker.get_private_invite(invite["code"]) is not None


async def test_a_start_failing_for_any_reason_puts_the_link_back(test_user_1, test_user_2, monkeypatch):
    """Task 39.210: only a refusal (MatchmakingError) put the link back; a database or Redis error after the acceptance
    burnt it - no game, and no link either."""
    import pytest

    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)

    async def database_down(*args, **kwargs):
        raise ConnectionRefusedError("database down")

    monkeypatch.setattr(matchmaker, "start_pvp_game", database_down)
    with pytest.raises(ConnectionRefusedError):
        await matchmaker.start_game_from_invite(invite["code"], test_user_2.id)

    assert await matchmaker.get_private_invite(invite["code"]) is not None


async def test_a_start_failing_after_its_game_exists_leaves_the_link_used(test_user_1, test_user_2, monkeypatch):
    """Opus review of 39.210: the start commits the game before its last steps (the Redis state, the notices); a failure
    there put the link back, and once the game ended anyone with the code got a second game from a used link."""
    import pytest

    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)

    async def created_then_failed(*args, **kwargs):
        raise ConnectionResetError("the notices could not be sent")

    async def both_playing(session, *user_ids):
        return set(user_ids)                      # the game the start created holds them

    monkeypatch.setattr(matchmaker, "start_pvp_game", created_then_failed)
    monkeypatch.setattr(matchmaker, "busy_ids", both_playing)
    with pytest.raises(ConnectionResetError):
        await matchmaker.start_game_from_invite(invite["code"], test_user_2.id)

    assert await matchmaker.get_private_invite(invite["code"]) is None


async def test_a_withdrawal_follows_a_link_the_authors_other_tab_rewrote(test_user_1, monkeypatch):
    """Opus review of 39.210: the compare-and-delete missed a link rewritten between its read and its delete (the
    author's other tab addressed it), and the link lived on despite the withdrawal. It reads again and deletes."""
    import json

    from src.services import matchmaker as matchmaker_module

    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)
    key = f"invite:{invite['code']}"
    real_delete = matchmaker_module.delete_if_equal
    calls = [0]

    async def rewritten_first(client, name, value):
        calls[0] += 1
        if calls[0] == 1:                         # the other tab addresses the link right now
            await client.set(name, json.dumps({**json.loads(value), "target_id": 7}))
        return await real_delete(client, name, value)

    monkeypatch.setattr(matchmaker_module, "delete_if_equal", rewritten_first)
    assert await matchmaker.cancel_private_invite(invite["code"], test_user_1.id) is True
    assert not await matchmaker.redis.exists(key) and calls[0] == 2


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


async def test_past_the_cap_the_oldest_links_are_withdrawn_and_the_newest_stay(test_user_1, test_user_2):
    """
    Task 39.108 (cold audit 21.12): every link lived its full 15 minutes, so one account could hold ~1800 of them in a
    Redis without eviction. Past INVITE_MAX_LIVE the oldest are withdrawn - nothing is refused, and another author's
    links are not touched.
    """
    from src.services.matchmaker import INVITE_MAX_LIVE

    other = await matchmaker.create_private_invite(test_user_2.id, test_user_2.username, 1500, *TC)
    codes = [(await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC))["code"]
             for _ in range(INVITE_MAX_LIVE + 3)]

    assert [await matchmaker.get_private_invite(code) is not None for code in codes] == \
        [False] * 3 + [True] * INVITE_MAX_LIVE
    assert await matchmaker.accept_private_invite(codes[0], test_user_2.id) is None
    assert await matchmaker.get_private_invite(other["code"]) is not None


async def test_expired_links_leave_the_index_on_the_next_link(test_user_1, monkeypatch):
    """
    39.108: the eviction takes the lowest scores, so an expired link always goes before a live one; the expired also
    leave the index on the next link, so it does not keep up to INVITE_MAX_LIVE dead codes.
    """
    from src.services.matchmaker import INVITE_MAX_LIVE, INVITE_TTL_S

    now = [1_000_000.0]
    monkeypatch.setattr(matchmaker, "clock", lambda: now[0])
    for _ in range(INVITE_MAX_LIVE):
        await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)
    now[0] += INVITE_TTL_S + 1
    fresh = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC)

    assert await matchmaker.redis.zrange(f"invites_by:{test_user_1.id}", 0, -1) == [fresh["code"]]


async def test_accepted_and_withdrawn_links_leave_the_count_at_once(test_user_1, test_user_2):
    """39.108 (review): used links took places until they expired, so the next link withdrew a live one."""
    from src.services.matchmaker import INVITE_MAX_LIVE

    async def link() -> str:
        return (await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500, *TC))["code"]

    shared = await link()
    used = [await link() for _ in range(INVITE_MAX_LIVE - 1)]
    for code in used[:-1]:
        assert await matchmaker.accept_private_invite(code, test_user_2.id) is not None
    assert await matchmaker.cancel_private_invite(used[-1], test_user_1.id)
    await link()

    assert await matchmaker.get_private_invite(shared) is not None
    assert await matchmaker.redis.zcard(f"invites_by:{test_user_1.id}") == 2
