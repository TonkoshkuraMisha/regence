# --- FILE: src/api/account.py ---
"""
Account (/account; tasks 17.5, 23.1, 24.3): export of one's own data and games, account deletion with a grace period
(src/services/account.py; restoring is POST /auth/restore), kid mode (src/services/kid_mode.py), e-mail binding and
password reset via a link from an e-mail (src/services/email_links.py, sending - src/services/mailer.py).

Binding, deletion and kid mode require the password (turning kid mode off - the guardian code when one is set; binding
or unbinding the e-mail of an account with a guardian code - that code, task 39.2: the address is the guardian's;
deleting a child's account - the password or the guardian code, task 39.88: unlike the address, the child's own account
stays the child's to close, and a child who signed up with Google has no usable password;
setting a guardian code forgets the address bound before it, task 39.21); failed
attempts are counted by the same counter as failed logins. E-mails
are limited by the recipient address and by the address of the request sender (RATE_LIMIT_EMAIL_*). Address confirmation,
password reset and a new guardian code (a forgotten one, task 41.11: the letter goes only to the guardian's bound address) work
without logging in - by a one-time token from the e-mail (table email_tokens).
"""

import asyncio
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import (
    DAY_S,
    FailedAttemptGuard,
    account_attempt_guard,
    enforce_rate_limit,
    limit_address,
    rate_limit,
    section_limit,
)
from src.core.config import settings
from src.core.errors import ApiError
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.security import check_password, hash_password
from src.core.types import JsonObject
from src.db.session import end_reads, get_db
from src.models.user import User
from src.schemas.user import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, username_key
from src.services import account as service
from src.services import club_table, clubs, email_links, kid_mode, kid_watchers, known_device, legal

router = APIRouter(prefix="/account", tags=["Account"], dependencies=[Depends(section_limit("account"))])


class DeleteAccountRequest(BaseModel):
    """
    Deleting the account: the password, or - on an account with a guardian code (a child's) - the guardian code instead
    (task 39.88): a child who signed up with Google has no usable password, and the guardian may close the child's
    account. Exactly one of the two.
    """
    password: str | None = Field(None, min_length=1, max_length=128)
    guardian_code: str | None = Field(None, min_length=1, max_length=kid_mode.GUARDIAN_CODE_MAX_LENGTH)

    @model_validator(mode="after")
    def one_secret(self) -> DeleteAccountRequest:
        if (self.password is None) == (self.guardian_code is None):
            raise ValueError("password or guardian_code")
        return self


# A simple check of the address shape; the real check is the e-mail with a link.
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
Language = Literal["en", "uk"]


class EmailRequest(BaseModel):
    """
    Binding an address. The account password, or - for an account with a guardian code (a child's account) - the
    guardian code instead: the address is where the guardian's club consent letters go (task 39.2).
    """
    email: str = Field(..., max_length=254, pattern=EMAIL_PATTERN)
    password: str | None = Field(None, max_length=128)
    guardian_code: str | None = Field(None, max_length=kid_mode.GUARDIAN_CODE_MAX_LENGTH)
    language: Language = "en"


class EmailRemoveRequest(BaseModel):
    """Unbinding the address: the password, or the guardian code for an account with one (as EmailRequest)."""
    password: str | None = Field(None, max_length=128)
    guardian_code: str | None = Field(None, max_length=kid_mode.GUARDIAN_CODE_MAX_LENGTH)


class TokenRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=200)


class ResetRequest(BaseModel):
    email: str = Field(..., max_length=254, pattern=EMAIL_PATTERN)
    language: Language = "en"


class ResetConfirm(BaseModel):
    token: str = Field(..., min_length=10, max_length=200)
    new_password: str = Field(..., min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)



class GuardianCodeConfirm(BaseModel):
    """The guardian's link from the letter and the new code."""
    token: str = Field(..., min_length=10, max_length=200)
    new_code: str = Field(..., min_length=kid_mode.GUARDIAN_CODE_MIN_LENGTH, max_length=kid_mode.GUARDIAN_CODE_MAX_LENGTH)


class KidModeRequest(BaseModel):
    """
    Turning kid mode on or off (src/services/kid_mode.py). On: the account password, and optionally a guardian code that
    will be needed to turn it off. Off: the guardian code if one is set, otherwise the account password.
    """
    enabled: bool
    password: str | None = Field(None, max_length=128)
    guardian_code: str | None = Field(None, min_length=kid_mode.GUARDIAN_CODE_MIN_LENGTH,
                                      max_length=kid_mode.GUARDIAN_CODE_MAX_LENGTH)


async def _check_secret(db: AsyncSession, user: User, secret: str, hashed: str, wrong_code: str) -> None:
    """
    A password or guardian code check; failed attempts fall under the same per-account limit as failed logins, and a
    guardian code also under its own daily limit (RATE_LIMIT_GUARDIAN_FAILURES_PER_DAY, task 43.15). The request's read
    transaction ends first: the hash may wait for its slot, and it must not hold a pool connection.
    """
    account = f"account:{user.username_key or username_key(user.username)}"
    await end_reads(db)  # before the guard's Redis call too, not only the hash
    guardian = hashed == user.kid_guardian_hash
    # Counted before the slow hash, given back on success (task 39.6): parallel guesses cannot outrun the limit.
    guardian_limit = settings.RATE_LIMIT_GUARDIAN_FAILURES_PER_DAY if guardian else 0   # 0: not counted
    async with (account_attempt_guard(account, "too_many_password_attempts") as attempt,
                FailedAttemptGuard("guardian_failures", account, guardian_limit, DAY_S,
                                   "too_many_guardian_attempts") as guardian_attempt):
        if not await check_password(secret, hashed):
            attempt.failed()
            guardian_attempt.failed()
            raise ApiError(status.HTTP_400_BAD_REQUEST, wrong_code)


async def _check_password(db: AsyncSession, user: User, password: str) -> None:
    """Password confirmation; failed attempts fall under the same limit as login."""
    await _check_secret(db, user, password, user.hashed_password, "wrong_current_password")


async def check_account_owner(db: AsyncSession, user: User, password: str | None, guardian_code: str | None) -> None:
    """
    Who may bind or unbind the account's e-mail, or link a sign-in provider to it (src/api/oauth.py, task 55.2): on an
    account with a guardian code only the guardian, by that code (400 guardian_code_wrong) - the child's password is not
    enough, since the address receives the guardian's consent letters (cold audit 03.12.2026, task 39.2); on any other
    account the password (400 wrong_current_password). A session alone never adds a way in.
    """
    if user.kid_guardian_hash is not None:
        await _check_secret(db, user, guardian_code or "", user.kid_guardian_hash, "guardian_code_wrong")
    else:
        await _check_password(db, user, password or "")


async def _limit_mail(request: Request, email: str) -> None:
    """E-mails with links: at most N per address and per IP within the window - so that we cannot be used to flood someone
    else's mailbox."""
    window = settings.RATE_LIMIT_EMAIL_WINDOW_S
    await enforce_rate_limit("mail", f"ip:{limit_address(request)}", settings.RATE_LIMIT_EMAIL_PER_IP, window,
                             "too_many_emails")
    await enforce_rate_limit("mail", f"to:{email_links.normalize(email)}", settings.RATE_LIMIT_EMAIL_PER_ADDRESS,
                             window, "too_many_emails")


# Exports one process builds at once (task 39.203): each holds every game of a player with its PGN in memory, so
# parallel exports of players with tens of thousands of games could exhaust the container; the rest wait their turn.
_EXPORT_SLOTS = asyncio.Semaphore(settings.EXPORTS_AT_ONCE)


@router.get("/export", response_model=None,
            dependencies=[Depends(rate_limit("export", "RATE_LIMIT_EXPORT", code="rate_limited",
                                             window_setting="RATE_LIMIT_EXPORT_WINDOW_S"))])
async def export_my_data(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JSONResponse:
    """
    All of the player's data as one JSON file (GDPR, right to portability); only one's own, login required. The whole
    export is encoded in a worker thread (task 39.88): for a player with years of games it is megabytes of JSON, and
    encoding it on the event loop held every other request of this process meanwhile. Its own limit - RATE_LIMIT_EXPORT
    per RATE_LIMIT_EXPORT_WINDOW_S - and at most EXPORTS_AT_ONCE built at once per process (task 39.203).
    """
    # The user's read (get_current_user) is ended first: a request waiting for a slot holds no pool connection (review
    # of 39.203 - N waiting exports would hold N idle-in-transaction connections and starve the process's pool).
    await end_reads(db)
    async with _EXPORT_SLOTS:
        data = await service.export_data(db, user)
        await end_reads(db)                            # no pool connection held while the file is encoded
        return await asyncio.to_thread(
            JSONResponse, data, headers={"Content-Disposition": f'attachment; filename="regence-{user.id}.json"'},
        )


@router.get("/games.pgn", response_model=None, response_class=PlainTextResponse)
async def export_my_games_pgn(offset: int = Query(0, ge=0, le=MAX_NUMERIC_ID), user: User = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)) -> PlainTextResponse:
    """
    One's own finished games as a single PGN file (task 24.3) - to open in any chess program. Per request
    at most account.GAMES_PGN_LIMIT games, from oldest to newest; the total is in the X-Total-Count header, further pages -
    the offset parameter.
    """
    text, total = await service.games_pgn(db, user, offset)
    return PlainTextResponse(text, media_type="application/x-chess-pgn", headers={
        "Content-Disposition": f'attachment; filename="regence-games-{user.id}.pgn"', "X-Total-Count": str(total),
    })


@router.post("/delete", response_model=None)
async def delete_my_account(
        payload: DeleteAccountRequest,
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
) -> JsonObject:
    """
    Deletion of one's own account (src/services/account.py), confirmed by the password - or, on a child's account, by
    the guardian code (400 guardian_code_wrong; a code on an account without one is a wrong password). An adult who signed
    up with Google has no usable password: they set one with the reset link first (the confirmed Google address is kept).
    The account is closed and the player logged out at once; after ACCOUNT_DELETION_GRACE_DAYS the data is erased and
    the name anonymised, games stay with the opponents. Until then logging in with the password offers to restore it - an
    account without a usable password (a child who signed up with Google) stays closed: Google sign-in refuses a closed
    account (oauth_account_closed), so the guardian's decision is final.
    Returns delete_after (ISO time). While a game is in progress - refusal 409 account_in_game (a correspondence or simul
    game - 409 account_in_correspondence); while a game of the player is only starting - 409 account_game_starting.
    """
    if payload.guardian_code is not None and user.kid_guardian_hash is not None:
        await _check_secret(db, user, payload.guardian_code, user.kid_guardian_hash, "guardian_code_wrong")
    else:
        await _check_password(db, user, payload.password or "")
    when = await service.request_deletion(db, user)
    return {"delete_after": when.isoformat()}


@router.post("/accept-terms", response_model=None)
async def accept_terms(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    The player accepts the current edition of the terms, community rules and privacy summary (re-acceptance, task 36.4,
    src/services/legal.py). Returns the recorded version and time.
    """
    legal.accept_current(user)
    await db.commit()
    return {"terms_version": user.terms_version,
            "terms_accepted_at": user.terms_accepted_at.isoformat() if user.terms_accepted_at else None}


@router.post("/kid-mode", response_model=None)
async def set_kid_mode(payload: KidModeRequest, user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Kid mode on or off (src/services/kid_mode.py). On - with the account password and an optional guardian code; off - with
    the guardian code when one was set (400 guardian_code_wrong), otherwise with the password. Returns the new state,
    with the account's address (setting a code may have unlinked it).
    A set guardian code is never replaced by the password: to change it, turn the mode off with the old code first.
    Setting a guardian code forgets the address bound so far (task 39.21): the child may have bound their own with the
    password, and the guardian's letters must not reach it - the guardian binds theirs with the code.
    """
    user_id = user.id  # read before the checks end the read transaction (a habit of the route; nothing is expired)
    period = (user.kid_mode, user.kid_guardian_hash)  # the kid-mode period before this request (task 39.50)
    if payload.enabled:
        if user.kid_guardian_hash is None:
            await _check_password(db, user, payload.password or "")  # it ends the read transaction too
            kid_mode.enable(user, await hash_password(payload.guardian_code) if payload.guardian_code else None)
            if payload.guardian_code:
                await email_links.forget_unguarded_address(db, user)
    elif user.kid_guardian_hash is not None:
        await _check_secret(db, user, payload.guardian_code or "", user.kid_guardian_hash, "guardian_code_wrong")
        kid_mode.disable(user)
    else:
        await _check_password(db, user, payload.password or "")
        kid_mode.disable(user)
    # A guardian's consent to the club table for an outside site was given for this kid-mode period (task 41.34): a new
    # period - the mode turned on or off, or a guardian code set - clears it. A request that changes nothing (kid mode
    # asked again on an account already in it) keeps the consents: a child must not be able to wipe them (task 39.50).
    if (user.kid_mode, user.kid_guardian_hash) != period:
        await club_table.forget_consents(db, user_id)
    turned_on = user.kid_mode and not period[0]
    if turned_on:
        # Every club membership waits for the guardian's consent again, in this same transaction (task 39.165).
        await clubs.hold_for_kid_mode(db, user_id)
    await db.commit()
    # Turned on mid-game: the spectators the child does not follow stop watching now, not after the game (task 44.4).
    await kid_watchers.drop_hidden_spectators(db, user)
    if turned_on:
        # The guardian's letters, to the address the switch left - none when a guardian code set now forgot it: the
        # guardian's own address, once confirmed, brings them (verify_email).
        await clubs.ask_guardian_for_pending(db, user)
    return {"kid_mode": user.kid_mode, "kid_guardian_code": user.kid_guardian_hash is not None, "email": user.email}


@router.post("/guardian-code/forgot", response_model=None, status_code=status.HTTP_202_ACCEPTED)
async def forgot_guardian_code(request: Request, user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    A forgotten guardian code (task 41.11): a letter with a link to set a new one goes to the account's confirmed
    address - the guardian's, bound with the code. Without one - 409 guardian_email_required (task 39.21: a typed address
    let the child send it to themselves); the owner resets such a code. The same mail limits as other link letters.
    Returns the masked address the letter went to.
    """
    if user.kid_guardian_hash is not None and user.email:
        await _limit_mail(request, user.email)
    return {"email": await email_links.request_guardian_code(db, user)}


@router.post("/guardian-code/confirm", response_model=None)
async def confirm_guardian_code(payload: GuardianCodeConfirm, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The guardian's link from the letter (no login - the guardian may open it on their own device): the new code."""
    user = await email_links.confirm_guardian_code(db, payload.token, payload.new_code)
    return {"username": user.username}


@router.post("/email", status_code=status.HTTP_202_ACCEPTED)
async def request_email(
        payload: EmailRequest, request: Request,
        user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> None:
    """Bind an e-mail: an e-mail with a confirmation link; the address reaches the profile only via the link. The password
    or, on a child's account, the guardian code (check_account_owner)."""
    await check_account_owner(db, user, payload.password, payload.guardian_code)
    await _limit_mail(request, payload.email)
    await email_links.request_verification(db, user, payload.email, payload.language)


@router.post("/email/remove", status_code=status.HTTP_204_NO_CONTENT)
async def remove_email(
        payload: EmailRemoveRequest, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> None:
    """Unbind the e-mail (the password, or the guardian code on a child's account): afterwards the password cannot be
    reset by e-mail - the reset and confirmation letters already sent are spent too (task 39.88)."""
    await check_account_owner(db, user, payload.password, payload.guardian_code)
    await email_links.remove_address(db, user)


@router.post("/email/verify", response_model=None)
async def verify_email(payload: TokenRequest, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Link from the e-mail (no login - by the token in it): the address is confirmed and written to the profile
    (users.email)."""
    user = await email_links.confirm_verification(db, payload.token)
    # A child's account (task 39.165): the confirmed address - with a guardian code, the guardian's own - gets the letters
    # of the club memberships still waiting for consent.
    await clubs.ask_guardian_for_pending(db, user)
    return {"email": user.email}


@router.post("/password-reset", status_code=status.HTTP_202_ACCEPTED)
async def request_password_reset(payload: ResetRequest, request: Request, background: BackgroundTasks) -> None:
    """
    An e-mail with a reset link (no login). The response is the same - and as fast - whether such an address exists or
    not, so that it cannot be used to find out whether an address is bound to someone's account: the letter is prepared
    after the answer has gone (task 43.15, P2-23 - the time of the answer used to tell).
    """
    await _limit_mail(request, payload.email)
    background.add_task(email_links.request_reset_detached, payload.email, payload.language)


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def confirm_password_reset(payload: ResetConfirm, response: Response, db: AsyncSession = Depends(get_db)) -> None:
    """
    New password via the link from the e-mail: all sessions and other reset links are revoked. The new token version
    ends every known device (TD-32); this browser just proved the mailbox and set the password, so it becomes known
    again (task 39.88, as change_password does) - an owner resetting during a guessing attack does not share the
    account's locked counter with the attacker until the next sign-in.
    """
    user = await email_links.confirm_reset(db, payload.token, payload.new_password)
    known_device.set_cookie(response, user.username_key or username_key(user.username), user.token_version or 0)
