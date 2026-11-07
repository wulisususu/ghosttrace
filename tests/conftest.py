# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Shared test fixtures.

Database tests run against a **real PostgreSQL 16** server started with
``pgserver`` (no Docker), or against ``GHOSTTRACE_TEST_DATABASE_URL`` when set.
The schema is created by the real Alembic migrations, so migration drift is
caught by every database test.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from ghosttrace.config import Settings, set_settings

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_TOKENS = (
    "admin:viewer|operator|approver|admin:test-admin-token-0123456789,"
    "viewer:viewer:test-viewer-token-0123456789,"
    "operator:viewer|operator:test-operator-token-012345,"
    "approver:viewer|approver:test-approver-token-012345"
)


def _to_async(url: str) -> str:
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url.split("://", 1)[1]
    return url


@pytest.fixture(scope="session")
def pg_base_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    external = os.environ.get("GHOSTTRACE_TEST_DATABASE_URL")
    if external:
        yield _to_async(external)
        return
    try:
        import pgserver
    except ImportError:  # pragma: no cover
        pytest.skip("pgserver not installed and GHOSTTRACE_TEST_DATABASE_URL not set")
    data_dir = tmp_path_factory.mktemp("pgdata")
    server = pgserver.get_server(str(data_dir), cleanup_mode="stop")
    server.psql("CREATE DATABASE ghosttrace_test;")
    uri = server.get_uri("ghosttrace_test")
    try:
        yield _to_async(uri)
    finally:
        server.cleanup()


def run_migrations(url: str, revision: str = "head", *, downgrade: bool = False) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["database_url"] = url
    if downgrade:
        command.downgrade(cfg, revision)
    else:
        command.upgrade(cfg, revision)


@pytest.fixture(scope="session")
def migrated_pg_url(pg_base_url: str) -> str:
    run_migrations(pg_base_url)
    return pg_base_url


@pytest.fixture()
def settings(migrated_pg_url: str, tmp_path: Path) -> Iterator[Settings]:
    value = Settings(
        ghosttrace_env="test",
        database_url=migrated_pg_url,
        ghosttrace_tokens=TEST_TOKENS,
        ghosttrace_session_secret="test-session-secret-0123456789-abcdefghij",
        ghosttrace_artifact_root=tmp_path / "artifacts",
        ghosttrace_worktree_root=tmp_path / "worktrees",
        lab_enabled=True,
        lab_repo_path=tmp_path / "lab" / "target-repo",
        runner_registration_secret="test-runner-registration-secret-0123",
        model_provider="none",
    )
    set_settings(value)
    try:
        yield value
    finally:
        set_settings(None)


@pytest_asyncio.fixture()
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(settings.database_url, poolclass=NullPool)
    async with eng.begin() as conn:
        tables = (
            await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename <> 'alembic_version'"
                )
            )
        ).scalars().all()
        if tables:
            await conn.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE"))
    # Route the application's global session factory to this engine.
    from ghosttrace.db import session as db_session

    await db_session.dispose_engine()
    db_session._engine = eng
    db_session._sessionmaker = async_sessionmaker(eng, expire_on_commit=False)
    try:
        yield eng
    finally:
        db_session._engine = None
        db_session._sessionmaker = None
        await eng.dispose()


@pytest_asyncio.fixture()
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as sess:
        yield sess
        await sess.rollback()


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()
