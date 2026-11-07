# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: LayerTrace@2c50073 workloads/demo_agent/events.py (vendored) for Docker identity.
"""Local workload identity (full container id when running in Docker)."""

from __future__ import annotations

from ghosttrace._vendor.layertrace.workloads.demo_agent.events import (
    local_container_id,
    parse_local_container_id,
)

__all__ = ["local_container_id", "parse_local_container_id"]
