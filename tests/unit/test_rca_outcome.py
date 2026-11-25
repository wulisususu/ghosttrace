# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""RCA attempt classification (llm-rca-empty-output-fix tasks 3.2 / 3.3). Simulated results only."""

from __future__ import annotations

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ghosttrace.domain.ports import LLMResult
from ghosttrace.rca.outcome import RETRYABLE, attempt_record, classify_completion
from ghosttrace.rca.validator import InvalidJSON, LLMOutput, SchemaInvalid, parse_output

VALID_PAYLOAD = {"hypotheses": [{"summary": "a column that does not exist is read",
                                 "category": "application.code_exception", "supporting_evidence_ids": ["e1"]}]}
VALID = json.dumps(VALID_PAYLOAD)


def result(text: str, finish: str | None = "stop", reasoning: int | None = None) -> LLMResult:
    return LLMResult(text=text, model="m", profile="default", prompt_tokens=100, completion_tokens=4000,
                     latency_ms=5, raw_finish_reason=finish, reasoning_tokens=reasoning)


@pytest.mark.parametrize("text", ["", " ", "\n\t ", "   \n "])
def test_blank_output_is_empty_output(text: str) -> None:
    assert classify_completion(result(text), max_tokens=4000)[0] == "empty_output"


@pytest.mark.parametrize("text", ["", '{"hypotheses": [', VALID])
def test_length_is_always_truncated(text: str) -> None:
    status, output, error = classify_completion(result(text, "length", 3990), max_tokens=4000)
    assert status == "truncated" and output is None
    assert error is not None and "max_tokens=4000" in error and "reasoning_tokens=3990" in error


def test_invalid_json_and_schema_invalid_are_distinct() -> None:
    status, _, error = classify_completion(result("Root cause: the shipping_status column"), max_tokens=10)
    assert status == "invalid_json" and error and "shipping_status" not in error
    assert classify_completion(result('{"hypotheses": [}'), max_tokens=10)[0] == "invalid_json"
    status, _, error = classify_completion(result(json.dumps({"hypotheses": [{"summary": "zq"}]})), max_tokens=10)
    assert status == "schema_invalid" and error is not None
    assert "hypotheses.0.category" in error and "hypotheses.0.summary" in error and "zq" not in error


def test_parse_errors_stay_value_errors() -> None:
    assert issubclass(InvalidJSON, ValueError) and issubclass(SchemaInvalid, ValueError)
    with pytest.raises(ValueError):
        parse_output("nothing here")


def test_ok_and_record_shape() -> None:
    status, output, error = classify_completion(result(VALID), max_tokens=4000)
    assert status == "ok" and output == LLMOutput.model_validate(VALID_PAYLOAD) and error is None
    record = attempt_record(1, status, max_tokens=4000, result=result(VALID, reasoning=12))
    assert record["reasoning_tokens"] == 12 and record["content_empty"] is False and record["finish_reason"] == "stop"
    assert json.loads(json.dumps(record)) == record
    assert "ok" not in RETRYABLE


TEXTS = st.one_of(st.text(max_size=80), st.just(VALID), st.just('{"hypotheses": [{"summary": "zq"}]}'),
                  st.just("  "), st.just('{"hypotheses": ['), st.just("[]"), st.just('{"hypotheses": "x"}'))


@settings(max_examples=200, deadline=None)
@given(text=TEXTS, finish=st.one_of(st.none(), st.sampled_from(["stop", "length", "content_filter", "tool_calls"])),
       reasoning=st.one_of(st.none(), st.integers(min_value=0, max_value=9000)))
def test_classification_is_total_and_ok_only_when_parseable(text: str, finish: str | None, reasoning: int | None) -> None:
    status, output, error = classify_completion(result(text, finish, reasoning), max_tokens=4000)
    assert (status == "truncated") == (finish == "length")
    assert (status == "ok") == (output is not None) == (error is None)
    if status == "ok":
        assert finish != "length" and text.strip() and output == parse_output(text)
    if status == "empty_output":
        assert not text.strip()


# --- task 3.3: unavailable sub-reasons and timeouts


def test_unavailable_reasons_and_messages() -> None:
    from ghosttrace.domain.ports import LLMTimeout, LLMUnavailable
    from ghosttrace.rca.llm import BudgetExceeded
    from ghosttrace.rca.outcome import classify_unavailable

    plain = LLMUnavailable("x")
    assert str(plain) == "x" and plain.reason == "unavailable" and plain.http_status is None
    assert issubclass(LLMTimeout, LLMUnavailable)  # repair/generator.py's except LLMUnavailable still catches it
    assert classify_unavailable(LLMTimeout("model_unavailable after 2 attempt(s): ReadTimeout", reason="timeout")) \
        == ("timeout", "timeout")
    rejected = LLMUnavailable("model endpoint rejected the request (HTTP 400)", reason="http_rejected", http_status=400)
    assert classify_unavailable(rejected) == ("model_unavailable", "http_rejected") and rejected.http_status == 400
    for reason in ("no_profile", "budget_job_tokens", "budget_daily_cost", "malformed_response", "upstream_error"):
        assert classify_unavailable(BudgetExceeded("m", reason=reason)) == ("model_unavailable", reason)


def _provider(handler, retries: int = 1):  # type: ignore[no-untyped-def]
    import httpx

    from ghosttrace.config import Settings
    from ghosttrace.rca.llm import OpenAICompatibleProvider

    class NoDB(OpenAICompatibleProvider):
        async def _check_budget(self, job_id, estimate_tokens):  # type: ignore[no-untyped-def]
            return None

        async def _record(self, **kwargs):  # type: ignore[no-untyped-def]
            return None

    value = Settings(model_provider="openai_compatible", model_name="m", model_base_url="https://llm.example/v1",
                     model_max_retries=retries)
    return NoDB(value, transport=httpx.MockTransport(handler))


def _complete(provider):  # type: ignore[no-untyped-def]
    import asyncio

    from ghosttrace.domain.ports import LLMMessage

    return asyncio.run(provider.complete([LLMMessage("user", "x")], purpose="rca", max_tokens=10))


@pytest.mark.parametrize(("responses", "expected"), [
    (["timeout", "timeout"], ("timeout", "timeout")),
    (["timeout", 503], ("model_unavailable", "upstream_error")),
    (["connect", "connect"], ("model_unavailable", "upstream_error")),
    ([400], ("model_unavailable", "http_rejected")),
    (["malformed"], ("model_unavailable", "malformed_response")),
    (["not-a-dict"], ("model_unavailable", "malformed_response")),
])
def test_provider_raises_classified_unavailable(responses: list[object], expected: tuple[str, str],
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import httpx

    from ghosttrace.domain.ports import LLMUnavailable
    from ghosttrace.rca.outcome import classify_unavailable

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        item = queue.pop(0)
        if item == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if item == "connect":
            raise httpx.ConnectError("refused", request=request)
        if item == "malformed":
            return httpx.Response(200, json={"choices": []})
        if item == "not-a-dict":
            return httpx.Response(200, json={"choices": [{"message": ["x"]}]})
        return httpx.Response(int(str(item)), json={})

    with pytest.raises(LLMUnavailable) as caught:
        _complete(_provider(handler))
    assert classify_unavailable(caught.value) == expected
