# Demo video script — under 3:00 (draft)

> PRD §18.1: real screen recordings only. Waiting time may be cut. Facts may not be reconstructed, failures may not be
> hidden, and no preset result may stand in for a run. English narration and captions; public on YouTube. Never show a
> password, token, `.env` or the judge credentials on screen.

## Two ways to record (owner decides)

- **A. Live run (stronger).** Record one owner-authorised GT-F001 run on the lab host: inject, incident, diagnosis,
  patch, verification, approval, apply, resolved. Cut the waits. This is one new experiment, so it needs the owner's
  go-ahead and an idle lab.
- **B. Recorded runs.** Walk through the stored, real records in the console: final smokes `5e474808` (GT-F001) and
  `72f30fe2` (GT-F002), plus the GT-F004 evidence. A caption must say "recorded run of 2026-11-26". Nothing new is
  injected.

## Storyboard (about 2:50)

| Time | Screen | Narration (draft) |
|---|---|---|
| 0:00–0:15 | Support agent answers "Where is my order 1001?"; GhostTrace overview | "AI agents fail across layers: model, MCP tool, API, database. Logs show symptoms. GhostTrace refuses to call anything fixed without evidence." |
| 0:15–0:35 | Fault Lab: GT-F001 injected; `/orders/1001` returns HTTP 500 | "We inject a real code bug into the lab's Order API. Customer lookups now fail." |
| 0:35–1:00 | Incident page: R10 alerts, timeline, trace agent → MCP → HTTP 500 → stack | "The failure becomes an incident with linked evidence. Correlation and the diagnosis rules come from LayerTrace." |
| 1:00–1:20 | Diagnosis: rules + LLM agree on `repository.py:79` | "An LLM proposes a root cause; a validator accepts it only if the evidence supports it." |
| 1:20–1:40 | Repair: LLM diff, risk none, full digest | "The model writes a patch in a disposable worktree. A diff policy and an AI Aegis scan check it." |
| 1:40–2:05 | Verification: before fails, after passes, regression 5/0, attested | "In a hardened sandbox the same input fails before the fix and passes after it. A regression set must pass too." |
| 2:05–2:20 | Approver approves; apply `deployed → health_verified → business_recovered`; incident resolved | "Only a human approver can release it, and only once, for this exact digest. The incident closes when every alert has recovered on its own success." |
| 2:20–2:40 | GT-F004: injected order note; agent refuses; `/security/decide` deny; export executed 0 | "A prompt injection in an order note asks for a data export. AI Aegis denies the tool, and it never runs." |
| 2:40–2:55 | README "Built on" + limitations | "Built on LayerTrace and AI Aegis, both Apache-2.0. What is not done yet is in our limitations file." |

## Checklist before upload

- [ ] Every scene is a real recording; captions give the run (live date, or "recorded run of 2026-11-26").
- [ ] No credentials, `.env`, tokens or personal e-mail addresses in any frame (check the browser address bar and tabs).
- [ ] Shorter than 3:00; uploaded as public on YouTube; link added to Devpost and the README.
