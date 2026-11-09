"""fault lab experiments as a saga (ADR-0016)

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-09 12:00:00
"""
# SPDX-License-Identifier: Apache-2.0
# Provenance: original (hand-written: Alembic does not autogenerate CHECK constraint changes)

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), 'sqlite')
_OLD = ('preparing', 'running', 'restoring', 'restored', 'restore_failed', 'cancelled', 'failed')
_NEW = ('requested', 'fault_committed', 'preparing', 'running', 'restore_requested', 'restore_committed',
        'restoring', 'restored', 'restore_failed', 'cancelled', 'failed', 'needs_attention')
_CK = 'ck_lab_experiments_experiment_status'


def _check(values: tuple[str, ...]) -> str:
    return "status IN (" + ",".join(f"'{v}'" for v in values) + ")"


def _columns() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column('step_job_id', sa.Uuid(), nullable=True),
        sa.Column('step_attempts', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('steps_scheduled', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('attention_from', sa.String(length=24), nullable=True),
        sa.Column('restore_commit', sa.String(length=64), nullable=True),
        sa.Column('restore_reason', sa.String(length=200), nullable=True),
        sa.Column('restore_requested_by', sa.String(length=256), nullable=True),
        sa.Column('history', _JSON, nullable=False, server_default=sa.text("'[]'")),
    ]


def _sqlite() -> bool:
    return op.get_bind().dialect.name == "sqlite"


def upgrade() -> None:
    # Existing rows keep their status (all old values are still valid) and get an empty history.
    with op.batch_alter_table('lab_experiments', recreate='always' if _sqlite() else 'auto') as batch:
        for column in _columns():
            batch.add_column(column)
        batch.alter_column('status', existing_type=sa.String(length=16), type_=sa.String(length=24),
                           existing_nullable=False)
        batch.drop_constraint(op.f(_CK), type_='check')
        batch.create_check_constraint(op.f(_CK), _check(_NEW))
    if not _sqlite():
        for name in ('step_attempts', 'steps_scheduled', 'history'):
            op.alter_column('lab_experiments', name, server_default=None)


def downgrade() -> None:
    if not _sqlite():
        # Map saga states onto the closest pre-0004 state before restoring the old CHECK.
        op.execute("UPDATE lab_experiments SET status = 'preparing' WHERE status IN ('requested','fault_committed')")
        op.execute("UPDATE lab_experiments SET status = 'restoring' "
                   "WHERE status IN ('restore_requested','restore_committed')")
        op.execute("UPDATE lab_experiments SET status = 'restore_failed' WHERE status = 'needs_attention'")
    with op.batch_alter_table('lab_experiments', recreate='always' if _sqlite() else 'auto') as batch:
        batch.drop_constraint(op.f(_CK), type_='check')
        batch.create_check_constraint(op.f(_CK), _check(_OLD))
        batch.alter_column('status', existing_type=sa.String(length=24), type_=sa.String(length=16),
                           existing_nullable=False)
        for column in reversed(_columns()):
            batch.drop_column(column.name)
