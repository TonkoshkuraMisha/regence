# --- FILE: tests/test_learn_progress.py ---
"""School lesson progress (task 14.1): only grows, best exam result, other players' progress is not visible."""

from datetime import datetime

import pytest

API = "/api/v1/learn/progress"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def put(client, token, lesson="tactics-fork", **body):
    payload = {"step": 0, "steps_total": 8, **body}
    return client.put(f"{API}/{lesson}", headers=auth(token), json=payload)


def test_progress_round_trip(client, token_user_1):
    assert client.get(API, headers=auth(token_user_1)).json() == []

    saved = put(client, token_user_1, step=3)
    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "lesson_id": "tactics-fork", "step": 3, "steps_total": 8, "completed": False,
        "exam_score": None, "exam_total": None, "completed_at": None,
    }
    assert [p["lesson_id"] for p in client.get(API, headers=auth(token_user_1)).json()] == ["tactics-fork"]


def test_step_never_goes_back_and_completion_sticks(client, token_user_1):
    put(client, token_user_1, step=6, completed=True, exam_score=2, exam_total=3)
    again = put(client, token_user_1, step=1).json()  # replaying from the start
    assert again["step"] == 6 and again["completed"] is True and again["exam_score"] == 2


def test_the_first_completion_time_is_kept_and_listed(client, token_user_1):
    # The chess basics certificate is dated by it (task 53.8): replaying a completed lesson does not move it.
    assert put(client, token_user_1, step=2).json()["completed_at"] is None
    first = put(client, token_user_1, step=7, completed=True).json()["completed_at"]
    assert first is not None and datetime.fromisoformat(first).tzinfo is not None
    assert put(client, token_user_1, step=7, completed=True).json()["completed_at"] == first
    listed = client.get(API, headers=auth(token_user_1)).json()
    assert [(row["lesson_id"], row["completed_at"]) for row in listed] == [("tactics-fork", first)]


def test_best_exam_score_is_kept_until_the_exam_changes(client, token_user_1):
    put(client, token_user_1, step=7, completed=True, exam_score=3, exam_total=3)
    assert put(client, token_user_1, step=7, exam_score=1, exam_total=3).json()["exam_score"] == 3
    # The exam was rewritten (now 4 questions): the old result does not apply to it.
    changed = put(client, token_user_1, step=7, exam_score=1, exam_total=4).json()
    assert (changed["exam_score"], changed["exam_total"]) == (1, 4)


def test_shorter_lesson_clamps_the_step(client, token_user_1):
    put(client, token_user_1, step=7, steps_total=8)
    assert put(client, token_user_1, step=2, steps_total=5).json()["step"] == 4


def test_progress_is_per_player(client, token_user_1, token_user_2):
    put(client, token_user_1, step=5)
    assert client.get(API, headers=auth(token_user_2)).json() == []
    assert put(client, token_user_2, step=1).json()["step"] == 1


def test_requires_login(client):
    assert client.get(API).status_code == 401
    assert client.put(f"{API}/tactics-fork", json={"step": 0, "steps_total": 8}).status_code == 401


@pytest.mark.parametrize("lesson, body", [
    ("Bad_ID", {}),  # not a slug
    ("x", {}),  # too short
    ("tactics-fork", {"step": 8}),  # step beyond the lesson
    ("tactics-fork", {"exam_score": 2}),  # score without a question count
    ("tactics-fork", {"exam_score": 4, "exam_total": 3}),  # more than the number of questions
    ("tactics-fork", {"steps_total": 500}),
])
def test_validation(client, token_user_1, lesson, body):
    assert put(client, token_user_1, lesson=lesson, **body).status_code == 422


def test_progress_records_are_capped(client, token_user_1, monkeypatch):
    from src.api import learn

    monkeypatch.setattr(learn, "MAX_LESSON_RECORDS", 2)
    assert put(client, token_user_1, lesson="lesson-one").status_code == 200
    assert put(client, token_user_1, lesson="lesson-two").status_code == 200
    over = put(client, token_user_1, lesson="lesson-three")
    assert over.status_code == 409 and over.json()["detail"]["code"] == "lesson_progress_limit"
    # Already started lessons are still saved.
    assert put(client, token_user_1, lesson="lesson-one", step=3).status_code == 200
