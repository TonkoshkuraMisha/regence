"""
Two-step sign-in (task 35.13, standard section 10: 2FA mandatory for moderators): the TOTP rules against the RFC 6238
test vectors, the encryption of the secret, the whole path over HTTP (setup, sign-in with a code, a replayed code,
a recovery code, turning it off) and the moderator role that acts only with the two-step setup the owner endorsed on
appointment (task 39.1).
"""

import base64
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_object_session

from src.core import secret_box, totp
from src.core.config import settings
from src.core.errors import DomainError
from src.core.security import create_user_token, get_password_hash
from src.models.user import User
from src.services import two_factor

# The owner's reset script (task 39.7), loaded by path: scripts/ is not a package.
RESET_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reset_two_factor.py"
MAKE_MODERATOR_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "make_moderator.py"

LOGIN = "/api/v1/auth/login"
API = "/api/v1/auth/2fa"
PASSWORD = "correct-horse-1"
# RFC 6238 appendix B: the public SHA-1 test seed "12345678901234567890", in base32 as an authenticator takes it
# (computed, so no key-like literal sits in the code).
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


# --- Pure rules ------------------------------------------------------------------------------------

@pytest.mark.parametrize(("unix_time", "code"), [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"),
                                                 (2000000000, "279037")])
def test_codes_match_the_rfc_6238_vectors(unix_time, code):
    # The RFC lists 8-digit codes; an authenticator shows their last 6 digits.
    assert totp.code_at(RFC_SECRET, totp.step_of(unix_time)) == code


def test_a_code_is_accepted_one_step_either_side_and_not_further():
    now = 1_700_000_000
    step = totp.step_of(now)
    for drift in (-1, 0, 1):
        assert totp.matching_step(RFC_SECRET, totp.code_at(RFC_SECRET, step + drift), now) == step + drift
    assert totp.matching_step(RFC_SECRET, totp.code_at(RFC_SECRET, step + 2), now) is None
    assert totp.matching_step(RFC_SECRET, "12 34 5x", now) is None


def test_the_link_names_the_site_and_the_player():
    uri = totp.otpauth_uri(RFC_SECRET, "Kosh")
    assert uri.startswith("otpauth://totp/Regence%3AKosh?") and f"secret={RFC_SECRET}" in uri and "issuer=Regence" in uri


def test_the_secret_is_stored_encrypted_and_only_this_key_opens_it(monkeypatch):
    sealed = secret_box.seal(RFC_SECRET)
    assert RFC_SECRET not in sealed and secret_box.open_sealed(sealed) == RFC_SECRET
    monkeypatch.setattr(settings, "SECRET_KEY", "another-secret-key-of-thirty-two-chars!")
    assert secret_box.open_sealed(sealed) is None


# --- Over HTTP -------------------------------------------------------------------------------------

@pytest.fixture
async def player(db_session):
    user = User(username="Guarded", username_key="guarded", hashed_password=get_password_hash(PASSWORD))
    db_session.add(user)
    await db_session.commit()
    return user


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_user_token(user)}"}


def _current_code(secret: str, steps_ahead: int = 0) -> str:
    return totp.code_at(secret, totp.step_of(time.time()) + steps_ahead)


def _login(client, otp: str | None = None):
    form = {"username": "Guarded", "password": PASSWORD}
    if otp is not None:
        form["otp"] = otp
    return client.post(LOGIN, data=form)


async def _turn_on(client, player) -> tuple[str, list[str]]:
    setup = client.post(f"{API}/setup", headers=_headers(player), json={"password": PASSWORD})
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    assert setup.json()["otpauth_uri"].startswith("otpauth://totp/")
    wrong = client.post(f"{API}/enable", headers=_headers(player), json={"code": "000000"})
    assert wrong.status_code == 400 and wrong.json()["detail"]["code"] == "two_factor_invalid"
    enabled = client.post(f"{API}/enable", headers=_headers(player), json={"code": _current_code(secret)})
    assert enabled.status_code == 200
    # Turning it on revoked every earlier token (task 39.4): later requests use the new token version - read as the
    # server stored it, not assigned here (an assignment is a pending change the tests' next refresh would drop, which
    # the re-read guard reports, task 39.152).
    version_before = player.token_version or 0
    await async_object_session(player).refresh(player)
    assert player.token_version == version_before + 1
    return secret, enabled.json()["recovery_codes"]


async def test_turning_it_on_revokes_the_sessions_won_by_the_password_alone(client, db_session, player):
    """
    Task 39.4: a 30-day session signed in with only the password must not outlive turning two-step sign-in on; the
    client that turned it on gets a new session in the answer.
    """
    from src.services import auth_sessions

    signed_in = _login(client)
    assert signed_in.status_code == 200
    old_device = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    old_access = signed_in.json()["access_token"]
    setup = client.post(f"{API}/setup", headers={"Authorization": f"Bearer {old_access}"}, json={"password": PASSWORD})
    enabled = client.post(f"{API}/enable", headers={"Authorization": f"Bearer {old_access}"},
                          json={"code": _current_code(setup.json()["secret"])})
    assert enabled.status_code == 200 and enabled.json()["access_token"]
    me = client.get("/api/v1/profile/me", headers={"Authorization": f"Bearer {enabled.json()['access_token']}"})
    assert me.status_code == 200
    assert client.post("/api/v1/auth/refresh").status_code == 200  # this client's new cookie
    client.cookies.set(auth_sessions.REFRESH_COOKIE, old_device, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401  # the session from before is gone
    assert client.get("/api/v1/profile/me", headers={"Authorization": f"Bearer {old_access}"}).status_code == 401


async def test_after_a_secret_key_rotation_a_recovery_code_leads_to_a_new_setup(client, db_session, player,
                                                                                 monkeypatch, caplog):
    """
    Task 39.7: rotating SECRET_KEY makes the stored secret unreadable. That is logged, the authenticator codes fail, a
    recovery code still signs in, and the setup can start over (before, it was refused while two-step was on).
    """
    import logging

    secret, recovery = await _turn_on(client, player)
    monkeypatch.setattr(settings, "SECRET_KEY", "another-key-after-rotation-0123456789abcdef0123")
    with caplog.at_level(logging.WARNING, logger="src.core.secret_box"):
        refused = _login(client, _current_code(secret, steps_ahead=1))
    assert refused.status_code == 401 and refused.json()["detail"]["code"] == "two_factor_invalid"
    assert any("cannot be opened" in record.getMessage() for record in caplog.records)

    signed_in = _login(client, recovery[0])
    assert signed_in.status_code == 200
    headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
    setup = client.post(f"{API}/setup", headers=headers, json={"password": PASSWORD})
    assert setup.status_code == 200
    new_secret = setup.json()["secret"]
    # Review of #520: until the new code is confirmed the old setup stays in force - no sign-in without a second step.
    pending = _login(client)
    assert pending.status_code == 401 and pending.json()["detail"]["code"] == "two_factor_required"
    assert _login(client, recovery[1]).status_code == 200
    assert client.post(f"{API}/enable", headers=headers, json={"code": _current_code(new_secret)}).status_code == 200
    assert _login(client, _current_code(new_secret, steps_ahead=1)).status_code == 200


async def test_the_owner_resets_two_step_sign_in(client, db_session, player, monkeypatch):
    """scripts/reset_two_factor.py: the owner's way out for a player locked out without recovery codes."""
    import importlib.util

    await _turn_on(client, player)
    spec = importlib.util.spec_from_file_location("reset_two_factor", RESET_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from src.db.session import make_session_factory
    test_sessions = make_session_factory(db_session.bind)
    monkeypatch.setattr("src.db.session.AsyncSessionLocal", test_sessions)
    await module.main("guarded")
    await db_session.refresh(player)
    assert not two_factor.is_on(player) and _login(client).status_code == 200
    from sqlalchemy import select as _select

    from src.models.moderation import ModerationLogEntry
    logged = (await db_session.execute(_select(ModerationLogEntry.action).where(
        ModerationLogEntry.target_id == player.id, ModerationLogEntry.moderator_id.is_(None)))).scalars().all()
    assert logged == ["reset_2fa"]  # the owner's action is in the audit log (gate G-9)


async def test_the_setup_asks_for_the_password_first(client, db_session, player):
    """
    Task 39.8: an account made with Google has a password nobody knows, and turning two-step off needs the password -
    so turning it on asks for the password too (such an account sets one first). A wrong one counts as a failed attempt.
    """
    missing = client.post(f"{API}/setup", headers=_headers(player), json={})
    assert missing.status_code == 422
    wrong = client.post(f"{API}/setup", headers=_headers(player), json={"password": "not-the-password"})
    assert wrong.status_code == 400 and wrong.json()["detail"]["code"] == "wrong_current_password"
    await db_session.refresh(player)
    assert player.totp_secret_enc is None
    assert client.post(f"{API}/setup", headers=_headers(player), json={"password": PASSWORD}).status_code == 200


async def test_sign_in_asks_for_the_code_and_refuses_a_replayed_one(client, db_session, player):
    assert client.get(API, headers=_headers(player)).json() == {"enabled": False, "required": False, "recovery_left": 0}
    secret, recovery = await _turn_on(client, player)
    assert len(recovery) == two_factor.RECOVERY_CODES and len(set(recovery)) == len(recovery)

    missing = _login(client)
    assert missing.status_code == 401 and missing.json()["detail"]["code"] == "two_factor_required"
    # The step of the confirmation is spent: the next one signs in, and the same code again is refused.
    code = _current_code(secret, steps_ahead=1)
    assert _login(client, code).status_code == 200
    replay = _login(client, code)
    assert replay.status_code == 401 and replay.json()["detail"]["code"] == "two_factor_invalid"

    stored = (await db_session.execute(select(User.totp_secret_enc).where(User.username == "Guarded"))).scalar_one()
    assert stored and secret not in stored


async def test_a_recovery_code_works_once(client, player):
    _, recovery = await _turn_on(client, player)
    assert _login(client, recovery[0].upper()).status_code == 200
    assert _login(client, recovery[0]).json()["detail"]["code"] == "two_factor_invalid"
    assert client.get(API, headers=_headers(player)).json()["recovery_left"] == two_factor.RECOVERY_CODES - 1


async def test_turning_off_needs_the_password_and_a_code(client, player):
    secret, recovery = await _turn_on(client, player)
    bad_password = client.post(f"{API}/disable", headers=_headers(player), json={"password": "nope", "code": recovery[1]})
    assert bad_password.json()["detail"]["code"] == "wrong_current_password"
    turned_off = client.post(f"{API}/disable", headers=_headers(player), json={"password": PASSWORD, "code": recovery[1]})
    assert turned_off.status_code == 204
    assert _login(client).status_code == 200
    assert client.post(f"{API}/setup", headers=_headers(player), json={"password": PASSWORD}).status_code == 200


async def test_wrong_codes_share_the_accounts_failed_login_limit(client, player, freeze_rate_limit_window):
    """
    Task 39.6: a wrong second-step code counts against the account's failed-login limit, a right password gives its
    reserved attempt back. Once the limit is spent, even the right code is refused with 429 until the window ends.
    """
    for _ in range(3 * settings.RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT):  # right passwords spend nothing
        assert client.post(f"{API}/setup", headers=_headers(player), json={"password": PASSWORD}).status_code == 200
    secret = client.post(f"{API}/setup", headers=_headers(player), json={"password": PASSWORD}).json()["secret"]
    for _ in range(settings.RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT):
        wrong = client.post(f"{API}/enable", headers=_headers(player), json={"code": "000000"})
        assert wrong.json()["detail"]["code"] == "two_factor_invalid"
    locked = client.post(f"{API}/enable", headers=_headers(player), json={"code": _current_code(secret)})
    assert locked.status_code == 429 and locked.json()["detail"]["code"] == "too_many_password_attempts"
    assert "Retry-After" in locked.headers
    # The same counter guards the sign-in: the password alone no longer gets in either.
    assert _login(client).json()["detail"]["code"] == "account_login_locked"


async def test_clear_forgets_a_setup_committed_after_the_object_was_loaded(db_session, player):
    """
    Task 39.18: the account purge loaded the player while it was off; a confirmation committed before the purge wrote.
    clear() writes every column, not only the ones the loaded object saw change, so nothing of that setup survives.
    """
    from sqlalchemy import update

    await db_session.execute(update(User).where(User.id == player.id).values(
        totp_enabled_at=datetime.now(UTC), totp_last_step=1, totp_recovery='["x"]', moderator_two_factor_at=None,
    ).execution_options(synchronize_session=False))
    assert player.totp_enabled_at is None  # the loaded object still says "off"
    two_factor.clear(player)
    await db_session.commit()
    row = (await db_session.execute(select(User.totp_secret_enc, User.totp_enabled_at, User.totp_last_step,
                                           User.totp_recovery).where(User.id == player.id))).one()
    assert tuple(row) == (None, None, None, None)


def _moderation_me(client, player) -> dict:
    return client.get("/api/v1/moderation/me", headers=_headers(player)).json()


def _queue_refusal(client, player) -> str | None:
    answer = client.get("/api/v1/moderation/queue", headers=_headers(player))
    return None if answer.status_code == 200 else answer.json()["detail"]["code"]


async def test_a_moderator_acts_only_with_two_step_sign_in(client, db_session, player):
    player.is_moderator = True
    await db_session.commit()
    me = _moderation_me(client, player)
    assert me["is_moderator"] is False and me["moderator_needs_two_factor"] is True
    assert me["moderator_needs_appointment"] is False
    assert _queue_refusal(client, player) == "moderator_two_factor_required"
    assert client.get(API, headers=_headers(player)).json()["required"] is True


async def test_a_password_thief_turning_on_two_step_gets_no_moderator_powers(client, db_session, player):
    """Cold audit 03.12.2026, task 39.1: a moderator without two-step sign-in, an attacker who knows the password signs
    in (no code is asked), turns it on with their own app - and still may not moderate."""
    player.is_moderator = True
    await db_session.commit()
    assert _login(client).status_code == 200  # the password alone opens a session
    await _turn_on(client, player)  # the attacker's own authenticator

    me = _moderation_me(client, player)
    assert me["is_moderator"] is False and me["moderator_needs_appointment"] is True
    assert _queue_refusal(client, player) == "moderator_appointment_required"


async def test_the_owner_endorses_the_setup_and_a_new_setup_needs_a_new_appointment(client, db_session, player):
    await _turn_on(client, player)
    await db_session.refresh(player)
    two_factor.appoint_moderator(player)
    await db_session.commit()
    assert _moderation_me(client, player)["is_moderator"] is True
    assert _queue_refusal(client, player) is None

    # Turned off and on again (the moderator, or someone with their password and a recovery code): powers wait.
    await db_session.refresh(player)
    two_factor.clear(player)
    await db_session.commit()
    await _turn_on(client, player)
    assert _queue_refusal(client, player) == "moderator_appointment_required"

    await db_session.refresh(player)
    two_factor.dismiss_moderator(player)
    await db_session.commit()
    assert _queue_refusal(client, player) == "moderator_only"


def test_the_owner_cannot_appoint_without_two_step_sign_in():
    user = User(username="x", hashed_password="x")
    with pytest.raises(DomainError) as refused:
        two_factor.appoint_moderator(user)
    assert refused.value.code == "moderator_two_factor_required" and not user.is_moderator

    user.totp_enabled_at = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    two_factor.appoint_moderator(user)
    assert user.is_moderator and two_factor.acts_as_moderator(user)
    user.totp_enabled_at = datetime(2026, 12, 3, 12, 5, tzinfo=UTC)  # a later setup
    assert not two_factor.acts_as_moderator(user)


def test_deletion_forgets_the_secret():
    user = User(username="x", hashed_password="x", totp_secret_enc="sealed", totp_enabled_at=datetime.now(UTC),
                totp_last_step=1, totp_recovery="[]")
    two_factor.clear(user)
    assert (user.totp_secret_enc, user.totp_enabled_at, user.totp_last_step, user.totp_recovery) == (None, None, None, None)


async def test_an_account_waiting_for_deletion_keeps_the_code_for_the_restore(client, db_session, player):
    """
    Cold audit, task 39.18: the login refused a pending deletion only after spending the second-step code, so the
    "restore" that followed with the same code got two_factor_invalid. The refusal now comes right after the password.
    """
    from datetime import UTC, datetime

    secret, _ = await _turn_on(client, player)
    player.deletion_requested_at = datetime.now(UTC)
    await db_session.commit()
    code = _current_code(secret, steps_ahead=1)
    pending = _login(client, code)
    assert pending.status_code == 403 and pending.json()["detail"]["code"] == "account_deletion_pending"
    restored = client.post("/api/v1/auth/restore", data={"username": "Guarded", "password": PASSWORD, "otp": code})
    assert restored.status_code == 200 and restored.json()["access_token"]


async def test_the_owner_appoints_and_dismisses_a_moderator_with_an_audit_row(client, db_session, player, monkeypatch):
    """scripts/make_moderator.py: an appointment needs two-step sign-in on; both steps leave a row (gate G-9)."""
    import importlib.util

    from sqlalchemy import select as _select

    from src.db.session import make_session_factory
    from src.models.moderation import ModerationLogEntry

    spec = importlib.util.spec_from_file_location("make_moderator", MAKE_MODERATOR_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr("src.db.session.AsyncSessionLocal",
                        make_session_factory(db_session.bind))
    with pytest.raises(SystemExit):
        await module.main("guarded", revoke=False)  # two-step sign-in is off: refused, nothing logged
    await _turn_on(client, player)
    await module.main("guarded", revoke=False)
    await module.main("guarded", revoke=True)
    await db_session.refresh(player)
    assert not player.is_moderator
    logged = (await db_session.execute(_select(ModerationLogEntry.action).where(
        ModerationLogEntry.target_id == player.id).order_by(ModerationLogEntry.id))).scalars().all()
    assert logged == ["appoint_mod", "revoke_mod"]


async def test_a_code_in_other_digits_is_a_wrong_code_not_an_error(client, player):
    """Task 39.88: six Arabic-Indic digits passed isdigit() and made compare_digest raise - a 500 on every code field."""
    arabic = "\u0661\u0662\u0663\u0664\u0665\u0666"
    setup = client.post(f"{API}/setup", headers=_headers(player), json={"password": PASSWORD})
    assert setup.status_code == 200
    wrong = client.post(f"{API}/enable", headers=_headers(player), json={"code": arabic})
    assert wrong.status_code == 400 and wrong.json()["detail"]["code"] == "two_factor_invalid"
    await _turn_on(client, player)
    refused = _login(client, arabic)
    assert refused.status_code == 401 and refused.json()["detail"]["code"] == "two_factor_invalid"
