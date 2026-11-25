#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""RL-04 acceptance driver: a real GhostTrace process against a real LayerTrace control plane.

Runs the steps of ``.kiro/specs/layertrace-live-acceptance/design.md`` (0-8; step 9,
cleanup, is recorded by the operator script) and writes redacted evidence:

* ``steps/NN-<name>.json``   every HTTP request/response of the step, with timings
* ``layertrace-raw/<tag>/``  raw LayerTrace responses the mapping is checked against
* ``mapping.json`` / ``mapping.md``  field-by-field comparison (requirement 2.2)
* ``timeline.jsonl``         what happened when (outage / recovery timeline)
* ``result.json``            PASS / FAIL / NOT_RUN per step (NOT_RUN is never PASS)
* ``SHA256SUMS``             written by ``finalize``

Tokens are read from files, replaced by ``***`` before anything is written, and the
finished evidence is scanned for them. LayerTrace is controlled through operator
hooks (argv strings, never a shell) so the same driver serves the VPS rehearsal (D1)
and the lab host (D2).

Usage::

    acceptance.py step0 --evidence DIR --gt-url URL --gt-token-file F
    acceptance.py run   --evidence DIR --gt-url URL --gt-token-file F --lt-url URL --lt-token-file F \
        --lt-alt-token-file F --sql-cmd "..." --lt-stop "..." --lt-start "..." --lt-start-alt "..."
    acceptance.py finalize --evidence DIR --secret-file F [--secret-file F ...]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

SCENARIO_FIRST = "story-host-pressure"
SCENARIO_SECOND = "story-oom"
ALLOWED_PROVENANCE = ("observed", "simulated", "replayed", "inferred", "manual")


def now() -> str:
    return datetime.now(UTC).isoformat()


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def read_secret(path: str) -> str:
    return Path(path).read_text(encoding="utf-8").strip()


class Recorder:
    def __init__(self, out: Path, secrets: list[str]) -> None:
        self.out = out
        self.secrets = [s for s in secrets if len(s) >= 8]
        self.steps: dict[str, dict[str, Any]] = {}
        self.calls: dict[str, list[dict[str, Any]]] = {}
        self.leaks: list[str] = []
        out.mkdir(parents=True, exist_ok=True)
        (out / "steps").mkdir(exist_ok=True)
        existing = out / "result.json"
        if existing.exists():
            self.steps = json.loads(existing.read_text(encoding="utf-8"))["steps"]

    def redact(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text

    def write(self, rel: str, obj: Any) -> None:
        path = self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.redact(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True, default=str)) + "\n",
                        encoding="utf-8")

    def timeline(self, step: str, event: str, **data: Any) -> None:
        line = json.dumps({"at": now(), "step": step, "event": event, **data}, ensure_ascii=False, default=str)
        with (self.out / "timeline.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(self.redact(line) + "\n")
        print(self.redact(f"[{step}] {event} {data if data else ''}"), flush=True)

    def http(self, step: str, client: httpx.Client, method: str, url: str, **kw: Any) -> httpx.Response:
        started = time.perf_counter()
        at = now()
        try:
            response = client.request(method, url, **kw)
        except httpx.HTTPError as exc:
            self.calls.setdefault(step, []).append({"at": at, "method": method, "url": str(client.base_url) + url,
                                                    "error": type(exc).__name__})
            raise
        for secret in self.secrets:
            if secret in response.text:
                self.leaks.append(f"{step}: {method} {url} response contains a token")
        try:
            body: Any = response.json()
        except ValueError:
            body = response.text[:2000]
        self.calls.setdefault(step, []).append({
            "at": at, "method": method, "url": str(response.request.url),
            "request_json": kw.get("json"), "status": response.status_code,
            "elapsed_ms": int((time.perf_counter() - started) * 1000), "response": body,
        })
        return response

    def result(self, step: str, name: str, status: str, checks: list[dict[str, Any]]) -> None:
        self.steps[step] = {"name": name, "status": status, "checks": checks, "at": now()}
        self.write(f"steps/{step}-{name}.json", {"step": step, "name": name, "status": status, "checks": checks,
                                                  "calls": self.calls.get(step, [])})
        self.write("result.json", {"steps": self.steps, "token_leaks": self.leaks})
        self.timeline(step, f"{name}: {status}")


def check(checks: list[dict[str, Any]], name: str, ok: bool, detail: Any = None) -> bool:
    checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
    return ok


def verdict(checks: list[dict[str, Any]]) -> str:
    return "PASS" if checks and all(c["result"] == "PASS" for c in checks) else "FAIL"


class Hooks:
    def __init__(self, rec: Recorder, args: argparse.Namespace) -> None:
        self.rec = rec
        self.args = args

    def run(self, step: str, name: str) -> None:
        argv = shlex.split(getattr(self.args, name.replace("-", "_")))
        self.rec.timeline(step, f"hook {name}", argv=argv)
        done = subprocess.run(argv, capture_output=True, text=True, timeout=300, check=False)  # noqa: S603
        self.rec.timeline(step, f"hook {name} exited", code=done.returncode,
                          stdout=done.stdout[-500:], stderr=done.stderr[-500:])
        if done.returncode != 0:
            raise RuntimeError(f"hook {name} failed with {done.returncode}")


class Acceptance:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.gt_token = read_secret(args.gt_token_file)
        secrets = [self.gt_token]
        self.lt_token = read_secret(args.lt_token_file) if getattr(args, "lt_token_file", None) else ""
        self.lt_alt = read_secret(args.lt_alt_token_file) if getattr(args, "lt_alt_token_file", None) else ""
        secrets += [s for s in (self.lt_token, self.lt_alt) if s]
        self.rec = Recorder(Path(args.evidence), secrets)
        self.gt = httpx.Client(base_url=args.gt_url, timeout=30.0,
                               headers={"Authorization": f"Bearer {self.gt_token}"})
        self.lt = httpx.Client(base_url=getattr(args, "lt_url", "") or "http://unset.invalid", timeout=30.0,
                               headers={"Authorization": f"Bearer {self.lt_token}"})
        self.hooks = Hooks(self.rec, args)
        self.snapshots: dict[str, dict[str, Any]] = {}
        self.page_size = getattr(args, "page_size", 50)

    # --- GhostTrace side --------------------------------------------------------------------

    def gt_live(self, step: str) -> dict[str, Any]:
        items = self.rec.http(step, self.gt, "GET", "/api/v1/integrations").json()
        if isinstance(items, dict):
            items = items.get("items", [])
        return next((i for i in items if i["name"] == "layertrace_live"), {})

    def gt_sync(self, step: str) -> tuple[int, dict[str, Any]]:
        response = self.rec.http(step, self.gt, "POST", "/api/v1/integrations/layertrace/sync")
        try:
            body = response.json()
        except ValueError:
            body = {"raw": response.text[:500]}
        return response.status_code, body

    def gt_evidence(self, step: str) -> list[dict[str, Any]]:
        sql = ("BEGIN TRANSACTION READ ONLY;\n"
               "SELECT coalesce(json_agg(row_to_json(e) ORDER BY e.source_ref), '[]'::json) FROM ("
               "SELECT kind, source_ref, summary, provenance, source_type, range_start, range_end, created_at "
               "FROM evidence WHERE kind IN ('layertrace_incident', 'layertrace_task')) e;\nCOMMIT;\n")
        done = subprocess.run(shlex.split(self.args.sql_cmd), input=sql, capture_output=True, text=True,  # noqa: S603
                              timeout=60, check=False)
        if done.returncode != 0:
            raise RuntimeError(f"sql hook failed: {done.stderr[-300:]}")
        line = next(ln for ln in reversed(done.stdout.splitlines()) if ln.startswith("["))
        rows: list[dict[str, Any]] = json.loads(line)
        self.rec.timeline(step, "ghosttrace evidence rows", count=len(rows))
        return rows

    # --- LayerTrace side --------------------------------------------------------------------

    def lt_wait_healthy(self, step: str, timeout: float = 60.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if self.rec.http(step, self.lt, "GET", "/healthz").status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(2)
        return False

    def lt_pages(self, step: str, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(100):
            params: dict[str, Any] = {"limit": self.page_size}
            if cursor:
                params["cursor"] = cursor
            page = self.rec.http(step, self.lt, "GET", path, params=params).json()
            items.extend(page["items"])
            cursor = page.get("next_cursor")
            if not cursor:
                break
        return items

    def lt_snapshot(self, step: str, tag: str) -> dict[str, Any]:
        status = self.rec.http(step, self.lt, "GET", "/api/v1/status").json()
        incidents = self.lt_pages(step, "/api/v1/incidents")
        diagnoses = {i["id"]: self.rec.http(step, self.lt, "GET", f"/api/v1/incidents/{i['id']}/diagnoses").json()
                     for i in incidents}
        tasks = self.lt_pages(step, "/api/v1/tasks")
        snap = {"tag": tag, "taken_at": now(), "status": status, "incidents": incidents, "diagnoses": diagnoses,
                "tasks": tasks}
        self.rec.write(f"layertrace-raw/{tag}.json", snap)
        self.snapshots[tag] = snap
        return snap

    @staticmethod
    def expected(snap: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """What GhostTrace must hold for this upstream snapshot, keyed by source_ref."""

        mode = snap["status"]["mode"]
        inc_prov = "replayed" if mode == "replay" else "observed"
        out: dict[str, dict[str, Any]] = {}
        for inc in snap["incidents"]:
            diags = snap["diagnoses"].get(inc["id"]) or []
            latest = diags[-1] if diags else None
            rev = latest["revision"] if latest else 0
            first, last = parse_ts(inc["first_seen"]), parse_ts(inc["last_seen"])
            out[f"layertrace:incident:{inc['id']}:rev:{rev}:state:{inc['state']}"] = {
                "kind": "layertrace_incident",
                "summary": {"upstream_id": inc["id"], "fingerprint": inc["fingerprint"], "state": inc["state"],
                            "severity": inc["severity"], "revision": rev,
                            "top_candidate": latest["candidates"][0] if latest and latest["candidates"] else None,
                            "missing_evidence": latest["missing_evidence"] if latest else [],
                            "upstream_mode": mode},
                "provenance": inc_prov,
                "source_type": "live_execution" if inc_prov == "observed" else "recorded_response_replay",
                "range_start": first, "range_end": max(first, last),
            }
        for task in snap["tasks"]:
            started = parse_ts(task["started_at"])
            ended = parse_ts(task["ended_at"]) if task.get("ended_at") else started
            prov = task["status_provenance"] if task["status_provenance"] in ALLOWED_PROVENANCE else "observed"
            out[f"layertrace:task:{task['id']}:{task['status']}"] = {
                "kind": "layertrace_task",
                "summary": {"upstream_id": task["id"], "task_id": task["task_id"],
                            "service_instance_id": task["service_instance_id"], "status": task["status"],
                            "error_class": task.get("error_class"), "duration_ms": task.get("duration_ms"),
                            "trace_id": task.get("trace_id")},
                "provenance": prov,
                "source_type": "live_execution" if prov == "observed" else "recorded_response_replay",
                "range_start": started, "range_end": max(started, ended),
            }
        return out

    @staticmethod
    def compare(expected: dict[str, Any], row: dict[str, Any]) -> list[dict[str, Any]]:
        fields: list[dict[str, Any]] = []
        for key, want in expected["summary"].items():
            got = row["summary"].get(key)
            fields.append({"field": f"summary.{key}", "ok": got == want,
                           **({} if got == want else {"expected": want, "actual": got})})
        for key in ("kind", "provenance", "source_type"):
            fields.append({"field": key, "ok": row[key] == expected[key],
                           **({} if row[key] == expected[key] else {"expected": expected[key], "actual": row[key]})})
        for key in ("range_start", "range_end"):
            got_ts = parse_ts(row[key])
            ok = got_ts == expected[key]
            fields.append({"field": key, "ok": ok,
                           **({} if ok else {"expected": expected[key].isoformat(), "actual": row[key]})})
        fields.append({"field": "summary.collected_at", "ok": bool(row["summary"].get("collected_at"))})
        return fields

    # --- steps --------------------------------------------------------------------------------

    def step0(self) -> None:
        checks: list[dict[str, Any]] = []
        live = self.gt_live("00")
        check(checks, "layertrace_live is not_configured", live.get("status") == "not_configured", live)
        self.rec.result("00", "not-configured", verdict(checks), checks)

    def step1(self) -> None:
        checks: list[dict[str, Any]] = []
        check(checks, "LayerTrace /healthz 200", self.lt_wait_healthy("01"))
        health = self.rec.http("01", self.lt, "GET", "/healthz").json()
        check(checks, "LayerTrace mode recorded", "mode" in health, health)
        incidents = self.lt_pages("01", "/api/v1/incidents")
        if not incidents:
            run = self.rec.http("01", self.lt, "POST", f"/api/v1/scenarios/{SCENARIO_FIRST}:run",
                                json={"mode": "replay"})
            check(checks, f"replay scenario {SCENARIO_FIRST} accepted", run.status_code == 202, run.json())
            if run.status_code == 202:
                self.rec.write("scenario-run-1.json", run.json())
        deadline = time.monotonic() + self.args.seed_wait
        tasks: list[dict[str, Any]] = []
        while time.monotonic() < deadline:
            incidents = self.lt_pages("01", "/api/v1/incidents")
            tasks = self.lt_pages("01", "/api/v1/tasks")
            if incidents and tasks:
                break
            time.sleep(5)
        check(checks, "LayerTrace incidents non-empty", bool(incidents), len(incidents))
        check(checks, "LayerTrace tasks non-empty", bool(tasks), len(tasks))
        self.rec.result("01", "seed", verdict(checks), checks)

    def step2(self) -> None:
        checks: list[dict[str, Any]] = []
        self.lt_snapshot("02", "before-sync-1")
        code, body = self.gt_sync("02")
        check(checks, "sync HTTP 200", code == 200, code)
        check(checks, "ok=true", body.get("ok") is True, body)
        check(checks, "imported > 0", int(body.get("imported") or 0) > 0, body.get("imported"))
        check(checks, "not truncated", "truncated" not in body, body.get("truncated"))
        live = self.gt_live("02")
        check(checks, "layertrace_live connected", live.get("status") == "connected", live)
        self.rec.result("02", "first-sync", verdict(checks), checks)

    def mapping(self, step: str, tag: str) -> tuple[bool, dict[str, Any]]:
        snap = self.lt_snapshot(step, tag)
        want = self.expected(snap)
        rows = self.gt_evidence(step)
        by_ref = {r["source_ref"]: r for r in rows}
        items = []
        for ref, exp in want.items():
            row = by_ref.get(ref)
            if row is None:
                items.append({"source_ref": ref, "ok": False, "reason": "no GhostTrace evidence row"})
                continue
            fields = self.compare(exp, row)
            items.append({"source_ref": ref, "ok": all(f["ok"] for f in fields), "fields": fields})
        known = set().union(*(self.expected(s).keys() for s in self.snapshots.values()))
        extra = sorted(set(by_ref) - known)
        report = {"snapshot": tag, "upstream_items": len(want), "ghosttrace_rows": len(rows), "items": items,
                  "rows_without_upstream_observation": extra}
        ok = bool(items) and all(i["ok"] for i in items) and not extra
        return ok, report

    def step3(self) -> None:
        checks: list[dict[str, Any]] = []
        ok, report = self.mapping("03", "after-sync-1")
        self.rec.write("mapping.json", report)
        lines = ["# RL-04 映射核对（需求 2.2）", "", f"上游快照 `{report['snapshot']}`，上游条目 {report['upstream_items']}，"
                 f"GhostTrace 证据行 {report['ghosttrace_rows']}。", "",
                 "| source_ref | 结果 | 不一致字段 |", "|---|---|---|"]
        for item in report["items"]:
            bad = [f["field"] for f in item.get("fields", []) if not f["ok"]] or ([item["reason"]] if "reason" in item else [])
            lines.append(f"| `{item['source_ref']}` | {'PASS' if item['ok'] else 'FAIL'} | {', '.join(bad) or '—'} |")
        fields = sorted({f["field"] for i in report["items"] for f in i.get("fields", [])})
        lines += ["", "逐项比对的字段：" + "、".join(f"`{f}`" for f in fields)]
        (self.rec.out / "mapping.md").write_text(self.rec.redact("\n".join(lines) + "\n"), encoding="utf-8")
        check(checks, "every upstream item maps field-by-field", ok,
              {"items": len(report["items"]), "failed": [i["source_ref"] for i in report["items"] if not i["ok"]],
               "extra_rows": report["rows_without_upstream_observation"]})
        self.rec.result("03", "mapping", verdict(checks), checks)

    def step4(self) -> None:
        checks: list[dict[str, Any]] = []
        before = self.gt_evidence("04")
        code, body = self.gt_sync("04")
        snap = self.lt_snapshot("04", "after-sync-2")
        after = self.gt_evidence("04")
        upstream_new = sorted(set(self.expected(snap)) - {r["source_ref"] for r in before})
        check(checks, "sync ok", code == 200 and body.get("ok") is True, body)
        check(checks, "upstream unchanged between syncs", not upstream_new, upstream_new)
        check(checks, "imported = 0", body.get("imported") == 0, body.get("imported"))
        check(checks, "evidence row count unchanged", len(after) == len(before), {"before": len(before),
                                                                                    "after": len(after)})
        self.rec.result("04", "repeat-sync", verdict(checks), checks)

    def step5(self) -> None:
        checks: list[dict[str, Any]] = []
        before = self.gt_evidence("05")
        base = self.snapshots["after-sync-2"]
        base_state = {i["id"]: i["state"] for i in base["incidents"]}
        first_run = self.rec.out / "scenario-run-1.json"
        if first_run.exists():  # restoring the first replay lets LayerTrace resolve its incident (60 s gate)
            run_id = json.loads(first_run.read_text(encoding="utf-8"))["id"]
            restore = self.rec.http("05", self.lt, "POST", f"/api/v1/scenario-runs/{run_id}:restore")
            check(checks, f"restore of {SCENARIO_FIRST} accepted", restore.status_code in (200, 202), restore.json())
        second = self.rec.http("05", self.lt, "POST", f"/api/v1/scenarios/{SCENARIO_SECOND}:run",
                               json={"mode": "replay"})
        check(checks, f"replay scenario {SCENARIO_SECOND} accepted", second.status_code == 202, second.json())
        self.rec.timeline("05", "waiting for an upstream incident state change", seconds=self.args.resolve_wait)

        def state_changes() -> dict[str, str]:
            current = self.lt_pages("05", "/api/v1/incidents")
            return {i["id"]: i["state"] for i in current if i["id"] in base_state and i["state"] != base_state[i["id"]]}

        deadline = time.monotonic() + self.args.resolve_wait
        changed: dict[str, str] = {}
        while time.monotonic() < deadline:
            changed = state_changes()
            if changed:
                break
            time.sleep(10)
        how = "natural recovery (LayerTrace 60 s gate)" if changed else None
        if not changed:
            # The replay fixtures carry no recovery events, so LayerTrace never resolves them on its own.
            # Change the state through LayerTrace's own public API instead (open -> acknowledged).
            target = next((i for i, s in base_state.items() if s == "open"), None)
            if target:
                ack = self.rec.http("05", self.lt, "POST", f"/api/v1/incidents/{target}:acknowledge",
                                    json={"actor": "ghosttrace-rl04", "note": "RL-04 upstream state change"})
                check(checks, "LayerTrace acknowledge accepted", ack.status_code == 200, ack.json())
                changed = state_changes()
                how = "LayerTrace public API POST /incidents/{id}:acknowledge"
        self.rec.timeline("05", "upstream state changes", changed=changed, how=how)
        check(checks, "an upstream incident changed state", bool(changed), {"changed": changed, "how": how})
        snap_before = self.lt_snapshot("05", "before-sync-3")
        code, body = self.gt_sync("05")
        snap_after = self.lt_snapshot("05", "after-sync-3")
        have = {r["source_ref"] for r in before}
        new_refs = set(self.expected(snap_before)) - have
        stable = set(self.expected(snap_before)) == set(self.expected(snap_after))
        check(checks, "upstream stable across the sync", stable)
        check(checks, "sync ok", code == 200 and body.get("ok") is True, body)
        check(checks, "imported = new or changed upstream items only", body.get("imported") == len(new_refs),
              {"imported": body.get("imported"), "expected": len(new_refs), "refs": sorted(new_refs)})
        after = self.gt_evidence("05")
        check(checks, "earlier observations kept (append-only)", have <= {r["source_ref"] for r in after})
        visible = {r["summary"]["upstream_id"]: r["summary"]["state"] for r in after if r["kind"] == "layertrace_incident"
                   and r["summary"]["upstream_id"] in changed and r["summary"]["state"] == changed[r["summary"]["upstream_id"]]}
        check(checks, "new state visible in GhostTrace evidence", bool(changed) and set(visible) == set(changed), visible)
        ok, report = self.mapping("05", "after-sync-3-mapping")
        self.rec.write("mapping-after-change.json", report)
        check(checks, "mapping still exact after the change", ok,
              {"failed": [i["source_ref"] for i in report["items"] if not i["ok"]]})
        self.rec.result("05", "upstream-change", verdict(checks), checks)

    def step6(self) -> None:
        checks: list[dict[str, Any]] = []
        rows = len(self.gt_evidence("06"))
        self.hooks.run("06", "lt-start-alt")  # LayerTrace now only accepts a different token
        check(checks, "LayerTrace back on the rotated token", self.lt_wait_healthy("06"))
        code, body = self.gt_sync("06")
        check(checks, "ok=false permission_denied", body.get("ok") is False and body.get("error") == "permission_denied",
              body)
        live = self.gt_live("06")
        detail = live.get("detail") or {}
        check(checks, "source error_code permission_denied", detail.get("error_code") == "permission_denied", detail)
        check(checks, "layertrace_live disconnected", live.get("status") == "disconnected", live.get("status"))
        check(checks, "no rows written", len(self.gt_evidence("06")) == rows)
        self.hooks.run("06", "lt-start")
        check(checks, "LayerTrace back on the configured token", self.lt_wait_healthy("06"))
        code, body = self.gt_sync("06")
        check(checks, "sync recovers", body.get("ok") is True, body)
        check(checks, "no token in any response", not self.rec.leaks, self.rec.leaks)
        self.rec.result("06", "wrong-token", verdict(checks), checks)

    def step7(self) -> None:
        checks: list[dict[str, Any]] = []
        rows = len(self.gt_evidence("07"))
        self.hooks.run("07", "lt-stop")
        self.rec.timeline("07", "outage begins")
        code, body = self.gt_sync("07")
        check(checks, "ok=false unavailable", body.get("ok") is False and body.get("error") == "unavailable", body)
        live = self.gt_live("07")
        check(checks, "layertrace_live disconnected", live.get("status") == "disconnected", live)
        check(checks, "no rows written", len(self.gt_evidence("07")) == rows)
        self.rec.result("07", "outage", verdict(checks), checks)

    def step8(self) -> None:
        checks: list[dict[str, Any]] = []
        deadline = time.monotonic() + self.args.stale_wait
        live: dict[str, Any] = {}
        while time.monotonic() < deadline:
            live = self.gt_live("08")
            if live.get("status") == "stale":
                break
            time.sleep(15)
        self.rec.timeline("08", "status before recovery", status=live.get("status"))
        check(checks, "staleness sweep marked the source stale", live.get("status") == "stale", live)
        self.hooks.run("08", "lt-start")
        check(checks, "LayerTrace healthy again", self.lt_wait_healthy("08"))
        self.rec.timeline("08", "outage ends")
        code, body = self.gt_sync("08")
        check(checks, "sync ok=true", body.get("ok") is True, body)
        live = self.gt_live("08")
        detail = live.get("detail") or {}
        check(checks, "layertrace_live connected", live.get("status") == "connected", live.get("status"))
        check(checks, "data gap recorded", int(detail.get("data_gaps") or 0) >= 1, detail.get("data_gaps"))
        self.rec.result("08", "recovery", verdict(checks), checks)


def finalize(args: argparse.Namespace) -> int:
    out = Path(args.evidence)
    secrets = [read_secret(f) for f in args.secret_file]
    problems: list[str] = []
    userinfo = re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@\"']+:[^/\s@\"']*@", re.IGNORECASE)
    files = sorted(p for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for secret in secrets:
            if secret and secret in text:
                problems.append(f"{path.relative_to(out)} contains a token")
        if userinfo.search(text):
            problems.append(f"{path.relative_to(out)} contains a URL with userinfo")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    sums = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}" for p in files]
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print(f"finalized {len(files)} files; no token or userinfo found")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    s0 = sub.add_parser("step0")
    run = sub.add_parser("run")
    for p in (s0, run):
        p.add_argument("--evidence", required=True)
        p.add_argument("--gt-url", required=True)
        p.add_argument("--gt-token-file", required=True)
    run.add_argument("--lt-url", required=True)
    run.add_argument("--lt-token-file", required=True)
    run.add_argument("--lt-alt-token-file", required=True)
    run.add_argument("--sql-cmd", required=True, help="argv reading SQL on stdin (e.g. psql -qAt ...)")
    run.add_argument("--lt-stop", required=True)
    run.add_argument("--lt-start", required=True)
    run.add_argument("--lt-start-alt", required=True)
    run.add_argument("--page-size", type=int, default=50)
    run.add_argument("--seed-wait", type=float, default=120)
    run.add_argument("--resolve-wait", type=float, default=120)
    run.add_argument("--stale-wait", type=float, default=400)
    run.add_argument("--steps", default="1,2,3,4,5,6,7,8")
    fin = sub.add_parser("finalize")
    fin.add_argument("--evidence", required=True)
    fin.add_argument("--secret-file", action="append", default=[])
    args = parser.parse_args()
    if args.cmd == "finalize":
        return finalize(args)
    acc = Acceptance(args)
    if args.cmd == "step0":
        acc.step0()
        return 0
    wanted = [s.strip() for s in args.steps.split(",") if s.strip()]
    for number in wanted:
        step = getattr(acc, f"step{number}")
        try:
            step()
        except Exception as exc:  # a crashed step is FAIL with its reason; later steps are NOT_RUN
            acc.rec.result(f"0{number}", "crashed", "FAIL", [{"check": "step completed", "result": "FAIL",
                                                              "detail": f"{type(exc).__name__}: {exc}"}])
            for rest in wanted[wanted.index(number) + 1:]:
                acc.rec.result(f"0{rest}", "not-run", "NOT_RUN", [])
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
