"""Database roles (task 35.13, src/db/roles.py): the statements each role gets, name and password safety, what is skipped."""

import pytest

from src.db.roles import APP_TABLE_RIGHTS, READONLY_TABLE_RIGHTS, Role, configured_roles, role_statements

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
