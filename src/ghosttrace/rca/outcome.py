# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Classification of one RCA model attempt (spec llm-rca-empty-output-fix).

Every attempt ends in exactly one status. Only ``ok`` reaches the deterministic
validator and fusion; every other status leaves the rules diagnosis as the
result. ``finish_reason=length`` is always ``truncated``, even when the cut-off
text happens to parse. Error strings carry the class, token counts and schema
field paths only, never model output.
"""

from __future__ import annotations

from typing import Any, Literal

from ghosttrace.domain.ports import LLMResult, LLMTimeout, LLMUnavailable
from ghosttrace.rca.validator import InvalidJSON, LLMOutput, SchemaInvalid, parse_output

RcaStatus = Literal["ok", "empty_output", "truncated", "timeout", "invalid_json", "schema_invalid", "model_unavailable"]
RETRYABLE: frozenset[str] = frozenset({"truncated", "empty_output", "invalid_json", "schema_invalid"})


def classify_completion(result: LLMResult, *, max_tokens: int) -> tuple[RcaStatus, LLMOutput | None, str | None]:
    if result.raw_finish_reason == "length":
        reasoning = f", reasoning_tokens={result.reasoning_tokens}" if result.reasoning_tokens is not None else ""
        return "truncated", None, (f"output truncated at max_tokens={max_tokens} "
                                   f"(completion_tokens={result.completion_tokens}{reasoning})")
    if not result.text.strip():
        return "empty_output", None, f"no visible output (finish_reason={result.raw_finish_reason})"
    try:
        return "ok", parse_output(result.text), None
    except InvalidJSON as exc:
        return "invalid_json", None, str(exc)
    except SchemaInvalid as exc:
        return "schema_invalid", None, str(exc)


def classify_unavailable(exc: LLMUnavailable) -> tuple[RcaStatus, str]:
    """``timeout`` when every transport attempt timed out, else ``model_unavailable`` + sub-reason."""

    if isinstance(exc, LLMTimeout):
        return "timeout", "timeout"
    return "model_unavailable", getattr(exc, "reason", "unavailable")


def attempt_record(attempt: int, status: RcaStatus, *, max_tokens: int, result: LLMResult | None = None,
                   reason: str | None = None, error: str | None = None) -> dict[str, Any]:
    """JSON-serialisable record of one attempt for ``diagnosis.llm.attempts``."""

    record: dict[str, Any] = {"attempt": attempt, "status": status, "reason": reason, "max_tokens": max_tokens,
                              "finish_reason": None, "prompt_tokens": 0, "completion_tokens": 0,
                              "reasoning_tokens": None, "reasoning_present": False, "content_empty": None,
                              "latency_ms": 0, "cost_usd": 0.0, "error": error[:300] if error else None}
    if result is not None:
        record.update(finish_reason=result.raw_finish_reason, prompt_tokens=result.prompt_tokens,
                      completion_tokens=result.completion_tokens, reasoning_tokens=result.reasoning_tokens,
                      reasoning_present=result.reasoning_present, content_empty=not result.text.strip(),
                      latency_ms=result.latency_ms, cost_usd=round(result.cost_usd, 6))
    return record
