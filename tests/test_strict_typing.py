"""
Strict typing everywhere (task 35.16, ADR-009 in docs/STANDARD.md): pyproject.toml turns the per-module form of
`mypy --strict` on for the whole tree, and since 05.12.2026 no module is exempt. An override that switches one of those
checks off again - for a module or a pattern - fails here: type the code instead.
"""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The per-module checks that make up `mypy --strict` (the global-only `strict` flag cannot be set per module).
STRICT_CHECKS = ("disallow_any_generics", "disallow_untyped_defs", "disallow_incomplete_defs", "disallow_untyped_calls",
                 "disallow_untyped_decorators", "warn_return_any", "no_implicit_reexport", "strict_equality",
                 "extra_checks")


def _mypy() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["mypy"]


def test_strict_is_the_default():
    mypy = _mypy()
    assert {check: mypy.get(check) for check in STRICT_CHECKS} == dict.fromkeys(STRICT_CHECKS, True)


def test_no_override_turns_a_strict_check_off():
    relaxed = [(override.get("module"), check) for override in _mypy().get("overrides", [])
               for check in STRICT_CHECKS if override.get(check) is False]
    assert relaxed == [], "an override exempts code from strict typing; type it instead"
