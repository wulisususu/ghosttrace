# Implementation Plan — Final delivery (v1.0.0)

> Branch `docs/final-smokes-archive-2026-11-26`, cut from `main` `3025712`, re-based on the rewritten `main` `e8a1d29` on 2026-11-26 (same tree). `[x]` = done with the named evidence.

- [x] 1. Archive the final smokes and verify SHA-256: repository copies identical to the lab-host originals, 9/9
  `SHA256SUMS` OK, both backup-dump checksums match on the host (`7eaf51b`, re-checked 2026-11-26 after the rebase)
  - _Requirements: 1.1, 1.2_
- [x] 2. Sync README / README.zh-CN / limitations / RL sync line with `remote-lab-pending.md` (`8f11710`); old commit ids
  mapped to the rewritten `main` in `docs/evidence/commit-id-map-2026-11-26.md`
  - _Requirements: 2.1_
- [ ] 3. `docs/kiro-usage.md`: record every AI tool truthfully
  - _Requirements: 3.1_
- [ ] 4. Devpost text with an evidence pointer for every claim
  - _Requirements: 4.1_
- [ ] 5. Release notes v1.0.0
  - _Requirements: 4.2_
- [ ] 6. Judge access and run / acceptance guide (`docs/submission/judges.md`)
  - _Requirements: 4.3_
- [ ] 7. License, secrets, personal-data and commit-metadata review
  - _Requirements: 5.1, 5.2_
- [ ] 8. Documents vs the final test report (CI of the branch)
  - _Requirements: 2.2_
- [ ] 9. Push the branch and run remote CI; prepare the Release materials
  - _Requirements: 6.1_
- [ ] 10. Owner-gated: merge into `main`, tag `v1.0.0`, GitHub Release, make the repository public. Each step waits
  for the owner's confirmation.
  - _Requirements: 6.2_
