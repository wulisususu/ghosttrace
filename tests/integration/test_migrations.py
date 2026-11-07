# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Migration tests on real PostgreSQL and on SQLite (dialect differences are explicit)."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from ghosttrace.db import models  # noqa: F401
from ghosttrace.db.base import Base
from tests.conftest import run_migrations

pytestmark = [pytest.mark.pg]


def test_migration_head_matches_models_on_postgres(migrated_pg_url: str) -> None:
    sync_url = migrated_pg_url.replace("postgresql+asyncpg://", "postgresql+psycopg://")
    # asyncpg-only environment: compare via the async URL through alembic's own check.
    from alembic import command
    from alembic.config import Config
    from alembic.util.exc import CommandError

    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    cfg.attributes["database_url"] = migrated_pg_url
    try:
        command.check(cfg)  # raises if models drift from the migration head
    except CommandError as exc:  # pragma: no cover - failure path
        pytest.fail(f"models drift from migrations: {exc}")
    assert sync_url  # keep variable used for readability


def test_downgrade_and_upgrade_roundtrip_on_postgres(migrated_pg_url: str) -> None:
    run_migrations(migrated_pg_url, "base", downgrade=True)
    run_migrations(migrated_pg_url, "head")


def test_migrations_apply_on_sqlite(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'gt.db'}"
    run_migrations(url, "head")
    engine = create_engine(f"sqlite:///{tmp_path / 'gt.db'}")
    names = set(inspect(engine).get_table_names())
    expected = set(Base.metadata.tables)
    assert expected <= names
    run_migrations(url, "base", downgrade=True)
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
