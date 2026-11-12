# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Sandbox replay probe: ``python -m support_target.client.probe GET /orders/1001 demo-ada [--json-b64 B64]``.

Replays one request exactly (method, path, identity and — for POST — the JSON body, passed
base64-encoded so no shell quoting is involved). Prints one JSON line: the requested route,
HTTP status and — when the sandboxed Order API runs with ``SUPPORT_LAB_DEBUG_ERRORS=1`` —
the exception type and top application frame.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from typing import Any

import httpx

HEALTH_FIELDS = ("status", "service", "lab_fault_active")  # the only body fields --body reports


def parse_args(argv: list[str]) -> tuple[str, str, str, Any]:
    if len(argv) not in (3, 5) or (len(argv) == 5 and argv[3] != "--json-b64"):
        raise SystemExit("usage: probe METHOD PATH IDENTITY [--json-b64 BASE64_JSON | --body]")
    method, path, identity = argv[:3]
    body = json.loads(base64.b64decode(argv[4], validate=True)) if len(argv) == 5 else None
    if method == "POST" and body is None:
        raise SystemExit("POST replays need --json-b64")
    return method, path, identity, body


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    # ``--body`` (GET /health only): also report the allow-listed health fields, for the runner's
    # lab checks (lab_fault_active). Nothing else from a response body is ever printed.
    show_body = args[-1:] == ["--body"]
    if show_body:
        args = args[:-1]
        if args[:2] != ["GET", "/health"]:
            raise SystemExit("--body is only allowed for GET /health")
    method, path, identity, body = parse_args(args)
    base = os.environ.get("SUPPORT_TEST_BASE_URL", "http://order-api:8101")
    token = os.environ.get("SUPPORT_TEST_SERVICE_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}", "X-Demo-Customer": identity}
    try:
        if body is None:
            r = httpx.request(method, base + path, headers=headers, timeout=15)
        else:
            r = httpx.request(method, base + path, headers=headers, json=body, timeout=15)
    except httpx.HTTPError as exc:
        print(json.dumps({"route": path, "status": None, "transport_error": type(exc).__name__}))
        return 2
    out: dict[str, object] = {"route": path, "status": r.status_code}
    if show_body:
        try:
            data = r.json()
        except ValueError:
            data = {}
        if isinstance(data, dict):
            out["body"] = {k: data[k] for k in HEALTH_FIELDS if k in data}
    if r.status_code >= 500:
        try:
            err = r.json().get("error", {})
            out.update({"exception_type": err.get("exception_type"), "top_frame_function": err.get("top_frame_function"),
                        "top_frame_file": err.get("top_frame_file")})
        except ValueError:
            pass
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
