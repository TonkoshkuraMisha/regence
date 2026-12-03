"""
Guard (task 35.17): every Prometheus alert in ops/prometheus/alerts.yml links to its runbook, and the runbook exists as a
"#### <AlertName>" section of DEPLOY.md, so the person paged never lands on a dead link.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RUNBOOK_BASE = "https://github.com/TonkoshkuraMisha/regence/blob/master/DEPLOY.md#"


def _alerts() -> list[dict]:
    rules = yaml.safe_load((ROOT / "ops/prometheus/alerts.yml").read_text(encoding="utf-8"))
    return [rule for group in rules["groups"] for rule in group["rules"] if "alert" in rule]


def test_every_alert_links_to_its_own_runbook_section():
    alerts = _alerts()
    assert alerts
    for rule in alerts:
        assert rule["annotations"].get("runbook_url") == RUNBOOK_BASE + rule["alert"].lower(), rule["alert"]


def test_every_runbook_link_has_a_section_in_deploy_md():
    headings = {line[5:].strip() for line in (ROOT / "DEPLOY.md").read_text(encoding="utf-8").splitlines()
                if line.startswith("#### ")}
    missing = [rule["alert"] for rule in _alerts() if rule["alert"] not in headings]
    assert missing == []
