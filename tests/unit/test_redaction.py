# SPDX-License-Identifier: Apache-2.0
# Provenance: original
from __future__ import annotations

import pytest

from ghosttrace.ingestion.redact import redact_for_storage, scrub_text

pytestmark = [pytest.mark.security]

STACK = '''Traceback (most recent call last):
  File "/app/src/support_target/order_api/repository.py", line 88, in build_order_view
    "shipping_status": row["shipping_status"],
KeyError: 'shipping_status'
'''


def test_stack_trace_keeps_paths_and_lines() -> None:
    out = scrub_text(STACK)
    assert 'repository.py", line 88' in out and "KeyError" in out


def test_secrets_are_scrubbed_from_free_text() -> None:
    text = ("Authorization: Bearer fake-token-abcdefghijklmnopqrstuvwxyz123456 "
            "postgresql://svc:hunter2pass@db:5432/x MODEL_API_KEY=sk-live-0123456789abcdef "
            "Cookie: session=abc123 contact ada@example.com")
    out = scrub_text(text)
    for secret in ("fake-token-abcdefghijklmnopqrstuvwxyz123456", "hunter2pass", "sk-live-0123456789abcdef",
                   "session=abc123", "ada@example.com"):
        assert secret not in out


def test_prohibited_keys_removed_and_ids_preserved() -> None:
    attrs = {
        "prompt": "secret question", "tool_args": {"x": 1}, "authorization": "Bearer x",
        "api_key": "k", "trace_id": "0123456789abcdef0123456789abcdef", "task_id": "task_0123456789abcdef0123",
        "exception_message": "token=abc", "client_secret_hint": "x",
    }
    cleaned, removed = redact_for_storage(attrs)
    assert {"prompt", "tool_args", "authorization", "api_key"} <= set(removed)
    assert cleaned["trace_id"] == attrs["trace_id"] and cleaned["task_id"] == attrs["task_id"]
    assert "prompt" not in cleaned and "api_key" not in cleaned
