"""Database roles (task 35.13, src/db/roles.py): the statements each role gets, name and password safety, what is skipped."""

import re

import pytest

from src.db.roles import (
    APP_TABLE_RIGHTS,
    READONLY_HIDDEN_COLUMNS,
    READONLY_HIDDEN_TABLES,
    READONLY_TABLE_RIGHTS,
    Role,
    configured_roles,
    role_statements,
)
from src.db.roles_columns import model_columns

APP = Role("regence_app", "s3cret", APP_TABLE_RIGHTS, "USAGE, SELECT, UPDATE")
READONLY = Role("regence_ro", "r0", READONLY_TABLE_RIGHTS, "SELECT")


def test_the_app_role_gets_rows_and_the_reader_only_select():
    sql = "\n".join(role_statements("regence_user", "regence_db", [APP, READONLY]))
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO regence_app" in sql
    assert "GRANT SELECT ON ALL TABLES IN SCHEMA public TO regence_ro" in sql
    # Tables of future migrations are reachable at once.
    assert ("ALTER DEFAULT PRIVILEGES FOR ROLE regence_user IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE "
            "ON TABLES TO regence_app") in sql
    # No role but the owner may create objects; the roles cannot create databases or roles.
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in sql
    assert "NOSUPERUSER NOCREATEDB NOCREATEROLE" in sql
    for forbidden in ("CREATE ON SCHEMA public TO", "ALL PRIVILEGES", "TRUNCATE", "REFERENCES"):
        assert forbidden not in sql


def test_a_rerun_is_safe_the_role_is_created_only_when_missing():
    sql = role_statements("owner", "db", [APP])[1]
    assert "IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'regence_app') THEN CREATE ROLE regence_app" in sql


def test_a_password_with_quotes_stays_a_literal():
    statement = role_statements("owner", "db", [Role("app", "it's'; DROP TABLE users; --", APP_TABLE_RIGHTS, "SELECT")])[2]
    assert statement.endswith("PASSWORD 'it''s''; DROP TABLE users; --'")


@pytest.mark.parametrize("bad", ["App", "app-role", "app; DROP", "", "1app"])
def test_only_plain_identifiers_are_accepted(bad):
    with pytest.raises(ValueError):
        role_statements("owner", "db", [Role(bad, "pw", APP_TABLE_RIGHTS, "SELECT")])


def test_a_role_cannot_be_the_owner():
    with pytest.raises(ValueError):
        role_statements("regence_app", "db", [APP])


def test_roles_without_a_name_or_password_are_not_created():
    assert configured_roles("", "", "", "") == []
    assert [r.name for r in configured_roles("regence_app", "pw", "regence_ro", "")] == ["regence_app"]
    assert [r.table_rights for r in configured_roles("a", "1", "b", "2")] == [APP_TABLE_RIGHTS, READONLY_TABLE_RIGHTS]


# --- The read-only role and secrets (cold audit, task 39.18) -----------------------------------------------------------

# A column name that holds a secret or a personal address; every such column must be hidden from the read-only role.
_SECRET_NAME = re.compile(r"password|secret|recovery|guardian_hash|token|^email$|^endpoint$|^p256dh$|^auth$|"
                          r"^message_text$|^payload$|^subject$|^ip|member_id|amount|^code$")
# Reviewed non-secret columns the pattern would catch: an OAuth provider's name is not its subject; token_version is a
# counter; a report's subject is what is reported (a code), not a person; achievement and invite codes are public names.
_REVIEWED = {"users.token_version", "reports.subject", "user_achievements.code"}


def test_the_reader_does_not_get_the_secret_tables_or_columns():
    reader = next(role for role in configured_roles("app", "a", "regence_ro", "r") if role.name == "regence_ro")
    sql = role_statements("owner", "db", [reader], model_columns())
    for table in READONLY_HIDDEN_TABLES:
        assert f"REVOKE ALL ON {table} FROM regence_ro" in sql
    grant = next(s for s in sql if s.startswith("GRANT SELECT (") and s.endswith("ON users TO regence_ro"))
    granted = set(grant[len("GRANT SELECT ("):grant.index(")")].split(", "))
    assert granted == set(model_columns()["users"]) - set(READONLY_HIDDEN_COLUMNS["users"])
    assert sql.index("REVOKE ALL ON users FROM regence_ro") < sql.index(grant)  # the table grant goes first


def test_without_the_columns_the_reader_is_refused_rather_than_exposed():
    reader = next(role for role in configured_roles("app", "a", "regence_ro", "r") if role.name == "regence_ro")
    with pytest.raises(ValueError):
        role_statements("owner", "db", [reader])


def test_every_secret_column_in_the_models_is_hidden_from_the_reader():
    """A guard: a new password, token or address column must be added to READONLY_HIDDEN_* (src/db/roles.py)."""
    exposed = [f"{table}.{column}" for table, columns in model_columns().items() if table not in READONLY_HIDDEN_TABLES
               for column in columns
               if _SECRET_NAME.search(column) and column not in READONLY_HIDDEN_COLUMNS.get(table, ())
               and f"{table}.{column}" not in _REVIEWED]
    assert exposed == []


def test_a_renamed_hidden_table_or_column_is_refused_not_silently_exposed():
    reader = Role("regence_ro", "r", READONLY_TABLE_RIGHTS, "SELECT", hidden_tables=("gone_table",))
    with pytest.raises(ValueError):
        role_statements("owner", "db", [reader], model_columns())
    reader = Role("regence_ro", "r", READONLY_TABLE_RIGHTS, "SELECT", hidden_columns=(("users", ("old_secret",)),))
    with pytest.raises(ValueError):
        role_statements("owner", "db", [reader], model_columns())


def test_no_migration_creates_a_view():
    """A view runs with its owner's rights: a SELECT grant on it would read around the hidden columns."""
    from pathlib import Path

    versions = Path(__file__).resolve().parent.parent / "migrations" / "versions"
    assert not [p.name for p in versions.glob("*.py") if re.search(r"create\s+(materialized\s+)?view",
                                                                     p.read_text(encoding="utf-8"), re.I)]
