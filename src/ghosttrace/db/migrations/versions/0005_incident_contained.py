"""incident workflow terminal state ``contained`` (spec historical-alert-reconciliation)

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-26 00:00:00
"""
# SPDX-License-Identifier: Apache-2.0
# Provenance: original (hand-written: Alembic does not autogenerate CHECK constraint changes)
from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = ('detected', 'investigating', 'reproduced', 'patch_proposed', 'verifying', 'verified', 'awaiting_approval',
        'resolved', 'blocked', 'failed', 'cancelled', 'insufficient_evidence')
_NEW = (*_OLD, 'contained')
_CK = 'ck_incidents_incident_workflow'


def _check(values: tuple[str, ...]) -> str:
    return "workflow_status IN (" + ",".join(f"'{v}'" for v in values) + ")"


def _sqlite() -> bool:
    return op.get_bind().dialect.name == "sqlite"


def upgrade() -> None:
    with op.batch_alter_table('incidents', recreate='always' if _sqlite() else 'auto') as batch:
        batch.drop_constraint(op.f(_CK), type_='check')
        batch.create_check_constraint(op.f(_CK), _check(_NEW))


def downgrade() -> None:
    # A security disposition is a recorded human decision: refuse to lose it rather than map it to another state.
    contained = op.get_bind().execute(text("SELECT count(*) FROM incidents WHERE workflow_status = 'contained'")).scalar()
    if contained:
        raise RuntimeError(f"{contained} incident(s) are 'contained'; downgrading below 0005 would invalidate them")
    with op.batch_alter_table('incidents', recreate='always' if _sqlite() else 'auto') as batch:
        batch.drop_constraint(op.f(_CK), type_='check')
        batch.create_check_constraint(op.f(_CK), _check(_OLD))
