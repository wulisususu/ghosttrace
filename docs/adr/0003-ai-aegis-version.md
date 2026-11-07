# ADR-0003: Pin AI Aegis to PyPI 1.0.3

- Status: accepted (2026-11-07)

## Evidence
The PyPI wheel `ai_aegis-1.0.3-py3-none-any.whl` was downloaded and compared
file-by-file (SHA-256) with the official repository commit
`f95d5b86afdd4be1ecfad9ad57442439eb815098`
(`https://github.com/Goodevenin9/ai-aegis`, verified to exist on 2026-11-07).
Identical: `app/services/pretool_pipeline.py`, `immune_learning.py`,
`chinese_security_rules.py`, `skill_scanner.py`,
`core/tool_permissions/engine.py`, `parser.py`, `guardian/runtime.py`,
`guardian/model.runtime.json.gz`, `core/modes/local/local_analyzer.py`,
`utils/security.py`, `app/database/repositories/custom_tools.py`,
`jit_access.py`, `rules/tool_permissions/aegis_tool_essential.yml`,
`rules/community/*`, `__init__.py`.

## Decision
Depend on `ai-aegis==1.0.3`; `uv.lock` records the wheel hash.
`aegis-sdk-langgraph` (not on PyPI, depends on `ai-aegis[app]` incl.
`pywebview`) is **not** installed; GhostTrace's tool boundary middleware calls
the same Aegis engine in-process (`security/aegis.py`). The sidecar/SDK mode
is an adapter (`AegisSidecarSecurityProvider`) for the remote lab.
