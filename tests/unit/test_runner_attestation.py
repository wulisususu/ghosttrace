# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Signed evidence manifests (ADR-0015): every binding is checked, nothing is trusted by default."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ghosttrace.jobs.queue import payload_digest as queue_payload_digest
from ghosttrace.runner import attestation as a

pytestmark = [pytest.mark.security]

PAYLOAD = {"services": ["order-api"], "nested": {"b": 2, "a": [1, "x"]}}
RESULT = {"execution_mode": "real", "status": "succeeded", "lab": {"health": "healthy"}}
ART = {"kind": "health_log", "name": "h.json", "sha256": "ab" * 32}


@pytest.fixture()
def key(tmp_path: Path) -> a.Ed25519PrivateKey:
    return a.load_or_create_identity(tmp_path / "node.pem")


def expected(key: a.Ed25519PrivateKey, **overrides: object) -> a.Expected:
    base = dict(runner_id="r-1", key_fingerprint=a.fingerprint(key), public_key=a.public_key_text(key), job_id="j-1",
                job_kind="lab.health_check", attempt=1, target_id="t-1", payload_digest=a.payload_digest(PAYLOAD),
                lease_token="lease-token-1234", result_digest=a.result_digest(RESULT),
                started_at=datetime.now(UTC) - timedelta(minutes=1), artifacts={ART["sha256"]: ("art-1", "health_log")})
    base.update(overrides)
    return a.Expected(**base)  # type: ignore[arg-type]


def signed(key: a.Ed25519PrivateKey, **overrides: object) -> dict:  # type: ignore[type-arg]
    fields = dict(runner_id="r-1", runner_name="lab-1", key_fingerprint=a.fingerprint(key), job_id="j-1",
                  job_kind="lab.health_check", attempt=1, target_id="t-1", payload=PAYLOAD, lease_token="lease-token-1234",
                  result_json=RESULT, artifacts=[ART], host={"docker": {"ID": "D"}}, runner_version="t")
    fields.update(overrides)
    return a.sign_manifest(key, a.build_manifest(**fields))  # type: ignore[arg-type]


def test_payload_digest_matches_the_queue() -> None:
    assert a.payload_digest(PAYLOAD) == queue_payload_digest(PAYLOAD)


def test_valid_manifest_verifies_and_binds_artifacts(key: a.Ed25519PrivateKey) -> None:
    record, problems = a.verify_attestation(signed(key), expected(key))
    assert problems == [] and record["status"] == "verified" and record["artifact_ids"] == ["art-1"]
    assert "no hardware attestation" in record["basis"]


@pytest.mark.parametrize("field, value, problem", [
    ("job_id", "j-2", "job_id"),
    ("attempt", 2, "attempt"),
    ("target_id", "t-2", "target_id"),
    ("job_kind", "verify.run", "job_kind"),
    ("payload", {"services": ["order-mcp"]}, "payload_digest"),
    ("lease_token", "someone-elses-lease", "lease_digest"),
    ("result_json", {**RESULT, "status": "failed"}, "result_digest"),
    ("runner_id", "r-2", "runner_id"),
    ("artifacts", [{**ART, "sha256": "cd" * 32}], "never uploaded"),
    ("issued_at", datetime.now(UTC) + timedelta(hours=1), "issued_at"),
])
def test_every_binding_is_checked(key: a.Ed25519PrivateKey, field: str, value: object, problem: str) -> None:
    _, problems = a.verify_attestation(signed(key, **{field: value}), expected(key))
    assert any(problem in p for p in problems), problems


def test_tampering_after_signing_and_foreign_keys_are_detected(key: a.Ed25519PrivateKey, tmp_path: Path) -> None:
    att = signed(key)
    att["manifest"]["host"] = {"docker": {"ID": "other-host"}}
    _, problems = a.verify_attestation(att, expected(key))
    assert any("signature" in p for p in problems)
    other = a.load_or_create_identity(tmp_path / "other.pem")
    _, problems = a.verify_attestation(signed(other, key_fingerprint=a.fingerprint(key)), expected(key))
    assert any("signature" in p for p in problems)
    _, problems = a.verify_attestation(None, expected(key))
    assert problems and problems[0].startswith("attestation must be")


def test_enrollment_signature_is_bound_to_runner_and_nonce(key: a.Ed25519PrivateKey) -> None:
    sig = a.sign_enrollment(key, "r-1", "nonce-123456789012")
    pub = a.public_key_text(key)
    assert a.verify_enrollment(pub, "r-1", "nonce-123456789012", sig)
    assert not a.verify_enrollment(pub, "r-2", "nonce-123456789012", sig)
    assert not a.verify_enrollment(pub, "r-1", "nonce-other-000000", sig)


def test_public_keys_parse_from_pem_and_base64(key: a.Ed25519PrivateKey) -> None:
    from cryptography.hazmat.primitives import serialization

    pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    assert a.fingerprint(pem) == a.fingerprint(a.public_key_text(key)) == a.fingerprint(key)
    for bad in ("A" * 44, "not base64!", "-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----"):
        with pytest.raises(a.AttestationError):
            a.public_key_from_text(bad)


def test_identity_file_is_created_once_and_private(tmp_path: Path) -> None:
    path = tmp_path / "id" / "node.pem"
    first = a.load_or_create_identity(path)
    assert a.fingerprint(a.load_or_create_identity(path)) == a.fingerprint(first)  # never regenerated
    if os.name == "posix":
        assert (path.stat().st_mode & 0o777) == 0o600
