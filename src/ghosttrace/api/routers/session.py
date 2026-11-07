# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Browser session: exchange an API token for an HttpOnly signed cookie + CSRF token."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from ghosttrace.api.auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    Principal,
    authenticate_token,
    create_session_cookie,
    get_principal,
)
from ghosttrace.api.errors import api_error
from ghosttrace.config import get_settings

router = APIRouter(prefix="/api/v1/session", tags=["session"])


class LoginIn(BaseModel):
    token: str = Field(min_length=16, max_length=512)


class MeOut(BaseModel):
    actor_id: str
    roles: list[str]
    via: str
    csrf_token: str | None = None


@router.post("", response_model=MeOut)
async def login(body: LoginIn, response: Response) -> MeOut:
    principal = authenticate_token(body.token)
    if principal is None:
        raise api_error(401, "unauthorized", "invalid token")
    csrf = secrets.token_urlsafe(24)
    secure = get_settings().ghosttrace_env == "production"
    response.set_cookie(SESSION_COOKIE, create_session_cookie(principal, csrf_token=csrf), max_age=SESSION_MAX_AGE,
                        httponly=True, samesite="strict", secure=secure, path="/")
    response.set_cookie(CSRF_COOKIE, csrf, max_age=SESSION_MAX_AGE, httponly=False, samesite="strict",
                        secure=secure, path="/")
    return MeOut(actor_id=principal.actor_id, roles=sorted(principal.roles), via="session", csrf_token=csrf)


@router.get("/me", response_model=MeOut)
async def me(principal: Annotated[Principal, Depends(get_principal)]) -> MeOut:
    return MeOut(actor_id=principal.actor_id, roles=sorted(principal.roles), via=principal.via)


@router.delete("", status_code=204)
async def logout(response: Response) -> Response:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    response.status_code = 204
    return response
