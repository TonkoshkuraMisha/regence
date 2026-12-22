"""
The server bootstrap script (scripts/deploy/bootstrap_ubuntu.sh, DEPLOY.md section 0) is read before it runs as root on
a fresh server: it must stop on the first error, install Docker only from Docker's own repository pinned to its signing
key, never pipe a downloaded script into a shell, never write .env (secrets are made by hand), never touch SSH or the
firewall (set in section 0 first), let Redis fork for its snapshots (vm.overcommit_memory = 1, kept across reboots), and
stay valid bash.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "deploy" / "bootstrap_ubuntu.sh"
SCRIPT = SCRIPT_PATH.read_text(encoding="utf-8")


def test_stops_on_the_first_error_and_needs_root():
    assert "set -euo pipefail" in SCRIPT
    assert 'id -u)" -eq 0' in SCRIPT


def test_docker_comes_from_the_signed_docker_repository():
    assert "https://download.docker.com/linux/ubuntu/gpg" in SCRIPT
    assert re.search(r"signed-by=\$DOCKER_KEY\] https://download\.docker\.com/linux/ubuntu", SCRIPT)
    assert "get.docker.com" not in SCRIPT  # the convenience script is not for production


def test_no_downloaded_script_is_piped_into_a_shell():
    assert not re.search(r"curl[^\n|]*\|\s*(sudo\s+)?(ba)?sh", SCRIPT)


def test_it_leaves_secrets_ssh_and_the_firewall_alone():
    assert not re.search(r">\s*\S*\.env\b", SCRIPT)
    for untouched in ("sshd_config", "ufw ", "iptables", "passwd"):
        assert untouched not in SCRIPT, untouched


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed")
def test_is_valid_bash():
    # A path relative to the repository: Git Bash on Windows does not read a C:\ path.
    done = subprocess.run(["bash", "-n", "scripts/deploy/bootstrap_ubuntu.sh"], cwd=SCRIPT_PATH.parents[2],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_redis_may_fork_for_its_snapshots_now_and_after_a_reboot():
    """A refused fork stops every Redis write (stop-writes-on-bgsave-error): the overcommit is set before Docker starts."""
    file_line = re.search(r'^SYSCTL_FILE=(/etc/sysctl\.d/\S+\.conf)$', SCRIPT, re.MULTILINE)
    assert file_line, "the setting lives in a file of /etc/sysctl.d, which the kernel reads at every boot"
    assert 'echo "vm.overcommit_memory = 1" > "$SYSCTL_FILE"' in SCRIPT
    assert 'sysctl --quiet --load="$SYSCTL_FILE"' in SCRIPT                 # and it holds from now, without a reboot
    assert SCRIPT.index("vm.overcommit_memory") < SCRIPT.index("systemctl enable --now docker")
