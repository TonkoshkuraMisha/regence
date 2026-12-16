"""
Branch protection check: `dev` and `master` keep the ruleset the merge gate relies on (task 43.1, review R-01).

The owner's decision of 01.12.2026, re-enabled on 08.12.2026 after the full cold review found it gone, is a repository
ruleset on `dev` and `master`: no deletion, no force-push, a pull request for every change, and the three jobs of
`Regence CI` required on a branch that is up to date with its base. Protection lives in the GitHub settings, not in the
repository, so no pull request can notice it disappearing (it was most likely lost when the repository went private and
back on 03-04.12). The nightly workflow (`.github/workflows/nightly.yml`, job "Branch protection") runs this script; a
missing rule fails the run, and GitHub mails the owner about the failed scheduled run.

Data: `GET /repos/{repo}/rules/branches/{branch}` through the `gh` CLI - the ruleset rules in force on the branch,
readable with the workflow's read-only token. The list does not show bypass actors; the ruleset has none (everyone,
the owner included, merges through a green pull request). The required check names must equal job names of
`.github/workflows/ci.yml`; `tests/test_branch_protection_check.py` keeps the two in step.

A failed read (no network, an expired token, an API error) is not a verdict: it prints "could not read" with gh's own
message and exits with EXIT_UNREADABLE, never a traceback that looks like "unprotected" (review 08.12.2026, A-12).

Usage: python scripts/dev/check_branch_protection.py --repo OWNER/NAME   (default: $GITHUB_REPOSITORY)
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from typing import Any

# Branches the merge gate protects: `dev` takes every pull request, `master` is released from `dev`.
PROTECTED_BRANCHES: tuple[str, ...] = ("dev", "master")

# Job names of `Regence CI` that must be green before a merge (server, client, production images).
REQUIRED_CHECKS: frozenset[str] = frozenset(
    {
        "Backend Tests and Linters",
        "Frontend Lint, Test and Build",
        "Production images smoke test",
    }
)

# Ruleset rule types the gate needs: no deletion, no force-push, a pull request, required status checks.
REQUIRED_RULE_TYPES: tuple[str, ...] = ("deletion", "non_fast_forward", "pull_request", "required_status_checks")

# Exit codes: a branch is missing part of the gate; the rules could not be read at all (both fail the nightly run).
EXIT_UNPROTECTED = 1
EXIT_UNREADABLE = 2
# How long one `gh api` call may take (cold audit 16.12): a hanging network call must not hang the CI step with it.
GH_TIMEOUT_S = 30


class RulesUnreadable(Exception):
    """The rules of a branch could not be read: gh failed or answered something that is not the rules list."""


def missing_rules(rules: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return the parts of the merge gate absent from a branch's rules; an empty list means the branch is protected."""
    types = {rule.get("type") for rule in rules}
    missing = [f"rule {rule_type}" for rule_type in REQUIRED_RULE_TYPES if rule_type not in types]
    status_rules = [rule.get("parameters") or {} for rule in rules if rule.get("type") == "required_status_checks"]
    if not status_rules:
        return missing
    contexts = {check.get("context") for params in status_rules for check in params.get("required_status_checks") or []}
    missing += [f"required check {name!r}" for name in sorted(REQUIRED_CHECKS - contexts)]
    # Rule 9 of CLAUDE.md section 5: a pull request is green together with the current base, not alone.
    if not any(params.get("strict_required_status_checks_policy") for params in status_rules):
        missing.append("branch up to date before merging")
    return missing


def fetch_rules(repo: str, branch: str) -> list[dict[str, Any]]:
    """Read the rules in force on one branch through the `gh` CLI (GH_TOKEN or the local login); RulesUnreadable if
    gh fails or its answer is not a list."""
    try:
        result = subprocess.run(
            ["gh", "api", f"repos/{repo}/rules/branches/{branch}"],
            capture_output=True,
            text=True,
            check=True,
            timeout=GH_TIMEOUT_S,
        )
        rules = json.loads(result.stdout)
    except subprocess.CalledProcessError as exc:
        raise RulesUnreadable((exc.stderr or "").strip() or f"gh exited with {exc.returncode}") from exc
    except (OSError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        raise RulesUnreadable(str(exc)) from exc
    if not isinstance(rules, list):
        raise RulesUnreadable(f"unexpected answer: {str(rules)[:200]}")
    return rules


def main(argv: Sequence[str] | None = None) -> int:
    """Check every protected branch; print what is missing. Returns EXIT_UNPROTECTED if a branch misses part of the
    gate, else EXIT_UNREADABLE if some branch could not be read, else 0."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1] if __doc__ else None)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="OWNER/NAME")
    args = parser.parse_args(argv)
    if not args.repo:
        parser.error("--repo is required outside GitHub Actions")
    failed = unreadable = False
    for branch in PROTECTED_BRANCHES:
        try:
            missing = missing_rules(fetch_rules(args.repo, branch))
        except RulesUnreadable as exc:
            unreadable = True
            print(f"{branch}: COULD NOT READ the rules - no verdict ({exc})")
            continue
        if missing:
            failed = True
            print(f"{branch}: NOT PROTECTED - missing: {', '.join(missing)}")
        else:
            print(f"{branch}: protected")
    if failed:
        print("Re-enable the ruleset 'protect dev and master' (Settings -> Rules -> Rulesets); see WORKFLOW.md, step 5.")
    if unreadable and not failed:
        print("The check could not run: look at the gh message above (token, network, GitHub status) and rerun it.")
    return EXIT_UNPROTECTED if failed else EXIT_UNREADABLE if unreadable else 0


if __name__ == "__main__":
    sys.exit(main())
