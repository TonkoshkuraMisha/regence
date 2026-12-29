"""
db_key_broken (src/db/session.py, task 39.227): a refused write is matched to one unique key through SQLAlchemy's
wrapping - IntegrityError.orig is the adapter's error, whose __cause__ is asyncpg's UniqueViolationError carrying
constraint_name. Another key, or SQLite's error that names none, is not that key, so its caller re-raises it.
"""

import sqlite3

from sqlalchemy.exc import IntegrityError

from src.db.session import db_key_broken


class _UniqueViolation(Exception):
    """asyncpg's error: the broken key's name."""

    def __init__(self, constraint_name: str) -> None:
        super().__init__("duplicate key value violates unique constraint")
        self.constraint_name = constraint_name


def _wrapped(driver: BaseException) -> IntegrityError:
    adapter = Exception("the dialect's adapted error")
    adapter.__cause__ = driver
    return IntegrityError("UPDATE users", {}, adapter)


def test_the_named_key_is_recognised_through_the_wrapping():
    assert db_key_broken(_wrapped(_UniqueViolation("ix_users_email")), "ix_users_email")


def test_another_key_is_not_the_named_one():
    assert not db_key_broken(_wrapped(_UniqueViolation("uq_oauth_identity_user")), "ix_users_email")


def test_sqlites_error_names_no_key():
    assert not db_key_broken(IntegrityError("UPDATE users", {}, sqlite3.IntegrityError("UNIQUE constraint failed")),
                             "ix_users_email")
