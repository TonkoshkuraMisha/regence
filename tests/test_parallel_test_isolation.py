# --- FILE: tests/test_parallel_test_isolation.py ---
"""
The backend job runs its tests in three steps (.github/workflows/ci.yml, 22.12.2026; scripts/dev/local_ci.py repeats
them), with the coverage appended from step to step:
- the tests on real PostgreSQL and Redis (tests/integration), in one process;
- the tests that assert a time budget (marker "serial"), in one process;
- everything else, in parallel workers (pytest-xdist).

The parallel step is safe only while its tests share nothing between processes. Each worker has its own in-memory
SQLite and Redis double (tests/conftest.py). The real database and Redis database of TEST_DATABASE_URL and
TEST_REDIS_URL are one for all, and the integration tests recreate them per test. A time budget is not safe beside
workers either: they share the processor, and a budget counts the neighbours' work as its own (the first CI run of the
parallel step failed the Swiss round of 256 players, 30.7 s of its 30).

This guard keeps the real services inside tests/integration and requires the marker on every test that reads a
measuring clock. It also pins the order and the options of the three steps.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
INTEGRATION = TESTS / "integration"
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
LOCAL_CI = (ROOT / "scripts" / "dev" / "local_ci.py").read_text(encoding="utf-8")
# The names through which a test reaches the shared real services.
REAL_SERVICES = re.compile(r"\bTEST_(DATABASE|REDIS)_URL\b|pytest\.mark\.integration\b")
# The clocks a test measures elapsed time with (time.time() builds timestamps in the tests, it measures nothing).
MEASURING_CLOCKS = {f"{clock}{suffix}" for clock in ("process_time", "perf_counter", "monotonic", "thread_time")
                    for suffix in ("", "_ns")}
# Clock reads that wait for something instead of measuring it: a loop that polls a condition until a deadline.
NOT_A_BUDGET = {("tests/test_multiworker.py", "_wait_for")}
SERIAL = "pytest.mark.serial"


def test_only_the_integration_tests_reach_the_real_services():
    outside = [path.relative_to(ROOT).as_posix() for path in TESTS.rglob("*.py")
               if INTEGRATION not in path.parents and path != Path(__file__)
               and path.name != "conftest.py" and REAL_SERVICES.search(path.read_text(encoding="utf-8"))]
    assert outside == [], "these run in parallel workers but use the shared real services: move them to tests/integration"


def test_the_root_conftest_gives_each_worker_its_own_database():
    conftest = (TESTS / "conftest.py").read_text(encoding="utf-8")
    assert 'TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"' in conftest
    assert "TEST_REDIS_URL" not in conftest


def _reads_a_clock(node: ast.AST) -> bool:
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            func = call.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in MEASURING_CLOCKS:
                return True
    return False


def _calls_one_of(node: ast.AST, names: set[str]) -> bool:
    return any(isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id in names
               for call in ast.walk(node))


def _module_is_serial(tree: ast.Module) -> bool:
    return any(isinstance(node, ast.Assign) and any(getattr(target, "id", None) == "pytestmark" for target in node.targets)
               and SERIAL in ast.unparse(node.value) for node in tree.body)


def test_every_test_that_measures_time_runs_on_a_processor_of_its_own():
    unmarked = []
    for path in sorted(TESTS.rglob("test_*.py")):
        if INTEGRATION in path.parents:
            continue
        name = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        # A helper that measures (a loop-stall meter) makes every test that calls it a measurement too.
        meters = {function.name for function in functions if not function.name.startswith("test_")
                  and (name, function.name) not in NOT_A_BUDGET and _reads_a_clock(function)}
        serial_module = _module_is_serial(tree)
        for function in functions:
            measures = _reads_a_clock(function) or _calls_one_of(function, meters)
            marked = serial_module or any(ast.unparse(decorator) == SERIAL for decorator in function.decorator_list)
            if function.name.startswith("test_") and measures and not marked:
                unmarked.append(f"{name}::{function.name}")
    assert unmarked == [], f"these measure time beside parallel workers - mark them @{SERIAL}: {unmarked}"


def test_the_marker_is_registered():
    assert re.search(r"^\s+serial: ", (ROOT / "pytest.ini").read_text(encoding="utf-8"), flags=re.M)


def _step(name_start: str) -> str:
    """The text of the backend job's step whose name starts so, up to the next step."""
    start = CI.index(f"- name: {name_start}")
    end = CI.find("\n      - name:", start + 1)
    return CI[start:end if end != -1 else len(CI)]


def test_the_integration_step_runs_first_in_one_process_and_keeps_its_coverage():
    integration = _step("Integration tests on real PostgreSQL and Redis")
    budgets = _step("Time budgets on a processor of their own")
    parallel = _step("Unit and API tests in parallel workers")
    assert CI.index(integration) < CI.index(budgets) < CI.index(parallel) < CI.index(
        "- name: Coverage floors of the risk zones")
    assert "pytest -v tests/integration --cov --cov-report= --cov-fail-under=0" in integration
    assert " -n " not in integration and "TEST_DATABASE_URL" in integration and "TEST_REDIS_URL" in integration


def test_the_budget_step_runs_the_marked_tests_in_one_process_and_appends_the_coverage():
    budgets = _step("Time budgets on a processor of their own")
    assert "pytest -v -m serial --ignore=tests/integration --cov --cov-append --cov-report= --cov-fail-under=0" in budgets
    assert " -n " not in budgets and "TEST_DATABASE_URL" not in budgets


def test_the_parallel_step_leaves_the_integration_tests_out_and_appends_the_coverage():
    parallel = _step("Unit and API tests in parallel workers")
    # A command-line -m replaces the one of pytest.ini, so the step repeats "not perft_full" (the nightly perft set).
    for option in ("-n auto", "--dist loadfile", '-m "not serial and not perft_full"', "--ignore=tests/integration",
                   "--cov-append", "--cov-report=json:coverage.json"):
        assert option in parallel, option
    assert "--cov-fail-under" not in parallel        # the threshold of pyproject.toml is judged on both steps
    assert "TEST_DATABASE_URL" not in parallel and "TEST_REDIS_URL" not in parallel


def test_the_local_ci_runs_the_same_three_steps():
    assert '"tests/integration", "--cov",' in LOCAL_CI and '"--cov-fail-under=0"' in LOCAL_CI
    assert '"-m", "serial", "--ignore=tests/integration",' in LOCAL_CI
    assert '"-m", "not serial and not perft_full",' in LOCAL_CI
    assert '"--ignore=tests/integration", "--cov", "--cov-append"' in LOCAL_CI
    assert (LOCAL_CI.index('"pytest (integration)"') < LOCAL_CI.index('"pytest (budgets)"')
            < LOCAL_CI.index('"pytest (parallel)"'))
