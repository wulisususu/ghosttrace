# Known limitations

Honest list required by PRD §5.3 and project rules §5.4. Anything listed here
must not be presented as working in the README, the console, videos or
submission material.

## Not yet run (needs a Docker lab host)

Tracked with acceptance commands in [plan/remote-lab-pending.md](plan/remote-lab-pending.md).

- **Real sandbox execution** (reproduction 3×, before/after verification,
  frozen regression suite) — `runner/executors/docker.py` is implemented and its
  Docker argument lists are unit-tested, but it has never executed against a
  Docker daemon. Consequently **no verification in any environment so far is
  `verified=true`**, and the end-to-end GT-F001 loop (inject → … → approval →
  apply → business recovery) has only been exercised with a simulated runner,
  whose results are labelled `SIMULATED` and can never be approved.
- **Lab stack operations** on labelled containers (inject/restore GT-F001…F004,
  apply-to-lab, health) — NOT_RUN.
- **Sandbox escape tests** (`deploy/lab-host/attack-tests/`) — written, NOT_RUN.
- **Container images and compose files** (`deploy/`) — authored, never built.
  The `uv` steps of the Dockerfiles were checked offline into a scratch
  environment; base images are pinned by tag, not yet by digest.
- **LayerTrace Docker probe** (`_vendor/layertrace/agents/vm_probe/`) and the
  task-interruption inference that depends on container-exit facts (L9) — not
  wired; GhostTrace derives task outcomes from task events and spans.
- **AI Aegis sidecar container mode** (`AEGIS_MODE=sidecar`) — the sidecar
  protocol is tested over real HTTP in-process (`test_aegis_sidecar.py`), the
  container deployment is NOT_RUN.
- **LayerTrace live adapter** against a running LayerTrace — contract-tested
  only, with a mocked transport serving LayerTrace's own vendored response
  models; no connection to a running LayerTrace has been made (RL-04).

## Real-model results (one model, one scenario)

- Real-model runs used one model (`deepseek-flash`) on the EC2 lab host (2026-11-09).
  The support agent answered with database data (RL-03). GT-F006 (tool loop)
  is still NOT_RUN.
- AI repair on GT-F001 only. Patch v1 renamed a public response field. It
  passed the diff policy and the AI Aegis scan, then failed real verification.
  An independent regeneration (v2) produced the correct one-line fix and is
  `verified=true` (real, attested). Applying v2 to the lab still waits for a
  human approval.
  - After that run, failed real verifications are fed back into regeneration
    (`patch-v2`). A read-only trial with that feedback produced the same correct
    fix in 3 of 3 attempts. It has not been run through the full pipeline.
  - This is one model on one code fault. It does not show AI repair works
    reliably in general.
- LLM root-cause hypotheses: the first real run returned nothing (1200 tokens
  were too few for a reasoning model). With 4000 tokens a read-only trial gave
  2 hypotheses. The validator accepted the one matching the rules and rejected
  the one outside the allowed paths.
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

- **Kiro.** Development up to `732bb2e` was done with Claude Code, not Kiro,
  and is recorded as such in [kiro-usage.md](kiro-usage.md). Kiro IDE has been
  used since 2026-11-09: the P1-01 and P1-02 fixes (`ee5f49f`, `fa3e29a`), the
  P1-03…P1-05 fixes, and the `.kiro/specs/ghosttrace/` spec, which was
  reconstructed from the git history after the code was written.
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
- **Real Docker runner.** The lab database's writable tmpfs, the `pg_isready` /
  API readiness gates, exit-code checks and cleanup are verified against a
  recorded `docker` stand-in only; behaviour on a real daemon is RL-06/RL-08
  (NOT_RUN).
- **Runner evidence is signed, not hardware-attested** (ADR-0015). A real
  result counts only with a manifest signed by the node key an admin pinned for
  that runner, bound to the job, lease, parameters, result document and
  uploaded artifacts. This proves *which* node produced it and that nothing was
  changed afterwards; it does not prove the host executed what it reports. A
  compromised lab host or a stolen node key can still sign false results, and
  host facts (`docker info`, limits) are signed self-reports. There is no TPM /
  SEV-SNP / Nitro attestation and no independent observer of the lab (the
  control plane has no network path into it). Enrollment on a real lab host is
  RL-14 (NOT_RUN).
- **Apply-to-lab acceptance** (ADR-0014). `business_recovered` means the
  approved verification's tests, the frozen regression suite and replays of the
  failing request passed against the live lab, as reported by the attested
  runner. The automatic recovery redeploys the baseline and checks deploy and
  health only (the baseline still has the fault). On a real lab stack this is
  RL-13 (NOT_RUN); if the recovery fails, the lab service needs a manual
  redeploy (`lab_apply.service_not_recovered` in the audit log).
- **Reuse ratio.** The code-line share of upstream code is 59.7 % for the whole
  `src/ghosttrace` tree and 67.6 % for the core-engine scope of rules §2.3 (after
  the original P1-03…P1-05 review fixes); which
  scope applies is for the rules owner to confirm
  ([upstream-integration.md](upstream-integration.md#reuse-ratio)).
