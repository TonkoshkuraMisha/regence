"""
Swiss pairings by the criteria of the FIDE Dutch system (C.04.3) through a maximum weight matching (task 47.3; ADR-010 in
docs/STANDARD.md) - pure functions, no database: tournament_rules.swiss_pairings calls them for the bot tournaments and the
arena Swisses, and the custom tournaments of sprint 47 take them for fields of hundreds.

Why a matching. The backtracking pairer before this (ADR-010, first version) picked opponents one by one: fine for 6-8
players, exponential when a late round of a big field has few repeat-free pairings left. Here every possible pair is an
edge of a graph whose weight encodes the Dutch criteria in their order of priority, and the heaviest perfect matching
(Edmonds' blossom algorithm, networkx.max_weight_matching, polynomial: about 3 s for 256 players) is the round. The same
idea is used by established pairing programs; the result follows the criteria below in their order, but it is not
certified bit for bit against a FIDE-endorsed engine. Also left out: a bye counted as a downfloat, and the float rules
that look two rounds back.

The criteria, from the strongest (PENALTIES, a smaller total is better):
0. no pair the caller asked to avoid (task 47.3c: a custom Swiss's forbidden pairs and players with a block between
   them) - such a pair is made only if no perfect matching exists without one, as the owner's decision words it ("not
   paired, if it is possible"), so it outranks even a rematch;
1. no rematch (C.04.3 C1) - allowed only if no perfect matching exists without one (tiny fields, late rounds);
2. no two players with the same absolute colour preference meet (C3; its exception for the last round's topscorers is
   left out - they get the same weight as anybody, which can only cost a slightly larger score gap at the very top);
3. the smallest score differences inside pairs - the sum of their squares, so pairs stay in their score group and a
   floater meets the nearest group;
4. no player floats in the same direction twice in a row (a player paired down last round is not paired down again, one
   paired up is not paired up again);
5. colour preferences: a pair whose players want the same colour costs one (two if both preferences are strong);
6. the order inside a score group: the top half against the bottom half (S1 against S2: 1-5, 2-6...), and a floater is
   the lowest of the upper group meeting the highest of the lower.
Each level weighs more than every lower level can add up to over the whole round (_level_weights), so the order is
strict.

Colours (C.04.3 E): both preferences when they differ; otherwise the stronger preference (absolute > strong > mild);
with equal ones, the colours alternate from the last round the two had different colours; then the higher-ranked
player's preference; with no history at all (round one) the higher-ranked player has White on odd boards.

A player's preference: colour difference (whites minus blacks) below -1 or two Blacks in a row - White, absolute; above
1 or two Whites in a row - Black, absolute; -1 / +1 - strong; 0 - mild, the colour not played last; no games - none.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
from enum import IntEnum

import networkx as nx

# One point is two half-points: score differences are counted in half-points so every weight stays an integer.
HALF = 2


class Strength(IntEnum):
    """How strongly a player wants a colour (C.04.3 A.6)."""
    NONE = 0
    MILD = 1
    STRONG = 2
    ABSOLUTE = 3


@dataclass
class Entrant:
    """A player before the round: seed (a smaller seat is a higher seed), points, colours played, opponents, last float."""
    seat: int
    points: float = 0.0
    colours: list[str] = field(default_factory=list)
    opponents: set[int] = field(default_factory=set)
    # +1 - paired with a higher score last round (floated up), -1 - with a lower one (floated down), 0 - not at all.
    last_float: int = 0

    @property
    def preference(self) -> tuple[str | None, Strength]:
        """The colour this player wants and how strongly."""
        if not self.colours:
            return None, Strength.NONE
        difference = self.colours.count("w") - self.colours.count("b")
        last_two = self.colours[-2:]
        if difference < -1 or last_two == ["b", "b"]:
            return "w", Strength.ABSOLUTE
        if difference > 1 or last_two == ["w", "w"]:
            return "b", Strength.ABSOLUTE
        if difference == -1:
            return "w", Strength.STRONG
        if difference == 1:
            return "b", Strength.STRONG
        return ("b" if self.colours[-1] == "w" else "w"), Strength.MILD


@dataclass(frozen=True)
class Played:
    """A played game in the order of rounds: the seats as White and Black and White's score (1, 0.5 or 0)."""
    white: int
    black: int
    white_score: float


def entrants(seats: list[int], games: list[Played], standing: dict[int, float] | None = None) -> dict[int, Entrant]:
    """
    The players of the round from the games so far, replayed in order (the floats need the scores before each game).
    standing - the players' real points when the games alone do not tell them: a bye, or a game against a player no
    longer paired (flagged, withdrawn), whose game is left out of the replay but whose point the winner keeps.
    """
    people = {seat: Entrant(seat) for seat in seats}
    for game in games:
        white, black = people.get(game.white), people.get(game.black)
        if white is None or black is None:
            continue  # a game with a player who is not paired this round (withdrawn, flagged) shapes nobody's pairing
        before_white, before_black = white.points, black.points
        white.colours.append("w")
        black.colours.append("b")
        white.opponents.add(black.seat)
        black.opponents.add(white.seat)
        white.points += game.white_score
        black.points += 1 - game.white_score
        white.last_float = (before_black > before_white) - (before_black < before_white)
        black.last_float = (before_white > before_black) - (before_white < before_black)
    for seat, points in (standing or {}).items():
        if seat in people:
            people[seat].points = points
    return people


def _ranking(people: dict[int, Entrant]) -> list[Entrant]:
    """The players by points, then seed - the order of the score groups and of the boards."""
    return sorted(people.values(), key=lambda p: (-p.points, p.seat))


def _group_ranks(ranked: list[Entrant]) -> dict[int, tuple[int, int]]:
    """Each player's place inside their score group and the group's size."""
    groups: dict[float, list[int]] = {}
    for person in ranked:
        groups.setdefault(person.points, []).append(person.seat)
    return {seat: (index, len(members)) for members in groups.values() for index, seat in enumerate(members)}


def _penalties(a: Entrant, b: Entrant, ranks: dict[int, tuple[int, int]],
               avoid: Collection[frozenset[int]]) -> tuple[int, ...]:
    """The pair's penalty on each level of the criteria above, a the higher-ranked."""
    avoided = int(frozenset((a.seat, b.seat)) in avoid)
    preference_a, strength_a = a.preference
    preference_b, strength_b = b.preference
    rematch = int(b.seat in a.opponents)
    absolute_clash = int(preference_a is not None and preference_a == preference_b
                         and strength_a == strength_b == Strength.ABSOLUTE)
    gap = round(abs(a.points - b.points) * HALF)
    floats = 0
    if gap:
        upper, lower = (a, b) if a.points > b.points else (b, a)
        floats = int(upper.last_float < 0) + int(lower.last_float > 0)
    colour_clash = 0
    if preference_a is not None and preference_a == preference_b:
        colour_clash = 2 if min(strength_a, strength_b) >= Strength.STRONG else 1
    (rank_a, size_a), (rank_b, size_b) = ranks[a.seat], ranks[b.seat]
    if gap == 0:
        order = abs(abs(rank_b - rank_a) - size_a // 2)            # S1 against S2
    else:
        upper_rank, upper_size, lower_rank = ((rank_a, size_a, rank_b) if a.points > b.points
                                              else (rank_b, size_b, rank_a))
        order = (upper_size - 1 - upper_rank) + lower_rank          # lowest of the upper group, highest of the lower
    return avoided, rematch, absolute_clash, gap * gap, floats, colour_clash, order


def _level_weights(maxima: list[int], pairs: int) -> list[int]:
    """
    Weights of the levels, the strongest first: each is larger than everything the lower levels can add up to over the
    round's pairs, so a better level is never traded for any amount of the lower ones.
    """
    weights = [0] * len(maxima)
    reach = 0
    for level in range(len(maxima) - 1, -1, -1):
        weights[level] = reach + 1
        reach += weights[level] * maxima[level] * pairs
    return weights


def _colours(a: Entrant, b: Entrant, board: int) -> tuple[int, int]:
    """(White, Black) for a pair, a the higher-ranked (C.04.3 E)."""
    preference_a, strength_a = a.preference
    preference_b, strength_b = b.preference
    if preference_a is not None and preference_a != preference_b:
        return (a.seat, b.seat) if preference_a == "w" else (b.seat, a.seat)
    if preference_a is None and preference_b is not None:
        return (b.seat, a.seat) if preference_b == "w" else (a.seat, b.seat)
    if preference_a is not None and strength_a != strength_b:
        stronger, other = (a, b) if strength_a > strength_b else (b, a)
        wanted = stronger.preference[0]
        return (stronger.seat, other.seat) if wanted == "w" else (other.seat, stronger.seat)
    for colour_a, colour_b in zip(reversed(a.colours), reversed(b.colours), strict=False):
        if colour_a != colour_b:                                    # alternate from the last different round
            return (b.seat, a.seat) if colour_a == "w" else (a.seat, b.seat)
    if preference_a is not None:
        return (a.seat, b.seat) if preference_a == "w" else (b.seat, a.seat)
    return (a.seat, b.seat) if board % 2 == 0 else (b.seat, a.seat)


def pair_round(seats: list[int], games: list[Played], standing: dict[int, float] | None = None,
               avoid: Collection[frozenset[int]] = ()) -> list[tuple[int, int]]:
    """
    The pairs (White, Black) of the next round for an even number of seats, by board: the highest score first. The bye
    of an odd field is decided before (arena.py, the lowest-scored player without one); standing - see entrants; avoid -
    pairs of seats to keep apart while any other complete pairing exists (criterion 0).
    """
    avoid = frozenset(avoid)
    if len(seats) % 2:
        raise ValueError("an odd field needs its bye decided first")
    people = entrants(seats, games, standing)
    ranked = _ranking(people)
    ranks = _group_ranks(ranked)
    place = {person.seat: index for index, person in enumerate(ranked)}
    penalties = {(a.seat, b.seat): _penalties(a, b, ranks, avoid)
                 for i, a in enumerate(ranked) for b in ranked[i + 1:]}
    if not penalties:
        return []
    maxima = [max(values[level] for values in penalties.values()) for level in range(len(next(iter(penalties.values()))))]
    weights = _level_weights(maxima, len(seats) // 2)
    top = sum(weight * maximum for weight, maximum in zip(weights, maxima, strict=True)) + 1
    graph = nx.Graph()
    for (a, b), values in penalties.items():
        graph.add_edge(a, b, weight=top - sum(w * v for w, v in zip(weights, values, strict=True)))
    matching = nx.max_weight_matching(graph, maxcardinality=True)
    pairs = sorted((tuple(sorted((a, b), key=place.__getitem__)) for a, b in matching), key=lambda p: place[p[0]])
    return [_colours(people[a], people[b], board) for board, (a, b) in enumerate(pairs)]
