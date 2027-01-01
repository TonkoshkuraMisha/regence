"""
Containers have limits and the API heals itself (task 43.8, cold review 08.12, R-08): every long-running service has a
memory and process limit, the database and Redis are the last the host's OOM killer picks, the backend containers drop
Linux capabilities, and the API's health check restarts a hung API (scripts/api_healthcheck.py). Every service's console
is rotated (cold audit 20.12.2026, task 39.101): Docker's default keeps one unlimited file on the data disk. Every
service drops every Linux capability it does not use and cannot gain new privileges, and the third-party rclone image
gets only its own settings, not the whole .env (cold audit 20.12.2026, task 39.104).
"""

import signal
from pathlib import Path

import yaml

from scripts import api_healthcheck

ROOT = Path(__file__).resolve().parent.parent
SERVICES = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))["services"]
LONG_RUNNING = [name for name, spec in SERVICES.items() if spec.get("restart") == "unless-stopped"]
BACKEND = ["api", "worker", "worker-simulation", "worker-notify", "beat"]


def test_every_long_running_service_has_memory_and_process_limits():
    assert {"api", "db", "redis", "web", "worker", "beat"} <= set(LONG_RUNNING)
    for name in LONG_RUNNING:
        spec = SERVICES[name]
        assert spec.get("mem_limit"), f"{name} has no memory limit"
        assert spec.get("pids_limit"), f"{name} has no process limit"


def test_every_service_rotates_its_console():
    for name, spec in SERVICES.items():
        logging = spec.get("logging") or {}
        assert logging.get("driver") == "json-file", f"{name} has no rotated console"
        assert logging["options"].get("max-size") and int(logging["options"].get("max-file", 0)) >= 1, name


def test_the_data_stores_are_the_last_to_be_killed_and_the_backend_drops_capabilities():
    for name in ("db", "redis"):
        assert SERVICES[name]["oom_score_adj"] < 0, name
    for name in BACKEND:
        assert SERVICES[name]["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in SERVICES[name]["security_opt"], name


# The capabilities a service may add back after `cap_drop: ALL` (task 39.104), each checked on the server with the
# production image in a throwaway container: the postgres image's entrypoint and the backup drill chown, chmod and
# su-exec to postgres; Redis walks its 700 AOF folder, chowns /data and su-execs; nginx binds port 80, owns its cache
# and starts its workers as nginx; Alloy writes its data volume as root; rclone reads postgres's 700 base backup
# folders and writes a remote folder of another user. Everything else adds nothing.
ALLOWED_CAPABILITIES = {
    "db": {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETUID", "SETGID"},
    "backup": {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETUID", "SETGID"},
    "backup-restore": {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETUID", "SETGID"},
    "redis": {"CHOWN", "DAC_READ_SEARCH", "SETUID", "SETGID"},
    "web": {"CHOWN", "NET_BIND_SERVICE", "SETUID", "SETGID"},
    "alloy": {"DAC_OVERRIDE"},
    "backup-offsite": {"DAC_OVERRIDE"},
}


def test_every_service_drops_the_capabilities_it_does_not_use():
    for name, spec in SERVICES.items():
        assert spec.get("cap_drop") == ["ALL"], f"{name} keeps Docker's default capabilities"
        assert "no-new-privileges:true" in spec.get("security_opt", []), name
        assert set(spec.get("cap_add", [])) <= ALLOWED_CAPABILITIES.get(name, set()), name


def test_the_offsite_copy_gets_only_its_own_settings_not_the_secrets():
    offsite = SERVICES["backup-offsite"]
    files = [entry["path"] if isinstance(entry, dict) else entry for entry in offsite.get("env_file", [])]
    assert ".env" not in files and files == [".env.offsite"]
    assert all(entry.get("required") is False for entry in offsite["env_file"])  # the profile works without the file
    assert set(offsite["environment"]) == {"BACKUP_OFFSITE_PATH", "BACKUP_OFFSITE_INTERVAL_MIN",
                                           "BACKUP_OFFSITE_KEEP_DAYS", "BACKUP_OFFSITE_PRUNE", "BACKUP_OFFSITE_PRUNE_MAX_PCT",
                                           "BACKUP_ALERT_WEBHOOK_URL"}


def test_the_api_health_check_is_the_self_healing_script():
    assert SERVICES["api"]["healthcheck"]["test"] == ["CMD", "python", "-m", "scripts.api_healthcheck"]


def test_a_hung_api_is_restarted_after_the_failures_in_a_row(tmp_path):
    path, killed = tmp_path / "failures", []

    def down(url: str) -> bool:
        return False

    for _ in range(api_healthcheck.RESTART_AFTER - 1):
        assert api_healthcheck.check(down, lambda pid, sig: killed.append((pid, sig)), path) == 1
    assert killed == []
    api_healthcheck.check(down, lambda pid, sig: killed.append((pid, sig)), path)
    assert killed == [(1, signal.SIGTERM)]


def test_an_answer_resets_the_count_and_a_database_outage_never_restarts(tmp_path):
    path, killed = tmp_path / "failures", []
    api_healthcheck.check(lambda url: False, lambda *a: killed.append(a), path)
    assert api_healthcheck.check(lambda url: True, lambda *a: killed.append(a), path) == 0
    assert path.read_text() == "0"

    def live_only(url: str) -> bool:      # the process answers, readiness fails: the database is down
        return url == api_healthcheck.LIVE_URL

    for _ in range(api_healthcheck.RESTART_AFTER * 2):
        assert api_healthcheck.check(live_only, lambda *a: killed.append(a), path) == 1
    assert killed == []


def test_the_workers_and_beat_have_health_checks():
    """Task 43.7: every background service reports its health (`docker compose ps`), not only the API."""
    for name in ("worker", "worker-simulation", "worker-notify", "beat"):
        assert SERVICES[name].get("healthcheck", {}).get("test"), name


def _bytes(size: str) -> int:
    """A size as compose (1g) and Redis (700mb) write it, in bytes; both use powers of 1024."""
    units = {"k": 1024, "kb": 1024, "m": 1024 ** 2, "mb": 1024 ** 2, "g": 1024 ** 3, "gb": 1024 ** 3}
    number = size.rstrip("kmgbKMGB")
    return int(number) * units[size[len(number):].lower()]


def test_redis_has_a_memory_cap_below_its_container_and_evicts_nothing():
    """
    Owner decision of 11.12.2026 (review item 4, option "a"): without its own cap Redis grew until the kernel killed the
    container. The cap sits at most ~65% of mem_limit (fragmentation, the AOF rewrite fork) and nothing is evicted.
    """
    command = SERVICES["redis"]["command"]
    cap = command[command.index("--maxmemory") + 1]
    assert command[command.index("--maxmemory-policy") + 1] == "noeviction"
    default_cap = cap.split(":-")[1].rstrip("}")
    default_limit = SERVICES["redis"]["mem_limit"].split(":-")[1].rstrip("}")
    assert 0 < _bytes(default_cap) <= 0.65 * _bytes(default_limit)


def test_the_observability_agent_reads_the_host_without_its_root_or_capabilities():
    """Task 51.12: the agent runs as root to read Docker's log files, so it must not see the whole host (a mount of "/"
    let it read every file, /etc/shadow included) nor keep root's capabilities; the disk is measured through its own
    data volume (rootfs_path in ops/alloy/config.alloy)."""
    alloy = SERVICES["alloy"]
    host_paths = [volume.split(":")[0] for volume in alloy["volumes"]]
    assert "/" not in host_paths
    host_mounts = [volume for volume in alloy["volumes"] if volume.startswith("/")]
    assert all(volume.endswith(":ro") for volume in host_mounts), host_mounts
    assert alloy["cap_drop"] == ["ALL"] and alloy["cap_add"] == ["DAC_OVERRIDE"]
    assert "no-new-privileges:true" in alloy["security_opt"] and alloy["read_only"] is True
    config = (ROOT / "ops/alloy/config.alloy").read_text(encoding="utf-8")
    assert 'rootfs_path    = "/var/lib/alloy"' in config and "alloy_data:/var/lib/alloy" in alloy["volumes"]


# Task 39.204 (external review 27.12): what the services the site stands on may take together on the 8 GB host (7745
# MiB seen by the kernel); the rest is the kernel's, Docker's and sshd's. Raise it only with a bigger server.
HOST_MEMORY_BUDGET_MB = 7 * 1024
# The services the host's OOM killer picks first, so their caps stay out of the budget: the one-off jobs, then the
# engine workers (their caps cover ENGINE_POOL_SIZE Stockfish processes a child, more than the host could give them all).
ONE_OFF_JOBS = ("migrate", "puzzles", "data-refresh")
ENGINE_WORKERS = ("worker", "worker-simulation")
# The profiles that are on in production (COMPOSE_PROFILES in the server's .env): their services count in the budget.
PRODUCTION_PROFILES = {"observability"}
# The services that may connect to the database as the schema owner: migrations and the backups (and the drill).
OWNER_SERVICES = {"migrate", "backup", "backup-restore"}


def _default(value: str) -> str:
    """The default of a "${NAME:-default}" setting, or the value itself."""
    return value.split(":-")[1].rstrip("}") if ":-" in value else value


def _site_services() -> list[str]:
    return [name for name in LONG_RUNNING if set(SERVICES[name].get("profiles", ())) <= PRODUCTION_PROFILES
            and name not in ENGINE_WORKERS]


def test_the_services_the_site_stands_on_fit_the_host_together():
    """Review 27.12 (39.204): the caps added up to 9.5 GB on an 8 GB host and nothing ordered the kernel's choice, so a
    burst reached the host's OOM killer and it picked the API. The caps of the services the site stands on now fit the
    host together; whatever else runs short is taken from the workers and jobs, killed first."""
    services = _site_services()
    assert {"db", "redis", "api", "web", "beat", "backup", "alloy"} <= set(services)
    total = sum(_bytes(_default(str(SERVICES[name]["mem_limit"]))) for name in services) // 1024 ** 2
    assert total <= HOST_MEMORY_BUDGET_MB, f"the site's caps take {total} MiB, the host budget is {HOST_MEMORY_BUDGET_MB}"


def test_the_kernel_takes_the_jobs_then_the_engine_workers_never_the_site_first():
    for name in ONE_OFF_JOBS:
        assert SERVICES[name].get("mem_limit"), f"{name} has no memory limit"
    jobs = min(SERVICES[name]["oom_score_adj"] for name in ONE_OFF_JOBS)
    workers = [SERVICES[name]["oom_score_adj"] for name in ENGINE_WORKERS]
    assert jobs > max(workers) and min(workers) > 0
    for name in _site_services():
        assert SERVICES[name].get("oom_score_adj", 0) <= 0, f"{name} would be picked before the workers"
    assert SERVICES["db"]["oom_score_adj"] < SERVICES["api"]["oom_score_adj"] < 0


def test_the_engine_workers_wait_behind_the_api_for_cpu():
    """
    Task 40.7 (load run 11): the analysis of 200 games ending at once took a full core in the same seconds as the API's
    burst on a 4-core host. The engine workers weigh less than the API (Docker's default 1024) and more than the
    one-off jobs, so a short host serves moves first, analyses next, hand-run loads last.
    """
    def shares(name: str) -> int:
        return int(str(SERVICES[name].get("cpu_shares", 1024)).split(":-")[-1].rstrip("}"))

    for name in ("worker", "worker-simulation"):
        assert shares("puzzles") < shares(name) < shares("api"), name
    assert shares("api") == 1024 and shares("web") == 1024 and shares("worker-notify") == 1024


def test_the_example_settings_keep_the_compose_defaults():
    """A server .env is made from .env.example (scripts/deploy/make_env.py): a cap written there overrides the compose
    default, so the two must agree, or a new server would run with other caps than the test above proves."""
    example = dict(line.split("=", 1) for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
                   if line and not line.startswith("#") and "=" in line)
    compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    for name, value in example.items():
        # WEB_CONCURRENCY too (task 40.7): the database pool's defaults are sized for the compose default's processes.
        if name.endswith("_MEM_LIMIT") or name in ("REDIS_MAXMEMORY", "WEB_CONCURRENCY"):
            assert f"${{{name}:-{value}}}" in compose, f"{name}={value} in .env.example differs from the compose default"


def test_only_migrations_and_backups_connect_as_the_schema_owner():
    """Review 27.12 (39.204): the puzzle import and the data refresh parse outside dumps; as the schema owner a flaw there
    could alter or drop tables. Every backend service but the migrations takes the application role."""
    for name, spec in SERVICES.items():
        if name in OWNER_SERVICES or spec.get("image") != "regence-backend:latest":
            continue
        env = spec.get("environment") or {}
        assert env.get("POSTGRES_USER") == "${POSTGRES_APP_USER:-${POSTGRES_USER}}", f"{name} connects as the owner"
        assert env.get("POSTGRES_PASSWORD") == "${POSTGRES_APP_PASSWORD:-${POSTGRES_PASSWORD}}", name


# PostgreSQL's defaults for the settings that size its dynamic shared memory (docker-compose.prod.yml sets none of them;
# the test reads an override from the db command if one is added).
PG_DEFAULTS = {"maintenance_work_mem": "64mb", "work_mem": "4mb", "hash_mem_multiplier": "2",
               "max_parallel_workers_per_gather": "2"}
# Parallel hash joins running at once that the shared memory must hold beside a parallel VACUUM. A parallel plan builds
# its shared table even when no worker is free (the leader runs it alone), so this bounds concurrent requests, not
# workers: a handful at once on this site.
CONCURRENT_PARALLEL_HASHES = 8
# Headroom over that budget: tuple queues and the other dynamic segments are not counted.
SHM_HEADROOM = 2


def test_the_database_has_room_for_its_parallel_shared_memory():
    """
    Task 39.222: the db container ran with Docker's 64 MB /dev/shm, where PostgreSQL keeps its dynamic shared memory.
    The 0.19.92 deploy's VACUUM ANALYZE failed there ("could not resize shared memory segment ... No space left on
    device") - a parallel VACUUM wants maintenance_work_mem of it at once - and a parallel hash join of a player's request
    would fail the same way. The size covers one parallel VACUUM plus CONCURRENT_PARALLEL_HASHES parallel hash tables
    (work_mem x hash_mem_multiplier for each participant: the leader and its workers), and stays inside the container's
    memory cap, which those pages count against while used.
    """
    db = SERVICES["db"]
    settings = dict(PG_DEFAULTS)
    for argument in db["command"]:
        name, _, value = str(argument).partition("=")
        if name in settings:
            settings[name] = value
    hash_table = (_bytes(settings["work_mem"]) * int(settings["hash_mem_multiplier"])
                  * (int(settings["max_parallel_workers_per_gather"]) + 1))
    needed = SHM_HEADROOM * (_bytes(settings["maintenance_work_mem"]) + CONCURRENT_PARALLEL_HASHES * hash_table)
    shm = _bytes(_default(str(db["shm_size"])))
    assert shm >= needed, f"db shm_size {shm // 1024 ** 2} MiB < {needed // 1024 ** 2} MiB its parallel work needs"
    assert shm <= _bytes(_default(str(db["mem_limit"]))) // 4
    # A fast shutdown's checkpoint is not cut short by Docker's 10 s SIGKILL (scripts/deploy/update.sh, step 4b).
    assert db["stop_grace_period"] == "30s"
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert f"DB_SHM_SIZE={_default(str(db['shm_size']))}\n" in env_example
