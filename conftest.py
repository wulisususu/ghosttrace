# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Repository-wide fixtures: a real PostgreSQL 16 server for all test suites.

Started with ``pgserver`` (no Docker) unless ``GHOSTTRACE_TEST_DATABASE_URL``
points at an existing server.  Each suite creates its own database on it.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

TEST_TOKENS = (
    "admin:viewer|operator|approver|admin:test-admin-token-0123456789,"
    "viewer:viewer:test-viewer-token-0123456789,"
    "operator:viewer|operator:test-operator-token-012345,"
    "approver:viewer|approver:test-approver-token-012345,"
    "ingest:ingest:test-ingest-token-0123456789"
)


def _to_async(url: str) -> str:
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url.split("://", 1)[1]
    return url


@dataclass
class PgServer:
    base_uri: str
    _server: object | None

    def create_database(self, name: str) -> str:
        if self._server is not None:
            self._server.psql(f"DROP DATABASE IF EXISTS {name};")  # type: ignore[attr-defined]
            self._server.psql(f"CREATE DATABASE {name};")  # type: ignore[attr-defined]
            return _to_async(self._server.get_uri(name))  # type: ignore[attr-defined]
        import asyncio

        import asyncpg

        async def _create() -> None:
            conn = await asyncpg.connect(self.base_uri.replace("postgresql+asyncpg://", "postgresql://"))
            try:
                await conn.execute(f"DROP DATABASE IF EXISTS {name}")
                await conn.execute(f"CREATE DATABASE {name}")
            finally:
                await conn.close()

        asyncio.run(_create())
        head, _, _ = self.base_uri.rpartition("/")
        return f"{head}/{name}"


@pytest.fixture(scope="session")
def pg_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[PgServer]:
    external = os.environ.get("GHOSTTRACE_TEST_DATABASE_URL")
    if external:
        yield PgServer(_to_async(external), None)
        return
    try:
        import pgserver
    except ImportError:  # pragma: no cover
        pytest.skip("pgserver not installed and GHOSTTRACE_TEST_DATABASE_URL not set")
    data_dir = tmp_path_factory.mktemp("pgdata")
    server = pgserver.get_server(str(data_dir), cleanup_mode="stop")
    try:
        yield PgServer(_to_async(server.get_uri()), server)
    finally:
        server.cleanup()


@pytest.fixture(scope="session")
def pg_base_url(pg_server: PgServer) -> str:
    return pg_server.create_database("ghosttrace_test_" + uuid.uuid4().hex[:8])
