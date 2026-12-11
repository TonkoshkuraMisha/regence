"""
A rule proved on real infrastructure (CLAUDE.md, section 5.3; task 43.17): every module that relies on a lock, a
transaction lock or Redis atomicity - SELECT ... FOR UPDATE (with_for_update), WATCH/MULTI (.watch()), SET NX or a
compare-and-delete - is exercised by a test in tests/integration, which runs on real PostgreSQL and Redis (SQLite and the
in-memory Redis double enforce none of it). A new such module without one fails here, unless it is named below with
the reason it needs none.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCKING = re.compile(r"with_for_update|\.watch\(|nx=True|delete_if_equal\(")
INTEGRATION = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests" / "integration").glob("*.py"))

# Modules that lock but need no test of their own on real infrastructure, with the reason.
EXEMPT = {
    "src/db/redis.py": "defines delete_if_equal; tests/integration/test_compare_and_delete_real_redis.py tests it",
}


def test_every_locking_module_has_an_integration_test():
    missing = []
    for path in sorted([*(ROOT / "src" / "services").rglob("*.py"), *(ROOT / "src" / "api").rglob("*.py"),
                        ROOT / "src" / "db" / "redis.py"]):
        relative = path.relative_to(ROOT).as_posix()
        if relative in EXEMPT or not LOCKING.search(path.read_text(encoding="utf-8")):
            continue
        if not re.search(rf"\b{re.escape(path.stem)}\b", INTEGRATION):
            missing.append(relative)
    assert not missing, f"locking modules without a test in tests/integration: {missing}"
