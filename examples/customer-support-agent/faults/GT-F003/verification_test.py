# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import os

import httpx

BASE = os.environ.get("SUPPORT_TEST_BASE_URL", "http://order-api:8101")
HEADERS = {"Authorization": f"Bearer {os.environ.get('SUPPORT_TEST_SERVICE_TOKEN', '')}", "X-Demo-Customer": "demo-ada"}


def test_order_api_available_again() -> None:
    health = httpx.get(f"{BASE}/health", timeout=10).json()
    assert health["lab_fault_active"] is False
    assert httpx.get(f"{BASE}/orders/1001", headers=HEADERS, timeout=10).status_code == 200
