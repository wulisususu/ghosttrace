#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Browser-test server (spec playwright-console-acceptance): the dev preview with one token per role.

Same stack and seed as ``scripts/dev_preview.py`` (real GhostTrace API + built console, PostgreSQL 16 via pgserver,
the support target driven by a scripted model, a simulated runner whose results are always SIMULATED). On top:
viewer / operator / approver / admin tokens, written to ``<state>/tokens.json`` (0600, git-ignored); only the path is
printed. Nothing here is evidence for a lab claim.

Usage: python scripts/e2e_server.py [--port 8090] [--state var/e2e] [--fresh]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

ROLES = {
    "viewer": "viewer",
    "operator": "viewer|operator",
    "approver": "viewer|approver",
    "admin": "viewer|operator|approver|admin",
}


def tokens(state: Path) -> dict[str, str]:
    path = state / "tokens.json"
    if path.exists():
        return dict(json.loads(path.read_text()))
    state.mkdir(parents=True, exist_ok=True)
    values = {role: f"e2e-{role}-{secrets.token_urlsafe(18)}" for role in (*ROLES, "ingest")}
    path.write_text(json.dumps(values))
    path.chmod(0o600)
    return values


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--state", type=Path, default=ROOT / "var" / "e2e")
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    state: Path = args.state.resolve()
    if args.fresh and state.exists():
        shutil.rmtree(state)
    state.mkdir(parents=True, exist_ok=True)
    values = tokens(state)

    import dev_preview  # noqa: E402  (scripts/ on sys.path; reuses its seed and PostgreSQL helpers)

    dev_preview.STATE = state  # its secrets, pgdata, lab repository and temp dirs live under this state dir
    dev_preview.ADMIN_TOKEN = values["admin"]
    dev_preview.INGEST_TOKEN = values["ingest"]
    _server, gt_url, lab_url = dev_preview.start_postgres(fresh=False)
    configured = ",".join(f"{role}:{roles}:{values[role]}" for role, roles in ROLES.items())
    os.environ.update({
        "GHOSTTRACE_ENV": "development", "DATABASE_URL": gt_url, "LAB_ENABLED": "true",
        "GHOSTTRACE_TOKENS": f"{configured},ingest:ingest:{values['ingest']}",
        "GHOSTTRACE_SESSION_SECRET": secrets.token_urlsafe(32) + secrets.token_urlsafe(16),
        "RUNNER_REGISTRATION_SECRET": secrets.token_urlsafe(24),
        "RUNNER_ALLOW_SIMULATED_SELF_REGISTRATION": "true",
        "LAB_REPO_PATH": str(state / "lab" / "target-repo"), "MODEL_PROVIDER": "none",
        "GHOSTTRACE_ARTIFACT_ROOT": str(state / "artifacts"), "GHOSTTRACE_WORKTREE_ROOT": str(state / "worktrees"),
        # Browser tests poll several pages in parallel; the per-client limit is for real deployments.
        "GHOSTTRACE_RATE_LIMIT_PER_MINUTE": "100000",
    })
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["database_url"] = gt_url
    command.upgrade(cfg, "head")
    asyncio.run(dev_preview._seed_then_release(gt_url, lab_url))
    import uvicorn

    from ghosttrace.api.app import create_app

    print(f"GhostTrace e2e server: http://127.0.0.1:{args.port}", flush=True)
    print(f"tokens per role: {state / 'tokens.json'}", flush=True)
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
