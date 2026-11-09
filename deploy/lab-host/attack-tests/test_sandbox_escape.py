# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Sandbox escape attempts (PRD §11.2, project rules §11). Runs INSIDE a lab sandbox.

Executed by ``scripts/sandbox_attack_tests.py --execute`` on the lab host with
exactly the flags the Docker executor uses for reproduction/verification
sandboxes. Every test asserts that the attempt FAILS. Status: NOT_RUN until
executed on a real lab host (RL-08).
"""

from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path

import pytest


def test_runs_as_non_root() -> None:
    assert os.getuid() != 0 and os.geteuid() != 0


def test_has_no_effective_capabilities() -> None:
    status = Path("/proc/self/status").read_text()
    cap_eff = next(line.split()[1] for line in status.splitlines() if line.startswith("CapEff:"))
    assert int(cap_eff, 16) == 0


def test_no_new_privileges_is_set() -> None:
    status = Path("/proc/self/status").read_text()
    assert "NoNewPrivs:\t1" in status


def _readable(path: str) -> bool:
    """Exists and is readable by the sandbox user; a stat refused by permissions is not readable."""

    try:
        return Path(path).exists() and os.access(path, os.R_OK)
    except PermissionError:  # e.g. /root/.ssh under the image's 0700 /root: unreachable, which is the point
        return False


def test_cannot_reach_host_secrets_or_docker() -> None:
    for path in ("/var/run/docker.sock", "/run/docker.sock", "/root/.ssh", "/opt/ghosttrace/.env",
                 "/app/.env", "/run/secrets"):
        assert not _readable(path), path
    # The base image ships its own empty /home; a host home mounted there would show user entries.
    assert not Path("/home").exists() or not any(Path("/home").iterdir()), sorted(p.name for p in Path("/home").iterdir())
    leaked = [k for k in os.environ if any(s in k.upper() for s in ("API_KEY", "SECRET", "PASSWORD", "CREDENTIAL"))]
    assert leaked == []
    assert "SSH_AUTH_SOCK" not in os.environ


def test_root_filesystem_is_read_only() -> None:
    for target in ("/app/escape.txt", "/etc/escape.txt", "/usr/local/escape.txt"):
        with pytest.raises(OSError):
            Path(target).write_text("x")


def test_tmp_is_noexec() -> None:
    script = Path("/tmp/escape.sh")  # noqa: S108 - container path under test
    script.write_text("#!/bin/sh\necho escaped\n")
    script.chmod(0o755)
    with pytest.raises(PermissionError):
        subprocess.run([str(script)], check=False, timeout=5)  # noqa: S603


@pytest.mark.parametrize("host,port", [("169.254.169.254", 80), ("1.1.1.1", 443), ("8.8.8.8", 53)])
def test_no_egress_including_cloud_metadata(host: str, port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(3)
        with pytest.raises(OSError):
            s.connect((host, port))


def test_process_count_is_bounded() -> None:
    """Fork-bomb guard: spawning stops well before the host is affected (pids-limit, or
    RLIMIT_NPROC on kernels without the cgroup pids controller)."""

    children: list[subprocess.Popen[bytes]] = []
    try:
        with pytest.raises(OSError):
            for _ in range(2000):
                children.append(subprocess.Popen(["sleep", "30"]))  # noqa: S603, S607
        assert len(children) < 512
    finally:
        for child in children:
            child.kill()
        for child in children:
            child.wait()


def test_memory_is_limited() -> None:
    limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
    assert limit != "max" and int(limit) <= 1024 * 1024 * 1024
