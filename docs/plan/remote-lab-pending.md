# Remote Docker Lab — pending integration & acceptance

Everything here needs a real Docker host and is **not run** in the
development environment. Status values: `NOT_RUN` (code ready, never executed
against Docker), `BLOCKED` (needs something not yet available).

| ID | Task | Code location | Acceptance command (on the lab host) | Status |
|---|---|---|---|---|
| RL-01 | Install rootless Docker for the runner user; delegate cpu/cpuset/io/memory/pids cgroups | — | `docker info` shows rootless + cgroup v2 | NOT_RUN |
| RL-02 | Bring up the lab stack (`deploy/compose.yaml`) | `deploy/` | `make up && make health` | NOT_RUN |

(Extended as milestones add Docker-dependent code.)
