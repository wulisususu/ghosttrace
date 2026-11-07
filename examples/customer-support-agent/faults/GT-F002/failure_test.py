# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import os
from pathlib import Path


def test_lab_env_points_to_wrong_port() -> None:
    env = Path(os.environ.get("SUPPORT_LAB_ENV_FILE", "deploy/lab.env")).read_text()
    assert "order-api:8101" not in env
