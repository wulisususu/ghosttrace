# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

from conftest import as_customer


def test_health(client) -> None:
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_order_lookup_returns_controlled_fields(client) -> None:
    r = client.get("/orders/1002", headers=as_customer("demo-ada"))
    assert r.status_code == 200
    body = r.json()
    assert set(body) >= {"order_id", "status", "total_amount", "currency", "shipping_status", "carrier"}
    assert body["shipping_status"] == "delivered"


def test_ownership_is_enforced(client) -> None:
    assert client.get("/orders/2001", headers=as_customer("demo-ada")).status_code == 404


def test_shipping_lookup(client) -> None:
    r = client.get("/orders/1001/shipping", headers=as_customer("demo-ada"))
    assert r.status_code == 200 and r.json()["tracking_status"] == "in_transit"


def test_refund_requires_confirmation_token(client) -> None:
    intent = client.post("/refund-intents", json={"order_id": 1002, "reason": "regression check"},
                         headers=as_customer("demo-ada"))
    assert intent.status_code == 201
    bad = client.post("/refund-requests", json={"intent_id": intent.json()["intent_id"], "confirmation_token": "wrong-token-1"},
                      headers={**as_customer("demo-ada"), "Idempotency-Key": "regression-bad-0001"})
    assert bad.status_code == 403
