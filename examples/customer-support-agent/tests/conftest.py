# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Support target fixtures: real PostgreSQL (pgserver), in-process HTTP and MCP.

Only the language model is replaced (``ScriptedChatModel``) — an external
dependency isolated for deterministic tests. Order API, MCP server, AI Aegis
guard and database are the real implementations.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool
from support_target.common import telemetry
from support_target.config import TargetSettings
from support_target.order_api.app import create_app as create_order_app
from support_target.order_api.db import drop_all
from support_target.order_api.seed import seed
from support_target.order_mcp.server import build_server

from ghosttrace.sdk.events import TaskEventClient

REPO_ROOT = Path(__file__).resolve().parents[3]


class ScriptedChatModel(BaseChatModel):
    """Deterministic stand-in for an OpenAI-compatible model.

    ``script`` maps the conversation so far to the next AIMessage.
    """

    script: Callable[[Sequence[BaseMessage]], AIMessage]
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted-test-model"

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChatModel:  # type: ignore[override]
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.seen.append(list(messages))
        return ChatResult(generations=[ChatGeneration(message=self.script(messages))])


class RecordingEvents(TaskEventClient):
    """Captures task events instead of sending them (GhostTrace endpoint isolated)."""

    def __init__(self) -> None:
        super().__init__(api_base="", token="", state_dir="", service="support-agent", instance_id="support-agent@test")
        self.sent: list[dict[str, Any]] = []

    @property
    def enabled(self) -> bool:
        return True

    def emit(self, event_type, task_id, attributes, *, trace_id=None, span_id=None):  # type: ignore[no-untyped-def]
        self.sent.append(self.build(event_type, task_id, attributes, trace_id=trace_id, span_id=span_id))
        return True


@pytest.fixture(scope="session")
def lab_db_url(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("support_lab_test")


@pytest.fixture()
def spans() -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    telemetry.shutdown_all()
    for service in ("order-api", "order-mcp", "support-agent"):
        telemetry.setup_tracing(service, exporter=exporter)
    return exporter


@pytest.fixture()
def target_settings(lab_db_url: str, tmp_path: Path) -> TargetSettings:
    return TargetSettings(
        database_url=lab_db_url,
        order_api_url="http://order-api.test",
        service_token="test-service-token-0123456789",
        sentinel_dir=str(tmp_path / "sentinels"),
        policy_file=str(REPO_ROOT / "policies" / "tools.yaml"),
    )


@pytest_asyncio.fixture()
async def lab_engine(target_settings: TargetSettings) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(target_settings.database_url, poolclass=NullPool)
    await drop_all(engine)
    await seed(engine)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture()
async def order_app(target_settings: TargetSettings, lab_engine: AsyncEngine, spans: InMemorySpanExporter):
    from support_target.common.http import TracingMiddleware

    app = create_order_app(target_settings, engine=lab_engine)
    async with app.router.lifespan_context(app):
        yield TracingMiddleware(app, service="order-api")


@pytest.fixture()
def order_client_factory(order_app) -> Callable[[], httpx.AsyncClient]:  # type: ignore[no-untyped-def]
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=order_app, raise_app_exceptions=False),
            base_url="http://order-api.test",
        )

    return factory


@pytest.fixture()
def mcp_server(target_settings: TargetSettings, order_client_factory):  # type: ignore[no-untyped-def]
    return build_server(target_settings, client_factory=order_client_factory)


@pytest.fixture()
def recording_events() -> RecordingEvents:
    return RecordingEvents()
