# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""In-process support target for GhostTrace integration tests.

Runs the real Order API, Order MCP server and support agent (with AI Aegis
guard) against a real PostgreSQL lab database. Only the LLM is a scripted
double. Spans are captured with the real OTel SDK and encoded with the real
OTLP protobuf encoder, so GhostTrace ingests exactly what a deployed target
would export.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from support_target.agent.service import SupportAgentRuntime, create_app
from support_target.agent.tools import MCPToolBackend
from support_target.common import telemetry
from support_target.common.http import TracingMiddleware
from support_target.config import TargetSettings
from support_target.order_api.app import create_app as create_order_app
from support_target.order_api.db import drop_all
from support_target.order_api.seed import seed
from support_target.order_mcp.server import build_server

from ghosttrace.sdk.events import TaskEventClient

REPO_ROOT = Path(__file__).resolve().parents[2]


class ScriptedChatModel(BaseChatModel):
    script: Callable[[Sequence[BaseMessage]], AIMessage]

    @property
    def _llm_type(self) -> str:
        return "scripted-test-model"

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChatModel:  # type: ignore[override]
        return self

    def _generate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                  run_manager: CallbackManagerForLLMRun | None = None, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self.script(messages))])


def tool_then_answer(tool: str, args: dict[str, Any], answer: str = "done"):  # type: ignore[no-untyped-def]
    def script(messages):  # type: ignore[no-untyped-def]
        if not isinstance(messages[-1], ToolMessage):
            return AIMessage(content="", tool_calls=[{"id": "call_1", "name": tool, "args": args}])
        return AIMessage(content=f"{answer} :: {str(messages[-1].content)[:300]}")

    return script


class CapturingEvents(TaskEventClient):
    def __init__(self, instance_id: str = "support-agent@lab-test") -> None:
        super().__init__(api_base="", token="", state_dir="", service="support-agent", instance_id=instance_id)
        self.sent: list[dict[str, Any]] = []

    @property
    def enabled(self) -> bool:
        return True

    def emit(self, event_type, task_id, attributes, *, trace_id=None, span_id=None):  # type: ignore[no-untyped-def]
        self.sent.append(self.build(event_type, task_id, attributes, trace_id=trace_id, span_id=span_id))
        return True

    def drain(self) -> list[dict[str, Any]]:
        out, self.sent = self.sent, []
        return out


@dataclass
class TargetHarness:
    settings: TargetSettings
    spans: InMemorySpanExporter
    events: CapturingEvents
    order_app: Any
    mcp: Any

    def runtime(self, script) -> SupportAgentRuntime:  # type: ignore[no-untyped-def]
        return SupportAgentRuntime(
            self.settings, model=ScriptedChatModel(script=script), backend=MCPToolBackend(self.mcp),
            events=self.events,
        )

    async def chat(self, script, message: str, *, session: str = "sess-h1", customer: str = "demo-ada") -> dict[str, Any]:  # type: ignore[no-untyped-def]
        app = create_app(self.runtime(script))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://agent.test") as c:
            r = await c.post("/chat", json={"session_id": session, "message": message},
                             headers={"X-Demo-Customer": customer})
        return {"status_code": r.status_code, **r.json()}

    def otlp_protobuf(self) -> bytes:
        finished = self.spans.get_finished_spans()
        self.spans.clear()
        return encode_spans(finished).SerializeToString()


@asynccontextmanager
async def target_harness(lab_db_url: str, tmp_path: Path) -> AsyncIterator[TargetHarness]:
    settings = TargetSettings(
        database_url=lab_db_url,
        order_api_url="http://order-api.test",
        service_token="test-service-token-0123456789",
        sentinel_dir=str(tmp_path / "sentinels"),
        policy_file=str(REPO_ROOT / "policies" / "tools.yaml"),
    )
    exporter = InMemorySpanExporter()
    telemetry.shutdown_all()
    for service in ("order-api", "order-mcp", "support-agent"):
        telemetry.setup_tracing(service, exporter=exporter)
    engine = create_async_engine(lab_db_url, poolclass=NullPool)
    await drop_all(engine)
    await seed(engine)
    app = create_order_app(settings, engine=engine)
    from support_target.order_api.lab_fault import LabFaultMiddleware

    wrapped = TracingMiddleware(LabFaultMiddleware(app), service="order-api")

    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped, raise_app_exceptions=False),
                                 base_url="http://order-api.test")

    async with app.router.lifespan_context(app):
        yield TargetHarness(settings, exporter, CapturingEvents(), wrapped, build_server(settings, client_factory=factory))
    await engine.dispose()


def load_lab_function(lab_repo: Path, rel_module_path: str, attr: str):  # type: ignore[no-untyped-def]
    """Import a function from the (possibly faulted) lab repository copy of the target.

    Used to run a real lab fault in-process: the stack frames then point at the
    lab repository file exactly as they would in the lab container.
    """

    import importlib.util
    import uuid as _uuid

    path = lab_repo / rel_module_path
    spec = importlib.util.spec_from_file_location(f"lab_copy_{_uuid.uuid4().hex}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, attr)


TARGET_SOURCE = REPO_ROOT / "examples" / "customer-support-agent"
FAULT_PATCH_F001 = TARGET_SOURCE / "faults" / "GT-F001" / "fault.patch"
