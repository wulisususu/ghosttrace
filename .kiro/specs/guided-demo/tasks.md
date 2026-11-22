# Implementation Plan — Guided Demo

> `[x]` = done with the named evidence; `[ ]` = open.

- [x] 1. `src/lib/guide.ts` derivation + unit tests for every state, including simulated PASSED, real-unverified and rolled back (`src/__tests__/guide.test.ts`, 27 tests)
  - _Requirements: 2, 4.1_
- [x] 2. `Guide` page (`/guide`, `/guide/:incidentId`), nav entry, overview link; `?tab=` on the incident page
  - _Requirements: 1, 3.2_
- [x] 3. en/zh strings (`zh.ts` type-checked against `en.ts`)
  - _Requirements: 3.3_
- [x] 4. Page test with mocked API (`src/__tests__/guide-page.test.tsx`: empty start → Fault Lab; simulated PASSED shown as simulated, never verified; no approve action)
  - _Requirements: 4.2_
- [x] 5. Browser check 2026-11-22 against the local dev preview (`scripts/dev_preview.py`: real API and PostgreSQL, simulated runner). R10 incident: diagnose done, reproduce `simulated` and marked as the next step with the "simulated runner" reason, verify `simulated`, approval `waiting`, apply `not started`; `?tab=reproductions` deep link opens the right tab; 375 px phone width without horizontal scroll (fixed a select overflow); Chinese and dark mode checked. Web: typecheck, 52 tests, build PASS; secret scan 0 findings
- [x] 6. Branch pushed, remote CI — PASS: GitHub Actions run 45040208178 on 1a6012d (2026-11-22)
