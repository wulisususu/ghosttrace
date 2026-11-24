#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Lab-host experiment driver (lab-reliability spec, task 3.1). Run as root on the lab host.

Drives the public GhostTrace API exactly like an operator, generates real traffic, and writes one
JSON evidence file per run, including failed runs (they are evidence, never dropped). Standard
library only; tokens are read from /opt/ghosttrace/.env at run time and never printed.

    python3 scripts/lab/driver.py gt-f003 --run 1        # inject → 503 traffic → R12 → restore → 200
    python3 scripts/lab/driver.py gt-f002 --run 1        # inject → agent tool refused → R11 → restore → tool ok
    python3 scripts/lab/driver.py ai-prepare --run 1     # GT-F001 → LLM diagnosis → LLM patch → verified; STOPS
    python3 scripts/lab/driver.py mcp-prepare --run 1    # GT-F002 → R11 → MCP replay → LLM config patch → verified; STOPS
    python3 scripts/lab/driver.py drill-prepare --run 1  # GT-F001 → health drill patch → verified; STOPS
    python3 scripts/lab/driver.py finish --kind ai --run 1  # only with --no-wait: prepare otherwise waits for the
                                                         # OWNER's apply and runs finish itself, before the TTL
    python3 scripts/lab/driver.py rca-trial --run 1 [--label rca-probe]  # GT-F001 → LLM RCA → restore (usage only)
    python3 scripts/lab/driver.py rca-trial --run 1 --label rca-v4       # same, FAIL if any other location is accepted

``ai-prepare`` and ``drill-prepare`` stop at ``awaiting_approval``: approval and apply-to-lab are
human decisions taken in the console (approver role). This script has no approve command.
"""

from __future__ import annotations

import argparse
import json
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

API = "http://127.0.0.1:8080/api/v1"
AGENT = "http://127.0.0.1:8103"
CP_ENV = Path("/opt/ghosttrace/.env")
LAB_ENV = Path("/opt/ghosttrace/deploy/lab-host/.env")
DRILL = Path(__file__).resolve().parents[2] / "examples" / "customer-support-agent" / "drills" / "health-drill.patch"
STATE = Path("/var/lib/ghosttrace-evidence")
MAX_PATCH_VERSIONS = 3


def env_file(path: Path) -> dict[str, str]:
    return dict(line.rstrip("\n").split("=", 1) for line in path.read_text().splitlines() if "=" in line
                and not line.startswith("#"))


_TOKENS: dict[str, str] = {}


def token(who: str) -> str:
    """Read at first use (not import), so the pure checks below can be tested off the lab host."""

    if not _TOKENS:
        _TOKENS.update({g.split(":")[0]: g.split(":", 2)[2] for g in env_file(CP_ENV)["GHOSTTRACE_TOKENS"].split(",")})
    return _TOKENS[who]


class Failed(RuntimeError):
    pass


class Run:
    def __init__(self, kind: str, run: str) -> None:
        self.kind, self.run = kind, run
        # Idempotency keys must be unique per execution: a re-used run number (e.g. a second rehearsal #1)
        # with the old key would replay or refuse the earlier request (found on 2026-11-22).
        self.nonce = secrets.token_hex(3)
        self.path = STATE / f"{kind}-{run}.json"
        self.facts: dict[str, Any] = {"kind": kind, "run": run, "started_at": now(), "steps": []}

    def step(self, name: str, **facts: Any) -> None:
        entry = {"step": name, "at": now(), **facts}
        self.facts["steps"].append(entry)
        print(f"[{self.kind} #{self.run}] {name}: {json.dumps(facts, default=str)[:600]}", flush=True)
        self.save()

    def save(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.facts, indent=1, default=str))

    def finish(self, result: str, **facts: Any) -> None:
        self.facts.update(result=result, ended_at=now(), **facts)
        self.save()
        print(f"[{self.kind} #{self.run}] RESULT {result} -> {self.path}", flush=True)


def now() -> str:
    return datetime.now(UTC).isoformat()


def call(method: str, path: str, who: str = "operator", body: Any = None, key: str | None = None,
         ok: tuple[int, ...] = (200, 201, 202), base: str = API, headers: dict[str, str] | None = None) -> Any:
    if base not in (API, AGENT):
        raise ValueError(f"refusing base URL {base}")
    req = urllib.request.Request(base + path, method=method,  # noqa: S310 (fixed http://127.0.0.1 bases only)
                                 data=None if body is None else json.dumps(body).encode())
    req.add_header("Content-Type", "application/json")
    if base == API:
        req.add_header("Authorization", f"Bearer {token(who)}")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if key:
        req.add_header("Idempotency-Key", key)
    try:
        with urllib.request.urlopen(req, timeout=240) as r:  # noqa: S310 (fixed http://127.0.0.1 bases only)
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        data = json.loads(raw or b"null")
    except ValueError:
        data = {"_raw": raw[:300].decode("utf-8", "replace")}
    if status not in ok:
        raise Failed(f"{method} {path} -> {status}: {json.dumps(data)[:500]}")
    return data


def wait(desc: str, fn: Any, done: Any, timeout: float = 900, every: float = 5) -> Any:
    start = time.time()
    while True:
        value = fn()
        if done(value):
            return value
        if time.time() - start > timeout:
            raise Failed(f"timeout ({int(timeout)}s) waiting for {desc}: {json.dumps(value, default=str)[:400]}")
        time.sleep(every)


def lab_docker(*args: str) -> subprocess.CompletedProcess[str]:
    uid = subprocess.check_output(["id", "-u", "ghosttrace-runner"], text=True).strip()
    return subprocess.run(["sudo", "-u", "ghosttrace-runner", "-H", "env", f"XDG_RUNTIME_DIR=/run/user/{uid}",
                           f"DOCKER_HOST=unix:///run/user/{uid}/docker.sock", "docker", *args],
                          capture_output=True, text=True, check=False)


def probe(path: str = "/orders/1001") -> dict[str, Any]:
    """One real request to the live Order API from inside the lab network (as the lab services see it)."""

    token = env_file(LAB_ENV)["SUPPORT_SERVICE_TOKEN"]
    out = lab_docker("run", "--rm", "--network", "ghosttrace-lab_lab-internal", "--user", "10001:10001",
                     "--cap-drop", "ALL", "--read-only", "-e", "SUPPORT_TEST_BASE_URL=http://order-api:8101",
                     "-e", f"SUPPORT_TEST_SERVICE_TOKEN={token}", "ghosttrace-lab/order-api:current",
                     "python", "-m", "support_target.client.probe", "GET", path, "demo-ada").stdout
    try:
        return dict(json.loads(out.strip().splitlines()[-1]))
    except (ValueError, IndexError):
        return {"status": None, "output": out[-200:]}


def chat(text: str, session: str) -> dict[str, Any]:
    out = call("POST", "/chat", body={"session_id": session, "message": text}, base=AGENT,
               headers={"X-Demo-Customer": "demo-ada"}, ok=(200, 500, 502, 503))
    # failed_tools: the agent's structured failure ({tool, error_class}); None when it gave none (e.g. HTTP 500).
    return ({k: out.get(k) for k in ("status", "task_id", "trace_id", "failed_tools")}
            | {"reply": str(out.get("reply", ""))[:200]})


def fault_chats_check(chats: list[dict[str, Any]], tool: str | None, category: str | None) -> tuple[bool, dict[str, Any]]:
    """Strict check 1b (GT-F002): every fault chat failed, and failed because of the injected fault.

    The failure class must be the incident's (``dependency.connection_refused`` → ``connection_refused``) on
    the reproduced tool. A chat that failed for another reason — the agent unable to reach the MCP server
    (``mcp_unreachable``), an HTTP 500 without a task — does not count. Records written before the agent
    reported ``failed_tools`` (no chat carries the key) keep the original status-only check, marked legacy.
    """

    expected = category.rsplit(".", 1)[-1] if category else None
    if chats and not any("failed_tools" in c for c in chats):
        ok = all(c.get("status") == "failed" for c in chats) and bool(tool)
        return ok, {"chats": [c.get("status") for c in chats], "tool": tool, "legacy_record": True}

    def by_fault(c: dict[str, Any]) -> bool:
        failed = c.get("failed_tools") or []
        return (c.get("status") == "failed" and bool(failed) and all(f.get("error_class") == expected for f in failed)
                and any(f.get("tool") == tool for f in failed))

    ok = bool(chats) and bool(tool) and expected is not None and all(by_fault(c) for c in chats)
    return ok, {"chats": [[c.get("status"), [(f.get("tool"), f.get("error_class")) for f in c.get("failed_tools") or []]]
                          for c in chats], "tool": tool, "expected_error_class": expected}


def experiments() -> list[dict[str, Any]]:
    data = call("GET", "/lab/experiments")
    return list(data.get("items", data) if isinstance(data, dict) else data)


def inject(r: Run, scenario: str, ttl: int | None = None) -> dict[str, Any]:
    live = [e for e in experiments() if e["status"] not in ("restored", "failed", "cancelled")]
    if live:
        raise Failed(f"a live experiment exists ({live[0]['id']} {live[0]['scenario_id']} {live[0]['status']}); "
                     "restore it first")
    body: dict[str, Any] = {"scenario_id": scenario, **({"ttl_seconds": ttl} if ttl else {})}
    out = call("POST", "/lab/experiments", body=body, key=f"drv-{r.kind}-{r.run}-{r.nonce}-inject")
    e = wait("injection", lambda: call("GET", f"/lab/experiments/{out['resource_id']}"),
             lambda e: e["status"] in ("running", "failed", "needs_attention", "restore_failed", "restored"), 900)
    r.step("inject", experiment=e["id"], status=e["status"], mode=e["execution_mode"],
           attested=e["inject_result"].get("attested"), faulty_commit=e["inject_result"].get("faulty_commit"),
           checks=e["inject_result"].get("checks"), failure=e.get("failure_reason"))
    if e["status"] != "running":
        raise Failed(f"injection ended {e['status']}: {e.get('failure_reason')}")
    r.facts["experiment"] = e["id"]
    return e


def restore(r: Run, experiment_id: str) -> dict[str, Any]:
    call("POST", f"/lab/experiments/{experiment_id}/restore")
    e = wait("restore", lambda: call("GET", f"/lab/experiments/{experiment_id}"),
             lambda e: e["status"] in ("restored", "restore_failed", "needs_attention"), 900)
    r.step("restore", status=e["status"], restore_commit=e.get("restore_commit"),
           verified=e["restore_evidence"].get("restore_verified"), attested=e["restore_evidence"].get("attested"),
           checks=e["restore_evidence"].get("checks"), failure=e.get("failure_reason"),
           history=[h["to"] for h in e.get("history", [])])
    return e


def incident_for(r: Run, category: str, since: str) -> dict[str, Any]:
    inc = wait(f"{category} incident",
               lambda: [i for i in call("GET", "/incidents?limit=50")["items"]
                        if i.get("category") == category and i.get("state") == "open" and i["last_seen"] >= since],
               bool, 240, 10)[0]
    r.step("incident", id=inc["id"], category=inc["category"], title=inc.get("title"),
           workflow=inc.get("workflow_status"), first_seen=inc["first_seen"])
    r.facts["incident"] = inc["id"]
    return dict(inc)


def diagnose(r: Run, incident_id: str, *, use_llm: bool) -> dict[str, Any]:
    d = call("POST", f"/incidents/{incident_id}/diagnoses", body={"use_llm": use_llm, "force": True},
             key=f"drv-{r.kind}-{r.run}-{r.nonce}-diag")
    job = wait("diagnosis job", lambda: call("GET", f"/jobs/{d['job_id']}"),
               lambda j: j["status"] in ("succeeded", "failed", "dead"), 600)
    if job["status"] != "succeeded":
        raise Failed(f"diagnosis job {job['status']}: {job.get('error')}")
    diag = call("GET", f"/diagnoses/{job['result']['diagnosis_id']}")
    top = (diag.get("hypotheses") or [{}])[0]
    r.step("diagnosis", id=diag["id"], assessment=diag["assessment"], category=diag["category"],
           generated_by=diag["generated_by"], rule=top.get("rule_id"), location=top.get("code_location"),
           llm={k: (diag.get("llm") or {}).get(k) for k in ("status", "model", "finish_reason", "completion_tokens")},
           hypotheses=[{k: h.get(k) for k in ("source", "rule_id", "support_level")} |
                       {"accepted": (h.get("validation") or {}).get("accepted")} for h in diag.get("hypotheses", [])])
    r.facts["diagnosis"] = diag["id"]
    return dict(diag)


# ---------------------------------------------------------------- GT-F003 / GT-F002


def gt_f003(r: Run) -> None:
    before = probe()
    r.step("baseline_probe", **before)
    started = now()
    e = inject(r, "GT-F003")
    try:
        r.step("fault_probes", probes=[probe() for _ in range(3)])
        inc = incident_for(r, "dependency.unavailable", started)
        diag = diagnose(r, inc["id"], use_llm=False)
        if diag["category"] != "dependency.unavailable":
            raise Failed(f"expected R12 / dependency.unavailable, got {diag['category']}")
    finally:
        restored = restore(r, e["id"])
    after = probe()
    r.step("after_probe", **after)
    ok = restored["status"] == "restored" and after.get("status") == 200
    r.finish("PASS" if ok else "FAIL")


def gt_f002(r: Run) -> None:
    r.step("baseline_chat", **chat("What is the shipping status of order 1001?", f"f002-{r.run}-base"))
    started = now()
    e = inject(r, "GT-F002")
    try:
        r.step("fault_chats", chats=[chat("What is the shipping status of order 1001?", f"f002-{r.run}-f{i}")
                                     for i in range(3)])
        inc = incident_for(r, "dependency.connection_refused", started)
        diag = diagnose(r, inc["id"], use_llm=False)
        if diag["category"] != "dependency.connection_refused":
            raise Failed(f"expected R11 / dependency.connection_refused, got {diag['category']}")
    finally:
        restored = restore(r, e["id"])
    after = chat("What is the shipping status of order 1001?", f"f002-{r.run}-after")
    r.step("after_chat", **after)
    ok = restored["status"] == "restored" and after.get("status") == "succeeded"
    r.finish("PASS" if ok else "FAIL")


# ---------------------------------------------------------------- repair loops (stop before approval)


def gt_f001_to_reproduction(r: Run, *, use_llm: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    started = now()
    inject(r, "GT-F001")
    r.step("fault_probes", probes=[probe() for _ in range(3)])
    inc = incident_for(r, "application.code_exception", started)
    diag = diagnose(r, inc["id"], use_llm=use_llm)
    reproduce(r, inc)
    return inc, diag


def reproduce(r: Run, inc: dict[str, Any]) -> dict[str, Any]:
    rep = call("POST", f"/incidents/{inc['id']}/reproductions", body={}, key=f"drv-{r.kind}-{r.run}-{r.nonce}-repro")
    rep = wait("reproduction", lambda: call("GET", f"/reproductions/{rep['resource_id']}"),
               lambda x: x["status"] in ("completed", "failed"), 1200, 10)
    r.step("reproduction", id=rep["id"], result=rep["result"], mode=rep["execution_mode"],
           source_commit=rep["source_commit"], input=(rep.get("manifest") or {}).get("input"),
           runs=[(x.get("route"), x.get("http_status"), x.get("exception_type")) for x in rep["runs"]])
    if rep["result"] != "reproduced" or rep["execution_mode"] != "real":
        raise Failed(f"reproduction {rep['result']}/{rep['execution_mode']}")
    return dict(rep)


def verify(r: Run, patch: dict[str, Any]) -> dict[str, Any]:
    v = call("POST", f"/patches/{patch['id']}/verifications", key=f"drv-{r.kind}-{r.run}-{r.nonce}-verify-v{patch['version']}")
    ver = wait("verification", lambda: call("GET", f"/verifications/{v['resource_id']}"),
               lambda x: x["status"] == "completed", 2400, 15)
    r.step("verification", patch=patch["id"], version=patch["version"], id=ver["id"], result=ver["result"],
           verified=ver["verified"], mode=ver["execution_mode"], reasons=ver["reasons"][:4],
           before=[ver["before"].get(k) for k in ("passed", "failed")], after=[ver["after"].get(k) for k in ("passed", "failed")],
           regression=[ver["regressions"].get(k) for k in ("passed", "failed")],
           attestation=(ver["report"].get("facts") or {}).get("attestation"))
    return dict(ver)


def show_patch(r: Run, patch: dict[str, Any]) -> None:
    prov = patch.get("model_provenance") or {}
    r.step("patch", id=patch["id"], version=patch["version"], status=patch["status"], digest=patch["diff_digest"],
           generated_by=prov.get("generated_by"), model=prov.get("model"), prompt=patch.get("prompt_version"),
           files=patch["files"], risk=patch["risk_level"], violations=(patch.get("risk") or {}).get("violations"),
           feedback=prov.get("verification_feedback"), basis=prov.get("diagnosis_basis"),
           attempts=[{k: a.get(k) for k in ("attempt", "accepted", "finish_reason", "errors")} for a in prov.get("attempts", [])],
           rationale=(patch.get("rationale") or "")[:400], diff=patch.get("diff_text"))


REHEARSAL = False  # --rehearsal: stop at awaiting_approval, then restore the experiment (nothing is approved)
CHAIN_FINISH = True  # --no-wait: stop at awaiting_approval and leave `finish` to a separate call


def awaiting(r: Run, inc: dict[str, Any], patch: dict[str, Any]) -> None:
    state = call("GET", f"/incidents/{inc['id']}")
    r.facts.update(patch=patch["id"], awaiting_since=now())
    r.step("awaiting_approval", incident=inc["id"], workflow=state.get("workflow_status"), patch=patch["id"],
           version=patch["version"], digest=patch["diff_digest"])
    if REHEARSAL:
        restore(r, r.facts["experiment"])
        r.finish("REHEARSAL_OK", note="reached awaiting_approval; not approved; experiment restored")
        return
    r.finish("AWAITING_APPROVAL", next="owner: approve and apply this patch in the console; this process waits "
             "for the apply and runs `finish` itself" if CHAIN_FINISH else "owner: approve and apply, then run `finish`")
    if CHAIN_FINISH:  # no operator step between the owner's apply and the evidence (GT-F002 run 1)
        finish(r)


def ai_prepare(r: Run) -> None:
    inc, diag = gt_f001_to_reproduction(r, use_llm=True)
    llm_patch_until_verified(r, inc, diag)


MCP_QUESTION = "What is the shipping status of order 1001?"
POLICY_FILE = Path(__file__).resolve().parents[2] / "policies" / "tools.yaml"


def agent_prompts(path: Path = POLICY_FILE) -> dict[str, str]:
    """tool -> the owner-declared customer question (``ghosttrace.agent_prompt``) that exercises it end to end."""

    import yaml  # read at first use: the pure checks are tested without the lab host

    doc = yaml.safe_load(path.read_text()) or {}
    out: dict[str, str] = {}
    for entry in doc.get("essential_tools") or []:
        prompt = (entry.get("ghosttrace") or {}).get("agent_prompt")
        if entry.get("id") and isinstance(prompt, str) and prompt.strip():
            out[str(entry["id"])] = prompt.strip()
    return out


def failed_tools_of(alerts: list[dict[str, Any]]) -> list[str]:
    """Every tool named by the incident's alerts, at every level (primary and correlated), by first failure."""

    seen: list[str] = []
    for a in sorted(alerts, key=lambda x: str(x.get("starts_at"))):
        op = str(a.get("failed_operation") or "")
        if op.startswith("tool:") and op[5:] not in seen:
            seen.append(op[5:])
    return seen


def agent_tool_chats(tools: list[str], prompts: dict[str, str], run: str) -> dict[str, Any]:
    """After the apply, one real customer chat per failed tool, so the agent's own alerts for that tool can
    close on its own linked success. A tool with no declared question is left unproven (its alerts stay open)."""

    chats = [{"tool": t, **chat(prompts[t], f"mcp-{run}-tool-{i}")} for i, t in enumerate(tools) if t in prompts]
    return {"chats": chats, "unproven": [{"tool": t, "reason": "no ghosttrace.agent_prompt declared"}
                                         for t in tools if t not in prompts]}


def mcp_prepare(r: Run) -> None:
    """GT-F002 repair loop (mcp-config-repair spec, task 7): stops at awaiting_approval like ai-prepare."""

    r.step("baseline_chat", **chat(MCP_QUESTION, f"mcp-{r.run}-base"))
    started = now()
    e = inject(r, "GT-F002", ttl=1800)  # config faults may run up to the code-fault TTL; approval needs the time
    try:
        r.step("fault_chats", chats=[chat(MCP_QUESTION, f"mcp-{r.run}-f{i}") for i in range(3)])
        inc = incident_for(r, "dependency.connection_refused", started)
        diag = diagnose(r, inc["id"], use_llm=True)
        top = (diag.get("hypotheses") or [{}])[0]
        if diag["category"] != "dependency.connection_refused" or not (top.get("code_location") or {}).get("authorized"):
            raise Failed(f"expected R11 with an authorized config location, got {diag['category']} {top.get('code_location')}")
        reproduce(r, inc)
        llm_patch_until_verified(r, inc, diag)
    except Failed:
        restore(r, e["id"])  # never leave a failed run's fault live for the whole TTL
        raise


def llm_patch_until_verified(r: Run, inc: dict[str, Any], diag: dict[str, Any]) -> None:
    for n in range(1, MAX_PATCH_VERSIONS + 1):
        g = call("POST", f"/diagnoses/{diag['id']}/patches", key=f"drv-{r.kind}-{r.run}-{r.nonce}-gen{n}")
        job = wait("patch generation", lambda g=g: call("GET", f"/jobs/{g['job_id']}"),
                   lambda j: j["status"] in ("succeeded", "failed", "dead"), 700)
        if job["status"] != "succeeded":
            raise Failed(f"patch.generate {job['status']}: {job.get('error')}")
        patch = call("GET", f"/patches/{job['result']['patch_id']}")
        show_patch(r, patch)
        if patch["status"] != "proposed":
            continue  # gates refused it; the next generation sees the validator feedback
        if verify(r, patch)["verified"]:
            awaiting(r, inc, patch)
            return
    raise Failed(f"no verified LLM patch after {MAX_PATCH_VERSIONS} generations")


def drill_prepare(r: Run) -> None:
    inc, diag = gt_f001_to_reproduction(r, use_llm=False)
    patch = call("POST", f"/diagnoses/{diag['id']}/patches/manual",
                 body={"diff": DRILL.read_text(), "rationale": "ROLLBACK DRILL (drills/health-drill.patch): fixes GT-F001; "
                       "/health fails where telemetry export is configured. Expected: health_verified fails, rollback."})
    show_patch(r, patch)
    if patch["status"] != "proposed":
        raise Failed("the drill patch was refused by a gate")
    if not verify(r, patch)["verified"]:
        raise Failed("the drill patch did not verify in the sandbox")
    awaiting(r, inc, patch)


GT_F001_FILE = "src/support_target/order_api/repository.py"
ATTEMPT_KEYS = ("attempt", "status", "reason", "finish_reason", "max_tokens", "prompt_tokens", "completion_tokens",
                "reasoning_tokens", "reasoning_present", "content_empty", "latency_ms", "context_variant")


def rca_trial(r: Run) -> None:
    """GT-F001 → incident → one LLM RCA diagnosis → restore (llm-rca-empty-output-fix task 5.2 / 5.3).

    Records usage and validation outcomes only: no prompt, model output, reasoning text or secret.
    PASS = status ok and at least one accepted LLM hypothesis at the GT-F001 file.
    """

    started = now()
    e = inject(r, "GT-F001")
    try:
        r.step("fault_probes", probes=[probe() for _ in range(3)])
        inc = incident_for(r, "application.code_exception", started)
        diag = diagnose(r, inc["id"], use_llm=True)
        llm = diag.get("llm") or {}
        llm_h = [h for h in diag.get("hypotheses", []) if h.get("source") == "llm"]
        accepted_at = [(h.get("code_location") or {}).get("file") for h in llm_h
                       if (h.get("validation") or {}).get("accepted")]
        r.step("rca", status=llm.get("status"), reason=llm.get("reason"), model=llm.get("model"),
               prompt_version=llm.get("prompt_version"), rca_reasoning=llm.get("rca_reasoning"),
               prompt_tokens=llm.get("prompt_tokens"), completion_tokens=llm.get("completion_tokens"),
               reasoning_tokens=llm.get("reasoning_tokens"), latency_ms=llm.get("latency_ms"),
               context_truncated=llm.get("context_truncated"), context_files=llm.get("context_files"),
               attempts=[{k: a.get(k) for k in ATTEMPT_KEYS} for a in llm.get("attempts", [])],
               error=llm.get("error"), generated_by=diag.get("generated_by"), agreement=llm.get("agreement"),
               llm_hypotheses=[{"accepted": (h.get("validation") or {}).get("accepted"),
                                "reasons": (h.get("validation") or {}).get("reasons"),
                                "notes": (h.get("validation") or {}).get("notes"),
                                "file": (h.get("code_location") or {}).get("file"),
                                "line": (h.get("code_location") or {}).get("line")} for h in llm_h])
        verdict = "PASS" if llm.get("status") == "ok" and GT_F001_FILE in accepted_at else "FAIL"
        wrong = sorted({str(f) for f in accepted_at if f and f != GT_F001_FILE})
        if r.kind == "rca-v4" and wrong:
            # rca-causal-evidence spec: an accepted hypothesis anywhere but the failing frame is a wrong root cause.
            r.step("wrong_root_cause_accepted", files=wrong)
            verdict = "FAIL"
    finally:
        restored = restore(r, e["id"])
    r.facts["mode"] = "real"
    r.finish(verdict if restored["status"] == "restored" else "FAIL",
             restore_ok=restored["status"] == "restored")


STABLE_SECONDS = 60  # incident_recovery_stable_seconds (config default; vendored LayerTrace recovery gate)
AUTOMATED = ("ghosttrace:", "runner:", "agent:", "job-executor:")


def ts(value: Any) -> datetime | None:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None


TOOL_SUCCESS_TYPES = ("tool.succeeded", "tool.completed", "tool.recovered")


def related_alerts(incident_id: str | None, since: datetime | None, until: datetime | None) -> list[dict[str, Any]]:
    """Alerts of *other* incidents that started during this run (from the inject until the restore request)."""

    if since is None:
        raise Failed("the run records no inject time")
    out: list[dict[str, Any]] = []
    for item in call("GET", "/incidents?limit=100")["items"]:
        if item["id"] == incident_id or (ts(item.get("last_seen")) or since) < since:
            continue
        for a in call("GET", f"/incidents/{item['id']}").get("alerts", []):
            start = ts(a.get("starts_at"))
            if start is not None and start >= since and (until is None or start < until):
                out.append({**a, "incident": item["id"]})
    return out


def _ok_server_span(ev: dict[str, Any] | None) -> bool:
    status = (ev or {}).get("http_status")
    return bool(ev) and ev.get("type") == "span.ended" and ev.get("span_kind") == "server" \
        and isinstance(status, int) and 200 <= status < 400


def alert_recovery_problems(alert: dict[str, Any], requested: datetime | None) -> list[str]:
    """Why one alert (primary or correlated, any level) was not closed by a success of its own failed operation
    after this run's apply. Checked against the stored recovery event, not only the alert's annotations
    (GT-F002 run 3: correlated get_order alerts closed with their track_shipping primary)."""

    problems: list[str] = []
    notes = alert.get("annotations") or {}
    op, service = alert.get("failed_operation"), alert.get("failed_service")
    starts, ends = ts(alert.get("starts_at")), ts(alert.get("ends_at"))
    if alert.get("state") != "resolved" or ends is None:
        return [f"state {alert.get('state')}"]
    if not op or not service:
        problems.append("names no failed operation")
    if notes.get("resolved_with"):
        problems.append(f"resolved with alert {notes['resolved_with']}, not by its own evidence")
    if notes.get("recovery_operation") != op or notes.get("recovery_service") != service:
        problems.append(f"recovery {notes.get('recovery_service')}/{notes.get('recovery_operation')} != {service}/{op}")
    evidence = alert.get("recovery_evidence") or {}
    ev, span = evidence.get("event"), evidence.get("linked_span")
    if not ev:
        return [*problems, "no stored recovery event"]
    at = ts(ev.get("occurred_at"))
    if at != ends:
        problems.append(f"closed at {ends}, recovery event at {at}")
    if at is None or starts is None or at <= starts:
        problems.append("recovery event not after the alert started")
    if requested is None or at is None or at < requested:
        problems.append("recovery event before this run's apply")
    if ev.get("service") != service or ev.get("operation") != op:
        problems.append(f"recovery event is {ev.get('service')}/{ev.get('operation')}")
    if ev.get("type") in TOOL_SUCCESS_TYPES:  # a caller's tool success needs the tool server's span in its trace
        if not _ok_server_span(span) or span.get("operation") != op or span.get("trace_id") != ev.get("trace_id"):
            problems.append("tool success without a linked 2xx/3xx server span of the same tool and trace")
    elif not _ok_server_span(ev):
        problems.append(f"recovery event {ev.get('type')} is not a 2xx/3xx server span")
    return problems


def strict_checks(facts: dict[str, Any], *, owner_probe_at: str | None, kind: str = "ai") -> dict[str, Any]:
    """The owner's strict closed-loop acceptance (2026-11-23), checked against the live API and this run's
    evidence. Every check records the values it compared; the verdict is STRICT_PASS only if all hold."""

    steps: dict[str, list[dict[str, Any]]] = {}
    for s in facts.get("steps", []):
        steps.setdefault(s["step"], []).append(s)
    last = lambda name: (steps.get(name) or [{}])[-1]  # noqa: E731
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: Any, **values: Any) -> None:
        checks.append({"name": name, "ok": bool(ok), **values})

    inject = (steps.get("inject") or [{}])[0]
    check("1_fault_injected_real", inject.get("mode") == "real" and inject.get("attested") and inject.get("status") == "running",
          mode=inject.get("mode"), attested=inject.get("attested"), faulty_commit=inject.get("faulty_commit"))
    mcp = kind == "mcp"
    if mcp:  # GT-F002: the agent's tool call is refused; the failed operation is the MCP tool
        chats = last("fault_chats").get("chats") or []
        tool = ((last("reproduction").get("input") or {}).get("tool"))
        failed_route = f"mcp:{tool}" if tool else None
        detected = (steps.get("incident") or [{}])[0]  # the detection step (finish records a later one)
        ok, values = fault_chats_check(chats, tool, detected.get("category"))
        check("1_agent_tool_calls_failed", ok, **values)
    else:
        probes = last("fault_probes").get("probes") or []
        failed_route = next((p.get("route") for p in probes if p.get("status") == 500), None)
        check("1_order_api_http_500", failed_route is not None, probes=[(p.get("route"), p.get("status")) for p in probes])

    patch_id, incident_id = facts.get("patch"), facts.get("incident")
    try:
        incident = call("GET", f"/incidents/{incident_id}")
        patch = call("GET", f"/patches/{patch_id}")
        applies = call("GET", f"/patches/{patch_id}/lab-applies")
        apply = call("GET", f"/lab-applies/{applies[0]['id']}") if applies else {}
        approvals = call("GET", f"/patches/{patch_id}/approvals")
        experiment = call("GET", f"/lab/experiments/{facts.get('experiment')}")
        verifications = call("GET", f"/patches/{patch_id}/verifications")
    except Failed as exc:
        check("api_readable", False, error=str(exc)[:300])
        return {"verdict": "STRICT_FAIL", "checks": checks}

    restore_requested = next((ts(h["at"]) for h in experiment.get("history", []) if h["to"] == "restore_requested"), None)
    try:  # alerts this run's fault raised in other incidents (run 3: the agent's R3 tool.failure incident)
        others = related_alerts(incident_id, ts(inject.get("at")), restore_requested)
    except Failed as exc:
        check("api_readable", False, error=str(exc)[:300])
        return {"verdict": "STRICT_FAIL", "checks": checks}
    history = {h["to"]: ts(h["at"]) for h in apply.get("history", [])}
    requested, recovered = history.get("requested"), history.get("business_recovered")
    alerts = incident.get("alerts", [])  # every level: primary and correlated (GT-F002 run 3)
    primary = [a for a in alerts if not a.get("correlated")]
    ends = [ts(a.get("ends_at")) for a in alerts]
    resolved_at = ts(incident.get("resolved_at"))

    check("2_alerts_fired_and_incident_open_until_apply",
          bool(primary) and requested is not None and all(e is not None and e >= requested for e in ends)
          and resolved_at is not None and resolved_at >= requested,
          alerts=[(a["rule_id"], a["starts_at"], a.get("ends_at"), bool(a.get("correlated"))) for a in alerts],
          apply_requested=str(requested), incident_resolved_at=str(resolved_at))
    diag = last("diagnosis")
    location = diag.get("location") or {}
    config_ok = (not mcp) or (diag.get("rule") == "R11" and location.get("file") == "deploy/lab.env"
                              and location.get("authorized") and patch.get("files") == ["deploy/lab.env"])
    check("3_llm_root_cause_and_patch",
          "llm" in str(diag.get("generated_by")) and (diag.get("llm") or {}).get("status") == "ok"
          and (patch.get("model_provenance") or {}).get("generated_by") == "llm" and config_ok,
          diagnosis_generated_by=diag.get("generated_by"), llm_status=(diag.get("llm") or {}).get("status"),
          patch_generated_by=(patch.get("model_provenance") or {}).get("generated_by"), rule=diag.get("rule"),
          location=f"{location.get('file')}:{location.get('line')}", patch_files=patch.get("files"))
    repro = last("reproduction")
    verified = next((v for v in verifications if v.get("verified")), {})
    check("4_sandbox_reproduction_and_verification",
          repro.get("mode") == "real" and repro.get("result") == "reproduced" and verified.get("execution_mode") == "real"
          and verified.get("result") == "PASSED",
          reproduction=(repro.get("result"), repro.get("mode")), verification=(verified.get("result"), verified.get("execution_mode")))
    approval = next((a for a in approvals if a.get("id") == apply.get("approval_id")), {})
    deadline = ts(experiment.get("deadline"))
    check("5_owner_approved_and_applied_before_deadline",
          approval and not str(approval.get("actor_id", "")).startswith(AUTOMATED) and approval.get("consumed_at")
          and deadline is not None and requested is not None and ts(approval.get("created_at")) <= deadline and requested <= deadline,
          approved_by=approval.get("actor_id"), approved_at=approval.get("created_at"), consumed_at=approval.get("consumed_at"),
          apply_requested=str(requested), deadline=experiment.get("deadline"))
    stages = {st.get("stage"): st for st in ((apply.get("acceptance") or {}).get("report") or {}).get("stages", [])}
    runs = (stages.get("business_recovered") or {}).get("runs") or []
    owner_probe = ts(owner_probe_at)
    after = last("after_apply")
    applied_ok = apply.get("status") == "business_recovered" and (apply.get("acceptance") or {}).get("attested")
    if mcp:  # replays of the tool through MCP on the redeployed order-mcp; then the agent task, before any restore
        after_chat = last("after_chat")
        chat_at = ts(after_chat.get("chat_at") or after_chat.get("at"))
        detail = (stages.get("business_recovered") or {}).get("detail") or {}
        tool_verdicts = detail.get("tools")  # spec mcp-recovery-evidence: one verdict per failed tool
        failed_tools = sorted(failed_tools_of(alerts))
        tool_chats = last("agent_tool_chats")
        asked = {c.get("tool"): c for c in tool_chats.get("chats") or []}
        chats_ok = (tool_chats.get("live_patch") is True and not tool_chats.get("unproven")
                    and set(asked) == set(failed_tools)
                    and all(c.get("status") == "succeeded" and c.get("failed_tools") == [] for c in asked.values())
                    and ts(tool_chats.get("chat_at")) is not None and restore_requested is not None
                    and ts(tool_chats.get("chat_at")) < restore_requested)
        if tool_verdicts is None:  # runs before the per-tool verdict: the reproduction's tool only
            replays_ok = bool(runs) and all(r.get("route") == failed_route and r.get("exit_code") == 0
                                            and not r.get("exception_type") for r in runs)
        else:
            replays_ok = bool(tool_verdicts) and all(v.get("ok") for v in tool_verdicts)
        check("6_mcp_tool_and_agent_task_succeed_after_fix",
              applied_ok and replays_ok and after_chat.get("status") == "succeeded" and after_chat.get("live_patch")
              and chat_at is not None and restore_requested is not None and chat_at < restore_requested and chats_ok,
              agent_tool_chats=[(t, c.get("status"), c.get("failed_tools")) for t, c in asked.items()],
              agent_tool_unproven=tool_chats.get("unproven", "no agent_tool_chats step"),
              apply_status=apply.get("status"), attested=(apply.get("acceptance") or {}).get("attested"),
              failed_tools=failed_tools, tool_verdicts=tool_verdicts, unproven=detail.get("unproven"),
              runner_replays=[(r.get("route"), r.get("exit_code"), r.get("exception_type")) for r in runs],
              agent_chat=after_chat.get("status"), agent_chat_live_patch=after_chat.get("live_patch"),
              agent_chat_at=str(chat_at), restore_requested=str(restore_requested))
    else:
        check("6_order_api_http_200_after_fix",
              applied_ok and runs and all(r.get("route") == failed_route and r.get("http_status") == 200 for r in runs)
              and (after.get("order") or {}).get("status") == 200
              and owner_probe is not None and restore_requested is not None and owner_probe < restore_requested,
              apply_status=apply.get("status"), attested=(apply.get("acceptance") or {}).get("attested"),
              runner_replays=[(r.get("route"), r.get("http_status")) for r in runs],
              driver_probe=(after.get("order") or {}).get("status"), driver_probe_at=owner_probe_at,
              restore_requested=str(restore_requested))
    # Every alert, at every level, must be closed by a success of *its own* failed operation (run 1: get_order never
    # was; run 3: correlated get_order alerts closed with their track_shipping primary), proven by the stored
    # recovery event, after this run's apply was requested (run 7's alerts were later closed by run 8's patched
    # container — a real recovery of the service, but not run 7's closed loop). GT-F001: the failed route itself.
    run_alerts = [*alerts, *others]
    problems = {a.get("id"): alert_recovery_problems(a, requested) for a in run_alerts}
    if not mcp:
        for a in run_alerts:
            if a.get("failed_operation") != f"route:{failed_route}":
                problems[a.get("id")].append(f"failed operation {a.get('failed_operation')} is not route:{failed_route}")
    check("7_alerts_closed_by_business_route_not_health",
          bool(primary) and not any(problems.values()),
          alerts=[{"incident": a.get("incident", incident_id), "rule": a.get("rule_id"),
                   "correlated": bool(a.get("correlated")), "failed": a.get("failed_operation"),
                   "service": a.get("failed_service"), "recovery": (a.get("annotations") or {}).get("recovery_operation"),
                   "ends_at": a.get("ends_at"), "problems": problems[a.get("id")]} for a in run_alerts],
          apply_requested=str(requested),
          recovered_by_other_instance=[(a.get("annotations") or {}).get("recovery_resource_id") != a.get("resource_id")
                                       for a in primary])
    window = (resolved_at - max(e for e in ends if e)).total_seconds() if resolved_at and ends and all(ends) else None
    check("8_resolved_after_recovery_and_stable_window",
          incident.get("workflow_status") == "resolved" and incident.get("state") == "resolved" and recovered is not None
          and resolved_at is not None and resolved_at >= recovered and window is not None and window >= STABLE_SECONDS,
          workflow=incident.get("workflow_status"), state=incident.get("state"), business_recovered=str(recovered),
          resolved_at=str(resolved_at), seconds_after_last_alert=window, stable_seconds=STABLE_SECONDS)
    restore = last("restore")
    check("8_lab_restored_verified_signed",
          restore.get("status") == "restored" and restore.get("verified") and restore.get("attested"),
          status=restore.get("status"), restore_verified=restore.get("verified"), attested=restore.get("attested"))
    return {"verdict": "STRICT_PASS" if all(c["ok"] for c in checks) else "STRICT_FAIL", "checks": checks,
            "checked_at": now()}


DEADLINE_MARGIN = 90  # seconds kept before the TTL for the driver's own restore (spec mcp-recovery-evidence)


def experiment_state(experiment_id: str) -> dict[str, Any]:
    return dict(call("GET", f"/lab/experiments/{experiment_id}"))


def seconds_left(e: dict[str, Any]) -> float:
    deadline = ts(e.get("deadline"))
    return (deadline - datetime.now(UTC)).total_seconds() if deadline else 0.0


def live(e: dict[str, Any]) -> bool:
    """The patched lab is still the one under test: the experiment runs and no restore was requested."""

    return e.get("status") == "running" and not any(h.get("to") == "restore_requested" for h in e.get("history", []))


def bounded_wait(r: Run, desc: str, fn: Any, done: Any, cap: float, every: float = 10) -> Any:
    """``wait`` that ends DEADLINE_MARGIN before the experiment's TTL; returns None when the time is up."""

    experiment = r.facts["experiment"]
    start = time.time()
    while True:
        value = fn()
        if done(value):
            return value
        left = seconds_left(experiment_state(experiment)) - DEADLINE_MARGIN
        if time.time() - start > cap or left <= 0:
            r.step("deadline", waiting_for=desc, seconds_left=round(left + DEADLINE_MARGIN), last=json.dumps(value, default=str)[:400])
            return None
        time.sleep(min(every, max(1.0, left)))


def live_check(r: Run, name: str, fn: Any) -> None:
    """Run a post-apply business check only on the live patched lab, bracketed by experiment reads.

    A check after the restore (or after the TTL) would see the restored baseline and prove nothing
    about the patch: it is recorded NOT_RUN instead (GT-F002 run 1)."""

    before = experiment_state(r.facts["experiment"])
    if not live(before) or seconds_left(before) <= 0:
        r.step(name, status="NOT_RUN", live_patch=False, reason=f"experiment {before.get('status')}, "
               f"{round(seconds_left(before))}s to deadline: the lab no longer runs the patch")
        return
    at = now()
    facts = fn()
    after = experiment_state(r.facts["experiment"])
    r.step(name, chat_at=at, live_patch=live(after), experiment_status=[before.get("status"), after.get("status")], **facts)


def finish(r: Run) -> None:
    """After the owner approved and applied: collect the business evidence on the live patched lab,
    within the experiment's TTL, then restore and record everything (spec mcp-recovery-evidence)."""

    previous = json.loads(r.path.read_text())
    r.facts = {**previous, "steps": previous["steps"]}
    patch_id = previous["patch"]
    r.facts.setdefault("experiment", previous.get("experiment"))
    e = experiment_state(r.facts["experiment"])
    if not live(e):
        r.step("finish_started_late", experiment_status=e.get("status"), deadline=e.get("deadline"),
               note="the experiment is no longer running; no post-apply check can observe the patch")
    applies = bounded_wait(r, "apply-to-lab by the owner", lambda: call("GET", f"/patches/{patch_id}/lab-applies"), bool, 3600, 10)
    if not applies:
        return incomplete(r, "the owner's apply-to-lab was not seen before the deadline")
    a = bounded_wait(r, "apply saga", lambda: call("GET", f"/lab-applies/{applies[0]['id']}"),
                     lambda x: x["status"] in ("business_recovered", "rolled_back", "aborted", "needs_attention", "simulated"),
                     3600, 5)
    if a is None:
        return incomplete(r, "the apply saga did not finish before the deadline")
    approval: dict[str, Any] = next((x for x in call("GET", f"/patches/{patch_id}/approvals") if x["id"] == a["approval_id"]), {})
    report = ((a.get("acceptance") or {}).get("report") or {})
    business = next((s for s in report.get("stages", []) if s.get("stage") == "business_recovered"), {})
    r.step("apply", id=a["id"], status=a["status"], history=[h["to"] for h in a["history"]],
           approved_by=approval.get("actor_id"), approved_at=approval.get("created_at"),
           stages=[{k: s.get(k) for k in ("stage", "ok", "error", "evidence_sha256")} | {
               "detail": {k: s.get("detail", {}).get(k) for k in ("method", "docker_health", "http_status", "tools", "unproven")}}
               for s in report.get("stages", [])],
           tool_verdicts=(business.get("detail") or {}).get("tools"), unproven=(business.get("detail") or {}).get("unproven"),
           recovery={k: (report.get("recovery") or {}).get(k) for k in ("ok", "commit", "error")},
           attested=(a.get("acceptance") or {}).get("attested"), consistency=a.get("lab"), last_error=a.get("last_error"))
    patch = call("GET", f"/patches/{patch_id}")
    probe_at = now()
    live_check(r, "after_apply", lambda: {"patch_status": patch["status"], "service_recovered": (patch.get("risk") or {})
                                          .get("lab_apply", {}).get("service_recovered"), "health": probe("/health"),
                                          "order": probe()})
    if r.kind == "mcp":  # before any restore: a restored lab has the right port and would answer regardless of the patch
        live_check(r, "after_chat", lambda: chat(MCP_QUESTION, f"mcp-{r.run}-after"))
        tools = failed_tools_of(call("GET", f"/incidents/{previous['incident']}").get("alerts", []))
        live_check(r, "agent_tool_chats", lambda: agent_tool_chats(tools, agent_prompts(), r.run))
    resolved = None
    if a["status"] == "business_recovered":
        resolved = bounded_wait(r, "incident resolved", lambda: call("GET", f"/incidents/{previous['incident']}"),
                                lambda i: i.get("workflow_status") == "resolved", 600, 10)
        inc = resolved or call("GET", f"/incidents/{previous['incident']}")
        r.step("incident", workflow=inc.get("workflow_status"), state=inc.get("state"), resolved_at=inc.get("resolved_at"),
               firing=[(x.get("rule_id"), x.get("failed_service"), x.get("failed_operation"), bool(x.get("correlated")))
                       for x in inc.get("alerts", []) if x.get("state") == "firing"])
    e = experiment_state(r.facts["experiment"])
    e = restore(r, r.facts["experiment"]) if e.get("status") in ("running",) else e
    if e.get("status") == "restored" and not any(s["step"] == "restore" for s in r.facts["steps"]):
        r.step("restore", status=e["status"], by=e.get("restore_requested_by"), reason=e.get("restore_reason"),
               verified=e["restore_evidence"].get("restore_verified"), attested=e["restore_evidence"].get("attested"))
    ok = (a["status"] == "business_recovered" and patch["status"] == "applied_to_lab") if r.kind in ("ai", "mcp") else (
        a["status"] == "rolled_back" and patch["status"] == "failed"
        and ((next((s for s in reversed(r.facts["steps"]) if s["step"] == "after_apply"), {}).get("health") or {})
             .get("status") == 200)
        and (patch.get("risk") or {}).get("lab_apply", {}).get("service_recovered") is True)
    if r.kind in ("ai", "mcp"):
        r.facts["strict"] = strict_checks(r.facts, owner_probe_at=probe_at, kind=r.kind)
        print(f"[{r.kind} #{r.run}] STRICT {r.facts['strict']['verdict']}: "
              + ", ".join(f"{c['name']}={'ok' if c['ok'] else 'FAIL'}" for c in r.facts["strict"]["checks"]), flush=True)
    not_run = [s["step"] for s in r.facts["steps"] if s.get("status") == "NOT_RUN"]
    if not_run or (r.kind in ("ai", "mcp") and ok and resolved is None):
        return incomplete(r, f"evidence not collected on the live patched lab: {not_run or ['incident resolved']}")
    r.finish("PASS" if ok and e["status"] == "restored" else "FAIL")


def incomplete(r: Run, reason: str) -> None:
    """Record what was not observed; never a PASS (spec mcp-recovery-evidence, requirement 5.3)."""

    e = experiment_state(r.facts["experiment"])
    if e.get("status") == "running":  # don't leave the fault live until the TTL
        e = restore(r, r.facts["experiment"])
    r.finish("NOT_COMPLETED", reason=reason, experiment_status=e.get("status"))


def strict_report(kind: str, run: str) -> None:
    """Re-check a finished run against the strict acceptance without touching its evidence file
    (writes <kind>-<run>-strict.json next to it)."""

    facts = json.loads((STATE / f"{kind}-{run}.json").read_text())
    after = next((s for s in reversed(facts.get("steps", [])) if s["step"] == "after_apply"), {})
    report = strict_checks(facts, owner_probe_at=after.get("probe_at") or after.get("at"), kind=kind)
    report["source"] = f"{kind}-{run}.json (unchanged) + live API"
    (STATE / f"{kind}-{run}-strict.json").write_text(json.dumps(report, indent=1, default=str))
    print(f"[{kind} #{run}] STRICT {report['verdict']}: "
          + ", ".join(f"{c['name']}={'ok' if c['ok'] else 'FAIL'}" for c in report["checks"]), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["gt-f003", "gt-f002", "ai-prepare", "mcp-prepare", "drill-prepare", "finish",
                                           "rca-trial", "strict-check"])
    parser.add_argument("--run", required=True)
    parser.add_argument("--label", choices=["rca-probe", "rca-llm", "rca-v3", "rca-v4"], default="rca-llm", help="for rca-trial")
    parser.add_argument("--kind", choices=["ai", "mcp", "drill"], help="for finish")
    parser.add_argument("--rehearsal", action="store_true", help="prepare actions: restore after awaiting_approval")
    parser.add_argument("--no-wait", action="store_true", help="prepare actions: stop at awaiting_approval (finish separately)")
    args = parser.parse_args()
    if args.action == "strict-check":  # read-only on the evidence file; never constructs a Run (which writes it)
        strict_report(args.kind or "ai", args.run)
        return 0
    kind = {"ai-prepare": "ai", "mcp-prepare": "mcp", "drill-prepare": "drill", "finish": args.kind or "",
            "rca-trial": args.label}.get(args.action, args.action)
    if not kind:
        parser.error("finish needs --kind ai|mcp|drill")
    global REHEARSAL, CHAIN_FINISH
    REHEARSAL = bool(args.rehearsal)
    CHAIN_FINISH = not args.no_wait
    if REHEARSAL:
        kind = f"rehearsal-{kind}"
    r = Run(kind, args.run)
    try:
        {"gt-f003": gt_f003, "gt-f002": gt_f002, "ai-prepare": ai_prepare, "mcp-prepare": mcp_prepare,
         "drill-prepare": drill_prepare,
         "finish": finish, "rca-trial": rca_trial}[args.action](r)
    except Failed as exc:
        r.finish("FAIL", error=str(exc))
        return 1
    return 0 if r.facts.get("result") in ("PASS", "AWAITING_APPROVAL", "REHEARSAL_OK") else 1  # NOT_COMPLETED → 1


if __name__ == "__main__":
    sys.exit(main())
