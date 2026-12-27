"""
The arena page beside the table (task 48.34), through the client's real requests:
- GET /arenas/{id}/boards - the leaders' games in progress, best first, at most TOP_BOARDS, each with its live position,
  last move, side to move and clocks; a game with a child the viewer may not see or a player the viewer blocked is not
  on the viewer's boards (the rules of watching a game);
- GET /arenas/{id}/players/{name} - a player's games here, oldest first, with the opponent, colour, outcome and points;
  a hidden child as the opponent is masked, as the player is no one to ask about.
The pure ordering rule (rank_boards) and the outcome rule are tested apart.
"""

from datetime import UTC, datetime, timedelta

from src.core.security import create_user_token
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.social import Block
from src.models.user import User
from src.services import arena, arena_live
from src.services.arena_live import LiveGame
from src.services.game_state import state_manager

API = "/api/v1/arenas"


def auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_user_token(user)}"}


async def _running(db_session) -> Arena:
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                 ends_at=now + timedelta(minutes=55))
    db_session.add(item)
    await db_session.commit()
    return item


async def _people(db_session, item: Arena, count: int, prefix: str = "lv") -> list[User]:
    users = [User(username=f"{prefix}{i}", hashed_password="pw", blitz_rating=1500 + 10 * i) for i in range(count)]
    db_session.add_all(users)
    await db_session.commit()
    for user in users:
        await arena.join(db_session, item, user)
    return users


async def _pair(db_session, item: Arena, first: User, second: User) -> int:
    """Both press "Play" in the arena: its own pairing starts a live game (state in Redis); the game id."""
    assert await arena.ready(db_session, item, first, partners={second.id}) == {"waiting": True}
    answer = await arena.ready(db_session, item, second, partners={first.id})
    return int(answer["game_id"])


async def _score(db_session, item: Arena, user: User, score: int) -> None:
    player = (await db_session.execute(ArenaPlayer.__table__.select().where(
        ArenaPlayer.arena_id == item.id, ArenaPlayer.user_id == user.id))).first()
    assert player is not None
    await db_session.execute(ArenaPlayer.__table__.update().where(
        ArenaPlayer.arena_id == item.id, ArenaPlayer.user_id == user.id).values(score=score))
    await db_session.commit()


def test_the_leaders_game_comes_first():
    games = [LiveGame(10, 1, 2), LiveGame(11, 3, 4), LiveGame(12, 5, 6), LiveGame(13, 7, 8)]
    scores = {1: 4, 2: 4, 3: 9, 4: 0, 5: 6, 6: 6, 7: 6, 8: 6}
    # The best player first (9), then the higher pair among equal bests (6+6 twice: the older game first), at most 3.
    assert [g.game_id for g in arena_live.rank_boards(games, scores)] == [11, 12, 13]
    assert [g.game_id for g in arena_live.rank_boards(games, scores, limit=10)] == [11, 12, 13, 10]
    assert arena_live.rank_boards([], scores) == []
    assert [g.game_id for g in arena_live.rank_boards(games[:1], {})] == [10]    # no score yet counts 0


def test_a_result_seen_by_each_side():
    assert (arena_live.outcome_for("1-0", True), arena_live.outcome_for("1-0", False)) == ("win", "loss")
    assert (arena_live.outcome_for("0-1", True), arena_live.outcome_for("0-1", False)) == ("loss", "win")
    assert arena_live.outcome_for("1/2-1/2", True) == "draw"
    assert arena_live.outcome_for(None, True) is None


async def test_the_top_boards_are_the_leaders_live_games(client, db_session, no_celery_publish):
    item = await _running(db_session)
    p = await _people(db_session, item, 9)
    games = [await _pair(db_session, item, p[i], p[i + 1]) for i in (0, 2, 4, 6)]
    for user, score in zip(p[:8], (2, 0, 9, 1, 5, 5, 3, 3), strict=True):
        await _score(db_session, item, user, score)
    # The game between p0 and p1 has two moves: the board shows the latest and the side to move.
    state = await state_manager.get_game_state(games[0])
    done = await state_manager.process_atomic_move(game_id=games[0], user_id=int(state["white_id"]), command_id="m1",
                                                   move_str="e2e4", expected_version=int(state["state_version"]))
    assert done["status"] == "success"
    state = await state_manager.get_game_state(games[0])
    done = await state_manager.process_atomic_move(game_id=games[0], user_id=int(state["black_id"]), command_id="m2",
                                                   move_str="c7c5", expected_version=int(state["state_version"]))
    assert done["status"] == "success"

    answer = client.get(f"{API}/{item.id}/boards", headers=auth(p[8]))
    assert answer.status_code == 200, answer.text
    boards = answer.json()["boards"]
    assert [b["game_id"] for b in boards] == [games[1], games[2], games[3]]      # 9 first, then 5+5, then 3+3
    assert len(boards) == arena_live.TOP_BOARDS
    first = boards[0]
    assert {first["white"]["username"], first["black"]["username"]} == {"lv2", "lv3"}
    assert first["white"]["time_ms"] > 0 and first["black"]["time_ms"] > 0
    assert first["turn"] == "white" and first["last_move"] is None
    # A guest sees the same boards; the moved game shows its move once it is among the top boards.
    for user in p[2:8]:
        await _score(db_session, item, user, 0)
    moved = next(b for b in client.get(f"{API}/{item.id}/boards").json()["boards"] if b["game_id"] == games[0])
    assert (moved["last_move"], moved["turn"]) == ("c7c5", "white")      # the latest move, white to move
    assert moved["fen"].split(" ")[1] == "w" and moved["state_version"] >= 2
    assert client.get(f"{API}/999999/boards").status_code == 404


async def test_a_hidden_child_or_a_blocked_player_takes_a_game_off_the_boards(client, db_session, no_celery_publish):
    item = await _running(db_session)
    p = await _people(db_session, item, 5, prefix="hk")
    kid_game = await _pair(db_session, item, p[0], p[1])
    blocked_game = await _pair(db_session, item, p[2], p[3])
    p[0].kid_mode = True
    db_session.add(Block(blocker_id=p[3].id, blocked_id=p[4].id))
    await db_session.commit()

    seen = [b["game_id"] for b in client.get(f"{API}/{item.id}/boards", headers=auth(p[4])).json()["boards"]]
    assert seen == []                                     # the child is hidden from p4, and p3 blocked p4
    guest = [b["game_id"] for b in client.get(f"{API}/{item.id}/boards").json()["boards"]]
    assert guest == [blocked_game]                        # a guest sees no child; the block is not theirs
    own = [b["game_id"] for b in client.get(f"{API}/{item.id}/boards", headers=auth(p[0])).json()["boards"]]
    assert set(own) == {kid_game, blocked_game}           # the child sees their own game


async def _finished(db_session, item: Arena, white: User, black: User, result: str | None, points: tuple, *,
                    berserk: bool = False) -> int:
    game = Game(white_player_id=white.id, black_player_id=black.id,
                status=GameStatus.COMPLETED if result else GameStatus.IN_PROGRESS, result=result)
    db_session.add(game)
    await db_session.flush()
    db_session.add(ArenaGame(arena_id=item.id, game_id=game.id, white_id=white.id, black_id=black.id, result=result,
                             white_points=points[0], black_points=points[1], white_berserk=berserk))
    await db_session.commit()
    return game.id


async def test_a_players_games_with_their_opponents(client, db_session):
    item = await _running(db_session)
    me, rival, kid, viewer = await _people(db_session, item, 4, prefix="pg")
    first = await _finished(db_session, item, me, rival, "1-0", (2, 0), berserk=True)
    second = await _finished(db_session, item, kid, me, "1/2-1/2", (1, 1))
    third = await _finished(db_session, item, rival, me, None, (None, None))
    kid.kid_mode = True
    await db_session.commit()

    answer = client.get(f"{API}/{item.id}/players/PG0", headers=auth(viewer))   # the name in any case
    assert answer.status_code == 200, answer.text
    card = answer.json()
    assert card["username"] == "pg0"
    assert [(g["game_id"], g["color"], g["outcome"], g["points"], g["berserk"]) for g in card["games"]] == [
        (first, "white", "win", 2, True), (second, "black", "draw", 1, False), (third, "black", None, None, False)]
    assert card["games"][0]["opponent"] == {"username": "pg1", "rating": 1510, "bot": False}
    # The child opponent is masked for a stranger: no name, no rating.
    assert card["games"][1]["opponent"]["username"] is None and card["games"][1]["opponent"]["rating"] is None
    assert card["games"][1]["opponent"]["hidden"] is True
    # The child themselves is no one to ask about for a stranger or a guest; the child sees their own card.
    assert client.get(f"{API}/{item.id}/players/pg2", headers=auth(viewer)).status_code == 404
    assert client.get(f"{API}/{item.id}/players/pg2").status_code == 404
    assert client.get(f"{API}/{item.id}/players/pg2", headers=auth(kid)).status_code == 200
    # Nobody of that name plays here.
    missing = client.get(f"{API}/{item.id}/players/nobody_here", headers=auth(viewer))
    assert (missing.status_code, missing.json()["detail"]["code"]) == (404, "arena_player_not_found")
    assert client.get(f"{API}/{item.id}/players/pg3").json()["games"] == []


class _Clock:
    """The game clock the test moves by hand (state_manager.clock, ADR-002)."""

    def __init__(self, now_ms: int):
        self.now = now_ms

    def now_ms(self) -> int:
        return self.now


async def test_the_clock_of_the_side_to_move_runs_and_the_other_stands(client, db_session, no_celery_publish,
                                                                         monkeypatch):
    clock = _Clock(1_800_000_000_000)
    monkeypatch.setattr(state_manager, "clock", clock)
    item = await _running(db_session)
    p = await _people(db_session, item, 2, prefix="ck")
    game = await _pair(db_session, item, p[0], p[1])
    for command, move in (("m1", "e2e4"), ("m2", "e7e5")):
        state = await state_manager.get_game_state(game)
        mover = int(state["white_id"] if move == "e2e4" else state["black_id"])
        clock.now += 1_000
        done = await state_manager.process_atomic_move(game_id=game, user_id=mover, command_id=command, move_str=move,
                                                       expected_version=int(state["state_version"]))
        assert done["status"] == "success"

    def board() -> dict:
        return client.get(f"{API}/{item.id}/boards").json()["boards"][0]

    before = board()
    assert before["turn"] == "white"
    clock.now += 7_000                                     # white thinks for 7 s
    after = board()
    assert after["white"]["time_ms"] == before["white"]["time_ms"] - 7_000
    assert after["black"]["time_ms"] == before["black"]["time_ms"]
    clock.now += 10 * 60_000                               # far past the flag: never below zero
    assert board()["white"]["time_ms"] == 0


async def test_a_game_already_over_in_redis_gives_its_place_to_the_next(client, db_session, no_celery_publish):
    item = await _running(db_session)
    p = await _people(db_session, item, 4, prefix="ov")
    over = await _pair(db_session, item, p[0], p[1])
    gone = await _pair(db_session, item, p[2], p[3])
    for user, score in zip(p, (9, 9, 1, 1), strict=True):
        await _score(db_session, item, user, score)
    assert [b["game_id"] for b in client.get(f"{API}/{item.id}/boards").json()["boards"]] == [over, gone]

    # The leaders' game has just ended in Redis while its arena row is not written yet: it is not shown as live.
    await state_manager.redis.hset(f"game:{over}:state", mapping={"status": "completed"})
    assert [b["game_id"] for b in client.get(f"{API}/{item.id}/boards").json()["boards"]] == [gone]
    # A game whose state is gone from Redis is not shown either (recover=False: no database work in a poll).
    await state_manager.redis.delete(f"game:{gone}:state")
    assert client.get(f"{API}/{item.id}/boards").json()["boards"] == []
