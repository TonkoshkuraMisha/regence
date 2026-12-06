"""
Makes the production .env from .env.example on the server (DEPLOY.md, section 1), so no secret is invented or typed by
hand: SECRET_KEY, the three database passwords and the Brevo webhook token are drawn from the operating system's random
source, the database roles get their names, and the site's own addresses (regence.club) replace the development ones.
Every other line of .env.example is kept as it is.

Standard library only - it runs with the server's own python3 before Docker and the project's packages exist:

    python3 scripts/deploy/make_env.py            # writes .env next to .env.example, mode 600

It never overwrites an existing .env (the secrets in it would be lost and the database password would no longer match)
and never prints a secret - only the names of the settings still left for the owner (the SMTP login and key, and the
optional ones). AC_THRESHOLDS comes after, from scripts/make_anticheat_thresholds.py inside the stack (section 1).
"""

import argparse
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = "https://regence.club"

# Settings drawn at random: SECRET_KEY signs every token; the passwords go into database URLs, so hex (no characters a
# URL would need to escape); the webhook token is compared as a bearer token.
GENERATED = {
    "SECRET_KEY": lambda: secrets.token_urlsafe(48),
    "POSTGRES_PASSWORD": lambda: secrets.token_hex(24),
    "POSTGRES_APP_PASSWORD": lambda: secrets.token_hex(24),
    "POSTGRES_READONLY_PASSWORD": lambda: secrets.token_hex(24),
    "BREVO_WEBHOOK_TOKEN": lambda: secrets.token_urlsafe(32),
}
# Fixed production values: the least-privilege roles (task 35.13) and the site's own addresses and mail provider.
FIXED = {
    "POSTGRES_APP_USER": "regence_app",
    "POSTGRES_READONLY_USER": "regence_readonly",
    "CORS_ORIGINS": f"{SITE},https://www.regence.club",
    "PUBLIC_BASE_URL": SITE,
    "SMTP_HOST": "smtp-relay.brevo.com",
    "SMTP_PORT": "587",
    "SMTP_STARTTLS": "true",
    "MAIL_FROM": "regence <noreply@regence.club>",
}
# Added at the end: the compose files the server runs, so a plain `docker compose ...` (every command in DEPLOY.md) always
# includes HTTPS - an `up -d` with the production file alone would recreate the web container without port 443 and
# Cloudflare would answer 521 (cold audit 06.12, task 39.34).
APPENDED = {
    "COMPOSE_FILE": "docker-compose.prod.yml:docker-compose.tls.yml",
}
# Left for the owner: needed for mail, then the backup alarm, then the optional services (empty - the feature is off).
FOR_THE_OWNER = ("SMTP_USER", "SMTP_PASSWORD", "BACKUP_ALERT_WEBHOOK_URL", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET_KEY",
                 "GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "SENTRY_DSN", "WEB_PUSH_PRIVATE_KEY",
                 "PATREON_WEBHOOK_SECRET")


def render(example: str) -> str:
    """The .env text: every KEY=value line of GENERATED and FIXED replaced, everything else kept."""
    lines = []
    for line in example.splitlines():
        key, sep, _ = line.partition("=")
        if sep and not line.lstrip().startswith("#") and key in GENERATED:
            line = f"{key}={GENERATED[key]()}"
        elif sep and not line.lstrip().startswith("#") and key in FIXED:
            line = f"{key}={FIXED[key]}"
        lines.append(line)
    present = {line.partition("=")[0] for line in lines if "=" in line and not line.lstrip().startswith("#")}
    added = [f"{key}={value}" for key, value in APPENDED.items() if key not in present]
    if added:
        lines += ["", "# Production only (scripts/deploy/make_env.py): the compose files every command uses."] + added
    return "\n".join(lines) + "\n"


def missing(env: str) -> list[str]:
    """The settings of FOR_THE_OWNER that are still empty."""
    values = dict(line.partition("=")[::2] for line in env.splitlines() if "=" in line and not line.startswith("#"))
    return [key for key in FOR_THE_OWNER if not values.get(key, "").strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--dir", type=Path, default=ROOT, help="the folder with .env.example (the repository root)")
    args = parser.parse_args(argv)
    example, target = args.dir / ".env.example", args.dir / ".env"
    if target.exists():
        print(f"{target} already exists - not overwritten (its secrets and the database password would be lost)",
              file=sys.stderr)
        return 1
    env = render(example.read_text(encoding="utf-8"))
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(env)
    print(f"written {target} (mode 600). Fill in by hand:")
    for key in missing(env):
        print(f"  {key}")
    print("then AC_THRESHOLDS (DEPLOY.md, section 1).")
    print("Before launch also (DEPLOY.md): the off-server copy - BACKUP_OFFSITE_PATH and RCLONE_CONFIG_OFFSITE_*, then")
    print("COMPOSE_PROFILES=offsite (section 5); an outside uptime check on https://regence.club/health/ready (section 6).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
