# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Preservation (llm-rca-empty-output-fix, design Property 5): request bodies stay byte-identical.

``body_original`` is a frozen copy of the body built by
``OpenAICompatibleProvider.complete`` at commit 35e9a3d (before the fix). Do not
edit it: it is the oracle that proves patch requests (and RCA requests with the
reasoning flag off) did not change.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

import httpx
from hypothesis import given, settings
from hypothesis import strategies as st

from ghosttrace.config import Settings
from ghosttrace.domain.ports import LLMMessage
from ghosttrace.rca.llm import OpenAICompatibleProvider


def body_original(model: str, messages: Sequence[LLMMessage], max_tokens: int, response_format_json: bool) -> dict[str, Any]:
    # Frozen from 35e9a3d src/ghosttrace/rca/llm.py — never modify.
    body: dict[str, object] = {
        "model": model, "messages": [{"role": m.role, "content": m.content} for m in messages],
        "max_tokens": max_tokens, "temperature": 0,
    }
    if response_format_json:
        body["response_format"] = {"type": "json_object"}
    return body


class _Capture(OpenAICompatibleProvider):
    async def _check_budget(self, job_id: Any, estimate_tokens: int) -> None:
        return None

    async def _record(self, **kwargs: Any) -> None:
        return None


def sent_body(value: Settings, messages: list[LLMMessage], *, purpose: str, max_tokens: int, json_flag: bool) -> dict[str, Any]:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    provider = _Capture(value, transport=httpx.MockTransport(handler))
    asyncio.run(provider.complete(messages, purpose=purpose, max_tokens=max_tokens, response_format_json=json_flag))
    return seen[0]


MESSAGES = st.lists(st.builds(LLMMessage, role=st.sampled_from(["system", "user", "assistant"]),
                              content=st.text(max_size=200)), min_size=1, max_size=4)


@settings(max_examples=60, deadline=None)
@given(messages=MESSAGES, max_tokens=st.integers(min_value=1, max_value=16000), json_flag=st.booleans(),
       purpose=st.sampled_from(["patch", "rca"]))
def test_preservation_request_body_matches_frozen_oracle(messages: list[LLMMessage], max_tokens: int, json_flag: bool,
                                                         purpose: str) -> None:
    value = Settings(model_provider="openai_compatible", model_name="fake-model", model_base_url="https://llm.example/v1",
                     model_max_retries=0)
    assert sent_body(value, messages, purpose=purpose, max_tokens=max_tokens, json_flag=json_flag) == \
        body_original("fake-model", messages, max_tokens, json_flag)
