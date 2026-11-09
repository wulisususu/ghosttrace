# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Stand-in for the API's manifest verification in code-path tests.

Several integration tests feed a constructed *real* runner result straight to a domain hook to
exercise the state machine. Since ADR-0015 the hooks also require the job's signed manifest to
have been verified by ``POST /runner/jobs/{id}/complete``; ``mark_attested`` records that fact
for such tests. The verification itself is tested end to end in
``tests/integration/test_runner_identity.py`` with real Ed25519 keys.
"""

from __future__ import annotations

from typing import Any

from ghosttrace.runner.attestation import STATUS_VERIFIED


def mark_attested(job: Any) -> None:
    job.attestation = {"status": STATUS_VERIFIED, "key_fingerprint": "ed25519:test-stand-in",
                       "manifest_digest": "sha256:test-stand-in", "artifact_ids": [],
                       "basis": "test stand-in: hook fed directly, no runner"}
