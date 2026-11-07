# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import os
from pathlib import Path

import httpx


def test_lab_env_points_to_order_api_listener() -> None:
    env = Path(os.environ.get("SUPPORT_LAB_ENV_FILE", "deploy/lab.env")).read_text()
    url = next(line.split("=", 1)[1] for line in env.splitlines() if line.startswith("SUPPORT_ORDER_API_URL="))
    r = httpx.get(url.strip() + "/health", timeout=5)
    assert r.status_code == 200
