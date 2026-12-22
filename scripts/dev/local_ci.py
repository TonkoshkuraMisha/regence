"""
Local run of the CI checks (.github/workflows/ci.yml) for the days when GitHub Actions is not available, for example
when the month's Actions minutes are used up. It repeats the two main jobs on this machine, in the same order:

* backend: ruff, mypy, migrations on an empty database (alembic upgrade head, check, downgrade base, upgrade head),
  pytest with coverage in the job's three steps: the integration tests against real PostgreSQL and Redis
  (tests/integration) in one process, the tests that assert a time budget (marker "serial") in one process, then the
  rest in PYTEST_WORKERS parallel workers with the coverage appended, the fail_under threshold of pyproject.toml judged
  on the whole;
* frontend: oxlint, vitest with coverage (VITEST_WORKERS parallel workers), the production build.

With --images it also builds the production images and validates the compose file and the nginx config (the first
steps of the "Production images smoke test" job). The full smoke test, E2E and the load test of that job are not run
here: they need the whole stack and take long; run them on the server or wait for CI.

Databases: two temporary databases are created on the PostgreSQL server of .env (POSTGRES_*), regence_ci_migrations
for the migration check and regence_ci_tests for the integration tests, and both are dropped at the end. Redis: the
REDIS_HOST/REDIS_PORT of .env, logical database LOCAL_CI_REDIS_DB (the integration tests clean only it).

    uv run python scripts/dev/local_ci.py            # backend and frontend
    uv run python scripts/dev/local_ci.py --images   # plus the production images
    uv run python scripts/dev/local_ci.py --only frontend

The exit code is 0 only if every step passed; the summary lists each step with its result and time.
"""

import argparse
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# Temporary databases of the run (dropped at the end) and the Redis logical database for the integration tests.
MIGRATIONS_DB = "regence_ci_migrations"
TESTS_DB = "regence_ci_tests"
LOCAL_CI_REDIS_DB = 15
# vitest workers: a developer machine runs an IDE and a browser next to the tests, and with all cores busy the timing
# tests (clocks, animations) hit their 5 s timeouts at random; CI runners have nothing else to do.
VITEST_WORKERS = 3
# pytest workers of the second test step (pytest-xdist): CI takes one per processor, a developer machine fewer - each
# worker imports the whole application, and the machine keeps an IDE and a browser in memory next to them.
PYTEST_WORKERS = 4
# npm is a .cmd script on Windows: it has to be started through the shell there.
NPM = "npm.cmd" if os.name == "nt" else "npm"


def run(name: str, command: list[str], cwd: Path = ROOT, env: dict | None = None) -> tuple[str, bool, float]:
    """Runs one step with its output shown live; returns (name, passed, seconds)."""
    print(f"\n=== {name}: {' '.join(command)}", flush=True)
    started = time.monotonic()
    result = subprocess.run(command, cwd=cwd, env={**os.environ, **(env or {})})
    return name, result.returncode == 0, time.monotonic() - started


async def _admin(statements: list[str]) -> None:
    """Runs statements on the maintenance database of the configured server (CREATE / DROP DATABASE)."""
    import asyncpg

    from src.core.config import settings

    connection = await asyncpg.connect(user=settings.POSTGRES_USER, password=settings.POSTGRES_PASSWORD,
                                       host=settings.POSTGRES_SERVER, port=settings.POSTGRES_PORT, database="postgres")
    try:
        for statement in statements:
            await connection.execute(statement)
    finally:
        await connection.close()


def recreate_databases() -> None:
    """Drops and creates the two temporary databases, so every run starts from empty ones."""
    asyncio.run(_admin([f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)' for name in (MIGRATIONS_DB, TESTS_DB)]
                       + [f'CREATE DATABASE "{name}"' for name in (MIGRATIONS_DB, TESTS_DB)]))


def drop_databases() -> None:
    """Drops the temporary databases after the run."""
    asyncio.run(_admin([f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)' for name in (MIGRATIONS_DB, TESTS_DB)]))


def backend_steps() -> list[tuple[str, bool, float]]:
    """The "Backend Tests and Linters" job."""
    from src.core.config import settings

    python = [sys.executable, "-m"]
    results = [run("ruff", python + ["ruff", "check", "."]), run("mypy", python + ["mypy"])]
    recreate_databases()
    try:
        migrations_env = {"POSTGRES_DB": MIGRATIONS_DB}
        for args in (["upgrade", "head"], ["check"], ["downgrade", "base"], ["upgrade", "head"]):
            results.append(run(f"alembic {' '.join(args)}", python + ["alembic", *args], env=migrations_env))
        tests_env = {
            "TEST_DATABASE_URL": (f"postgresql+asyncpg://{settings.POSTGRES_USER}:{settings.POSTGRES_PASSWORD}"
                                  f"@{settings.POSTGRES_SERVER}:{settings.POSTGRES_PORT}/{TESTS_DB}"),
            "TEST_REDIS_URL": f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/{LOCAL_CI_REDIS_DB}",
        }
        # The three steps of the CI job: the shared real services in one process, the time budgets in one process (a
        # processor of their own), then the rest in parallel workers. A command-line -m replaces pytest.ini's, so the
        # last step repeats "not perft_full".
        results.append(run("pytest (integration)", python + ["pytest", "-q", "tests/integration", "--cov",
                                                             "--cov-report=", "--cov-fail-under=0"], env=tests_env))
        results.append(run("pytest (budgets)", python + ["pytest", "-q", "-m", "serial", "--ignore=tests/integration",
                                                         "--cov", "--cov-append", "--cov-report=",
                                                         "--cov-fail-under=0"], env=tests_env))
        results.append(run("pytest (parallel)", python + ["pytest", "-q", "-n", str(PYTEST_WORKERS), "--dist", "loadfile",
                                                          "-m", "not serial and not perft_full",
                                                          "--ignore=tests/integration", "--cov", "--cov-append",
                                                          "--cov-report=term"], env=tests_env))
    finally:
        drop_databases()
    return results


def frontend_steps() -> list[tuple[str, bool, float]]:
    """The "Frontend Lint, Test and Build" job (npm ci is left to the developer: node_modules is already installed)."""
    frontend = ROOT / "frontend"
    return [run("oxlint", [NPM, "run", "lint"], cwd=frontend),
            run("vitest (coverage)", [NPM, "run", "test:coverage", "--", f"--maxWorkers={VITEST_WORKERS}"], cwd=frontend),
            run("build", [NPM, "run", "build"], cwd=frontend)]


def image_steps() -> list[tuple[str, bool, float]]:
    """The first steps of the "Production images smoke test" job: compose file, image build, nginx config."""
    compose = ["docker", "compose", "-f", "docker-compose.prod.yml"]
    return [run("compose config", compose + ["config", "--quiet"]),
            run("build images", compose + ["build"]),
            run("nginx -t", ["docker", "run", "--rm", "--add-host", "api:127.0.0.1", "regence-web:latest", "nginx", "-t"])]


def main() -> None:
    """Runs the chosen jobs and prints the summary; the exit code is 1 if any step failed."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=("backend", "frontend"), help="run only one job")
    parser.add_argument("--images", action="store_true", help="also build the production images")
    args = parser.parse_args()
    results: list[tuple[str, bool, float]] = []
    if args.only in (None, "backend"):
        results += backend_steps()
    if args.only in (None, "frontend"):
        results += frontend_steps()
    if args.images:
        results += image_steps()
    print("\n=== local CI summary")
    for name, passed, seconds in results:
        print(f"{'PASS' if passed else 'FAIL'}  {name}  ({seconds:.0f} s)")
    sys.exit(0 if all(passed for _, passed, _ in results) else 1)


if __name__ == "__main__":
    main()
