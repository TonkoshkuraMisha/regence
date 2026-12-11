"""
The security contact (task 49.5, RFC 9116): frontend/public/.well-known/security.txt is served at the site's root
(nginx serves public files as they are), names a private reporting channel and the policy, and has not expired - an
Expires date in the past, or more than a year ahead, fails here, so renewing it is never forgotten.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIELDS = dict(
    line.split(": ", 1)
    for line in (ROOT / "frontend/public/.well-known/security.txt").read_text(encoding="utf-8").splitlines()
    if line and not line.startswith("#")
)


def test_the_contact_and_the_policy_are_given():
    assert FIELDS["Contact"].startswith("https://github.com/TonkoshkuraMisha/regence/security/advisories")
    assert FIELDS["Policy"].endswith("/SECURITY.md")
    assert (ROOT / "SECURITY.md").exists()


def test_the_file_has_not_expired_and_is_renewed_yearly():
    expires = datetime.fromisoformat(FIELDS["Expires"].replace("Z", "+00:00"))
    now = datetime.now(UTC)
    assert now < expires <= now + timedelta(days=366), "renew Expires in security.txt (at most a year ahead)"
