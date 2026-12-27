# --- FILE: scripts/product_metrics.py ---
"""
Owner's report on product metrics (task 23.5): registrations, activation and retention - from our own database,
without third-party trackers.

    python scripts/product_metrics.py            # cohorts for the last 30 days
    python scripts/product_metrics.py --days 90

Activation - the share of new players who played a first game within 5 minutes and within the first day after registration
(the beta target is above 60 % within 5 min). Retention D1/D7/D30 - the share of the cohort active exactly 1, 7, 30 days later
(the target is 35 % / 15 % / 7 %); for fresh cohorts whose day has not come yet, "…" is shown instead of a share.
By sign-up method (task 55.4) - password, Google, Lichess: how many signed up, played a game or solved a puzzle, and
came back on day 7 (of those whose day 7 has come) - the numbers the owner decides on whether Lichess sign-in stays.
"""

import argparse
import asyncio
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.services.product_metrics import RETENTION_DAYS, Report, build_report, summary, utc_today  # noqa: E402


def _share(part: int, whole: int) -> str:
    """Formats a count and a share as a percentage of the total number of players."""
    return f"{100 * part / whole:5.1f}%" if whole else "    —"


def render(report: Report) -> str:
    """Builds the product metrics report: activation, retention and reach."""
    data = summary(report)
    header = f"{'cohort':<12}{'reg.':>6}{'≤5 min':>9}{'≤day':>9}" + "".join(f"{'D' + str(n):>8}" for n in RETENTION_DAYS)
    lines = [header, "-" * len(header)]
    for cohort in data["cohorts"]:
        registered = cohort["registered"]
        cells = [f"{'…':>8}" if cohort["retained"][n] is None else f"{_share(cohort['retained'][n], registered):>8}"
                 for n in RETENTION_DAYS]
        lines.append(
            f"{cohort['day']:<12}{registered:>6}"
            f"{_share(cohort['activated_fast'], registered):>9}{_share(cohort['activated_day'], registered):>9}"
            + "".join(cells)
        )
    totals = data["totals"]
    lines.append("-" * len(header))
    lines.append(
        f"{'total':<12}{totals['registered']:>6}{_share(totals['activated_fast'], totals['registered']):>9}"
        f"{_share(totals['activated_day'], totals['registered']):>9}"
        + "".join(f"{_share(*totals['retained'][n]):>8}" for n in RETENTION_DAYS)
    )
    lines.append("")
    lines.append(f"Players with events over all time: {report.total_users}. Reached the section:")
    names = {"game_finished": "game", "puzzle_attempt": "puzzle", "lesson_completed": "lesson",
             "tournament_created": "tournament"}
    for kind, count in report.reached.items():
        lines.append(f"  {names.get(kind, kind):<8} {count:>6}  {_share(count, report.total_users)}")
    # Task 55.4: does a sign-up method bring players who play and come back.
    lines.append("")
    lines.append(f"By sign-up method (played or solved; came back on day {data['return_day']}):")
    for method, funnel in data["methods"].items():
        returned, could = funnel["returned"]
        lines.append(f"  {method:<9}{funnel['registered']:>6}  played/solved {_share(funnel['engaged'], funnel['registered'])}"
                     f"  day {data['return_day']} {_share(returned, could)} of {could}")
    return "\n".join(lines)


async def main(days: int) -> None:
    """Reads events from product_events and prints an analytical summary."""
    from src.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        report = await build_report(db, since=utc_today() - timedelta(days=days - 1))
    print(render(report))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=30, help="How many of the latest days of cohorts to show")
    asyncio.run(main(parser.parse_args().days))
