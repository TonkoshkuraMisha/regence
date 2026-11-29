"""
Make a VAPID key for Web Push (task 24.2, DEPLOY.md 8g): prints the WEB_PUSH_PRIVATE_KEY line for the server's .env.
The public key the browsers need is derived from it by the server (GET /api/v1/push/config). Keep the key: a new one
makes every existing subscription stop working, and the players have to turn push on again.

Run: uv run python scripts/dev/make_vapid_keys.py
"""

import base64

from py_vapid import Vapid02


def main() -> None:
    vapid = Vapid02()
    vapid.generate_keys()
    raw = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
    print("WEB_PUSH_PRIVATE_KEY=" + base64.urlsafe_b64encode(raw).rstrip(b"=").decode())


if __name__ == "__main__":
    main()
