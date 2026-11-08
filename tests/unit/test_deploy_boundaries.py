# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Static checks on the authored deployment files (they are NOT_RUN; these guard their boundaries).

* The Docker socket appears only in the lab-host probe's read-only proxy, never on the control plane.
* Every lab-stack container carries the LayerTrace-style label gate; probe containers never do.
* Published ports bind to 127.0.0.1; containers are hardened (cap_drop ALL, no-new-privileges).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = [pytest.mark.security]

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE = ROOT / "deploy" / "compose.yaml"
LAB = ROOT / "deploy" / "lab-host" / "compose.lab.yaml"
PROBE = ROOT / "deploy" / "lab-host" / "compose.probe.yaml"


def _services(path: Path) -> dict[str, dict[str, Any]]:
    return yaml.safe_load(path.read_text())["services"]


def _volumes(service: dict[str, Any]) -> list[str]:
    return [str(v) for v in service.get("volumes", [])]


def _ports(service: dict[str, Any]) -> list[str]:
    return [str(p) for p in service.get("ports", [])]


def test_docker_socket_only_reaches_the_read_only_probe_proxy() -> None:
    for path in (CONTROL_PLANE, LAB):
        for name, service in _services(path).items():
            assert not any("docker.sock" in v for v in _volumes(service)), f"{path.name}:{name}"
    probe = _services(PROBE)
    holders = [n for n, s in probe.items() if any("docker.sock" in v for v in _volumes(s))]
    assert holders == ["docker-proxy"]
    proxy = probe["docker-proxy"]
    assert all(v.endswith(":ro") for v in _volumes(proxy) if "docker.sock" in v)
    assert proxy["command"][-1].endswith("vm_probe.socket_proxy")
    assert not _ports(proxy) and proxy["networks"] == ["probe-internal"]
    assert yaml.safe_load(PROBE.read_text())["networks"]["probe-internal"]["internal"] is True


def test_label_gate_covers_the_lab_stack_and_excludes_the_probe() -> None:
    for name, service in _services(LAB).items():
        labels = service.get("labels") or {}
        assert labels.get("ghosttrace.lab") == "true" and labels.get("ghosttrace.service") == name, name
    for name, service in _services(PROBE).items():
        assert "ghosttrace.lab" not in (service.get("labels") or {}), name
    probe_env = _services(PROBE)["probe"]["environment"]
    assert probe_env["PROBE_CONTAINER_LABEL"] == "ghosttrace.lab=true"


def test_published_ports_are_host_local_and_containers_hardened() -> None:
    for path in (CONTROL_PLANE, LAB, PROBE):
        for name, service in _services(path).items():
            for port in _ports(service):
                assert port.startswith("127.0.0.1:"), f"{path.name}:{name} publishes {port}"
            assert "no-new-privileges:true" in (service.get("security_opt") or []), f"{path.name}:{name}"
            if not str(service.get("image", "")).startswith("postgres:"):
                assert service.get("cap_drop") == ["ALL"], f"{path.name}:{name}"
                assert service.get("read_only") is True, f"{path.name}:{name}"


def test_lab_targets_read_probe_identity_read_only() -> None:
    lab = _services(LAB)
    for name in ("order-api", "order-mcp", "support-agent"):
        assert "workload-identity:/identity:ro" in _volumes(lab[name]), name
        assert lab[name]["environment"]["LAYERTRACE_SERVICE"] == name
    volumes = yaml.safe_load(LAB.read_text())["volumes"]
    assert volumes["workload-identity"] == {"external": True, "name": "ghosttrace-workload-identity"}


def test_probe_image_is_pinned_and_unprivileged() -> None:
    dockerfile = (ROOT / "deploy" / "lab-host" / "Dockerfile.probe").read_text()
    base = next(line for line in dockerfile.splitlines() if line.startswith("FROM "))
    assert "@sha256:" in base
    assert "--require-hashes" in dockerfile
    assert "USER 10001:10001" in dockerfile
    requirements = (ROOT / "deploy" / "lab-host" / "probe-requirements.txt").read_text()
    pins = [line for line in requirements.splitlines() if "==" in line]
    assert pins and all(line.rstrip(" \\").count("==") == 1 for line in pins)
    assert requirements.count("--hash=sha256:") >= len(pins)
