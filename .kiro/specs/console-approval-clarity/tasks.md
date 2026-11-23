# Tasks — Console approval clarity

- [x] 1. Canonical diff after apply, stats cross-check, provenance; tests (wrong hunk header is corrected, digest is of the stored diff, mismatch refused)
- [x] 2. Timeline items from the audit log for approvals and Lab apply; integration test
- [x] 3. Console: full digest with copy, labelled decision / expiry / consumed times, timeline tones; Vitest
- [x] 4. Lint, types, unit + integration tests, CI — PASS 2026-11-23: ruff, mypy, 653 Python tests, Vitest 28, web build; CI 45097067239 on b1f608e
- [x] 5. Deploy to the lab host with no live experiment; check the console (patch page, timeline) and approval paths on real records — PASS 2026-11-23: deployed b1f608e (0 live experiments, 0 queued/running jobs); the real run 3 and run 4 incident timelines now list the approval (with the full bound digest) and every Lab apply step to business_recovered, each `audit:<seq>`; the run 4 approval reads decided 01:39:48Z / expires 01:54:48Z / consumed 01:40:03Z; the served bundle carries the new console; full digest + copy checked in the local preview at desktop and 375 px (no horizontal scroll). Not checked: a new approval through the deployed console (needs the owner, run 5); the live site in the browser pane (pane blocked the site's assets)
- [x] 6. Timeline from the audit log only (lifecycle items), `diagnosis.llm_fused` audit record, alerts fired/resolved at recorded times; integration tests (patch item "proposed" after apply, alerts never "(resolved)" at start, every lifecycle item `audit:<seq>`, fusion item)
- [x] 7. Console: audit ref on timeline items, raw diff view, rule evidence vs LLM agreement panel; Vitest
- [ ] 8. Lint, types, full tests, CI
- [ ] 9. Deploy with no live experiment; check run 5's real records
