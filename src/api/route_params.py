"""
Shared types of route parameters (cold audit 17.12, task 39.93). A number in a path that reaches an INTEGER column must
fit PostgreSQL's int32: asyncpg refused a larger one with a DataError and the player got a 500 instead of a refusal.
RowId bounds a path number to [MIN_NUMERIC_ID, MAX_NUMERIC_ID] (src/core/public_ids.py): a number outside is a 422,
any number inside behaves as before (a missing record stays the route's own not-found). Query numbers carry their own
le=...; tests/test_route_int_bounds.py fails on any integer path or query parameter without an upper bound.
"""

from typing import Annotated

from fastapi import Path

from src.core.public_ids import MAX_NUMERIC_ID, MIN_NUMERIC_ID

# A record's number in a route path (a game, a club, a post...): within PostgreSQL's INTEGER.
RowId = Annotated[int, Path(ge=MIN_NUMERIC_ID, le=MAX_NUMERIC_ID)]
