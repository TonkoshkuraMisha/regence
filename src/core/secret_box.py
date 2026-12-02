"""
Encryption of small secrets kept in the database (task 35.13): the two-step sign-in secret of a player
(users.totp_secret_enc). A database copy or a leaked backup then does not hand out the codes of every account.

Fernet (AES-128-CBC with HMAC-SHA256, the cryptography library) with a key derived from SECRET_KEY by HKDF-SHA256 under
its own label, so the token signing key itself is never used for encryption. Rotating SECRET_KEY makes stored secrets
unreadable: the players then set two-step sign-in up again (DEPLOY.md, secrets rotation).
"""

import base64
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from src.core.config import settings

# The HKDF label: a key for this purpose only, unrelated to the JWT signature made with the same SECRET_KEY.
_INFO = b"regence:secret-box:v1"


@lru_cache(maxsize=4)
def _fernet(secret_key: str) -> Fernet:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(secret_key.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def seal(plain: str) -> str:
    """The encrypted form for the database."""
    return _fernet(settings.SECRET_KEY).encrypt(plain.encode()).decode()


def open_sealed(sealed: str) -> str | None:
    """The plain text, or None when it cannot be read (another SECRET_KEY, a damaged value)."""
    try:
        return _fernet(settings.SECRET_KEY).decrypt(sealed.encode()).decode()
    except (InvalidToken, ValueError):
        return None
