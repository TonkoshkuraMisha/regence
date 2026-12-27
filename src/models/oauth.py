"""
Sign-in identities of other providers (task 23.4): "this Google account is this player". A player may have one identity
per provider; the provider's subject id (the ID token's sub) is unique per provider. The flow - src/services/google_oauth.py.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of

# The providers a player can sign in with (owner decision 28.11.2026: Google yes, Apple not now; 27.12.2026: Lichess,
# task 55.2 - src/services/lichess_oauth.py).
OAUTH_PROVIDERS = ("google", "lichess")


class OAuthIdentity(Base):
    """A player's identity at a sign-in provider."""
    __tablename__ = "oauth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_oauth_identity_subject"),
        UniqueConstraint("user_id", "provider", name="uq_oauth_identity_user"),
        one_of("oauth_identities", "provider", OAUTH_PROVIDERS),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(20))
    # The provider's stable account id (Google's "sub", Lichess's lower-case user id); not the e-mail, which a person
    # can change.
    subject: Mapped[str] = mapped_column(String(255))
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
