"""
How long a bot "thinks" over a move in a game with a clock - the way people spend theirs (task 39.134).

Where the numbers come from: time_use.json beside this module, counted by scripts/build_time_use.py from the Lichess
open database (database.lichess.org, CC0 1.0). For each time control of Lichess's quick pairing (a pool), rating band,
number of the mover's move and clock left (a share of the base time): the quantiles of the share of the remaining clock
a move took; and for each clock left, how often a player ran out of time on the move (a clock left with fewer than
MIN_FLAG_SAMPLES moves in its pool takes the chance of the nearest pool that has them - load_pools).

The rules (think_ms):
1. The pool is the quick-pairing control nearest to the game's (pool_for): by the estimated length of a game
   (base + ESTIMATE_MOVES x increment, Lichess's rule) and by the part of it the increments make.
2. The share of its clock the bot spends is drawn from the people's quantiles for its rating band, its move number and
   its clock left (when that state had too few moves, the nearest counted one - nearest_shares). A single legal move
   takes the bottom of the draw (FORCED_DRAW), a move of the bot's opening book the lower part (BOOK_DRAW); the bot's own
   pace (tempo) multiplies the share. Nothing else in the position moves the draw, and nothing moves it up: the people's
   quantiles are of all their positions together, so a position may only make a move quicker than their draw. A rule
   that moved the draw up where captures were on offer (task 39.134) made the bots slower than people over a game - the
   share is steep at its top, so a draw moved up gained more than one moved down lost, and one moved past the top
   quantile stayed there - and they ran out of time two to three times as often as people (task 39.139).
3. Running out of time: before each move, with the people's chance for that clock left - every rating together: in the
   data it depends on rating only at the edges (bullet, and the 2400+ band in blitz) - times the rating factor (flag_factor):
   the owner's rule of 23.12.2026, the stronger the bot the rarer its loss on time, while no bot is more careless than
   people. A bot that runs out "thinks" past its clock, and the client's clock flags it.
4. A move takes at least MIN_THINK_MS and, unless the bot runs out, leaves its reserve on the clock (reserve_ms)
   CLOCK_RESERVE_MS and a share of the base for the moves to come. Where the increment does not pay for a move, a bot
   also spreads its clock: one move takes at most 1 / (1 + strength x KEEP_MOVES) of it (share_cap). The strength
   (keep_strength) grows straight from none at FLAG_REFERENCE_RATING, a bot as careless as people, to all of it at
   KEEP_FULL_RATING: the share kept reaches KEEP_SHARE there. Both serve the same owner's rule: people's pace alone
   brings a strong bot into time trouble as often as anyone (its games are longer).
   The limit: a clock that cannot pay MIN_THINK_MS and the reserve pays MIN_THINK_MS a move - about the move request
   itself, the client cannot make the move sooner - so in sudden death a long enough game runs any clock out (in 1+0 a
   strong bot past about 70-80 own moves; docs/RESEARCH.md names how rare such games are).
The client keeps the pause and runs the bot's clock meanwhile (frontend useBotGame.ts); the server only names it.
"""

from __future__ import annotations

import bisect
import json
import math
import random
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import chess

DATA_FILE = Path(__file__).with_name("time_use.json")
# Lichess estimates the length of a game as base + 40 x increment (its rule for the speed of a time control).
ESTIMATE_MOVES = 40
# How much the increments' part of the estimated length weighs against the length itself (a difference of logarithms)
# when the nearest pool is chosen: 3+2 must find 3+2, not 5+0.
INCREMENT_WEIGHT = 2.0
# A single legal move: the draw is squeezed into its lowest tenth - a person makes it at once.
FORCED_DRAW = 0.1
# A move of the bot's opening book: the draw is squeezed into its lower half - a known line is played quickly.
BOOK_DRAW = 0.5
# The fewest ms a move takes: the move request itself takes about that long (the server answers /bots/move in 0.35 s at
# the median and 0.5 s at the 95th percentile, regence_http_request_seconds, 22.12.2026; the client then waits at least
# 80 ms more), so a shorter pause would not bring the move sooner but would count clock the bot does not have.
MIN_THINK_MS = 500
# The clock a bot keeps when it does not run out, ms: a request slower than its pause still finds time on the clock.
CLOCK_RESERVE_MS = 600
# The share of its base a bot of KEEP_FULL_RATING and above keeps for the moves to come (rule 4); a bot as careless as
# people (FLAG_REFERENCE_RATING and below) keeps none, and one between keeps a part by keep_strength.
KEEP_SHARE = 0.05
# Where the increment does not pay for a move (it is below MIN_THINK_MS), the fewest moves a bot of KEEP_FULL_RATING and
# above spreads its clock over: one move takes at most 1 / (1 + keep_strength x KEEP_MOVES) of it, so the clock shrinks
# by a share, not to the shortest move; a bot as careless as people may spend any share, as people do.
KEEP_MOVES = 25
# How far past its clock a bot that runs out "thinks", ms: the client's clock reaches zero first.
FLAG_OVERRUN_MS = 1_000
# The fewest moves a clock-left bucket of a pool needs for its own chance to run out; with fewer, the nearest pool's.
MIN_FLAG_SAMPLES = 200
# The owner's rule (23.12.2026): a bot's chance to run out is the people's times
# min(1, (FLAG_REFERENCE_RATING / rating) ** FLAG_RATING_POWER) - as people at and below FLAG_REFERENCE_RATING, an
# eighth of it at twice that rating. Rule 4 acts from the same rating on, so the bot's losses on time fall faster than
# this factor (docs/RESEARCH.md has them by rating).
FLAG_REFERENCE_RATING = 1200
FLAG_RATING_POWER = 3
# The rating from which a bot keeps all of rule 4's reserve and spreads its clock the most (keep_strength): twice
# FLAG_REFERENCE_RATING, where its chance to run out is an eighth of the people's. Straight between the two, the bot's
# losses on time fall gradually with its rating (a steeper start made a 1400 bot run out a sixth as often as a 1200 one).
KEEP_FULL_RATING = 2400

_DATA = json.loads(DATA_FILE.read_text(encoding="utf-8"))
BAND_EDGES: tuple[int, ...] = tuple(_DATA["band_edges"])
MOVE_EDGES: tuple[int, ...] = tuple(_DATA["move_edges"])
CLOCK_EDGES: tuple[float, ...] = tuple(_DATA["clock_edges"])
QUANTILES: tuple[float, ...] = tuple(_DATA["quantiles"])


@dataclass(frozen=True)
class Pool:
    """One time control of the data: the share quantiles per counted state and the chance to run out per clock left."""
    name: str
    base_s: int
    increment_s: int
    shares: dict[tuple[int, int, int], tuple[float, ...]]   # (band, move, clock) -> shares at QUANTILES
    flag_chance: tuple[float, ...]                          # per clock-left bucket (CLOCK_EDGES)


def control_distance(length_s: float, increment_part: float, pool_base_s: int, pool_increment_s: int) -> float:
    """How far a time control (its estimated length and the increments' part of it) is from a pool's (rule 1)."""
    pool_length = pool_base_s + ESTIMATE_MOVES * pool_increment_s
    pool_part = ESTIMATE_MOVES * pool_increment_s / pool_length
    return abs(math.log(length_s / pool_length)) + INCREMENT_WEIGHT * abs(increment_part - pool_part)


def cell_key(key: str) -> tuple[int, int, int]:
    """A counted state's key in the data, "band,move,clock", as numbers."""
    band, move, clock = (int(part) for part in key.split(","))
    return band, move, clock


def load_pools(data: dict[str, Any]) -> tuple[Pool, ...]:
    """
    The pools of the data: the share quantiles of each counted state, and per clock left the chance to run out on the
    move - flags / (moves + flags), from the nearest pool (control_distance) that counted MIN_FLAG_SAMPLES there.
    """
    bodies: dict[str, Any] = data["pools"]
    controls = {name: tuple(int(part) for part in name.split("+")) for name in bodies}
    counts = {name: [(int(moves), int(flags)) for moves, flags in body["clock"]] for name, body in bodies.items()}
    pools = []
    for name, body in bodies.items():
        base, increment = controls[name]
        length = base + ESTIMATE_MOVES * increment
        nearest = sorted(bodies, key=lambda other: control_distance(
            length, ESTIMATE_MOVES * increment / length, *controls[other]))
        chances = []
        for bucket in range(len(CLOCK_EDGES) + 1):
            counted = next((counts[other][bucket] for other in nearest if sum(counts[other][bucket]) >= MIN_FLAG_SAMPLES),
                           (0, 0))
            chances.append(counted[1] / sum(counted) if sum(counted) else 0.0)
        shares = {cell_key(key): tuple(float(share) for share in row[2:]) for key, row in body["cells"].items()}
        pools.append(Pool(name, base, increment, shares, tuple(chances)))
    return tuple(pools)


POOLS: tuple[Pool, ...] = load_pools(_DATA)
del _DATA       # the pools hold all the rules read: the whole parsed file (a few MB) is not kept in every worker


@dataclass(frozen=True)
class Clock:
    """A bot's clock when its move is asked: the game's base time and increment and the time the bot has left, ms."""
    base_ms: int
    increment_ms: int
    left_ms: int


@dataclass(frozen=True)
class MoveSituation:
    """What a person's pace depends on besides the clock: the move number, the replies on offer, a book move."""
    move_number: int
    legal_moves: int
    book: bool

    @classmethod
    def of(cls, board: chess.Board, book: bool) -> MoveSituation:
        """The situation of the side to move in `board`."""
        return cls(board.fullmove_number, board.legal_moves.count(), book)


def pool_for(base_ms: int, increment_ms: int) -> int:
    """
    The index in POOLS of the quick-pairing control nearest to base+increment (rule 1). Not cached: the pair comes from the
    client (any of millions), and the 11 distances take microseconds.
    """
    length = max(base_ms + ESTIMATE_MOVES * increment_ms, 1) / 1000
    part = ESTIMATE_MOVES * increment_ms / 1000 / length
    return min(range(len(POOLS)), key=lambda index: control_distance(
        length, part, POOLS[index].base_s, POOLS[index].increment_s))


@cache
def nearest_shares(pool_index: int, band: int, move: int, clock: int) -> tuple[float, ...]:
    """The share quantiles of a state, or of the nearest counted one: the clock left weighs most, the band least."""
    shares = POOLS[pool_index].shares
    found = shares.get((band, move, clock))
    if found is not None:
        return found
    key = min(shares, key=lambda k: (3 * abs(k[2] - clock) + 2 * abs(k[1] - move) + abs(k[0] - band), k))
    return shares[key]


def share_at(quantiles: tuple[float, ...], draw: float) -> float:
    """The share at the point `draw` of the distribution: straight between the quantiles on a log scale."""
    if draw <= QUANTILES[0]:
        return quantiles[0]
    if draw >= QUANTILES[-1]:
        return quantiles[-1]
    upper = bisect.bisect_right(QUANTILES, draw)
    low, high = QUANTILES[upper - 1], QUANTILES[upper]
    weight = (draw - low) / (high - low)
    return math.exp(math.log(quantiles[upper - 1]) * (1 - weight) + math.log(quantiles[upper]) * weight)


def flag_factor(rating: int) -> float:
    """How much of the people's chance to run out of time a bot of this rating keeps (rule 3, the owner's rule)."""
    return min(1.0, (FLAG_REFERENCE_RATING / max(rating, 1)) ** FLAG_RATING_POWER)


def clock_bucket(clock: Clock) -> int:
    """The clock-left bucket (CLOCK_EDGES) of a clock: its time left as a share of the base time."""
    base = clock.base_ms or ESTIMATE_MOVES * clock.increment_ms or 1
    return bisect.bisect_right(CLOCK_EDGES, clock.left_ms / base)


def keep_strength(rating: int) -> float:
    """How much of rule 4 a bot of this rating applies: none up to FLAG_REFERENCE_RATING, all from KEEP_FULL_RATING."""
    return max(0.0, min(1.0, (rating - FLAG_REFERENCE_RATING) / (KEEP_FULL_RATING - FLAG_REFERENCE_RATING)))


def reserve_ms(clock: Clock, rating: int) -> int:
    """The clock a bot keeps when it does not run out of time, ms (rule 4)."""
    return CLOCK_RESERVE_MS + int(KEEP_SHARE * keep_strength(rating) * clock.base_ms)


def share_cap(clock: Clock, rating: int) -> float:
    """The largest share of its clock a bot spends on one move (rule 4): any, where the increment pays for a move."""
    if clock.increment_ms >= MIN_THINK_MS:
        return 1.0
    return 1 / (1 + keep_strength(rating) * KEEP_MOVES)


def think_ms(situation: MoveSituation, clock: Clock, rating: int, rng: random.Random, tempo: float = 1.0) -> int:
    """How long the bot thinks over its move, ms (rules 1-4); more than its clock - it runs out of time."""
    pool_index = pool_for(clock.base_ms, clock.increment_ms)
    bucket = clock_bucket(clock)
    if rng.random() < POOLS[pool_index].flag_chance[bucket] * flag_factor(rating):
        return clock.left_ms + FLAG_OVERRUN_MS
    draw = rng.random()
    if situation.legal_moves <= 1:
        draw *= FORCED_DRAW
    elif situation.book:
        draw *= BOOK_DRAW
    band = bisect.bisect_right(BAND_EDGES, rating)
    move = max(0, bisect.bisect_right(MOVE_EDGES, situation.move_number) - 1)
    share = min(share_cap(clock, rating), share_at(nearest_shares(pool_index, band, move, bucket), draw) * tempo)
    return int(max(MIN_THINK_MS, min(share * clock.left_ms, clock.left_ms - reserve_ms(clock, rating))))
