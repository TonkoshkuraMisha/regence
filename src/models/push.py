"""
Web Push subscriptions (task 24.2): a browser of a player that agreed to system notifications. The browser gives an
endpoint of its push service and two keys to encrypt the message with; src/services/web_push.py sends to them and drops a
subscription the push service says is gone.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class PushSubscription(Base):
    """One browser's push subscription; the endpoint is unique (a browser re-subscribing moves it to the new player)."""
    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    # The browser's public key (p256dh) and the authentication secret, base64url as the browser gives them.
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
