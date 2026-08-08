"""Add experiment and evaluation: Days 20-21's evaluation harness gets a home.

``experiment.pipeline_config`` and ``experiment.dataset_ref`` are inline JSONB
and text rather than foreign keys into separate ``pipeline_configuration`` and
``dataset`` tables the way ``system_design_document.md`` §8 originally
specifies -- nothing queries across experiments by configuration yet, so
normalising for that now would be speculative (see ``core/db/models.py``'s
``Experiment`` docstring). ``evaluation.experiment_id`` is unique, which is
what makes the relationship 1:1 rather than 1:many.

Revision ID: 0006_experiment_evaluation
Revises: 0005_paper_venue
Create Date: 2026-08-08
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0006_experiment_evaluation"
down_revision = "0005_paper_venue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "experiment",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("pipeline_config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dataset_ref", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "evaluation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["experiment_id"], ["experiment.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_evaluation_experiment_id", "evaluation", ["experiment_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_evaluation_experiment_id", table_name="evaluation")
    op.drop_table("evaluation")
    op.drop_table("experiment")
