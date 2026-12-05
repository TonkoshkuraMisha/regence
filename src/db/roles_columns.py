"""
The column names of every table, from the SQLAlchemy models (src/models): the read-only role's column grants are built
from them (src/db/roles.py, READONLY_HIDDEN_COLUMNS; run by scripts/db_roles.py). Kept apart from roles.py so the pure
rules there import no models.
"""

import src.models  # noqa: F401 - registers every table in the metadata
from src.models.base import Base


def model_columns() -> dict[str, list[str]]:
    """Table name -> its column names, in the models' order."""
    return {name: [column.name for column in table.columns] for name, table in Base.metadata.tables.items()}
