"""
No implicit lazy loading (task 35.16, the standard's typing and data-access row): under asyncio a lazy load is a hidden
query in the middle of a request - it either fails (MissingGreenlet) or, worse, works and costs a round trip per row.
Every SQLAlchemy relationship therefore says how it loads: "raise" (load it explicitly where needed) or an eager
strategy chosen on purpose. The default "select" fails here.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import RelationshipProperty

import src.models  # noqa: F401 - registers every mapper
from src.models.base import Base
from src.models.game import Game, GameStatus

# Strategies that never run a hidden query on attribute access: refuse it, or load eagerly with the parent.
ALLOWED = {"raise", "raise_on_sql", "selectin", "joined", "subquery", "immediate"}


def _relationships() -> list[RelationshipProperty]:
    # Sorted: the registry's mappers are a frozenset, ordered by the objects' addresses, and every pytest-xdist worker
    # must collect the same tests in the same order - an import that moved the allocations broke train 173's collection.
    return sorted((rel for mapper in Base.registry.mappers for rel in mapper.relationships), key=str)


def test_there_are_relationships_to_check():
    assert len(_relationships()) >= 5


@pytest.mark.parametrize("rel", _relationships(), ids=lambda rel: str(rel))
def test_relationship_does_not_load_lazily(rel):
    assert rel.lazy in ALLOWED, f"{rel} loads lazily ({rel.lazy!r}); use lazy='raise' and load it explicitly"


async def test_touching_an_unloaded_relationship_raises(db_session, test_user_1, test_user_2):
    """A stored game read back without loading its players refuses the hidden query instead of running it."""
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180_000, increment_ms=2_000, is_rated=True)
    db_session.add(game)
    await db_session.commit()
    game = (await db_session.execute(select(Game).where(Game.id == game.id).execution_options(
        populate_existing=True))).scalar_one()
    with pytest.raises(InvalidRequestError, match="lazy='raise'"):
        _ = game.white_player
