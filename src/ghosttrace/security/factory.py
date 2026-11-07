# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Process-wide security provider selection (in-process AI Aegis or sidecar)."""

from __future__ import annotations

from functools import lru_cache

from ghosttrace.config import get_settings
from ghosttrace.domain.ports import SecurityProvider


@lru_cache(maxsize=1)
def security_provider() -> SecurityProvider:
    settings = get_settings()
    from ghosttrace.security.policy import PolicySet

    policy = PolicySet(settings.ghosttrace_policy_file)
    if settings.aegis_mode == "sidecar":
        from ghosttrace.security.sidecar import AegisSidecarSecurityProvider

        return AegisSidecarSecurityProvider(policy, base_url=settings.aegis_base_url,
                                            timeout_seconds=settings.aegis_timeout_seconds)
    from ghosttrace.security.aegis import AegisSecurityProvider

    return AegisSecurityProvider(policy)
