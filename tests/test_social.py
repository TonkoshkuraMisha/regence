# --- FILE: tests/test_social.py ---
"""Players and notifications (task 17.1): search, follows and "friends", invitation challenge (guards of task 36.1: blocks,
kid mode, limits), notification centre."""

from sqlalchemy import select

from src.models.game import Game, GameStatus
from src.models.social import Notification
from src.models.tournament import Tournament
from src.models.user import User
from src.services import head_to_head, notifications
from src.services import tournaments as tournament_service
from src.services.matchmaker import matchmaker
from src.services.player_kinds import archive_player
from tests.test_tournaments import body, play

API = "/api/v1/social"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_search_finds_real_players_only(client, token_user_1, test_user_2, db_session):
    db_session.add_all([archive_player("player_archive"),
                        User(username="player_bot", hashed_password="x", is_bot=True),
                        User(username="Player22", hashed_password="x")])
    await db_session.commit()
    found = client.get(f"{API}/search", params={"q": "PLAY"}, headers=auth(token_user_1)).json()["players"]
    assert [p["username"] for p in found] == ["player2", "Player22"]   # shorter first; excluding self, bots and the archive
    assert found[0]["online"] is False
    assert client.get(f"{API}/search", params={"q": "p"}, headers=auth(token_user_1)).status_code == 422


async def test_search_wildcards_are_plain_letters(client, token_user_1, db_session):
    """Task 39.58 (cold audit 09.12): "_" and "%" in the query used to be LIKE wildcards - "%%" listed every player."""
    db_session.add_all([User(username="ab_cd", hashed_password="x"), User(username="abxcd", hashed_password="x")])
    await db_session.commit()
    names = [p["username"] for p in client.get(f"{API}/search", params={"q": "ab_c"}, headers=auth(token_user_1))
             .json()["players"]]
    assert names == ["ab_cd"]
    assert client.get(f"{API}/search", params={"q": "%%"}, headers=auth(token_user_1)).json()["players"] == []


async def test_follow_unfollow_and_friends(client, token_user_1, token_user_2):
    first = client.post(f"{API}/follow/PLAYER2", headers=auth(token_user_1)).json()
    assert (first["following"], first["followed_by"], first["friends"]) == (True, False, False)
    assert client.post(f"{API}/follow/player2", headers=auth(token_user_1)).status_code == 200   # a repeat is not an error
    client.post(f"{API}/follow/player1", headers=auth(token_user_2))
    assert client.get(f"{API}/relation/player2", headers=auth(token_user_1)).json()["friends"] is True
    following = client.get(f"{API}/following", headers=auth(token_user_1)).json()["players"]
    assert [(p["username"], p["friend"]) for p in following] == [("player2", True)]
    after = client.delete(f"{API}/follow/player2", headers=auth(token_user_1)).json()
    assert after["following"] is False and after["followed_by"] is True
    me = client.post(f"{API}/follow/player1", headers=auth(token_user_1))
    assert me.status_code == 400 and me.json()["detail"]["code"] == "cannot_follow_self"
    assert client.post(f"{API}/follow/nobody", headers=auth(token_user_1)).status_code == 404


def test_head_to_head_fold_counts_each_side_from_the_colour_and_the_result():
    """Task 44.13: the score is the player's, whatever colour; a game without a result or without the player adds nothing."""
    rows = [(1, 2, "1-0", 2), (2, 1, "1-0", 1), (2, 1, "0-1", 3), (1, 2, "1/2-1/2", 1), (1, 3, "0-1", 1),
            (1, 2, "*", 4), (1, 2, None, 1), (4, 5, "1-0", 9), (1, 1, "1-0", 1)]
    assert head_to_head.fold(1, rows) == {2: head_to_head.Score(wins=5, draws=1, losses=1),
                                          3: head_to_head.Score(wins=0, draws=0, losses=1)}
    assert head_to_head.fold(2, rows) == {1: head_to_head.Score(wins=1, draws=1, losses=5)}


async def test_following_shows_my_score_against_each_player(client, token_user_1, test_user_1, test_user_2, db_session):
    """
    Task 44.13 (owner's look 27.12): the Friends page shows one's score against each player one follows - finished games
    between the two only, either colour; a game in progress, a simulation and a game against someone else do not count.
    """
    stranger = User(username="player3", hashed_password="x")
    db_session.add(stranger)
    await db_session.flush()
    me, friend = test_user_1.id, test_user_2.id
    db_session.add_all([
        Game(white_player_id=me, black_player_id=friend, status=GameStatus.COMPLETED, result="1-0"),
        Game(white_player_id=friend, black_player_id=me, status=GameStatus.COMPLETED, result="0-1"),
        Game(white_player_id=friend, black_player_id=me, status=GameStatus.COMPLETED, result="1/2-1/2"),
        Game(white_player_id=friend, black_player_id=me, status=GameStatus.COMPLETED, result="1-0"),
        Game(white_player_id=me, black_player_id=friend, status=GameStatus.IN_PROGRESS),
        Game(white_player_id=me, black_player_id=friend, status=GameStatus.COMPLETED, result="1-0", is_simulation=True),
        Game(white_player_id=me, black_player_id=stranger.id, status=GameStatus.COMPLETED, result="1-0"),
    ])
    await db_session.commit()
    client.post(f"{API}/follow/player2", headers=auth(token_user_1))
    client.post(f"{API}/follow/player3", headers=auth(token_user_1))
    players = {p["username"]: p for p in client.get(f"{API}/following", headers=auth(token_user_1)).json()["players"]}
    assert players["player2"]["score"] == {"wins": 2, "draws": 1, "losses": 1}
    assert players["player3"]["score"] == {"wins": 1, "draws": 0, "losses": 0}
    db_session.add(User(username="player4", hashed_password="x"))
    await db_session.commit()
    client.post(f"{API}/follow/player4", headers=auth(token_user_1))
    players = {p["username"]: p for p in client.get(f"{API}/following", headers=auth(token_user_1)).json()["players"]}
    assert players["player4"]["score"] == {"wins": 0, "draws": 0, "losses": 0}   # never met


async def test_challenge_becomes_a_notification(client, token_user_1, token_user_2, test_user_1):
    invite = await matchmaker.create_private_invite(test_user_1.id, "player1", 1200, 300_000, 2_000, "random", True)
    sent = client.post(f"{API}/challenge/player2", json={"code": invite["code"]}, headers=auth(token_user_1))
    assert sent.status_code == 200 and sent.json()["sent"] is True
    inbox = client.get(f"{API}/notifications", headers=auth(token_user_2)).json()
    assert inbox["unread"] == 1
    note = inbox["items"][0]
    assert note["kind"] == "challenge" and note["payload"]["from"] == "player1" and note["payload"]["code"] == invite["code"]
    assert note["payload"]["base_time_ms"] == 300_000 and note["read"] is False
    read = client.post(f"{API}/notifications/read", json={}, headers=auth(token_user_2)).json()
    assert read["unread"] == 0 and read["items"][0]["read"] is True


async def test_foreign_or_missing_invite_is_rejected(client, token_user_1, token_user_2, test_user_2):
    others = await matchmaker.create_private_invite(test_user_2.id, "player2", 1200)
    foreign = client.post(f"{API}/challenge/player2", json={"code": others["code"]}, headers=auth(token_user_1))
    assert foreign.status_code == 404 and foreign.json()["detail"]["code"] == "invite_invalid"
    assert client.post(f"{API}/challenge/player2", json={"code": "zzzzzzzz"}, headers=auth(token_user_1)).status_code == 404
    self_call = client.post(f"{API}/challenge/player1", json={"code": "zzzzzzzz"}, headers=auth(token_user_1))
    assert self_call.json()["detail"]["code"] == "cannot_challenge_self"


async def test_notifications_are_private_and_marked_selectively(client, token_user_1, test_user_1, test_user_2,
                                                                db_session):
    first = await notifications.record(db_session, test_user_1.id, "rematch", {"from": "x", "game_id": 1},
                                       actor_id=test_user_2.id)
    await notifications.record(db_session, test_user_1.id, "rematch", {"from": "y", "game_id": 2},
                               actor_id=test_user_2.id)
    read = client.post(f"{API}/notifications/read", json={"ids": [first["id"]]}, headers=auth(token_user_1)).json()
    assert read["unread"] == 1
    assert [n["payload"]["from"] for n in read["items"]] == ["y", "x"]   # newest first


async def test_new_tournament_round_notifies_the_player(client, token_user_1, test_user_1, db_session):
    t = client.post("/api/v1/tournaments", headers=auth(token_user_1), json=body()).json()
    # Play the first round: the bot's and the player's games - the round is closed, the second opened with the player's game.
    tournament = await db_session.get(Tournament, t["id"])
    for game in [g for g in await tournament_service.games_of(db_session, t["id"]) if g.round == 1]:
        await tournament_service.record_result(db_session, tournament, game, "1-0")
    rows = (await db_session.execute(select(Notification).where(Notification.user_id == test_user_1.id))).scalars().all()
    assert [(n.kind, n.payload["round"]) for n in rows] == [("tournament_round", 2)]
    await play(db_session, t["id"], lambda g: "1/2-1/2")
    rows = (await db_session.execute(select(Notification).where(Notification.user_id == test_user_1.id))).scalars().all()
    assert [n.payload["round"] for n in rows] == [2, 3]


async def _invite(user):
    return (await matchmaker.create_private_invite(user.id, user.username, 1200, 300_000, 2_000, "random", True))["code"]


async def test_a_block_either_way_closes_challenges_without_telling_which(client, token_user_1, token_user_2, test_user_1,
                                                                          test_user_2, db_session):
    """
    Task 36.1: a blocked player cannot reach the blocker with invitations, nor the blocker the blocked one. The blocked
    one gets challenge_closed, which does not reveal the block; the blocker is told it was their own block (46.8).
    """
    from src.models.social import Block

    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()
    refused = client.post(f"{API}/challenge/player2", json={"code": await _invite(test_user_1)}, headers=auth(token_user_1))
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "challenge_closed"
    reverse = client.post(f"{API}/challenge/player1", json={"code": await _invite(test_user_2)},
                          headers=auth(token_user_2))
    assert reverse.status_code == 403 and reverse.json()["detail"]["code"] == "contact_you_blocked"


async def test_a_child_is_challenged_only_by_players_the_child_follows(client, token_user_1, token_user_2, test_user_1,
                                                                       test_user_2, db_session):
    """Task 36.1, decision 9.1: a stranger cannot reach a child (kid mode) through invitations."""
    test_user_2.kid_mode = True
    await db_session.commit()
    stranger = client.post(f"{API}/challenge/player2", json={"code": await _invite(test_user_1)}, headers=auth(token_user_1))
    # The child is unknown to a stranger (owner decision 08.12.2026, task 44.5), not just closed.
    assert stranger.status_code == 404 and stranger.json()["detail"]["code"] == "user_not_found"
    client.post(f"{API}/follow/player1", headers=auth(token_user_2))   # the child follows player1 (a friend, a coach)
    friend = client.post(f"{API}/challenge/player2", json={"code": await _invite(test_user_1)}, headers=auth(token_user_1))
    assert friend.status_code == 200


async def test_challenges_to_one_player_are_limited(client, token_user_1, test_user_1, test_user_2):
    """Task 36.1: invitation spam to one player stops after CHALLENGES_PER_TARGET in its window."""
    from src.services.direct_challenge import CHALLENGES_PER_TARGET

    code = await _invite(test_user_1)
    for _ in range(CHALLENGES_PER_TARGET):
        assert client.post(f"{API}/challenge/player2", json={"code": code}, headers=auth(token_user_1)).status_code == 200
    spam = client.post(f"{API}/challenge/player2", json={"code": code}, headers=auth(token_user_1))
    assert spam.status_code == 429 and spam.json()["detail"]["code"] == "too_many_challenges"


async def test_a_child_is_found_only_by_players_the_child_follows(client, token_user_1, token_user_2, test_user_2,
                                                                  db_session):
    """Task 36.2, decision 9.1: a stranger cannot look a child up in the player search."""
    test_user_2.kid_mode = True
    await db_session.commit()
    stranger = client.get(f"{API}/search", params={"q": "player2"}, headers=auth(token_user_1)).json()["players"]
    assert stranger == []
    client.post(f"{API}/follow/player1", headers=auth(token_user_2))
    chosen = client.get(f"{API}/search", params={"q": "player2"}, headers=auth(token_user_1)).json()["players"]
    assert [p["username"] for p in chosen] == ["player2"]


def test_the_relation_tells_whom_i_blocked_and_never_who_blocked_me(client, test_user_1, test_user_2, token_user_1,
                                                                       token_user_2):
    """Task 46.8: the profile offers block / unblock from the relation; the blocked side learns nothing."""
    me, them = auth(token_user_1), auth(token_user_2)
    assert client.get(f"{API}/relation/player2", headers=me).json()["blocked"] is False
    assert client.post("/api/v1/messages/block/player2", headers=me).status_code == 200
    assert client.get(f"{API}/relation/player2", headers=me).json()["blocked"] is True
    assert client.get(f"{API}/relation/player1", headers=them).json()["blocked"] is False   # the other side: nothing
    assert client.delete("/api/v1/messages/block/player2", headers=me).status_code == 200
    assert client.get(f"{API}/relation/player2", headers=me).json()["blocked"] is False
