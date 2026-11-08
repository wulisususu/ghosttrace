# GhostTrace tasks

Task status and evidence are tracked in `docs/plan/development-progress.md`
(milestones M0–M14 of the continuous-development brief) and the original plan
in `docs/plan/implementation-plan.zh-CN.md`. This file lists the milestone
checklist for Kiro iterations.

A checked box means the milestone's code and Docker-free tests exist; it was
implemented with Claude Code, **not Kiro** (see `docs/kiro-usage.md`). Items that
need a Docker lab host or a real model are tracked as NOT_RUN / BLOCKED in
`docs/plan/remote-lab-pending.md` and are not covered by a checked box.

- [x] M0 Engineering base, vendoring, ADRs
- [x] M1 Customer Support Agent target (real model: BLOCKED, RL-03)
- [x] M2 Telemetry ingestion
- [x] M3 LayerTrace integration (live adapter against a running LayerTrace: NOT_RUN, RL-04)
- [x] M4 AI Aegis security integration (sidecar container: NOT_RUN, RL-05)
- [x] M5 Incident center
- [x] M6 Rule diagnosis engine
- [x] M7 AI root cause analysis (real model: BLOCKED)
- [x] M8 Fault reproduction (real sandbox: NOT_RUN, RL-06)
- [x] M9 AI patch generation (real model: BLOCKED)
- [x] M10 Sandbox verification engine (real sandbox: NOT_RUN, RL-06)
- [x] M11 Remote lab runner (Docker executor execution: NOT_RUN, RL-06/07)
- [x] M12 Approval and apply (real lab apply: NOT_RUN, RL-07)
- [x] M13 Web console
- [x] M14 Integration, tests, delivery (images/compose never built: NOT_RUN, RL-02; sandbox escape tests: NOT_RUN, RL-08)
- [x] M14+ Lab-host probe API + task interruption + identity confirmation + OCSF export (probe on a Docker host: NOT_RUN, RL-12)

Open follow-ups for Kiro sessions: execute `docs/plan/remote-lab-pending.md`
RL-01…RL-12 on a lab host; connect a real model (RL-03); decide the reuse-ratio
scope and proposed ledger additions L19/L20 and ADR-0011/0012 with the rules owner.
