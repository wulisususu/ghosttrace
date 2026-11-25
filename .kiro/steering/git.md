# Git steering

- The owner edits or approves; the agent commits. Commit identity is always
  `Kiro IDE <kiro-ide@ghosttrace.invalid>`, passed per command
  (`git -c user.name='Kiro IDE' -c user.email='kiro-ide@ghosttrace.invalid' commit …`);
  never change git config. Do not use `kiro-ide@users.noreply.github.com`: GitHub
  maps it to an unrelated account named `kiro-ide`.
- Push, force-push and merges into `main` only when the owner asks in the
  conversation. Prefer `--force-with-lease` with the expected old id.
- Lab host deploys: only with 0 live experiments and 0 unfinished jobs, by the
  runbook (`docs/runbooks/remote-lab.md`, single-VM override); record the deployed id.
