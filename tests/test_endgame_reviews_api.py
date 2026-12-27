"""
The review schedule of the endgame trainer over HTTP (task 53.2): POST /learn/endgame-reviews/{exercise_id} records a
finished attempt, GET /learn/endgame-reviews lists the player's schedule (src/services/endgame_reviews.py). The server's
clock is substituted, so the tests walk the days.
"""

import datetime as dt

import pytest

from src.services import endgame_reviews

API = "/api/v1/learn/endgame-reviews"
START = dt.datetime(2026, 12, 25, 18, 0, tzinfo=dt.UTC)


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def at(n: int) -> str:
    """The moment n days after START, as the server writes it."""
    return (START + dt.timedelta(days=n)).isoformat()


@pytest.fixture
def clock(monkeypatch):
    now = {"at": START}
    monkeypatch.setattr(endgame_reviews, "_now", lambda: now["at"])
    return now


def attempt(client, token, exercise="kq_center", solved=True):
    return client.post(f"{API}/{exercise}", headers=auth(token), json={"solved": solved})


def schedule(client, token) -> dict:
    return client.get(API, headers=auth(token)).json()


def test_a_finished_attempt_puts_the_exercise_on_the_schedule(client, token_user_1, clock):
    assert schedule(client, token_user_1) == {"items": [], "due": 0, "next_due_at": None}
    saved = attempt(client, token_user_1)
    assert saved.status_code == 200, saved.text
    item = {"exercise_id": "kq_center", "due_at": at(1), "interval_days": 1, "due": False}
    assert saved.json() == item
    assert schedule(client, token_user_1) == {"items": [item], "due": 0, "next_due_at": at(1)}


def test_the_server_clock_decides_what_is_due_day_by_day(client, token_user_1, clock):
    attempt(client, token_user_1, "lucena")
    attempt(client, token_user_1, "philidor", solved=False)
    clock["at"] = START + dt.timedelta(days=1) - dt.timedelta(minutes=1)      # a minute before: nothing is due
    assert schedule(client, token_user_1)["due"] == 0
    clock["at"] = START + dt.timedelta(days=1)                                 # day 1: both
    listed = schedule(client, token_user_1)
    assert (listed["due"], listed["next_due_at"]) == (2, None)
    assert attempt(client, token_user_1, "lucena").json() == {
        "exercise_id": "lucena", "due_at": at(8), "interval_days": 7, "due": False}
    clock["at"] = START + dt.timedelta(days=8)                                 # day 8: lucena again, philidor still
    listed = schedule(client, token_user_1)
    assert [(item["exercise_id"], item["due"]) for item in listed["items"]] == [("philidor", True), ("lucena", True)]
    assert attempt(client, token_user_1, "lucena").json()["interval_days"] == 30


def test_a_miss_brings_it_back_the_next_day_and_an_early_solve_changes_nothing(client, token_user_1, clock):
    attempt(client, token_user_1)
    clock["at"] = START + dt.timedelta(days=1)
    assert attempt(client, token_user_1).json()["interval_days"] == 7          # solved on time: a week
    assert attempt(client, token_user_1).json()["due_at"] == at(8)             # again at once: the week stays
    missed = attempt(client, token_user_1, solved=False).json()
    assert (missed["due_at"], missed["interval_days"]) == (at(2), 1)


def test_the_schedule_is_the_players_own(client, token_user_1, token_user_2, clock):
    attempt(client, token_user_1)
    assert schedule(client, token_user_2)["items"] == []


def test_signed_out_requests_and_malformed_ones_are_refused(client, token_user_1):
    assert client.get(API).status_code == 401
    assert client.post(f"{API}/kq_center", json={"solved": True}).status_code == 401
    assert attempt(client, token_user_1, "Kq-Center").status_code == 422
    assert client.post(f"{API}/kq_center", headers=auth(token_user_1), json={}).status_code == 422


def test_a_ceiling_of_exercises_a_player(client, token_user_1, clock, monkeypatch):
    monkeypatch.setattr(endgame_reviews, "MAX_REVIEWS", 2)
    attempt(client, token_user_1, "kq_center")
    attempt(client, token_user_1, "kr_edge")
    over = attempt(client, token_user_1, "lucena")
    assert over.status_code == 409
    assert (over.json()["detail"]["code"], over.json()["detail"]["params"]) == ("endgame_review_limit", {"max": 2})
    assert attempt(client, token_user_1, "kq_center").status_code == 200       # one already on it still moves
