# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Test client: ``support-client ask "Where is my order 1001?" --customer demo-ada``."""

from __future__ import annotations

import argparse
import json
import sys
import uuid

import httpx

from support_target.config import get_target_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="support-client")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ask = sub.add_parser("ask")
    ask.add_argument("message")
    ask.add_argument("--customer", default="demo-ada")
    ask.add_argument("--session", default="cli-" + uuid.uuid4().hex[:8])
    confirm = sub.add_parser("confirm")
    confirm.add_argument("action_id")
    confirm.add_argument("--session", required=True)
    confirm.add_argument("--customer", default="demo-ada")
    confirm.add_argument("--decline", action="store_true")
    args = parser.parse_args(argv)
    base = get_target_settings().agent_url.rstrip("/")
    headers = {"X-Demo-Customer": args.customer}
    with httpx.Client(timeout=120) as client:
        if args.cmd == "ask":
            r = client.post(f"{base}/chat", json={"session_id": args.session, "message": args.message}, headers=headers)
        else:
            r = client.post(f"{base}/confirm", json={"session_id": args.session, "action_id": args.action_id,
                                                     "approve": not args.decline}, headers=headers)
    print(json.dumps(r.json(), indent=2))
    return 0 if r.status_code < 400 else 1


if __name__ == "__main__":
    sys.exit(main())
