"""
Time-based one-time passwords (TOTP, RFC 6238 over HOTP, RFC 4226) for two-step sign-in (task 35.13, standard section 10:
"2FA mandatory for moderators and administrators").

Pure rules, no database or network: a new secret, the otpauth:// link an authenticator app reads, the code of a time
step and the check of a code typed by the player. The parameters are the ones every authenticator app uses by default
(SHA-1, 6 digits, 30 s), so the link needs no extras. A typed code is accepted for the current step and one step either
side (clock drift of the phone); the caller keeps the last accepted step and refuses it again, so a code read over the
shoulder cannot be replayed (src/services/two_factor.py).
"""

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote, urlencode

from src.core import constant_time

# The length of a code and of a time step: the authenticator apps' defaults.
DIGITS = 6
STEP_S = 30
# How many steps before and after the current one a code may come from (one step = 30 s of clock drift).
DRIFT_STEPS = 1
# The secret length in bytes: 160 bits, the size RFC 4226 recommends for SHA-1.
SECRET_BYTES = 20
# The issuer name an authenticator app shows above the code.
ISSUER = "Regence"


def new_secret() -> str:
    """A random secret in base32 without padding, the form authenticator apps take."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    padded = secret.upper() + "=" * (-len(secret) % 8)
    return base64.b32decode(padded)


def code_at(secret: str, step: int) -> str:
    """The code of one time step (HOTP of the step counter)."""
    digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def step_of(unix_time: float) -> int:
    """The time step a moment belongs to."""
    return int(unix_time // STEP_S)


def matching_step(secret: str, code: str, unix_time: float) -> int | None:
    """
    The time step whose code equals the typed one (the current step and DRIFT_STEPS either side), or None. Spaces in the
    typed code are ignored; the comparison takes constant time.
    """
    typed = code.replace(" ", "")
    # isascii too: str.isdigit accepts other scripts' digits (Arabic-Indic), which are no TOTP code (task 39.88).
    if len(typed) != DIGITS or not (typed.isascii() and typed.isdigit()):
        return None
    now = step_of(unix_time)
    for step in range(now - DRIFT_STEPS, now + DRIFT_STEPS + 1):
        if constant_time.same(code_at(secret, step), typed):
            return step
    return None


def otpauth_uri(secret: str, account: str) -> str:
    """The link an authenticator app opens (or reads from a QR code): issuer, account name and secret."""
    label = quote(f"{ISSUER}:{account}")
    return f"otpauth://totp/{label}?" + urlencode({"secret": secret, "issuer": ISSUER, "digits": DIGITS, "period": STEP_S})
