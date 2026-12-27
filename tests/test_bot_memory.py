# --- FILE: tests/test_bot_memory.py ---
"""
Bot memory (task 32.1): opening-variation experience, rating from games with humans, strength correction; memory of
the opponent (32.2), from results and from mistakes found in game analysis.
"""

import json
import random
from collections import Counter

import chess
import pytest
from sqlalchemy import select

from src.models.bot_memory import BotOpeningStat, BotRating
from src.models.tournament import TournamentPlayer
from src.services import tournament_simulation
from src.services.bots import BOT_INSTANCES, memory
from src.services.bots.base import HistoricalBot, normalize_fen_key

START_KEY = normalize_fen_key(chess.Board())


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def clean_memory():
    memory.forget()
    yield
    memory.forget()


def _after(*moves: str) -> str:
    board = chess.Board()
    for uci in moves:
        board.push_uci(uci)
    return normalize_fen_key(board)


def _morphy_line() -> list[str]:
    """1.e4 and Morphy's first reply from his book, then a move outside the book."""
    book = BOT_INSTANCES["morphy"].opening_book
    reply = str(book[_after("e2e4")][0][0])
    return ["e2e4", reply, "a2a3"]


def test_book_factor_rewards_and_punishes_within_bounds():
    assert memory.book_factor("x", START_KEY, "e2e4") == 1.0                     # no experience yet
    memory._book["x"] = {(START_KEY, "e2e4"): (40, 40.0), (START_KEY, "d2d4"): (40, 0.0), (START_KEY, "c2c4"): (2, 1.0)}
    win, loss, even = (memory.book_factor("x", START_KEY, u) for u in ("e2e4", "d2d4", "c2c4"))
    assert memory.FACTOR_MIN < loss < 1.0 == even < win < memory.FACTOR_MAX


def test_book_moves_played_stop_when_leaving_the_book():
    book = {START_KEY: [("e2e4", 5, 1)], _after("e2e4", "e7e5"): [("g1f3", 5, 1)]}
    assert memory.book_moves_played(book, ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4"], chess.WHITE) == [
        (START_KEY, "e2e4"), (_after("e2e4", "e7e5"), "g1f3")]
    # The bot played out of book: we stop counting, even if the book would match again later.
    assert memory.book_moves_played(book, ["d2d4", "e7e5"], chess.WHITE) == []


def test_experience_shifts_the_book_choice():
    class Probe(HistoricalBot):
        bot_id = "probe"
        opening_book = {START_KEY: [("e2e4", 10, "x"), ("d2d4", 10, "y")]}

    bot = Probe(stockfish_path="")
    random.seed(7)
    memory._book["probe"] = {(START_KEY, "e2e4"): (60, 0.0), (START_KEY, "d2d4"): (60, 60.0)}
    picks = Counter(bot._book_move(chess.Board())[0].uci() for _ in range(600))
    assert picks["d2d4"] > 2 * picks["e2e4"] > 0                                # a lost line: played less often, not never


async def test_saved_game_teaches_the_bot(client, token_user_1, db_session):
    line = _morphy_line()
    saved = client.post("/api/v1/bots/save-game", headers=auth(token_user_1), json={
        "bot_id": "morphy", "player_color": "white", "result": "1-0", "moves_uci": line, "termination": "resignation",
    })
    assert saved.status_code == 200, saved.text
    first = memory.bot_points(saved.json()["result"], chess.BLACK)            # the server derives the result of a resignation
    [stat] = (await db_session.execute(select(BotOpeningStat).where(BotOpeningStat.bot_id == "morphy"))).scalars().all()
    assert (stat.fen_key, stat.uci, stat.games, stat.points) == (_after("e2e4"), line[1], 1, first)
    rating = await db_session.get(BotRating, "morphy")
    assert rating.games == 1 and rating.offset == 0

    # Blindfold: opening experience is recorded, the rating does not change.
    second = client.post("/api/v1/bots/save-game", headers=auth(token_user_1), json={
        "bot_id": "morphy", "player_color": "white", "result": "0-1", "moves_uci": line, "termination": "resignation",
        "blindfold": 2, "peeks": 0,
    }).json()["result"]
    await db_session.refresh(stat)
    await db_session.refresh(rating)
    assert (stat.games, stat.points, rating.games) == (2, first + memory.bot_points(second, chess.BLACK), 1)

    catalog = client.get("/api/v1/bots/catalog").json()
    morphy = next(b for b in catalog["historical"] if b["id"] == "morphy")
    assert morphy["live"]["games"] == 1
    assert next(b for b in catalog["historical"] if b["id"] == "philidor")["live"] is None


async def test_strength_offset_pulls_back_to_declared(db_session, monkeypatch):
    monkeypatch.setattr(memory, "OFFSET_MIN_GAMES", 4)
    monkeypatch.setattr(memory, "OFFSET_EVERY", 2)
    # The bot is rated 1500 but 1500-rated humans keep beating it, so it plays weaker: correct upward.
    for _ in range(24):
        row = await memory.record_rating(db_session, "probe", 1500, 1500, 0.0)
    assert row.games == 24 and row.rating < 1400
    assert 0 < row.offset <= memory.MAX_OFFSET
    assert memory.strength_offset("probe") == row.offset
    assert memory.next_offset(0, 1480, 1500) == 0                                # the discrepancy is small: no correction
    assert memory.next_offset(140, 1000, 1500) == memory.MAX_OFFSET              # not beyond the limit


async def test_tournament_games_teach_openings(db_session):
    line = _morphy_line()
    morphy = TournamentPlayer(tournament_id=1, seat=1, kind="bot", bot_key="morphy", rating=2000)
    human = TournamentPlayer(tournament_id=1, seat=2, kind="human", rating=1500)
    await tournament_simulation._remember_openings(
        db_session, tournament_simulation.memory_keys(human, morphy), line, "1/2-1/2")
    [stat] = (await db_session.execute(select(BotOpeningStat))).scalars().all()
    assert (stat.bot_id, stat.uci, stat.points) == ("morphy", line[1], 0.5)
    assert await db_session.get(BotRating, "morphy") is None                    # a bot tournament does not affect the rating


async def test_a_lost_memory_race_still_answers_the_saved_game(client, token_user_1, db_session, monkeypatch):
    """A parallel game wrote the same opening line: record_book rolls the request's session back (memory is not the main
    thing), which expires the saved game the response is built from - its id is a plain value, not a lazy load."""
    async def lost_race(db, *args, **kwargs):
        await db.rollback()
        return 0

    monkeypatch.setattr(memory, "record_book", lost_race)
    saved = client.post("/api/v1/bots/save-game", headers=auth(token_user_1), json={
        "bot_id": "morphy", "player_color": "white", "result": "1-0", "moves_uci": _morphy_line(),
        "termination": "resignation",
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["game_id"] > 0


async def test_one_bots_lost_memory_race_does_not_stop_the_others(db_session, monkeypatch):
    """Tournament simulation: the first bot's memory race rolls the session back; the second still learns."""
    calls: list[str] = []
    real = memory.record_book

    async def first_loses(db, bot_id, *args, **kwargs):
        calls.append(bot_id)
        if len(calls) == 1:
            await db.rollback()
            return 0
        return await real(db, bot_id, *args, **kwargs)

    monkeypatch.setattr(memory, "record_book", first_loses)
    line = _morphy_line()
    await tournament_simulation._remember_openings(db_session, ("morphy", "morphy"), line, "1/2-1/2")
    assert calls == ["morphy", "morphy"]
    assert len((await db_session.execute(select(BotOpeningStat))).scalars().all()) == 1


# --- opponent memory (task 32.2) ---------------------------------------------------------------

def test_rival_factor_prefers_lines_where_the_player_struggles():
    rival = memory.Rival("probe", 3, {
        (START_KEY, "e2e4"): (2, 2.0, False),     # the player lost twice: the bot heads there more readily
        (START_KEY, "d2d4"): (1, 0.0, True),      # the bot lost to him with this move last time
    })
    good, lost, unknown = (memory.rival_factor(rival, START_KEY, u) for u in ("e2e4", "d2d4", "c2c4"))
    assert lost < 0.1 < unknown == 1.0 < good <= memory.RIVAL_MAX


def test_rival_only_for_its_bot_and_regular_opponent():
    memory.use_rival(memory.Rival("probe", 1, {(START_KEY, "d2d4"): (1, 0.0, True)}))
    assert memory.book_factor("probe", START_KEY, "d2d4") == 1.0           # one game is not yet a regular opponent
    memory.use_rival(memory.Rival("probe", 2, {(START_KEY, "d2d4"): (1, 0.0, True)}))
    assert memory.book_factor("other", START_KEY, "d2d4") == 1.0           # another bot does not remember this player
    assert memory.book_factor("probe", START_KEY, "d2d4") < 0.1
    memory.use_rival(None)


async def test_bot_remembers_its_rival_through_the_api(client, token_user_1, test_user_1, db_session):
    line = _morphy_line()
    for _ in range(2):
        response = client.post("/api/v1/bots/save-game", headers=auth(token_user_1), json={
            "bot_id": "morphy", "player_color": "white", "result": "1-0", "moves_uci": line,
            "termination": "resignation",
        })
        assert response.status_code == 200, response.text
    # With the mentor's help the game says nothing about the opponent.
    client.post("/api/v1/bots/save-game", headers=auth(token_user_1), json={
        "bot_id": "morphy", "player_color": "white", "result": "1-0", "moves_uci": line, "termination": "resignation",
        "assisted": True,
    })
    rivalry = client.get("/api/v1/bots/rivalry", headers=auth(token_user_1)).json()["rivals"]
    assert [(r["bot_id"], r["games"], r["remembers"]) for r in rivalry] == [("morphy", 2, True)]
    rival = await memory.load_rival(db_session, "morphy", test_user_1.id)
    assert rival is not None and rival.games == 2
    assert rival.moves[(_after("e2e4"), line[1])][0] == 2
    assert await memory.load_rival(db_session, "morphy", None) is None
    assert client.get("/api/v1/bots/rivalry").status_code == 401


async def test_move_request_passes_the_rival_into_the_move_thread(client, token_user_1, test_user_1, db_session,
                                                                   monkeypatch):
    from src.models.bot_memory import BotRival

    db_session.add(BotRival(bot_id="morphy", user_id=test_user_1.id, games=3, points=0.0))
    await db_session.commit()
    seen = []

    def fake_choose(fen, seen_positions=()):
        seen.append(memory._rival.get())
        return {"uci": "e7e5", "san": "e5", "fen_after": fen, "source": "opening_book",
                "comment": {"key": "common.positional", "params": {}}}

    monkeypatch.setattr(BOT_INSTANCES["morphy"], "choose_move", fake_choose)
    fen = chess.Board().fen().replace(" w ", " b ")
    client.post("/api/v1/bots/move", headers=auth(token_user_1), json={"bot_id": "morphy", "fen": fen})
    client.post("/api/v1/bots/move", json={"bot_id": "morphy", "fen": fen})          # a guest: there is no opponent
    assert [r.games if r else None for r in seen] == [3, None]


# --- where the opponent errs: from game analysis (32.2) ----------------------------------------------

def _report(moves: list[str], errors: dict[int, str]) -> list[dict]:
    """Analysis moves (analysis_json): a move whose number is in errors gets this class, the others get Best."""
    return [{"ply": i + 1, "uci": uci, "color": "white" if i % 2 == 0 else "black",
             "classification": errors.get(i + 1, "Best")} for i, uci in enumerate(moves)]


async def test_a_game_saved_from_a_position_teaches_the_bot_nothing(client, token_user_1, test_user_1, db_session):
    # A game played on from a position - started there, or with the sides switched mid-way (task 53.12), where the
    # moves before belong to someone else - is not the bot's experience: its opening stats, rating and the rival's
    # errors skip it (save_bot_game: start_fen is None; memory.record_rival_errors: a FEN tag in the PGN).
    from src.models.game import Game

    line = _morphy_line()
    body = {"bot_id": "morphy", "player_color": "white", "result": "0-1", "moves_uci": line, "termination": "resignation"}
    for _ in range(2):
        response = client.post("/api/v1/bots/save-game", headers=auth(token_user_1), json=body)
        assert response.status_code == 200, response.text
    # The same setup with another move counter is a position, not the ordinary start: the same moves, a game from it.
    from_position = chess.STARTING_FEN.replace(" 0 1", " 0 2")
    saved = client.post("/api/v1/bots/save-game", headers=auth(token_user_1), json={**body, "start_fen": from_position})
    assert saved.status_code == 200, saved.text
    game = await db_session.get(Game, saved.json()["game_id"])
    assert "[FEN " in game.pgn
    [stat] = (await db_session.execute(select(BotOpeningStat).where(BotOpeningStat.bot_id == "morphy"))).scalars().all()
    rating = await db_session.get(BotRating, "morphy")
    assert (stat.games, rating.games) == (2, 2)
    # The same blunder that teaches the bot in a game from the start (the test above) is not taken from this one.
    game.analysis_json = json.dumps({"moves": _report(line, {3: "Blunder"})})
    await db_session.commit()
    assert await memory.record_rival_errors(db_session, game.id) == 0


def test_erred_after_counts_only_player_errors_inside_the_window():
    book = [(2, "k2", "m2"), (4, "k4", "m4")]
    moves = [f"m{i}" for i in range(1, 30)]
    window = memory.ERROR_WINDOW
    # White's mistake on ply 5 comes after both bot moves; inaccuracies and the bot's own mistakes do not count.
    assert memory.erred_after(book, _report(moves, {5: "Mistake", 3: "Inaccuracy", 6: "Blunder"}), "white") == {
        ("k2", "m2"), ("k4", "m4")}
    # A mistake beyond the window from the bot's first move counts only for the second.
    assert memory.erred_after(book, _report(moves, {3 + window: "Blunder"}), "white") == {("k4", "m4")}
    assert memory.erred_after(book, _report(moves, {}), "white") == set()


def test_rival_factor_leans_towards_lines_where_the_player_erred():
    calm = memory.Rival("probe", 3, {(START_KEY, "e2e4"): (2, 1.0, False)})
    erring = memory.Rival("probe", 3, {(START_KEY, "e2e4"): (2, 1.0, False)}, {(START_KEY, "e2e4"): 2})
    base, more = memory.rival_factor(calm, START_KEY, "e2e4"), memory.rival_factor(erring, START_KEY, "e2e4")
    assert base < more < base * memory.ERROR_MAX


def _morphy_games(client, token: str, line: list[str], count: int) -> list[int]:
    """Games the player lost to Morphy along `line`, saved the way the client saves them; their ids in order."""
    game_ids = []
    for _ in range(count):
        response = client.post("/api/v1/bots/save-game", headers=auth(token), json={
            "bot_id": "morphy", "player_color": "white", "result": "0-1", "moves_uci": line,
            "termination": "resignation",
        })
        assert response.status_code == 200, response.text
        game_ids.append(response.json()["game_id"])
    return game_ids


async def _reviewed(db_session, game_ids: list[int], line: list[str]) -> None:
    """Ready reviews of the games: the player blundered right after Morphy's book reply (ply 3)."""
    from src.models.game import Game

    for game_id in game_ids:
        (await db_session.get(Game, game_id)).analysis_json = json.dumps({"moves": _report(line, {3: "Blunder"})})
    await db_session.commit()


async def test_analysed_game_teaches_the_bot_where_its_rival_errs(client, token_user_1, test_user_1, db_session):
    line = _morphy_line()
    game_ids = _morphy_games(client, token_user_1, line, 2)
    # Analysis of the first game only: after Morphy's book reply the player blundered (ply 3).
    await _reviewed(db_session, game_ids[:1], line)
    assert await memory.record_rival_errors(db_session, game_ids[0]) == 1
    assert await memory.record_rival_errors(db_session, game_ids[0]) == 0          # repeated analysis does not double-count
    rival = await memory.load_rival(db_session, "morphy", test_user_1.id)
    assert rival is not None and rival.errors == {(_after("e2e4"), line[1]): 1}
    # Without analysis, and for an unknown game, nothing is recorded.
    assert await memory.record_rival_errors(db_session, game_ids[1]) == 0
    assert await memory.record_rival_errors(db_session, 10 ** 9) == 0


async def test_reviews_finishing_out_of_order_count_every_game_once(client, token_user_1, test_user_1, db_session):
    # Task 39.178 (cold audit 25.12): one mark a pair, the highest game counted, lost a game whose review finished after
    # a later game's - the earlier review retried after a busy engine while the later one finished.
    line = _morphy_line()
    game_ids = _morphy_games(client, token_user_1, line, 3)
    await _reviewed(db_session, game_ids, line)
    assert await memory.record_rival_errors(db_session, game_ids[2]) == 1     # the latest game's review finishes first
    assert await memory.record_rival_errors(db_session, game_ids[0]) == 1     # the earliest one still counts
    assert await memory.record_rival_errors(db_session, game_ids[0]) == 0     # and only once
    assert await memory.record_rival_errors(db_session, game_ids[1]) == 1
    rival = await memory.load_rival(db_session, "morphy", test_user_1.id)
    assert rival is not None and rival.errors == {(_after("e2e4"), line[1]): 3}


async def test_a_review_that_fails_after_its_claim_leaves_the_game_for_the_retry(client, token_user_1, test_user_1,
                                                                                 db_session, monkeypatch):
    # The claim and the counts are one transaction: a review that fails between them (the worker dies, the database
    # errs) rolls its claim back with it, so the retry counts the game - once.
    line = _morphy_line()
    game_ids = _morphy_games(client, token_user_1, line, 1)
    await _reviewed(db_session, game_ids, line)

    def failing(*_args: object) -> set[tuple[str, str]]:
        raise RuntimeError("the review failed after its claim")

    with monkeypatch.context() as patch:
        patch.setattr(memory, "erred_after", failing)
        with pytest.raises(RuntimeError):
            await memory.record_rival_errors(db_session, game_ids[0])
    await db_session.rollback()
    assert await memory.record_rival_errors(db_session, game_ids[0]) == 1
    assert await memory.record_rival_errors(db_session, game_ids[0]) == 0
    rival = await memory.load_rival(db_session, "morphy", test_user_1.id)
    assert rival is not None and rival.errors == {(_after("e2e4"), line[1]): 1}


async def test_a_game_counted_under_the_old_mark_is_not_counted_again(client, token_user_1, test_user_1, db_session):
    # Before task 39.178 a pair kept only its last counted game (bot_rivals.errors_game_id): such games have no row of
    # their own, so the old mark stays as the floor - a repeated review of one of them counts nothing.
    from src.models.bot_memory import BotRival

    line = _morphy_line()
    game_ids = _morphy_games(client, token_user_1, line, 2)
    await _reviewed(db_session, game_ids, line)
    summary = await db_session.scalar(select(BotRival).where(BotRival.bot_id == "morphy",
                                                             BotRival.user_id == test_user_1.id))
    summary.errors_game_id = game_ids[0]
    await db_session.commit()
    assert await memory.record_rival_errors(db_session, game_ids[0]) == 0
    assert await memory.record_rival_errors(db_session, game_ids[1]) == 1
    await db_session.refresh(summary)
    assert summary.errors_game_id == game_ids[0]                              # the floor no longer moves
