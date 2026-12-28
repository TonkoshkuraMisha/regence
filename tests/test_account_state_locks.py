"""
account_state.lock_open_accounts and hold_against_starts (task 39.218): the rules readable without PostgreSQL - which
accounts come back open, the empty round, the exclusive variant. The locks themselves (advisory and row, their order)
are proved on a real PostgreSQL in tests/integration/test_account_races.py; on SQLite they are no-ops.
"""
from datetime import UTC, datetime

from src.models.user import User
from src.services import account_state


async def _users(db_session, *names: str) -> list[User]:
    users = [User(username=name, hashed_password="pw") for name in names]
    db_session.add_all(users)
    await db_session.commit()
    return users


async def test_only_open_accounts_come_back(db_session):
    open_one, closing, deleted = await _users(db_session, "lock_open", "lock_closing", "lock_deleted")
    closing.deletion_requested_at = datetime.now(UTC)
    deleted.deleted_at = datetime.now(UTC)
    await db_session.commit()
    ids = [deleted.id, closing.id, open_one.id, open_one.id]
    assert await account_state.lock_open_accounts(db_session, ids) == {open_one.id}
    assert await account_state.lock_open_accounts(db_session, ids, exclusive=True) == {open_one.id}


async def test_a_round_without_players_reads_nothing(db_session):
    assert await account_state.lock_open_accounts(db_session, []) == set()


async def test_the_closing_s_hold_leaves_the_account_as_it_was(db_session):
    (user,) = await _users(db_session, "lock_holder")
    await account_state.hold_against_starts(db_session, user.id)
    assert await account_state.lock_open_accounts(db_session, [user.id]) == {user.id}
