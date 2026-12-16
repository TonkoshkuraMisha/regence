"""
Tie-breaks of a custom Swiss (task 47.3; owner decision of 10.12.2026, docs/owner-decisions/README.md sections 15.2 and
15.6, after FIDE's tie-break regulations C.07): pure functions without a database, so plain tests check them;
src/services/arena.py (ranked) orders a custom Swiss's table by them, in the order its organiser chose
(events.tiebreaks, checked by event_rules.check_tiebreaks; the default is DEFAULT_ORDER).

A tie-break is one entry of TIEBREAKS - its code and the function that gives every player a number, the larger the
better. A new one is a new entry here and its label in the client catalogues (rule "extend with data").

What counts, for all of them: the points are game points (1, 1/2, 0); a game closed without a result ("*") is not a
game. Byes - the odd field's bye and a round the player asked to sit out - are rounds without an opponent:

- buchholz: the sum of the final points of the player's opponents; each bye counts as an opponent with the player's own
  points, so a bye neither lifts nor lowers it (the "virtual opponent" idea of the FIDE regulations, simplified - their
  exact formula for unplayed rounds is left out). A round the player did not take part in at all (a late entry, after
  leaving) adds nothing;
- buchholz_cut1: the same without the single lowest contribution (one bad opponent does not decide); a single
  contribution leaves 0;
- sonneborn_berger: for every game, the opponent's final points times the player's result (a win - all, a draw - half);
  a bye has no opponent to weigh and adds nothing;
- wins: games won - over the board or by an opponent's forfeit for being busy in another game (recorded as 1-0 / 0-1,
  owner decision 15.12.2026, arena._score_unplayed; cold audit 16.12 found the old "over the board only" wording); a bye
  is not a win;
- direct_encounter: within a group of players in the standings with the same points, the points each scored against
  the others of the group - only when every two of them have met; otherwise nobody in the group gets it (0), as in the
  regulations. The group is formed by points alone, not by the tie-breaks before this one (simplified); a player left
  out of the places (unfair play, a closed account) is in no group, though their games count for the others' Buchholz.
"""

from collections.abc import Callable
from dataclasses import InitVar, dataclass, field


@dataclass(frozen=True)
class Game:
    """A finished game: White, Black and White's score (1, 0.5 or 0)."""
    white: int
    black: int
    white_score: float


@dataclass
class Field:
    """
    Everything the tie-breaks read: each player's points and byes, the played games and who is in the standings. The
    games are indexed by player once (the arena page polls the table, so every tie-break must not scan every game).
    """
    points: dict[int, float]
    games: list[Game]
    # Byes of each player (both kinds), counted as rounds against a virtual opponent with the player's own points.
    byes: dict[int, int] = field(default_factory=dict)
    # The players in the places (player_kinds.standing_players); None - everyone in points.
    standing: InitVar[set[int] | None] = None
    placed: set[int] = field(init=False)
    _results: dict[int, list[tuple[int, float]]] = field(init=False, repr=False)

    def __post_init__(self, standing: set[int] | None) -> None:
        self.placed = set(self.points) if standing is None else standing & set(self.points)
        self._results = {}
        for g in self.games:
            self._results.setdefault(g.white, []).append((g.black, g.white_score))
            self._results.setdefault(g.black, []).append((g.white, 1.0 - g.white_score))

    def results(self, player: int) -> list[tuple[int, float]]:
        """(opponent, the player's score) of every game of the player."""
        return self._results.get(player, [])


def _contributions(f: Field, player: int) -> list[float]:
    """What each round adds to the player's Buchholz: an opponent's points, a bye the player's own."""
    own = f.points.get(player, 0.0)
    return [f.points.get(opponent, 0.0) for opponent, _ in f.results(player)] + [own] * f.byes.get(player, 0)


def buchholz(f: Field) -> dict[int, float]:
    return {p: sum(_contributions(f, p)) for p in f.points}


def buchholz_cut1(f: Field) -> dict[int, float]:
    out = {}
    for p in f.points:
        parts = _contributions(f, p)
        out[p] = sum(parts) - min(parts) if parts else 0.0
    return out


def sonneborn_berger(f: Field) -> dict[int, float]:
    return {p: sum(f.points.get(opponent, 0.0) * score for opponent, score in f.results(p)) for p in f.points}


def wins(f: Field) -> dict[int, float]:
    return {p: float(sum(1 for _, score in f.results(p) if score == 1.0)) for p in f.points}


def direct_encounter(f: Field) -> dict[int, float]:
    out = {p: 0.0 for p in f.points}
    groups: dict[float, list[int]] = {}
    for p in f.placed:
        groups.setdefault(f.points[p], []).append(p)
    for group in groups.values():
        if len(group) < 2:
            continue
        members = set(group)
        scored = {p: 0.0 for p in group}
        met: set[frozenset[int]] = set()
        for p in group:
            for opponent, score in f.results(p):
                if opponent in members:
                    met.add(frozenset((p, opponent)))
                    scored[p] += score
        pairs = len(group) * (len(group) - 1) // 2
        if len(met) == pairs:
            out.update(scored)
    return out


# Every tie-break by its code; the client shows its label (events.tiebreaks.<code>).
TIEBREAKS: dict[str, Callable[[Field], dict[int, float]]] = {
    "buchholz_cut1": buchholz_cut1,
    "buchholz": buchholz,
    "sonneborn_berger": sonneborn_berger,
    "wins": wins,
    "direct_encounter": direct_encounter,
}
# The order when the organiser chose none (section 15.6): Buchholz cut by one, Buchholz, Sonneborn-Berger, wins, the
# direct encounter.
DEFAULT_ORDER: tuple[str, ...] = ("buchholz_cut1", "buchholz", "sonneborn_berger", "wins", "direct_encounter")


def stored_order(stored: str, event_format: str) -> tuple[str, ...]:
    """
    The tie-breaks of a tournament from its stored value (events.tiebreaks): a Swiss's codes in order - the default when
    none were stored (a tournament announced before task 47.3) - and none for another format.
    """
    if event_format != "swiss":
        return ()
    codes = tuple(code for code in stored.split(",") if code in TIEBREAKS)
    return codes or DEFAULT_ORDER


def compute(f: Field, order: tuple[str, ...]) -> dict[int, dict[str, float]]:
    """Each player's value of every tie-break in the order (code -> value), for the ranking key and the table."""
    values = {code: TIEBREAKS[code](f) for code in order}
    return {p: {code: values[code][p] for code in order} for p in f.points}


def ranking_key(points: float, values: dict[str, float], order: tuple[str, ...]) -> tuple[float, ...]:
    """The sort key of a player (smaller sorts first): points, then the tie-breaks in the organiser's order."""
    return (-points, *(-values[code] for code in order))
