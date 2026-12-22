"""
A player (the users table). The same table holds bots and archived players from PGN - they have is_bot and no username_key;
an archive player also has is_archive. Which rows are real players is decided in one place, src/services/player_kinds.py.

What is stored: the name and the case-insensitive name key, the password hash and the token version (src/core/security.py),
an optional confirmed e-mail, four ratings by time-control categories and the game counters for them
(src/services/rating.py), the ladder rating and the puzzle solver rating, anti-cheat flags (trust_factor, is_cheater -
src/services/anticheat.py), the moderator role, interface settings (language, theme, avatar), the country for conferences
(src/services/conferences.py). When an account is deleted the row is not erased but anonymised
(src/services/account.py).
"""

from datetime import datetime
from typing import Literal

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, validates
from sqlalchemy.sql import func

from src.core.name_skeleton import name_skeleton
from src.models.base import Base, one_of

# Who can write direct messages to the player (src/services/direct_messages.py, POLICIES).
DM_POLICIES = ("all", "following", "nobody")

RatingCategory = Literal["bullet", "blitz", "rapid", "classical"]
RATING_CATEGORIES: tuple[RatingCategory, ...] = ("bullet", "blitz", "rapid", "classical")


# The width of users.username: wider than today's registration cap (schemas.user.USERNAME_MAX_LENGTH), since older
# accounts and names grown by NFKC normalisation are longer; the sign-in bounds a typed name by it (task 39.86).
USERNAME_COLUMN_LENGTH = 50


class User(Base):
    """
    A users table record: a live player, a bot or an archived player from PGN. What is in which fields - in the module
    description above.
    """
    __tablename__ = "users"
    __table_args__ = (
        one_of("users", "dm_policy", DM_POLICIES),
        # An archive player is always a non-playing row too (player_kinds.real_players filters by is_bot alone).
        CheckConstraint("NOT is_archive OR is_bot", name="ck_users_archive_is_bot"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(USERNAME_COLUMN_LENGTH), unique=True, index=True)
    # The normalised name (casefold) of accounts that log in by password: case-insensitive
    # uniqueness ("Misha" and "misha" are one account) and login in any case. For archived players
    # from PGN and bots it is NULL: their names from game headers can differ only by case,
    # and a unique index does not restrict NULL.
    username_key: Mapped[str | None] = mapped_column(String(50), unique=True, index=True, nullable=True)
    # What the name looks like (src/core/name_skeleton.py, task 35.13): set from username by _set_skeleton for every
    # row, so a new name that only looks like a taken one (Cyrillic look-alike letters) is refused at registration.
    username_skeleton: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True)
    # A password hash: Argon2id, or bcrypt from before task 35.13 (src/core/security.py).
    # For bots and archived players - a marker that is not a hash
    # ("!historical_bot_no_login!" - src/api/bots.py, player_kinds.ARCHIVE_PASSWORD_MARKER - src/db/seed.py): one cannot
    # log in as them. Archive players are told apart by is_archive, not by the marker.
    hashed_password: Mapped[str] = mapped_column(String)
    # The token version: part of the JWT and checked on every verification. An increase (password change,
    # "log out on all devices") invalidates all tokens issued earlier.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # The account was deleted at the player's request (task 17.5): the name is replaced by deleted_<id>, the password is
    # unusable, personal data
    # is erased; games stay with the opponents without their name.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The player asked to delete the account (task 23.1): the account is closed at once (no login, hidden from others) and is
    # anonymised after the grace period (ACCOUNT_DELETION_GRACE_DAYS); logging in with the password during that period can
    # restore it (src/services/account.py). The index serves the daily purge.
    deletion_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    # Kid mode (task 23.1, src/services/kid_mode.py): no free-text chat, messages or feed. Turned on at registration for
    # players under 16 (with a guardian's consent) or by the player in the settings. kid_guardian_hash is the guardian
    # code, hashed like a password: when set, only that code turns kid mode off.
    kid_mode: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    kid_guardian_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    # The invitation the player registered with (task 26.2, src/services/beta.py): partner links of clubs and bloggers show
    # how many of the people who came through them started to play. NULL - registered without a code or before 25.11.2026.
    # use_alter: invites.created_by points back at users, so this key is created after both tables (no table order cycle).
    invite_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("invites.id", ondelete="SET NULL", use_alter=True, name="users_invite_id_fkey"),
        nullable=True, index=True)
    # The confirmed e-mail (task 17.5) - optional; needed for password reset. Only a confirmed one is stored:
    # an address that has not been confirmed yet lives in a one-time link (EmailToken), so someone else's address cannot be
    # taken this way.
    email: Mapped[str | None] = mapped_column(String(254), unique=True, index=True, nullable=True)
    # Consent to the terms at registration (task 23.1, src/services/legal.py): the edition of the documents and the moment of
    # consent.
    # NULL for archived players from PGN, bots and accounts created before consent existed.
    terms_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The ELO rating separately for each time-control category (as on chess.com and
    # lichess.org) - there is no single "general" rating any more, bullet/blitz/rapid/classical are not
    # comparable with each other. The category is determined by the game's base_time_ms/increment_ms,
    # see src.services.rating.classify_time_control.
    bullet_rating: Mapped[int] = mapped_column(Integer, default=1200, server_default="1200", nullable=False)
    blitz_rating: Mapped[int] = mapped_column(Integer, default=1200, server_default="1200", nullable=False)
    rapid_rating: Mapped[int] = mapped_column(Integer, default=1200, server_default="1200", nullable=False)
    classical_rating: Mapped[int] = mapped_column(Integer, default=1200, server_default="1200", nullable=False)

    # The number of rated games played in each category - determines the ELO K-factor
    # (for beginners the rating moves faster). Stored as a counter rather than via COUNT(*) over
    # games on every game finish.
    bullet_games_played: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    blitz_games_played: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    rapid_games_played: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    classical_games_played: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    # The club ladder (task 10.4): a separate rating in games with bots without engine hints and
    # takebacks. The beaten rungs are the table ladder_beaten (src/models/ladder.py), the current one is computed by
    # src/services/ladder.py.
    ladder_rating: Mapped[int] = mapped_column(Integer, default=1000, server_default="1000", nullable=False)
    ladder_games: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # The puzzle solver rating (task 13.1) is a separate category, it does not affect game ratings.
    puzzle_rating: Mapped[int] = mapped_column(Integer, default=1500, server_default="1500", nullable=False)
    puzzle_games: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Personal records of the timed mode (task 13.3): puzzles solved in 3 and in 5 minutes.
    puzzle_best_3: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    puzzle_best_5: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    # A historical bot (a playable AI) or an archived historical player (games from PGN,
    # can be viewed but not played) - not a real registered player, outside the leaderboard.
    is_bot: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # A player of the masters' archive (task 29.2): their games are the archive (Watch, opening explorer). Before, the
    # archive was recognised by the password marker (player_kinds.ARCHIVE_PASSWORD_MARKER); migration b5e2c8f1a7d3 set
    # the flag from it.
    is_archive: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)

    # Anti-cheat (src/services/anticheat.py): the trust factor starts at 100 and decreases with penalties for a "machine"
    # move rhythm; below settings.AC_THRESHOLDS.review_trust_below a review request goes to a moderator. Only a
    # moderator sets or removes is_cheater (task 35.5, src/services/moderation.py).
    is_cheater: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    trust_factor: Mapped[int] = mapped_column(Integer, default=100)
    # Moderation (task 17.4): the moderator role (scripts/make_moderator.py) and chat disabled until a moment.
    is_moderator: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # Two-step sign-in (task 35.13, src/services/two_factor.py): the authenticator secret, encrypted (src/core/secret_box.py);
    # it is set when the player starts the setup and counts only once totp_enabled_at is set by a confirmed code. The last
    # accepted time step refuses a replayed code; the recovery codes are stored as SHA-256 hashes (a JSON list), each
    # works once. A moderator acts as one only with the setup the owner endorsed (two_factor.acts_as_moderator, below).
    totp_secret_enc: Mapped[str | None] = mapped_column(String(255), nullable=True)
    totp_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    totp_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    totp_recovery: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The two-step setup the owner endorsed when appointing the moderator (scripts/make_moderator.py copies
    # totp_enabled_at here; cold audit 03.12.2026, task 39.1): the role acts only while totp_enabled_at is still that
    # value, so a setup made later with a stolen password gives no powers until the owner appoints again.
    moderator_two_factor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The owner checked this coach (scripts/verify_coach.py, task 41.11, owner decision P4): only then may a child in
    # kid mode join their club (src/services/clubs.py).
    coach_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    chat_banned_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Languages (task 17.7): the interface language is stored in the profile (moves between devices) and the "translation
    # helper" mode - the "Suggest a text fix" button.
    language: Mapped[str | None] = mapped_column(String(2), nullable=True)
    translation_helper: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # Appearance (task 18.3): the chosen theme set (a code from frontend/src/config/themePresets.ts) - moves between
    # devices; a guest keeps it in the browser.
    theme_preset: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # An avatar (task 18.4; task 48.30): a picture of a set bundled with the site and a background colour, for example
    # "wN-3" (a Lewis piece), "fantasy.wQ-2" or "lorelei.07-5"; none - chosen by name. Codes: src/services/avatars.py.
    avatar: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Who can write direct messages (task 30.1): all | following (only those I follow) | nobody.
    dm_policy: Mapped[str] = mapped_column(String(16), default="all", server_default="all", nullable=False)
    # Whether others see my online status dot (task 44.1, src/services/presence.py): off - nobody sees the dot, the
    # player themselves still do. It hides the dot only: a game in progress is still listed among the live games and in
    # tournament tables (review A-9; the setting's hint says so). A child in kid mode is shown only to the players the
    # child follows, whatever this says.
    show_presence: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    # Conference (task 33.6, src/services/conferences.py): the country the player themselves set in the profile (an ISO code
    # 3166-1 alpha-2), and the season "YYYY-MM" in which they last changed the conference (one change per season).
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    country_season: Mapped[str | None] = mapped_column(String(7), nullable=True)
    # Sponsor (task 25.4, src/services/sponsors.py): since when the player has the sponsor badge; set by a moderator's
    # grant_sponsor on a claim, NULL - no badge. The badge gives nothing in play.
    sponsor_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @validates("username")
    def _set_skeleton(self, _key: str, value: str) -> str:
        """Keeps username_skeleton in step with the name, whoever sets it (registration, bots, archive, deletion)."""
        self.username_skeleton = name_skeleton(value)[:50] if value else None
        return value

    def rating_for(self, category: RatingCategory) -> int:
        """The player's rating in a time-control category (the column <category>_rating)."""
        rating: int = getattr(self, f"{category}_rating")
        return rating

    def games_played_for(self, category: RatingCategory) -> int:
        """The number of rated games in a category (the column <category>_games_played) - the K-factor depends on it."""
        played: int = getattr(self, f"{category}_games_played")
        return played


# Profile, registration, player search and reports look up the name case-insensitively (lower(username)): without an index on
# this
# expression every such query read the whole table (database audit 29.1).
Index("ix_users_username_lower", func.lower(User.username))
# Password reset (without login) and the address check look a confirmed e-mail up case-insensitively
# (email_links.address_is): the plain index on email cannot serve lower(email), so each request read the whole table
# (task 39.98).
Index("ix_users_email_lower", func.lower(User.email))

# Leaderboards (task 29.2): the top of a rating category among ranked players (player_kinds.ranked_players). The
# condition is the same as the query's, so the database reads the index from the top instead of sorting every row of
# users; the thousands of bot and archive rows are not in these indexes at all.
RANKED_PLAYERS_WHERE = text("is_bot IS false AND is_cheater IS false AND deleted_at IS NULL "
                            "AND deletion_requested_at IS NULL")
for _category in RATING_CATEGORIES:
    Index(f"ix_users_ranked_{_category}", getattr(User, f"{_category}_rating"), postgresql_where=RANKED_PLAYERS_WHERE)
