# --- FILE: tests/test_simulation_strength.py ---
"""
Participant strength in tournament game simulation (task 28.2): the lower the rating, the more often a non-best move is chosen.
Previously, with a short time per move, rating meant nothing in bot games (2400 vs 1600 scored 3.5 of 8).
"""

import random

import chess
import pytest

from src.models.tournament import TournamentPlayer
from src.services import tournament_simulation as sim
from src.services.bots.guests import GUESTS_BY_ID
from src.services.tournament_simulation import SimulatedPlayer, move_weights, temperature_cp


def share(weights: dict, move) -> float:
    return weights[move] / sum(weights.values())


def test_temperature_falls_with_rating():
    ratings = [300, 800, 1000, 1200, 1600, 1800, 2000, 2200, 2400, 2600, 2800, 3200]
    temperatures = [temperature_cp(r) for r in ratings]
    assert temperatures == sorted(temperatures, reverse=True)
    assert temperature_cp(300) == temperature_cp(800) and temperature_cp(2800) == temperature_cp(3200)
    # Between anchor points - linear.
    assert temperature_cp(1800) == pytest.approx((temperature_cp(1600) + temperature_cp(2000)) / 2)
    assert temperature_cp(2400) < temperature_cp(1600) / 3


def test_strong_player_picks_the_best_move_more_often():
    best, good, pawn_down, piece_down = (chess.Move.from_uci(u) for u in ("e2e4", "d2d4", "a2a3", "h2h4"))
    scores = {best: 30.0, good: 10.0, pawn_down: -70.0, piece_down: -270.0}
    master, club, novice = (move_weights(scores, {}, temperature_cp(r)) for r in (2400, 1600, 800))
    assert share(master, best) > share(club, best) > share(novice, best)
    # A master almost never gives up a pawn or blunders a piece; for a club player it is rare, for a beginner common.
    assert share(master, pawn_down) < 0.01 and share(master, piece_down) < 1e-6
    assert 0.05 < share(club, pawn_down) < 0.25 and share(club, piece_down) < 0.02
    assert share(novice, piece_down) > 0.05
    for weights in (master, club, novice):
        assert weights[best] == 1.0 and weights[best] > weights[good] > weights[pawn_down] > weights[piece_down] > 0


def test_single_candidate_and_equal_moves():
    only = chess.Move.from_uci("e2e4")
    assert move_weights({only: -500.0}, {}, 50.0) == {only: 1.0}
    a, b = chess.Move.from_uci("e2e4"), chess.Move.from_uci("d2d4")
    assert move_weights({a: 20.0, b: 20.0}, {}, 50.0) == {a: 1.0, b: 1.0}


def test_style_tilts_the_choice_but_cannot_rescue_a_bad_move():
    quiet, sharp, losing = (chess.Move.from_uci(u) for u in ("d2d3", "f2f4", "g2g4"))
    scores = {quiet: 20.0, sharp: 0.0, losing: -300.0}
    plain = move_weights(scores, {}, 60.0)
    attacker = move_weights(scores, {sharp: 500.0, losing: 500.0}, 60.0)
    # A favourite move with a small loss becomes equal to the best...
    assert plain[sharp] < 1.0 and attacker[sharp] == 1.0
    # ...but the style bonus is capped at half the temperature: a losing move stays almost impossible.
    assert attacker[losing] < 0.001
    # A style penalty makes a good move less likely but does not forbid it.
    wary = move_weights(scores, {quiet: -500.0}, 60.0)
    assert 0 < wary[quiet] < plain[quiet]


class ScriptedBot:
    """A bot with given move evaluations: no book, no engine."""

    stockfish_path = None
    search_depth = 6
    time_limit = 0.1

    def __init__(self, book=None, style=None):
        self.book, self.style = book, style or {}

    def _book_move(self, board):
        return self.book

    def evaluate_style_bonus(self, board, move):
        return self.style.get(move.uci(), 0.0), None


def test_simulated_player_uses_the_book_first(monkeypatch):
    monkeypatch.setattr(sim, "analyse_with_stockfish", lambda **kwargs: pytest.fail("a book move does not need the engine"))
    player = SimulatedPlayer(ScriptedBot(book=(chess.Move.from_uci("c2c4"), {"key": "book.x"})), 2000)
    assert player.choose_move(chess.STARTING_FEN) == {"uci": "c2c4", "source": "opening_book"}


def test_simulated_player_chooses_by_rating(monkeypatch):
    calls = []

    def scores(**kwargs):
        calls.append(kwargs)
        return {chess.Move.from_uci("e2e4"): 40.0, chess.Move.from_uci("a2a3"): -80.0, chess.Move.from_uci("h2h4"): -160.0}

    monkeypatch.setattr(sim, "analyse_with_stockfish", scores)

    def best_share(rating: int) -> float:
        player = SimulatedPlayer(ScriptedBot(), rating, rng=random.Random(7))
        picks = [player.choose_move(chess.STARTING_FEN)["uci"] for _ in range(400)]
        assert set(picks) <= {"e2e4", "a2a3", "h2h4"}
        return picks.count("e2e4") / len(picks)

    master, club, novice = best_share(2400), best_share(1600), best_share(800)
    assert master > 0.99 and 0.6 < club < 0.9 and novice < 0.55 and master > club > novice
    # The best moves are evaluated at full strength, with reduced depth and time.
    assert calls[0]["multipv"] == sim.SIM_CANDIDATES and calls[0]["depth"] == 6 and calls[0]["time_limit"] == 0.1



def _eight_lines(**kwargs):
    """Eight evaluated lines of the opening position, the best first (as the engine's MultiPV), 60 cp apart."""
    ucis = ("e2e4", "d2d4", "g1f3", "c2c4", "b1c3", "e2e3", "a2a3", "h2h4")
    return {chess.Move.from_uci(u): 40.0 - 60 * i for i, u in enumerate(ucis)}


def test_a_slip_plays_a_beginners_error_the_temperature_never_does(monkeypatch):
    # Task 41.40: below about 1150 the temperature does not weaken the choice among the engine's best lines; the slip does -
    # a move of the worse half of the lines, or (BLUNDER_SHARE) any legal move, as the weak workshop bots err.
    monkeypatch.setattr(sim, "analyse_with_stockfish", _eight_lines)
    worse_half = {"b1c3", "e2e3", "a2a3", "h2h4"}
    evaluated = set(worse_half) | {"e2e4", "d2d4", "g1f3", "c2c4"}

    def picks(slip: float) -> list[str]:
        player = SimulatedPlayer(ScriptedBot(), 2400, rng=random.Random(3), slip=slip)
        return [player.choose_move(chess.STARTING_FEN)["uci"] for _ in range(600)]

    steady, slipping = picks(0.0), picks(0.5)
    assert sum(u in worse_half for u in steady) < 6                    # a master never picks the worst lines...
    off_lines = sum(u not in evaluated for u in slipping)
    assert 0.25 < sum(u in worse_half for u in slipping) / 600 < 0.45  # ...with half its moves a slip, it often does
    assert 0.05 < off_lines / 600 < 0.25                               # and a third of the slips is any legal move


def test_no_slip_keeps_the_random_sequence(monkeypatch):
    # A player without a slip draws exactly as before 41.40: the tournament simulation's games stay reproducible.
    monkeypatch.setattr(sim, "analyse_with_stockfish", _eight_lines)
    a = SimulatedPlayer(ScriptedBot(), 1200, rng=random.Random(11))
    b = SimulatedPlayer(ScriptedBot(), 1200, rng=random.Random(11), slip=0.0)
    assert [a.choose_move(chess.STARTING_FEN)["uci"] for _ in range(50)] == [
        b.choose_move(chess.STARTING_FEN)["uci"] for _ in range(50)]


def test_the_weaker_move_rule():
    from src.services.bots import personality

    board = chess.Board()
    scores = _eight_lines()
    worse_half = sorted(scores, key=scores.get)[:4]

    class Fixed:
        def __init__(self, roll):
            self.roll = roll

        def random(self):
            return self.roll

        def choice(self, seq):
            return seq[-1]

    assert personality.weaker_move(board, scores, Fixed(0.9)) in worse_half          # an error among the lines
    blunder = personality.weaker_move(board, scores, Fixed(personality.BLUNDER_SHARE / 2))
    assert blunder == list(board.legal_moves)[-1]                                       # a gross blunder: any legal move
    two = dict(list(scores.items())[:2])
    assert personality.weaker_move(board, two, Fixed(0.9)) == chess.Move.from_uci("d2d4")   # never the best line

def test_without_engine_the_static_analyser_is_used(monkeypatch):
    monkeypatch.setattr(sim, "analyse_with_stockfish", lambda **kwargs: {})
    player = SimulatedPlayer(ScriptedBot(), 2400, rng=random.Random(1))
    board = chess.Board()
    assert chess.Move.from_uci(player.choose_move(board.fen())["uci"]) in board.legal_moves


def test_tournament_participants_play_with_their_seeding_rating():
    keres = GUESTS_BY_ID["keres"]
    strong = sim.player_for(TournamentPlayer(seat=1, kind="personality", bot_key=keres.key, rating=keres.rating,
                                             personality_name=keres.pgn_name, config_json=keres.config.model_dump_json()))
    weak = sim.player_for(TournamentPlayer(seat=2, kind="archetype", bot_key="archetype:rusher", rating=700))
    assert (strong.rating, weak.rating) == (2400, 700) and strong.temperature < weak.temperature
    assert strong.bot.search_depth <= sim.SIM_MAX_DEPTH and strong.bot.time_limit <= sim.SIM_TIME_LIMIT_S
    with pytest.raises(ValueError):
        sim.player_for(TournamentPlayer(seat=3, kind="user", rating=1200))


def test_historic_tournaments_simulate_masters_at_their_declared_strength():
    from src.api.bots import BOT_METADATA
    from src.services.bots.calibration import strength_of

    declared = int(str(BOT_METADATA["chigorin"]["rating"]))
    measured = strength_of("chigorin", declared).rating
    chigorin = TournamentPlayer(seat=1, kind="bot", bot_key="chigorin", rating=measured)
    # In a regular tournament - the starting (measured) strength, in the "Time Machine" - the declared, historical one.
    assert sim.simulation_rating(chigorin) == measured
    assert sim.simulation_rating(chigorin, historic=True) == declared == 2150
    assert sim.player_for(chigorin, historic=True).rating == declared
    # For past masters and archetypes the declared strength is the starting strength.
    keres = GUESTS_BY_ID["keres"]
    guest = TournamentPlayer(seat=2, kind="personality", bot_key=keres.key, rating=keres.rating,
                             personality_name=keres.pgn_name, config_json=keres.config.model_dump_json())
    assert sim.simulation_rating(guest, historic=True) == sim.simulation_rating(guest) == 2400


def test_weak_player_loses_a_match_to_a_strong_one_on_the_static_analyser(monkeypatch):
    # Without an engine (as in CI): the static analyser sees two plies ahead - enough for strength to decide.
    monkeypatch.setattr(sim, "analyse_with_stockfish", lambda **kwargs: {})

    def judge(board: chess.Board) -> str:
        from src.services.bots.base import static_board_eval_cp

        cp = static_board_eval_cp(board, chess.WHITE)
        return "1-0" if cp > 300 else "0-1" if cp < -300 else "1/2-1/2"

    score = 0.0
    for game in range(4):
        rng = random.Random(100 + game)
        strong = SimulatedPlayer(ScriptedBot(), 2400, rng=rng)
        weak = SimulatedPlayer(ScriptedBot(), 800, rng=rng)
        strong_white = game % 2 == 0
        _, result, _ = sim.play_game(strong if strong_white else weak, weak if strong_white else strong,
                                     max_plies=100, judge=judge)
        points = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}[result]
        score += points if strong_white else 1 - points
    assert score >= 3
