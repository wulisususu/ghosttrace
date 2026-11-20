# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""OpenAI-compatible LLM provider (BYOK) with profiles, budgets, timeouts and retries.

* Profiles are selected by purpose (``rca`` / ``patch``); none → ``LLMUnavailable``.
* Per-job token budget and daily USD budget are enforced from ``llm_usage``.
* ``MODEL_SEND_EXTERNAL=false`` refuses non-local endpoints.
* Every call (ok / error) is recorded in ``llm_usage``; prompts and outputs are
  never stored there.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import httpx
from sqlalchemy import func, select

from ghosttrace.config import ModelProfile, Settings, get_settings
from ghosttrace.db.models import LLMUsage
from ghosttrace.db.session import session_scope
from ghosttrace.domain.ports import LLMMessage, LLMResult, LLMTimeout, LLMUnavailable

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class BudgetExceeded(LLMUnavailable):
    pass


def build_request_body(profile: ModelProfile, messages: Sequence[LLMMessage], *, purpose: str, max_tokens: int,
                       response_format_json: bool) -> dict[str, object]:
    """OpenAI-compatible request body.

    Identical to the pre-fix body unless ``purpose == "rca"`` and the profile opts in
    to a reasoning dialect with a non-default ``rca_reasoning``. Only the DeepSeek
    thinking parameters are implemented; they are sent only when configured, and
    the profile must be enabled only after the endpoint accepted them (task 5.2).
    """

    body: dict[str, object] = {
        "model": profile.model, "messages": [{"role": m.role, "content": m.content} for m in messages],
        "max_tokens": max_tokens, "temperature": 0,
    }
    if response_format_json:
        body["response_format"] = {"type": "json_object"}
    if purpose == "rca" and profile.reasoning_dialect == "deepseek_thinking":
        if profile.rca_reasoning == "disabled":
            body["thinking"] = {"type": "disabled"}
        elif profile.rca_reasoning == "low":
            body["reasoning_effort"] = "low"
    return body


def _reasoning_usage(usage: object, message: object) -> tuple[int | None, bool]:
    """Reasoning token count (if reported as an int) and whether reasoning text came back.

    Only the count and a flag leave this function; ``reasoning_content`` is never
    parsed as the answer, stored, logged or recorded in ``llm_usage``.
    """

    details = usage.get("completion_tokens_details") if isinstance(usage, dict) else None
    raw = details.get("reasoning_tokens") if isinstance(details, dict) else None
    tokens = raw if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else None
    content = message.get("reasoning_content") if isinstance(message, dict) else None
    return tokens, isinstance(content, str) and bool(content.strip())


class OpenAICompatibleProvider:
    def __init__(self, settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings or get_settings()
        self.transport = transport

    def _profile(self, purpose: str) -> ModelProfile | None:
        for profile in self.settings.model_profiles():
            if purpose in profile.purposes:
                if not self.settings.model_send_external and urlparse(profile.base_url).hostname not in LOCAL_HOSTS:
                    continue
                return profile
        return None

    def profile_for(self, purpose: str) -> ModelProfile | None:
        """The profile ``complete()`` would use for ``purpose`` (no secrets are read from it here)."""

        return self._profile(purpose)

    def available(self, purpose: str) -> bool:
        return self.settings.model_provider != "none" and self._profile(purpose) is not None

    async def _check_budget(self, job_id: uuid.UUID | None, estimate_tokens: int) -> None:
        async with session_scope() as session:
            if job_id is not None:
                used = (await session.execute(
                    select(func.coalesce(func.sum(LLMUsage.prompt_tokens + LLMUsage.completion_tokens), 0))
                    .where(LLMUsage.job_id == job_id))).scalar_one()
                if int(used) + estimate_tokens > self.settings.model_job_token_budget:
                    raise BudgetExceeded(f"job token budget exhausted ({used}/{self.settings.model_job_token_budget})",
                                         reason="budget_job_tokens")
            since = datetime.now(UTC) - timedelta(days=1)
            cost, tokens, requests = (await session.execute(
                select(func.coalesce(func.sum(LLMUsage.cost_usd), 0.0),
                       func.coalesce(func.sum(LLMUsage.prompt_tokens + LLMUsage.completion_tokens), 0),
                       func.count(LLMUsage.id))
                .where(LLMUsage.created_at >= since))).one()
            if float(cost) >= self.settings.model_daily_cost_budget_usd > 0:
                raise BudgetExceeded("daily model cost budget exhausted", reason="budget_daily_cost")
            # Independent of unit prices: these hold when cost_usd is always 0.
            if int(tokens) + estimate_tokens > self.settings.model_daily_token_budget:
                raise BudgetExceeded(f"daily model token budget exhausted ({tokens}/{self.settings.model_daily_token_budget})",
                                     reason="budget_daily_tokens")
            if int(requests) + 1 > self.settings.model_daily_request_budget:
                raise BudgetExceeded(f"daily model request budget exhausted ({requests}/"
                                     f"{self.settings.model_daily_request_budget})", reason="budget_daily_requests")

    async def _record(self, *, job_id: uuid.UUID | None, purpose: str, profile: ModelProfile, prompt: int,
                      completion: int, cost: float, outcome: str, latency_ms: int) -> None:
        async with session_scope() as session:
            session.add(LLMUsage(job_id=job_id, purpose=purpose, profile=profile.name, model=profile.model,
                                 prompt_tokens=prompt, completion_tokens=completion, cost_usd=cost,
                                 outcome=outcome, latency_ms=latency_ms))

    async def complete(
        self, messages: Sequence[LLMMessage], *, purpose: str, max_tokens: int,
        response_format_json: bool = False, job_id: uuid.UUID | None = None,
    ) -> LLMResult:
        profile = self._profile(purpose)
        if profile is None or self.settings.model_provider == "none":
            raise LLMUnavailable("model_unavailable: no model profile configured for " + purpose, reason="no_profile")
        estimate = sum(len(m.content) for m in messages) // 3 + max_tokens
        await self._check_budget(job_id, estimate)
        body = build_request_body(profile, messages, purpose=purpose, max_tokens=max_tokens,
                                  response_format_json=response_format_json)
        headers = {"Authorization": f"Bearer {profile.api_key}"} if profile.api_key else {}
        url = profile.base_url.rstrip("/") + "/chat/completions"
        attempts = self.settings.model_max_retries + 1
        last_error = "unknown"
        timed_out: list[bool] = []  # one entry per transport-level failure
        for attempt in range(attempts):
            started = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self.settings.model_timeout_seconds, transport=self.transport) as client:
                    response = await client.post(url, json=body, headers=headers)
                latency = int((time.perf_counter() - started) * 1000)
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = f"HTTP {response.status_code}"
                    await self._record(job_id=job_id, purpose=purpose, profile=profile, prompt=0, completion=0,
                                       cost=0.0, outcome=f"http_{response.status_code}", latency_ms=latency)
                    await asyncio.sleep(min(8.0, 0.5 * 2 ** attempt))
                    continue
                if response.status_code >= 400:
                    await self._record(job_id=job_id, purpose=purpose, profile=profile, prompt=0, completion=0,
                                       cost=0.0, outcome=f"http_{response.status_code}", latency_ms=latency)
                    raise LLMUnavailable(f"model endpoint rejected the request (HTTP {response.status_code})",
                                         reason="http_rejected", http_status=response.status_code)
                data = response.json()
                message = data["choices"][0]["message"]
                text = message["content"] or ""
                usage = data.get("usage") or {}
                prompt_tokens = int(usage.get("prompt_tokens", 0))
                completion_tokens = int(usage.get("completion_tokens", 0))
                reasoning_tokens, reasoning_present = _reasoning_usage(usage, message)
                cost = (prompt_tokens / 1000 * profile.input_cost_per_1k
                        + completion_tokens / 1000 * profile.output_cost_per_1k)
                await self._record(job_id=job_id, purpose=purpose, profile=profile, prompt=prompt_tokens,
                                   completion=completion_tokens, cost=cost, outcome="ok", latency_ms=latency)
                return LLMResult(text=text, model=str(data.get("model") or profile.model), profile=profile.name,
                                 prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, latency_ms=latency,
                                 cost_usd=cost, raw_finish_reason=data["choices"][0].get("finish_reason"),
                                 reasoning_tokens=reasoning_tokens, reasoning_present=reasoning_present)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = type(exc).__name__
                timed_out.append(isinstance(exc, httpx.TimeoutException))
                await self._record(job_id=job_id, purpose=purpose, profile=profile, prompt=0, completion=0, cost=0.0,
                                   outcome="timeout" if isinstance(exc, httpx.TimeoutException) else "transport_error",
                                   latency_ms=int((time.perf_counter() - started) * 1000))
                await asyncio.sleep(min(8.0, 0.5 * 2 ** attempt))
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise LLMUnavailable(f"model response malformed: {type(exc).__name__}",
                                     reason="malformed_response") from exc
        message_text = f"model_unavailable after {attempts} attempt(s): {last_error}"
        if timed_out and len(timed_out) == attempts and all(timed_out):
            raise LLMTimeout(message_text, reason="timeout")
        raise LLMUnavailable(message_text, reason="upstream_error")


_provider: OpenAICompatibleProvider | None = None


def llm_provider() -> OpenAICompatibleProvider:
    global _provider
    if _provider is None or _provider.settings is not get_settings():
        _provider = OpenAICompatibleProvider()
    return _provider


def set_llm_provider(provider: OpenAICompatibleProvider | None) -> None:
    global _provider
    _provider = provider
