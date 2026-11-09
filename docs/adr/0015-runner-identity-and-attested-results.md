# ADR-0015: Provisioned runner identity and signed evidence manifests

- Status: accepted by the development agent; **awaiting confirmation by the rules owner** (rules §10, architecture change)
- Date: 2026-11-09
- Review finding: P1-05

## Context

Anyone holding `RUNNER_REGISTRATION_SECRET` could register a runner and declare
its own executor kind, capabilities and targets (`runner/registry.py`). The API
accepted `execution_mode=real` from any runner registered as `docker`, and the
verifier turned such results into `verified=true`. If the registration secret
or one runner credential leaked, the control plane had no independent evidence
that a result came from the trusted lab host, for that job, unmodified.

## Decision

1. **Admin provisioning.** `POST /api/v1/runners` (admin) creates the trusted
   runner record: name, executor kind, capabilities, an explicit list of lab
   target ids, and the **pinned Ed25519 public key** of the node. A docker
   runner without a key or without targets is refused; one key cannot be
   pinned to two live runners. Capabilities, targets, labels and concurrency
   of a provisioned runner are never taken from its registration request.
2. **Enrollment with proof of possession.** The node key is generated on the
   lab host (`ghosttrace-runner --print-public-key`; PEM, mode 0600, never
   regenerated). To obtain a credential the runner asks for a single-use nonce
   (`POST /api/v1/runners/enroll-challenge`, with the registration secret) and
   signs it; the nonce is consumed even when the signature fails. The secret
   alone no longer creates or takes over a real runner.
3. **Self-registration only for simulated runners**, and only with
   `RUNNER_ALLOW_SIMULATED_SELF_REGISTRATION=true` (default `false`). A
   simulated runner can never hold the `docker` capability. Its results stay
   `simulated` and can never be verified.
4. **Signed evidence manifest per real result.** On `complete` the runner sends
   `attestation = {manifest, signature}`; the manifest binds runner id, key
   fingerprint, job id and kind, lease attempt, target id, the job payload
   digest, a digest of the lease token, the digest of the exact result
   document, the SHA-256 of every artifact uploaded for the job (of the bytes
   sent, before server-side redaction; stored as `artifacts.received_sha256`),
   host facts (`docker info` subset, sandbox limits) and a timestamp. The
   control plane verifies the signature with the pinned key and every binding
   against what it knows independently (the job row, the lease, the result it
   received, the artifact rows). Any mismatch → `422 attestation_invalid`, an
   audit event, and the result is not recorded. A verified manifest is stored
   on the job (`jobs.attestation`).
5. **`execution_mode=real` is not evidence.** Domain hooks check
   `is_attested(job)`: verification is `verified=true` only with a PASSED
   verdict **and** an attested real result; a reproduction moves the workflow
   to `reproduced` only when attested; apply-to-lab acceptance (ADR-0014)
   counts only when attested. Lab experiments record whether their result was
   attested.

## What this does and does not prove

- Proves: the result was produced by the holder of the node key an admin
  pinned for this runner, for this job, lease and parameters; neither the
  result nor its artifacts were changed afterwards; the runner may serve only
  the targets and job kinds the admin granted.
- Does **not** prove that the host executed what it reports. A compromised
  lab host (or a stolen node key) can still sign false results. There is no
  hardware-rooted attestation (TPM quote, SEV-SNP/Nitro report) on this lab
  host, so host facts are **signed self-reports** and are labelled that way
  (`basis` field). Detecting a lying host needs an independent observer, for
  example a control-plane-side probe of the lab endpoint or a second runner
  on a different host; neither is deployed (no network path, ADR-0007).

## Alternatives considered

- **mTLS client certificates per runner.** Equivalent identity strength, but
  needs a CA and certificate rotation in the deployment and still does not
  sign the result document. Rejected for now; can replace step 2 later.
- **HMAC with a per-runner shared secret.** The control plane would hold the
  key that "proves" the runner's statements. Rejected.
- **Hardware attestation.** Not available on the lab host.

## Consequences

- Dependency: `cryptography` becomes a direct dependency (it was already locked
  transitively; ADR-0004).
- Existing self-registered docker runners must be revoked and provisioned
  again with a node key.
- New columns: `runners.{provisioned_by, public_key, key_fingerprint,
  enroll_nonce_hash, enroll_nonce_expires_at}`, `jobs.attestation`,
  `artifacts.received_sha256` (migration `0003`).
- Enrollment and attestation are tested with real keys against the real API;
  a provisioned runner on the lab host is RL-14 (NOT_RUN).
