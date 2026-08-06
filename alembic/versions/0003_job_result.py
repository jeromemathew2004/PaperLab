"""Give jobs somewhere to put a document-shaped result.

``result_ref`` points at an entity that already exists. A literature review, a
comparison, an evaluation report and a benchmark summary are documents with no
entity of their own, and a table per feature would be a migration per feature
for rows nothing else references. One nullable JSONB column serves all of them,
holding a self-describing envelope (schema_version, type, payload, metadata).

Values are spelled out literally rather than imported from ``core.db.models``:
a migration records the schema as it was at this revision.

Revision ID: 0003_job_result
Revises: 0002_job
Create Date: 2026-08-07
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003_job_result"
down_revision = "0002_job"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable, with no default: a job that has not finished has no result, and
    # an empty object would be indistinguishable from one that produced nothing.
    op.add_column(
        "job",
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("job", "result")
