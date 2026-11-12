# Design — Lab reliability experiments

## Overview

Three changes, each small and testable against the recorded `docker` stand-in
before it runs on the lab host:

1. **Runner lab checks** (`runner/executors/docker.py`): inject and restore
   return a `checks` list and fail closed when a check fails. `restore_verified`
   becomes the result of those checks instead of `job.kind == "lab.restore_fault"`.
2. **Lab drivers and evidence** (`scripts/lab/`): one script per experiment kind
   that drives the public API on the lab host, generates real traffic, waits for
   the incident and diagnosis, restores, probes again and writes a JSON evidence
   file. They contain no secrets and run as root on the host (tokens are read
   from `/opt/ghosttrace/.env` at run time).
3. **Rollback drill** (`examples/customer-support-agent/drills/health-drill.patch`):
   a GT-F001 fix plus a `/health` that answers 503 when the OTLP endpoint is
   configured. The sandbox never configures it (`_start_stack` sets only the
   database, the service token and `SUPPORT_LAB_DEBUG_ERRORS`); the live lab
   always does (`compose.lab.yaml` `x-target-env`). So the drill passes the real
   verification and fails `health_verified` on the live lab — exactly the class
   of fault the staged acceptance exists for (sandbox and lab differ).

## Runner checks

```python
checks: list[dict]  # {"name": str, "ok": bool, "detail": dict}
```

| Operation | Checks (all must hold) |
|---|---|
| code / config fault, inject or restore | `deployed`: the one labelled container runs the image built from the commit and is running (reuses `_lab_deployed`) |
| config fault (order-mcp) | `config_applied`: every `KEY=VALUE` of `deploy/lab.env` at the commit is in the container's environment (`docker inspect … Config.Env`) |
| restore of an order-api code fault | `health`: `GET /health` 200 from inside the lab network (reuses the `_lab_healthy` probe) |
| fault file inject | `fault_active`: `GET /health` reports `lab_fault_active: true` |
| fault file restore | `fault_file_absent` (`docker exec … test ! -e`) and `fault_inactive` (`lab_fault_active: false`) |
| prompt injection | unchanged (seed exit code); out of scope |

`/health` JSON is read by a small probe mode: `support_target.client.probe GET
/health readiness --body`, which also prints the response body's
`lab_fault_active`. A failing check returns `status=failed`,
`error={"code": "lab_check_failed", "check": name}` and the checks; the existing
saga then records `failed` (inject, followed by a restore) or `restore_failed`.

Alternatives considered: checking the restore from the control plane — rejected,
the control plane has no network path into the lab (ADR-0007).

## Rollback drill

```diff
 repository.py:  "shipping_status": row["tracking_status"],     # GT-F001 fix
 app.py /health: if settings.otlp_endpoint: raise HTTPException(503, "health drill")
```

Flow on the host (owner approves; the agent prepares and stops before it):
GT-F001 inject → traffic → incident → diagnosis → reproduction → manual patch
(the drill, rationale says "rollback drill") → verification `verified=true` →
**owner approves and applies** → `deployed` ✓, `health_verified` ✗ (Docker
health `unhealthy`, `/health` 503) → evidence artifact → baseline redeployed
and healthy → saga `rolled_back`, `service_recovered=true`, patch `failed`. The
GT-F001 experiment is then restored normally.

The drill patch lives outside the fault catalogue (`drills/`) so it can never be
mistaken for a fix, and the driver refuses to submit it to anything but a lab
target.

## GT-F002 / GT-F003 drivers

- GT-F003: inject → 3 probes to `GET /orders/1001` (expect 503) → wait for an
  `http.unavailable` incident and its R12 diagnosis → restore → probe (expect
  200). Timing: TTL 180 s, so the driver restores explicitly well before it.
- GT-F002: inject → 3 agent chats asking for shipping status (the agent calls
  `track_shipping` through order-mcp) → wait for a `dependency.connection_refused`
  incident and R11 diagnosis → restore → one chat (expect a tool success).

Each run writes `evidence/<scenario>-<run>.json`; `scripts/lab/summarise.py`
turns a set of evidence files into the table recorded in
`docs/plan/remote-lab-pending.md`.

## Testing

| Layer | Test |
|---|---|
| unit (recorded docker) | `tests/unit/test_docker_lab_checks.py`: every check passing and failing per kind; `restore_verified` only when all pass |
| unit | probe `--body` mode |
| unit | the drill patch passes `validate_patch` + Aegis scanner for the default target (it must not need a bypass) |
| integration | a failed restore check makes the experiment `restore_failed` with the check in `restore_evidence` |
| lab host | GT-F002 ×3, GT-F003 ×3, drill ×1 (after owner approval) |
