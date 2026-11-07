# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Project / target bootstrap and id mapping.

LayerTrace-derived tables key projects by UUID; GhostTrace's API uses a slug.
The default project's UUID is ``Settings.project_id`` (LayerTrace default).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ghosttrace.config import REPO_ROOT, get_settings
from ghosttrace.db.models import Project, Target

DEFAULT_TARGET_NAME = "support-agent-lab"


async def ensure_default_project(session: AsyncSession) -> Project:
    settings = get_settings()
    project = await session.get(Project, settings.ghosttrace_default_project)
    if project is None:
        project = Project(
            id=settings.ghosttrace_default_project,
            uuid=uuid.UUID(settings.project_id),
            name="GhostTrace demo project",
            owner_id="admin",
        )
        session.add(project)
        await session.flush()
    return project


async def ensure_default_target(session: AsyncSession) -> Target:
    project = await ensure_default_project(session)
    target = (
        await session.execute(
            select(Target).where(Target.project_id == project.id, Target.name == DEFAULT_TARGET_NAME)
        )
    ).scalar_one_or_none()
    if target is None:
        settings = get_settings()
        target = Target(
            project_id=project.id,
            name=DEFAULT_TARGET_NAME,
            kind="langgraph",
            environment="lab",
            code_ref=str(REPO_ROOT / "examples" / "customer-support-agent"),
            allowed_paths=[
                "src/support_target/order_api/",
                "src/support_target/order_mcp/",
                "src/support_target/config.py",
                "deploy/lab.env",
                "tests/",
            ],
            endpoints={
                "order_api": "http://order-api:8101",
                "order_mcp": "http://order-mcp:8102/mcp",
                "agent": "http://support-agent:8103",
            },
            otlp={"services": ["support-agent", "order-mcp", "order-api"]},
            lab_repo_path=str(settings.lab_repo_path),
            repair_scope={
                "repro_identity": "demo-ada",
                "frozen_regression": ["regression/test_order_api_regression.py"],
                "allow_new_files": ["tests/"],
                "deny_globs": ["**/pyproject.toml", "**/uv.lock", "**/*.lock", "**/.env*"],
                "max_files": 4,
                "max_changed_lines": 80,
            },
        )
        session.add(target)
        await session.flush()
    return target


async def project_uuid(session: AsyncSession, slug: str) -> uuid.UUID:
    project = await session.get(Project, slug)
    if project is None:
        raise KeyError(slug)
    return project.uuid


async def project_slug_for_uuid(session: AsyncSession, value: uuid.UUID) -> str:
    project = (await session.execute(select(Project).where(Project.uuid == value))).scalar_one_or_none()
    if project is None:
        raise KeyError(str(value))
    return project.id
