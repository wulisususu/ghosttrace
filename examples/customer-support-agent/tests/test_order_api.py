# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import pytest
from support_target.order_api.db import migrate

pytestmark = [pytest.mark.pg]
H = {"Authorization": "Bearer test-service-token-0123456789", "X-Demo-Customer": "demo-ada"}


async def test_migrations_are_idempotent(lab_engine) -> None:
    assert await migrate(lab_engine) == []


async def test_get_own_order_reads_database(order_client_factory) -> None:
    async with order_client_factory() as client:
        r = await client.get("/orders/1001", headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["order_id"] == 1001 and body["shipping_status"] == "in_transit"
    assert r.headers["x-trace-id"]


async def test_other_customers_order_is_not_readable(order_client_factory) -> None:
    async with order_client_factory() as client:
        r = await client.get("/orders/2001", headers=H)
    assert r.status_code == 404


async def test_service_token_required(order_client_factory) -> None:
    async with order_client_factory() as client:
        r = await client.get("/orders/1001", headers={"X-Demo-Customer": "demo-ada"})
    assert r.status_code == 401


async def test_shipping_lookup(order_client_factory) -> None:
    async with order_client_factory() as client:
        r = await client.get("/orders/1001/shipping", headers=H)
    assert r.status_code == 200 and r.json()["tracking_status"] == "in_transit"


async def test_refund_requires_valid_token_and_is_idempotent(order_client_factory) -> None:
    async with order_client_factory() as client:
        intent = (await client.post("/refund-intents", json={"order_id": 1001, "reason": "arrived broken"}, headers=H)).json()
        bad = await client.post(
            "/refund-requests", json={"intent_id": intent["intent_id"], "confirmation_token": "wrong-token-123"},
            headers={**H, "Idempotency-Key": "idem-key-0001"},
        )
        assert bad.status_code == 403
        ok = await client.post(
            "/refund-requests",
            json={"intent_id": intent["intent_id"], "confirmation_token": intent["confirmation_token"]},
            headers={**H, "Idempotency-Key": "idem-key-0002"},
        )
        assert ok.status_code == 201 and ok.json()["simulated"] is True
        replay = await client.post(
            "/refund-requests",
            json={"intent_id": intent["intent_id"], "confirmation_token": intent["confirmation_token"]},
            headers={**H, "Idempotency-Key": "idem-key-0002"},
        )
        assert replay.status_code == 200 and replay.json()["idempotent_replay"] is True
        reuse = await client.post(
            "/refund-requests",
            json={"intent_id": intent["intent_id"], "confirmation_token": intent["confirmation_token"]},
            headers={**H, "Idempotency-Key": "idem-key-0003"},
        )
        assert reuse.status_code == 409


async def test_refund_rejected_for_unshipped_order(order_client_factory) -> None:
    async with order_client_factory() as client:
        r = await client.post("/refund-intents", json={"order_id": 1003, "reason": "changed mind"}, headers=H)
    assert r.status_code == 409


async def test_unhandled_exception_becomes_500_with_stack_on_span(order_client_factory, spans, monkeypatch) -> None:
    from support_target.order_api import repository

    def broken(row):  # simulates the GT-F001 code fault shape: missing mapping key
        return {"shipping_status": row["shipping_status"]}

    monkeypatch.setattr(repository, "build_order_view", broken)
    async with order_client_factory() as client:
        r = await client.get("/orders/1001", headers=H)
    assert r.status_code == 500
    server_spans = [s for s in spans.get_finished_spans() if s.name.startswith("GET /orders")]
    events = [e for s in server_spans for e in s.events if e.name == "exception"]
    assert events and events[0].attributes["exception.type"] == "KeyError"
    assert "repository" in events[0].attributes["exception.stacktrace"] or "test_order_api" in events[0].attributes["exception.stacktrace"]
