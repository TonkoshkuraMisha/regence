"""
The skill map's repertoire counts on PostgreSQL (01.12.2026): grouping by a repeated "interval_days >= :days" sent the
value as two separate parameters, and PostgreSQL refused the query ("must appear in the GROUP BY clause"), a 500 on the
skill map. The tests run on SQLite, which accepts it, so the query is compiled for PostgreSQL here: the GROUP BY names
the output columns and carries no parameter.
"""

from sqlalchemy.dialects import postgresql

from src.services.skills import openings_query


def test_repertoire_counts_group_by_output_columns_without_parameters():
    sql = str(openings_query(1).compile(dialect=postgresql.dialect()))
    group_by = sql.split("GROUP BY", 1)[1]
    assert group_by.strip() == "is_new, learned"
    assert "%(" not in group_by


async def test_repertoire_counts_by_state(db_session):
    from datetime import UTC, datetime

    from src.models.repertoire import Repertoire, RepertoireCard
    from src.models.user import User
    from src.services import skills
    from src.services.repertoire_drill import LEARNED_DAYS

    user = User(username="cards", hashed_password="x")
    db_session.add(user)
    await db_session.flush()
    repertoire = Repertoire(user_id=user.id, name="r", color="white")
    db_session.add(repertoire)
    await db_session.flush()
    now = datetime.now(UTC)
    db_session.add_all([
        RepertoireCard(repertoire_id=repertoire.id, position="a", interval_days=0),
        RepertoireCard(repertoire_id=repertoire.id, position="b", interval_days=1, first_reviewed_at=now),
        RepertoireCard(repertoire_id=repertoire.id, position="c", interval_days=LEARNED_DAYS, first_reviewed_at=now),
    ])
    await db_session.commit()
    assert await skills.openings(db_session, user.id) == {"repertoires": 1, "new": 1, "learning": 1, "learned": 1}
