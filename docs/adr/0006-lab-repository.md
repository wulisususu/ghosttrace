# ADR-0006: Authorized lab repository

- Status: accepted (2026-11-07)

`ghosttrace lab init-repo` exports `examples/customer-support-agent/` at the
current commit into a separate git repository (`LAB_REPO_PATH`, default
`var/lab/target-repo`). Fault injection commits, patch worktrees and
apply-to-lab commits touch only that repository. GhostTrace's own source tree
is never a patch target; the repair path validator rejects any path outside
the target's `allowed_paths`.
