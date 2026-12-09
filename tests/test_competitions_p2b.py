"""
Competition defects of the second cold pass, part 2 (task 45.17):
- B-13: the time-machine history counted a tournament the player had withdrawn from - the bots finish it, and the
  player's last row got a place - in "played" and in the best place, so walking away from a lost tournament could
  still show a podium. A withdrawn tournament is history of neither.
"""

from datetime import UTC, datetime

from src.models.tournament import Tournament, TournamentPlayer
from src.services import time_machine


async def _finished(db_session, user_id: int, key: str, place: int, withdrawn: bool) -> None:
    item = Tournament(owner_id=user_id, format="round_robin", size=4, status="finished", base_time_ms=300_000,
                      event_key=key, withdrawn_at=datetime(2026, 12, 1, tzinfo=UTC) if withdrawn else None)
    db_session.add(item)
    await db_session.flush()
    db_session.add(TournamentPlayer(tournament_id=item.id, seat=0, kind="user", user_id=user_id, place=place,
                                    rating=1500))
    await db_session.commit()


async def test_a_withdrawn_tournament_is_neither_played_nor_a_best_place(db_session, test_user_1):
    await _finished(db_session, test_user_1.id, "hastings_1895", place=3, withdrawn=False)
    await _finished(db_session, test_user_1.id, "hastings_1895", place=1, withdrawn=True)
    history = await time_machine._history(db_session, test_user_1.id)
    assert history["hastings_1895"] == {"active_id": None, "best_place": 3, "played": 1}


async def test_one_waiting_challenge_per_addressee_and_a_bounded_incoming_list(db_session, test_user_1, test_user_2,
                                                                               monkeypatch):
    """
    B-15: the per-author cap alone let one player fill another's list with the same invitation; the incoming list was
    unbounded with two queries per row. One waiting challenge per addressee; the list shows INCOMING_SHOWN.
    """
    import pytest

    from src.core.errors import DomainError
    from src.models.user import User
    from src.services import correspondence

    await correspondence.create_challenge(db_session, test_user_1, opponent=test_user_2.username, days=3, color="white")
    with pytest.raises(DomainError) as again:
        await correspondence.create_challenge(db_session, test_user_1, opponent=test_user_2.username, days=5,
                                              color="black")
    assert again.value.code == "correspondence_challenge_pending"

    monkeypatch.setattr(correspondence, "INCOMING_SHOWN", 2)
    others = [User(username=f"challenger{i}", hashed_password="pw") for i in range(3)]
    db_session.add_all(others)
    await db_session.commit()
    for other in others:
        await correspondence.create_challenge(db_session, other, opponent=test_user_2.username, days=3, color="white")
    incoming = (await correspondence.overview(db_session, test_user_2))["incoming"]
    assert [c["from"] for c in incoming] == ["challenger2", "challenger1"]
