"""
Least privilege in the database (task 35.13, standard section 10: "separate database roles for the app, migrations and
read-only analytics").

Three roles:
- the owner (POSTGRES_USER): owns the schema; only migrations and service scripts connect as it (the migrate and
  backup services);
- the application role (POSTGRES_APP_USER): reads and changes rows - SELECT, INSERT, UPDATE, DELETE on every table and
  the sequences - and nothing else: it cannot create, alter or drop a table, so a flaw in the API cannot change the
  schema or drop data wholesale;
- the read-only role (POSTGRES_READONLY_USER): SELECT only, for analytics and support queries - and not on secrets
  (cold audit, task 39.18): the tables of READONLY_HIDDEN_TABLES are closed to it, and on the tables of
  READONLY_HIDDEN_COLUMNS it reads every column but those (a column grant built from the model's columns, passed in by
  scripts/db_roles.py). A new column of such a table is readable after the next run of the script; a new secret column
  must be added here (tests/test_db_roles.py fails on an unlisted one).

Pure rules: role_statements builds the SQL (idempotent - a rerun updates the password and the grants), the script
scripts/db_roles.py runs it as the owner after the migrations. Default privileges make the tables a future migration
creates reachable at once. Role names are plain identifiers, passwords become string literals with the quotes doubled
(standard_conforming_strings, on by default since PostgreSQL 9.1).
"""

import re
from dataclasses import dataclass

# A role or database name the statements accept: a lower-case SQL identifier (no quoting needed, nothing to escape).
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")

# What each kind of role may do with the tables and the sequences of the public schema.
APP_TABLE_RIGHTS = "SELECT, INSERT, UPDATE, DELETE"
APP_SEQUENCE_RIGHTS = "USAGE, SELECT, UPDATE"
READONLY_TABLE_RIGHTS = "SELECT"
READONLY_SEQUENCE_RIGHTS = "SELECT"
# Tables the read-only role does not read at all: one-time link hashes and addresses, push endpoints with their keys,
# private messages between players, beta invitation codes (a code is a credential to register) and payment events.
READONLY_HIDDEN_TABLES = ("email_tokens", "push_subscriptions", "direct_messages", "invites", "patreon_events")
# Columns the read-only role does not read: password and guardian-code hashes, the e-mail, the two-step secret and the
# recovery code hashes; a Google account's stable id; the quoted private message of a report; notification payloads
# (they may quote messages and names). Review of #534.
READONLY_HIDDEN_COLUMNS: dict[str, tuple[str, ...]] = {
    "users": ("hashed_password", "kid_guardian_hash", "email", "totp_secret_enc", "totp_recovery"),
    "oauth_identities": ("subject",),
    "reports": ("message_text",),
    "notifications": ("payload",),
}


@dataclass(frozen=True)
class Role:
    """A login role and the rights it gets on the public schema."""
    name: str
    password: str
    table_rights: str
    sequence_rights: str
    # What stays closed to this role even with table_rights on every table (the read-only role's secrets).
    hidden_tables: tuple[str, ...] = ()
    hidden_columns: tuple[tuple[str, tuple[str, ...]], ...] = ()


def _identifier(name: str) -> str:
    if not _IDENTIFIER.match(name):
        raise ValueError(f"not a plain SQL identifier: {name!r}")
    return name


def _literal(text: str) -> str:
    if "\x00" in text:
        raise ValueError("a password cannot contain a NUL character")
    return "'" + text.replace("'", "''") + "'"


def role_statements(owner: str, database: str, roles: list[Role],
                    table_columns: dict[str, list[str]] | None = None) -> list[str]:
    """
    The SQL that creates or updates the roles and grants them their rights; run by the owner. table_columns - every
    table's column names (from the models): a role with hidden columns reads the rest of such a table through a column
    grant; a table missing from it is a ValueError (fail-closed: no grant that might expose a secret).
    """
    owner, database = _identifier(owner), _identifier(database)
    statements = [
        # Nobody but the owner creates objects in the schema (PostgreSQL before 15 let every role do it).
        "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
    ]
    for role in roles:
        name = _identifier(role.name)
        if name == owner:
            raise ValueError("the application and read-only roles must differ from the owner")
        statements += [
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{name}') "
            f"THEN CREATE ROLE {name}; END IF; END $$",
            f"ALTER ROLE {name} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD {_literal(role.password)}",
            f"GRANT CONNECT ON DATABASE {database} TO {name}",
            f"GRANT USAGE ON SCHEMA public TO {name}",
            f"GRANT {role.table_rights} ON ALL TABLES IN SCHEMA public TO {name}",
            f"GRANT {role.sequence_rights} ON ALL SEQUENCES IN SCHEMA public TO {name}",
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public GRANT {role.table_rights} ON TABLES TO {name}",
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public GRANT {role.sequence_rights} ON SEQUENCES TO {name}",
        ]
        for table in role.hidden_tables:
            if table_columns is not None and table not in table_columns:
                raise ValueError(f"hidden table {table!r} is not in the models (renamed?)")
            statements.append(f"REVOKE ALL ON {_identifier(table)} FROM {name}")
        for table, hidden in role.hidden_columns:
            columns = (table_columns or {}).get(table)
            if not columns:
                raise ValueError(f"the columns of {table!r} are needed to hide {hidden!r}")
            if missing := set(hidden) - set(columns):
                raise ValueError(f"hidden columns {sorted(missing)} are not in {table!r} (renamed?)")
            visible = ", ".join(_identifier(column) for column in columns if column not in hidden)
            statements += [f"REVOKE ALL ON {_identifier(table)} FROM {name}",
                           f"GRANT SELECT ({visible}) ON {_identifier(table)} TO {name}"]
    return statements


def configured_roles(app_user: str, app_password: str, readonly_user: str, readonly_password: str) -> list[Role]:
    """The roles the settings ask for: a role with an empty name or password is not created."""
    roles = []
    if app_user and app_password:
        roles.append(Role(app_user, app_password, APP_TABLE_RIGHTS, APP_SEQUENCE_RIGHTS))
    if readonly_user and readonly_password:
        roles.append(Role(readonly_user, readonly_password, READONLY_TABLE_RIGHTS, READONLY_SEQUENCE_RIGHTS,
                          hidden_tables=READONLY_HIDDEN_TABLES, hidden_columns=tuple(READONLY_HIDDEN_COLUMNS.items())))
    return roles
