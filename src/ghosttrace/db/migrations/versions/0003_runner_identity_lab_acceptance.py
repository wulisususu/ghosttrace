"""runner identity, attested results, staged lab acceptance

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-09 03:30:00
"""
# SPDX-License-Identifier: Apache-2.0
# Provenance: original (hand-written: Alembic does not autogenerate CHECK constraint changes)

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

import ghosttrace.db.base

revision: str = '0003'
down_revision: str | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), 'sqlite')
_OLD = ('requested', 'committed', 'dispatched', 'applied', 'simulated', 'rollback_pending', 'rolled_back',
        'aborted', 'needs_attention')
_NEW = ('requested', 'committed', 'dispatched', 'deployed', 'health_verified', 'business_recovered', 'simulated',
        'rollback_pending', 'rolled_back', 'aborted', 'needs_attention')


def _check(values: tuple[str, ...]) -> str:
    return "status IN (" + ",".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    with op.batch_alter_table('runners') as batch:
        batch.add_column(sa.Column('provisioned_by', sa.String(length=256), nullable=True))
        batch.add_column(sa.Column('public_key', sa.Text(), nullable=True))
        batch.add_column(sa.Column('key_fingerprint', sa.String(length=100), nullable=True))
        batch.add_column(sa.Column('enroll_nonce_hash', sa.String(length=64), nullable=True))
        batch.add_column(sa.Column('enroll_nonce_expires_at', ghosttrace.db.base.UTCDateTime(timezone=True), nullable=True))
    with op.batch_alter_table('jobs') as batch:
        batch.add_column(sa.Column('attestation', _JSON, nullable=True))
    with op.batch_alter_table('artifacts') as batch:
        batch.add_column(sa.Column('received_sha256', sa.String(length=64), nullable=True))
    if _sqlite():
        # SQLite (dialect differences are explicit, see test_migrations): table rebuild, empty saga table.
        with op.batch_alter_table('lab_applies', recreate='always') as batch:
            batch.add_column(sa.Column('acceptance', _JSON, nullable=False, server_default=sa.text("'{}'")))
            batch.drop_constraint(op.f('ck_lab_applies_lab_apply_status'), type_='check')
            batch.create_check_constraint(op.f('ck_lab_applies_lab_apply_status'), _check(_NEW))
        return
    op.add_column('lab_applies', sa.Column('acceptance', _JSON, nullable=False, server_default=sa.text("'{}'")))
    op.alter_column('lab_applies', 'acceptance', server_default=None)
    # A pre-0003 "applied" saga had only a running container as evidence: it is NOT promoted to
    # business_recovered; it is kept as "deployed" (deployment proven, acceptance never ran).
    op.drop_constraint(op.f('ck_lab_applies_lab_apply_status'), 'lab_applies', type_='check')
    op.execute("UPDATE lab_applies SET status = 'deployed' WHERE status = 'applied'")
    op.create_check_constraint(op.f('ck_lab_applies_lab_apply_status'), 'lab_applies', _check(_NEW))


def _sqlite() -> bool:
    return op.get_bind().dialect.name == "sqlite"


def downgrade() -> None:
    if _sqlite():
        with op.batch_alter_table('lab_applies', recreate='always') as batch:
            batch.drop_constraint(op.f('ck_lab_applies_lab_apply_status'), type_='check')
            batch.create_check_constraint(op.f('ck_lab_applies_lab_apply_status'), _check(_OLD))
            batch.drop_column('acceptance')
    else:
        op.drop_constraint(op.f('ck_lab_applies_lab_apply_status'), 'lab_applies', type_='check')
        op.execute("UPDATE lab_applies SET status = 'applied' "
                   "WHERE status IN ('deployed','health_verified','business_recovered')")
        op.create_check_constraint(op.f('ck_lab_applies_lab_apply_status'), 'lab_applies', _check(_OLD))
        op.drop_column('lab_applies', 'acceptance')
    with op.batch_alter_table('artifacts') as batch:
        batch.drop_column('received_sha256')
    with op.batch_alter_table('jobs') as batch:
        batch.drop_column('attestation')
    with op.batch_alter_table('runners') as batch:
        batch.drop_column('enroll_nonce_expires_at')
        batch.drop_column('enroll_nonce_hash')
        batch.drop_column('key_fingerprint')
        batch.drop_column('public_key')
        batch.drop_column('provisioned_by')
