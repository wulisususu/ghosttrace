# Remote Docker Lab — pending integration & acceptance

Everything here needs a real Docker host and is **not run** in the
development environment. Status values: `NOT_RUN` (code ready, never executed
against Docker), `BLOCKED` (needs something not yet available).

| ID | Task | Code location | Acceptance command (on the lab host) | Status |
|---|---|---|---|---|
| RL-01 | Install rootless Docker for the runner user; delegate cpu/cpuset/io/memory/pids cgroups | `deploy/lab-host/ghosttrace-runner.service` | `docker info` shows rootless + cgroup v2 | NOT_RUN |
| RL-02 | Build and start the control plane (`deploy/Dockerfile`, `deploy/compose.yaml`) and the lab stack (`deploy/lab-host/Dockerfile.target-base`, `compose.lab.yaml`, target `deploy/Dockerfile.order-api`) | `deploy/` | `make up && make health`; `make lab-base`; lab stack `up -d`; every lab container carries `ghosttrace.lab=true` | NOT_RUN (Dockerfile `uv` steps checked offline, images never built) |
| RL-03 | Support agent against a real OpenAI-compatible model (tool calling) | `support_target/agent` | set `SUPPORT_MODEL_*`, ask "Where is my order 1001?" → DB data with a trace id | BLOCKED (no model endpoint) |
| RL-04 | LayerTrace live adapter against a running LayerTrace control plane | `adapters/layertrace` | `LAYERTRACE_ENABLED=true …`, `POST /api/v1/integrations/layertrace/sync` returns `ok=true`; integrations shows `layertrace_live: connected` | NOT_RUN |
| RL-05 | AI Aegis engine sidecar container (`python -m ghosttrace.security.aegis_engine`, compose profile `sidecar`) with `AEGIS_MODE=sidecar` | `security/sidecar.py`, `deploy/compose.yaml` | GT-F004 with `AEGIS_MODE=sidecar`; stop the sidecar → refund/export denied (fail closed), reads allowed | NOT_RUN |
| RL-06 | Docker runner: GT-F001 reproduction 3/3 and verification before-fail / after-pass / regression | `runner/executors/docker.py` | runner registered with `--executor docker`; reproduction `execution_mode=real`, `result=reproduced`; verification `verified=true`; GT-F001 5/5 (PRD §13.4) | NOT_RUN |
| RL-07 | Docker runner lab operations (inject/restore GT-F001…F004, apply-to-lab, health) on labelled containers | `runner/executors/docker.py::_lab`, `deploy/lab-host/compose.lab.yaml` | Fault Lab inject → real failure; TTL expiry → restore verified; apply-to-lab → business success; GT-F002/F003 ≥3 each; GT-F004 sentinel empty | NOT_RUN |
| RL-08 | Sandbox escape tests (non-root, no caps, read-only rootfs, noexec /tmp, no secrets/socket, no egress incl. metadata IP, PID and memory limits, hard timeout removes the container) | `deploy/lab-host/attack-tests/`, `scripts/sandbox_attack_tests.py` | `make sandbox-attack-tests` → all PASS | NOT_RUN (dry-run plan unit-tested) |
| RL-09 | Pin base images by digest (`python:3.12-slim-bookworm`, `node:24-bookworm-slim`, `ghcr.io/astral-sh/uv:0.13.7`, `postgres:16.4-alpine`) | `deploy/*Dockerfile*`, compose files | replace tags with `tag@sha256:…`, rebuild, record digests in `docs/upstream-integration.md` | NOT_RUN |
| RL-10 | Read-only root filesystem compatibility of the control-plane containers (AI Aegis Guardian model loading, git operations on the lab repository volume) | `deploy/compose.yaml` | `make up`; GT-F004 decision and a lab-repo commit succeed with `read_only: true` | NOT_RUN |
| RL-11 | Runner systemd hardening vs rootless Docker socket (`ProtectSystem=strict`, `/run/user/<uid>/docker.sock`) | `deploy/lab-host/ghosttrace-runner.service` | runner reaches the socket; otherwise add the directory to `ReadWritePaths` | NOT_RUN |
| RL-12 | Lab-host container probe (vendored LayerTrace `vm_probe`) with its read-only socket proxy; control plane with `GHOSTTRACE_IDENTITY_AUTHORITY=probe`, lab targets with `SUPPORT_IDENTITY_FROM_PROBE=1` (ADR-0012) | `deploy/lab-host/Dockerfile.probe`, `compose.probe.yaml`, `api/routers/probes.py` | `docker volume create ghosttrace-workload-identity`; probe stack `up -d`; Sources shows `probe/<id>` connected and `probe_events/<id>` receiving; `docker kill` a lab target during a task → task `interrupted/inferred`, R0 incident; `curl -X POST http://docker-proxy:2375/containers/x/kill` from the probe network → 403 | NOT_RUN (probe code ↔ real app tested with recorded Docker API responses; image layout and hash-pinned install checked offline) |

(Extended as milestones add Docker-dependent code.)
