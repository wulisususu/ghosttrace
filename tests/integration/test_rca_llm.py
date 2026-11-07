# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""LLM-assisted RCA with a fake OpenAI-compatible endpoint (isolated external dependency).

The fake only stands in for the model vendor; validation, fusion, budgets,
retries and usage accounting are the real implementation.
"""

from __future__ import annotations

import json
import re

import httpx
import pytest
from sqlalchemy import select

from ghosttrace.config import set_settings
from ghosttrace.db.models import LLMUsage
from ghosttrace.rca.llm import OpenAICompatibleProvider, set_llm_provider
from ghosttrace.worker.main import drain
from tests.conftest import AUTH
from tests.integration.test_diagnosis import gt_f001_incident

pytestmark = [pytest.mark.pg, pytest.mark.integration]


@pytest.fixture(scope="session")
def lab_db(pg_server) -> str:  # type: ignore[no-untyped-def]
    return pg_server.create_database("gt_rca_lab")


def with_model(settings, transport, **overrides):  # type: ignore[no-untyped-def]
    value = settings.model_copy(update={"model_provider": "openai_compatible", "model_name": "fake-model",
                                        "model_base_url": "https://llm.example/v1", "model_api_key": None,
                                        "model_max_retries": 1, "model_timeout_seconds": 1.0, **overrides})
    set_settings(value)
    set_llm_provider(OpenAICompatibleProvider(value, transport=transport))
    return value


def completion(content: dict, usage=(900, 120)) -> httpx.Response:  # type: ignore[no-untyped-def]
    return httpx.Response(200, json={"model": "fake-model", "choices": [{"message": {"content": json.dumps(content)},
                                     "finish_reason": "stop"}], "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]}})


async def run_diagnosis(api, inc) -> dict:  # type: ignore[no-untyped-def,type-arg]
    r = await api.post(f"/api/v1/incidents/{inc['id']}/diagnoses", json={"use_llm": True},
                       headers={**AUTH["operator"], "Idempotency-Key": f"rca-{inc['id'][:12]}"})
    assert r.status_code == 202
    assert (await drain())[0]["status"] == "succeeded"
    job = (await api.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=AUTH["viewer"])).json()
    return (await api.get(f"/api/v1/diagnoses/{job['result']['diagnosis_id']}", headers=AUTH["viewer"])).json()


async def test_valid_llm_hypothesis_is_fused(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        prompt = body["messages"][1]["content"]
        ids = re.findall(r'"evidence_id": "([0-9a-f-]{36})"', prompt)
        line = int(re.search(r"lines around (\d+)", prompt).group(1))
        return completion({"hypotheses": [{
            "summary": "build_order_view reads a non-existent 'shipping_status' column",
            "category": "application.code_exception",
            "code_location": {"file": "src/support_target/order_api/repository.py", "line": line, "function": "build_order_view"},
            "supporting_evidence_ids": ids[:2], "contradicting_evidence_ids": [], "missing_evidence": [],
            "verification_method": "Replay GET /orders/1001 against the faulty commit", "risk_level": "low",
            "recommended_action": "use the tracking_status column"}]})

    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    with_model(settings, httpx.MockTransport(handler))
    d = await run_diagnosis(api, inc)
    assert d["generated_by"] == "rules_and_llm" and d["assessment"] == "supported"
    llm_h = [h for h in d["hypotheses"] if h["source"] == "llm"]
    assert llm_h and llm_h[0]["validation"]["accepted"] is True and llm_h[0]["source_type"] == "llm_inference"
    assert d["llm"]["agreement"] == "agrees_with_rules" and d["llm"]["prompt_tokens"] == 900
    prompt = seen[0]["messages"][1]["content"]
    assert "<<<UNTRUSTED_DATA" in prompt and "Authorization" not in prompt
    assert seen[0]["response_format"] == {"type": "json_object"} and seen[0]["temperature"] == 0
    usage = (await session.execute(select(LLMUsage))).scalars().all()
    assert [u.outcome for u in usage] == ["ok"]


async def test_hallucinated_evidence_and_paths_are_rejected(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return completion({"hypotheses": [
            {"summary": "it was the database", "category": "dependency.unavailable",
             "code_location": {"file": "/etc/passwd", "line": 1},
             "supporting_evidence_ids": ["00000000-0000-0000-0000-000000000000"],
             "verification_method": "rm -rf /", "risk_level": "high"},
        ]})

    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    with_model(settings, httpx.MockTransport(handler))
    d = await run_diagnosis(api, inc)
    assert d["generated_by"] == "rules_only" and d["assessment"] == "supported"
    reasons = d["llm"]["validation"][0]["reasons"]
    assert d["llm"]["validation"][0]["accepted"] is False
    assert any("do not exist" in r for r in reasons) and any("outside" in r for r in reasons)


async def test_model_timeouts_degrade_to_rules_only(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    with_model(settings, httpx.MockTransport(handler))
    d = await run_diagnosis(api, inc)
    assert d["llm"]["status"] == "model_unavailable" and d["generated_by"] == "rules_only"
    outcomes = [u.outcome for u in (await session.execute(select(LLMUsage))).scalars().all()]
    assert outcomes == ["timeout", "timeout"]  # 1 retry → 2 attempts, then rules-only


async def test_token_budget_is_enforced(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return completion({"hypotheses": []})

    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    with_model(settings, httpx.MockTransport(handler), model_job_token_budget=50)
    d = await run_diagnosis(api, inc)
    assert d["llm"]["status"] == "model_unavailable" and "budget" in d["llm"]["error"]
    assert calls == []


async def test_no_model_configured_is_explicit(api, session, lab_db, tmp_path, monkeypatch, settings) -> None:
    set_llm_provider(None)
    inc, *_ = await gt_f001_incident(api, session, lab_db, tmp_path, monkeypatch, settings)
    d = await run_diagnosis(api, inc)
    assert d["llm"]["status"] == "model_unavailable" and d["generated_by"] == "rules_only"
