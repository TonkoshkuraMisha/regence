"""
Strict typing is the default (task 35.16, ADR-009 in docs/STANDARD.md): pyproject.toml lists the modules that do not
pass `mypy --strict` yet, with its checks off. The list may only shrink - a new module starts strict - and every entry
must name a real module, so a renamed or removed file cannot leave a stale exemption behind.
"""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The size of the exemption list: 143 when strict became the default (05.12.2026), 90 after the first shrink. Lower it
# as modules pass; never raise it.
MAX_EXEMPT_MODULES = 90


def _exempt_modules() -> list[str]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    overrides = config["tool"]["mypy"]["overrides"]
    relaxed = [o for o in overrides if o.get("disallow_untyped_defs") is False]
    assert len(relaxed) == 1, "one exemption list, with the strict checks off"
    return list(relaxed[0]["module"])


def test_strict_is_the_default():
    mypy = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["mypy"]
    assert mypy["disallow_untyped_defs"] is True and mypy["disallow_any_generics"] is True


def test_the_exemption_list_only_shrinks():
    modules = _exempt_modules()
    assert len(modules) == len(set(modules))
    assert len(modules) <= MAX_EXEMPT_MODULES, "a module was added to the exemptions; type it instead"


def test_every_exempt_module_exists():
    for name in _exempt_modules():
        path = ROOT / Path(*name.split("."))
        assert path.with_suffix(".py").is_file() or (path / "__init__.py").is_file(), name
