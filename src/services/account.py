# --- FILE: src/services/account.py ---
"""
Player account (tasks 17.5 and 23.1, GDPR): export of one's own data and account deletion.

The export (export_data, games_pgn) reads the tables games, bot_personalities, lesson_progress, theme_progress,
puzzle_attempts, personal_puzzles, drill_records, tournaments, imported_games and the clubs (src/services/clubs.export);
routes are in src/api/account.py.

Deletion has two steps, after the practice of large chess sites (a waiting period, then erasure; games stay with the
opponents):
1. request_deletion (POST /account/delete with the password, or on a child's account the guardian code - task 39.88):
   the account is closed at once - users.deletion_requested_at is set, all tokens are revoked (users.token_version + 1),
   open WebSockets are closed, fair-play sessions in Redis are dropped. A closed account is hidden from others
   (src/services/account_state.py) and cannot log in; logging in with the password during the grace period answers
   account_deletion_pending, and POST /auth/restore with the same password cancels the request (restore). A game in
   progress or awaiting start refuses the request (409 account_in_game), a game only starting at that moment too (409
   account_game_starting: the start holds the player's reservation). The closing takes the player's account lock alone
   before it looks for games, and every start without a reservation (rounds, correspondence, simuls) reads the accounts
   open under the same lock shared (account_state, task 39.218): no game ever starts against a closed account.
2. purge_due (the daily task purge_deleted_accounts, src/worker/tasks.py) anonymises the accounts whose grace period
   (ACCOUNT_DELETION_GRACE_DAYS) has passed: anonymise. Each account is erased in its own transaction: one that fails is
   rolled back whole, logged and retried the next day, and the others go on. A request in the same session also erases
   the long-login sessions (auth_sessions.forget_all); the data export does not load the games' analysis.

Anonymisation is not row removal: games are shared with opponents and stay in their history and rating, but without the
player's name (deleted_<id>). The name is replaced in its stored copies too (task 51.2, src/services/account_names.py):
the PGN tags of the player's games, the name keys of other players' notifications and the game and
tournament cards in their posts and messages; account_names.NAME_COPIES lists every column that can hold a name and how
it is handled. The invitation the player registered with (users.invite_id) is cleared.
Everything personal is erased - the tables in PERSONAL_TABLES (progress, puzzles, records,
tournaments with bots (except one with a forfeit in the rating ledger, KEPT_ROWS), repertoires, achievements, study
materials, bot memory of the player, email links, product events,
arena reminders, timed puzzle scores, the clubs the player leads with their homework, push subscriptions, Google
sign-in, feedback, correspondence vacations, passed ladder rungs) and the social ones in SOCIAL_TABLES (follows both ways,
notifications, direct messages both ways, blocks, hidden conversations, posts with their comments and likes, own comments
and likes, team membership, club membership, correspondence challenges both ways); the player's open simuls are cancelled
and their team passes to another member (_leave_shared); in the profile - e-mail, country, kid mode and the guardian code,
the sponsor badge and the player's own sponsor claims (task 25.4). The password becomes a marker no password matches.
Every other table that refers to the player stays on purpose, with its reason in KEPT_TABLES (games shared with opponents,
arena results, moderation records); a guard test fails on a table that is in no list (task 45.14).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import ColumnElement, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
from sqlalchemy.orm.attributes import set_committed_value

from src.core.config import settings
from src.core.errors import ApiError
from src.core.types import JsonObject
from src.models.achievement import UserAchievement
from src.models.arena import ArenaReminder
from src.models.beta import Feedback
from src.models.bot_memory import BotRival, BotRivalStat
from src.models.club import Club, ClubMember
from src.models.correspondence import (
    CorrespondenceChallenge,
    CorrespondenceGame,
    CorrespondenceVacation,
    Simul,
    SimulEntry,
)
from src.models.email_token import EmailToken
from src.models.endgame_review import EndgameReview
from src.models.game import Game, GameStatus
from src.models.imported_game import ImportedGame, ImportSubscription
from src.models.ladder import LadderBeaten
from src.models.lesson import LessonProgress
from src.models.moderation import Report
from src.models.oauth import OAuthIdentity
from src.models.patreon import PatreonEvent
from src.models.personality import BotPersonality
from src.models.product_event import ProductEvent
from src.models.push import PushSubscription
from src.models.puzzle import (
    DrillRecord,
    PersonalPuzzle,
    PuzzleAttempt,
    PuzzleAttemptTotal,
    PuzzleTimedScore,
    ThemeProgress,
)
from src.models.rating_history import RatingHistory
from src.models.repertoire import Repertoire, RepertoireCard
from src.models.social import Block, DirectMessage, Follow, HiddenConversation, Notification, Post, PostComment, PostLike
from src.models.study import StudyMaterial
from src.models.team import Team, TeamMember
from src.models.tournament import Tournament, TournamentGame, TournamentPlayer
from src.models.trainer import ExamResult, TrainerResult
from src.models.user import User
from src.services import (
    account_names,
    account_state,
    auth_sessions,
    clubs,
    email_links,
    google_oauth,
    league,
    mail_suppression,
    sponsors,
    two_factor,
    web_push,
)
from src.services.account_state import delete_after
from src.services.username_policy import ANONYMISED_NAME_PREFIX

logger = logging.getLogger(__name__)

# Version of the export document structure ("format" field): bumped when the set or meaning of the fields changes.
# 2 (task 36.4, 02.12.2026): every table the deletion erases is exported, plus settings, the consent record, the rating
# ledger and the reports the player filed.
EXPORT_FORMAT = 2
# The password column of an anonymised account: no hash, so no password matches it (security.check_password refuses a
# value that is not a hash, after the same dummy work) - and nothing is hashed while anonymising (review 2, C-14).
ANONYMISED_PASSWORD_MARKER = "!deleted_no_login!"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# Columns never exported: secrets and internal security or fair-play state, not data about what the player did
# (password and guardian-code hashes, one-time token hashes, the session generation, the internal trust score, push keys).
SECRET_COLUMNS = frozenset({"hashed_password", "kid_guardian_hash", "token_hash", "token_version", "trust_factor",
                            "auth", "p256dh"})


def _plain(value: Any) -> Any:
    """A column value as JSON: dates as ISO text, enums by value."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return getattr(value, "value", value)


def _row(obj: Any) -> JsonObject:
    """Every column of a row except SECRET_COLUMNS."""
    return {column.key: _plain(getattr(obj, column.key)) for column in obj.__table__.columns
            if column.key not in SECRET_COLUMNS}


def _owned(*columns: Any) -> Callable[[int], Any]:
    """The rows where any of the columns is the player."""
    return lambda user_id: or_(*(column == user_id for column in columns))


# Sections exported row by row with all their columns (_row): section -> (model, which rows are the player's).
# Together with the sections built by hand in export_data they cover every table that anonymise erases; the test
# tests/test_account.py checks it, so a new personal table cannot be left out of the export (and
# tests/test_account_erasure_coverage.py that no table referring to the player is in no list).
GENERIC_SECTIONS: dict[str, tuple[Any, Callable[[int], Any]]] = {
    "timed_puzzle_scores": (PuzzleTimedScore, _owned(PuzzleTimedScore.user_id)),
    "activity_days": (ProductEvent, _owned(ProductEvent.user_id)),
    "arena_reminders": (ArenaReminder, _owned(ArenaReminder.user_id)),
    "repertoires": (Repertoire, _owned(Repertoire.user_id)),
    "repertoire_cards": (RepertoireCard, lambda user_id: RepertoireCard.repertoire_id.in_(
        select(Repertoire.id).where(Repertoire.user_id == user_id))),
    "achievements": (UserAchievement, _owned(UserAchievement.user_id)),
    "study_materials": (StudyMaterial, _owned(StudyMaterial.owner_id)),
    "trainer_results": (TrainerResult, _owned(TrainerResult.user_id)),
    "exam_results": (ExamResult, _owned(ExamResult.user_id)),
    "bot_rivalry": (BotRival, _owned(BotRival.user_id)),
    "bot_rivalry_stats": (BotRivalStat, _owned(BotRivalStat.user_id)),
    "rating_history": (RatingHistory, _owned(RatingHistory.user_id)),
    "follows": (Follow, _owned(Follow.follower_id, Follow.followee_id)),
    "notifications": (Notification, _owned(Notification.user_id)),
    # A message the filter held back is the sender's alone until a moderator releases it - the recipient never saw it,
    # so their export does not carry it either (task 45.16, finding C-4; the same rule as direct_messages._seen_by).
    "direct_messages": (DirectMessage, lambda user_id: or_(
        DirectMessage.sender_id == user_id,
        and_(DirectMessage.recipient_id == user_id, DirectMessage.held.is_(False)))),
    # Only the blocks the player made: who blocked them is never told (contact_rules, task 39.203 - the export carried
    # the other side's rows with blocker_id).
    "blocks": (Block, _owned(Block.blocker_id)),
    "hidden_conversations": (HiddenConversation, _owned(HiddenConversation.user_id)),
    "posts": (Post, _owned(Post.author_id)),
    "post_comments": (PostComment, _owned(PostComment.author_id)),
    "post_likes": (PostLike, _owned(PostLike.user_id)),
    "team_memberships": (TeamMember, _owned(TeamMember.user_id)),
    "patreon_events": (PatreonEvent, _owned(PatreonEvent.user_id)),
    "correspondence_vacations": (CorrespondenceVacation, _owned(CorrespondenceVacation.user_id)),
    "correspondence_challenges": (CorrespondenceChallenge, _owned(CorrespondenceChallenge.from_id,
                                                                  CorrespondenceChallenge.to_id)),
    "feedback": (Feedback, _owned(Feedback.user_id)),
    "ladder_rungs_passed": (LadderBeaten, _owned(LadderBeaten.user_id)),
    # What _leave_shared cancels or hands over (independent review of 45.14): the export shows it first.
    "simuls_hosted": (Simul, _owned(Simul.host_id)),
    "simul_entries": (SimulEntry, _owned(SimulEntry.user_id)),
    "teams_owned": (Team, _owned(Team.owner_id)),
    # Puzzle attempts older than a year, as the counts they were folded into (data_retention).
    "puzzle_attempt_totals": (PuzzleAttemptTotal, _owned(PuzzleAttemptTotal.user_id)),
    # The review schedule of the endgame trainer (task 53.2).
    "endgame_reviews": (EndgameReview, _owned(EndgameReview.user_id)),
}
# Personal tables exported by sections built by hand in export_data (or by the service that owns them).
HAND_EXPORTED = frozenset({BotPersonality, LessonProgress, ThemeProgress, PuzzleAttempt, PersonalPuzzle, ImportedGame,
                           ImportSubscription, DrillRecord, Tournament, Club, ClubMember, PushSubscription,
                           OAuthIdentity})
# Personal tables the export leaves out, with the reason: nothing in them is about what the player did.
NOT_EXPORTED = {EmailToken: "one-time link secrets (confirmation and password reset), hashed"}


async def _generic_sections(db: AsyncSession, user: User) -> dict[str, list[JsonObject]]:
    out: dict[str, list[JsonObject]] = {}
    for section, (model, owned) in GENERIC_SECTIONS.items():
        rows = (await db.execute(select(model).where(owned(user.id)))).scalars().all()
        out[section] = [_row(row) for row in rows]
    return out


async def export_data(db: AsyncSession, user: User) -> JsonObject:
    """
    The player's data as one JSON document (GDPR access and portability): profile with ratings, settings and the consent
    record, games (with PGN and opponent name), bot personas, lesson and theme progress, puzzle attempts, personal
    puzzles, imported games and daily-import subscriptions, drill records, tournaments with bots, clubs, sponsor claims,
    sign-in identities, reports filed, and every other table that the deletion erases (GENERIC_SECTIONS: messages,
    posts, comments, likes, follows, blocks, notifications, achievements, repertoires, trainer and exam results, the
    rating ledger, activity days...). Secrets (SECRET_COLUMNS) are never exported.
    """
    games = (await db.execute(
        select(Game).where(or_(Game.white_player_id == user.id, Game.black_player_id == user.id))
        .options(defer(Game.analysis_json))  # not exported; megabytes per reviewed game (review 2, C-14)
        .order_by(Game.created_at)
    )).scalars().all()
    opponent_ids = {g.black_player_id if g.white_player_id == user.id else g.white_player_id for g in games}
    names: dict[int, str] = {}
    if opponent_ids:
        rows = await db.execute(select(User.id, User.username).where(User.id.in_(opponent_ids)))
        names = {row.id: row.username for row in rows}

    personalities = (await db.execute(
        select(BotPersonality).where(BotPersonality.owner_id == user.id))).scalars().all()
    lessons = (await db.execute(select(LessonProgress).where(LessonProgress.user_id == user.id))).scalars().all()
    themes = (await db.execute(select(ThemeProgress).where(ThemeProgress.user_id == user.id))).scalars().all()
    attempts = (await db.execute(select(PuzzleAttempt).where(PuzzleAttempt.user_id == user.id)
                                 .order_by(PuzzleAttempt.created_at))).scalars().all()
    personal = (await db.execute(select(PersonalPuzzle).where(PersonalPuzzle.user_id == user.id))).scalars().all()
    records = (await db.execute(select(DrillRecord).where(DrillRecord.user_id == user.id))).scalars().all()
    tournaments = (await db.execute(select(Tournament).where(Tournament.owner_id == user.id))).scalars().all()
    imported = (await db.execute(select(ImportedGame).where(ImportedGame.user_id == user.id)
                                 .order_by(ImportedGame.id))).scalars().all()
    subscriptions = (await db.execute(select(ImportSubscription).where(ImportSubscription.user_id == user.id)
                                      .order_by(ImportSubscription.source))).scalars().all()

    return {
        "format": EXPORT_FORMAT,
        "exported_at": datetime.now(UTC).isoformat(),
        "profile": {
            "id": user.id, "username": user.username, "email": user.email, "created_at": _iso(user.created_at),
            "ratings": {
                "bullet": user.bullet_rating, "blitz": user.blitz_rating,
                "rapid": user.rapid_rating, "classical": user.classical_rating,
                "ladder": user.ladder_rating, "puzzles": user.puzzle_rating,
            },
            "games_played": {
                "bullet": user.bullet_games_played, "blitz": user.blitz_games_played,
                "rapid": user.rapid_games_played, "classical": user.classical_games_played,
                "ladder": user.ladder_games, "puzzles": user.puzzle_games,
            },
            "sponsor_since": _iso(user.sponsor_since),
            "country": user.country, "avatar": user.avatar,
            # Kid mode and whether a guardian code is set (the code itself is a hash and is not exported).
            "kid_mode": user.kid_mode, "guardian_code_set": user.kid_guardian_hash is not None,
            "two_step_sign_in": two_factor.is_on(user),
            "chat_banned_until": _iso(user.chat_banned_until),
        },
        "settings": {
            "language": user.language, "translation_helper": user.translation_helper,
            "theme_preset": user.theme_preset, "dm_policy": user.dm_policy, "show_presence": user.show_presence,
        },
        # The consent the player gave at registration (task 23.1): which edition of the terms and when.
        "consent": {"terms_version": user.terms_version, "terms_accepted_at": _iso(user.terms_accepted_at)},
        # Reports the player filed: what and why, and the decision (moderators' notes and the reported text stay out).
        "reports_filed": [
            {"kind": r.kind, "reason": r.reason, "comment": r.comment, "subject": r.subject, "status": r.status,
             "action": r.action, "created_at": _iso(r.created_at), "resolved_at": _iso(r.resolved_at)}
            for r in (await db.execute(select(Report).where(Report.reporter_id == user.id)
                                       .order_by(Report.created_at))).scalars().all()
        ],
        **await _generic_sections(db, user),
        # Sponsor claims (task 25.4): the way and the reference the player gave, with the moderator's decision.
        "sponsor_claims": await sponsors.my_claims(db, user),
        "clubs": await clubs.export(db, user),
        "push_subscriptions": await web_push.export(db, user),
        "sign_in_identities": await google_oauth.identities(db, user),
        "games": [
            {
                "id": g.id, "color": "white" if g.white_player_id == user.id else "black",
                "opponent": names.get(g.black_player_id if g.white_player_id == user.id else g.white_player_id),
                "result": g.result, "termination": g.termination, "status": g.status.value,
                "base_time_ms": g.base_time_ms, "increment_ms": g.increment_ms, "is_rated": g.is_rated,
                "created_at": _iso(g.created_at), "finished_at": _iso(g.finished_at), "pgn": g.pgn,
            }
            for g in games
        ],
        "personalities": [
            {"name": p.name, "config_json": p.config_json, "created_at": _iso(p.created_at)} for p in personalities
        ],
        "lessons": [
            {"lesson": lp.lesson_id, "step": lp.step, "steps_total": lp.steps_total,
             "completed_at": _iso(lp.completed_at), "exam_score": lp.exam_score, "exam_total": lp.exam_total}
            for lp in lessons
        ],
        "puzzle_themes": [
            {"theme": tp.theme, "stage": tp.stage, "solved": tp.solved, "mastered": tp.mastered} for tp in themes
        ],
        "puzzle_attempts": [
            {"puzzle_id": a.puzzle_id, "solved": a.solved, "hints_used": a.hints_used,
             "rating_before": a.rating_before, "rating_after": a.rating_after, "at": _iso(a.created_at)}
            for a in attempts
        ],
        "personal_puzzles": [
            {"game_id": pp.game_id, "imported_game_id": pp.imported_game_id, "ply": pp.ply, "fen": pp.fen,
             "played": pp.played, "solution": pp.solution, "done": pp.done}
            for pp in personal
        ],
        # Games from other sites (task 24.1): brought by the player, so they are returned to the same player.
        "imported_games": [
            {"id": g.id, "source": g.source, "external_id": g.external_id, "color": g.color, "white": g.white_name,
             "black": g.black_name, "result": g.result, "speed": g.speed, "played_at": _iso(g.played_at),
             "imported_at": _iso(g.created_at), "pgn": g.pgn}
            for g in imported
        ],
        # The daily import (24.1): the player's usernames on other sites are personal data too.
        "import_subscriptions": [
            {"source": s.source, "username": s.username, "created_at": _iso(s.created_at),
             "last_run_at": _iso(s.last_run_at)}
            for s in subscriptions
        ],
        "drill_records": [{"combo": r.combo, "best": r.best} for r in records],
        "tournaments": [
            {"id": t.id, "format": t.format, "size": t.size, "status": t.status,
             "created_at": _iso(t.created_at), "finished_at": _iso(t.finished_at)}
            for t in tournaments
        ],
    }


# How many games one PGN export request returns; the client requests the rest with an offset.
GAMES_PGN_LIMIT = 5000


async def games_pgn(db: AsyncSession, user: User, offset: int = 0) -> tuple[str, int]:
    """
    All completed games of the player as one PGN document (task 24.3), oldest to newest; at most GAMES_PGN_LIMIT per
    request (further ones via offset). Games with status COMPLETED and a non-empty games.pgn are taken (aborted ones are
    excluded).
    Returns the text and the total number of such games.
    """
    conditions = (
        or_(Game.white_player_id == user.id, Game.black_player_id == user.id),
        Game.status == GameStatus.COMPLETED, Game.pgn.is_not(None), Game.pgn != "",
    )
    total = await db.scalar(select(func.count(Game.id)).where(*conditions)) or 0
    rows = (await db.scalars(
        select(Game.pgn).where(*conditions).order_by(Game.finished_at, Game.id).offset(offset).limit(GAMES_PGN_LIMIT)
    )).all()
    text = "\n\n".join((pgn or "").strip() for pgn in rows)
    return (text + "\n" if text else ""), total


# Tables whose rows belong to the player alone: (model, owner column). Erased by anonymise.
PERSONAL_TABLES = (
    (BotPersonality, BotPersonality.owner_id), (LessonProgress, LessonProgress.user_id),
    (ThemeProgress, ThemeProgress.user_id), (PuzzleAttempt, PuzzleAttempt.user_id),
    (PuzzleAttemptTotal, PuzzleAttemptTotal.user_id),
    (PersonalPuzzle, PersonalPuzzle.user_id), (ImportedGame, ImportedGame.user_id),
    (ImportSubscription, ImportSubscription.user_id),
    (DrillRecord, DrillRecord.user_id), (PuzzleTimedScore, PuzzleTimedScore.user_id),
    (Tournament, Tournament.owner_id), (EmailToken, EmailToken.user_id),
    (ProductEvent, ProductEvent.user_id), (ArenaReminder, ArenaReminder.user_id),
    (Repertoire, Repertoire.user_id), (UserAchievement, UserAchievement.user_id),
    (StudyMaterial, StudyMaterial.owner_id), (TrainerResult, TrainerResult.user_id),
    (ExamResult, ExamResult.user_id), (BotRival, BotRival.user_id), (BotRivalStat, BotRivalStat.user_id),
    (Club, Club.coach_id), (PushSubscription, PushSubscription.user_id), (OAuthIdentity, OAuthIdentity.user_id),
    (PatreonEvent, PatreonEvent.user_id),
    # Task 45.14: these were left behind - free-text feedback, correspondence vacations, passed ladder rungs.
    (Feedback, Feedback.user_id), (CorrespondenceVacation, CorrespondenceVacation.user_id),
    (LadderBeaten, LadderBeaten.user_id),
    # Task 53.2: the review schedule of the endgame trainer.
    (EndgameReview, EndgameReview.user_id),
)
# Rows of a PERSONAL_TABLES model that anonymise keeps, by model: a condition on the row (task 39.96). A tournament whose
# game a forfeit row of the rating ledger refers to (rating_history.tournament_game_id, RESTRICT) stays with the
# anonymised owner: deleting it cascades to that game and the erasure failed, retried every day for ever. It holds
# nothing personal (no name, no text), and the rating history stays complete, like the games kept in KEPT_TABLES;
# an unfinished one is closed as a withdrawal.
KEPT_ROWS: dict[type[Any], ColumnElement[bool]] = {
    Tournament: Tournament.id.in_(select(TournamentGame.tournament_id).join(
        RatingHistory, RatingHistory.tournament_game_id == TournamentGame.id)),
}
# Foreign keys with RESTRICT that the erasure's cascade reaches, and how anonymise avoids them: (referring table,
# referred table) -> the reason. tests/test_account_erasure_coverage.py walks the schema and fails on any other one, so
# a new RESTRICT under an erased table cannot block the erasure again (task 39.96).
ERASURE_CASCADE_RESTRICTS: dict[tuple[str, str], str] = {
    ("rating_history", "tournament_games"): "KEPT_ROWS keeps the tournament of a forfeit, so its games are not deleted",
}
# Social rows: (model, columns - a row goes when any of them is the player). Comments and likes go before posts; posts
# take the rest of their comments and likes with them (ON DELETE CASCADE).
SOCIAL_TABLES = (
    (Follow, (Follow.follower_id, Follow.followee_id)), (Notification, (Notification.user_id,)),
    (DirectMessage, (DirectMessage.sender_id, DirectMessage.recipient_id)),
    (Block, (Block.blocker_id, Block.blocked_id)),
    (HiddenConversation, (HiddenConversation.user_id, HiddenConversation.other_id)),
    (PostComment, (PostComment.author_id,)), (PostLike, (PostLike.user_id,)), (Post, (Post.author_id,)),
    (TeamMember, (TeamMember.user_id,)), (ClubMember, (ClubMember.user_id,)),
    # Task 45.14: open correspondence challenges, sent and received (they stayed listed and acceptable).
    (CorrespondenceChallenge, (CorrespondenceChallenge.from_id, CorrespondenceChallenge.to_id)),
)
# Tables that refer to the player and stay after the erasure, with the reason (task 45.14). A guard test
# (tests/test_account_erasure_coverage.py) fails when a table referring to users is in none of PERSONAL_TABLES,
# SOCIAL_TABLES and this map, so a new personal table cannot be forgotten again.
KEPT_TABLES: dict[str, str] = {
    "event_actions": "the organiser's log of a custom tournament (task 47.5): its other players read it too; the erased "
                     "account shows in it as the anonymised name",
    "event_invites": "an entry of another player's invitation list (sprint 47); it names only the anonymised account",
    "games": "shared with the opponent: the game stays in their history and rating under deleted_<id> (the PGN tags too, "
             "account_names.scrub)",
    "moves": "the moves of those shared games",
    "active_game_players": "a game in progress refuses the deletion, so nothing of the player is left here",
    "correspondence_games": "shared with the opponent, like games",
    "rating_history": "the rating points of those shared games, under the anonymised name",
    "arena_players": "arena standings are other players' results too",
    "arena_games": "the pairings of those standings",
    "arena_awards": "the podium of a finished arena belongs to its other players too",
    "tournament_players": "only the player's own tournaments with bots hold them; those go (ON DELETE CASCADE), except a "
                          "tournament with a forfeit in the rating ledger (KEPT_ROWS), which keeps its seats: user_id "
                          "points to the anonymised row; a seat of the player's own personality loses its name and setup; the "
                          "rest is ratings and places",
    "reports": "moderation records concern other players too; the reported words stay as evidence (moderation and legal "
               "claims), while the player's own comments as a reporter are emptied (_leave_shared)",
    "moderation_actions": "the moderation audit log, the moderator's note included (the record of a decision)",
    "invites": "the invite audit: who issued a code and how many used it, and the moderator's note on whom a code was "
               "given; the link from the deleted player to the code (users.invite_id) is cleared",
    "library_annotations": "site content written for every reader of the library",
    "library_collections": "site content: collections are kept by the library's curators",
    "simuls": "an open one is cancelled (_leave_shared); a running or finished one is the record of its boards",
    "simul_entries": "an entry in an open simul goes (_leave_shared); in a started one it is the record of a board",
    "teams": "the player leaves (league.remove_member): the earliest member becomes the owner, the last one takes it",
    "events": "a custom tournament is its players' results too; its organiser shows as the anonymised name",
}


async def _ensure_not_in_game(db: AsyncSession, user: User) -> None:
    """
    409 account_in_game while the player has a live game in progress or awaiting start, 409 account_in_correspondence
    while a correspondence or simul game (a simul board is a correspondence game) is active: it must be finished or
    resigned first, so no opponent is left with a game against deleted_<id> that can never move again (task 42.11).
    """
    active = await db.scalar(select(Game.id).where(
        or_(Game.white_player_id == user.id, Game.black_player_id == user.id),
        Game.status.in_((GameStatus.PENDING, GameStatus.IN_PROGRESS)),
    ).limit(1))
    if active is not None:
        raise ApiError(409, "account_in_game")
    correspondence = await db.scalar(select(CorrespondenceGame.id).where(
        or_(CorrespondenceGame.white_id == user.id, CorrespondenceGame.black_id == user.id),
        CorrespondenceGame.status == "active",
    ).limit(1))
    if correspondence is not None:
        raise ApiError(409, "account_in_correspondence")


def deletion_date(user: User) -> datetime | None:
    """When a requested deletion will be carried out; None - no deletion is requested."""
    if user.deletion_requested_at is None:
        return None
    return delete_after(user.deletion_requested_at, settings.ACCOUNT_DELETION_GRACE_DAYS)


async def request_deletion(db: AsyncSession, user: User, now: datetime | None = None) -> datetime:
    """
    Step 1: closes the account and schedules its anonymisation after the grace period; returns that moment. The data stays
    until then. All tokens are revoked, open connections are closed and fair-play sessions are dropped, so the player is
    logged out everywhere at once.
    """
    from src.services.matchmaker import MatchmakingError, matchmaker

    requested = now or datetime.now(UTC)
    try:
        # The player's start reservation is held from the game check to the commit (task 39.214): a reserved start in
        # progress refuses the closing (it would leave a game against a closed account), and no reserved start begins
        # meanwhile - each reads both accounts open with its reservations held (matchmaker._start_reserved_game). The
        # starts without a reservation (Swiss and match rounds, correspondence, simuls) share the players' account locks
        # (account_state.lock_open_accounts); the closing takes its own alone before it looks for games (task 39.218), so
        # either the start commits first and the check sees its game, or the start waits and reads the account closed.
        async with matchmaker.holding(user.id) as still_held:
            await account_state.hold_against_starts(db, user.id)
            await _ensure_not_in_game(db, user)
            user.deletion_requested_at = requested
            await auth_sessions.bump_token_version(db, user)
            # The closed account's devices get no more notifications during the grace period (task 39.63); a restore
            # lets the player turn push on again.
            await web_push.forget_all(db, user.id)
            # An address letter asked for before is spent (review of 39.116): an owner closing the account after a leak
            # and restoring it later must not find an intruder's mailbox bound in between.
            await email_links.spend_unused(db, user.id, email_links.VERIFY)
            # A closing slower than the reservation's lifetime may have let a reserved start in: nothing is committed then.
            if not await still_held():
                await db.rollback()
                raise MatchmakingError("players_busy")
            await db.commit()
    except MatchmakingError:
        # A start is under way, not a game in progress (task 39.218): a moment later the closing either goes through or
        # meets that game as account_in_game.
        raise ApiError(409, "account_game_starting") from None

    # Fair-play sessions (ladder, tournament) and open WebSockets.
    from src.services import ladder
    from src.services.connection_manager import manager

    for scope in ladder.SCOPES:
        await ladder.clear_session(user.id, scope)
    # The open lobby challenge goes too (task 42.11); until it is gone, matchmaker.accept_challenge refuses it (task 51.4).
    # A private invite link dies with the account (matchmaker.start_game_from_invite refuses a closed author).
    await matchmaker.leave_queue(user.id)
    await manager.revoke_sessions(user.id)
    # The long-login sessions too, like "log out everywhere": the version bump already refuses them; this erases them.
    await auth_sessions.forget_all_after_revoke(user.id)   # a Redis failure after the commit is only logged
    return delete_after(requested, settings.ACCOUNT_DELETION_GRACE_DAYS)


async def restore(db: AsyncSession, user: User) -> None:
    """
    Cancels a requested deletion; the caller has checked the password. One conditional UPDATE (task 39.118): the daily
    purge locks the row while it anonymises it, so a restore at that moment waits and then finds the account erased -
    refused like any sign-in to an erased account (401 login_failed), never a session for a row that is gone.
    """
    restored = await db.scalar(update(User).where(User.id == user.id, User.deleted_at.is_(None))
                               .values(deletion_requested_at=None).returning(User.id)
                               .execution_options(synchronize_session=False))
    await db.commit()
    if restored is None:
        raise ApiError(401, "login_failed")
    set_committed_value(user, "deletion_requested_at", None)


async def _anonymous_name(db: AsyncSession, user_id: int) -> str:
    """
    deleted_<id>, or deleted_<id>_<n> when an account registered before such names were refused already has it: a
    taken name would fail the unique username_key and the purge would retry it every day (review 2, C-14).
    """
    base = f"{ANONYMISED_NAME_PREFIX}{user_id}"
    taken = set((await db.execute(select(User.username_key).where(
        User.id != user_id, User.username_key.startswith(base, autoescape=True),
    ))).scalars())
    if base not in taken:
        return base
    return next(f"{base}_{n}" for n in range(1, len(taken) + 2) if f"{base}_{n}" not in taken)


async def _leave_shared(db: AsyncSession, user: User) -> None:
    """
    Shared things the player takes part in (task 45.14): the player's open simuls are cancelled with their entries, their
    entries in other open simuls go, and they leave their team (ownership passes on, see league.remove_member). Started
    simuls stay as the record of their boards.
    """
    open_simuls = select(Simul.id).where(Simul.status == "open")
    own_open = select(Simul.id).where(Simul.host_id == user.id, Simul.status == "open")
    await db.execute(delete(SimulEntry).where(or_(SimulEntry.simul_id.in_(own_open),
                                                  (SimulEntry.user_id == user.id) & SimulEntry.simul_id.in_(open_simuls))))
    await db.execute(delete(Simul).where(Simul.host_id == user.id, Simul.status == "open"))
    await league.remove_member(db, user.id)
    # The player's own words in reports they filed (the comment) go; the report itself stays (KEPT_TABLES).
    await db.execute(update(Report).where(Report.reporter_id == user.id).values(comment=None))
    # A team still owned by the player (one they did not belong to - the data allows it): it passes to its earliest
    # member, or goes when nobody is left in it. Each team row is locked first, as league.remove_member does (task 39.238):
    # a join committing while the team is deleted would otherwise answer success and then lose its membership to the
    # cascade.
    for team in (await db.execute(select(Team).where(Team.owner_id == user.id).with_for_update()
                                  .execution_options(populate_existing=True))).scalars().all():
        heir = (await db.execute(select(TeamMember.user_id).where(TeamMember.team_id == team.id)
                                 .order_by(TeamMember.joined_at, TeamMember.id))).scalars().first()
        if heir is None:
            await db.delete(team)
        else:
            team.owner_id = heir


async def anonymise(db: AsyncSession, user: User, now: datetime | None = None) -> None:
    """
    Step 2: erases personal and social data and anonymises the users row (see the module description). The row stays so
    that games keep their opponent; its name becomes deleted_<id> (or a free variant of it, see _anonymous_name).
    """
    await _leave_shared(db, user)
    for model, column in PERSONAL_TABLES:
        kept = KEPT_ROWS.get(model)
        await db.execute(delete(model).where(column == user.id, *(() if kept is None else (~kept,))))
    # A tournament kept for its forfeit (KEPT_ROWS) may be unfinished: it is closed as a withdrawal, so nothing plays its
    # bot games on and no rating moves for the erased account (review of 39.96).
    moment = now or datetime.now(UTC)
    await db.execute(update(Tournament).where(Tournament.owner_id == user.id, Tournament.status == "active")
                     .values(status="finished", finished_at=moment, withdrawn_at=moment))
    # Its seats of the player's own bot personalities keep no name or setup the player wrote (the personalities go).
    await db.execute(update(TournamentPlayer).where(
        TournamentPlayer.tournament_id.in_(select(Tournament.id).where(Tournament.owner_id == user.id)),
        TournamentPlayer.kind == "personality").values(personality_name=None, config_json=None))
    for social_model, columns in SOCIAL_TABLES:
        await db.execute(delete(social_model).where(or_(*(column == user.id for column in columns))))

    anonymous = await _anonymous_name(db, user.id)
    # The copies of the name in game records, other players' notifications and cards go first (task 51.2).
    # created_at is read by a query: a server default is not loaded on an object fresh from an insert.
    registered_at = await db.scalar(select(User.created_at).where(User.id == user.id))
    await account_names.scrub(db, user.id, user.username, anonymous, registered_at=registered_at)
    user.username = anonymous
    user.username_key = anonymous
    if user.email:
        await mail_suppression.forget(db, user.email)  # even the hashed address goes with the account (task 41.1)
    user.email = None
    # Country from the profile (task 33.6) is personal data; points already earned for a conference in arenas stay.
    user.country = None
    user.country_season = None
    user.invite_id = None  # which partner link brought the person in (task 51.2); the invite's use count stays
    # The chosen picture (task 39.214): a set code, not a photo, but a trace of the person next to deleted_<id>.
    user.avatar = None
    user.kid_mode = False
    user.kid_guardian_hash = None
    # Roles and marks go with the person (task 42.11): deleted_<id> moderates nothing and coaches nobody.
    user.is_moderator = False
    user.coach_verified_at = None
    user.translation_helper = False
    two_factor.clear(user)  # the authenticator secret and recovery codes (task 35.13)
    # The sponsor badge and the player's own sponsor claims (task 25.4): the claims hold payment references.
    user.sponsor_since = None
    await db.execute(delete(Report).where(Report.kind == sponsors.CLAIM_KIND, Report.reporter_id == user.id))
    # A marker that is no hash: no password matches it (security.check_password), and no hash is computed while the
    # anonymising transaction holds its locks (review 2, C-14).
    user.hashed_password = ANONYMISED_PASSWORD_MARKER
    user.deleted_at = now or datetime.now(UTC)
    await auth_sessions.bump_token_version(db, user)
    await db.commit()
    # The player left their team (_leave_shared): the league's cached standing goes after the commit (TD-36).
    await league.standing_changed()


def _due(cutoff: datetime) -> tuple[ColumnElement[bool], ...]:
    """The accounts whose grace period ended by `cutoff` and that are not erased yet."""
    return User.deletion_requested_at.is_not(None), User.deletion_requested_at <= cutoff, User.deleted_at.is_(None)


async def _lock_due(db: AsyncSession, user_id: int, cutoff: datetime) -> User | None:
    """
    The account locked for its erasure and read afresh (a rollback of a failed one expires every object the session
    holds), or None when it is no longer due. The list of due accounts is read without a lock, so a player may restore
    in between (task 39.118): the conditions are checked again under the lock, and a restore that comes later waits for
    the erasure's commit. FOR NO KEY UPDATE, like every users lock (task 39.125); populate_existing - a player already
    in the session is re-read, so the erasure sees the current profile. The erasure's own UPDATE of the unique name
    raises the lock to FOR UPDATE at its flush, as it did before this lock existed: an insert referring to the player
    in that moment waits for the commit.
    """
    user: User | None = await db.scalar(select(User).where(User.id == user_id, *_due(cutoff))
                                        .with_for_update(key_share=True).execution_options(populate_existing=True))
    return user


async def purge_due(db: AsyncSession, now: datetime | None = None) -> int:
    """
    The daily purge: anonymises every account whose grace period has passed and returns how many. An account that is
    somehow in a game is skipped until the next run.
    """
    moment = now or datetime.now(UTC)
    cutoff = moment - timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS)
    due_ids = list((await db.execute(select(User.id).where(*_due(cutoff)))).scalars())
    done = 0
    for user_id in due_ids:
        user = await _lock_due(db, user_id, cutoff)
        if user is None:
            await db.rollback()  # restored (or erased) since the list was read: nothing to do, the lock ends
            continue
        try:
            await _ensure_not_in_game(db, user)
        except ApiError:
            await db.rollback()
            logger.info("account purge postponed: a game is in progress", extra={"user_id": user_id})
            continue
        try:
            await anonymise(db, user, moment)
        except SoftTimeLimitExceeded:
            raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
        except Exception:
            # One account that cannot be erased (a constraint, a missing row) must not stop the erasure of the others:
            # it is undone, logged with its id and retried by the next daily run (review 2, C-14).
            await db.rollback()
            logger.exception("account purge failed for one account", extra={"user_id": user_id})
            continue
        done += 1
    return done
