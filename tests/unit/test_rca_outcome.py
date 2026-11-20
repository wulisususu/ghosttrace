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
