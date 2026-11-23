# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Support agent HTTP service.

``POST /chat``     – one customer turn → agent run (task) → reply + task/trace ids.
``POST /confirm``  – the customer confirms/declines a pending action; executed by
                     the service (never by the model), exactly once.
``GET  /health``   – model / MCP / security status (model_unavailable is explicit).
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic import BaseModel, Field

from ghosttrace.sdk.events import TaskEventClient
from ghosttrace.sdk.guard import GuardContext, PendingActionStore, ToolGuardMiddleware
from ghosttrace.security.aegis import AegisSecurityProvider
from ghosttrace.security.policy import PolicySet
from support_target.agent.graph import build_support_agent
from support_target.agent.model import build_chat_model
from support_target.agent.sinks import EventDecisionSink
from support_target.agent.tools import (
    CURRENT,
    MCPToolBackend,
    RequestContext,
    ToolBackend,
    build_tools,
)
from support_target.common.http import TracingMiddleware
from support_target.common.telemetry import (
    record_exception,
    service_instance_id,
    setup_tracing,
    tracer,
)
from support_target.config import TargetSettings, get_target_settings

SERVICE = "support-agent"


def _default_policy_path() -> Path:
    """``<GhostTrace repo>/policies/tools.yaml`` when running from a source checkout.

    Lab images install the package under ``/app/src`` (no repository around it) and set
    ``SUPPORT_POLICY_FILE`` instead, so this is only consulted when that setting is empty.
    """

    parents = Path(__file__).resolve().parents
    if len(parents) <= 5:
        raise RuntimeError("SUPPORT_POLICY_FILE is not set and no GhostTrace checkout surrounds this package")
    return parents[5] / "policies" / "tools.yaml"


class ChatIn(BaseModel):
    session_id: str = Field(min_length=4, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    message: str = Field(min_length=1, max_length=2000)


class ConfirmIn(BaseModel):
    session_id: str = Field(min_length=4, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    action_id: str = Field(min_length=4, max_length=64)
    approve: bool


def _last_ai_text(state: dict[str, Any]) -> str:
    for message in reversed(state.get("messages", [])):
        if isinstance(message, AIMessage) and message.content:
            content = message.content
            return content if isinstance(content, str) else str(content)
    return ""


class SupportAgentRuntime:
    """Wires model, MCP tools, AI Aegis guard and telemetry for one process."""

    def __init__(
        self,
        settings: TargetSettings,
        *,
        model: BaseChatModel | None = None,
        backend: ToolBackend | None = None,
        events: TaskEventClient | None = None,
        security: AegisSecurityProvider | None = None,
    ) -> None:
        self.settings = settings
        setup_tracing(SERVICE, otlp_endpoint=settings.otlp_endpoint, headers=settings.otlp_headers())
        self.model = model if model is not None else build_chat_model(settings)
        self.backend = backend or MCPToolBackend(settings.mcp_url)
        self.events = events or TaskEventClient(
            api_base=settings.ghosttrace_url,
            token=settings.ghosttrace_token.get_secret_value() if settings.ghosttrace_token else "",
            state_dir=settings.workload_state_dir,
            service=SERVICE,
            instance_id=settings.service_instance_id or service_instance_id(SERVICE),
        )
        policy_path = Path(settings.policy_file) if settings.policy_file else _default_policy_path()
        self.policy = PolicySet(policy_path)
        self.security = security or AegisSecurityProvider(self.policy)
        self.sink = EventDecisionSink(self.events)
        self.pending = PendingActionStore()
        self.tool_errors: list[tuple[str, str]] = []
        self.guard = ToolGuardMiddleware(
            self.security, self.policy, context_getter=self._guard_context,
            sink=self.sink, pending=self.pending,
        )
        tools = build_tools(self.backend, on_tool_error=self._on_tool_error, on_tool_success=self._on_tool_success)
        self.agent = build_support_agent(self.model, tools, [self.guard]) if self.model else None

    def _guard_context(self) -> GuardContext:
        ctx = CURRENT.get()
        return GuardContext(
            session_id=ctx.session_id, actor_id=ctx.customer_key, task_id=ctx.task_id,
            trace_id=ctx.trace_id, span_id=ctx.span_id,
        )

    def _on_tool_error(self, name: str, message: str, error_class: str | None = None) -> None:
        ctx = CURRENT.get()
        error_class = error_class or ("connection_refused" if "connection refused" in message else (
            "http_5xx" if "HTTP 5" in message else "tool_error"))
        attrs: dict[str, Any] = {"tool_name": name, "error_class": error_class}
        if "HTTP " in message:
            try:
                attrs["http_status"] = int(message.split("HTTP ")[1][:3])
            except ValueError:
                pass
        self.tool_errors.append((name, error_class))
        self.events.emit("tool.failed", ctx.task_id, attrs, trace_id=ctx.trace_id, span_id=ctx.span_id)

    def _on_tool_success(self, name: str) -> None:
        """Symmetric to ``tool.failed`` (spec mcp-recovery-evidence): the tool name only, in the task's trace."""

        ctx = CURRENT.get()
        self.events.emit("tool.succeeded", ctx.task_id, {"tool_name": name}, trace_id=ctx.trace_id, span_id=ctx.span_id)

    async def chat(self, customer_key: str, body: ChatIn) -> dict[str, Any]:
        task_id = "task_" + uuid.uuid4().hex
        started = time.monotonic()
        with tracer(SERVICE).start_as_current_span(
            "agent.task", kind=SpanKind.SERVER,
            attributes={"gen_ai.agent.name": "support-agent", "ghosttrace.task_id": task_id},
            record_exception=False,
        ) as span:
            trace_id = format(span.get_span_context().trace_id, "032x")
            span_id = format(span.get_span_context().span_id, "016x")
            token = CURRENT.set(RequestContext(body.session_id, customer_key, task_id, trace_id, span_id))
            self.events.emit("task.started", task_id, {"phase": "agent"}, trace_id=trace_id, span_id=span_id)
            errors_before = len(self.tool_errors)
            try:
                if self.agent is None:
                    span.set_status(Status(StatusCode.ERROR, "model_unavailable"))
                    self.events.emit(
                        "task.failed", task_id,
                        {"error_class": "model_unavailable", "duration_ms": int((time.monotonic() - started) * 1000)},
                        trace_id=trace_id, span_id=span_id,
                    )
                    raise HTTPException(status_code=503, detail={"code": "model_unavailable",
                                        "message": "No language model is configured for the support agent",
                                        "task_id": task_id, "trace_id": trace_id})
                state = await self.agent.ainvoke(
                    {"messages": [HumanMessage(content=body.message)]},
                    config={"configurable": {"thread_id": f"{customer_key}:{body.session_id}"}},
                )
                reply = _last_ai_text(state)
                failed_tools = self.tool_errors[errors_before:]
                duration_ms = int((time.monotonic() - started) * 1000)
                if failed_tools:
                    self.events.emit(
                        "task.failed", task_id,
                        {"error_class": failed_tools[-1][1], "duration_ms": duration_ms,
                         "failed_tool": failed_tools[-1][0]},
                        trace_id=trace_id, span_id=span_id,
                    )
                    span.set_status(Status(StatusCode.ERROR, failed_tools[-1][1]))
                else:
                    self.events.emit("task.succeeded", task_id, {"duration_ms": duration_ms},
                                     trace_id=trace_id, span_id=span_id)
                return {
                    "task_id": task_id,
                    "trace_id": trace_id,
                    "reply": reply,
                    "status": "failed" if failed_tools else "succeeded",
                    # Structured failure: which tool failed and how (mcp_unreachable = the tool never ran).
                    "failed_tools": [{"tool": n, "error_class": c} for n, c in failed_tools],
                    "pending_actions": [
                        {"action_id": p.action_id, "tool": p.tool_name, "arguments": p.arguments}
                        for p in self.pending.pending_for(body.session_id)
                    ],
                }
            except HTTPException:
                raise
            except Exception as exc:
                record_exception(span, exc)
                self.events.emit(
                    "task.failed", task_id,
                    {"error_class": type(exc).__name__, "duration_ms": int((time.monotonic() - started) * 1000)},
                    trace_id=trace_id, span_id=span_id,
                )
                raise
            finally:
                CURRENT.reset(token)

    async def confirm(self, customer_key: str, body: ConfirmIn) -> dict[str, Any]:
        try:
            action = self.pending.consume(body.action_id, session_id=body.session_id, actor_id=customer_key)
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown action") from None
        except PermissionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        if not body.approve:
            return {"action_id": action.action_id, "status": "declined"}
        task_id = "task_" + uuid.uuid4().hex
        with tracer(SERVICE).start_as_current_span("agent.confirmed_action", kind=SpanKind.SERVER) as span:
            trace_id = format(span.get_span_context().trace_id, "032x")
            token = CURRENT.set(RequestContext(body.session_id, customer_key, task_id, trace_id))
            try:
                # Re-evaluate with AI Aegis at execution time; human confirmation only lifts "ask".
                request, decision = self.guard.decide(self._guard_context(), action.tool_name, action.arguments)
                if decision.decision == "deny":
                    self.sink.record(request, decision, executed=False)
                    raise HTTPException(status_code=403, detail={"code": "denied", "reason": decision.reason})
                from ghosttrace.domain.ports import SecurityDecision

                confirmed = SecurityDecision(
                    decision="allow", reason="customer confirmed pending action " + action.action_id,
                    source="human_confirmation", action_digest=decision.action_digest,
                    rule_id=decision.rule_id, rule_ids=decision.rule_ids, risk_score=decision.risk_score,
                )
                injected = {"customer_key": customer_key}
                from support_target.common.telemetry import inject_headers

                injected["trace_context"] = inject_headers()  # type: ignore[assignment]
                if action.tool_name == "request_refund":
                    intent = await self.backend.call("request_refund", {**action.arguments, **injected})
                    result = await self.backend.call(
                        "request_refund",
                        {**action.arguments, **injected, "intent_id": intent["intent_id"],
                         "confirmation_token": intent["confirmation_token"]},
                    )
                else:
                    result = await self.backend.call(action.tool_name, {**action.arguments, **injected})
                self.sink.record(request, confirmed, executed=True)
                result.pop("confirmation_token", None)
                return {"action_id": action.action_id, "status": "executed", "task_id": task_id,
                        "trace_id": trace_id, "result": result}
            finally:
                CURRENT.reset(token)

    def health(self) -> dict[str, Any]:
        return {
            "service": SERVICE,
            "model": "available" if self.model is not None else "model_unavailable",
            "security": self.security.health(),
            "telemetry": {"task_events": self.events.enabled, "otlp": bool(self.settings.otlp_endpoint)},
        }


CHAT_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Support Lab Chat</title><style>body{font-family:system-ui;max-width:720px;margin:2rem auto;padding:0 1rem}
#log div{margin:.4rem 0}.me{color:#1d4ed8}.bot{color:#065f46}.meta{color:#6b7280;font-size:.8rem}</style></head>
<body><h1>Support Lab Chat</h1><p class="meta">Fictional test data. Identity: <input id="cust" value="demo-ada"></p>
<div id="log"></div><form id="f"><input id="m" style="width:80%" placeholder="Where is my order 1001?" required><button>Send</button></form>
<script>const sid='s'+Math.random().toString(36).slice(2,10);const log=document.getElementById('log');
function add(c,t){const d=document.createElement('div');d.className=c;d.textContent=t;log.appendChild(d);}
document.getElementById('f').onsubmit=async e=>{e.preventDefault();const m=document.getElementById('m');add('me',m.value);
const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json','X-Demo-Customer':document.getElementById('cust').value},body:JSON.stringify({session_id:sid,message:m.value})});
const j=await r.json();m.value='';if(!r.ok){add('bot','Error: '+JSON.stringify(j.detail||j));return;}
add('bot',j.reply);add('meta','task '+j.task_id+' · trace '+j.trace_id);
for(const p of j.pending_actions){const b=document.createElement('button');b.textContent='Confirm '+p.tool+' '+JSON.stringify(p.arguments);
b.onclick=async()=>{const c=await fetch('/confirm',{method:'POST',headers:{'Content-Type':'application/json','X-Demo-Customer':document.getElementById('cust').value},body:JSON.stringify({session_id:sid,action_id:p.action_id,approve:true})});add('meta',JSON.stringify(await c.json()));b.disabled=true;};log.appendChild(b);}};
</script></body></html>"""


def create_app(runtime: SupportAgentRuntime | None = None) -> FastAPI:
    rt = runtime or SupportAgentRuntime(get_target_settings())
    app = FastAPI(title="Support Lab Agent", version="0.1.0")
    app.state.runtime = rt

    @app.get("/", response_class=HTMLResponse)
    async def page() -> str:
        return CHAT_PAGE

    @app.get("/health")
    async def health() -> JSONResponse:
        data = rt.health()
        return JSONResponse(status_code=200 if data["model"] == "available" else 503, content=data)

    @app.post("/chat")
    async def chat(body: ChatIn, x_demo_customer: Annotated[str | None, Header()] = None) -> dict[str, Any]:
        if not x_demo_customer:
            raise HTTPException(status_code=401, detail="customer identity required")
        return await rt.chat(x_demo_customer, body)

    @app.post("/confirm")
    async def confirm(body: ConfirmIn, x_demo_customer: Annotated[str | None, Header()] = None) -> dict[str, Any]:
        if not x_demo_customer:
            raise HTTPException(status_code=401, detail="customer identity required")
        return await rt.confirm(x_demo_customer, body)

    return app


def run() -> None:
    import uvicorn

    uvicorn.run(TracingMiddleware(create_app(), service=SERVICE), host="0.0.0.0", port=8103)  # noqa: S104
