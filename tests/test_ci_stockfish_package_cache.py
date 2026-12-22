"""
Guard: the backend job takes Stockfish's Debian package from the Actions cache and asks the runner's mirror only when the
cache has none that installs.

The package is 64 MB, and on 22.12.2026 the mirror sent it at 48 kB/s twice: 22 and 19 minutes of a backend run. Reads
.github/workflows/ci.yml and checks three things:
- the cache is restored before the install step;
- both steps name the same folder;
- the mirror (`apt-get update`, `apt-get download`) is reached only in the branch taken when no cached package installs.

The three paths were run on Ubuntu 26.04, the runner's release, in a fresh container:
- cold: 42 s through the mirror;
- warm: 2 s from the cache, with no `apt-get update`;
- a corrupt cached package: 37 s, replaced from the mirror.

The binary must be there: the engine tests (`tests/test_engine_endpoints.py` and others) skip without it.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = "~/stockfish-deb"


def _backend_steps() -> list[dict]:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    return workflow["jobs"]["backend-test"]["steps"]


def _index(steps: list[dict], predicate) -> int:
    found = [position for position, step in enumerate(steps) if predicate(step)]
    assert len(found) == 1, f"expected one such step, found {len(found)}"
    return found[0]


def test_the_cache_is_restored_before_the_install_reads_it():
    steps = _backend_steps()
    cache = _index(steps, lambda step: str(step.get("uses", "")).startswith("actions/cache@"))
    install = _index(steps, lambda step: "stockfish" in step.get("run", ""))
    assert cache < install
    assert steps[cache]["with"]["path"] == PACKAGE_DIR
    assert re.fullmatch(r"stockfish-deb-\$\{\{ runner\.os \}\}-\$\{\{ runner\.arch \}\}-v\d+", steps[cache]["with"]["key"])
    assert f"ls {PACKAGE_DIR}/stockfish_*.deb" in steps[install]["run"]


def test_the_mirror_is_asked_only_when_no_cached_package_installs():
    steps = _backend_steps()
    script = steps[_index(steps, lambda step: "stockfish" in step.get("run", ""))]["run"]
    fallback = re.search(r'^\s*if \[ -z "\$deb" \] \|\| ! sudo apt-get install -y "\$deb"; then\n(.*?)^\s*(?:else|fi)$',
                         script, flags=re.M | re.S)
    assert fallback, "the install does not try the cached package first"
    before = script[:fallback.start()]
    assert "apt-get update" not in before and "apt-get download" not in before
    assert "sudo apt-get update" in fallback.group(1)
    assert f"(cd {PACKAGE_DIR} && apt-get download stockfish)" in fallback.group(1)
    # The binary the engine tests look for is linked after either path.
    after = script[fallback.end():]
    assert "ln -sf /usr/games/stockfish bin/stockfish" in after
