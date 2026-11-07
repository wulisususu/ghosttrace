#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Autogenerate an Alembic revision against a throwaway real PostgreSQL (pgserver).

Usage: python scripts/autogen_migration.py "message" REV_ID
The generated file must be reviewed before committing.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pgserver

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    message, rev_id = sys.argv[1], sys.argv[2]
    with tempfile.TemporaryDirectory() as data:
        server = pgserver.get_server(data, cleanup_mode="stop")
        server.psql("CREATE DATABASE autogen;")
        url = server.get_uri("autogen").replace("postgresql://", "postgresql+asyncpg://")
        env = dict(os.environ, DATABASE_URL=url)
        alembic = str(Path(sys.executable).with_name("alembic"))
        subprocess.run([alembic, "upgrade", "head"], env=env, cwd=ROOT, check=True)
        subprocess.run(
            [alembic, "revision", "--autogenerate", "-m", message, "--rev-id", rev_id],
            env=env, cwd=ROOT, check=True,
        )
        server.cleanup()
    for path in (ROOT / "src/ghosttrace/db/migrations/versions").glob(f"{rev_id}_*.py"):
        text = path.read_text().replace("ghosttrace.db.base.UUIDList(astext_type=Text())", "ghosttrace.db.base.UUIDList()")
        path.write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
