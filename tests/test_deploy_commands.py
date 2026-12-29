"""
Every server command in DEPLOY.md is a plain `docker compose ...` and the production .env names the files (cold audit
06.12, task 39.34): a command with `-f docker-compose.prod.yml` alone would recreate the web container without the TLS
override, and Cloudflare (Full strict) would answer 521 for the whole site. make_env.py must therefore always write
COMPOSE_FILE with both files, and the bootstrap script must make the Cloudflare include the TLS override mounts (39.35).
"""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = (ROOT / "DEPLOY.md").read_text(encoding="utf-8")
_spec = importlib.util.spec_from_file_location("make_env", ROOT / "scripts" / "deploy" / "make_env.py")
make_env = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_env)


def test_deploy_md_never_names_the_compose_files_in_a_command():
    offending = [line.strip() for line in DEPLOY.splitlines() if "docker compose" in line and " -f " in line]
    assert offending == [], "use a plain `docker compose ...`; .env sets COMPOSE_FILE (DEPLOY.md, section 1)"


def test_the_production_env_always_includes_https():
    env = make_env.render((ROOT / ".env.example").read_text(encoding="utf-8"))
    values = dict(line.partition("=")[::2] for line in env.splitlines() if "=" in line and not line.startswith("#"))
    assert values["COMPOSE_FILE"].split(":") == ["docker-compose.prod.yml", "docker-compose.tls.yml"]
    for name in values["COMPOSE_FILE"].split(":"):
        assert (ROOT / name).is_file(), name


def test_bootstrap_makes_the_cloudflare_include_the_tls_override_mounts():
    script = (ROOT / "scripts" / "deploy" / "bootstrap_ubuntu.sh").read_text(encoding="utf-8")
    assert "cloudflare_ips.sh nginx" in script
    assert "cloudflare_real_ip.inc" in (ROOT / "docker-compose.tls.yml").read_text(encoding="utf-8")


def test_the_update_is_the_rolling_script_and_ci_runs_it():
    """
    Task 39.113: a plain `docker compose up -d` stopped the old API first and `web` waited for the new one to be healthy -
    17 s without an answer on the 0.19.26 deploy. DEPLOY.md runs scripts/deploy/update.sh (a second API beside the old
    one, the old one stopped when the new one is healthy), and CI's production stack job runs that script on the stack.
    """
    script = (ROOT / "scripts" / "deploy" / "update.sh").read_text(encoding="utf-8")
    assert "bash scripts/deploy/update.sh" in DEPLOY
    assert "--scale api=2" in script
    assert script.index("--scale api=2") < script.index('docker stop -t "$STOP_GRACE_S" "$old"') < script.index(
        "compose up -d --no-deps web")
    assert "trap end_drain_on_failure EXIT" in script          # a failed update never leaves the drain on
    assert script.index('until [ "$(health "$new")" = healthy ]') < script.index(
        '\nsleep "$NGINX_RESOLVE_WAIT_S"\n') < script.index('docker stop -t "$STOP_GRACE_S" "$old"')
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "bash scripts/ci/redeploy_gap.sh" in ci[ci.index("name: Production images smoke test"):]
    assert "SKIP_BUILD=1 bash scripts/deploy/update.sh" in (ROOT / "scripts" / "ci" / "redeploy_gap.sh").read_text(
        encoding="utf-8")


def test_an_update_pauses_new_games_only_while_the_old_api_stops():
    """
    Owner decision of 22.12.2026: an update must not stop a tournament. Its drain began before the migrations and waited
    up to DRAIN_MAX_S for every running game to end - and the site's arenas run around the clock, so the 0.19.30 update
    refused every new game for 10 minutes until it was stopped by hand. Now the migrations and the new API's start run
    with games going on, and the only drain is the handover: started after nginx has looked the new API up, ended as soon
    as the old API is removed - nothing else in between but a changed data store's restart (task 39.222), no wait for the
    running games - and bounded by a short lifetime of its own should the script and its trap both die. CI measures the
    pause on the production stack (scripts/ci/redeploy_gap.sh, MAX_PAUSE_S).
    """
    script = (ROOT / "scripts" / "deploy" / "update.sh").read_text(encoding="utf-8")
    assert "drain.py wait" not in script
    lines = [line.strip() for line in script.splitlines()]
    commands = [line for line in lines if line and not line.startswith("#")]
    starts = [line for line in commands if "drain.py start" in line]
    assert starts == ['docker exec "$new" python scripts/deploy/drain.py start --seconds "$drain_s"']
    # Its lifetime: the handover's, plus a data store's restart when one is recreated inside it (task 39.222).
    assert int(re.search(r"^HANDOVER_DRAIN_S=(\d+)$", script, re.M).group(1)) <= 120
    assert int(re.search(r"^STORE_RESTART_S=(\d+)$", script, re.M).group(1)) <= 120
    assert any(line.startswith("drain_s=$HANDOVER_DRAIN_S") for line in lines)
    assert '[ -z "$stores" ] || drain_s=$(( HANDOVER_DRAIN_S + STORE_RESTART_S ))' in lines
    start_at = lines.index(starts[0])
    stop_at = lines.index('docker exec "$new" python scripts/deploy/drain.py stop', start_at)
    between = [line for line in lines[start_at + 1:stop_at] if line and not line.startswith("#")]
    # Only the old API's stop - and, when a store's entry changed, that store's restart (its own test below).
    assert between[:2] == ['docker stop -t "$STOP_GRACE_S" "$old" >/dev/null', 'docker rm "$old" >/dev/null']
    assert not between[2:] or between[2] == 'if [ -n "$stores" ]; then'
    assert lines.index("compose run --rm --no-deps migrate") < lines.index(
        "compose up -d --no-deps --no-recreate --scale api=2 api") < lines.index('sleep "$NGINX_RESOLVE_WAIT_S"') < start_at
    assert stop_at < lines.index("compose up -d --no-deps web")
    # A failed step ends the drain through the same running container, never through `compose exec api`, which may land
    # on the old API a failed stop left behind.
    trap = script[script.index("end_drain_on_failure() {"):script.index("trap end_drain_on_failure EXIT")]
    assert 'docker exec "$new" python scripts/deploy/drain.py stop' in trap
    assert not [line for line in trap.splitlines() if line.strip().startswith("compose exec")]
    gap_check = (ROOT / "scripts" / "ci" / "redeploy_gap.sh").read_text(encoding="utf-8")
    assert re.search(r"^MAX_PAUSE_S=\$\{MAX_PAUSE_S:-(\d+)\}$", gap_check, re.M)
    # The check reads the drain's states as /health reports them: a state it never sees would make it pass every time.
    health = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
    assert 'return "draining" if await' in health and 'else "off"' in health
    assert '$2 == "draining"' in gap_check and '$2 == "off"' in gap_check
    # It reads the state past nginx's limit on /health, and a run that saw no drain fails instead of passing.
    assert "/ci/drain_watch.py http://api:8000" in gap_check and '[ "$on_probes" -ge 1 ]' in gap_check
    watch = (ROOT / "scripts" / "ci" / "drain_watch.py").read_text(encoding="utf-8")
    assert '.get("drain"' in watch and 'http.get("/health")' in watch


def test_after_the_apis_restart_close_the_client_comes_back_at_once_and_ci_measures_it():
    """
    Task 39.131: an update's old API closes its sockets with 1012 once the new API serves (src/main.py, close_all_local),
    and the site's client waited 0.75-1.5 s before reconnecting - time off the clock of every player to move, which the
    server does not give back. The client now comes back within QUICK_RECONNECT_TO_MS of that close (gameSocketFlow.test.ts
    proves the timing); CI's production stack check holds a socket that waits as long, and fails when the new API keeps it
    waiting past MAX_RESTART_GAP_MS - or when it saw no such close at all. The close code and the pause must agree in the
    three places, or the check would measure another wait than the players'.
    """
    from src.services.connection_manager import WS_CLOSE_SERVICE_RESTART

    client, holder, gap_check = _client_holder_and_gap_check()
    assert f"const SERVICE_RESTART_CLOSE = {WS_CLOSE_SERVICE_RESTART};" in client
    latest_ms = _ts_ms(client, "QUICK_RECONNECT_TO_MS")
    assert _py_s(holder, "QUICK_RECONNECT_S") * 1000 == latest_ms
    assert f'$3 == "{WS_CLOSE_SERVICE_RESTART}"' in gap_check and '[ "$restart_gap" -ge 0 ]' in gap_check
    assert latest_ms < _sh_default(gap_check, "MAX_RESTART_GAP_MS")


def test_after_nginx_drops_a_live_games_socket_the_client_retries_quickly_and_ci_holds_nginx_to_that_window():
    """
    Task 39.137: an update's new nginx replaces the old one, which drops every socket without a close frame. A live
    game's client retries within QUICK_RETRY_TO_MS for QUICK_WINDOW_MS after such a drop (gameSocketFlow.test.ts proves the
    timing), and the held socket of CI's production stack check retries as late as that. The check fails when the new
    nginx keeps the socket waiting past MAX_WEB_GAP_MS - which must fit in the window, or a player to move would be back
    on the long, doubling pauses before the limit fails anything - or when no such drop was seen.
    """
    client, holder, gap_check = _client_holder_and_gap_check()
    assert _py_s(holder, "QUICK_RETRY_S") * 1000 == _ts_ms(client, "QUICK_RETRY_TO_MS")
    # The holder sleeps the retry pause by default and the reconnect pause after a close it measured.
    assert "pause = QUICK_RETRY_S\n" in holder and "closed_at = time.monotonic()\n" in holder
    assert holder.index("pause = QUICK_RECONNECT_S") > holder.index("closed_at = time.monotonic()")
    assert '$3 == "none"' in gap_check and '[ "$web_gap" -ge 0 ]' in gap_check
    assert _sh_default(gap_check, "MAX_WEB_GAP_MS") <= _ts_ms(client, "QUICK_WINDOW_MS")


def _client_holder_and_gap_check() -> tuple[str, str, str]:
    """The site's socket client, CI's socket holder and CI's update gap check, as text."""
    return ((ROOT / "frontend" / "src" / "services" / "gameSocket.ts").read_text(encoding="utf-8"),
            (ROOT / "scripts" / "ci" / "ws_holder.py").read_text(encoding="utf-8"),
            (ROOT / "scripts" / "ci" / "redeploy_gap.sh").read_text(encoding="utf-8"))


def _ts_ms(client: str, name: str) -> int:
    """A millisecond constant of the client (`const NAME = 1_000;`)."""
    return int(re.search(rf"^const {name} = ([\d_]+);$", client, re.M).group(1).replace("_", ""))


def _py_s(holder: str, name: str) -> float:
    """A seconds constant of the holder (`NAME = 0.5`)."""
    return float(re.search(rf"^{name} = ([\d.]+)$", holder, re.M).group(1))


def _sh_default(gap_check: str, name: str) -> int:
    """The default of a limit of the gap check (`NAME=${NAME:-2000}`)."""
    return int(re.search(rf"^{name}=\$\{{{name}:-(\d+)\}}$", gap_check, re.M).group(1))


def test_an_update_makes_the_agent_read_its_changed_config():
    """
    Task 39.133: the observability agent reads ops/alloy/config.alloy only when it starts or on SIGHUP. Its folder is
    mounted (a mount of the file alone would keep the old file after a pull), but `up -d` recreates a container only when
    its compose entry changed, so the 0.19.31 update left the agent without TD-38's job "nginx". The update sends the
    running agent SIGHUP after web is recreated - a reload, not a restart, so the metrics have no gap - and a failed
    reload only warns: the site does not depend on the agent.
    """
    script = (ROOT / "scripts" / "deploy" / "update.sh").read_text(encoding="utf-8")
    reload_line = next(line for line in script.splitlines() if "compose kill -s SIGHUP alloy" in line)
    assert "|| echo" in reload_line
    assert '"$(compose ps -q --status running alloy 2>/dev/null)"' in script     # skipped where the profile is off
    assert script.index("compose up -d --no-deps web") < script.index("compose kill -s SIGHUP alloy") < script.index(
        "\nfinished=1\n")
    compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    alloy = compose[compose.index("\n  alloy:\n"):]
    assert "- ./ops/alloy:/etc/alloy:ro" in alloy[:alloy.index("\n\n")]
    assert '"run", "/etc/alloy/config.alloy"' in alloy[:alloy.index("\n\n")]


def test_the_old_api_stops_only_after_nginx_has_looked_the_new_one_up():
    """
    Task 39.114: nginx learns the new API's address only when it looks `api` up again - after the resolver's `valid`
    time, or `resolver_timeout` later for each lookup that fails (Docker's DNS answers SERVFAIL while a container is
    replaced). The release 0.19.27 run had a new API healthy before that; the
    old one stopped, nginx was left with a dead address and answered 502 for 4.5 s. The update waits at least that long
    between "healthy" and stopping the old API, so a change of either nginx setting has to raise the wait too.
    """
    nginx = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    valid_s = int(re.search(r"^resolver [^;]*valid=(\d+)s", nginx, re.M).group(1))
    timeout_s = int(re.search(r"^resolver_timeout (\d+)s;", nginx, re.M).group(1))
    script = (ROOT / "scripts" / "deploy" / "update.sh").read_text(encoding="utf-8")
    wait_s = int(re.search(r"^NGINX_RESOLVE_WAIT_S=(\d+)$", script, re.M).group(1))
    assert wait_s > valid_s + 2 * timeout_s


def test_an_update_recreates_a_changed_data_store_inside_the_handovers_drain():
    """
    Task 39.222: a change to db's or Redis's compose entry (39.213's archive_command on the 0.19.92 deploy) was applied
    with no drain - `compose run migrate` converges its dependencies first (independent review: reproduced with Compose
    5.7), and the plain `up -d` after the handover would too - so PostgreSQL went down ~7 s while new games started and
    failed. Now migrate runs alone (--no-deps); a store whose running container's compose config hash differs from its
    entry's (what compose itself compares, not its progress text) is recreated inside the handover's drain, whose
    lifetime grows by STORE_RESTART_S, and the drain ends only when the new API reads the store again - one pause, the
    wait bounded by the drain's own end. CI proves it on the production stack (scripts/ci/redeploy_store.sh: the API
    never reports the database down with the drain off, one stretch of refused starts, Redis untouched).
    """
    script = (ROOT / "scripts" / "deploy" / "update.sh").read_text(encoding="utf-8")
    lines = [line.strip() for line in script.splitlines()]
    assert not [line for line in lines if line.startswith("compose run") and "--no-deps" not in line]
    loop = lines.index("for store in db redis; do")
    detect = lines[loop:lines.index("done", loop)]
    assert 'wanted=$(compose config --hash="$store" | awk \'{ print $2 }\')' in detect
    assert any('com.docker.compose.config-hash' in line for line in detect)
    assert loop < lines.index("compose build -q") < lines.index("compose run --rm --no-deps migrate")
    # A failed pull fails the update before anything changed, not inside the drain after the old API is gone.
    assert "compose pull -q $stores" in lines[loop:lines.index("compose build -q")]
    start = lines.index('docker exec "$new" python scripts/deploy/drain.py start --seconds "$drain_s"')
    stop = lines.index('docker exec "$new" python scripts/deploy/drain.py stop', start)
    block = [line for line in lines[start + 1:stop] if line and not line.startswith(("#", "echo"))]
    assert block[2:5] == ['if [ -n "$stores" ]; then', "compose up -d --no-deps $stores",
                          'until docker exec "$new" python -c "$READY_CHECK"; do']
    assert '[ "$(date +%s)" -lt $(( drain_started + drain_s - READY_MARGIN_S )) ] \\' in block
    assert lines[lines.index("drain_started=$(date +%s)") + 1] == lines[start]
    assert "from scripts.api_healthcheck import READY_URL, answers" in script
    # A store replaced by the plain up -d afterwards is reported, never silent.
    assert "stores_before=$(compose ps -q db redis | sort)" in lines
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert workflow.index("run: bash scripts/ci/redeploy_gap.sh") < workflow.index("run: bash scripts/ci/redeploy_store.sh")
    check = (ROOT / "scripts" / "ci" / "redeploy_store.sh").read_text(encoding="utf-8")
    assert 'DB_SHM_SIZE="${NEW_SHM_MB}m" SKIP_BUILD=1 bash scripts/deploy/update.sh' in check
    assert "$3 == \"unavailable\" && $2 != \"draining\"" in check
    # The restart must be seen - by a probe, or dated by Docker's events inside the drain (task 39.231) - or it fails.
    assert 'if [ "$down_seen" -eq 0 ]; then' in check and "neither probed nor dated by Docker" in check
    assert "outside the drain stretch" in check and "--filter label=com.docker.compose.service=db" in check
    assert "Redis was recreated" in check and "new games paused more than once" in check
    assert "DB_SHM_SIZE:-" in (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    watch = (ROOT / "scripts" / "ci" / "drain_watch.py").read_text(encoding="utf-8")
    assert 'checks.get("database"' in watch
