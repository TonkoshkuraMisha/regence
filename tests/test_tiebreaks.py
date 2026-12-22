"""
Tie-breaks of a custom Swiss, task 47.3 (FIDE C.07 after section 15.6 of docs/owner-decisions/README.md): the pure
values on a field worked out by hand (src/services/tiebreaks.py), the organiser's order checked and stored at creation,
the card naming it, and the table of a custom Swiss ranked by it (src/services/arena.py, ranked_with_tiebreaks) while
a site arena keeps its own rule.
"""

from datetime import UTC, datetime, timedelta

import pytest

from src.core.config import settings
from src.core.errors import DomainError
from src.models.arena import Arena, ArenaPlayer
from src.models.event import Event
from src.models.user import User
from src.services import arena, event_rules, tiebreaks
from src.services.arena_results import PlayedGame

API = "/api/v1/events"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def events_on(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)


# Four players, two rounds: 1 beat 2, 3 beat 4; then 1 drew 3, 2 beat 4. Points: 1 and 3 - 1.5, 2 - 1, 4 - 0.
FOUR = tiebreaks.Field(points={1: 1.5, 2: 1.0, 3: 1.5, 4: 0.0},
                       games=[tiebreaks.Game(1, 2, 1.0), tiebreaks.Game(3, 4, 1.0),
                              tiebreaks.Game(1, 3, 0.5), tiebreaks.Game(2, 4, 1.0)])


def test_the_values_of_a_small_field_worked_out_by_hand():
    values = tiebreaks.compute(FOUR, tiebreaks.DEFAULT_ORDER)
    assert values[1] == {"buchholz_cut1": 1.5, "buchholz": 2.5, "sonneborn_berger": 1.75, "wins": 1.0,
                         "direct_encounter": 0.5}
    assert values[3] == {"buchholz_cut1": 1.5, "buchholz": 1.5, "sonneborn_berger": 0.75, "wins": 1.0,
                         "direct_encounter": 0.5}
    assert values[4]["buchholz"] == 2.5 and values[4]["wins"] == 0.0
    order = sorted(FOUR.points, key=lambda p: tiebreaks.ranking_key(FOUR.points[p], values[p], tiebreaks.DEFAULT_ORDER))
    assert order[:2] == [1, 3]           # tied on points and Buchholz cut by one, Buchholz decides


def test_a_bye_counts_as_an_opponent_with_the_players_own_points():
    f = tiebreaks.Field(points={1: 2.0, 2: 1.0}, games=[tiebreaks.Game(1, 2, 1.0)], byes={1: 1})
    assert tiebreaks.buchholz(f)[1] == 1.0 + 2.0
    assert tiebreaks.buchholz_cut1(f)[1] == 2.0           # the lowest contribution (the opponent's 1) left out
    assert tiebreaks.wins(f)[1] == 1.0                    # a bye is not a win


def test_cut_one_of_a_single_game_leaves_nothing():
    """A late entrant with one game is not ahead on the cut Buchholz of a player with two (review of 47.3b)."""
    f = tiebreaks.Field(points={1: 1.0, 2: 0.5, 3: 1.0, 4: 1.5}, games=[
        tiebreaks.Game(1, 2, 1.0), tiebreaks.Game(3, 2, 1.0), tiebreaks.Game(3, 4, 0.0)])
    assert tiebreaks.buchholz_cut1(f)[1] == 0.0                      # one contribution (0.5): nothing left
    assert tiebreaks.buchholz_cut1(f)[3] == 1.5                      # contributions 0.5 and 1.5, the lowest left out


def test_a_player_out_of_the_places_does_not_block_the_direct_encounter():
    """A flagged player on the same points who met nobody of the group must not void it (review of 47.3b)."""
    f = tiebreaks.Field(points={1: 1.0, 2: 1.0, 3: 1.0, 4: 0.0},
                        games=[tiebreaks.Game(1, 2, 1.0), tiebreaks.Game(2, 1, 1.0), tiebreaks.Game(3, 4, 1.0)],
                        standing={1, 2, 4})
    values = tiebreaks.direct_encounter(f)
    assert (values[1], values[2], values[3]) == (1.0, 1.0, 0.0)
    assert tiebreaks.buchholz(f)[4] == 1.0                           # the flagged player still counts for opponents


def test_the_direct_encounter_needs_every_tied_pair_to_have_met():
    f = tiebreaks.Field(points={1: 1.0, 2: 1.0, 3: 1.0},
                        games=[tiebreaks.Game(1, 2, 1.0), tiebreaks.Game(3, 9, 1.0), tiebreaks.Game(9, 2, 0.0)])
    assert tiebreaks.direct_encounter(f) == {1: 0.0, 2: 0.0, 3: 0.0}     # 3 met neither 1 nor 2


def test_the_organisers_order_is_checked_and_defaults():
    assert event_rules.check_tiebreaks("swiss", ()) == tiebreaks.DEFAULT_ORDER
    assert event_rules.check_tiebreaks("swiss", ("wins", "buchholz")) == ("wins", "buchholz")
    for wrong in (("wins", "wins"), ("rating",)):
        with pytest.raises(DomainError) as refused:
            event_rules.check_tiebreaks("swiss", wrong)
        assert refused.value.code == "event_tiebreaks_invalid"
    with pytest.raises(DomainError):
        event_rules.check_tiebreaks("arena", ("wins",))                 # an arena ranks by its own rule
    assert tiebreaks.stored_order("", "swiss") == tiebreaks.DEFAULT_ORDER   # announced before 47.3
    assert tiebreaks.stored_order("wins,gone", "swiss") == ("wins",)
    assert tiebreaks.stored_order("wins", "arena") == ()


def _announce(client, token: str, **changes):
    start = datetime.now(UTC) + timedelta(minutes=10)
    body = {"format": "swiss", "title": "Club Friday", "base_time_ms": 180_000, "increment_ms": 2_000,
            "starts_at": start.isoformat(), "max_players": 16, "rounds": 5, **changes}
    return client.post(API, json=body, headers=auth(token))


def test_the_card_names_the_chosen_order(client, token_user_1):
    refused = _announce(client, token_user_1, tiebreaks=["elo"])       # first: a newcomer has one tournament ahead
    assert (refused.status_code, refused.json()["detail"]["code"]) == (400, "event_tiebreaks_invalid")
    made = _announce(client, token_user_1, tiebreaks=["sonneborn_berger", "wins"])
    assert made.status_code == 201, made.text
    assert made.json()["tiebreaks"] == ["sonneborn_berger", "wins"]


async def _field(db_session, names_scores: list[tuple[str, int]], arena_row: Arena) -> dict[str, User]:
    users = {name: User(username=name, hashed_password="x") for name, _ in names_scores}
    db_session.add_all(users.values())
    await db_session.flush()
    db_session.add_all(ArenaPlayer(arena_id=arena_row.id, user_id=users[name].id, score=score, games=2, rating=1500,
                                   joined_at=datetime.now(UTC) + timedelta(seconds=i))
                       for i, (name, score) in enumerate(names_scores))
    await db_session.commit()
    return users


async def test_a_custom_swiss_is_ranked_by_its_tiebreaks_and_a_site_arena_by_performance(db_session, test_user_1):
    start = datetime.now(UTC) - timedelta(hours=1)
    rows = {}
    for kind in ("custom", "site"):
        row = Arena(schedule_key=None if kind == "custom" else f"tb-{kind}", base_time_ms=180_000, increment_ms=0,
                    starts_at=start, ends_at=start + timedelta(hours=2), format="swiss", rounds=2, current_round=2)
        db_session.add(row)
        await db_session.flush()
        rows[kind] = row
    db_session.add(Event(arena_id=rows["custom"].id, organizer_id=test_user_1.id, title="Club Friday",
                         max_players=8, tiebreaks="sonneborn_berger"))
    await db_session.commit()
    win = arena.points(1.0, 0)
    for kind, row in rows.items():
        u = await _field(db_session, [(f"{kind}A", int(1.5 * win)), (f"{kind}B", win), (f"{kind}C", int(1.5 * win)),
                                      (f"{kind}D", 0)], row)
        a, b, c, d = (u[f"{kind}{x}"].id for x in "ABCD")
        played = [PlayedGame(a, b, "1-0", win, 0, False, False, 40), PlayedGame(c, d, "1-0", win, 0, False, False, 40),
                  PlayedGame(c, a, "1/2-1/2", win // 2, win // 2, False, False, 40),
                  PlayedGame(b, d, "1-0", win, 0, False, False, 40)]
        ranked, values = await arena.ranked_with_tiebreaks(db_session, row.id, played)
        if kind == "custom":
            assert [p.user_id for p, _, _ in ranked][:2] == [a, c]          # Sonneborn-Berger 1.75 against 0.75
            assert values[a] == {"sonneborn_berger": 1.75}
        else:
            assert values == {}                                            # the site's Swiss keeps its own rule
    # Task 46.6: the page names the whole order - the organiser's tie-breaks first, then every arena's own.
    assert await arena.tiebreak_codes(db_session, rows["custom"].id) == [
        "sonneborn_berger", "performance", "fewer_games", "joined_first"]
    assert await arena.tiebreak_codes(db_session, rows["site"].id) == list(arena.ARENA_TIEBREAKS)
