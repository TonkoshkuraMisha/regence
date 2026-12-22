"""
A direct challenge: one player's private invitation sent to another as a notification (task 17.1; guards of task 36.1,
02.12.2026).

Who may challenge whom is the shared rule of personal invitations (src/services/contact_rules.py may_invite): no block
in either direction, and a child in kid mode is challenged only by players the child follows. The blocked player and a
refused child's contact always get challenge_closed, so they do not learn of the block; a sender who blocked the target
is told so (contact_you_blocked, contact_rules.invite_refusal). The rule is checked when the
challenge is sent and again when it is accepted (task 51.5): the addressee is recorded in the stored invitation
(matchmaker.address_invite), and matchmaker.start_game_from_invite rechecks may_invite for them - a child who unfollows the
challenger meanwhile can no longer accept.

Limits against invitation spam (one notification per challenge): CHALLENGES_PER_SENDER per CHALLENGE_WINDOW_S for a
sender, and CHALLENGES_PER_TARGET per TARGET_WINDOW_S for one sender-target pair (code too_many_challenges with the wait
in seconds). The numbers live here; the route applies them with src/api/rate_limit.py (limits are the route's job).

Withdrawing (withdraw): the author's link is deleted (matchmaker.cancel_private_invite) and the challenge notification
of every addressee it was sent to is removed with it (task 48.6), so the bell does not keep a dead link.

Called by src/api/social.py (POST /social/challenge/{username}) and src/api/profile.py (POST
/profile/matchmaking/invite/{code}/cancel).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import ApiError
from src.models.user import User
from src.services import contact_rules, notifications
from src.services.matchmaker import matchmaker

# A sender may send this many challenges per window...
CHALLENGES_PER_SENDER = 10
CHALLENGE_WINDOW_S = 60
# ...and this many to one player per its own, longer window.
CHALLENGES_PER_TARGET = 3
TARGET_WINDOW_S = 600


async def send(db: AsyncSession, sender: User, target: User, code: str) -> None:
    """Checks the rules, then turns the sender's private invitation into a notification for the target."""
    if target.id == sender.id:
        raise ApiError(400, "cannot_challenge_self")
    refusal = await contact_rules.invite_refusal(db, sender, target)
    if refusal is not None:
        raise ApiError(403, refusal)
    # The addressee is recorded in the link before they hear of it: their accept checks may_invite again (task 51.5).
    invite = await matchmaker.address_invite(code, sender.id, target.id)
    if invite is None:
        raise ApiError(404, "invite_invalid")
    await notifications.push(db, target.id, "challenge", {
        "from": sender.username, "code": code, "base_time_ms": invite.get("base_time_ms"),
        "increment_ms": invite.get("increment_ms"), "rated": bool(invite.get("rated")),
    }, actor_id=sender.id)


async def withdraw(db: AsyncSession, author_id: int, code: str) -> bool:
    """
    The author withdraws their link or direct challenge. False - not withdrawn (gone, accepted or someone else's code).
    The addressees are read before the delete: the deleted link no longer names them. A challenge sent in the same
    instant as the withdrawal (address_invite before it, the notification after) keeps its notification; its link
    answers invite_invalid like any withdrawn one.
    """
    invite = await matchmaker.get_private_invite(code)
    addressees: list[int] = []
    if invite is not None and int(invite.get("creator_id", 0)) == int(author_id):
        addressees = [int(target) for target in invite.get("target_ids", [])]
    if not await matchmaker.cancel_private_invite(code, author_id):
        return False
    await notifications.retract(db, addressees, "challenge", code)
    return True
