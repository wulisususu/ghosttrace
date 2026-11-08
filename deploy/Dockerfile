# syntax=docker/dockerfile:1.7
# SPDX-License-Identifier: Apache-2.0
# GhostTrace platform image: API (+ built web console), worker, AI Aegis engine sidecar.
#
# Status: authored, NOT_RUN — Docker is not available in the development
# environment (docs/plan/remote-lab-pending.md RL-02). Base images are pinned
# by tag; record their digests on the lab host (RL-09) and replace the ARG
# defaults with tag@sha256:… before any release.
#
# Build from the repository root:  docker build -f deploy/Dockerfile -t ghosttrace:dev .

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG NODE_IMAGE=node:24-bookworm-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.7

FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------- web console
FROM ${NODE_IMAGE} AS web
WORKDIR /web
RUN corepack enable && corepack prepare pnpm@10.17.1 --activate
COPY apps/web/package.json apps/web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY apps/web/ ./
RUN pnpm build

# ---------------------------------------------------------------- python deps
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Lock resolution needs every workspace member's pyproject.toml.
COPY pyproject.toml uv.lock README.md ./
COPY examples/customer-support-agent/pyproject.toml examples/customer-support-agent/pyproject.toml
RUN uv sync --frozen --no-dev --package ghosttrace --no-install-workspace
# GhostTrace resolves rules/, policies/, alembic.ini and the lab target source
# relative to the repository root, so the image keeps the repository layout.
COPY src/ src/
COPY rules/ rules/
COPY policies/ policies/
COPY alembic.ini LICENSE NOTICE THIRD_PARTY_NOTICES.md ./
COPY examples/customer-support-agent/ examples/customer-support-agent/
RUN uv sync --frozen --no-dev --package ghosttrace

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE} AS runtime
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 ghosttrace \
 && useradd --system --uid 10001 --gid 10001 --home-dir /var/lib/ghosttrace --shell /usr/sbin/nologin ghosttrace \
 && mkdir -p /var/lib/ghosttrace && chown 10001:10001 /var/lib/ghosttrace
WORKDIR /app
COPY --from=build /app /app
COPY --from=web /web/dist /app/apps/web/dist
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GHOSTTRACE_ARTIFACT_ROOT=/var/lib/ghosttrace/artifacts \
    GHOSTTRACE_WORKTREE_ROOT=/var/lib/ghosttrace/worktrees \
    LAB_REPO_PATH=/var/lib/ghosttrace/lab/target-repo \
    GIT_CONFIG_GLOBAL=/var/lib/ghosttrace/.gitconfig
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --retries=5 \
  CMD ["python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health/live', timeout=3).status == 200 else 1)"]
# Listens on all interfaces inside the container; compose publishes it on 127.0.0.1 only.
CMD ["uvicorn", "ghosttrace.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
