"""
Swiss pairings by the Dutch criteria through a maximum weight matching (task 47.3, src/services/swiss_pairing.py,
ADR-010): a round worked out by hand by the FIDE C.04.3 rules, colour preferences, the float rule, whole simulated
tournaments of 8, 32 and 100 players with seeded random results (no rematch, every player paired, colours never three in
a row or two apart), a rematch only when nothing else is possible, pairs to avoid (task 47.3c: kept apart while any
other complete pairing exists, even at the price of a rematch) and the time of a 256-player round.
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


def test_a_repeated_float_direction_costs_on_its_own_level():
    # The upper player floated down last round, the lower one floated up: each repeat of a direction is one penalty,
    # weighed below the score gap and above the colours (C.04.3 float rules).
    upper = Entrant(1, points=2, colours=["w", "b"], last_float=-1)
    lower = Entrant(2, points=1, colours=["b", "w"], last_float=+1)
    ranks = {1: (0, 1), 2: (0, 1)}
    assert sp._penalties(upper, lower, ranks, ())[4] == 2
    fresh = Entrant(3, points=1, colours=["b", "w"], last_float=0)
    assert sp._penalties(upper, fresh, {1: (0, 1), 3: (0, 1)}, ())[4] == 1


def test_the_one_repeat_free_pairing_is_found_even_when_unnatural():
    # Rounds 1-2 met 1-3, 2-4, 1-2, 3-4: the only pairing without a rematch is 1-4, 2-3 - not the S1-S2 order.
    games = [Played(1, 3, 0.5), Played(2, 4, 0.5), Played(2, 1, 0.5), Played(4, 3, 0.5)]
    assert {frozenset(p) for p in sp.pair_round([1, 2, 3, 4], games)} == {frozenset((1, 4)), frozenset((2, 3))}


def test_a_rematch_only_when_nothing_else_is_possible():
    # Four players after a full round robin: every pair has met, the round still pairs everybody.
    games = [Played(1, 2, 1), Played(3, 4, 1), Played(1, 3, 0.5), Played(2, 4, 0.5), Played(1, 4, 1), Played(2, 3, 0)]
    pairs = sp.pair_round([1, 2, 3, 4], games)
    assert sorted(itertools.chain(*pairs)) == [1, 2, 3, 4]


def test_an_avoided_pair_is_kept_apart_when_another_pairing_exists():
    # Round one would be 1-3, 2-4 (top half against the bottom half); 1 and 3 must not meet, so the matching pairs
    # them with the others instead.
    assert {frozenset(p) for p in sp.pair_round([1, 2, 3, 4], [])} == {frozenset((1, 3)), frozenset((2, 4))}
    pairs = sp.pair_round([1, 2, 3, 4], [], avoid={frozenset((1, 3))})
    assert frozenset((1, 3)) not in {frozenset(p) for p in pairs}
    assert sorted(itertools.chain(*pairs)) == [1, 2, 3, 4]


def test_avoiding_a_pair_outranks_a_rematch():
    # 1-4, 2-3, 1-3 and 2-4 have met; the only repeat-free pairing is 1-2, 3-4. With 1-2 to avoid, a rematch is the
    # lesser evil.
    games = [Played(1, 4, 0.5), Played(2, 3, 0.5), Played(3, 1, 0.5), Played(4, 2, 0.5)]
    assert {frozenset(p) for p in sp.pair_round([1, 2, 3, 4], games)} == {frozenset((1, 2)), frozenset((3, 4))}
    avoided = {frozenset(p) for p in sp.pair_round([1, 2, 3, 4], games, avoid={frozenset((1, 2))})}
    assert frozenset((1, 2)) not in avoided


def test_an_unavoidable_pair_is_still_made_so_everyone_plays():
    # Two players only, and they are to be kept apart: "if it is possible" - it is not, so they meet.
    assert sp.pair_round([1, 2], [], avoid={frozenset((1, 2))}) in ([(1, 2)], [(2, 1)])
    # Four players where 1 must avoid both 2 and 3 and 4 must avoid 2: only 1-4, 2-3 is free of them.
    avoid = {frozenset((1, 2)), frozenset((1, 3)), frozenset((4, 2))}
    assert {frozenset(p) for p in sp.pair_round([1, 2, 3, 4], [], avoid=avoid)} == {frozenset((1, 4)), frozenset((2, 3))}


@pytest.mark.parametrize("seed", [3, 11, 47])
def test_avoided_pairs_never_meet_across_a_whole_tournament(seed):
    # Twelve players, five rounds, three pairs to keep apart and seeded random results: every round pairs everyone and
    # no avoided pair ever meets (a field this size always has another pairing).
    rng = random.Random(seed)
    seats = list(range(1, 13))
    avoid = {frozenset((1, 2)), frozenset((3, 4)), frozenset((5, 12))}
    games: list[Played] = []
    for _ in range(5):
        pairs = sp.pair_round(seats, games, avoid=avoid)
        assert sorted(itertools.chain(*pairs)) == seats
        assert not {frozenset(p) for p in pairs} & avoid
        games += [Played(white, black, rng.choice((0, 0.5, 1))) for white, black in pairs]


def test_the_real_standing_counts_a_bye_and_a_win_over_a_dropped_player():
    # 3 beat a player who is no longer paired (the game is left out) and 4 had a bye: by the games alone all four have
    # nothing, by the table 3 and 4 have a point - they meet each other, not the natural 1-3, 2-4.
    pairs = sp.pair_round([1, 2, 3, 4], [], standing={1: 0.0, 2: 0.0, 3: 1.0, 4: 1.0})
    assert frozenset((3, 4)) in {frozenset(p) for p in pairs}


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


@pytest.mark.serial
def test_a_round_of_256_players_is_quick_enough():
    # The largest custom Swiss (event_rules.FORMAT_MAX_PLAYERS); the round runs in a thread off the event loop.
    rng = random.Random(5)
    seats = list(range(1, 257))
    games: list[Played] = []
    for _ in range(3):                                      # a later round: groups thin, rematches to avoid
        games += [Played(w, b, rng.choice((1.0, 0.5, 0.0))) for w, b in sp.pair_round(seats, games)]
    # CPU time of this process, not the wall clock: the budget is the matching's own work, and a busy or swapping machine
    # (another test run, a browser) must not fail it - on 22.12.2026 a local run under swap spent minutes here.
    started = time.process_time()
    assert len(sp.pair_round(seats, games)) == 128
    assert time.process_time() - started < 30
