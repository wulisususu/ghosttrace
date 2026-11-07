# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Runner registration and credentials (ADR-0007).

A runner exchanges the operator-provided registration secret for a scoped
credential ``gtr_<runner-uuid>_<secret>``. Only the SHA-256 of the credential is
stored; credentials expire and can be revoked. Runner principals can call only
runner endpoints (claim / heartbeat / complete / artifacts) for jobs leased to
them.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.config import get_settings
from ghosttrace.db.models import Runner
from ghosttrace.db.session import get_sessionmaker

ALLOWED_CAPABILITIES = frozenset(
    {
        "docker",
        "lab.inject_fault",
        "lab.restore_fault",
        "lab.health_check",
        "lab.apply_patch",
        "repro.run",
        "verify.run",
        "simulated",
    }
)


class RegistrationError(PermissionError):
    pass


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def register_runner(
    session: AsyncSession,
    *,
    registration_secret: str,
    name: str,
    capabilities: list[str],
    executor_kind: str,
    version: str,
    labels: dict[str, Any] | None = None,
    allowed_targets: list[str] | None = None,
    max_concurrency: int = 1,
) -> tuple[Runner, str]:
    settings = get_settings()
    configured = settings.runner_registration_secret
    if configured is None or not hmac.compare_digest(
        registration_secret.encode(), configured.get_secret_value().encode()
    ):
        raise RegistrationError("invalid registration secret")
    unknown = set(capabilities) - ALLOWED_CAPABILITIES
    if unknown:
        raise ValueError(f"unknown capabilities: {sorted(unknown)}")
    if executor_kind == "simulated" and "simulated" not in capabilities:
        capabilities = [*capabilities, "simulated"]
    existing = (await session.execute(select(Runner).where(Runner.name == name))).scalar_one_or_none()
    runner_id = existing.id if existing else uuid.uuid4()
    token = f"gtr_{runner_id.hex}_{secrets.token_urlsafe(32)}"
    now = datetime.now(UTC)
    if existing is None:
        runner = Runner(
            id=runner_id, name=name, status="online", capabilities=sorted(set(capabilities)),
            labels=labels or {}, allowed_targets=allowed_targets or [], version=version,
            executor_kind=executor_kind, max_concurrency=max(1, min(8, max_concurrency)),
            credential_hash=_digest(token),
            credential_expires_at=now + timedelta(seconds=settings.runner_credential_ttl_seconds),
            registered_at=now, last_heartbeat_at=now,
        )
        session.add(runner)
    else:
        if existing.status == "revoked":
            raise RegistrationError("runner was revoked; register under a new name")
        runner = existing
        runner.capabilities = sorted(set(capabilities))
        runner.labels = labels or {}
        runner.allowed_targets = allowed_targets or []
        runner.version = version
        runner.executor_kind = executor_kind
        runner.max_concurrency = max(1, min(8, max_concurrency))
        runner.credential_hash = _digest(token)  # rotating invalidates the previous credential
        runner.credential_expires_at = now + timedelta(seconds=settings.runner_credential_ttl_seconds)
        runner.status = "online"
        runner.last_heartbeat_at = now
    await session.flush()
    return runner, token


def parse_runner_token(token: str) -> uuid.UUID | None:
    if not token.startswith("gtr_"):
        return None
    parts = token.split("_", 2)
    if len(parts) != 3:
        return None
    try:
        return uuid.UUID(hex=parts[1])
    except ValueError:
        return None


async def resolve_runner(session: AsyncSession, token: str) -> Runner | None:
    runner_id = parse_runner_token(token)
    if runner_id is None:
        return None
    runner = await session.get(Runner, runner_id)
    if runner is None or runner.status == "revoked":
        return None
    if not hmac.compare_digest(runner.credential_hash, _digest(token)):
        return None
    if runner.credential_expires_at <= datetime.now(UTC):
        return None
    return runner


async def authenticate_runner_token(token: str):  # type: ignore[no-untyped-def]
    from ghosttrace.api.auth import Principal

    async with get_sessionmaker()() as session:
        runner = await resolve_runner(session, token)
        if runner is None:
            return None
        return Principal(actor_id=f"runner:{runner.name}", roles=frozenset({"runner"}), kind="runner",
                         runner_id=str(runner.id), via="runner-credential")


async def revoke_runner(session: AsyncSession, runner_id: uuid.UUID) -> Runner:
    runner = await session.get(Runner, runner_id)
    if runner is None:
        raise KeyError(str(runner_id))
    runner.status = "revoked"
    runner.revoked_at = datetime.now(UTC)
    await session.flush()
    return runner
