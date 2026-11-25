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
import pytest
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


# --- task 3.6: opt-in reasoning control (default off), purpose="rca" only


DIALECTS = ["none", "deepseek_thinking"]
RCA_REASONING = ["provider_default", "disabled", "low"]


def profile(dialect: str, rca_reasoning: str):  # type: ignore[no-untyped-def]
    from ghosttrace.config import ModelProfile

    return ModelProfile(name="p", base_url="https://llm.example/v1", model="fake-model", api_key="",
                        purposes=frozenset({"rca", "patch"}), reasoning_dialect=dialect,  # type: ignore[arg-type]
                        rca_reasoning=rca_reasoning)  # type: ignore[arg-type]


@settings(max_examples=80, deadline=None)
@given(messages=MESSAGES, max_tokens=st.integers(min_value=1, max_value=16000), json_flag=st.booleans(),
       dialect=st.sampled_from(DIALECTS), rca_reasoning=st.sampled_from(RCA_REASONING))
def test_preservation_patch_body_ignores_reasoning_flags(messages: list[LLMMessage], max_tokens: int, json_flag: bool,
                                                         dialect: str, rca_reasoning: str) -> None:
    from ghosttrace.rca.llm import build_request_body

    body = build_request_body(profile(dialect, rca_reasoning), messages, purpose="patch", max_tokens=max_tokens,
                              response_format_json=json_flag)
    assert body == body_original("fake-model", messages, max_tokens, json_flag)


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("rca_reasoning", RCA_REASONING)
def test_rca_reasoning_parameters_only_when_opted_in(dialect: str, rca_reasoning: str) -> None:
    from ghosttrace.rca.llm import build_request_body

    messages = [LLMMessage("user", "x")]
    body = build_request_body(profile(dialect, rca_reasoning), messages, purpose="rca", max_tokens=10,
                              response_format_json=True)
    extra = {k: v for k, v in body.items() if k not in body_original("fake-model", messages, 10, True)}
    if dialect == "deepseek_thinking" and rca_reasoning == "disabled":
        assert extra == {"thinking": {"type": "disabled"}}
    elif dialect == "deepseek_thinking" and rca_reasoning == "low":
        assert extra == {"reasoning_effort": "low"}
    else:
        assert extra == {} and body == body_original("fake-model", messages, 10, True)


def test_settings_defaults_off_and_reject_unknown_values() -> None:
    value = Settings(model_provider="openai_compatible", model_name="m", model_base_url="https://llm.example/v1")
    default = value.model_profiles()[0]
    assert default.reasoning_dialect == "none" and default.rca_reasoning == "provider_default"
    on = Settings(model_provider="openai_compatible", model_name="m", model_base_url="https://llm.example/v1",
                  model_reasoning_dialect="deepseek_thinking", model_rca_reasoning="disabled")
    assert on.model_profiles()[0].rca_reasoning == "disabled"
    with pytest.raises(ValueError):
        Settings(model_rca_reasoning="off")  # type: ignore[arg-type]
    bad = Settings(model_provider="none", model_profiles_json=json.dumps(
        [{"name": "x", "base_url": "https://a/v1", "model": "m", "rca_reasoning": "maybe"}]))
    with pytest.raises(ValueError, match="rca_reasoning"):
        bad.model_profiles()
