# Implementation Plan — Final delivery (v1.0.0)

> Branch `docs/final-smokes-archive-2026-11-26`, cut from `main` `3025712`, re-based on the rewritten `main` `e8a1d29` on 2026-11-26 (same tree). `[x]` = done with the named evidence.

- [x] 1. Archive the final smokes and verify SHA-256: repository copies identical to the lab-host originals, 9/9
  `SHA256SUMS` OK, both backup-dump checksums match on the host (`7eaf51b`, re-checked 2026-11-26 after the rebase)
  - _Requirements: 1.1, 1.2_
- [x] 2. Sync README / README.zh-CN / limitations / RL sync line with `remote-lab-pending.md` (`8f11710`); old commit ids
  mapped to the rewritten `main` in `docs/evidence/commit-id-map-2026-11-26.md`
  - _Requirements: 2.1_
- [ ] 3. `docs/kiro-usage.md`: record every AI tool truthfully — skipped by the owner on 2026-11-26; the Devpost Kiro
  paragraph stays the owner's
  - _Requirements: 3.1_
- [x] 4. Devpost text with an evidence pointer for every claim (paths checked to exist)
  - _Requirements: 4.1_
- [x] 5. Release notes v1.0.0 (tagged commit and its CI run are filled in at tag time)
  - _Requirements: 4.2_
- [x] 6. Judge access and run / acceptance guide (`docs/submission/judges.md`); public console live and incidents
  `5e474808` / `72f30fe2` present, checked 2026-11-26
  - _Requirements: 4.3_
- [x] 7. License, secrets, personal-data and commit-metadata review (`docs/submission/public-release-check.md`; open
  owner items: the two `integration/*` branches and the identity of the final-delivery commits)
  - _Requirements: 5.1, 5.2_
- [x] 8. Documents vs the final test report: CI 45831668998 on `main` `e8a1d29` — backend 793, Vitest 79, Playwright
  103, dependency audit and secret scan passed; the documents state the same counts
  - _Requirements: 2.2_
- [ ] 9. Push the branch and run remote CI; prepare the Release materials
  - _Requirements: 6.1_
- [ ] 10. Owner-gated: merge into `main`, tag `v1.0.0`, GitHub Release, make the repository public. Each step waits
  for the owner's confirmation.
  - _Requirements: 6.2_
