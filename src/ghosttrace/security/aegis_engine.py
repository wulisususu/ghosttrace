# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-dependency
# Uses: ai-aegis 1.0.3 aegis.app.server.routes.runtime_pipeline (the real Aegis
#   /api/runtime/pretool/decide route, unmodified).
"""Minimal AI Aegis engine sidecar for the lab stack.

Serves AI Aegis' own runtime pipeline router (five-stage pre-tool decision) so
agents using the AI Aegis SDK — and GhostTrace's sidecar provider — talk to the
real Aegis engine without the desktop ``aegis-app`` (pywebview) dependencies.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI


def create_engine_app() -> FastAPI:
    logging.getLogger("aegis").setLevel(logging.WARNING)
    from aegis.app.server.routes import runtime_pipeline

    app = FastAPI(title="AI Aegis engine (runtime pipeline)", version="ai-aegis-1.0.3")
    app.include_router(runtime_pipeline.router, prefix="/api")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "engine": "ai-aegis runtime pipeline 1.0.3"}

    return app


def main() -> None:  # pragma: no cover
    import uvicorn

    uvicorn.run(create_engine_app(), host="0.0.0.0", port=8741)  # noqa: S104 (container port)


if __name__ == "__main__":  # pragma: no cover
    main()
