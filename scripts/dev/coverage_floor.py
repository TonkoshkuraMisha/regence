"""
Per-file coverage floors for the risk zones (task 43.17, process change of the cold review; CLAUDE.md section 5 lists
the risk zones). The project-wide fail_under (pyproject.toml) hides a risk module losing its tests behind the many
well-covered others: a 96.8 % total was compatible with auth_sessions.py at 86.8 %. This reads coverage.json
(pytest --cov-report=json:coverage.json, the CI backend job) and fails when a module below falls under its floor, or
when a module of the list is missing from the report (renamed - update the list).

The floors are a ratchet: measured on 12.12.2026 (CI run 48901636953) minus one point, so a new untested branch in a
risk module fails the build; when coverage of a module rises, raise its floor in the same pull request. A floor is never
lowered to let a change through (CLAUDE.md 5.9).

Run: python scripts/dev/coverage_floor.py coverage.json
"""

import json
import sys
from pathlib import Path

# Module -> the lowest coverage, %, it may have. Grouped by the risk zones of CLAUDE.md section 5.
FLOORS: dict[str, float] = {
    # Live game, clocks, the socket
    "src/services/game_state.py": 96.1,
    "src/services/game_engine.py": 96.3,
    "src/services/matchmaker.py": 96.4,
    "src/services/connection_manager.py": 92.3,
    "src/services/lag_probe.py": 99.0,
    "src/services/drain.py": 94.6,
    "src/api/websockets.py": 95.4,
    # Rating and fair play
    "src/services/rating.py": 97.1,
    "src/services/rating_ledger.py": 96.3,
    "src/services/anticheat.py": 97.6,
    "src/services/engine_match.py": 96.0,   # task 58.1: 97.0 measured 30.12.2026 with the sweep and its PostgreSQL tests
    "src/api/fair_play.py": 89.9,
    # Auth and sessions
    "src/api/auth.py": 99.0,
    "src/api/deps.py": 95.8,
    "src/core/security.py": 97.8,
    "src/services/auth_sessions.py": 85.8,
    "src/services/registration.py": 87.9,
    "src/services/two_factor.py": 94.2,
    "src/services/google_oauth.py": 89.9,
    # Kids and privacy
    "src/services/kid_mode.py": 99.0,
    "src/services/contact_rules.py": 99.0,
    "src/services/account.py": 94.8,
    "src/services/account_state.py": 99.0,
    "src/services/ban_evasion.py": 81.6,
    "src/api/profile.py": 97.6,
    # Data
    "src/db/session.py": 82.9,
    # Competitions (results and ratings of many players)
    "src/services/arena.py": 97.4,
    "src/services/tournaments.py": 97.5,
    "src/services/ladder.py": 95.2,
    "src/services/correspondence.py": 95.9,
}


def shortfalls(report: dict, floors: dict[str, float] = FLOORS) -> list[str]:
    """What is under its floor or missing, one line each; empty - all floors hold."""
    files = {name.replace("\\", "/"): data for name, data in report.get("files", {}).items()}
    problems = []
    for module, floor in floors.items():
        data = files.get(module)
        if data is None:
            problems.append(f"{module}: not in the coverage report (renamed or removed? update FLOORS)")
            continue
        covered = float(data["summary"]["percent_covered"])
        if covered < floor:
            problems.append(f"{module}: {covered:.1f} % is under its floor {floor:.1f} % - test the new code")
    return problems


def main(argv: list[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else "coverage.json")
    problems = shortfalls(json.loads(path.read_text(encoding="utf-8")))
    for line in problems:
        print(line)
    print(f"coverage floors: {len(FLOORS) - len(problems)} of {len(FLOORS)} risk modules hold")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
