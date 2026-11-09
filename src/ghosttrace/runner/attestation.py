# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Runner node identity and signed evidence manifests (ADR-0015, review finding P1-05).

A real (Docker) runner owns an Ed25519 key pair generated on its host; the private key never
leaves that host and the control plane only stores the public key an admin pinned when the
runner was provisioned. The key is used twice:

* **enrollment** — exchanging the registration secret for a credential also requires a
  signature over a single-use control-plane nonce, so the secret alone no longer creates or
  takes over a real runner;
* **results** — every real result carries a signed manifest binding the runner, the job, the
  lease, the job parameters (payload digest), the exact result document (result digest), the
  artifacts uploaded for it (SHA-256 of the bytes sent) and the host facts the runner reports.

What this proves: the result was produced by the holder of the pinned node key, for this job
and lease, and nothing in it or its artifacts was changed afterwards. What it does NOT prove:
that the host really executed what it reports — a compromised runner host can sign false
results. There is no hardware attestation (TPM/SEV/Nitro) here; host facts are signed
self-reports. ``execution_mode="real"`` alone is never treated as evidence.

This module has no database imports: the runner agent uses it on the lab host.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

SCHEMA = "ghosttrace.runner-attestation/1"
_MANIFEST_CONTEXT = b"ghosttrace-runner-attestation/1\n"
_ENROLL_CONTEXT = b"ghosttrace-runner-enroll/1\n"
MAX_CLOCK_SKEW = timedelta(minutes=5)
STATUS_VERIFIED = "verified"


class AttestationError(ValueError):
    pass


# ---------------------------------------------------------------- digests


def canonical(value: Any) -> bytes:
    """Deterministic JSON bytes (sorted keys, no whitespace) used for every signed document."""

    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def payload_digest(payload: dict[str, Any]) -> str:
    """Same digest as ``ghosttrace.jobs.queue.payload_digest`` (kept import-free for the runner)."""

    return "sha256:" + hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def result_digest(result_json: dict[str, Any]) -> str:
    return "sha256:" + sha256_hex(canonical(result_json))


def lease_digest(lease_token: str) -> str:
    return "sha256:" + sha256_hex(lease_token.encode())


# ---------------------------------------------------------------- keys


def public_key_from_text(text: str) -> Ed25519PublicKey:
    """Accept a PEM ``PUBLIC KEY`` block or the base64 of the raw 32-byte Ed25519 key."""

    value = text.strip()
    try:
        if value.startswith("-----BEGIN"):
            key = serialization.load_pem_public_key(value.encode())
        else:
            raw = base64.b64decode(value, validate=True)
            if len(raw) != 32:
                raise AttestationError("an Ed25519 public key is 32 bytes")
            key = Ed25519PublicKey.from_public_bytes(raw)
    except (ValueError, binascii.Error, TypeError) as exc:
        raise AttestationError(f"invalid Ed25519 public key: {exc}") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise AttestationError("node keys must be Ed25519")
    return key


def _raw(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def public_key_text(key: Ed25519PublicKey | Ed25519PrivateKey) -> str:
    pub = key.public_key() if isinstance(key, Ed25519PrivateKey) else key
    return base64.b64encode(_raw(pub)).decode()


def fingerprint(key: Ed25519PublicKey | Ed25519PrivateKey | str) -> str:
    pub = public_key_from_text(key) if isinstance(key, str) else key
    if isinstance(pub, Ed25519PrivateKey):
        pub = pub.public_key()
    return "ed25519:" + sha256_hex(_raw(pub))


def load_or_create_identity(path: Path) -> Ed25519PrivateKey:
    """Load the runner's node key, creating it (mode 0600, never overwritten) on first start."""

    if path.exists():
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise AttestationError(f"{path} is not an Ed25519 private key")
        return key
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(pem)
    return key


def _sign(key: Ed25519PrivateKey, message: bytes) -> str:
    return base64.b64encode(key.sign(message)).decode()


def _verify(key: Ed25519PublicKey, message: bytes, signature: str) -> bool:
    try:
        key.verify(base64.b64decode(signature, validate=True), message)
    except (InvalidSignature, ValueError, binascii.Error, TypeError):
        return False
    return True


# ---------------------------------------------------------------- enrollment


def enrollment_message(runner_id: str, nonce: str) -> bytes:
    return _ENROLL_CONTEXT + canonical({"runner_id": runner_id, "nonce": nonce})


def sign_enrollment(key: Ed25519PrivateKey, runner_id: str, nonce: str) -> str:
    return _sign(key, enrollment_message(runner_id, nonce))


def verify_enrollment(public_key: str, runner_id: str, nonce: str, signature: str) -> bool:
    return _verify(public_key_from_text(public_key), enrollment_message(runner_id, nonce), signature)


# ---------------------------------------------------------------- result manifests


def build_manifest(*, runner_id: str, runner_name: str, key_fingerprint: str, job_id: str, job_kind: str,
                   attempt: int, target_id: str | None, payload: dict[str, Any], lease_token: str,
                   result_json: dict[str, Any], artifacts: list[dict[str, str]], host: dict[str, Any],
                   runner_version: str, issued_at: datetime | None = None) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "runner_id": runner_id,
        "runner_name": runner_name,
        "key_fingerprint": key_fingerprint,
        "job_id": job_id,
        "job_kind": job_kind,
        "attempt": int(attempt),
        "target_id": target_id,
        "payload_digest": payload_digest(payload),
        "lease_digest": lease_digest(lease_token),
        "result_digest": result_digest(result_json),
        "artifacts": sorted(({"kind": a["kind"], "name": a["name"], "sha256": a["sha256"]} for a in artifacts),
                            key=lambda a: (a["sha256"], a["kind"], a["name"])),
        "host": host,
        "runner_version": runner_version,
        "issued_at": (issued_at or datetime.now(UTC)).isoformat(),
    }


def sign_manifest(key: Ed25519PrivateKey, manifest: dict[str, Any]) -> dict[str, Any]:
    return {"manifest": manifest, "signature": _sign(key, _MANIFEST_CONTEXT + canonical(manifest))}


@dataclass(frozen=True)
class Expected:
    """What the control plane knows independently of the runner's report."""

    runner_id: str
    key_fingerprint: str
    public_key: str
    job_id: str
    job_kind: str
    attempt: int
    target_id: str | None
    payload_digest: str
    lease_token: str
    result_digest: str
    started_at: datetime | None
    # received artifact SHA-256 (of the bytes the runner sent) -> (artifact id, kind)
    artifacts: dict[str, tuple[str, str]] = field(default_factory=dict)


def verify_attestation(attestation: Any, expected: Expected, *, now: datetime | None = None) -> tuple[dict[str, Any], list[str]]:
    """Return (stored attestation record, problems). Any problem means the result is not attested."""

    now = now or datetime.now(UTC)
    if not isinstance(attestation, dict) or not isinstance(attestation.get("manifest"), dict) \
            or not isinstance(attestation.get("signature"), str):
        return {}, ["attestation must be {manifest: object, signature: base64}"]
    manifest: dict[str, Any] = attestation["manifest"]
    signature: str = attestation["signature"]
    problems: list[str] = []
    try:
        key = public_key_from_text(expected.public_key)
    except AttestationError as exc:
        return {}, [f"pinned node key unusable: {exc}"]
    if fingerprint(key) != expected.key_fingerprint:
        problems.append("pinned node key does not match its recorded fingerprint")
    if not _verify(key, _MANIFEST_CONTEXT + canonical(manifest), signature):
        problems.append("signature does not verify with the runner's pinned node key")
    checks = {
        "schema": SCHEMA, "runner_id": expected.runner_id, "key_fingerprint": expected.key_fingerprint,
        "job_id": expected.job_id, "job_kind": expected.job_kind, "attempt": expected.attempt,
        "target_id": expected.target_id, "payload_digest": expected.payload_digest,
        "lease_digest": lease_digest(expected.lease_token), "result_digest": expected.result_digest,
    }
    for name, value in checks.items():
        if manifest.get(name) != value:
            problems.append(f"manifest {name} does not match the job")
    try:
        issued = datetime.fromisoformat(str(manifest.get("issued_at")))
        if issued.tzinfo is None:
            raise ValueError("naive timestamp")
        earliest = (expected.started_at or now) - MAX_CLOCK_SKEW
        if not earliest <= issued <= now + MAX_CLOCK_SKEW:
            problems.append("manifest issued_at is outside the lease window")
    except ValueError:
        problems.append("manifest issued_at is not an ISO-8601 timestamp with a timezone")
    artifacts = manifest.get("artifacts")
    attested_ids: list[str] = []
    if not isinstance(artifacts, list):
        problems.append("manifest artifacts must be a list")
    else:
        for item in artifacts:
            sha = item.get("sha256") if isinstance(item, dict) else None
            known = expected.artifacts.get(str(sha))
            if known is None or known[1] != item.get("kind"):
                problems.append(f"manifest lists an artifact the runner never uploaded for this job ({str(sha)[:12]})")
            else:
                attested_ids.append(known[0])
    if not isinstance(manifest.get("host"), dict):
        problems.append("manifest host facts must be an object")
    record = {
        "status": STATUS_VERIFIED if not problems else "rejected",
        "schema": SCHEMA,
        "key_fingerprint": expected.key_fingerprint,
        "manifest_digest": "sha256:" + sha256_hex(canonical(manifest)),
        "manifest": manifest,
        "signature": signature,
        "artifact_ids": attested_ids,
        "verified_at": now.isoformat(),
        "basis": "signed self-report by the pinned node key (no hardware attestation)",
    }
    return record, problems


def is_attested(job: Any) -> bool:
    """True only when the control plane verified this job's signed manifest (ADR-0015)."""

    record = getattr(job, "attestation", None)
    return isinstance(record, dict) and record.get("status") == STATUS_VERIFIED
