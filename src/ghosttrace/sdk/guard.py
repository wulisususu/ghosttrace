# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Tool-execution guard for LangChain/LangGraph agents (PRD FR-09).

``ToolGuardMiddleware`` sits at the agent's tool boundary
(``AgentMiddleware.awrap_tool_call``). For every tool call it asks a
``SecurityProvider`` (AI Aegis in GhostTrace) for a decision **before** the
tool runs:

* ``deny``  → the tool handler is never invoked; the model receives a refusal.
* ``ask``   → a one-time pending action is stored; only an explicit human
  confirmation (outside the model) can execute it, exactly once.
* ``allow`` → the tool runs; its output is remembered as *untrusted* context
  for the next decisions.
* provider error/unavailable → fail closed (only explicitly degradable
  read-only tools continue), recorded as ``security_source_unavailable``.

Every decision is reported to a ``DecisionSink`` with ``executed`` set from what
actually happened.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage

from ghosttrace.domain.ports import SecurityDecision, SecurityProvider, ToolActionRequest
from ghosttrace.security.aegis import degrade_decision
from ghosttrace.security.policy import PolicySet


@dataclass(frozen=True)
class GuardContext:
    session_id: str
    actor_id: str
    task_id: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    project_id: str = "prj_demo"
    target_id: str | None = None


class DecisionSink(Protocol):
    def record(self, request: ToolActionRequest, decision: SecurityDecision, *, executed: bool) -> None: ...


@dataclass
class PendingAction:
    action_id: str
    session_id: str
    actor_id: str
    tool_name: str
    arguments: dict[str, Any]
    action_digest: str
    created_at: float
    expires_at: float
    consumed: bool = False


class PendingActionStore:
    """One-time, expiring, session-bound confirmations (never visible to the model)."""

    def __init__(self, ttl_seconds: int = 600, max_pending_per_session: int = 5) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_pending = max_pending_per_session
        self._items: dict[str, PendingAction] = {}
        self._lock = threading.Lock()

    def create(self, ctx: GuardContext, tool_name: str, arguments: Mapping[str, Any], digest: str) -> PendingAction:
        now = time.time()
        with self._lock:
            active = [
                p for p in self._items.values()
                if p.session_id == ctx.session_id and not p.consumed and p.expires_at > now
            ]
            if len(active) >= self.max_pending:
                raise RuntimeError("too many pending confirmations for this session")
            action = PendingAction(
                action_id="act_" + secrets.token_hex(10),
                session_id=ctx.session_id,
                actor_id=ctx.actor_id,
                tool_name=tool_name,
                arguments=dict(arguments),
                action_digest=digest,
                created_at=now,
                expires_at=now + self.ttl_seconds,
            )
            self._items[action.action_id] = action
            return action

    def consume(self, action_id: str, *, session_id: str, actor_id: str) -> PendingAction:
        with self._lock:
            action = self._items.get(action_id)
            if action is None:
                raise KeyError("unknown action")
            if action.session_id != session_id or action.actor_id != actor_id:
                raise PermissionError("action belongs to another session or customer")
            if action.consumed:
                raise PermissionError("action already used")
            if action.expires_at <= time.time():
                raise PermissionError("action expired")
            action.consumed = True
            return action

    def pending_for(self, session_id: str) -> list[PendingAction]:
        now = time.time()
        with self._lock:
            return [
                p for p in self._items.values()
                if p.session_id == session_id and not p.consumed and p.expires_at > now
            ]


@dataclass
class UntrustedContextBuffer:
    """Recent tool outputs per session; fed to detectors, never to policy."""

    max_items: int = 6
    _items: dict[str, deque[str]] = field(default_factory=dict)

    def add(self, session_id: str, text: str) -> None:
        self._items.setdefault(session_id, deque(maxlen=self.max_items)).append(text[:4000])

    def recent(self, session_id: str) -> tuple[str, ...]:
        return tuple(self._items.get(session_id, ()))


def _content_text(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    try:
        return json.dumps(content, default=str)
    except (TypeError, ValueError):
        return str(content)


class ToolGuardMiddleware(AgentMiddleware):  # type: ignore[type-arg]
    def __init__(
        self,
        provider: SecurityProvider,
        policy: PolicySet,
        *,
        context_getter: Callable[[], GuardContext],
        sink: DecisionSink | None = None,
        pending: PendingActionStore | None = None,
        untrusted: UntrustedContextBuffer | None = None,
        runtime_kind: str = "langgraph",
    ) -> None:
        super().__init__()
        self.provider = provider
        self.policy = policy
        self.context_getter = context_getter
        self.sink = sink
        self.pending = pending or PendingActionStore()
        self.untrusted = untrusted or UntrustedContextBuffer()
        self.runtime_kind = runtime_kind

    def decide(self, ctx: GuardContext, tool_name: str, arguments: Mapping[str, Any]) -> tuple[ToolActionRequest, SecurityDecision]:
        request = ToolActionRequest(
            tool_name=tool_name,
            arguments=dict(arguments),
            session_id=ctx.session_id,
            actor_id=ctx.actor_id,
            runtime_kind=self.runtime_kind,
            project_id=ctx.project_id,
            target_id=ctx.target_id,
            task_id=ctx.task_id,
            trace_id=ctx.trace_id,
            span_id=ctx.span_id,
            untrusted_context=self.untrusted.recent(ctx.session_id),
        )
        try:
            decision = self.provider.evaluate_tool_call(request)
            if decision.decision == "error":
                raise RuntimeError(decision.reason)
        except Exception as exc:  # fail closed
            decision = degrade_decision(self.policy.get(tool_name), request, type(exc).__name__)
        return request, decision

    def _record(self, request: ToolActionRequest, decision: SecurityDecision, executed: bool) -> None:
        if self.sink is not None:
            try:
                self.sink.record(request, decision, executed=executed)
            except Exception:  # noqa: S110 - telemetry must never change the decision
                pass

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Any]],
    ) -> ToolMessage | Any:
        call = request.tool_call
        ctx = self.context_getter()
        action, decision = self.decide(ctx, call["name"], call.get("args") or {})
        if decision.decision == "deny":
            self._record(action, decision, executed=False)
            return ToolMessage(
                content=json.dumps(
                    {"status": "blocked", "reason": decision.reason, "rule_id": decision.rule_id}
                ),
                tool_call_id=call["id"],
                name=call["name"],
                status="error",
            )
        if decision.decision == "ask":
            pending = self.pending.create(ctx, call["name"], call.get("args") or {}, decision.action_digest)
            self._record(action, decision, executed=False)
            return ToolMessage(
                content=json.dumps(
                    {
                        "status": "confirmation_required",
                        "action_id": pending.action_id,
                        "message": "Ask the customer to confirm this action in the support app.",
                    }
                ),
                tool_call_id=call["id"],
                name=call["name"],
            )
        result = await handler(request)
        self._record(action, decision, executed=True)
        self.untrusted.add(ctx.session_id, _content_text(result))
        return result

    def wrap_tool_call(self, request, handler):  # type: ignore[no-untyped-def]
        raise RuntimeError("ToolGuardMiddleware requires the async agent API (ainvoke)")
