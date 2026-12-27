# --- FILE: tests/test_mate_course.py ---
"""Mating-pattern course (task 14.6): order, 10 problems of rising difficulty, unrated problems, checking."""

import random

import pytest
from sqlalchemy import delete, select

from src.models.puzzle import Puzzle, PuzzleTheme
from src.services import mate_course
from src.services.puzzle_import import import_rows
from src.services.themes import THEMES_BY_CODE

API = "/api/v1/puzzles/course/mates"


def _row(puzzle_id: str, rating: int, tags: str = "mateIn2 backRankMate") -> dict:
    return {"PuzzleId": puzzle_id, "FEN": "4r1k1/5ppp/8/8/8/8/3R1PPP/3R2K1 b - - 0 1", "Moves": "e8e2 d2d8 e2e8 d8e8",
            "Rating": str(rating), "RatingDeviation": "75", "Popularity": "96", "NbPlays": "1000", "Themes": tags}


@pytest.fixture
async def back_rank(db_session):
    # 19 problems of one pattern: ratings 1000, 1100, ..., 2800, in mixed order.
    rows = [_row(f"BR{i}", 1000 + 100 * i) for i in range(19)]
    random.Random(1).shuffle(rows)
    await import_rows(db_session, rows)


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_course_is_twenty_constructions_of_section_f():
    assert len(mate_course.COURSE) == 20 == len(set(mate_course.COURSE))
    assert all(THEMES_BY_CODE[code].section == "F" for code in mate_course.COURSE)
    assert mate_course.COURSE[0] == "back_rank_mate"


async def test_ten_tasks_from_easiest_to_hardest(db_session, back_rank):
    ids = await mate_course.task_ids(db_session, "back_rank_mate")
    assert len(ids) == mate_course.TASKS
    ratings = [(await db_session.get(Puzzle, pid)).rating for pid in ids]
    assert ratings == sorted(ratings) and ratings[0] == 1000 and ratings[-1] == 2800
    assert await mate_course.task_ids(db_session, "smothered_mate") == []


async def test_overview_counts_available_tasks(client, token_user_1, back_rank):
    body = client.get(API, headers=_auth(token_user_1)).json()
    assert body["tasks"] == 10 and body["exam_size"] == 10
    counts = {c["code"]: c["available"] for c in body["constructions"]}
    assert counts["back_rank_mate"] == 10 and counts["smothered_mate"] == 0
    assert [c["code"] for c in body["constructions"]] == list(mate_course.COURSE)


async def test_overview_previews_each_pattern_by_the_mate_of_its_first_demonstration(client, token_user_1, back_rank):
    """
    Task 48.31: a pattern's card shows the mate of its first demonstration, from the solver's side; a pattern without
    puzzles has no preview. The demonstration line e8e2 d2d8 e2e8 d8e8 ends with White's rook mating on e8.
    """
    previews = {c["code"]: c["preview"] for c in client.get(API, headers=_auth(token_user_1)).json()["constructions"]}
    assert previews["back_rank_mate"] == {"fen": "4R1k1/5ppp/8/8/8/8/5PPP/3R2K1 b - - 0 3", "color": "white"}
    assert previews["smothered_mate"] is None


def test_mate_position_plays_the_whole_line():
    board_after = mate_course.mate_position("4r1k1/5ppp/8/8/8/8/3R1PPP/3R2K1 b - - 0 1", ["e8e2", "d2d8", "e2e8", "d8e8"])
    assert board_after == "4R1k1/5ppp/8/8/8/8/5PPP/3R2K1 b - - 0 3"
    assert mate_course.mate_position("8/8/8/8/8/8/8/K6k w - - 0 1", []) == "8/8/8/8/8/8/8/K6k w - - 0 1"


async def test_course_task_is_solved_without_rating_change(client, token_user_1, back_rank):
    task = client.get(f"{API}/back_rank_mate/0", headers=_auth(token_user_1)).json()
    assert task["course"] == "back_rank_mate" and task["index"] == 0 and task["rating"] == 1000
    client.post(f"/api/v1/puzzles/{task['id']}/move", json={"move": "d2d8"}, headers=_auth(token_user_1))
    last = client.post(f"/api/v1/puzzles/{task['id']}/move", json={"move": "d8e8"}, headers=_auth(token_user_1)).json()
    assert last["done"] and last["result"]["solved"]
    assert last["result"]["rating_after"] == last["result"]["rating_before"]


async def test_bad_theme_and_index(client, token_user_1, back_rank):
    assert client.get(f"{API}/fork/0", headers=_auth(token_user_1)).status_code == 400
    missing = client.get(f"{API}/back_rank_mate/10", headers=_auth(token_user_1))
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "no_puzzles_available"


async def test_exam_mixes_constructions_from_the_harder_half(db_session, back_rank):
    await import_rows(db_session, [_row(f"SM{i}", 1200 + 50 * i, "mateIn1 smotheredMate") for i in range(4)])
    plan = await mate_course.exam_plan(db_session, random.Random(3))
    assert {task["theme"] for task in plan} == {"back_rank_mate", "smothered_mate"}
    for task in plan:
        size = 10 if task["theme"] == "back_rank_mate" else 4
        assert size // 2 <= task["index"] < size


def test_course_requires_login(client):
    assert client.get(API).status_code == 401


def _count_rows(session, monkeypatch) -> list[int]:
    """Records how many rows each statement of ``session`` returned (each result is frozen, counted and replayed)."""
    seen: list[int] = []
    original = session.execute

    async def counting(*args, **kwargs):
        frozen = (await original(*args, **kwargs)).freeze()
        seen.append(len(frozen.data))
        return frozen()

    monkeypatch.setattr(session, "execute", counting)
    return seen


async def test_a_large_theme_is_never_read_whole(db_session, monkeypatch):
    """
    Cold audit 27.12 (task 39.196): the full open database puts tens of thousands of puzzles in one pattern. The set is
    the same as reading the whole theme and picking evenly, yet no statement returns more than the set.
    """
    rng = random.Random(7)
    rows = [_row(f"BIG{i}", rng.randrange(600, 2900)) for i in range(237)]  # repeated ratings included
    await import_rows(db_session, rows)
    every = sorted([(p.rating, p.id) for p in (await db_session.execute(
        select(Puzzle))).scalars()])
    expected = [every[round(i * (len(every) - 1) / (mate_course.TASKS - 1))][1] for i in range(mate_course.TASKS)]
    seen = _count_rows(db_session, monkeypatch)
    assert await mate_course.task_ids(db_session, "back_rank_mate") == expected
    assert max(seen) <= mate_course.TASKS
    seen.clear()
    overview = await mate_course.overview(db_session)
    assert {c["code"]: c["available"] for c in overview["constructions"]}["back_rank_mate"] == mate_course.TASKS
    assert max(seen) <= len(mate_course.COURSE)


async def test_the_set_is_ranked_once_and_served_from_the_cache(db_session, back_rank, monkeypatch):
    """Ranking a theme of the full database costs seconds; every course puzzle opens through the set (task 39.196)."""
    first = await mate_course.task_ids(db_session, "back_rank_mate")
    seen = _count_rows(db_session, monkeypatch)
    assert await mate_course.task_ids(db_session, "back_rank_mate") == first
    assert seen == []  # no statement at all


async def test_a_cached_puzzle_that_is_gone_is_ranked_again(db_session, test_user_1, back_rank):
    ids = await mate_course.task_ids(db_session, "back_rank_mate")
    await db_session.execute(delete(PuzzleTheme).where(PuzzleTheme.puzzle_id == ids[0]))
    await db_session.execute(delete(Puzzle).where(Puzzle.id == ids[0]))
    await db_session.commit()
    puzzle = await mate_course.start_task(db_session, test_user_1, "back_rank_mate", 0)
    assert puzzle.id != ids[0] and puzzle.rating == 1100  # the next easiest
