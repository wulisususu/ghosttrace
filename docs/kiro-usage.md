# Kiro usage log

Honest record required by PRD §15. Entries must describe real usage only.

| Date | Tool | What happened | Evidence |
|---|---|---|---|
| 2026-11-07 | Claude Code (not Kiro) | Created initial `.kiro/steering/*` and `.kiro/specs/ghosttrace/*` from the PRD and project rules as a starting point; implemented M0+ code. | git history (commits authored via Claude Code carry a `Co-Authored-By: Claude` trailer) |
| 2026-11-07 – 2026-11-08 | Claude Code (not Kiro) | Implemented M1–M14 (M1–M9 on 11-07, M10–M14 on 11-08: backend, lab target, console, deploy files, docs); updated `.kiro/specs/ghosttrace/tasks.md` checklist to reflect code status. | git history (M-milestone commits with the `Co-Authored-By: Claude` trailer); `docs/plan/development-progress.md` |
| 2026-11-08 | Claude Code (not Kiro) | Follow-up after M14: lab-host probe API (L15), task-interruption wiring (L9), unresolved-identity confirmation (L10), OCSF export (A11), probe deploy files, ADR-0012. | git history after `2e7b2f5`; `docs/plan/development-progress.md` (M14+) |
| 2026-11-08 | Claude Code (not Kiro) | Console redesign: design canvas (three directions, user chose "Lab Report"), bilingual EN/中文 console implementing it. | git history; `docs/plan/development-progress.md` (前端重做) |

No Kiro session has been used yet. Kiro work (spec iteration, hooks,
implementation tasks) must be added here with dates, commits and outcomes
when it happens.
