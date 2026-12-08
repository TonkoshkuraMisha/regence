"""
The nightly branch protection check (scripts/dev/check_branch_protection.py, task 43.1): it reports every missing part
of the merge gate, and the checks it demands are real job names of the CI workflow, so renaming a job cannot leave the
gate waiting for a check that never runs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from scripts.dev.check_branch_protection import REQUIRED_CHECKS, REQUIRED_RULE_TYPES, missing_rules

CI_WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def _full_rules(**status_overrides: Any) -> list[dict[str, Any]]:
    """Rules as GitHub returns them for a branch under the complete ruleset."""
    status_params: dict[str, Any] = {
        "strict_required_status_checks_policy": True,
        "required_status_checks": [{"context": name} for name in sorted(REQUIRED_CHECKS)],
    }
    status_params.update(status_overrides)
    return [
        {"type": "deletion", "ruleset_id": 1},
        {"type": "non_fast_forward", "ruleset_id": 1},
        {"type": "pull_request", "ruleset_id": 1, "parameters": {"required_approving_review_count": 0}},
        {"type": "required_status_checks", "ruleset_id": 1, "parameters": status_params},
    ]


def test_complete_ruleset_passes() -> None:
    assert missing_rules(_full_rules()) == []


def test_unprotected_branch_reports_every_rule() -> None:
    assert missing_rules([]) == [f"rule {rule_type}" for rule_type in REQUIRED_RULE_TYPES]


def test_force_push_allowed_is_reported() -> None:
    rules = [rule for rule in _full_rules() if rule["type"] != "non_fast_forward"]
    assert missing_rules(rules) == ["rule non_fast_forward"]


def test_dropped_required_check_is_reported() -> None:
    checks = [{"context": "Backend Tests and Linters"}, {"context": "Frontend Lint, Test and Build"}]
    assert missing_rules(_full_rules(required_status_checks=checks)) == ["required check 'Production images smoke test'"]


def test_checks_against_a_stale_base_are_reported() -> None:
    assert missing_rules(_full_rules(strict_required_status_checks_policy=False)) == ["branch up to date before merging"]


def test_required_checks_are_ci_job_names() -> None:
    workflow = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    job_names = {job.get("name") for job in workflow["jobs"].values()}
    assert job_names >= REQUIRED_CHECKS, REQUIRED_CHECKS - job_names
