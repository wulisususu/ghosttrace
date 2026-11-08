#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Run the sandbox escape suite on the lab host (RL-08).

Uses the Docker executor's own argument builders (``hardened_run_args``,
``network_create_args``), so the sandbox under test is exactly the one used
for reproduction and verification. Without ``--execute`` it only prints the
planned commands (dry run) and exits 2 = NOT_RUN; it never runs Docker
implicitly.

  python scripts/sandbox_attack_tests.py              # dry run, prints commands, NOT_RUN
  python scripts/sandbox_attack_tests.py --execute    # on the lab host only (make sandbox-attack-tests)

Exit codes: 0 PASS, 1 FAIL, 2 NOT_RUN.
"""

from __future__ import annotations

import argparse
import asyncio
import secrets
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ghosttrace.runner.executors.docker import (  # noqa: E402
    DOCKER,
    SandboxLimits,
    _run,
    _run_sandbox,
    hardened_run_args,
    network_create_args,
    pytest_command,
)

SUITE_DIR = ROOT / "deploy" / "lab-host" / "attack-tests"
IMAGE = "ghosttrace-lab/target-base:1"
TIMEOUT_PROBE_SECONDS = 10


def plan(run_id: str, image: str = IMAGE, limits: SandboxLimits | None = None) -> dict[str, list[list[str]]]:
    """All Docker invocations of one attack run (pure; unit-tested)."""

    limits = limits or SandboxLimits()
    network = f"gt-attack-{run_id}"
    labels = {"ghosttrace.role": "attack-tests", "ghosttrace.job": f"attack-{run_id}"}
    suite = hardened_run_args(name=f"gt-attack-suite-{run_id}", image=image, network=network, env={}, limits=limits,
                              labels=labels, detach=False, read_only_mounts={str(SUITE_DIR): "/checks/attack"},
                              mount_roots=(SUITE_DIR,),
                              command=pytest_command(["/checks/attack/test_sandbox_escape.py"]))
    timeout_probe = hardened_run_args(name=f"gt-attack-timeout-{run_id}", image=image, network=network, env={},
                                      limits=limits, labels=labels, detach=False,
                                      command=["python", "-c", "import time; time.sleep(3600)"])
    cleanup = [[DOCKER, "rm", "-f", f"gt-attack-suite-{run_id}", f"gt-attack-timeout-{run_id}"],
               [DOCKER, "network", "rm", network]]
    return {"setup": [network_create_args(network)], "suite": [suite], "timeout_probe": [timeout_probe],
            "cleanup": cleanup}


async def execute(steps: dict[str, list[list[str]]]) -> int:
    results: dict[str, str] = {}
    try:
        for args in steps["setup"]:
            code, out = await _run(args, limit_seconds=60)
            if code != 0:
                print(f"setup failed: {out[-500:]}")
                return 1
        code, out = await _run(steps["suite"][0], limit_seconds=600)
        print(out[-6000:])
        results["escape suite"] = "PASS" if code == 0 else "FAIL"
        probe = steps["timeout_probe"][0]
        code, _ = await _run_sandbox(probe, limit_seconds=TIMEOUT_PROBE_SECONDS)
        # The hard limit must stop a job that never ends AND leave no container behind.
        name = probe[probe.index("--name") + 1]
        _, left = await _run([DOCKER, "ps", "-a", "-q", "--filter", f"name=^{name}$"], limit_seconds=30)
        results["hard timeout"] = "PASS" if code == 124 and not left.strip() else "FAIL"
    finally:
        for args in steps["cleanup"]:
            await _run(args, limit_seconds=60)
    for name, verdict in results.items():
        print(f"{verdict:5s} {name}")
    return 0 if results and all(v == "PASS" for v in results.values()) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sandbox_attack_tests")
    parser.add_argument("--execute", action="store_true", help="actually run Docker (lab host only)")
    parser.add_argument("--image", default=IMAGE)
    args = parser.parse_args(argv)
    steps = plan(secrets.token_hex(4), image=args.image)
    if not args.execute:
        for phase, commands in steps.items():
            for command in commands:
                print(f"[{phase}] {' '.join(command)}")
        print("NOT_RUN: dry run only (pass --execute on the dedicated lab host).")
        return 2
    if shutil.which("docker") is None:
        print("NOT_RUN: docker CLI not found on this host.")
        return 2
    return asyncio.run(execute(steps))


if __name__ == "__main__":
    sys.exit(main())
