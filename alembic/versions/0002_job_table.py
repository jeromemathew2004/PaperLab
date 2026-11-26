"""Add the job table backing every asynchronous operation.

Values are spelled out literally rather than imported from ``core.db.models``:
a migration records the schema as it was at this revision, and importing live
models would make old migrations change meaning as the models evolve.

Revision ID: 0002_job
Revises: 0001_initial
Create Date: 2026-08-06
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0002_job"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

_JOB_TYPES = ("ingest", "reindex", "experiment", "literature_review", "evaluate")
_JOB_STATUSES = ("queued", "running", "succeeded", "failed")


def upgrade() -> None:
    op.create_table(
        "job",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.Enum(*_JOB_TYPES, name="job_type"), nullable=False),
        sa.Column("status", sa.Enum(*_JOB_STATUSES, name="job_status"), nullable=False),
        sa.Column("result_ref", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_job_type", "job", ["type"], unique=False)
    op.create_index("ix_job_status", "job", ["status"], unique=False)
    op.create_index("ix_job_type_status", "job", ["type", "status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_job_type_status", table_name="job")
    op.drop_index("ix_job_status", table_name="job")
    op.drop_index("ix_job_type", table_name="job")
    op.drop_table("job")
    # Native enums outlive their table in PostgreSQL, so dropping the table is
    # not enough: a re-upgrade would fail on "type already exists".
    sa.Enum(name="job_status").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="job_type").drop(op.get_bind(), checkfirst=False)
