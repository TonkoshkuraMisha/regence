"""
The Patreon event ledger (task 36.12, owner paper 09 E2): every signed webhook delivery that was applied, one row each.
The SHA-256 of the trigger and the signed body is unique, so a delivery sent again (Patreon's retry or a replayed
capture) is recognised and changes nothing. A row keeps what the event said about the membership - Patreon's member id,
the patron status, the entitled amount and the last charge - and what was done; the member's e-mail is never stored (it
is only compared with the confirmed e-mails). Written by src/services/patreon.py; the matched player's rows are in the
account export and are erased with the account (src/services/account.py).
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class PatreonEvent(Base):
    """One applied Patreon webhook delivery."""
    __tablename__ = "patreon_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    # The hex SHA-256 of the trigger and the signed request body (patreon.delivery_key): the replay key.
    body_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    event: Mapped[str] = mapped_column(String(40))
    member_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    patron_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    amount_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_charge_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_charge_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # What the delivery did: granted, already, no_player or ignored (patreon.handle).
    result: Mapped[str] = mapped_column(String(16))
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True,
                                                index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
