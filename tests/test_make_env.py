"""
scripts/deploy/make_env.py (DEPLOY.md, section 1): the production .env gets fresh random secrets (different on every
run, strong enough for the API's own check of SECRET_KEY), the least-privilege role names and the site's own addresses,
keeps every other line, never overwrites an existing .env and never prints a secret.
"""

import importlib.util
import os
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("make_env", ROOT / "scripts" / "deploy" / "make_env.py")
make_env = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_env)
EXAMPLE = (ROOT / ".env.example").read_text(encoding="utf-8")


def _values(text: str) -> dict[str, str]:
    return dict(line.partition("=")[::2] for line in text.splitlines() if "=" in line and not line.startswith("#"))


def test_secrets_are_fresh_and_strong():
    first, second = _values(make_env.render(EXAMPLE)), _values(make_env.render(EXAMPLE))
    for key in make_env.GENERATED:
        assert key in first, key
        assert first[key] != second[key], key
        assert len(first[key]) >= 32, key
    from src.core.config import MIN_SECRET_KEY_LENGTH
    assert len(first["SECRET_KEY"]) >= MIN_SECRET_KEY_LENGTH
    assert "change-me" not in first["SECRET_KEY"]


def test_production_values_and_everything_else_kept():
    env = _values(make_env.render(EXAMPLE))
    assert env["PUBLIC_BASE_URL"] == "https://regence.club"
    assert env["POSTGRES_APP_USER"] == "regence_app" and env["POSTGRES_READONLY_USER"] == "regence_readonly"
    assert env["MAIL_FROM"].endswith("<noreply@regence.club>")
    untouched = set(_values(EXAMPLE)) - set(make_env.GENERATED) - set(make_env.FIXED)
    example = _values(EXAMPLE)
    assert {key: env[key] for key in untouched} == {key: example[key] for key in untouched}
    assert set(make_env.FOR_THE_OWNER) <= set(example)  # every name the owner is pointed at exists


def test_writes_once_with_mode_600_and_prints_no_secret(tmp_path, capsys):
    (tmp_path / ".env.example").write_text(EXAMPLE, encoding="utf-8")
    assert make_env.main(["--dir", str(tmp_path)]) == 0
    written = (tmp_path / ".env").read_text(encoding="utf-8")
    if os.name == "posix":  # Windows has no such mode bits
        assert stat.S_IMODE((tmp_path / ".env").stat().st_mode) == 0o600
    printed = capsys.readouterr().out
    for key in make_env.GENERATED:
        assert _values(written)[key] not in printed
    assert "SMTP_USER" in printed and "SMTP_PASSWORD" in printed
    assert make_env.main(["--dir", str(tmp_path)]) == 1  # never overwritten
    assert (tmp_path / ".env").read_text(encoding="utf-8") == written
