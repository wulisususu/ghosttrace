# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/worker.py
#   (periodic Job loop with bounded back-off; staleness / deadline / diagnosis sweeps)
# Changes: GhostTrace sweeps plus a lease-queue consumer for request-driven jobs.
"""GhostTrace worker process: queue consumer + periodic sweeps."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
from dataclasses import dataclass
from typing import Any

from ghosttrace.config import get_settings
from ghosttrace.db.models import Job
from ghosttrace.db.session import session_scope
from ghosttrace.jobs import queue
from ghosttrace.worker import tasks  # noqa: F401 - registers handlers
from ghosttrace.worker.handlers import HANDLERS, PermanentJobError

logger = logging.getLogger(__name__)
WORKER_ID = f"worker:{socket.gethostname()}:{os.getpid()}"


async def run_once(*, owner: str = WORKER_ID) -> dict[str, Any] | None:
    """Claim and execute at most one worker job. Returns a summary or None."""

    settings = get_settings()
    async with session_scope() as session:
        job = await queue.claim(session, executor="worker", owner=owner, lease_seconds=settings.worker_lease_seconds,
                                kinds=list(HANDLERS))
        if job is None:
            return None
        job_id, token, kind = job.id, job.lease_token or "", job.kind
    stop = asyncio.Event()

    async def keep_alive() -> None:
        while not stop.is_set():
            await asyncio.sleep(max(1.0, settings.worker_lease_seconds / 3))
            with contextlib.suppress(Exception):
                async with session_scope() as hb:
                    await queue.heartbeat(hb, job_id, token, lease_seconds=settings.worker_lease_seconds)

    beat = asyncio.create_task(keep_alive())
    try:
        async with session_scope() as session:
            job = await session.get(Job, job_id)
            assert job is not None
            result = await asyncio.wait_for(HANDLERS[kind](session, job), timeout=job.timeout_seconds)
        async with session_scope() as session:
            await queue.complete(session, job_id, token, result)
        return {"job_id": str(job_id), "kind": kind, "status": "succeeded"}
    except PermanentJobError as exc:
        async with session_scope() as session:
            await queue.fail(session, job_id, token, {"code": exc.code, "message": str(exc)}, retryable=False)
        return {"job_id": str(job_id), "kind": kind, "status": "failed", "code": exc.code}
    except Exception as exc:
        logger.exception("job %s (%s) failed", job_id, kind)
        async with session_scope() as session:
            failed = await queue.fail(session, job_id, token, {"code": type(exc).__name__, "message": str(exc)[:500]},
                                      retryable=True)
            status = failed.status
        return {"job_id": str(job_id), "kind": kind, "status": status, "code": type(exc).__name__}
    finally:
        stop.set()
        beat.cancel()


async def drain(max_jobs: int = 50) -> list[dict[str, Any]]:
    """Run queued worker jobs until none are left (used by CLI and tests)."""

    out: list[dict[str, Any]] = []
    for _ in range(max_jobs):
        summary = await run_once()
        if summary is None:
            break
        out.append(summary)
    return out


@dataclass
class Periodic:
    name: str
    interval: float


async def _sweeps() -> None:
    from ghosttrace.worker import sweeps

    await sweeps.run_all()


async def run_forever() -> None:  # pragma: no cover - process loop
    settings = get_settings()
    last_sweep = 0.0
    loop = asyncio.get_running_loop()
    while True:
        try:
            summary = await run_once()
            if loop.time() - last_sweep > 10:
                await _sweeps()
                last_sweep = loop.time()
            if summary is None:
                await asyncio.sleep(settings.worker_poll_seconds)
        except Exception:
            logger.exception("worker loop error")
            await asyncio.sleep(min(30.0, settings.worker_poll_seconds * 5))


def main() -> None:  # pragma: no cover
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_forever())
