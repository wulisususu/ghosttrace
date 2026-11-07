# Vendored AI Aegis SDK core

- Upstream: https://github.com/Goodevenin9/ai-aegis (Apache-2.0)
- Commit: `f95d5b86afdd4be1ecfad9ad57442439eb815098`
- File: `sdks/aegis-sdk-langgraph/aegis_sdk_langgraph/_core.py` (designed by Aegis to be vendored byte-identical)
- Changes: provenance header only.
- Reason: `aegis-sdk-langgraph` is not on PyPI and depends on `ai-aegis[app]` (pywebview); the core is stdlib-only.
