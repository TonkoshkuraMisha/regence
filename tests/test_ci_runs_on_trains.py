"""
Guard: CI spends Actions minutes only where a merge is decided (owner decision of 13.12.2026, WORKFLOW.md step 5).

Reads .github/workflows/ci.yml and security.yml. Every job of both runs on a merge train's pull request into dev
(branch merge-train-N), on the release pull request into master, on a push to master and by hand; a task's own pull
request into dev and a push to dev run nothing (the train's run already checked the very tree that lands). A job added
later without the gate would run on every task again, one whose gate missed the trains would let an untested tree into
dev, and a new workflow file must either follow the rule or be named exempt - each fails here.
"""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ("ci.yml", "security.yml")
# Workflows outside the rule: nightly.yml runs only on its schedule and by hand, never on a pull request or a push.
EXEMPT = ("nightly.yml",)
# The condition each job carries: a pull request runs only into master or from a merge train.
TRAIN_GATE = (
    "github.event_name != 'pull_request' || github.base_ref == 'master' || startsWith(github.head_ref, 'merge-train-')"
)


# CodeQL needs code scanning, which a private repository of a personal account lacks: its gate adds that condition.
CODEQL_GATE = "${{ !github.event.repository.private && (" + TRAIN_GATE + ") }}"


def _workflow(name: str) -> dict:
    data = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    # PyYAML reads the bare key "on" as the boolean True (YAML 1.1).
    data["on"] = data.pop(True)
    return data


def test_every_workflow_is_under_the_rule_or_named_exempt():
    present = {path.name for path in (ROOT / ".github" / "workflows").glob("*.yml")}
    assert present == set(WORKFLOWS) | set(EXEMPT)
    for name in EXEMPT:
        assert not {"push", "pull_request"} & set(_workflow(name)["on"]), f"{name} is exempt only while it skips them"


def test_a_push_runs_ci_only_on_master_and_a_run_can_be_started_by_hand():
    for name in WORKFLOWS:
        triggers = _workflow(name)["on"]
        assert triggers["push"]["branches"] == ["master"], name
        assert set(triggers["pull_request"]["branches"]) == {"master", "dev"}, name
        assert "workflow_dispatch" in triggers, name
    # New advisories appear without code changes: the weekly security run stays.
    assert _workflow("security.yml")["on"]["schedule"]


def test_every_job_runs_on_trains_and_the_release_but_not_on_a_task_pull_request():
    # The condition is compared whole: a gate hidden in "always() || ..." would run everywhere again.
    for name in WORKFLOWS:
        for job_id, job in _workflow(name)["jobs"].items():
            expected = CODEQL_GATE if job_id == "codeql" else TRAIN_GATE
            assert job.get("if") == expected, f"{name}: job {job_id} is not gated to trains and the release"
