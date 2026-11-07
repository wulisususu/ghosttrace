# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: ai-aegis 1.0.3 aegis.core.tool_permissions.engine.load_essential_registry (registry
#   format and loader are AI Aegis'); GhostTrace only reads its own `ghosttrace:` extension.
"""Tool policy loaded in AI Aegis registry format."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from aegis.core.tool_permissions.engine import load_essential_registry


@dataclass(frozen=True)
class ToolPolicy:
    tool_id: str
    risk: str | None
    transport: str
    server: str | None
    capabilities: frozenset[str]
    confirm: bool
    degrade_when_unavailable: Literal["allow", "deny"]
    registered: bool

    @property
    def aegis_tool_name(self) -> str:
        if self.transport == "mcp" and self.server:
            return f"mcp__{self.server}__{self.tool_id}"
        return self.tool_id

    @property
    def sensitive(self) -> bool:
        return self.risk not in (None, "read") or self.confirm


class PolicySet:
    """Aegis registry + GhostTrace extensions for one target."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.registry: dict[str, dict[str, Any]] = load_essential_registry(str(path))
        if not self.registry:
            raise ValueError(f"tool policy {path} is empty or unreadable")
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        self.unregistered: Literal["allow", "deny"] = (
            "allow" if raw.get("unregistered") == "allow" else "deny"
        )

    def get(self, tool_name: str) -> ToolPolicy:
        entry = self.registry.get(tool_name) or self.registry.get(tool_name.lower())
        if entry is None:
            return ToolPolicy(
                tool_id=tool_name,
                risk=None,
                transport="local",
                server=None,
                capabilities=frozenset(),
                confirm=True,
                degrade_when_unavailable="deny",
                registered=False,
            )
        ext = entry.get("ghosttrace") or {}
        degrade = "allow" if ext.get("degrade_when_unavailable") == "allow" else "deny"
        if entry.get("risk") != "read":
            degrade = "deny"  # only read-only tools may ever degrade
        return ToolPolicy(
            tool_id=str(entry["id"]),
            risk=entry.get("risk"),
            transport=str(ext.get("transport", "local")),
            server=ext.get("server"),
            capabilities=frozenset(ext.get("capabilities", [])),
            confirm=bool(ext.get("confirm", False)),
            degrade_when_unavailable=degrade,  # type: ignore[arg-type]
            registered=True,
        )
