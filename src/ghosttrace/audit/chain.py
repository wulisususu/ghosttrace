# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: ai-aegis 1.0.3 aegis/app/database/repositories/custom_tools.py
#   (_compute_audit_row_hash, serialized read-tail → compute → insert, verify_audit_chain)
# Copyright 2026 Aegis (derived from SecureVector AI Threat Monitor). Modifications Copyright (c)
#   2026 GhostTrace contributors.
# Changes: generic audit fields (actor/action/entity/decision/details) instead of tool-call
#   columns; PostgreSQL transaction-scoped advisory lock (and a process lock for SQLite)
#   instead of aiosqlite + asyncio lock; canonical JSON for details.
"""Append-only, SHA-256 hash-chained audit log (PRD FR-11, §11.5).

Like AI Aegis, each row stores ``(seq, prev_hash, row_hash)`` and the verifier
recomputes every hash. Integrity only covers rows that still exist; the hash
is unkeyed, so it proves tamper-evidence against accidental or partial edits,
not against an attacker who can rewrite the whole table (documented in
docs/limitations.md).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.db.models import AuditEvent

GENESIS_HASH = "GENESIS"  # same sentinel as AI Aegis _AUDIT_GENESIS_HASH
_ADVISORY_LOCK_KEY = 0x47_68_6F_73  # "Ghos"
_PROCESS_LOCK = asyncio.Lock()


def compute_row_hash(
    *, prev_hash: str, seq: int, actor_id: str, action: str, entity_type: str, entity_id: str,
    decision: str | None, details: dict[str, Any], created_at: str,
) -> str:
    """Newline-joined canonical serialization in a fixed order (AI Aegis scheme)."""

    canonical = "\n".join([
        prev_hash, str(seq), actor_id, action, entity_type, entity_id, decision or "",
        json.dumps(details, sort_keys=True, separators=(",", ":"), default=str), created_at,
    ])
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def append(
    session: AsyncSession, *, actor_id: str, action: str, entity_type: str, entity_id: str | uuid.UUID,
    decision: str | None = None, details: dict[str, Any] | None = None,
) -> AuditEvent:
    details = details or {}
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _ADVISORY_LOCK_KEY})
        return await _append_locked(session, actor_id, action, entity_type, str(entity_id), decision, details)
    async with _PROCESS_LOCK:
        return await _append_locked(session, actor_id, action, entity_type, str(entity_id), decision, details)


async def _append_locked(session: AsyncSession, actor_id: str, action: str, entity_type: str,
                         entity_id: str, decision: str | None, details: dict[str, Any]) -> AuditEvent:
    tail = (await session.execute(select(AuditEvent.seq, AuditEvent.row_hash)
                                  .order_by(AuditEvent.seq.desc()).limit(1))).first()
    seq = 1 if tail is None else int(tail[0]) + 1
    prev = GENESIS_HASH if tail is None else str(tail[1])
    created = datetime.now(UTC)
    created_iso = created.isoformat()
    row = AuditEvent(
        seq=seq, actor_id=actor_id, action=action, entity_type=entity_type, entity_id=entity_id,
        decision=decision, details=details, created_at=created, prev_hash=prev,
        row_hash=compute_row_hash(prev_hash=prev, seq=seq, actor_id=actor_id, action=action,
                                  entity_type=entity_type, entity_id=entity_id, decision=decision,
                                  details=details, created_at=created_iso),
    )
    session.add(row)
    await session.flush()
    return row


async def verify(session: AsyncSession) -> dict[str, Any]:
    rows = (await session.execute(select(AuditEvent).order_by(AuditEvent.seq.asc()))).scalars().all()
    now = datetime.now(UTC).isoformat()
    if not rows:
        return {"ok": True, "total": 0, "chain_origin_seq": None, "tampered_at": None, "reason": None,
                "last_verified_at": now}
    origin = rows[0].seq
    if origin == 1 and rows[0].prev_hash != GENESIS_HASH:
        return {"ok": False, "total": len(rows), "chain_origin_seq": origin, "tampered_at": 1,
                "reason": "first row does not link to genesis", "last_verified_at": now}
    previous_hash = rows[0].prev_hash
    expected_seq = origin
    for row in rows:
        if row.seq != expected_seq:
            return {"ok": False, "total": len(rows), "chain_origin_seq": origin, "tampered_at": row.seq,
                    "reason": f"sequence gap before seq {row.seq}", "last_verified_at": now}
        if row.prev_hash != previous_hash:
            return {"ok": False, "total": len(rows), "chain_origin_seq": origin, "tampered_at": row.seq,
                    "reason": "prev_hash does not match previous row", "last_verified_at": now}
        recomputed = compute_row_hash(
            prev_hash=row.prev_hash, seq=row.seq, actor_id=row.actor_id, action=row.action,
            entity_type=row.entity_type, entity_id=row.entity_id, decision=row.decision,
            details=row.details or {}, created_at=row.created_at.isoformat(),
        )
        if recomputed != row.row_hash:
            return {"ok": False, "total": len(rows), "chain_origin_seq": origin, "tampered_at": row.seq,
                    "reason": "row_hash mismatch (row content changed)", "last_verified_at": now}
        previous_hash = row.row_hash
        expected_seq += 1
    return {"ok": True, "total": len(rows), "chain_origin_seq": origin, "tampered_at": None,
            "reason": None, "last_verified_at": now,
            "scope": "integrity of surviving rows; unkeyed SHA-256 (see docs/limitations.md)"}
