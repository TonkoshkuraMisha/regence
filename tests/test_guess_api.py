# --- FILE: tests/test_guess_api.py ---
""""Guess the master's move" (task 14.3): position delivery, points per answer, game moments, series."""

import chess
import chess.pgn
import pytest
from sqlalchemy import select

from src.models.game import Game, GameStatus
from src.models.guess import GuessPosition
from src.services.guess import rating_after, refilter, score_answer

PGN = """[Event "Paris"]
[White "Legal"]
[Black "Saint Brie"]
[Date "1750.??.??"]
[Result "1-0"]

1. e4 e5 2. Nf3 d6 3. Bc4 Bg4 4. Nc3 g6 5. Nxe5 Bxd1 6. Bxf7+ Ke7 7. Nd5# 1-0
"""


def _fen_at(ply: int) -> str:
    board = chess.Board()
    for san in ["e4", "e5", "Nf3", "d6", "Bc4", "Bg4", "Nc3", "g6", "Nxe5", "Bxd1", "Bxf7+", "Ke7", "Nd5#"][:ply]:
        board.push_san(san)
    return board.fen()


@pytest.fixture
async def seeded(db_session, test_user_1, test_user_2):
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                pgn=PGN, result="1-0")
    db_session.add(game)
    await db_session.flush()
    first = GuessPosition(game_id=game.id, ply=8, fen=_fen_at(8), move_uci="f3e5", best_cp=300, gap_cp=200,
                          lines=[["f3e5", 300], ["c3d5", 280], ["h2h3", 100]], series_id=7, series_index=0,
                          difficulty=1500)
    second = GuessPosition(game_id=game.id, ply=10, fen=_fen_at(10), move_uci="c4f7", best_cp=900, gap_cp=500,
                           lines=[["c4f7", 900], ["e5g4", 400]], series_id=7, series_index=1, difficulty=1550)
    db_session.add_all([first, second])
    await db_session.commit()
    return game, first, second


def test_score_rules():
    position = GuessPosition(move_uci="f3e5", best_cp=300, gap_cp=200, lines=[["f3e5", 300], ["c3d5", 280], ["h2h3", 100]])
    assert score_answer(position, "f3e5") == (100, 0)
    assert score_answer(position, "c3d5") == (80, 20)            # no worse than the best by 30 cp
    assert score_answer(position, "h2h3") == (46, 200)           # 80 - (200 - 30) / 5
    assert score_answer(position, "a2a3") == (36, 250)           # outside the lines: gap + margin
    worst = GuessPosition(move_uci="f3e5", best_cp=300, gap_cp=600, lines=[["f3e5", 300]])
    assert score_answer(worst, "a2a3")[0] == 0


async def test_next_position_with_game_context(client, seeded):
    body = client.get("/api/v1/guess/next").json()["position"]
    assert body["white"] == "Legal" and body["date"] == "1750"
    assert body["series_length"] == 2
    if body["ply"] == 8:
        assert body["previous"][-1] == "g6" and body["side"] == "white" and body["move_number"] == 5
    series_start = client.get("/api/v1/guess/next", params={"series": "true"}).json()["position"]
    assert series_start["series_index"] == 0


async def test_candidates_only_on_request_with_the_master_move_among_them(client, seeded):
    _game, first, second = seeded
    plain = client.get(f"/api/v1/guess/position/{first.id}").json()
    assert "candidates" not in plain  # in normal mode the candidates are not hinted
    body = client.get(f"/api/v1/guess/position/{first.id}", params={"candidates": "true"}).json()
    assert sorted(c["uci"] for c in body["candidates"]) == ["c3d5", "f3e5", "h2h3"]
    assert {c["san"] for c in body["candidates"]} == {"Nxe5", "Nd5", "h3"}
    again = client.get(f"/api/v1/guess/position/{first.id}", params={"candidates": "true"}).json()
    assert again["candidates"] == body["candidates"]  # the order is the same for a given position
    # Fewer than three lines: as many candidates as there are, with the master's move among them.
    short = client.get(f"/api/v1/guess/position/{second.id}", params={"candidates": "true"}).json()
    assert sorted(c["uci"] for c in short["candidates"]) == ["c4f7", "e5g4"]
    nxt = client.get("/api/v1/guess/next", params={"candidates": "true"}).json()["position"]
    assert "candidates" in nxt and len(nxt["candidates"]) >= 2


async def test_answer_scores_and_explains(client, seeded):
    _, first, second = seeded
    res = client.post(f"/api/v1/guess/position/{first.id}/answer", json={"move": "f3e5"}).json()
    assert res["score"] == 100 and res["master_san"] == "Nxe5" and res["next_id"] == second.id
    assert res["comment"] and res["lines"][0]["san"] == "Nxe5"
    near = client.post(f"/api/v1/guess/position/{first.id}/answer", json={"move": "c3d5"}).json()
    assert near["score"] == 80
    last = client.post(f"/api/v1/guess/position/{second.id}/answer", json={"move": "c4f7"}).json()
    assert last["next_id"] is None


async def test_answer_counts_plays(client, seeded, db_session):
    _, first, _ = seeded
    client.post(f"/api/v1/guess/position/{first.id}/answer", json={"move": "f3e5"})
    client.post(f"/api/v1/guess/position/{first.id}/answer", json={"move": "h2h3"})
    await db_session.refresh(first)
    assert (first.plays, first.solved) == (2, 1)


async def test_answer_returns_themes(client, seeded, db_session):
    _, first, _ = seeded
    first.themes = ["fork", "fork_knight"]
    await db_session.commit()
    res = client.post(f"/api/v1/guess/position/{first.id}/answer", json={"move": "c3d5"}).json()
    assert res["themes"] == ["fork", "fork_knight"]


def test_position_rating_moves_like_a_puzzle():
    assert rating_after(1500, 1500, plays=0, solved=True) == 1484    # move found: the position is easier
    assert rating_after(1500, 1500, plays=0, solved=False) == 1516   # not found: harder
    assert rating_after(1500, 1500, plays=50, solved=True) == 1494   # an established one changes more slowly
    assert rating_after(610, 600, plays=0, solved=True) == 600       # not below the minimum


async def test_answer_of_a_signed_in_player_changes_position_rating(client, seeded, db_session, token_user_1):
    _, first, _ = seeded
    headers = {"Authorization": f"Bearer {token_user_1}"}
    client.post(f"/api/v1/guess/position/{first.id}/answer", json={"move": "h2h3"}, headers=headers)
    await db_session.refresh(first)
    assert first.difficulty > 1500
    before = first.difficulty
    client.post(f"/api/v1/guess/position/{first.id}/answer", json={"move": "h2h3"})  # guest: no change
    await db_session.refresh(first)
    assert first.difficulty == before and first.plays == 2


async def test_refilter_drops_book_positions_and_tags_the_rest(seeded, db_session):
    game, first, second = seeded
    # Legal's game: position 8 is still the opening (below threshold) and is removed; 10 (Bxf7+) is not and stays.
    # Without an engine line, the single move Bxf7+ has no themes (mate in 2 is only visible with the continuation;
    # see test_guess_selection).
    removed, tagged = await refilter(db_session)
    assert (removed, tagged) == (1, 0)
    rest = (await db_session.execute(select(GuessPosition).where(GuessPosition.game_id == game.id))).scalars().all()
    assert [p.ply for p in rest] == [10]
    assert rest[0].series_id is None and rest[0].series_index == 0  # only one move is left of the series


async def test_refilter_tags_kept_positions_and_dissolves_short_series(db_session, test_user_1, test_user_2):
    sans = [
        "e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6", "O-O", "Be7", "Re1",
        "b5", "Bb3", "d6", "c3", "O-O", "h3", "Nb8", "d4", "Nbd7", "c4", "c6",
    ]
    board = chess.Board()
    fens = []
    for san in sans:
        fens.append(board.fen())
        board.push_san(san)
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                pgn=str(chess.pgn.Game.from_board(board)), result="*")
    db_session.add(game)
    await db_session.flush()
    book = GuessPosition(game_id=game.id, ply=12, fen=fens[12], move_uci="a4b3", best_cp=50, gap_cp=200,
                         lines=[], series_id=91, series_index=0, difficulty=1500)
    kept = GuessPosition(game_id=game.id, ply=20, fen=fens[20], move_uci="c3c4", best_cp=50, gap_cp=200,
                         lines=[], series_id=91, series_index=1, difficulty=1500)
    db_session.add_all([book, kept])
    await db_session.commit()
    removed, _ = await refilter(db_session)
    assert removed == 1
    await db_session.refresh(kept)
    assert kept.series_id is None and kept.series_index == 0  # only one move is left of the series: no longer a series


async def test_errors(client, seeded):
    _, first, _ = seeded
    illegal = client.post(f"/api/v1/guess/position/{first.id}/answer", json={"move": "e1e3"})
    assert illegal.status_code == 400 and illegal.json()["detail"]["code"] == "illegal_move"
    missing = client.get("/api/v1/guess/position/999999")
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "guess_position_not_found"


async def test_positions_of_a_game(client, seeded):
    game, first, second = seeded
    body = client.get(f"/api/v1/guess/game/{game.id}").json()
    assert [p["ply"] for p in body["positions"]] == [8, 10]
    assert client.get("/api/v1/guess/game/424242").json() == {"positions": []}


async def test_games_with_positions_for_the_champion_list(client, seeded):
    game, first, _ = seeded
    body = client.get("/api/v1/guess/games", params={"ids": f"{game.id},424242,x"}).json()
    assert body == {"games": {str(game.id): first.id}}  # first position by ply; without moments: absent from the response


def test_empty_pool(client):
    assert client.get("/api/v1/guess/next").json() == {"position": None}


async def test_three_attempts_with_hints(client, seeded):
    """"Three attempts" mode: an error before the last attempt gives "try again"; penalties for hints and attempts."""
    _game, first, _second = seeded
    url = f"/api/v1/guess/position/{first.id}/answer"
    retry = client.post(url, json={"move": "h2h3", "attempt": 1}).json()
    assert retry == {"retry": True, "attempts_left": 2, "loss_cp": 200}
    # Second attempt is the master's move with one hint: 100 - 10 (hint) - 10 (attempt).
    final = client.post(url, json={"move": "f3e5", "attempt": 2, "hints": 1}).json()
    assert final["score"] == 80 and final["master_move"] == "f3e5"
    # A last attempt with an error is final (points for the loss minus the attempt penalty).
    last = client.post(url, json={"move": "h2h3", "attempt": 3}).json()
    assert "retry" not in last and last["score"] == 46 - 20


async def test_hint_steps_and_validation(client, seeded):
    _game, first, _second = seeded
    step1 = client.get(f"/api/v1/guess/position/{first.id}/hint?step=1").json()
    assert step1["arrows"] == []
    step3 = client.get(f"/api/v1/guess/position/{first.id}/hint?step=3").json()
    assert step3["arrows"]
    assert client.get(f"/api/v1/guess/position/{first.id}/hint?step=9").status_code == 422
    url = f"/api/v1/guess/position/{first.id}/answer"
    assert client.post(url, json={"move": "f3e5", "attempt": 4}).status_code == 422


def test_quiz_rules_are_pure_and_deterministic():
    from src.services.guess_quiz import build_quiz, check_quiz, moment_code, plies_and_mate, winner_of
    assert moment_code(8) == "5w" and moment_code(9) == "5b"
    assert winner_of("1-0") == "white" and winner_of("0-1") == "black" and winner_of("1/2-1/2") == "draw"
    assert plies_and_mate(PGN) == (13, True)
    questions, answers = build_quiz(3, "1-0", True, [(8, 200), (10, 500)], 13)
    assert [q["id"] for q in questions] == ["winner", "key_moment", "mate"]
    assert answers == {"winner": "white", "key_moment": "6w", "mate": "yes"}   # key moment is the 500 swing on ply 10
    assert answers["key_moment"] in questions[1]["options"] and len(questions[1]["options"]) == 3
    assert build_quiz(3, "1-0", True, [(8, 200), (10, 500)], 13) == (questions, answers)
    one, _ = build_quiz(3, "0-1", False, [(8, 200)], 13)
    assert [q["id"] for q in one] == ["winner", "mate"]                          # one moment: no key-moment question
    checked = check_quiz({"winner": "white", "mate": "no"}, answers)
    assert checked["score"] == 1 and checked["results"] == {"winner": True, "key_moment": False, "mate": False}


async def test_game_quiz_endpoints(client, seeded):
    game, _first, _second = seeded
    quiz = client.get(f"/api/v1/guess/game/{game.id}/quiz").json()["questions"]
    assert [q["id"] for q in quiz] == ["winner", "key_moment", "mate"]
    res = client.post(f"/api/v1/guess/game/{game.id}/quiz",
                      json={"answers": {"winner": "white", "key_moment": "6w", "mate": "yes"}}).json()
    assert res["score"] == 3 and res["correct"]["winner"] == "white"
    assert client.get("/api/v1/guess/game/99999/quiz").status_code == 404


async def test_an_id_that_is_a_unicode_digit_is_skipped(client):
    """Task 39.235: "\u00b2" passes str.isdigit() and int() of it raised - a 500 for a query anyone can send."""
    response = client.get("/api/v1/guess/games", params={"ids": "\u00b2,\u0663,99999999999,1"})
    assert response.status_code == 200, response.text
