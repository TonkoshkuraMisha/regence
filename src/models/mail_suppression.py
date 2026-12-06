"""
Addresses mail must not go to (task 41.1): the provider (Brevo) reported a permanent failure - a hard bounce, an invalid
or blocked address - or a spam complaint. Sending on would hurt the domain's reputation and, for a complaint, ignore
the recipient's wish. A row holds the SHA-256 of the normalised address (never the address itself), the reason and the
time; written by src/services/mail_suppression.py from the Brevo webhook (src/api/mail.py), read by
src/services/mailer.send before every letter, and removed when the account whose address it is gets deleted
(src/services/account.py).
"""

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of

# Why an address is suppressed (Brevo's transactional webhook events that mean "do not send again").
SUPPRESSION_REASONS = ("hard_bounce", "invalid_email", "blocked", "spam")


class MailSuppression(Base):
    """One address that receives no more mail."""
    __tablename__ = "mail_suppressions"
    __table_args__ = (one_of("mail_suppressions", "reason", SUPPRESSION_REASONS),)

    # The hex SHA-256 of the trimmed, lower-cased address (mail_suppression.address_key).
    address_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    reason: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
