# --- FILE: tests/test_version.py ---
"""
The application version is one number in three places - settings.VERSION (served by /health, the Sentry release),
pyproject.toml and frontend/package.json - and stays below 1.0 until the owner declares the first release for players
(owner decision 01.12.2026: 1.0 is the first version people use; ask the owner before raising it).
"""

import json
import re
import tomllib
from pathlib import Path

from src.core.config import settings

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def test_one_version_in_server_package_and_client():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    client = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["version"]
    assert settings.VERSION == pyproject == client


def test_the_version_stays_below_one_until_the_owner_releases_1_0():
    match = SEMVER.match(settings.VERSION)
    assert match, "the version is MAJOR.MINOR.PATCH"
    assert int(match.group(1)) == 0, "1.0 is the first release for players: only with the owner's decision"
