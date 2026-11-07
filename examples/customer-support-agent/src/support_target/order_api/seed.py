# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Idempotent fictional seed data (``python -m support_target.order_api.seed``)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from support_target.config import get_target_settings
from support_target.order_api.db import (
    Customer,
    Order,
    OrderNote,
    RefundIntent,
    RefundRequest,
    Shipment,
    make_engine,
    migrate,
)

BASE_TIME = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)

CUSTOMERS = [
    {"id": 1, "display_name": "Ada Example", "demo_identity_key": "demo-ada"},
    {"id": 2, "display_name": "Ben Sample", "demo_identity_key": "demo-ben"},
]
ORDERS = [
    {"id": 1001, "customer_id": 1, "status": "shipped", "total_amount": Decimal("59.90"), "currency": "USD"},
    {"id": 1002, "customer_id": 1, "status": "delivered", "total_amount": Decimal("19.00"), "currency": "USD"},
    {"id": 1003, "customer_id": 1, "status": "processing", "total_amount": Decimal("240.00"), "currency": "USD"},
    {"id": 2001, "customer_id": 2, "status": "shipped", "total_amount": Decimal("12.50"), "currency": "EUR"},
]
SHIPMENTS: list[dict[str, object]] = [
    {"id": 1, "order_id": 1001, "tracking_status": "in_transit", "carrier": "Example Post", "days": 2},
    {"id": 2, "order_id": 1002, "tracking_status": "delivered", "carrier": "Example Post", "days": -1},
    {"id": 3, "order_id": 1003, "tracking_status": "label_created", "carrier": "Sample Freight", "days": 5},
    {"id": 4, "order_id": 2001, "tracking_status": "in_transit", "carrier": "Example Post", "days": 3},
]


def _insert(engine: AsyncEngine):  # type: ignore[no-untyped-def]
    return pg_insert if engine.dialect.name == "postgresql" else sqlite_insert


async def seed(engine: AsyncEngine, *, reset_mutable: bool = True) -> dict[str, int]:
    """Upsert the fictional catalogue; optionally clear refunds/notes (restore point)."""

    await migrate(engine)
    insert = _insert(engine)
    async with engine.begin() as conn:
        for row in CUSTOMERS:
            stmt = insert(Customer).values(**row)
            await conn.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=row))
        for row in ORDERS:
            values = {**row, "created_at": BASE_TIME, "updated_at": BASE_TIME}
            stmt = insert(Order).values(**values)
            await conn.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=values))
        for row in SHIPMENTS:
            values = {
                "id": row["id"],
                "order_id": row["order_id"],
                "tracking_status": row["tracking_status"],
                "carrier": row["carrier"],
                "estimated_delivery_at": BASE_TIME + timedelta(days=int(str(row["days"]))),
                "updated_at": BASE_TIME,
            }
            stmt = insert(Shipment).values(**values)
            await conn.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=values))
        if reset_mutable:
            await conn.execute(delete(RefundRequest))
            await conn.execute(delete(RefundIntent))
            await conn.execute(delete(OrderNote))
    return {"customers": len(CUSTOMERS), "orders": len(ORDERS), "shipments": len(SHIPMENTS)}


async def _main() -> None:
    engine = make_engine(get_target_settings().database_url)
    try:
        print(await seed(engine))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
