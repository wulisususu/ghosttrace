# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Browser sessions through the real API: a cookie carries exactly its own token's roles."""

from __future__ import annotations

import base64
import json
import time
import uuid

import pytest

from ghosttrace.api import auth

pytestmark = [pytest.mark.pg, pytest.mark.integration, pytest.mark.security]


async def _login(api, token: str) -> str:  # type: ignore[no-untyped-def]
    response = await api.post("/api/v1/session", json={"token": token})
    assert response.status_code == 200
    return str(response.json()["csrf_token"])


async def test_viewer_session_cannot_act_as_operator(api) -> None:  # type: ignore[no-untyped-def]
    csrf = await _login(api, "test-viewer-token-0123456789")
    me = (await api.get("/api/v1/session/me")).json()
    assert me == {"actor_id": "viewer", "roles": ["viewer"], "via": "session", "csrf_token": None}
    write = await api.post(f"/api/v1/incidents/{uuid.uuid4()}/acknowledge", headers={"X-CSRF-Token": csrf})
    assert write.status_code == 403 and write.json()["error"]["code"] == "forbidden"


async def test_actor_only_cookie_is_rejected(api) -> None:  # type: ignore[no-untyped-def]
    """A correctly signed cookie without a credential id (the old format) grants nothing."""

    body = base64.urlsafe_b64encode(json.dumps({"actor": "admin", "roles": ["admin"], "csrf": "c",
                                                "expires": int(time.time()) + 600}).encode()).decode().rstrip("=")
    api.cookies.set(auth.SESSION_COOKIE, f"{body}.{auth._sign(body)}")
    assert (await api.get("/api/v1/session/me")).status_code == 401
