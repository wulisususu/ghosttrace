# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Registers the default adapters on a ``Container`` (extended per milestone)."""

from __future__ import annotations

from ghosttrace.wiring import Container


def configure(container: Container) -> None:
    # Runner result hooks register on import.
    import ghosttrace.approval.service  # noqa: F401
    import ghosttrace.lab.experiments  # noqa: F401
    import ghosttrace.reproduction.service  # noqa: F401
    import ghosttrace.verification.service  # noqa: F401
    from ghosttrace.incidents.detection import incident_post_processor
    from ghosttrace.incidents.loops import loop_post_processor

    container.ingestion.post_processors.append(loop_post_processor)  # derived facts first
    container.ingestion.post_processors.append(incident_post_processor)
