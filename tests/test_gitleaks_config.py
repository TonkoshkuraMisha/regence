"""Guard of the secret scan's configuration (task 39.192).

The weekly full-history run of `.github/workflows/security.yml` was red for three weeks on 665 values that were not
secrets: message catalog keys in the annotated classics, tournament slugs and expired development tokens. `.gitleaks.toml`
allowlists the first two kinds and `.gitleaksignore` names the tokens. These tests keep the allowlists narrow. The
default rules stay on, nothing skips a whole path, every catalog key of the classics passes, and secret-shaped values
are still reported. The patterns use only constructs that Go's RE2 (gitleaks) and Python's `re` read alike.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / ".gitleaks.toml"
IGNORE = ROOT / ".gitleaksignore"
WORKFLOW = ROOT / ".github" / "workflows" / "security.yml"
CLASSICS = ROOT / "frontend" / "src" / "content" / "classics"
BATCHES = ROOT / "scripts" / "dev" / "time_machine" / "batches"

# Values a scan must keep reporting: shapes of real tokens and keys. They are made up and joined from parts at run
# time, so that no scanner (gitleaks on the trains, GitHub push protection) takes this file for a leak.
SECRET_SHAPED = [
    "q8ZtR2vLx91" + "PmKa7Wd3NfYb0Hs6",
    "Gh7kP2mXq9T" + "zL4wRb8NvC1sY",
    ".".join(["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", "eyJzdWIiOiJ4In0", "c2lnbmF0dXJl"]),
    "3f9a1c7e5b2d8f6a" + "4c0e9b7d5f3a1c8e",
    "_".join(["sk", "live", "51HxYzQ2eZvKYlo2C8xMaRkT"]),
]


def _config() -> dict[str, Any]:
    return tomllib.loads(CONFIG.read_text(encoding="utf-8"))


def _allowlists() -> list[dict[str, Any]]:
    rules = _config()["rules"]
    return [allow for rule in rules for allow in rule.get("allowlists", [])]


def _catalog_pattern() -> re.Pattern[str]:
    (allow,) = [a for a in _allowlists() if a["description"] == "message catalog keys"]
    (pattern,) = allow["regexes"]
    return re.compile(pattern)


def _slug_allowlist() -> dict[str, Any]:
    (allow,) = [a for a in _allowlists() if a["description"] == "time machine tournament slugs"]
    return allow


def _keys(node: object) -> list[str]:
    """Every value of a "key" field anywhere in a parsed JSON document."""
    found: list[str] = []
    if isinstance(node, dict):
        for name, value in node.items():
            if name == "key" and isinstance(value, str):
                found.append(value)
            found.extend(_keys(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_keys(item))
    return found


def test_default_rules_stay_on_and_only_generic_api_key_is_tuned() -> None:
    config = _config()
    assert config["extend"] == {"useDefault": True}
    assert "allowlists" not in config and "allowlist" not in config
    assert [rule["id"] for rule in config["rules"]] == ["generic-api-key"]
    assert set(config["rules"][0]) == {"id", "allowlists"}


def test_no_allowlist_skips_a_path_by_itself() -> None:
    for allow in _allowlists():
        assert allow.get("description")
        assert allow.get("regexes"), allow["description"]
        assert "commits" not in allow and "stopwords" not in allow
        if "paths" in allow:
            assert allow.get("condition") == "AND", allow["description"]


def test_every_catalog_key_of_the_classics_passes() -> None:
    pattern = _catalog_pattern()
    keys = {key for path in CLASSICS.glob("*.json") for key in _keys(json.loads(path.read_text(encoding="utf-8")))}
    assert len(keys) > 20
    assert [key for key in sorted(keys) if not pattern.match(key)] == []


@pytest.mark.parametrize("value", ["coach.hint.quiet.v1", "coach.threat.mate_in.v1", "coach.verdict.mistake.v2"])
def test_keys_in_tests_pass(value: str) -> None:
    assert _catalog_pattern().match(value)


@pytest.mark.parametrize("value", SECRET_SHAPED)
def test_secret_shaped_values_are_still_reported(value: str) -> None:
    assert not _catalog_pattern().match(value)
    assert not re.compile(_slug_allowlist()["regexes"][0]).match(value)


def test_tournament_slugs_pass_only_in_the_batches() -> None:
    allow = _slug_allowlist()
    (path_pattern,) = allow["paths"]
    (slug_pattern,) = allow["regexes"]
    batches = sorted(BATCHES.glob("*.json"))
    assert batches
    for path in batches:
        assert re.match(path_pattern, path.relative_to(ROOT).as_posix())
    assert not re.match(path_pattern, "frontend/src/config/settings.json")
    for slug in ("carlsbad_1923", "st_petersburg_1914_final", "moravska_ostrava_1923"):
        assert re.match(slug_pattern, slug)


def test_every_ignored_fingerprint_has_a_reason() -> None:
    reason = False
    fingerprints = 0
    for line in IGNORE.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            reason = True
            continue
        if not line.strip():
            reason = False
            continue
        commit, path, rule, number = line.split(":")
        assert re.fullmatch(r"[0-9a-f]{40}", commit) and path and rule and number.isdigit(), line
        assert reason, f"{line}: no comment above it says why it is not a secret"
        fingerprints += 1
    assert fingerprints > 0


def test_the_workflow_reads_this_config() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "gitleaks/gitleaks-action@" in text
    assert "GITLEAKS_CONFIG: .gitleaks.toml" in text
