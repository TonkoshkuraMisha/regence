"""
Encryption of small secrets kept in the database (task 35.13): the two-step sign-in secret of a player
(users.totp_secret_enc). A database copy or a leaked backup then does not hand out the codes of every account.

Fernet (AES-128-CBC with HMAC-SHA256, the cryptography library) with a key derived from SECRET_KEY by HKDF-SHA256 under
its own label, so the token signing key itself is never used for encryption. Rotating SECRET_KEY makes stored secrets
unreadable; that is logged (a silent None made every code look like a failed attempt, task 39.7), and a player signs in
with a recovery code and sets two-step sign-in up anew (src/services/two_factor.py, begin_setup); without recovery
codes the owner resets it (scripts/reset_two_factor.py, DEPLOY.md).
"""

import base64
import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from src.core.config import settings

logger = logging.getLogger(__name__)

# The HKDF label: a key for this purpose only, unrelated to the JWT signature made with the same SECRET_KEY.
_INFO = b"regence:secret-box:v1"


@lru_cache(maxsize=4)
def _fernet(secret_key: str) -> Fernet:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(secret_key.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def seal(plain: str) -> str:
    """The encrypted form for the database."""
    return _fernet(settings.SECRET_KEY).encrypt(plain.encode()).decode()


# What a value that cannot be opened means for its owner, by default (the two-step secret, the first use of the box).
TWO_STEP_CONSEQUENCE = "two-step sign-in works only with recovery codes until it is set up again"


def open_sealed(sealed: str, owner: str = "", consequence: str = TWO_STEP_CONSEQUENCE) -> str | None:
    """
    The plain text, or None when it cannot be read (another SECRET_KEY, a damaged value) - logged as a warning naming
    the owner (an id like "user 17", never the value) and what it means (consequence), so the operator sees what to do.
    """
    try:
        return _fernet(settings.SECRET_KEY).decrypt(sealed.encode()).decode()
    except (InvalidToken, ValueError):
        logger.warning("A sealed secret of %s cannot be opened with the current SECRET_KEY: rotated key or damaged "
                       "value (%s)", owner or "an unnamed owner", consequence)
        return None
