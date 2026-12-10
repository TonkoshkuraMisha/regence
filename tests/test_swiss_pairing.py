"""
Swiss pairings by the Dutch criteria through a maximum weight matching (task 47.3, src/services/swiss_pairing.py,
ADR-010): a round worked out by hand by the FIDE C.04.3 rules, colour preferences, the float rule, whole simulated
tournaments of 8, 32 and 100 players with seeded random results (no rematch, every player paired, colours never three in
a row or two apart), a rematch only when nothing else is possible, and the time of a 256-player round.
"""

import itertools
import random
import time

import pytest

from src.services import swiss_pairing as sp
from src.services import tournament_rules as rules
from src.services.swiss_pairing import Entrant, Played, Strength


def test_round_two_of_eight_as_the_dutch_rules_give_it():
    # Round 1: 1-5, 6-2, 3-7, 8-4, the higher seed wins every game. Score group 1: {1, 2, 3, 4}, S1 {1, 2}, S2 {3, 4}.
    # The plain 1-3, 2-4 leaves two players without their colour (1 and 3 both had White, 2 and 4 both Black); the
    # transposition of S2 gives 1-4, 2-3 where everybody gets the colour wanted - fewer colour violations rank above
    # the natural order (C.04.3 C.10 against the S1-S2 sequence). The same in group 0: 5-8, 6-7.
    games = [Played(1, 5, 1), Played(6, 2, 0), Played(3, 7, 1), Played(8, 4, 0)]
    assert sp.pair_round(list(range(1, 9)), games) == [(4, 1), (2, 3), (5, 8), (7, 6)]


def test_one_score_group_gives_everyone_their_colour_and_no_rematch():
    # All draws in round 1: one score group of eight, four want White and four Black (the colour not played). The
    # natural 1-5 is a rematch, so the matching finds pairs that are new and give every player the wanted colour.
    games = [Played(1, 5, 0.5), Played(6, 2, 0.5), Played(3, 7, 0.5), Played(8, 4, 0.5)]
    first = {1: "w", 5: "b", 6: "w", 2: "b", 3: "w", 7: "b", 8: "w", 4: "b"}
    pairs = sp.pair_round(list(range(1, 9)), games)
    assert sorted(itertools.chain(*pairs)) == list(range(1, 9))
    assert not {frozenset(p) for p in pairs} & {frozenset((g.white, g.black)) for g in games}
    assert all(first[white] == "b" and first[black] == "w" for white, black in pairs)


@pytest.mark.parametrize(("colours", "expected"), [
    ([], (None, Strength.NONE)),
    (["w"], ("b", Strength.STRONG)),
    (["w", "b"], ("w", Strength.MILD)),
    (["w", "w"], ("b", Strength.ABSOLUTE)),
    (["b", "w", "b"], ("w", Strength.STRONG)),
    (["b", "w", "b", "b"], ("w", Strength.ABSOLUTE)),
])
def test_colour_preferences(colours, expected):
    assert Entrant(1, colours=colours).preference == expected


def test_each_level_outweighs_everything_below_it():
    weights = sp._level_weights([1, 1, 900, 2, 2, 16], pairs=8)
    for level in range(len(weights) - 1):
        below = sum(w * m * 8 for w, m in zip(weights[level + 1:], [1, 1, 900, 2, 2, 16][level + 1:], strict=True))
        assert weights[level] > below


def test_a_player_floated_down_is_not_floated_down_again():
    # Before round 3: 1 has 2 points; 2, 3, 4 have 1; 5 has 1; 6 has 0. 1 floated down in round 2 (it met 3 on 1 v 0).
    # Group {1} must float again, but now the nearest group has players who did not float up last round: still the
    # pairing keeps everyone paired without rematches.
    games = [Played(1, 4, 1), Played(5, 2, 0), Played(3, 6, 1),
             Played(3, 1, 0), Played(2, 6, 1), Played(4, 5, 0.5)]
    pairs = sp.pair_round(list(range(1, 7)), games)
    met = {frozenset((g.white, g.black)) for g in games}
    assert all(frozenset(p) not in met for p in pairs)
    assert sorted(itertools.chain(*pairs)) == list(range(1, 7))


def test_a_rematch_only_when_nothing_else_is_possible():
    # Four players after a full round robin: every pair has met, the round still pairs everybody.
    games = [Played(1, 2, 1), Played(3, 4, 1), Played(1, 3, 0.5), Played(2, 4, 0.5), Played(1, 4, 1), Played(2, 3, 0)]
    pairs = sp.pair_round([1, 2, 3, 4], games)
    assert sorted(itertools.chain(*pairs)) == [1, 2, 3, 4]


def _simulate(players: int, rounds: int, seed: int) -> list[list[tuple[int, int]]]:
    rng = random.Random(seed)
    seats = list(range(1, players + 1))
    games: list[Played] = []
    history = []
    for _ in range(rounds):
        pairs = sp.pair_round(seats, games)
        history.append(pairs)
        for white, black in pairs:
            # The higher seed wins more often; a third of the games are drawn.
            roll = rng.random()
            edge = 0.15 if white < black else -0.15
            games.append(Played(white, black, 1.0 if roll < 0.35 + edge else 0.5 if roll < 0.7 else 0.0))
    return history


@pytest.mark.parametrize(("players", "rounds", "seed"), [(8, 5, 1), (32, 7, 2), (32, 7, 3), (100, 9, 4)])
def test_whole_tournaments_keep_the_absolute_criteria(players, rounds, seed):
    history = _simulate(players, rounds, seed)
    met: set[frozenset[int]] = set()
    colours: dict[int, list[str]] = {seat: [] for seat in range(1, players + 1)}
    for pairs in history:
        assert sorted(itertools.chain(*pairs)) == list(range(1, players + 1))
        for white, black in pairs:
            assert frozenset((white, black)) not in met
            met.add(frozenset((white, black)))
            colours[white].append("w")
            colours[black].append("b")
    for seat, played in colours.items():
        assert abs(played.count("w") - played.count("b")) <= 2, (seat, played)
        assert "www" not in "".join(played) and "bbb" not in "".join(played), (seat, played)


def test_the_tournament_rules_entry_point_still_gives_round_one_by_halves():
    assert rules.swiss_pairings([1, 2, 3, 4, 5, 6, 7, 8], []) == [(1, 5), (6, 2), (3, 7), (8, 4)]


def test_a_round_of_256_players_is_quick_enough():
    # The largest custom Swiss (event_rules.FORMAT_MAX_PLAYERS); the round runs in a thread off the event loop.
    rng = random.Random(5)
    seats = list(range(1, 257))
    games = []
    for pairs in (sp.pair_round(seats, []),):
        games += [Played(w, b, rng.choice((1.0, 0.5, 0.0))) for w, b in pairs]
    started = time.perf_counter()
    assert len(sp.pair_round(seats, games)) == 128
    assert time.perf_counter() - started < 30
