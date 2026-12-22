"""
The steps every sign-up channel takes once the new account is committed (task 39.119, cold audit 22.12): the password
registration (src/api/auth.py, /auth/register) and the Google sign-up (src/api/oauth.py, /oauth/google/signup) both
call review_new_account, so a protection added here covers both. Only the Google path used to skip the ban evasion
review.

Ban evasion goes to a moderator, never to a refusal (task 49.8): the players seen at the request's address
(src/api/fair_play.py, players_seen_at - a Redis sorted set kept PLAYER_IP_TTL_S) are compared with the marked cheaters
and chat bans (src/services/ban_evasion.py). The address is read here, in the API layer, because only the request has it.
"""

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.fair_play import players_seen_at
from src.api.rate_limit import client_ip
from src.models.user import User
from src.services import ban_evasion


async def review_new_account(db: AsyncSession, user: User, request: Request) -> None:
    """After a sign-up is committed: a review request when a banned player was seen at the same address."""
    await ban_evasion.review_if_linked(db, user, await players_seen_at(client_ip(request)))
