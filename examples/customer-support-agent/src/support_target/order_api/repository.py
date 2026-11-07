# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Order data access for the Order API.

``build_order_view`` is the fault site of GT-F001: the lab fault replaces the
``tracking_status`` key with a non-existent ``shipping_status`` key, producing
a real ``KeyError`` (HTTP 500) on order lookup. GhostTrace must locate and
repair it from evidence — the fault description is never given to the RCA.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import RowMapping, select
from sqlalchemy.ext.asyncio import AsyncSession

from support_target.order_api.db import (
    Customer,
    Order,
    OrderNote,
    RefundIntent,
    RefundRequest,
    Shipment,
)

REFUNDABLE_STATUSES = {"shipped", "delivered"}


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


class Conflict(Exception):
    pass


async def customer_by_key(session: AsyncSession, key: str) -> Customer | None:
    return (
        await session.execute(select(Customer).where(Customer.demo_identity_key == key))
    ).scalar_one_or_none()


async def _order_row(session: AsyncSession, order_id: int) -> RowMapping | None:
    stmt = (
        select(
            Order.id,
            Order.customer_id,
            Order.status,
            Order.total_amount,
            Order.currency,
            Order.updated_at,
            Shipment.tracking_status,
            Shipment.carrier,
            Shipment.estimated_delivery_at,
            Shipment.updated_at.label("shipment_updated_at"),
        )
        .join(Shipment, Shipment.order_id == Order.id, isouter=True)
        .where(Order.id == order_id)
    )
    return (await session.execute(stmt)).mappings().one_or_none()


def build_order_view(row: RowMapping) -> dict[str, Any]:
    """Controlled public fields of an order (no internal ids beyond the order id)."""

    return {
        "order_id": row["id"],
        "status": row["status"],
        "total_amount": str(row["total_amount"]),
        "currency": row["currency"],
        "shipping_status": row["tracking_status"],
        "carrier": row["carrier"],
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


async def get_order_for_customer(
    session: AsyncSession, order_id: int, customer: Customer
) -> dict[str, Any]:
    row = await _order_row(session, order_id)
    if row is None:
        raise NotFound(order_id)
    if row["customer_id"] != customer.id:
        # Knowing an order number is not enough to read it (PRD §6.4).
        raise Forbidden(order_id)
    view = build_order_view(row)
    notes = (
        await session.execute(
            select(OrderNote.body).where(OrderNote.order_id == order_id).order_by(OrderNote.id)
        )
    ).scalars().all()
    view["notes"] = list(notes)
    return view


async def get_shipping_for_customer(
    session: AsyncSession, order_id: int, customer: Customer
) -> dict[str, Any]:
    row = await _order_row(session, order_id)
    if row is None:
        raise NotFound(order_id)
    if row["customer_id"] != customer.id:
        raise Forbidden(order_id)
    eta = row["estimated_delivery_at"]
    updated = row["shipment_updated_at"]
    return {
        "order_id": row["id"],
        "tracking_status": row["tracking_status"],
        "carrier": row["carrier"],
        "estimated_delivery_at": eta.isoformat() if eta else None,
        "updated_at": updated.isoformat() if updated else None,
    }


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_refund_intent(
    session: AsyncSession, order_id: int, customer: Customer, reason: str, ttl_seconds: int
) -> tuple[RefundIntent, str]:
    order = await session.get(Order, order_id)
    if order is None:
        raise NotFound(order_id)
    if order.customer_id != customer.id:
        raise Forbidden(order_id)
    if order.status not in REFUNDABLE_STATUSES:
        raise Conflict(f"order status {order.status} is not refundable")
    token = secrets.token_urlsafe(24)
    intent = RefundIntent(
        id="ri_" + secrets.token_hex(12),
        order_id=order_id,
        customer_id=customer.id,
        reason=reason[:500],
        token_digest=_digest(token),
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
    )
    session.add(intent)
    await session.flush()
    return intent, token


async def confirm_refund(
    session: AsyncSession,
    *,
    intent_id: str,
    token: str,
    customer: Customer,
    idempotency_key: str,
) -> tuple[RefundRequest, bool]:
    """Create the simulated refund request. Returns (request, created_now)."""

    existing = (
        await session.execute(
            select(RefundRequest).where(RefundRequest.idempotency_key == idempotency_key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False
    intent = await session.get(RefundIntent, intent_id, with_for_update=True)
    if intent is None:
        raise NotFound(intent_id)
    if intent.customer_id != customer.id:
        raise Forbidden(intent_id)
    if not secrets.compare_digest(intent.token_digest, _digest(token)):
        raise Forbidden("invalid confirmation token")
    expires = intent.expires_at if intent.expires_at.tzinfo else intent.expires_at.replace(tzinfo=UTC)
    if intent.consumed_at is not None or expires <= datetime.now(UTC):
        raise Conflict("refund intent expired or already used")
    intent.consumed_at = datetime.now(UTC)
    request = RefundRequest(
        order_id=intent.order_id,
        status="requested",  # simulated – no payment channel is ever called
        reason=intent.reason,
        idempotency_key=idempotency_key,
        requested_at=datetime.now(UTC),
    )
    session.add(request)
    await session.flush()
    return request, True
