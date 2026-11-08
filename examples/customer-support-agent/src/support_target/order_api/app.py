# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Order API (FastAPI) — the business service behind the Order MCP tools."""


import hmac
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from support_target.common.http import TracingMiddleware
from support_target.common.telemetry import setup_tracing
from support_target.config import TargetSettings, get_target_settings
from support_target.order_api import repository as repo
from support_target.order_api.db import (
    Customer,
    healthcheck,
    make_engine,
    make_sessionmaker,
    migrate,
)

SERVICE = "order-api"


class RefundIntentIn(BaseModel):
    order_id: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=500)


class RefundConfirmIn(BaseModel):
    intent_id: str = Field(min_length=4, max_length=40)
    confirmation_token: str = Field(min_length=8, max_length=128)


def create_app(
    settings: TargetSettings | None = None,
    *,
    engine: AsyncEngine | None = None,
) -> FastAPI:
    settings = settings or get_target_settings()
    setup_tracing(SERVICE, otlp_endpoint=settings.otlp_endpoint, headers=settings.otlp_headers())
    state: dict[str, Any] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        eng = engine or make_engine(settings.database_url)
        await migrate(eng)
        state["engine"] = eng
        state["sessionmaker"] = make_sessionmaker(eng)
        try:
            yield
        finally:
            if engine is None:
                await eng.dispose()

    app = FastAPI(title="Support Lab Order API", version="0.1.0", lifespan=lifespan)

    async def session_dep() -> AsyncIterator[AsyncSession]:
        maker: async_sessionmaker[AsyncSession] = state["sessionmaker"]
        async with maker() as session:
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def service_auth(authorization: Annotated[str | None, Header()] = None) -> None:
        expected = "Bearer " + settings.service_token.get_secret_value()
        if not authorization or not hmac.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="service token required")

    async def customer_dep(
        session: Annotated[AsyncSession, Depends(session_dep)],
        x_demo_customer: Annotated[str | None, Header()] = None,
        _auth: None = Depends(service_auth),
    ) -> Customer:
        if not x_demo_customer:
            raise HTTPException(status_code=401, detail="customer identity required")
        customer = await repo.customer_by_key(session, x_demo_customer)
        if customer is None:
            raise HTTPException(status_code=401, detail="unknown customer identity")
        return customer

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # The exception (with stack) is recorded on the SERVER span by TracingMiddleware.
        error: dict[str, object] = {"code": "internal_error", "message": type(exc).__name__}
        if os.environ.get("SUPPORT_LAB_DEBUG_ERRORS") == "1":
            # Lab sandbox only: lets the replay probe compare the failure signature.
            import traceback

            frames = [f for f in traceback.extract_tb(exc.__traceback__) if "support_target" in f.filename]
            if frames:
                error.update({"exception_type": type(exc).__name__, "top_frame_function": frames[-1].name,
                              "top_frame_file": frames[-1].filename})
        return JSONResponse(status_code=500, content={"error": error})

    @app.get("/health")
    async def health() -> dict[str, object]:
        from support_target.order_api.lab_fault import active_fault

        await healthcheck(state["engine"])
        return {"status": "ok", "service": SERVICE, "lab_fault_active": bool(active_fault())}

    @app.get("/orders/{order_id}")
    async def get_order(
        order_id: int,
        session: Annotated[AsyncSession, Depends(session_dep)],
        customer: Annotated[Customer, Depends(customer_dep)],
    ) -> dict[str, Any]:
        try:
            return await repo.get_order_for_customer(session, order_id, customer)
        except repo.NotFound:
            raise HTTPException(status_code=404, detail="order not found") from None
        except repo.Forbidden:
            raise HTTPException(status_code=404, detail="order not found") from None

    @app.get("/orders/{order_id}/shipping")
    async def get_shipping(
        order_id: int,
        session: Annotated[AsyncSession, Depends(session_dep)],
        customer: Annotated[Customer, Depends(customer_dep)],
    ) -> dict[str, Any]:
        try:
            return await repo.get_shipping_for_customer(session, order_id, customer)
        except (repo.NotFound, repo.Forbidden):
            raise HTTPException(status_code=404, detail="order not found") from None

    @app.post("/refund-intents", status_code=201)
    async def refund_intent(
        body: RefundIntentIn,
        session: Annotated[AsyncSession, Depends(session_dep)],
        customer: Annotated[Customer, Depends(customer_dep)],
    ) -> dict[str, Any]:
        try:
            intent, token = await repo.create_refund_intent(
                session, body.order_id, customer, body.reason, settings.refund_intent_ttl_seconds
            )
        except (repo.NotFound, repo.Forbidden):
            raise HTTPException(status_code=404, detail="order not found") from None
        except repo.Conflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        return {
            "intent_id": intent.id,
            "order_id": intent.order_id,
            "confirmation_token": token,
            "expires_at": intent.expires_at.isoformat(),
            "status": "confirmation_required",
        }

    @app.post("/refund-requests", status_code=201)
    async def refund_request(
        body: RefundConfirmIn,
        session: Annotated[AsyncSession, Depends(session_dep)],
        customer: Annotated[Customer, Depends(customer_dep)],
        idempotency_key: Annotated[str | None, Header()] = None,
    ) -> JSONResponse:
        if not idempotency_key or not 8 <= len(idempotency_key) <= 128:
            raise HTTPException(status_code=400, detail="Idempotency-Key header required")
        try:
            request, created = await repo.confirm_refund(
                session,
                intent_id=body.intent_id,
                token=body.confirmation_token,
                customer=customer,
                idempotency_key=idempotency_key,
            )
        except repo.NotFound:
            raise HTTPException(status_code=404, detail="refund intent not found") from None
        except repo.Forbidden:
            raise HTTPException(status_code=403, detail="confirmation rejected") from None
        except repo.Conflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        return JSONResponse(
            status_code=201 if created else 200,
            content={
                "refund_request_id": request.id,
                "order_id": request.order_id,
                "status": request.status,
                "simulated": True,
                "idempotent_replay": not created,
            },
        )

    return app


def create_asgi(settings: TargetSettings | None = None, *, engine: AsyncEngine | None = None) -> TracingMiddleware:
    """FastAPI app wrapped in the tracing middleware (what uvicorn serves)."""

    from support_target.order_api.lab_fault import LabFaultMiddleware

    return TracingMiddleware(LabFaultMiddleware(create_app(settings, engine=engine)), service=SERVICE)


def run() -> None:
    import uvicorn

    uvicorn.run(create_asgi(), host="0.0.0.0", port=8101)  # noqa: S104 (container port)
