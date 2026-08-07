"""Teach the job_type enum about paper comparison.

``job_type`` is a native PostgreSQL enum, so a new job kind is a schema change
rather than a code-only one -- which is rather the point of a native enum: a
worker cannot write a job type the database has not been told about.

**The downgrade rebuilds the type rather than dropping a value.** PostgreSQL has
no ``ALTER TYPE ... DROP VALUE``, so reversing this means creating the old type,
moving the column onto it, and dropping the new one. Any ``comparison`` rows are
deleted first: they cannot be represented in the old vocabulary, and rewriting
them to some other kind would misreport what a job did. CI reverses every
migration, so this path is exercised rather than decorative.

Values are spelled out literally rather than imported from ``core.db.models``:
a migration records the schema as it was at this revision. They are the enum
*values* (lowercase), matching ``_enum_values`` in the model layer.

Revision ID: 0004_job_type_comparison
Revises: 0003_job_result
Create Date: 2026-08-07
"""

from __future__ import annotations

from alembic import op

revision = "0004_job_type_comparison"
down_revision = "0003_job_result"
branch_labels = None
depends_on = None

_PREVIOUS_TYPES = ("ingest", "reindex", "experiment", "literature_review", "evaluate")


def upgrade() -> None:
    op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'comparison'")


def downgrade() -> None:
    values = ", ".join(f"'{value}'" for value in _PREVIOUS_TYPES)
    op.execute("DELETE FROM job WHERE type = 'comparison'")
    op.execute(f"CREATE TYPE job_type_old AS ENUM ({values})")
    op.execute("ALTER TABLE job ALTER COLUMN type TYPE job_type_old USING type::text::job_type_old")
    op.execute("DROP TYPE job_type")
    op.execute("ALTER TYPE job_type_old RENAME TO job_type")
