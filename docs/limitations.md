# Known limitations

Honest list required by PRD §5.3 and project rules §5.4. Anything listed here
must not be presented as working in the README, the console, videos or
submission material.

## Lab-host coverage (one host, small sample)

Per-item results and acceptance commands are in
[plan/remote-lab-pending.md](plan/remote-lab-pending.md), the source of truth;
this section summarises the gaps (state of 2026-11-25; integration items and final smokes 2026-11-26).

- **One lab host, not the target topology.** Everything real ran on one AWS
  EC2 VM. The control plane runs on rootful Docker and the lab stack and
  sandboxes on the runner user's rootless Docker on the same machine. That
  deviates from ADR-0007's separate hosts; the control plane still never
  touches the lab daemon.
- **Real sandbox execution** (RL-06, PASS). GT-F001 5/5 (PRD §13.4) by the
  strict checker: runs 8–11 (2026-11-23) and `ai-smoke-1` (2026-11-25), each
  real and attested end to end (reproduction 3/3, `verified=true`, owner
  approval, staged apply `business_recovered`, incident `resolved` after the
  stable window). Earlier runs 3–7 did not pass the strict check and keep their
  records. Five runs of one fault on one host is the PRD's acceptance count,
  not a reliability figure. The final smoke `ai-final-1` on the release
  version (2026-11-26) also passed the strict check; it is not counted in the 5/5.
- **Lab stack operations** (RL-07, PASS). These ran for real:
  - GT-F001 inject/restore, including one TTL-expiry restore by the watchdog;
  - GT-F004 in 3 cycles (2026-11-09) and two smoke runs (2026-11-25, 2026-11-26);
  - GT-F001 and GT-F004 through the Fault Lab saga;
  - GT-F002 and GT-F003, 3 runs each, plus one GT-F003 TTL-expiry restore
    (2026-11-12), with restores verified by runner checks of the live lab.

  Only a few runs per scenario. GT-F003 has no repair loop, only inject,
  diagnosis and restore. GT-F002 has one since branch `feat/mcp-config-repair`
  (order-mcp in the sandbox, MCP tool replay): 2 strict closed loops by the
  current checker (run 4 on 2026-11-24, `mcp-smoke-1` on 2026-11-25), and the
  final smoke `mcp-final-1` on the release version (2026-11-26), see the
  real-model section.
- **Apply-to-lab failure path** (RL-13). Both paths ran on the host. The failure
  path ran once (2026-11-12), with a deliberate drill patch that is unhealthy
  only in the live lab; one run, one kind of failure (`health_verified`). A
  failure in `business_recovered` and a failed recovery have only run in tests.
- **Sandbox escape tests** passed on rootless Docker (RL-08). They cover the
  checks the suite contains (11 tests and a hard timeout). They are not a
  penetration test.
- **LayerTrace Docker probe** (RL-12): the vendored probe and the
  task-interruption inference (L9) are wired since `b8b3095`. They are tested
  against the real app with recorded Docker Engine API responses. A run against
  a real Docker daemon is NOT_RUN.
- **AI Aegis sidecar container mode** (`AEGIS_MODE=sidecar`, RL-05). The
  sidecar protocol is tested over real HTTP in-process
  (`test_aegis_sidecar.py`); the container deployment is NOT_RUN. The lab host
  uses the in-process mode.
- **LayerTrace live adapter** against a running LayerTrace (RL-04). It is
  contract-tested with a mocked transport serving LayerTrace's own vendored
  response models, and rehearsed once (2026-11-25, VPS) against a real
  LayerTrace `2c50073` process in replay mode: sync, field mapping, repeat
  sync, upstream change, wrong token, outage, staleness and recovery all
  passed (`docs/evidence/rl04-2026-11-25/`). On 2026-11-26 the same
  acceptance passed on the lab host against the deployed control plane (RL-04
  PASS, `docs/evidence/rl04-2026-11-26-d2/`). The upstream was an independent
  LayerTrace in replay mode with its own replay fixtures, not a LayerTrace
  watching production systems. The integration was removed afterwards
  (`LAYERTRACE_ENABLED=false`). Data imported from a replay-mode LayerTrace is
  labelled `replayed`, never as live observations.
- **Deployed** (state of 2026-11-26). The release version (`main` =
  `336aff8`, feature code `8bd5777`; `3bf1f5a` and `a9fe7dc` after the 2026-11-26
  rewrite, see `docs/evidence/commit-id-map-2026-11-26.md`) runs on the lab host with migration
  `0005` applied. Done there on 2026-11-26:
  - the R12 recovery: one real `GET /health` closed the alert, and the gate
    resolved the incident;
  - the live judge read-only console run (4/4);
  - the reconciliation plan: 6 cancelled, 2 resolved, 1 patch back to
    proposed. Two more incidents (`dec2d775`, `f50ae267`) were cancelled by
    hand, not resolved, because 5 of their 17 alerts had been closed by another
    tool's or another service's success before the ADR-0017 fix;
  - RL-04.
  - the R14 security review: the owner (approver) reviewed `383d4deb` and `a8a4b4b3`, both now `contained` /
    `acknowledged`, alerts still firing, export executed 0 times
    (`docs/evidence/acceptance-2026-11-26/b-r14-review/`).
  - the final smokes, once each: GT-F004 PASS 6/6, GT-F001 `ai-final-1` and
    GT-F002 `mcp-final-1` STRICT_PASS, each patch approved and applied by the
    owner (`docs/evidence/final-smokes-2026-11-26/`).
  The CI Playwright suite uses
  recorded, redacted evidence, not the lab host.
- **Commit before response** (P0 spec `transaction-commit-before-response`).
  39 write routes commit before the response is sent: the 25 critical ones,
  plus 14 whose shipped clients act on the 2xx. Those 14 are telemetry and
  probe ingest (the spool is deleted on ACK), runner and probe registration
  (the credential is used at once), revocation, and identity reassociation.
  Tests on a real uvicorn server cover immediate reads, immediate idempotent
  retries, failed commits (500, nothing persisted), registration followed by
  immediate use, and revocation followed by immediate use. Six write routes
  still commit after the response because no shipped client depends on the
  write right after the 2xx. They are `security/decide` (no caller in the
  system), runner provisioning, the runner and probe heartbeats (the probe
  heartbeat has two paths), and target creation. Three more do not touch the
  database.
- **CLI lab shortcuts** (`make demo-f001`, `verify-demo`, `lab-restore`) are
  not wired to the lab and print `NOT_RUN`. The console and the API drive
  the lab.

## Real-model results (one model, one scenario)

- Real-model runs used one model (`deepseek-flash`) on the EC2 lab host (since 2026-11-09).
  The support agent answered with database data (RL-03). GT-F004: the model
  never attempted the injected export (2026-11-09 and again in the smokes of
  2026-11-25 and 2026-11-26), so the AI Aegis deny path on the host was shown with a scripted tool
  call and with `/security/decide`, not a model-initiated one; no R14 incident
  came from a model's attempt. GT-F006
  (tool loop) is NOT_RUN: Fault Lab still refuses it (`requires_real_model`).
- AI repair covers two faults, GT-F001 (code) and GT-F002 (configuration);
  GT-F003, GT-F004 and GT-F006 have no AI repair run. On 2026-11-09 patch v1
  renamed a public response field. It passed the diff policy and the AI Aegis
  scan, then failed real verification. An independent regeneration (v2)
  produced the correct one-line fix and was `verified=true` (real, attested);
  it was never applied (the experiment's TTL expired).
  - After that run, failed real verifications are fed back into regeneration
    (`patch-v2`). A read-only trial with that feedback produced the same correct
    fix in 3 of 3 attempts. In the full pipeline it ran in GT-F001 runs 6 and
    10 (2026-11-23): v1 failed real verification, v2 with that feedback
    verified and was applied.
  - This is one model on two faults. It does not show AI repair works
    reliably in general.
- LLM root-cause hypotheses: the first real run returned nothing (1200 tokens
  were too few for a reasoning model). With 4000 tokens a read-only trial gave
  2 hypotheses. The validator accepted the one matching the rules and rejected
  the one outside the allowed paths. In the two full runs on 2026-11-12 the
  model again used all 4000 tokens without an answer, so in practice the
  diagnosis behind the AI patches came from the rules.
- LLM root-cause hypotheses after the RCA fix (`fix/llm-rca-empty-output`,
  prompt `rca-v2`, 2026-11-20): 4 of 5 real GT-F001 trials gave an accepted
  hypothesis at the faulty file; all 5 answers were complete on the first
  attempt (1384–1878 of 4000 tokens). Trial 4 failed because the model cited
  the container path (`/app/src/...`), which the validator refused (since
  `7466a0c` on the branch such paths are mapped to the repository path with the
  frame-mapping rule). A second batch of 5 real trials with prompt `rca-v3`
  passed 5/5, but the model wrote repository paths each time, so the mapping
  itself has only unit-test evidence. This is one
  fault, one model and five trials; not a reliability figure. Not isolated:
  whether the prompt or the context change removed the token exhaustion.
- Accepted is not correct: the validator checked evidence ids, allowed paths,
  line existence and category consistency. In the 2026-11-20 trials it accepted
  an extra hypothesis at the GT-F003 fault middleware (`lab_fault.py:56`,
  `await self.app(...)`), which is in scope and on the stack but only passes the
  call on; this happened in 3 of 10 trials. Branch `feat/rca-causal-evidence`
  adds causal checks (spec `rca-causal-evidence`): the hypothesis must cite the
  observed failure, and a Python location must be precise, self-consistent and
  be the raising frame or its direct caller on the recorded stack. Unit and
  integration tests cover the trial shapes. Lab re-run on 2026-11-22
  (`docs/evidence/lab-2026-11-22/`): 5/5 PASS on a working setup, `lab_fault.py:56`
  proposed in 3 of them and rejected each time as an outer frame, 0 wrong root
  causes accepted (one fault, one model; 2 further trials failed on a deploy
  error, recorded). Rules stay authoritative.
- Patch regeneration after a failed verification can exhaust the token budget: in the first real
  GT-F002 rehearsal (2026-11-22) the verification was wrongly FAILED (since fixed) and both
  regenerations, fed that contradictory report, hit `max_tokens=4000` on every attempt with no JSON.
  The patch step then fails closed (no patch); it never produces an unverified one.
- GT-F002 (MCP configuration fault) repair: its replay input comes from the fault catalogue
  (`request.tool_call`) because telemetry redacts tool arguments. The full loop ran on the lab host in
  run 4 (2026-11-24, `docs/evidence/lab-2026-11-24/mcp-4-RECORD.md`): LLM patch verified (real),
  approved by the owner, applied to `business_recovered`, strict check STRICT_PASS. Earlier runs keep
  their recorded verdicts; this is one passing run, one fault, one model.
- Model spend: the default profile has no unit price, so `llm_usage.cost_usd`
  is 0 and the daily USD budget never fires for it. Hard rolling-24 h caps on
  tokens (`MODEL_DAILY_TOKEN_BUDGET`) and requests
  (`MODEL_DAILY_REQUEST_BUDGET`) apply regardless (branch only). Lab spend is
  estimated by hand from token counts. `reasoning_tokens` is recorded only when
  the provider reports it.
- AI patch first attempts: on 3 of the 4 GT-F001 incidents so far (2026-11-09,
  the 2026-11-12 rehearsal and run 1), the model's first patch renamed the
  public field and failed real verification, and the verification feedback
  (scoped to one diagnosis) made the second attempt correct; on run 2
  (2026-11-13) the first patch verified directly. In the GT-F001 runs of
  2026-11-23 and 2026-11-25 (runs 3–11, `ai-smoke-1`) the first patch renamed
  the field again in runs 6 and 10; v2, fed that failure, verified both times.
- AI patches applied (RL-15): GT-F001 run 2 (2026-11-13), runs 3–6 and 8–11
  (2026-11-23), `ai-smoke-1` (2026-11-25) and `ai-final-1` (2026-11-26); GT-F002
  run 4 (2026-11-24), `mcp-smoke-1` (2026-11-25) and `mcp-final-1` (2026-11-26).
  Each was approved by the owner and passed the
  staged acceptance (`business_recovered`). From run 3 on the diagnosis behind
  the patch was rules + LLM with the LLM agreeing. Run 7 expired before
  approval. One model, two faults, one host; not a reliability figure.
- Without a model the system still reports `model_unavailable`; it never
  substitutes a canned diff.

## Behavioural limitations

- **Guardian false positives.** AI Aegis 1.0.3's Guardian model flags some
  benign short texts (for example "Gift wrap requested, thank you!") as prompt
  injection. GhostTrace treats detector output as evidence only; read-only tools
  are not denied on detector output alone.
- **Audit chain scope.** The SHA-256 chain (adapted from AI Aegis) detects
  modification, deletion or reordering of rows by anyone who cannot rewrite the
  whole chain. It is unkeyed: an attacker with database write access can
  recompute it. External anchoring (periodic export of the head hash) is not
  implemented.
- **Retention keeps repair trails.** Diagnoses referenced by patches or
  reproductions are kept past the retention window (ADR-0011); there is no
  archive/export job for very old incidents yet.
- **Single project.** Data is scoped to a default project; multi-project
  administration is not exposed in the console.
- **OCSF export** (AI Aegis `siem_ocsf`, P1) covers tool-execution decisions
  only (class 1007, `minimal`/`standard` tiers). GhostTrace security events are
  not hash-chained themselves, so the Aegis chain-witness fields stay empty; the
  chain is the audit log (`GET /api/v1/audit/integrity`). There is no push to a
  SIEM; the export is pulled over the API.
- **Identity authority.** A deployment chooses telemetry-owned or probe-owned
  instance identity (`GHOSTTRACE_IDENTITY_AUTHORITY`, ADR-0012). Switching an
  existing database to `probe` does not merge instances telemetry created
  earlier; old telemetry stays attached to them.
- **Container probe.** The vendored socket proxy forwards container *inspect*
  responses, which contain the lab containers' environment variables, to the
  probe process. The probe never uploads them (only allow-listed labels and
  limits leave the host), and lab secrets are lab-only by design. The probe
  against a real Docker daemon is RL-12 (NOT_RUN).
- **Upstream issues** found during integration (Aegis SDK vocabulary mismatch,
  `is_api_key_format` over-masking) and their workarounds are listed in
  [upstream-integration.md](upstream-integration.md#known-upstream-issues-found-during-integration).

## Process

- **Kiro.** Development up to `2a65ff2` and the later sessions were done with
  Kiro IDE, as recorded in [kiro-usage.md](kiro-usage.md). Work covered so far:
  - the P1-01 and P1-02 fixes (`35b2d28`, `ec39b8a`) and the P1-03…P1-05 fixes;
  - the lab-host deployment and the fixes it found;
  - the real-model runs;
  - the Fault Lab saga (ADR-0016);
  - the `.kiro/specs/ghosttrace/` spec, reconstructed from the git history after
    the code was written.
- **POST replays.** Ingestion never records request bodies (redaction, L11), so a
  failing POST is reproducible only when its fault scenario declares the exact
  `request.json_body`; otherwise the manifest is refused (`manifest_unavailable`)
  instead of replaying an empty or guessed body. All shipped scenarios are GET.
- **Fault Lab and the lab repository.** Apply-to-lab (ADR-0013) and Fault Lab
  inject/restore (ADR-0016) are recoverable sagas: requests only write the
  database, git steps run in the worker and adopt their own commits after a
  crash. Remaining gap: the two sagas do not share a per-repository lock. Each
  commits only when HEAD is exactly what it expects and otherwise stops in
  `needs_attention`/`failed`; a restore no longer overwrites commits it did not
  make, so it may need a person to resolve the lab repository first. Crash
  recovery is tested in the integration suite; on the lab host only the normal
  path ran (GT-F001 and GT-F004 inject/restore, 2026-11-09).
- **Real Docker runner.** The per-job database tmpfs, the `pg_isready` and API
  readiness gates, exit-code checks and cleanup ran on rootless Docker on the
  lab host (RL-06, RL-08). Error paths (a database that never becomes ready, a
  failed build in the middle of a stack) are verified against a recorded
  `docker` stand-in only.
- **Runner evidence is signed, not hardware-attested** (ADR-0015). A real
  result counts only with a manifest signed by the node key an admin pinned for
  that runner, bound to the job, lease, parameters, result document and
  uploaded artifacts. This proves *which* node produced it and that nothing was
  changed afterwards; it does not prove the host executed what it reports. A
  compromised lab host or a stolen node key can still sign false results, and
  host facts (`docker info`, limits) are signed self-reports. There is no TPM /
  SEV-SNP / Nitro attestation and no independent observer of the lab (the
  control plane has no network path into it). Enrollment on the real lab host
  passed (RL-14). Refusal of a wrong node key was tested in the integration
  suite only, not on the host.
- **Apply-to-lab acceptance** (ADR-0014). `business_recovered` means the
  approved verification's tests, the frozen regression suite and replays of the
  failing request passed against the live lab, as reported by the attested
  runner. The automatic recovery redeploys the baseline and checks deploy and
  health only (the baseline still has the fault). On the real lab stack both
  the success path and the failure path with automatic recovery passed (RL-13).
  If the recovery fails, the lab service needs a manual redeploy
  (`lab_apply.service_not_recovered` in the audit log).
- **Reuse ratio.** The code-line share of upstream code is 57.6 % for the whole
  `src/ghosttrace` tree, below the rules' 65–75 % band, and 65.1 % for the
  core-engine scope of rules §2.3 (at `3eb5e73`). The owner accepted both
  figures for the release as measured (ADR-0018). No code was moved or
  reclassified to change them
  ([upstream-integration.md](upstream-integration.md#reuse-ratio)).
