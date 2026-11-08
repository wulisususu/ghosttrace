# Remote Docker Lab — pending integration & acceptance

Everything here needs a real Docker host and is **not run** in the
development environment. Status values: `NOT_RUN` (code ready, never executed
against Docker), `BLOCKED` (needs something not yet available).

| ID | Task | Code location | Acceptance command (on the lab host) | Status |
|---|---|---|---|---|
| RL-01 | Install rootless Docker for the runner user; delegate cpu/cpuset/io/memory/pids cgroups | — | `docker info` shows rootless + cgroup v2 | NOT_RUN |
| RL-02 | Bring up the lab stack (`deploy/compose.yaml`) | `deploy/` | `make up && make health` | NOT_RUN |

| RL-03 | Support agent against a real OpenAI-compatible model (tool calling) | `support_target/agent` | set `SUPPORT_MODEL_*`, `support-client ask "Where is my order 1001?"` returns DB data with a trace id | BLOCKED (no model endpoint) |
| RL-04 | LayerTrace live adapter against a running LayerTrace control plane | `adapters/layertrace` | `LAYERTRACE_ENABLED=true LAYERTRACE_BASE_URL=… LAYERTRACE_TOKEN=…`, `POST /api/v1/integrations/layertrace/sync` returns `ok=true`, integrations shows `layertrace_live: connected` | NOT_RUN |
| RL-05 | AI Aegis engine sidecar container (`python -m ghosttrace.security.aegis_engine`) used by the agent with `AEGIS_MODE=sidecar` in the lab stack | `security/sidecar.py`, `deploy/compose.yaml` | GT-F004 demo with `AEGIS_MODE=sidecar`; stop the sidecar → refund/export denied (fail closed), reads allowed | NOT_RUN |
| RL-06 | Docker runner: GT-F001 reproduction 3/3 and verification before-fail/after-pass/regression on a real lab host | `runner/executors/docker.py`, `deploy/` | register `ghosttrace-runner --executor docker`, run the demo; reproduction `execution_mode=real`, `result=reproduced`; verification `verified=true` | NOT_RUN |
| RL-07 | Docker runner lab operations (inject/restore GT-F001…F004, apply-to-lab, health) on labelled containers | `runner/executors/docker.py::_lab` | Fault Lab inject → real failure; TTL expiry → restore verified; apply-to-lab → business success | NOT_RUN |
| RL-08 | Sandbox attack tests on the lab host (read .env, write outside workspace, metadata IP, fork bomb, timeout) | `deploy/lab-host/attack-tests/` | `make sandbox-attack-tests` reports all denied | NOT_RUN |

(Extended as milestones add Docker-dependent code.)
