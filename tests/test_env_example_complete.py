"""
.env.example names every setting (task 45.20, F-11): an installation sees each knob in one file, active or commented
with its default, and a new field of src/core/config.py without a line there fails here. The four internal constants
are not meant to be set from the environment.
"""

import re
from pathlib import Path

from src.core.config import Settings

ROOT = Path(__file__).resolve().parents[1]
INTERNAL = {"PROJECT_NAME", "VERSION", "API_V1_STR", "ALGORITHM"}
LINE = re.compile(r"^#?\s*([A-Z][A-Z0-9_]+)=", re.MULTILINE)


def test_every_setting_has_a_line_in_env_example() -> None:
    named = set(LINE.findall((ROOT / ".env.example").read_text(encoding="utf-8")))
    missing = sorted(set(Settings.model_fields) - named - INTERNAL)
    assert missing == [], f"add these settings to .env.example (commented with their default): {missing}"


def test_the_internal_constants_are_still_settings() -> None:
    assert set(Settings.model_fields) >= INTERNAL
