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
    """Claim and execute at most one worker job. Returns a summary or None.

    The handler's writes and the job completion commit in one transaction, so a job whose lease
    moved to another worker commits nothing here (spec job-recovery-hardening). The heartbeat
    cancels the handler when a cancel is requested or the lease is lost; a cancelled, timed-out
    or failed handler is rolled back by ``session_scope``. Model usage is recorded in its own
    transaction (``rca/llm.py``) and survives.
    """

    settings = get_settings()
    async with session_scope() as session:
        job = await queue.claim(session, executor="worker", owner=owner, lease_seconds=settings.worker_lease_seconds,
                                kinds=list(HANDLERS))
        if job is None:
            return None
        job_id, token, kind, timeout = job.id, job.lease_token or "", job.kind, job.timeout_seconds
    summary: dict[str, Any] = {"job_id": str(job_id), "kind": kind}
    interrupt: list[str] = []

    async def execute() -> None:
        async with session_scope() as session:
            claimed = await session.get(Job, job_id)
            assert claimed is not None
            result = await HANDLERS[kind](session, claimed)
            await queue.complete(session, job_id, token, result)

    work = asyncio.create_task(execute())

    async def keep_alive() -> None:
        while not work.done():
            await asyncio.sleep(max(1.0, settings.worker_lease_seconds / 3))
            try:
                async with session_scope() as hb:
                    cancel = await queue.heartbeat(hb, job_id, token, lease_seconds=settings.worker_lease_seconds)
            except queue.LeaseLost:
                interrupt.append("lease_lost")
                work.cancel()
                return
            except Exception:  # a database blip: try again on the next beat
                logger.warning("heartbeat for job %s failed", job_id, exc_info=True)
                continue
            if cancel:
                interrupt.append("cancelled")
                work.cancel()
                return

    async def transition(status: str, fn: Any) -> dict[str, Any]:
        try:
            async with session_scope() as session:
                job = await fn(session)
                return {**summary, "status": job.status if job is not None else status}
        except queue.LeaseLost:
            # Not ours any more. If the handler finished just before the interrupt took effect, keep
            # reporting the job's true terminal status rather than a guess.
            async with session_scope() as session:
                current = await session.get(Job, job_id)
            final = current.status if current is not None and queue.is_terminal(current) else "lease_lost"
            return {**summary, "status": final}

    beat = asyncio.create_task(keep_alive())
    try:
        await asyncio.wait_for(asyncio.shield(work), timeout=timeout)
        return {**summary, "status": "succeeded"}
    except queue.LeaseLost:
        return {**summary, "status": "lease_lost"}  # completion found another owner; nothing committed
    except asyncio.CancelledError:
        if not interrupt or not work.cancelled():
            raise  # run_once itself was cancelled (shutdown): the lease will expire
        if interrupt[0] == "lease_lost":
            return {**summary, "status": "lease_lost"}
        return await transition("cancelled", lambda s: queue.acknowledge_cancel(s, job_id, token))
    except PermanentJobError as exc:
        error = {"code": exc.code, "message": str(exc)}
        return {**await transition("failed", lambda s: queue.fail(s, job_id, token, error, retryable=False)),
                "code": exc.code}
    except Exception as exc:
        if isinstance(exc, TimeoutError):
            await _settle(work)
        logger.exception("job %s (%s) failed", job_id, kind)
        error = {"code": type(exc).__name__, "message": str(exc)[:500]}
        return {**await transition("failed", lambda s: queue.fail(s, job_id, token, error, retryable=True)),
                "code": type(exc).__name__}
    finally:
        if not work.done():
            await _settle(work)
        beat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beat


async def _settle(task: asyncio.Task[Any]) -> None:
    """Cancel a handler task and wait until its transaction has rolled back."""

    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await task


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
