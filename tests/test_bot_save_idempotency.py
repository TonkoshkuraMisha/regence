# --- FILE: tests/test_bot_save_idempotency.py ---
"""
Task 41.44: a bot game save carries the client's save id, so a repeat of a save whose answer was lost gets the game
already written - one game in the archive, and a tournament or ladder repeat is not refused for its closed session.
The id of another account's game is refused (409 save_id_taken). Two copies at once - tests/integration/test_bot_save_races.py.
"""

from sqlalchemy import func, select

from src.models.game import Game
from tests.test_tournament_play import SAVE, auth, create, my_game, save_body, start

FOOLS_MATE = ["f2f3", "e7e5", "g2g4", "d8h4"]


def plain_save(save_id: str | None) -> dict:
    body = {"bot_id": "morphy", "player_color": "black", "result": "0-1", "moves_uci": FOOLS_MATE}
    return {**body, "save_id": save_id} if save_id else body


async def _games_with(db_session, save_id: str) -> int:
    return await db_session.scalar(select(func.count()).select_from(Game).where(Game.client_save_id == save_id))


async def test_a_repeated_save_returns_the_game_already_written(client, token_user_1, db_session):
    first = client.post(SAVE, headers=auth(token_user_1), json=plain_save("save-0001-a"))
    again = client.post(SAVE, headers=auth(token_user_1), json=plain_save("save-0001-a"))
    assert first.status_code == again.status_code == 200, again.text
    assert again.json()["game_id"] == first.json()["game_id"] and again.json()["result"] == "0-1"
    assert await _games_with(db_session, "save-0001-a") == 1


async def test_saves_without_an_id_stay_as_before(client, token_user_1, db_session):
    one = client.post(SAVE, headers=auth(token_user_1), json=plain_save(None)).json()
    two = client.post(SAVE, headers=auth(token_user_1), json=plain_save(None)).json()
    assert one["game_id"] != two["game_id"]


def test_another_accounts_save_id_is_refused(client, token_user_1, token_user_2):
    assert client.post(SAVE, headers=auth(token_user_1), json=plain_save("save-0002-b")).status_code == 200
    stolen = client.post(SAVE, headers=auth(token_user_2), json=plain_save("save-0002-b"))
    assert stolen.status_code == 409 and stolen.json()["detail"]["code"] == "save_id_taken"


def test_a_repeated_tournament_save_is_not_refused_for_its_closed_session(client, token_user_1):
    # Before 41.44 the repeat met tournament_game_not_started (the session is cleared by the first save): the player was
    # told "not saved" although the result was recorded.
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game, "report")
    body = save_body(game, color, opponent, save_id="save-0003-tournament")
    first = client.post(SAVE, headers=auth(token_user_1), json=body)
    again = client.post(SAVE, headers=auth(token_user_1), json=body)
    assert first.status_code == again.status_code == 200, again.text
    assert again.json()["game_id"] == first.json()["game_id"]
    assert again.json()["tournament_id"] == t["id"]
    assert again.json()["rating_delta"] == first.json()["rating_delta"]


def test_a_tournament_save_that_failed_midway_is_completed_by_its_repeat(client, token_user_1, monkeypatch):
    # Review of 41.44: the game used to be committed before the tournament result; a failure between them and then a repeat
    # found the game and said "saved" while the result and the rating were never recorded.
    from src.services import tournaments

    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game, "report")
    body = save_body(game, color, opponent, save_id="save-0004-midway")
    real_record = tournaments.record_result
    calls = []

    async def failing_once(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the process died between the game and the result")
        return await real_record(*args, **kwargs)

    monkeypatch.setattr(tournaments, "record_result", failing_once)
    try:
        failed = client.post(SAVE, headers=auth(token_user_1), json=body).status_code
    except RuntimeError:
        failed = 500
    assert failed == 500 and len(calls) == 1
    again = client.post(SAVE, headers=auth(token_user_1), json=body)
    assert again.status_code == 200, again.text
    assert again.json()["tournament_id"] == t["id"] and again.json()["rating_delta"] is not None
    state = client.get(f"/api/v1/tournaments/{t['id']}", headers=auth(token_user_1)).json()
    recorded = next(g for g in state["games"] if g["id"] == game["id"])
    assert recorded["result"] is not None and recorded["game_id"] == again.json()["game_id"]
