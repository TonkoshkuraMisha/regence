"""
Shared types of route parameters and request-body numbers (cold audit 17.12, tasks 39.93 and 39.95). A number in a path
that reaches an INTEGER column must fit PostgreSQL's int32: asyncpg refused a larger one with a DataError and the player
got a 500 instead of a refusal. RowId bounds a path number to [MIN_NUMERIC_ID, MAX_NUMERIC_ID] (src/core/public_ids.py):
a number outside is a 422, any number inside behaves as before (a missing record stays the route's own not-found). Query
numbers carry their own le=...; a request model's integer field takes BodyInt / BodyCount or its own Field(le=...) the
same way (the service still checks the rule's own range and refuses with its own code). tests/test_route_int_bounds.py
fails on any integer path or query parameter or request-body field without an upper bound.
"""

from typing import Annotated

from fastapi import Path
from pydantic import Field

from src.core.public_ids import MAX_NUMERIC_ID, MIN_NUMERIC_ID

# A record's number in a route path (a game, a club, a post...): within PostgreSQL's INTEGER.
RowId = Annotated[int, Path(ge=MIN_NUMERIC_ID, le=MAX_NUMERIC_ID)]

# A number in a request body (a record's id, a choice, a count the service checks): within PostgreSQL's INTEGER.
BodyInt = Annotated[int, Field(ge=MIN_NUMERIC_ID, le=MAX_NUMERIC_ID)]

# A request-body number that is never negative (a time, a size, a version): from 0 to PostgreSQL's INTEGER maximum.
BodyCount = Annotated[int, Field(ge=0, le=MAX_NUMERIC_ID)]
