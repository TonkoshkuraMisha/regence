"""
The bot's thinking time on a clock (task 39.134): src/services/bots/think_time.py against the people's data
(src/services/bots/time_use.json, counted from the Lichess open database by scripts/build_time_use.py), and the client's
real path - POST /bots/move and /bots/custom-move with the game's clock.

The defect it closes (the owner, 23.12.2026): in 3+2 the Adventurer spent almost no time and ended a game 30-40 s up on
its start - the pause did not know the clock. The rules proved here:
- a time control takes the nearest quick-pairing pool; the data file is whole;
- a forced move is quick, a book move quicker than a free one; a bot runs out only when the model decides it (rule 3)
  or its clock cannot pay its shortest move (MIN_THINK_MS), and keeps its reserve while the clock pays it (rule 4);
- over whole games a bot spends its clock like people of its band: in 3+2 it ends with about their share of the base,
  never with more than it started;
- the owner's rule: the stronger the bot, the rarer its loss on time - gradually, a strong bot's rare in every
  control - and the weakest about as often as people;
- the limit of a shortest move: in sudden death a long enough game runs any clock out, longer than nearly all the
  people's games;
- task 39.139: over the positions of a game (seeded random play, many captures on offer) the weakest bot runs out no
  more often than people of its band, and no position, book or not, makes a pause longer than a free move's.
The randomness is seeded; a simulated game is a run of think_ms calls with the client's clock arithmetic, as long as a
game of the people of the bot's band in that pool (their lengths in the data); its moves are free ones unless the test
gives it the positions of a game.
"""

import bisect
import json
import random
from collections.abc import Sequence
from dataclasses import replace
from functools import cache
from statistics import mean

import chess
import pytest

from src.api import bots as bots_api
from src.services.bots import base as bots_base
from src.services.bots import think_time
from src.services.bots.think_time import (
    CLOCK_RESERVE_MS,
    FLAG_OVERRUN_MS,
    MIN_THINK_MS,
    Clock,
    MoveSituation,
    reserve_ms,
    share_cap,
    think_ms,
)
from tests import bot_script

API = "/api/v1/bots"
DATA = json.loads(think_time.DATA_FILE.read_text(encoding="utf-8"))


def _free(move_number: int) -> MoveSituation:
    """A free move: more than one reply and no book, so the draw is the people's own."""
    return MoveSituation(move_number=move_number, legal_moves=30, book=False)


# A free move in the middlegame.
FREE = _free(20)
# Games simulated per rating: enough for the shares below to sit well inside their margins.
GAMES = 600
# How far a bot's clock at the end may sit from the people's of its band, a share of the base.
END_SHARE_MARGIN = 0.12
# How much more often than people the weakest bot may lose on time in the simulation: its noise at GAMES games, and its
# shortest move - MIN_THINK_MS, the request itself, slower than people's premoves in time trouble: in 5+0 the weakest
# bot runs out in 11.2% of games against people's 8.3% (8.7% with a 0.1 s shortest move).
FLAG_RATE_MARGIN = 0.04
# Where people lose at least PEOPLE_FLAG_FLOOR of their games on time, the weakest bot loses at least this part as often:
# a weak bot does run out sometimes, as people do - the owner's rule makes the strong ones rare, not every one.
WEAK_FLAG_PART = 1 / 3
PEOPLE_FLAG_FLOOR = 0.05
# There, a bot of RATINGS[1] (1400) runs out at least this part as often as the weakest: the rule makes losses on time
# rarer gradually with the rating, not at once past FLAG_REFERENCE_RATING (the first rule 4 made a 1400 bot run out a
# sixth as often as a 1200 one in 3+0).
MIDDLE_FLAG_PART = 1 / 5
# The ratings the owner's rule is checked at, weakest first; the last two are the strong bots.
RATINGS = (1000, 1400, 1800, 2200, 2600)
# The most often a strong bot (2200 and up) may lose on time in any control, the owner's "a very rare event".
STRONG_FLAG_RATE = 0.03
# The games of random moves whose positions stand in for a real game's (_random_games), and their length in own moves:
# longer than nearly every game of the people (a longer simulated game plays free moves past them).
RANDOM_GAMES = 40
RANDOM_OWN_MOVES = 120


def _game(base_ms: int, increment_ms: int, rating: int, own_moves: int, rng: random.Random,
          positions: Sequence[MoveSituation] = ()) -> tuple[bool, int]:
    """
    One game of the bot's clock, its moves made as the client makes them: (ran out, the clock left at the end). Its
    moves are free ones, or the situations of `positions` while they last.
    """
    left = base_ms
    for number in range(1, own_moves + 1):
        situation = positions[number - 1] if number <= len(positions) else _free(number)
        spent = think_ms(situation, Clock(base_ms, increment_ms, left), rating, rng)
        if spent > left:
            return True, 0
        left += increment_ms - spent
    return False, left


def _band(rating: int) -> int:
    return bisect.bisect_right(DATA["band_edges"], rating)


def _people(pool: str, rating: int) -> list[float]:
    """The people's summary of a pool for a rating's band: [side-games, lost on time, end share, own moves]."""
    return DATA["pools"][pool]["bands"][_band(rating)]


def _length(pool: str, rating: int, rng: random.Random) -> int:
    """A game length, own moves, drawn from the games of the people of the rating's band in this pool."""
    counts = DATA["pools"][pool]["lengths"][_band(rating)]
    return rng.choices(range(len(counts)), weights=counts)[0]


@pytest.mark.parametrize(("base_ms", "increment_ms", "pool"), [
    (60_000, 0, "60+0"), (120_000, 1_000, "120+1"), (180_000, 0, "180+0"), (180_000, 2_000, "180+2"),
    (300_000, 0, "300+0"), (300_000, 3_000, "300+3"), (600_000, 0, "600+0"), (600_000, 5_000, "600+5"),
    (900_000, 10_000, "900+10"), (1_800_000, 0, "1800+0"), (1_800_000, 20_000, "1800+20"),
    (420_000, 0, "300+0"), (5_400_000, 30_000, "1800+20"), (120_000, 0, "180+0"),
])
def test_a_time_control_takes_the_nearest_quick_pairing_pool(base_ms, increment_ms, pool):
    assert think_time.POOLS[think_time.pool_for(base_ms, increment_ms)].name == pool


def test_the_data_file_is_whole():
    assert DATA["bot_games"] > 0, "the games of engine (BOT) accounts were seen and left out: they are not people"
    assert [pool.name for pool in think_time.POOLS] == list(DATA["pools"])
    assert len(think_time.POOLS) == 11
    for pool in think_time.POOLS:
        assert pool.shares, pool.name
        for quantiles in pool.shares.values():
            assert len(quantiles) == len(think_time.QUANTILES)
            assert all(0 < low <= high <= 1 for low, high in zip(quantiles, quantiles[1:], strict=False))
        assert len(pool.flag_chance) == len(think_time.CLOCK_EDGES) + 1
        assert all(0 <= chance <= 1 for chance in pool.flag_chance)
        assert pool.flag_chance[-1] < 0.001, "with a full clock nobody runs out"


def test_a_forced_move_is_quick_and_a_book_move_quicker_than_a_free_one():
    clock = Clock(180_000, 2_000, 150_000)

    def median(situation: MoveSituation) -> int:
        rng = random.Random(7)
        return sorted(think_ms(situation, clock, 1650, rng) for _ in range(301))[150]

    forced = MoveSituation(move_number=20, legal_moves=1, book=False)
    book = MoveSituation(move_number=20, legal_moves=30, book=True)
    assert median(forced) < median(book) < median(FREE)


@pytest.mark.parametrize("rating", [1000, 2600])
def test_a_bot_runs_out_only_when_the_model_decides_it_or_its_clock_cannot_pay_a_move(rating):
    """
    Rules 3-4: a move past the clock is only the model's decision (rule 3, FLAG_OVERRUN_MS past it); any other move fits
    in the clock, and leaves the reserve on it while the clock pays the reserve and a move. A clock shorter than the
    shortest move runs out whatever is drawn.
    """
    rng = random.Random(11)
    decided = 0
    for left in (700, 2_500, 9_000, 15_000, 60_000, 180_000):
        clock = Clock(180_000, 0, left)
        for _ in range(400):
            spent = think_ms(FREE, clock, rating, rng)
            if spent == left + FLAG_OVERRUN_MS:
                decided += 1
                continue
            assert MIN_THINK_MS <= spent < left
            if left >= reserve_ms(clock, rating) + MIN_THINK_MS:
                assert left - spent >= reserve_ms(clock, rating)
    assert decided, "a bot low on time sometimes runs out, as people do"
    short = Clock(180_000, 0, MIN_THINK_MS - 1)
    assert all(think_ms(FREE, short, rating, random.Random(seed)) > short.left_ms for seed in range(50))


def test_a_strong_bot_keeps_time_for_the_moves_to_come_and_one_as_careless_as_people_none():
    """Rule 4, the reserve: no share of the base up to 1200, half of KEEP_SHARE at 1800, all of it from 2400."""
    clock = Clock(180_000, 0, 60_000)
    assert reserve_ms(clock, 1000) == reserve_ms(clock, 1200) == CLOCK_RESERVE_MS
    assert reserve_ms(clock, 1800) == CLOCK_RESERVE_MS + int(think_time.KEEP_SHARE / 2 * 180_000)
    keep = CLOCK_RESERVE_MS + int(think_time.KEEP_SHARE * 180_000)
    assert reserve_ms(clock, 2400) == reserve_ms(clock, 2800) == keep
    assert reserve_ms(Clock(180_000, 2_000, 60_000), 2400) == keep
    strengths = [think_time.keep_strength(rating) for rating in range(800, 3001, 100)]
    assert strengths == sorted(strengths)


def test_without_a_paying_increment_a_strong_bot_spreads_its_clock_over_the_moves():
    """Rule 4, the cap: where the increment does not pay for a move, one move takes at most a share of the clock."""
    clock = Clock(180_000, 0, 60_000)
    assert share_cap(clock, 2400) == pytest.approx(1 / (1 + think_time.KEEP_MOVES))
    assert share_cap(clock, 1800) == pytest.approx(1 / (1 + think_time.KEEP_MOVES / 2))
    assert share_cap(clock, 1000) == 1.0
    assert share_cap(Clock(120_000, 1_000, 60_000), 2400) == 1.0

    def longest(rating: int) -> int:
        """The longest of 2000 moves that did not run out (a run-out "thinks" past the clock)."""
        spent = (think_ms(FREE, clock, rating, random.Random(seed)) for seed in range(2_000))
        return max(ms for ms in spent if ms <= clock.left_ms)

    assert longest(2400) <= clock.left_ms * share_cap(clock, 2400) + 1
    assert longest(1000) > clock.left_ms * share_cap(clock, 2400)      # a bot as careless as people has no cap


def test_in_3_plus_2_a_bot_ends_like_people_of_its_band_not_up_on_its_start():
    """The owner's defect: the Adventurer (1650) ended a 3+2 game 30-40 s up on its start."""
    people = _people("180+2", 1650)
    rng = random.Random(2026)
    games = [_game(180_000, 2_000, 1650, _length("180+2", 1650, rng), rng) for _ in range(GAMES)]
    end_share = mean(left for ran_out, left in games if not ran_out) / 180_000
    assert end_share < 1.0
    assert abs(end_share - people[2]) < END_SHARE_MARGIN, (end_share, people[2])


@pytest.mark.parametrize("pool", ["60+0", "120+1", "180+0", "180+2", "300+0", "600+0"])
def test_the_stronger_the_bot_the_rarer_its_loss_on_time(pool):
    """
    The owner's rule (23.12.2026): no bot runs out more often than the weakest, the strongest at most a quarter as often,
    a strong one rarely in any control, and the rarer gradually; and the weakest about as often as people of its band -
    not much more, not never.
    """
    base_s, increment_s = (int(part) for part in pool.split("+"))
    rates = []
    for rating in RATINGS:
        rng = random.Random(23)                        # the same seed for every rating; the lengths are of its own band
        rates.append(sum(_game(base_s * 1000, increment_s * 1000, rating, _length(pool, rating, rng), rng)[0]
                         for _ in range(GAMES)) / GAMES)
    assert max(rates) == rates[0], rates
    assert rates[-1] <= rates[0] / 4, rates
    assert all(rate <= STRONG_FLAG_RATE for rate in rates[-2:]), rates
    people = _people(pool, RATINGS[0])
    people_rate = people[1] / people[0]
    assert rates[0] <= people_rate + FLAG_RATE_MARGIN, (rates[0], people_rate)
    if people_rate >= PEOPLE_FLAG_FLOOR:
        assert rates[0] >= people_rate * WEAK_FLAG_PART, (rates[0], people_rate)
        assert rates[1] >= rates[0] * MIDDLE_FLAG_PART, rates


@cache
def _random_games() -> tuple[tuple[MoveSituation, ...], ...]:
    """
    The white side's situations in RANDOM_GAMES seeded games of random moves, RANDOM_OWN_MOVES each (a game that ends
    starts again): random play keeps many captures on offer, as a sharp middlegame does - the positions where a rule
    that read the board made the bots slower than people (task 39.139).
    """
    rng = random.Random(139)
    games = []
    for _ in range(RANDOM_GAMES):
        board = chess.Board()
        situations: list[MoveSituation] = []
        while len(situations) < RANDOM_OWN_MOVES:
            if board.is_game_over():
                board = chess.Board()
            if board.turn == chess.WHITE:
                situations.append(MoveSituation.of(board, book=False))
            board.push(rng.choice(list(board.legal_moves)))
        games.append(tuple(situations))
    return tuple(games)


@pytest.mark.parametrize("pool", ["60+0", "180+0", "180+2"])
def test_over_the_positions_of_a_game_a_bot_runs_out_no_more_often_than_people(pool):
    """
    The defect of task 39.139: a rule moved the draw up where more captures than usual were on offer, and over the
    positions of real play the weakest bot ran out of time in 3+2 about three times as often as people of its band - on
    production, after the arena's house bots took the model (0.19.34, 23.12.2026), 5 of 9 arena games ended on time
    against 1 of about 230 before. The free moves of the test above never had more captures on offer than usual.
    """
    base_s, increment_s = (int(part) for part in pool.split("+"))
    games = _random_games()
    rng = random.Random(23)
    ran_out = sum(_game(base_s * 1000, increment_s * 1000, RATINGS[0], _length(pool, RATINGS[0], rng), rng,
                        games[index % RANDOM_GAMES])[0] for index in range(GAMES))
    people = _people(pool, RATINGS[0])
    assert ran_out / GAMES <= people[1] / people[0] + FLAG_RATE_MARGIN, (ran_out / GAMES, people[1] / people[0])


@pytest.mark.parametrize("rating", [RATINGS[0], RATINGS[-1]])
def test_nothing_in_a_position_makes_a_bot_think_longer_than_the_people_draw(rating):
    """
    The class of task 39.139: the people's shares are of all their positions together, so what the bot knows of a
    position may only make a move quicker than their draw (a forced move, a book move), never slower - or over a game it
    spends more of its clock than people and runs out more often. Positions of random play, book or not, each against a
    free move of the same number on the same clock: no pause of the position's 100 is longer than the free move's of the
    same rank.
    """
    clock = Clock(180_000, 2_000, 90_000)
    for situations in _random_games()[:3]:
        for situation in situations[::10]:
            free = sorted(think_ms(_free(situation.move_number), clock, rating, random.Random(seed)) for seed in range(100))
            for book in (False, True):
                own = sorted(think_ms(replace(situation, book=book), clock, rating, random.Random(seed))
                             for seed in range(100))
                assert all(mine <= theirs for mine, theirs in zip(own, free, strict=True)), (situation, book)


def test_in_sudden_death_a_long_enough_game_runs_any_clock_out_at_the_shortest_move():
    """
    The limit of rule 4 (the review of 39.134): a clock that cannot pay the reserve and MIN_THINK_MS pays MIN_THINK_MS a
    move, so in 1+0 even the strongest bot runs out in a game of 100 own moves - while it lasts a long game of 60, and
    people of its band play games of more than 80 own moves in under 1% of their games.
    """
    rng = random.Random(5)
    assert sum(_game(60_000, 0, 2600, 60, rng)[0] for _ in range(300)) <= 3
    assert all(_game(60_000, 0, 2600, 100, rng)[0] for _ in range(100))
    lengths = DATA["pools"]["60+0"]["lengths"][_band(2600)]
    assert sum(lengths[81:]) / sum(lengths) < 0.01


def test_the_rating_factor_never_makes_a_bot_more_careless_than_people():
    factors = [think_time.flag_factor(rating) for rating in range(400, 3401, 100)]
    assert factors == sorted(factors, reverse=True)
    assert max(factors) == 1.0
    assert think_time.flag_factor(2 * think_time.FLAG_REFERENCE_RATING) == pytest.approx(1 / 8)


# --- the client's real path ---------------------------------------------------------------------

CLOCK_3_2 = {"base_ms": 180_000, "increment_ms": 2_000, "bot_ms": 150_000}


def test_a_catalog_bot_thinks_on_the_game_clock_by_its_rating_and_pace(client, monkeypatch):
    board = chess.Board()
    bot_script.SCRIPT[board.fen()] = "e2e4"
    monkeypatch.setattr(bots_api, "THINK_RANDOM", random.Random(5))
    response = client.post(f"{API}/move", json={"bot_id": "philidor", "fen": board.fen(), "clock": CLOCK_3_2})
    assert response.status_code == 200, response.text
    expected = think_ms(MoveSituation.of(board, book=False), Clock(180_000, 2_000, 150_000),
                        rating=bots_api.BOT_RATINGS["philidor"], rng=random.Random(5),
                        tempo=bots_api.BOT_TEMPO_MULTIPLIER["philidor"])
    assert response.json()["thinking_time_ms"] == expected


def test_every_catalog_bot_has_a_rating():
    assert set(bots_api.BOT_INSTANCES) <= set(bots_api.BOT_RATINGS)


def test_a_custom_opponent_thinks_by_its_target_rating(client, monkeypatch):
    monkeypatch.setattr(bots_base, "analyse_with_stockfish", lambda **kwargs: {})
    asked: list[tuple[Clock, int]] = []

    def spy(situation: MoveSituation, clock: Clock, rating: int, rng: random.Random, tempo: float = 1.0) -> int:
        asked.append((clock, rating))
        return 4_321

    monkeypatch.setattr(think_time, "think_ms", spy)
    response = client.post(f"{API}/custom-move", json={
        "fen": chess.STARTING_FEN, "config": {"target_elo": 1650}, "clock": CLOCK_3_2,
    })
    assert response.status_code == 200, response.text
    assert response.json()["thinking_time_ms"] == 4_321
    assert asked == [(Clock(180_000, 2_000, 150_000), 1650)]


def test_without_a_clock_the_bot_takes_the_short_untimed_pause(client):
    board = chess.Board()
    bot_script.SCRIPT[board.fen()] = "e2e4"
    response = client.post(f"{API}/move", json={"bot_id": "philidor", "fen": board.fen()})
    assert response.status_code == 200, response.text
    assert 200 <= response.json()["thinking_time_ms"] <= 2_900


@pytest.mark.parametrize("clock", [
    {"base_ms": 0, "bot_ms": 1_000},
    {"base_ms": -1, "bot_ms": 1_000},
    {"base_ms": 180_000, "bot_ms": -5},
    {"base_ms": bots_api.MAX_BOT_BASE_TIME_MS + 1, "bot_ms": 1_000},
    {"base_ms": 180_000, "increment_ms": bots_api.MAX_BOT_INCREMENT_MS + 1, "bot_ms": 1_000},
    {"base_ms": 180_000, "bot_ms": bots_api.MAX_BOT_CLOCK_MS + 1},
    {"base_ms": 180_000},
])
def test_a_clock_out_of_bounds_is_refused(client, clock):
    response = client.post(f"{API}/move", json={"bot_id": "philidor", "fen": chess.STARTING_FEN, "clock": clock})
    assert response.status_code == 422, response.text


def test_the_longest_control_the_time_picker_offers_is_taken(client):
    """The picker goes up to 240 minutes and a 180 s increment, past a rated pairing's 3 hours: the move is still made."""
    board = chess.Board()
    bot_script.SCRIPT[board.fen()] = "e2e4"
    clock = {"base_ms": 240 * 60_000, "increment_ms": 180_000, "bot_ms": 240 * 60_000 + 30 * 180_000}
    response = client.post(f"{API}/move", json={"bot_id": "philidor", "fen": board.fen(), "clock": clock})
    assert response.status_code == 200, response.text
    assert response.json()["uci"] == "e2e4"
