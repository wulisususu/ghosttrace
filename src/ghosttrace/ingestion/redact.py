# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: LayerTrace@2c50073 ingestion/redaction.py (vendored: redact_attributes, scrub_value)
#   and ai-aegis 1.0.3 aegis.utils.security (mask_sensitive_value).
"""Two-stage redaction before persistence (PRD FR-02, §11.4).

Stage 1 (LayerTrace): prohibited keys (prompts, completions, tool arguments,
Authorization, Cookie, API keys, environment) are dropped and token/e-mail/
phone patterns scrubbed in values — applied inside the vendored
``ingest_batch`` and here for OTLP attributes.
Stage 2 (AI Aegis + GhostTrace patterns): sensitive-named keys masked with
``mask_sensitive_value``; free text (exception messages, stack traces) scrubbed
for bearer tokens, URI user-info and ``*_SECRET=…`` style assignments while
keeping file paths and line numbers.
"""

from __future__ import annotations

import re
from typing import Any

from aegis.utils.security import mask_sensitive_value

from ghosttrace._vendor.layertrace.apps.control_plane.ingestion.redaction import (
    redact_attributes,
    scrub_value,
)

REDACTION_VERSION = "v1"
_ID_KEY = re.compile(r"(?:^|_|\.)(?:id|ids|trace_id|span_id|task_id|digest|hash)$")
_URI_USERINFO = re.compile(r"(?P<scheme>[a-z][a-z0-9+.\-]*://)[^/\s:@]+:[^/\s@]+@", re.IGNORECASE)
_ENV_ASSIGN = re.compile(
    r"\b(?P<name>[A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_KEY|APIKEY|PRIVATE_KEY|ACCESS_KEY)[A-Z0-9_]*)\s*[=:]\s*\S+"
)
# Same key fragments as AI Aegis sanitize_dict_for_logging's defaults. Aegis' *value*
# heuristic (any 20+ char token looks like a key) is not used: it masks ordinary
# identifiers such as tool names, so values are scrubbed by pattern instead.
_SENSITIVE_KEY_FRAGMENTS = (
    "api_key", "apikey", "api-key", "token", "secret", "password", "pwd", "private_key",
    "privatekey", "private-key", "authorization", "bearer", "credential", "credentials",
)
_COOKIE_HEADER = re.compile(r"(?i)\b(cookie|set-cookie)\s*:\s*[^\n]+")
_AUTH_HEADER = re.compile(r"(?i)\b(authorization)\s*:\s*[^\n]+")


def scrub_text(text: str) -> str:
    """Scrub secrets from free text; file paths and line numbers are preserved."""

    out = scrub_value(text)  # LayerTrace token / e-mail / phone patterns
    out = _URI_USERINFO.sub(lambda m: f"{m['scheme']}[REDACTED:userinfo]@", out)
    out = _ENV_ASSIGN.sub(lambda m: f"{m['name']}=[REDACTED:secret]", out)
    out = _COOKIE_HEADER.sub(lambda m: f"{m.group(1)}: [REDACTED:cookie]", out)
    out = _AUTH_HEADER.sub(lambda m: f"{m.group(1)}: [REDACTED:credential]", out)
    return out


def redact_for_storage(attributes: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return (redacted attributes, removed key names)."""

    stage1 = redact_attributes(attributes)
    cleaned = stage1.attributes
    # Stage 2 on everything except identifiers (Aegis' value heuristics would mask hex ids).
    ids = {k: v for k, v in cleaned.items() if _ID_KEY.search(k.lower())}
    masked: dict[str, Any] = {}
    for key, value in cleaned.items():
        if key in ids:
            continue
        if any(fragment in key.lower() for fragment in _SENSITIVE_KEY_FRAGMENTS):
            masked[key] = mask_sensitive_value(str(value) if value is not None else None)
        elif isinstance(value, str):
            masked[key] = scrub_text(value)
        elif isinstance(value, list):
            masked[key] = [scrub_text(v) if isinstance(v, str) else v for v in value]
        else:
            masked[key] = value
    return {**masked, **ids}, sorted(stage1.removed_keys)
