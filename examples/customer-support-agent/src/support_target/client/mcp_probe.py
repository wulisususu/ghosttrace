# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Sandbox MCP replay probe: ``python -m support_target.client.mcp_probe TOOL IDENTITY --args-b64 B64``.

Calls one tool on the Order MCP server (``SUPPORT_TEST_MCP_URL``) through the MCP protocol, with the
exact arguments (base64 JSON, no shell quoting) and the customer identity. Prints one JSON line:
the route (``mcp:<tool>``), whether the call succeeded and an error class. Nothing from the tool's
output is printed.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
from typing import Any


def parse_args(argv: list[str]) -> tuple[str, str, dict[str, Any]]:
    if len(argv) != 4 or argv[2] != "--args-b64":
        raise SystemExit("usage: mcp_probe TOOL IDENTITY --args-b64 BASE64_JSON")
    tool, identity = argv[0], argv[1]
    arguments = json.loads(base64.b64decode(argv[3], validate=True))
    if not isinstance(arguments, dict):
        raise SystemExit("tool arguments must be a JSON object")
    arguments.setdefault("customer_key", identity)
    return tool, identity, arguments


def error_class(text: str) -> str:
    """Classify a tool error by the Order MCP server's own messages (it names the cause)."""

    lowered = text.lower()
    if "connection refused" in lowered:
        return "connection_refused"
    if "timed out" in lowered:
        return "timeout"
    return "tool_error"


async def call(url: Any, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    from mcp.client import Client

    route = f"mcp:{tool}"
    try:
        async with Client(url, read_timeout_seconds=20) as client:
            result = await client.call_tool(tool, arguments)
    except Exception as exc:  # the MCP server itself is unreachable or the protocol failed
        return {"route": route, "ok": False, "error_class": "mcp_unavailable", "transport_error": type(exc).__name__}
    if result.is_error:
        text = "".join(getattr(c, "text", "") for c in result.content)
        return {"route": route, "ok": False, "error_class": error_class(text)}
    return {"route": route, "ok": True, "error_class": None}


def main(argv: list[str] | None = None) -> int:
    tool, _identity, arguments = parse_args(list(argv if argv is not None else sys.argv[1:]))
    url = os.environ.get("SUPPORT_TEST_MCP_URL", "http://order-mcp:8102/mcp")
    out = asyncio.run(call(url, tool, arguments))
    print(json.dumps(out))
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
