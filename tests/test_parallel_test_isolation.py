# --- FILE: tests/test_parallel_test_isolation.py ---
"""
The backend job runs its tests in two steps (.github/workflows/ci.yml, 22.12.2026; scripts/dev/local_ci.py repeats
them): the tests on real PostgreSQL and Redis (tests/integration) in one process, then everything else in parallel
workers (pytest-xdist) with the coverage appended. The second step is safe only while its tests share nothing between
processes: each worker has its own in-memory SQLite and Redis double (tests/conftest.py), but the real database and
Redis database of TEST_DATABASE_URL and TEST_REDIS_URL are one for all, and the integration tests recreate them per test.
This guard keeps the real services inside tests/integration and pins the order and the coverage of the two steps.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
INTEGRATION = TESTS / "integration"
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
LOCAL_CI = (ROOT / "scripts" / "dev" / "local_ci.py").read_text(encoding="utf-8")
# The names through which a test reaches the shared real services.
REAL_SERVICES = re.compile(r"\bTEST_(DATABASE|REDIS)_URL\b|pytest\.mark\.integration\b")


def test_only_the_integration_tests_reach_the_real_services():
    outside = [path.relative_to(ROOT).as_posix() for path in TESTS.rglob("*.py")
               if INTEGRATION not in path.parents and path != Path(__file__)
               and path.name != "conftest.py" and REAL_SERVICES.search(path.read_text(encoding="utf-8"))]
    assert outside == [], "these run in parallel workers but use the shared real services: move them to tests/integration"


def test_the_root_conftest_gives_each_worker_its_own_database():
    conftest = (TESTS / "conftest.py").read_text(encoding="utf-8")
    assert 'TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"' in conftest
    assert "TEST_REDIS_URL" not in conftest


def _step(name_start: str) -> str:
    """The text of the backend job's step whose name starts so, up to the next step."""
    start = CI.index(f"- name: {name_start}")
    end = CI.find("\n      - name:", start + 1)
    return CI[start:end if end != -1 else len(CI)]


def test_the_integration_step_runs_first_in_one_process_and_keeps_its_coverage():
    integration = _step("Integration tests on real PostgreSQL and Redis")
    parallel = _step("Unit and API tests in parallel workers")
    assert CI.index(integration) < CI.index(parallel) < CI.index("- name: Coverage floors of the risk zones")
    assert "pytest -v tests/integration --cov --cov-report= --cov-fail-under=0" in integration
    assert " -n " not in integration and "TEST_DATABASE_URL" in integration and "TEST_REDIS_URL" in integration


def test_the_parallel_step_leaves_the_integration_tests_out_and_appends_the_coverage():
    parallel = _step("Unit and API tests in parallel workers")
    for option in ("-n auto", "--dist loadfile", "--ignore=tests/integration", "--cov-append",
                   "--cov-report=json:coverage.json"):
        assert option in parallel, option
    assert "--cov-fail-under" not in parallel        # the threshold of pyproject.toml is judged on both steps
    assert "TEST_DATABASE_URL" not in parallel and "TEST_REDIS_URL" not in parallel


def test_the_local_ci_runs_the_same_two_steps():
    assert '"tests/integration", "--cov",' in LOCAL_CI and '"--cov-fail-under=0"' in LOCAL_CI
    assert '"--ignore=tests/integration", "--cov", "--cov-append"' in LOCAL_CI
    assert LOCAL_CI.index('"pytest (integration)"') < LOCAL_CI.index('"pytest (parallel)"')
