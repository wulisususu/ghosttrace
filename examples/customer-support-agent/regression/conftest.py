# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Frozen regression suite (runs against a live Order API in the lab sandbox).

The runner copies this directory from the *baseline* commit, so a candidate
patch can never weaken it. Configuration comes from the environment:
``SUPPORT_TEST_BASE_URL``, ``SUPPORT_TEST_SERVICE_TOKEN``.
"""

from __future__ import annotations

import os

import httpx
import pytest


@pytest.fixture(scope="session")
def client() -> httpx.Client:
    base = os.environ.get("SUPPORT_TEST_BASE_URL", "http://order-api:8101")
    token = os.environ.get("SUPPORT_TEST_SERVICE_TOKEN", "")
    with httpx.Client(base_url=base, timeout=10, headers={"Authorization": f"Bearer {token}"}) as c:
        yield c


def as_customer(key: str) -> dict[str, str]:
    return {"X-Demo-Customer": key}
