"""
Two-step sign-in settings (task 35.13): GET /auth/2fa (on or off, required by the role, recovery codes left),
POST /auth/2fa/setup (a new secret and its otpauth:// link), POST /auth/2fa/enable (a correct code turns it on and
returns the recovery codes once), POST /auth/2fa/disable (password and code). The rules are in
src/services/two_factor.py; the code attempts share the failed-login counter of the account, so guessing codes here
locks like guessing the password.
"""

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import ensure_below_limit, record_attempt
from src.core.config import settings
from src.core.errors import ApiError, DomainError
from src.core.security import check_password
from src.db.session import end_reads, get_db
from src.models.user import User
from src.schemas.user import PASSWORD_MAX_LENGTH, username_key
from src.services import two_factor

router = APIRouter(prefix="/auth/2fa", tags=["Authentication"])

# The longest code accepted: a 6-digit app code or a recovery code with its hyphen.
CODE_MAX_LENGTH = 32


class CodeIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=CODE_MAX_LENGTH)


class DisableIn(CodeIn):
    password: str = Field(..., min_length=1, max_length=PASSWORD_MAX_LENGTH)


class SetupIn(BaseModel):
    password: str = Field(..., min_length=1, max_length=PASSWORD_MAX_LENGTH)


async def _check_password(db: AsyncSession, user: User, password: str, account: str) -> None:
    """The account password; a wrong one counts as a failed attempt (400 wrong_current_password)."""
    await end_reads(db)
    if not await check_password(password, user.hashed_password):
        await record_attempt("login_failures", account, settings.RATE_LIMIT_LOGIN_FAILURES_WINDOW_S)
        raise ApiError(status.HTTP_400_BAD_REQUEST, "wrong_current_password")


def _account(user: User) -> str:
    return f"account:{user.username_key or username_key(user.username)}"


async def _guarded(user: User) -> str:
    """The failed-attempt counter of the account: 429 too_many_password_attempts once it is exhausted."""
    account = _account(user)
    await ensure_below_limit("login_failures", account, settings.RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT,
                             settings.RATE_LIMIT_LOGIN_FAILURES_WINDOW_S, "too_many_password_attempts")
    return account


@router.get("")
async def get_status(user: User = Depends(get_current_user)):
    """Whether two-step sign-in is on, whether the role requires it, recovery codes left."""
    return two_factor.status(user)


@router.post("/setup")
async def setup(payload: SetupIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """
    A new secret for the authenticator app (409 two_factor_already_on when it is on). The password is asked first
    (task 39.8): turning it off needs the password, so an account made with Google - whose password nobody knows -
    would lock itself out for good; it sets a password first (the e-mail reset). It also keeps a stolen session alone
    from putting the thief's app on the account.
    """
    await _check_password(db, user, payload.password, await _guarded(user))
    try:
        return await two_factor.begin_setup(db, user)
    except DomainError as exc:
        raise exc.to_http(status.HTTP_409_CONFLICT) from None


@router.post("/enable")
async def enable(payload: CodeIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Turns two-step sign-in on with a code from the app; the answer holds the recovery codes, shown only now."""
    account = await _guarded(user)
    try:
        codes = await two_factor.confirm_setup(db, user, payload.code)
    except DomainError as exc:
        if exc.code == "two_factor_invalid":
            await record_attempt("login_failures", account, settings.RATE_LIMIT_LOGIN_FAILURES_WINDOW_S)
        raise exc.to_http(status.HTTP_400_BAD_REQUEST) from None
    return {"recovery_codes": codes}


@router.post("/disable", status_code=status.HTTP_204_NO_CONTENT)
async def disable(payload: DisableIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Turns two-step sign-in off: the password and a code (from the app or a recovery code) are both needed."""
    account = await _guarded(user)
    await _check_password(db, user, payload.password, account)
    try:
        await two_factor.disable(db, user, payload.code)
    except DomainError as exc:
        if exc.code == "two_factor_invalid":
            await record_attempt("login_failures", account, settings.RATE_LIMIT_LOGIN_FAILURES_WINDOW_S)
        raise exc.to_http(status.HTTP_400_BAD_REQUEST) from None
