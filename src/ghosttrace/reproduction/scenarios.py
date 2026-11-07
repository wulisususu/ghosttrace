# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Fault scenario catalogue (``examples/customer-support-agent/faults/*/scenario.yaml``).

Only ``scenario.yaml`` is read by the control plane. ``expected.yaml`` (the
acceptance oracle) is never loaded here; ``ORACLE_FILENAMES`` documents the
exclusion and ``load_scenarios`` refuses to expose oracle content.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ghosttrace.config import get_settings

ORACLE_FILENAMES = {"expected.yaml", "expected.yml"}
KINDS = {"code_patch", "config_patch", "fault_file", "prompt_injection", "agent_behavior"}


@dataclass(frozen=True)
class FaultScenario:
    id: str
    title: str
    service: str
    kind: str
    ttl_seconds: int
    request: dict[str, Any]
    tests: dict[str, Any]
    restore: dict[str, Any]
    fault_patch: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    requires_real_model: bool = False

    @property
    def is_code_fault(self) -> bool:
        return self.kind in ("code_patch", "config_patch")


def scenarios_dir() -> Path:
    return get_settings().lab_target_source / "faults"


def load_scenarios(base: Path | None = None) -> dict[str, FaultScenario]:
    base = base or scenarios_dir()
    out: dict[str, FaultScenario] = {}
    for path in sorted(base.glob("GT-F*/scenario.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw.get("kind") not in KINDS:
            raise ValueError(f"{path}: unknown scenario kind {raw.get('kind')}")
        known = {"id", "title", "service", "kind", "ttl_seconds", "request", "tests", "restore", "fault_patch",
                 "requires_real_model"}
        out[raw["id"]] = FaultScenario(
            id=raw["id"], title=raw["title"], service=raw["service"], kind=raw["kind"],
            ttl_seconds=int(raw["ttl_seconds"]), request=dict(raw["request"]), tests=dict(raw["tests"]),
            restore=dict(raw.get("restore") or {}), fault_patch=raw.get("fault_patch"),
            requires_real_model=bool(raw.get("requires_real_model", False)),
            extra={k: v for k, v in raw.items() if k not in known},
        )
    return out


def fault_patch_text(scenario: FaultScenario, base: Path | None = None) -> str:
    if not scenario.fault_patch:
        raise ValueError(f"{scenario.id} has no fault patch")
    base = (base or scenarios_dir()).parent
    path = (base / scenario.fault_patch).resolve()
    if base.resolve() not in path.parents or path.name in ORACLE_FILENAMES:
        raise ValueError("fault patch path escapes the scenario catalogue")
    return path.read_text(encoding="utf-8")
