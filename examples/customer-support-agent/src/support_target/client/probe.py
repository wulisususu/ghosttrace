# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Sandbox replay probe: ``python -m support_target.client.probe GET /orders/1001 demo-ada``.

Prints one JSON line: HTTP status and — when the sandboxed Order API runs with
``SUPPORT_LAB_DEBUG_ERRORS=1`` — the exception type and top application frame.
"""

from __future__ import annotations

import json
import os
import sys

import httpx


def main(argv: list[str] | None = None) -> int:
    method, path, identity = (argv or sys.argv[1:])[:3]
    base = os.environ.get("SUPPORT_TEST_BASE_URL", "http://order-api:8101")
    token = os.environ.get("SUPPORT_TEST_SERVICE_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}", "X-Demo-Customer": identity}
    try:
        r = httpx.request(method, base + path, headers=headers, timeout=15)
    except httpx.HTTPError as exc:
        print(json.dumps({"status": None, "transport_error": type(exc).__name__}))
        return 2
    out: dict[str, object] = {"status": r.status_code}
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
