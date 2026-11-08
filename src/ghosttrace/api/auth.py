# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-adapted
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/auth.py
# Changes: roles (viewer/operator/approver/admin/ingest) instead of read/write/admin scopes;
#   actor identity per token; session cookie signed with a dedicated session secret
#   (not the API token) and bound to actor + roles; runner credentials resolved via
#   ghosttrace.runner.registry. Bearer comparison stays constant-time; cookie writes need CSRF.
#   Sessions are bound to one credential (keyed credential id) and re-resolved on every request.
"""Authentication and role checks."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ghosttrace.config import get_settings

SESSION_COOKIE = "ghosttrace_session"
CSRF_COOKIE = "ghosttrace_csrf"
SESSION_MAX_AGE = 12 * 60 * 60
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    actor_id: str
    roles: frozenset[str]
    kind: str  # "user" | "runner"
    project_id: str = "prj_demo"
    runner_id: str | None = None
    via: str = "bearer"
    credential_id: str | None = None  # keyed id of the API token this principal came from
    extra: dict[str, str] = field(default_factory=dict)

    def has(self, role: str) -> bool:
        return role in self.roles or "admin" in self.roles


def credential_id(secret: str) -> str:
    """Stable, non-reversible id of one configured token (HMAC with the session secret).

    Stored in the signed session cookie instead of the actor id alone, so a session can only
    ever resolve to the exact credential that created it. Keyed, so the cookie never carries
    a plain hash an attacker could brute-force offline.
    """

    return hmac.new(get_settings().session_secret(), b"ghosttrace-credential-v1." + secret.encode(),
                    hashlib.sha256).hexdigest()


def authenticate_token(token: str) -> Principal | None:
    settings = get_settings()
    for grant in settings.token_grants():
        if hmac.compare_digest(token.encode(), grant.secret.encode()):
            return Principal(actor_id=grant.actor_id, roles=grant.roles, kind="user",
                             project_id=settings.ghosttrace_default_project, credential_id=credential_id(grant.secret))
    return None


def _sign(payload: str) -> str:
    return hmac.new(get_settings().session_secret(), b"ghosttrace-session-v1." + payload.encode(),
                    hashlib.sha256).hexdigest()


def create_session_cookie(principal: Principal, *, csrf_token: str) -> str:
    if not csrf_token:
        raise ValueError("csrf token required")
    if principal.kind != "user" or not principal.credential_id:
        raise ValueError("sessions can only be created from a user API token")
    payload = base64.urlsafe_b64encode(json.dumps(
        {"actor": principal.actor_id, "cred": principal.credential_id, "roles": sorted(principal.roles), "csrf": csrf_token,
         "expires": int(time.time()) + SESSION_MAX_AGE}, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload)}"


def _session_payload(value: str) -> dict[str, object] | None:
    if not value or len(value) > 4096 or "." not in value:
        return None
    payload, signature = value.rsplit(".", 1)
    if not hmac.compare_digest(signature, _sign(payload)):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or float(data.get("expires", 0)) <= time.time():
        return None
    return data


def verify_session(value: str, *, csrf_header: str | None, csrf_cookie: str | None, write: bool) -> Principal | None:
    data = _session_payload(value)
    if data is None:
        return None
    if write:
        expected = str(data.get("csrf", ""))
        if not csrf_header or not csrf_cookie or not hmac.compare_digest(csrf_header, expected) \
                or not hmac.compare_digest(csrf_header, csrf_cookie):
            raise HTTPException(status_code=403, detail={"code": "csrf_failed",
                                                         "message": "session write requires a valid CSRF token"})
    # Re-resolved from current configuration on every request: the session is valid only while
    # the exact credential that created it is still configured, and it carries that credential's
    # current roles. The actor id alone is never enough (and the cookie's roles are not trusted).
    actor, cred = data.get("actor"), data.get("cred")
    if not isinstance(actor, str) or not isinstance(cred, str) or not cred:
        return None
    for grant in get_settings().token_grants():
        if grant.actor_id == actor and hmac.compare_digest(credential_id(grant.secret), cred):
            return Principal(actor_id=actor, roles=grant.roles, kind="user", via="session",
                             project_id=get_settings().ghosttrace_default_project, credential_id=cred)
    return None


async def get_principal(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)
) -> Principal:
    if credentials is not None and credentials.credentials:
        principal = authenticate_token(credentials.credentials)
        if principal is None:
            from ghosttrace.runner.registry import authenticate_runner_token

            principal = await authenticate_runner_token(credentials.credentials)
        if principal is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                                detail={"code": "unauthorized", "message": "missing or invalid credentials"})
        return principal
    cookie = request.cookies.get(SESSION_COOKIE, "")
    if cookie:
        principal = verify_session(
            cookie, csrf_header=request.headers.get("X-CSRF-Token"),
            csrf_cookie=request.cookies.get(CSRF_COOKIE),
            write=request.method not in {"GET", "HEAD", "OPTIONS"},
        )
        if principal is not None:
            return principal
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                        detail={"code": "unauthorized", "message": "missing or invalid credentials"})


def require_role(role: str):  # type: ignore[no-untyped-def]
    async def _check(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.kind != "user" or not principal.has(role):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail={"code": "forbidden", "message": f"role '{role}' required"})
        return principal

    return _check


def require_ingest():  # type: ignore[no-untyped-def]
    async def _check(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.kind != "user" or not (principal.has("ingest") or principal.has("operator")):
            raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "ingest role required"})
        return principal

    return _check


def require_runner():  # type: ignore[no-untyped-def]
    async def _check(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.kind != "runner" or principal.runner_id is None:
            raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "runner credential required"})
        return principal

    return _check
