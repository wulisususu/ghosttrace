# ADR-0004: Dependency baseline

- Status: accepted (2026-11-07)

Resolved by uv on 2026-11-07 and locked in `uv.lock`: Python 3.12,
FastAPI 0.162.2, Starlette 1.10, Pydantic 2.14.3, SQLAlchemy 2.1.8,
Alembic 1.20.1, asyncpg 0.32.0, LangChain 1.4.9, langchain-core 1.7.6,
LangGraph 1.2.20, langchain-openai 1.7.4, MCP Python SDK 2.3.0 (`MCPServer`,
not the v1 `FastMCP`), OpenTelemetry 1.45.2, pgserver 0.1.4 (PostgreSQL 16.2
for tests). Vendored LayerTrace code (written for FastAPI 0.115 / SQLAlchemy
2.0) runs unchanged on these versions; its tests are part of CI.
