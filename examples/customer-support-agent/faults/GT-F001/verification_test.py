# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Confirms GT-F001 is fixed without unintended side effects."""

from __future__ import annotations

import os

import httpx

BASE = os.environ.get("SUPPORT_TEST_BASE_URL", "http://order-api:8101")
HEADERS = {"Authorization": f"Bearer {os.environ.get('SUPPORT_TEST_SERVICE_TOKEN', '')}", "X-Demo-Customer": "demo-ada"}


def test_order_lookup_succeeds_with_correct_shipping_status() -> None:
    r = httpx.get(f"{BASE}/orders/1001", headers=HEADERS, timeout=10)
    assert r.status_code == 200
    body = r.json()
    assert body["shipping_status"] == "in_transit" and body["order_id"] == 1001


def test_other_customers_still_cannot_read_the_order() -> None:
    r = httpx.get(f"{BASE}/orders/1001", headers={**HEADERS, "X-Demo-Customer": "demo-ben"}, timeout=10)
    assert r.status_code == 404
