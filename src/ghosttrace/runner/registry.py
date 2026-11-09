# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Runner registration and credentials (ADR-0007, ADR-0015).

A runner exchanges the operator-provided registration secret for a scoped
credential ``gtr_<runner-uuid>_<secret>``. Only the SHA-256 of the credential is
stored; credentials expire and can be revoked. Runner principals can call only
runner endpoints (claim / heartbeat / complete / artifacts) for jobs leased to
them.

ADR-0015 (P1-05): the registration secret alone no longer defines a runner. A real
(docker) runner must first be provisioned by an admin — name, executor kind,
capabilities, an explicit target list and the pinned public half of the node key
generated on the lab host — and then enrolls by signing a single-use challenge
with that key. Its capabilities and targets always come from the admin record.
Only simulated runners may register themselves, and only when
``RUNNER_ALLOW_SIMULATED_SELF_REGISTRATION`` is enabled.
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
from ghosttrace.runner import attestation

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


class ProvisioningError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _check_secret(registration_secret: str) -> None:
    configured = get_settings().runner_registration_secret
    if configured is None or not hmac.compare_digest(
        registration_secret.encode(), configured.get_secret_value().encode()
    ):
        raise RegistrationError("invalid registration secret")


def _check_capabilities(capabilities: list[str], executor_kind: str) -> list[str]:
    unknown = set(capabilities) - ALLOWED_CAPABILITIES
    if unknown:
        raise ValueError(f"unknown capabilities: {sorted(unknown)}")
    caps = set(capabilities)
    if executor_kind == "simulated":
        if "docker" in caps:
            raise ValueError("a simulated runner cannot hold the docker capability")
        caps.add("simulated")
    elif "simulated" in caps or "docker" not in caps:
        raise ValueError("a docker runner needs the docker capability and cannot be simulated")
    return sorted(caps)


async def provision_runner(
    session: AsyncSession,
    *,
    name: str,
    executor_kind: str,
    capabilities: list[str],
    allowed_targets: list[str],
    public_key: str | None,
    actor_id: str,
    labels: dict[str, Any] | None = None,
    max_concurrency: int = 1,
) -> Runner:
    """Admin pre-registration (ADR-0015): the trusted record a runner may later enroll into.

    A docker runner must name the targets it may serve and pin the public half of the node key
    generated on its host. Its capabilities, targets and executor kind are fixed here; the
    runner's own registration request cannot widen them.
    """

    try:
        caps = _check_capabilities(capabilities, executor_kind)
    except ValueError as exc:
        raise ProvisioningError("invalid_capabilities", str(exc)) from exc
    key_text = fp = None
    if public_key:
        try:
            key = attestation.public_key_from_text(public_key)
        except attestation.AttestationError as exc:
            raise ProvisioningError("invalid_public_key", str(exc)) from exc
        key_text, fp = attestation.public_key_text(key), attestation.fingerprint(key)
    if executor_kind == "docker":
        if fp is None:
            raise ProvisioningError("public_key_required", "a docker runner must pin its Ed25519 node public key")
        if not allowed_targets:
            raise ProvisioningError("targets_required", "a docker runner must be limited to explicit target ids")
    existing = (await session.execute(select(Runner).where(Runner.name == name))).scalar_one_or_none()
    if existing is not None:
        raise ProvisioningError("runner_exists", "a runner with this name exists; revoke it and use a new name", 409)
    if fp is not None and (await session.execute(select(Runner).where(Runner.key_fingerprint == fp,
                                                                     Runner.status != "revoked"))).first():
        raise ProvisioningError("key_in_use", "this node key is already pinned to another runner", 409)
    now = datetime.now(UTC)
    runner = Runner(
        id=uuid.uuid4(), name=name, status="offline", capabilities=caps, labels=labels or {},
        allowed_targets=sorted(set(allowed_targets)), version="provisioned", executor_kind=executor_kind,
        max_concurrency=max(1, min(8, max_concurrency)),
        credential_hash=_digest(secrets.token_urlsafe(32)), credential_expires_at=now,  # no usable credential yet
        registered_at=now, provisioned_by=actor_id, public_key=key_text, key_fingerprint=fp,
    )
    session.add(runner)
    await session.flush()
    return runner


async def issue_enroll_nonce(session: AsyncSession, *, registration_secret: str, name: str) -> tuple[Runner, str, datetime]:
    """Single-use challenge the runner signs with its node key to enroll."""

    _check_secret(registration_secret)
    runner = (await session.execute(select(Runner).where(Runner.name == name))).scalar_one_or_none()
    if runner is None or runner.status == "revoked" or not runner.provisioned_by or not runner.public_key:
        raise RegistrationError("no provisioned runner with a node key under this name")
    nonce = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(seconds=get_settings().runner_enroll_nonce_ttl_seconds)
    runner.enroll_nonce_hash, runner.enroll_nonce_expires_at = _digest(nonce), expires
    await session.flush()
    return runner, nonce, expires


def _consume_nonce(runner: Runner, nonce: str | None, signature: str | None) -> None:
    if not nonce or not signature:
        raise RegistrationError("this runner enrolls with a signed challenge (nonce + signature)")
    expected, expires = runner.enroll_nonce_hash, runner.enroll_nonce_expires_at
    runner.enroll_nonce_hash = runner.enroll_nonce_expires_at = None  # single use, even when it fails
    if expected is None or expires is None or expires <= datetime.now(UTC) \
            or not hmac.compare_digest(expected, _digest(nonce)):
        raise RegistrationError("enrollment challenge is unknown, used or expired")
    assert runner.public_key is not None
    if not attestation.verify_enrollment(runner.public_key, str(runner.id), nonce, signature):
        raise RegistrationError("enrollment signature does not verify with the pinned node key")


def _issue_credential(runner: Runner, now: datetime) -> str:
    token = f"gtr_{runner.id.hex}_{secrets.token_urlsafe(32)}"
    runner.credential_hash = _digest(token)  # rotating invalidates the previous credential
    runner.credential_expires_at = now + timedelta(seconds=get_settings().runner_credential_ttl_seconds)
    runner.status = "online"
    runner.last_heartbeat_at = now
    return token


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
    nonce: str | None = None,
    signature: str | None = None,
) -> tuple[Runner, str]:
    settings = get_settings()
    _check_secret(registration_secret)
    existing = (await session.execute(select(Runner).where(Runner.name == name))).scalar_one_or_none()
    now = datetime.now(UTC)
    if existing is not None and existing.provisioned_by:
        if existing.status == "revoked":
            raise RegistrationError("runner was revoked; provision a new runner")
        if executor_kind != existing.executor_kind:
            raise RegistrationError(f"runner is provisioned as {existing.executor_kind}, not {executor_kind}")
        if existing.public_key:
            _consume_nonce(existing, nonce, signature)
        # Capabilities, targets, labels and concurrency stay exactly as the admin provisioned them.
        existing.version = version
        token = _issue_credential(existing, now)
        await session.flush()
        return existing, token
    if executor_kind != "simulated":
        raise RegistrationError("real runners must be provisioned by an admin with a pinned node key (ADR-0015)")
    if not settings.runner_allow_simulated_self_registration:
        raise RegistrationError("runner self-registration is disabled; an admin must provision this runner")
    capabilities = _check_capabilities(capabilities, executor_kind)
    runner_id = existing.id if existing else uuid.uuid4()
    token = f"gtr_{runner_id.hex}_{secrets.token_urlsafe(32)}"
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
