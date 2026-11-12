# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Replay fidelity: the full failure signature is matched and POST bodies are replayed exactly."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from ghosttrace.reproduction.manifest import replay_body
from ghosttrace.reproduction.service import classify, matches
from ghosttrace.runner.protocol import FailureSignature, HttpRequestSpec, RunOutcome

SIG = FailureSignature(exception_type="KeyError", http_status=500, route="/orders/1001",
                       top_frame_function="build_order_view", top_frame_file="src/support_target/order_api/repository.py")


def run(i: int = 0, **kw: Any) -> RunOutcome:
    base: dict[str, Any] = dict(run_index=i, route="/orders/1001", http_status=500, exception_type="KeyError",
                                top_frame_function="build_order_view",
                                top_frame_file="/app/src/support_target/order_api/repository.py", duration_ms=1)
    base.update(kw)
    return RunOutcome(**base)


# ------------------------------------------------------------------ signature matching
def test_full_signature_matches_across_path_roots() -> None:
    assert matches(run(), SIG)
    assert matches(run(top_frame_file="/usr/lib/python3.12/site-packages/support_target/order_api/repository.py"), SIG)
    assert matches(run(route="/orders/1001/"), SIG) and matches(run(route="/orders/1001?x=1"), SIG)


@pytest.mark.parametrize("change", [
    {"route": "/orders/2002"},
    {"route": None},                                   # replay did not report the route
    {"top_frame_file": "/app/src/support_target/order_mcp/repository.py"},
    {"top_frame_file": "/app/other/repository.py"},    # basename collision only
    {"top_frame_file": None},
    {"top_frame_function": "other"},
    {"exception_type": "ValueError"},
    {"http_status": 503},
])
def test_any_signature_field_mismatch_is_not_a_match(change: dict[str, Any]) -> None:
    assert not matches(run(**change), SIG)


def test_route_and_file_mismatches_cannot_count_as_reproduced() -> None:
    assert classify([run(i) for i in range(3)], SIG, 3) == "reproduced"
    assert classify([run(i, route="/orders/2002") for i in range(3)], SIG, 3) == "not_reproduced"
    assert classify([run(0), run(1), run(2, top_frame_file="/app/x.py")], SIG, 3) == "flaky"


def test_unset_signature_fields_are_not_required() -> None:
    sig = FailureSignature(exception_type="KeyError", http_status=500)
    assert matches(run(route=None, top_frame_file=None), sig)


# ------------------------------------------------------------------ request body
def test_post_replays_need_their_exact_body_and_get_carries_none() -> None:
    with pytest.raises(ValueError, match="POST replays need the exact JSON body"):
        HttpRequestSpec(method="POST", path="/refunds", identity_ref="seed:demo-ada")
    with pytest.raises(ValueError, match="GET replays carry no body"):
        HttpRequestSpec(method="GET", path="/orders/1", identity_ref="seed:demo-ada", json_body={"a": 1})
    with pytest.raises(ValueError, match="exceeds"):
        HttpRequestSpec(method="POST", path="/refunds", identity_ref="seed:demo-ada", json_body={"x": "y" * 20_000})
    ok = HttpRequestSpec(method="POST", path="/refunds", identity_ref="seed:demo-ada", json_body={"order_id": 1001})
    assert ok.json_body == {"order_id": 1001}


def test_post_body_only_comes_from_a_matching_catalogue_scenario(monkeypatch: pytest.MonkeyPatch) -> None:
    from ghosttrace.reproduction import manifest
    from ghosttrace.reproduction.scenarios import FaultScenario

    def scenario(request: dict[str, Any]) -> FaultScenario:
        return FaultScenario(id="GT-F099", title="t", service="order-api", kind="code_patch", ttl_seconds=60,
                             request=request, tests={}, restore={})

    catalogue = {"GT-F099": scenario({"method": "POST", "path": "/refunds", "identity_ref": "seed:demo-ada",
                                      "json_body": {"order_id": 1001, "reason": "damaged"}}),
                 "GT-F098": scenario({"method": "POST", "path": "/refunds", "identity_ref": "seed:demo-ada"})}
    monkeypatch.setattr(manifest, "load_scenarios", lambda: catalogue)
    assert replay_body("GT-F099", "POST", "/refunds") == {"order_id": 1001, "reason": "damaged"}
    assert replay_body("GT-F099", "POST", "/refunds/2") is None   # different path
    assert replay_body("GT-F099", "GET", "/refunds") is None      # different method
    assert replay_body("GT-F098", "POST", "/refunds") is None     # scenario without a body
    assert replay_body(None, "POST", "/refunds") is None          # no scenario: refused upstream


# ------------------------------------------------------------------ sandbox probe (target client)
def test_probe_sends_the_body_and_reports_the_route(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import httpx
    from support_target.client import probe

    sent: dict[str, Any] = {}

    def fake_request(method: str, url: str, **kw: Any) -> httpx.Response:
        sent.update(method=method, url=url, **kw)
        return httpx.Response(201, json={"ok": True})

    monkeypatch.setattr(probe.httpx, "request", fake_request)
    body = {"order_id": 1001, "reason": "破损"}
    encoded = base64.b64encode(json.dumps(body).encode()).decode()
    assert probe.main(["POST", "/refunds", "demo-ada", "--json-b64", encoded]) == 0
    assert sent["method"] == "POST" and sent["json"] == body and sent["url"].endswith("/refunds")
    assert json.loads(capsys.readouterr().out) == {"route": "/refunds", "status": 201}
    sent.clear()
    assert probe.main(["GET", "/orders/1001", "demo-ada"]) == 0
    assert "json" not in sent


@pytest.mark.parametrize("argv", [["POST", "/refunds", "demo-ada"], ["GET", "/x", "a", "--body", "e30="],
                                  ["GET", "/x"]])
def test_probe_rejects_incomplete_or_unknown_arguments(argv: list[str]) -> None:
    from support_target.client import probe

    with pytest.raises(SystemExit):
        probe.parse_args(argv)


def test_probe_body_mode_reports_only_allow_listed_health_fields(monkeypatch: pytest.MonkeyPatch,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """Lab checks read lab_fault_active from /health (lab-reliability spec, task 1.1)."""
    import httpx
    from support_target.client import probe

    def fake(method: str, url: str, **kw: Any) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok", "service": "order-api", "lab_fault_active": True,
                                         "secret": "must-not-print"}, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", fake)
    assert probe.main(["GET", "/health", "readiness", "--body"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"route": "/health", "status": 200,
                   "body": {"status": "ok", "service": "order-api", "lab_fault_active": True}}
    with pytest.raises(SystemExit):
        probe.main(["GET", "/orders/1001", "demo-ada", "--body"])
