"""
Simultaneous exhibitions (task 17.2, src/services/simuls.py): a host opens a simul, players join and leave while it is
open, the start creates one board per player with the host's colour and no deadline, the boards are played through the
correspondence routes, and the simul is finished with the host's score when its last board ends. Refusals: boards out of
range, a second simul, joining one's own, a full simul, a start without players or by someone else, a closed stage.
"""

import datetime as dt

from sqlalchemy import select

from src.core.security import create_user_token
from src.models.correspondence import CorrespondenceGame, Simul
from src.models.social import Notification
from src.models.user import User
from src.services import correspondence

API = "/api/v1/simuls"
CORR = "/api/v1/correspondence"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _third(db_session) -> str:
    user = User(username="player3", hashed_password="x")
    db_session.add(user)
    await db_session.commit()
    return create_user_token(user)


async def test_a_simul_from_open_to_finished(client, token_user_1, token_user_2, db_session):
    third = await _third(db_session)
    simul = client.post(API, json={"boards": 2, "color": "white"}, headers=_auth(token_user_1)).json()
    assert simul["status"] == "open" and simul["is_host"] and simul["max_boards"] == 2
    assert client.post(f"{API}/{simul['id']}/join", headers=_auth(token_user_2)).json()["joined"]
    joined = client.post(f"{API}/{simul['id']}/join", headers=_auth(third)).json()
    assert joined["players"] == 2 and sorted(joined["entrants"]) == ["player2", "player3"]
    listed = client.get(API, headers=_auth(token_user_2)).json()["simuls"]
    assert [s["id"] for s in listed] == [simul["id"]] and listed[0]["joined"]

    started = client.post(f"{API}/{simul['id']}/start", headers=_auth(token_user_1)).json()
    assert started["status"] == "running" and len(started["boards"]) == 2
    assert {b["opponent"] for b in started["boards"]} == {"player2", "player3"}
    assert all(b["turn"] == "white" for b in started["boards"])  # the host moves first on every board
    assert (await db_session.scalar(select(Notification.id).where(Notification.kind == "simul_started"))) is not None
    rows = (await db_session.execute(select(CorrespondenceGame))).scalars().all()
    assert all(row.days_per_move is None and row.turn_deadline is None for row in rows)
    # Simul boards are not in the correspondence lists, and the deadline task leaves them alone.
    assert client.get(CORR, headers=_auth(token_user_1)).json()["active"] == []
    far = dt.datetime.now(dt.UTC) + dt.timedelta(days=365)
    assert await correspondence.expire_overdue(db_session, far) == 0

    # The player's own board, played through the correspondence routes.
    mine = client.get(f"{API}/{simul['id']}", headers=_auth(token_user_2)).json()["my_game_id"]
    other = next(b["game_id"] for b in started["boards"] if b["game_id"] != mine)
    moved = client.post(f"{CORR}/games/{mine}/move", json={"move": "e2e4", "ply": 0}, headers=_auth(token_user_1))
    assert moved.status_code == 200 and moved.json()["simul_id"] == simul["id"] and moved.json()["turn_deadline"] is None
    client.post(f"{CORR}/games/{mine}/resign", headers=_auth(token_user_2))
    assert client.get(f"{API}/{simul['id']}", headers=_auth(token_user_1)).json()["status"] == "running"
    client.post(f"{CORR}/games/{other}/draw", headers=_auth(third))
    client.post(f"{CORR}/games/{other}/draw", headers=_auth(token_user_1))

    done = client.get(f"{API}/{simul['id']}", headers=_auth(token_user_1)).json()
    assert done["status"] == "finished" and done["score"] == 1.5 and done["finished_boards"] == 2
    assert (await db_session.get(Simul, simul["id"])).finished_at is not None
    archived = (await db_session.execute(select(CorrespondenceGame.game_id))).scalars().all()
    assert all(archived)


async def test_simul_refusals(client, token_user_1, token_user_2, db_session):
    def code(response):
        return response.json()["detail"]["code"]

    assert code(client.post(API, json={"boards": 1}, headers=_auth(token_user_1))) == "simul_boards_invalid"
    simul = client.post(API, json={"boards": 2}, headers=_auth(token_user_1)).json()
    assert code(client.post(API, json={"boards": 3}, headers=_auth(token_user_1))) == "simul_limit"
    assert code(client.post(f"{API}/{simul['id']}/join", headers=_auth(token_user_1))) == "own_simul"
    assert code(client.post(f"{API}/{simul['id']}/start", headers=_auth(token_user_1))) == "simul_empty"
    client.post(f"{API}/{simul['id']}/join", headers=_auth(token_user_2))
    assert code(client.post(f"{API}/{simul['id']}/start", headers=_auth(token_user_2))) == "simul_host_only"
    left = client.delete(f"{API}/{simul['id']}/join", headers=_auth(token_user_2)).json()
    assert left["players"] == 0

    small = client.post(API, json={"boards": 2}, headers=_auth(token_user_2)).json()
    third = await _third(db_session)
    client.post(f"{API}/{small['id']}/join", headers=_auth(token_user_1))
    client.post(f"{API}/{small['id']}/join", headers=_auth(third))
    fourth = User(username="player4", hashed_password="x")
    db_session.add(fourth)
    await db_session.commit()
    assert code(client.post(f"{API}/{small['id']}/join", headers=_auth(create_user_token(fourth)))) == "simul_full"
    client.post(f"{API}/{small['id']}/start", headers=_auth(token_user_2))
    assert code(client.post(f"{API}/{small['id']}/join", headers=_auth(token_user_1))) == "simul_not_open"
    assert code(client.delete(f"{API}/{small['id']}", headers=_auth(token_user_2))) == "simul_not_open"

    assert client.delete(f"{API}/{simul['id']}", headers=_auth(token_user_1)).status_code == 204
    assert client.get(f"{API}/{simul['id']}", headers=_auth(token_user_1)).status_code == 404
