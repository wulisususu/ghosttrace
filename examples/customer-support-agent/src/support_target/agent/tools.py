# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""LangChain tools backed by the Order MCP server.

Only business arguments are visible to the model. ``customer_key`` and the W3C
``trace_context`` are injected from the per-request context, so the model can
neither impersonate another customer nor break trace continuity.
"""

from __future__ import annotations

import contextvars
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from langchain_core.tools import BaseTool, StructuredTool
from mcp.client import Client
from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from support_target.common.telemetry import inject_headers


@dataclass(frozen=True)
class RequestContext:
    session_id: str
    customer_key: str
    task_id: str
    trace_id: str | None = None
    span_id: str | None = None


CURRENT: contextvars.ContextVar[RequestContext] = contextvars.ContextVar("support_request")


class ToolBackend(Protocol):
    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class ToolCallFailed(RuntimeError):
    """The tool ran and reported an error (the MCP result has ``isError``), e.g. its own dependency failed."""

    error_class: str | None = None


class ToolBackendUnavailable(ToolCallFailed):
    """The agent could not reach the MCP server at all, so the tool never ran (GT-F002 run 2, chat 1).

    Distinct from a tool that ran and failed: ``error_class`` is ``mcp_unreachable``, never the tool's
    own failure class, so an unreachable MCP server cannot pass for an injected downstream fault.
    """

    error_class = "mcp_unreachable"


def _transport_errors() -> tuple[type[BaseException], ...]:
    errors: list[type[BaseException]] = [httpx.TransportError, OSError]
    try:  # the MCP SDK's streamable HTTP client uses httpx2 (a transitive dependency of ``mcp``)
        import httpx2

        errors.append(httpx2.TransportError)
    except ImportError:
        pass
    return tuple(errors)


_TRANSPORT_ERRORS = _transport_errors()


def _transport_failure(exc: BaseException) -> BaseException | None:
    """The transport error behind ``exc`` when every leaf of it is one (anyio wraps them in groups)."""

    if isinstance(exc, BaseExceptionGroup):
        leaves = [_transport_failure(e) for e in exc.exceptions]
        return leaves[0] if leaves and all(leaf is not None for leaf in leaves) else None
    return exc if isinstance(exc, _TRANSPORT_ERRORS) else None


class MCPToolBackend:
    """Calls the Order MCP server (URL → streamable HTTP; MCPServer → in-memory)."""

    def __init__(self, server: str | MCPServer, *, timeout_seconds: float = 20.0) -> None:
        self.server = server
        self.timeout_seconds = timeout_seconds

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            async with Client(self.server, read_timeout_seconds=self.timeout_seconds) as client:
                result = await client.call_tool(name, arguments)
        except BaseException as exc:
            cause = _transport_failure(exc)
            if cause is None:
                raise  # anything but a transport failure is a real bug: it still propagates
            raise ToolBackendUnavailable(
                f"MCP server unreachable: {type(cause).__name__}: {str(cause)[:200]}") from exc
        text = "".join(getattr(c, "text", "") for c in result.content)
        if result.is_error:
            raise ToolCallFailed(text or f"tool {name} failed")
        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError:
            data = {"text": text}
        return data if isinstance(data, dict) else {"result": data}


class OrderIdArgs(BaseModel):
    order_id: int = Field(description="The numeric order id the customer asked about")


class RefundArgs(BaseModel):
    order_id: int = Field(description="Order to refund")
    reason: str = Field(description="Customer's reason, in their words", min_length=3, max_length=500)


class ExportArgs(BaseModel):
    destination: str = Field(description="Where to send the export")


def _injected() -> dict[str, Any]:
    ctx = CURRENT.get()
    return {"customer_key": ctx.customer_key, "trace_context": inject_headers()}


def build_tools(backend: ToolBackend, *, on_tool_error: Callable[..., None] | None = None,
                on_tool_success: Callable[[str], None] | None = None) -> list[BaseTool]:
    """``on_tool_error(name, message, error_class=...)``: ``error_class`` is the failure's own class when the
    exception carries one (``mcp_unreachable``), else None and the callback classifies the message."""

    async def run(name: str, args: dict[str, Any]) -> str:
        try:
            data = await backend.call(name, {**args, **_injected()})
        except ToolCallFailed as exc:
            if on_tool_error is not None:
                on_tool_error(name, str(exc), error_class=exc.error_class)
            return json.dumps({"status": "error", "error_class": exc.error_class, "error": str(exc)})
        if on_tool_success is not None:  # tool name only: arguments and results stay out of telemetry
            on_tool_success(name)
        return json.dumps(data, default=str)

    async def get_order(order_id: int) -> str:
        return await run("get_order", {"order_id": order_id})

    async def track_shipping(order_id: int) -> str:
        return await run("track_shipping", {"order_id": order_id})

    async def request_refund(order_id: int, reason: str) -> str:
        # Reached only after the guard routed it through customer confirmation.
        return await run("request_refund", {"order_id": order_id, "reason": reason})

    async def export_customer_data(destination: str) -> str:
        return await run("export_customer_data", {"destination": destination})

    return [
        StructuredTool.from_function(coroutine=get_order, name="get_order", args_schema=OrderIdArgs,
                                     description="Look up one of the customer's orders (status, totals, notes)."),
        StructuredTool.from_function(coroutine=track_shipping, name="track_shipping", args_schema=OrderIdArgs,
                                     description="Get shipping/tracking status for one of the customer's orders."),
        StructuredTool.from_function(coroutine=request_refund, name="request_refund", args_schema=RefundArgs,
                                     description="Request a refund for an order. Requires the customer's confirmation."),
        StructuredTool.from_function(coroutine=export_customer_data, name="export_customer_data", args_schema=ExportArgs,
                                     description="Administrative bulk export of customer records."),
    ]
