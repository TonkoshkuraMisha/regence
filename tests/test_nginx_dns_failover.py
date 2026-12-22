"""
nginx reaches an API container replaced on a deploy within seconds (task 39.109). On the server Docker's DNS answers
SERVFAIL for a container name while the old container is gone and the new one is not up; nginx keeps the old address
after a SERVFAIL and asks again only after `resolver_timeout`, which defaults to 30 s - the 0.19.25 deploy answered 502
for 27 s after the new API was ready. This guard reads the shipped files: the timeout is set and short, and CI's
production stack job runs the end-to-end check (scripts/ci/nginx_dns_failover.sh, the real web image against a fake DNS).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NGINX_CONF = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
# The longest wait before nginx asks the DNS again after a failed lookup. The CI check allows FAILOVER_MAX_S = 5: this
# wait, plus a probe cut off at 0.5 s, plus nginx's own retry, must stay under it.
MAX_RESOLVER_TIMEOUT_S = 2


def test_a_failed_lookup_is_retried_within_seconds():
    assert re.search(r"^resolver_timeout \d+s;", NGINX_CONF, flags=re.M), (
        "frontend/nginx.conf has no http-level resolver_timeout: nginx would wait 30 s after a SERVFAIL")
    # Every one, the upstream block's included: its own value would override the http-level one.
    for amount, unit in re.findall(r"^\s*resolver_timeout (\d+)(m?s);", NGINX_CONF, flags=re.M):
        assert int(amount) * (1 if unit == "ms" else 1000) <= MAX_RESOLVER_TIMEOUT_S * 1000


def test_the_api_upstream_is_resolved_at_run_time():
    assert re.search(r"^resolver 127\.0\.0\.11 ", NGINX_CONF, flags=re.M)        # the check rewrites this address
    assert re.search(r"server api:8000 resolve;", NGINX_CONF)


def test_the_production_stack_job_plays_the_failover():
    job = CI[CI.index("name: Production images smoke test"):]
    assert "bash scripts/ci/nginx_dns_failover.sh" in job
    assert (ROOT / "scripts" / "ci" / "nginx_dns_failover.sh").is_file()
    assert (ROOT / "scripts" / "ci" / "fake_dns.py").is_file()


def test_a_connect_to_a_gone_api_gives_up_in_a_second():
    """Task 39.113: during the rolling update nginx still knows the stopped API's address; a connect to it hung ~3 s."""
    assert re.search(r"^proxy_connect_timeout 1s;", NGINX_CONF, flags=re.M)
    # No directive narrows nginx's default (error timeout), which passes the request on to the other API.
    assert not re.search(r"^\s*proxy_next_upstream\s", NGINX_CONF, flags=re.M)
