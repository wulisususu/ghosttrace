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

## Blocked (needs an external model endpoint)

- The support agent with a real OpenAI-compatible model (tests use a scripted
  model; replies are marked accordingly). GT-F006 (tool loop) requires a real
  model.
- LLM-generated patches and LLM root-cause hypotheses against a real model. The
  code paths (budgets, retries, schema validation, evidence validator) are
  tested with a stubbed HTTP model. Without a model the system reports
  `model_unavailable`; it never substitutes a canned diff.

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
- **OCSF export** (AI Aegis `siem_ocsf`, P1) is not integrated.
- **Upstream issues** found during integration (Aegis SDK vocabulary mismatch,
  `is_api_key_format` over-masking) and their workarounds are listed in
  [upstream-integration.md](upstream-integration.md#known-upstream-issues-found-during-integration).

## Process

- **Kiro.** Development so far was done with Claude Code, not Kiro, and is
  recorded as such in [kiro-usage.md](kiro-usage.md). The `.kiro/` spec and
  steering files exist; no Kiro usage is claimed.
- **Reuse ratio.** The code-line share of upstream code is 61.0 % for the whole
  `src/ghosttrace` tree and 71.1 % for the core-engine scope of rules §2.3; which
  scope applies is for the rules owner to confirm
  ([upstream-integration.md](upstream-integration.md#reuse-ratio)).
