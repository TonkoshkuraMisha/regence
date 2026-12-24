"""
Statement of reasons and appeal (DSA arts. 17 and 20; src/services/moderation.py): a penalising decision on a report
about a player tells the player what was done and why; the player appeals it once within the window; another moderator
overturns it - the chat ban is lifted, a hidden post comes back, the decision stops counting - or keeps it. Refusals: an
appeal of someone else's decision or a non-penalising one, a second appeal, a late one, the deciding moderator reviewing
the appeal of their own decision, overturn on anything but an appeal. A text decision's sibling reports are overturned
with it (task 39.166).
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.errors import DomainError
from src.models.moderation import Report
from src.models.social import Notification, Post
from src.models.user import User
from src.services import civility, moderation
from tests.moderators import ACTING_MODERATOR


async def _moderators(db) -> tuple[User, User]:
    first = User(username="mod_one", hashed_password="x", **ACTING_MODERATOR)
    second = User(username="mod_two", hashed_password="x", **ACTING_MODERATOR)
    db.add_all([first, second])
    await db.commit()
    return first, second


async def _report(db, reporter: User, target: User, kind: str = "player", subject: str | None = None) -> Report:
    item = Report(kind=kind, reporter_id=reporter.id, target_id=target.id, reason="abuse", subject=subject,
                  message_text="rude words")
    db.add(item)
    await db.commit()
    return item


async def test_a_chat_ban_is_explained_appealed_and_overturned(db_session, test_user_1, test_user_2):
    first, second = await _moderators(db_session)
    decision = await _report(db_session, test_user_1, test_user_2)
    await moderation.resolve(db_session, first, decision.id, "chat_ban")
    note = (await db_session.execute(select(Notification).where(
        Notification.user_id == test_user_2.id, Notification.kind == "moderation_action"))).scalar_one()
    assert note.payload == {"report_id": decision.id, "action": "chat_ban", "reason": "abuse", "about": "player",
                            "note": None}  # no explanation was written (task 36.5 carries it when there is one)
    assert moderation.chat_banned(test_user_2)

    appeal = await moderation.decision_appeal(db_session, test_user_2, decision.id, "  I was quoting  ")
    assert appeal.subject == f"report:{decision.id}" and appeal.context == "chat_ban" and appeal.comment == "I was quoting"
    with pytest.raises(DomainError) as twice:
        await moderation.decision_appeal(db_session, test_user_2, decision.id, None)
    assert twice.value.code == "report_duplicate"

    with pytest.raises(DomainError) as own:
        await moderation.resolve(db_session, first, appeal.id, "overturn")
    assert own.value.code == "appeal_same_moderator"
    await moderation.resolve(db_session, second, appeal.id, "overturn")
    await db_session.refresh(test_user_2)
    await db_session.refresh(decision)
    assert not moderation.chat_banned(test_user_2) and decision.action == "overturn"
    # An overturned decision no longer makes the player a violator (an old account, so the newcomer limit is out of play).
    test_user_2.created_at = datetime.now(UTC) - timedelta(days=365)
    await db_session.commit()
    assert not await civility.restricted(db_session, test_user_2)


async def test_an_overturned_hide_brings_the_post_back(db_session, test_user_1, test_user_2):
    first, second = await _moderators(db_session)
    post = Post(author_id=test_user_2.id, body="a strong opinion")
    db_session.add(post)
    await db_session.commit()
    decision = await _report(db_session, test_user_1, test_user_2, kind="content", subject=f"post:{post.id}")
    await moderation.resolve(db_session, first, decision.id, "hide")
    note = (await db_session.execute(select(Notification).where(Notification.kind == "moderation_action"))).scalar_one()
    assert note.payload["about"] == "post"
    appeal = await moderation.decision_appeal(db_session, test_user_2, decision.id, None)
    await moderation.resolve(db_session, second, appeal.id, "overturn")
    await db_session.refresh(post)
    assert post.hidden_at is None


async def test_appeal_refusals(db_session, test_user_1, test_user_2):
    first, _ = await _moderators(db_session)
    dismissed = await _report(db_session, test_user_1, test_user_2)
    await moderation.resolve(db_session, first, dismissed.id, "dismiss")
    assert (await db_session.execute(select(Notification).where(Notification.kind == "moderation_action"))).first() is None
    warned = await _report(db_session, test_user_1, test_user_2)
    await moderation.resolve(db_session, first, warned.id, "warn")
    for user, report_id in ((test_user_2, dismissed.id), (test_user_1, warned.id), (test_user_2, 999_999)):
        with pytest.raises(DomainError) as refused:
            await moderation.decision_appeal(db_session, user, report_id, None)
        assert refused.value.code == "decision_appeal_invalid"
    late = datetime.now(UTC) + timedelta(days=moderation.APPEAL_WINDOW_DAYS + 1)
    with pytest.raises(DomainError) as too_late:
        await moderation.decision_appeal(db_session, test_user_2, warned.id, None, now=late)
    assert too_late.value.code == "decision_appeal_invalid"
    other = await _report(db_session, test_user_1, test_user_2)
    with pytest.raises(DomainError) as wrong:
        await moderation.resolve(db_session, first, other.id, "overturn")
    assert wrong.value.code == "report_invalid"


async def test_the_appeal_route(client, db_session, test_user_1, test_user_2, token_user_2):
    first, _ = await _moderators(db_session)
    decision = await _report(db_session, test_user_1, test_user_2)
    await moderation.resolve(db_session, first, decision.id, "warn")
    headers = {"Authorization": f"Bearer {token_user_2}"}
    created = client.post("/api/v1/moderation/decision-appeal", json={"report_id": decision.id, "comment": "context"},
                          headers=headers)
    assert created.status_code == 201
    again = client.post("/api/v1/moderation/decision-appeal", json={"report_id": decision.id}, headers=headers)
    assert again.status_code == 409


async def test_overturning_one_chat_ban_keeps_a_later_one(db_session, test_user_1, test_user_2):
    """
    Task 46.3 (consistency review of 09.12): the overturn of a chat ban used to clear users.chat_banned_until even when
    a later, separate ban had set it - one successful appeal wiped every ban. Now only the overturned decision's ban
    goes: the player stays banned until the end of the latest ban that still stands.
    """
    first, second = await _moderators(db_session)
    old = await _report(db_session, test_user_1, test_user_2)
    await moderation.resolve(db_session, first, old.id, "chat_ban")
    later = await _report(db_session, test_user_1, test_user_2)
    await moderation.resolve(db_session, first, later.id, "chat_ban")

    appeal = await moderation.decision_appeal(db_session, test_user_2, old.id, None)
    await moderation.resolve(db_session, second, appeal.id, "overturn")
    await db_session.refresh(test_user_2)
    assert moderation.chat_banned(test_user_2)                         # the later ban still stands

    appeal = await moderation.decision_appeal(db_session, test_user_2, later.id, None)
    await moderation.resolve(db_session, second, appeal.id, "overturn")
    await db_session.refresh(test_user_2)
    assert not moderation.chat_banned(test_user_2)                     # no standing ban is left


async def _post_with_reports(db, author: User, reporters: list[User]) -> tuple[Post, list[Report]]:
    """A post of the author and one content report about it from each reporter."""
    post = Post(author_id=author.id, body="a strong opinion")
    db.add(post)
    await db.commit()
    return post, [await _report(db, reporter, author, kind="content", subject=f"post:{post.id}") for reporter in reporters]


async def test_overturning_a_text_decision_overturns_the_reports_it_closed(db_session, test_user_1, test_user_2):
    """
    Task 39.166 (cold audit 24.12): one decision on a text closes every open report about it with the same action. Two
    reports on one post made two chat bans, and overturning the appealed decision left the sibling standing: the author
    stayed banned and counted as a violator. Now the siblings are overturned with the decision.
    """
    first, second = await _moderators(db_session)
    witness = User(username="witness", hashed_password="x")
    db_session.add(witness)
    await db_session.commit()
    _post, (decision, sibling) = await _post_with_reports(db_session, test_user_2, [test_user_1, witness])
    await moderation.resolve(db_session, first, decision.id, "chat_ban")
    await db_session.refresh(sibling)
    assert (sibling.status, sibling.action) == ("resolved", "chat_ban") and moderation.chat_banned(test_user_2)

    appeal = await moderation.decision_appeal(db_session, test_user_2, decision.id, None)
    await moderation.resolve(db_session, second, appeal.id, "overturn")
    await db_session.refresh(test_user_2)
    await db_session.refresh(sibling)
    assert not moderation.chat_banned(test_user_2) and sibling.action == "overturn"
    test_user_2.created_at = datetime.now(UTC) - timedelta(days=365)   # an old account: the newcomer limit is out of play
    await db_session.commit()
    assert not await civility.restricted(db_session, test_user_2)


async def test_overturning_a_text_decision_keeps_the_ban_for_another_text(db_session, test_user_1, test_user_2):
    """Task 39.166: only the decision's own siblings go - a later decision on another post still bans the author."""
    first, second = await _moderators(db_session)
    _post, (decision,) = await _post_with_reports(db_session, test_user_2, [test_user_1])
    await moderation.resolve(db_session, first, decision.id, "chat_ban")
    _other, (later,) = await _post_with_reports(db_session, test_user_2, [test_user_1])
    await moderation.resolve(db_session, first, later.id, "chat_ban")

    appeal = await moderation.decision_appeal(db_session, test_user_2, decision.id, None)
    await moderation.resolve(db_session, second, appeal.id, "overturn")
    await db_session.refresh(test_user_2)
    await db_session.refresh(later)
    assert moderation.chat_banned(test_user_2) and later.action == "chat_ban"


async def test_overturning_a_text_decision_keeps_a_later_decision_on_the_same_text(db_session, test_user_1, test_user_2):
    """
    Task 39.166 (its independent review): a report about the same text after the first decision is decided on its own -
    the overturn of the first leaves it standing (the siblings are found by the first decision's own time).
    """
    first, second = await _moderators(db_session)
    post, (decision,) = await _post_with_reports(db_session, test_user_2, [test_user_1])
    await moderation.resolve(db_session, first, decision.id, "chat_ban")
    later = await _report(db_session, test_user_1, test_user_2, kind="content", subject=f"post:{post.id}")
    await moderation.resolve(db_session, first, later.id, "chat_ban")

    appeal = await moderation.decision_appeal(db_session, test_user_2, decision.id, None)
    await moderation.resolve(db_session, second, appeal.id, "overturn")
    await db_session.refresh(test_user_2)
    await db_session.refresh(later)
    assert later.action == "chat_ban" and moderation.chat_banned(test_user_2)
