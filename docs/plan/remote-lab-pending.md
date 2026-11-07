# Remote Docker Lab — pending integration & acceptance

Everything here needs a real Docker host and is **not run** in the
development environment. Status values: `NOT_RUN` (code ready, never executed
against Docker), `BLOCKED` (needs something not yet available).

| ID | Task | Code location | Acceptance command (on the lab host) | Status |
|---|---|---|---|---|
| RL-01 | Install rootless Docker for the runner user; delegate cpu/cpuset/io/memory/pids cgroups | — | `docker info` shows rootless + cgroup v2 | NOT_RUN |
| RL-02 | Bring up the lab stack (`deploy/compose.yaml`) | `deploy/` | `make up && make health` | NOT_RUN |

| RL-03 | Support agent against a real OpenAI-compatible model (tool calling) | `support_target/agent` | set `SUPPORT_MODEL_*`, `support-client ask "Where is my order 1001?"` returns DB data with a trace id | BLOCKED (no model endpoint) |

(Extended as milestones add Docker-dependent code.)
