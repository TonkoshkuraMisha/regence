"""
A child in the site's tables (task 44.5, step 2; owner decision of 08.12.2026): the child's row stays in its place - so
places and totals stay right, and an open lobby challenge can still be accepted (the openness rule) - but anonymous for a
viewer the child does not follow and for a guest: no name, no rating, "hidden": true (kid_mode.mask_hidden_players).
The rule itself on a nested payload, and the client's real path for the arena page and the lobby queue.
"""

from datetime import UTC, datetime, timedelta

import pytest

from src.core.security import create_user_token
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.social import Follow
from src.models.user import User
from src.services import kid_mode


def auth(user: User | None) -> dict:
    return {"Authorization": f"Bearer {create_user_token(user)}"} if user else {}


@pytest.fixture
async def people(db_session):
    kid, adult, stranger, friend = users = [User(username=name, hashed_password="pw", kid_mode=name == "kid_t")
                                            for name in ("kid_t", "adult_t", "stranger_t", "friend_t")]
    db_session.add_all(users)
    await db_session.commit()
    db_session.add(Follow(follower_id=kid.id, followee_id=friend.id))
    await db_session.commit()
    return kid, adult, stranger, friend


async def test_mask_keeps_rows_in_place_and_hides_only_the_child(db_session, people):
    kid, adult, stranger, friend = people

    def payload() -> dict:
        return {"rows": [{"place": 1, "username": "Kid_T", "rating": 2400, "score": 9},
                         {"place": 2, "username": "adult_t", "rating": 1500, "score": 7}],
                "match": {"boards": [{"home": {"username": "kid_t", "rating": 2400}, "guest": {"username": "adult_t"}}]},
                "me": {"username": "stranger_t"},
                "league": [{"place": 1, "user_id": kid.id, "username": "kid_t", "conference": "europe",
                            "performance": 2380, "score": 3}]}

    for viewer in (None, stranger.id):
        seen = await kid_mode.mask_hidden_players(db_session, viewer, payload())
        assert seen["rows"][0] == {"place": 1, "username": None, "rating": None, "score": 9, "hidden": True}
        assert seen["league"] == [{"place": 1, "user_id": None, "username": None, "conference": None,
                                   "performance": None, "score": 3, "hidden": True}]
        assert seen["rows"][1]["username"] == "adult_t" and "hidden" not in seen["rows"][1]
        assert seen["match"]["boards"][0]["home"] == {"username": None, "rating": None, "hidden": True}
        assert seen["me"] == {"username": "stranger_t"}
    for viewer in (friend.id, kid.id):
        assert (await kid_mode.mask_hidden_players(db_session, viewer, payload()))["rows"][0]["username"] == "Kid_T"
    assert await kid_mode.mask_hidden_players(db_session, None, []) == []


async def test_the_arena_page_shows_a_child_as_an_anonymous_row(client, db_session, people):
    kid, adult, stranger, friend = people
    now = datetime.now(UTC)
    arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(hours=2),
                  ends_at=now - timedelta(hours=1), format="arena", rounds=0)
    db_session.add(arena)
    await db_session.flush()
    db_session.add_all([ArenaPlayer(arena_id=arena.id, user_id=kid.id, score=9, games=5, wins=4, rating=2400),
                        ArenaPlayer(arena_id=arena.id, user_id=adult.id, score=7, games=5, wins=3, rating=1500)])
    await db_session.commit()

    def standings(viewer) -> list[dict]:
        answer = client.get(f"/api/v1/arenas/{arena.id}", headers=auth(viewer))
        assert answer.status_code == 200, answer.text
        return answer.json()["standings"]

    for viewer in (None, stranger):
        first, second = standings(viewer)
        assert (first["place"], first["username"], first["rating"], first["hidden"]) == (1, None, None, True)
        assert first["score"] == 9 and second["username"] == "adult_t"
    assert standings(friend)[0]["username"] == "kid_t"


async def test_the_score_against_a_hidden_child_beside_the_board_keeps_the_child_anonymous(client, db_session, people):
    # The arena page's me.versus (owner request 19.12.2026, the tournament beside an arena game) names the latest
    # opponent: a child the viewer may not see stays anonymous there too; the score itself stays.
    kid, adult, stranger, friend = people
    now = datetime.now(UTC)
    arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=10),
                  ends_at=now + timedelta(minutes=40), format="arena", rounds=0)
    db_session.add(arena)
    await db_session.flush()
    game = Game(white_player_id=adult.id, black_player_id=kid.id, status=GameStatus.COMPLETED, result="0-1")
    db_session.add(game)
    await db_session.flush()
    db_session.add_all([ArenaPlayer(arena_id=arena.id, user_id=kid.id, score=2, games=1, wins=1, rating=1500),
                        ArenaPlayer(arena_id=arena.id, user_id=adult.id, score=0, games=1, wins=0, rating=1500),
                        ArenaGame(arena_id=arena.id, game_id=game.id, white_id=adult.id, black_id=kid.id, result="0-1",
                                  white_points=0, black_points=2)])
    await db_session.commit()
    answer = client.get(f"/api/v1/arenas/{arena.id}", headers=auth(adult))
    assert answer.status_code == 200, answer.text
    assert answer.json()["me"]["versus"] == {"username": None, "mine": 0.0, "theirs": 1.0, "hidden": True}


async def test_a_childs_lobby_challenge_stays_open_but_anonymous(client, people):
    kid, _adult, stranger, friend = people
    joined = client.post("/api/v1/profile/matchmaking/join", json={"base_time_ms": 180000, "increment_ms": 0},
                         headers=auth(kid))
    assert joined.json() == {"active": False, "queued": True}
    for viewer in (None, stranger):
        (row,) = client.get("/api/v1/profile/matchmaking/queue", headers=auth(viewer)).json()
        assert (row["username"], row["rating"], row["hidden"]) == (None, None, True)
        assert row["min_rating"] is None and row["max_rating"] is None
        # No number follows the child (task 39.214a): the user id is masked, the challenge is accepted by its ticket.
        assert row["user_id"] is None and row["ticket"]
    (row,) = client.get("/api/v1/profile/matchmaking/queue", headers=auth(friend)).json()
    assert row["username"] == "kid_t"


async def test_a_hidden_childs_challenge_is_accepted_by_a_ticket_new_with_every_challenge(client, people):
    """Task 39.214a (external review of 27.12): the lobby kept a hidden child's user id, the same number in every
    challenge, so a stranger could follow the anonymous child over time. The ticket changes with each challenge, a
    stale one is refused, and the current one starts the game (the openness rule: the challenge stays open to all)."""
    kid, _adult, stranger, _friend = people
    join = {"base_time_ms": 180000, "increment_ms": 0}
    client.post("/api/v1/profile/matchmaking/join", json=join, headers=auth(kid))
    (first,) = client.get("/api/v1/profile/matchmaking/queue", headers=auth(stranger)).json()
    client.post("/api/v1/profile/matchmaking/leave", headers=auth(kid))
    client.post("/api/v1/profile/matchmaking/join", json=join, headers=auth(kid))
    (second,) = client.get("/api/v1/profile/matchmaking/queue", headers=auth(stranger)).json()
    assert first["ticket"] != second["ticket"]

    odd = client.post("/api/v1/profile/matchmaking/accept-ticket/%C3%A9t%C3%A9", headers=auth(stranger))
    assert odd.status_code == 422                       # not a ticket's alphabet: refused, never a 500 (compare_digest)
    stale = client.post(f"/api/v1/profile/matchmaking/accept-ticket/{first['ticket']}", headers=auth(stranger))
    assert (stale.status_code, stale.json()["detail"]["code"]) == (404, "challenge_gone")
    started = client.post(f"/api/v1/profile/matchmaking/accept-ticket/{second['ticket']}", headers=auth(stranger))
    assert started.status_code == 200, started.text
    assert (started.json()["event"], started.json()["opponent_id"]) == ("match_found", kid.id)


async def test_a_hidden_childs_challenge_gives_away_no_rating_through_the_stakes(client, people):
    # Task 53.13: the stakes are computed from the challenger's rating, so a viewer who may not see the child gets none;
    # the friend the child follows sees the rating, and the stakes with it.
    kid, _adult, stranger, friend = people
    client.post("/api/v1/profile/matchmaking/join", json={"base_time_ms": 180000, "increment_ms": 0}, headers=auth(kid))
    (row,) = client.get("/api/v1/profile/matchmaking/queue", headers=auth(stranger)).json()
    assert row["hidden"] is True and "stakes" not in row
    (row,) = client.get("/api/v1/profile/matchmaking/queue", headers=auth(friend)).json()
    assert row["rating"] is not None and set(row["stakes"]) == {"win", "draw", "loss"}


async def test_a_challenge_replaced_after_its_ticket_was_found_is_not_taken(client, people, monkeypatch):
    """Task 39.214a: the ticket is checked again under the reservations - a challenge the child replaced between the
    lookup and the reservation (other terms) is challenge_gone, never a game the acceptor did not choose."""
    from src.services.matchmaker import matchmaker

    kid, _adult, stranger, _friend = people
    join = {"base_time_ms": 180000, "increment_ms": 0}
    client.post("/api/v1/profile/matchmaking/join", json=join, headers=auth(kid))
    seen = await matchmaker.get_queue_players()                  # the lobby as the acceptor read it
    client.post("/api/v1/profile/matchmaking/leave", headers=auth(kid))
    client.post("/api/v1/profile/matchmaking/join", json={**join, "base_time_ms": 60000}, headers=auth(kid))

    async def the_lobby_read_before():
        return seen

    monkeypatch.setattr(matchmaker, "get_queue_players", the_lobby_read_before)
    taken = client.post(f"/api/v1/profile/matchmaking/accept-ticket/{seen[0]['ticket']}", headers=auth(stranger))
    assert (taken.status_code, taken.json()["detail"]["code"]) == (404, "challenge_gone")


async def test_the_old_accept_by_id_tells_a_stranger_nothing_about_a_hidden_child(client, people, db_session):
    """Review of 39.214a: the user-id paths (kept for clients loaded before) were an oracle - any answer but 404 told a
    stranger walking user ids that this id has an open challenge. A child hidden from the acceptor is challenge_gone on
    them; the friend the child follows still accepts by id. Over the ticket, a rating refusal names no range."""
    kid, _adult, stranger, friend = people
    client.post("/api/v1/profile/matchmaking/join",
                json={"base_time_ms": 180000, "increment_ms": 0, "min_rating": 1000, "max_rating": 1300},
                headers=auth(kid))
    by_id = client.post(f"/api/v1/profile/matchmaking/accept/{kid.id}", headers=auth(stranger))
    assert (by_id.status_code, by_id.json()["detail"]["code"]) == (404, "challenge_gone")

    stranger.blitz_rating = 2000
    await db_session.commit()
    (row,) = client.get("/api/v1/profile/matchmaking/queue", headers=auth(stranger)).json()
    out = client.post(f"/api/v1/profile/matchmaking/accept-ticket/{row['ticket']}", headers=auth(stranger))
    assert out.status_code == 409 and out.json()["detail"]["code"] == "rating_outside_challenge"
    assert "min" not in str(out.json()["detail"].get("params", {}))

    friend_try = client.post(f"/api/v1/profile/matchmaking/accept/{kid.id}", headers=auth(friend))
    assert friend_try.status_code == 200, friend_try.text
