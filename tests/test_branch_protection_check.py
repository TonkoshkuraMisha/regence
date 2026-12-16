"""
The nightly branch protection check (scripts/dev/check_branch_protection.py, task 43.1): it reports every missing part
of the merge gate, and the checks it demands are real job names of the CI workflow, so renaming a job cannot leave the
gate waiting for a check that never runs.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts.dev import check_branch_protection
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


def _gh(answers: dict[str, Any]) -> Callable[..., subprocess.CompletedProcess[str]]:
    """A stand-in for subprocess.run: per branch, a JSON text to print or an exit code to fail with."""
    def run(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        answer = answers[args[-1].rsplit("/", 1)[-1]]
        if isinstance(answer, int):
            raise subprocess.CalledProcessError(answer, args, output="", stderr="HTTP 401: Bad credentials")
        return subprocess.CompletedProcess(args, 0, stdout=answer, stderr="")
    return run


def test_an_api_error_is_reported_as_unreadable_not_as_unprotected(monkeypatch: pytest.MonkeyPatch,
                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    """Review A-12: a failed gh call used to end in a traceback that read like "unprotected"."""
    complete = json.dumps(_full_rules())
    monkeypatch.setattr(subprocess, "run", _gh({"dev": complete, "master": 1}))
    assert check_branch_protection.main(["--repo", "o/r"]) == check_branch_protection.EXIT_UNREADABLE
    out = capsys.readouterr().out
    assert "dev: protected" in out and "master: COULD NOT READ" in out and "Bad credentials" in out
    assert "NOT PROTECTED" not in out


def test_a_missing_rule_wins_over_an_unreadable_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", _gh({"dev": "[]", "master": "{\"message\": \"Not Found\"}"}))
    assert check_branch_protection.main(["--repo", "o/r"]) == check_branch_protection.EXIT_UNPROTECTED



def test_a_hanging_gh_is_cut_off(monkeypatch) -> None:
    """Cold audit 16.12, #8: `gh api` runs with a timeout; one that hangs is reported as unreadable rules."""
    seen: dict[str, Any] = {}

    def hangs(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        raise subprocess.TimeoutExpired(args, kwargs.get("timeout") or 0)

    monkeypatch.setattr(subprocess, "run", hangs)
    with pytest.raises(check_branch_protection.RulesUnreadable):
        check_branch_protection.fetch_rules("owner/repo", "dev")
    assert seen.get("timeout") == check_branch_protection.GH_TIMEOUT_S
