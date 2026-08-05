"""Initial schema: paper, index_version, chunk.

Values are spelled out literally rather than imported from ``core.db.models``:
a migration records the schema as it was at this revision, and importing live
models would make old migrations change meaning as the models evolve.

Revision ID: 0001_initial
Revises:
Create Date: 2026-08-05
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

_PAPER_STATUS = ("processing", "ready", "failed")
_SECTION_KINDS = (
    "front_matter",
    "abstract",
    "introduction",
    "related_work",
    "methodology",
    "results",
    "discussion",
    "conclusion",
    "references",
    "appendix",
    "acknowledgements",
    "other",
)


def upgrade() -> None:
    op.create_table(
        "paper",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("abstract", sa.Text(), nullable=True),
        sa.Column("doi", sa.Text(), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("authors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("keywords", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(*_PAPER_STATUS, name="paper_status"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_paper_checksum", "paper", ["checksum"], unique=True)
    op.create_index("ix_paper_status", "paper", ["status"], unique=False)

    op.create_table(
        "index_version",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("collection_name", sa.Text(), nullable=False),
        sa.Column("embedding_model", sa.Text(), nullable=False),
        sa.Column("embedding_model_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_index_version_collection_name", "index_version", ["collection_name"], unique=True
    )

    op.create_table(
        "chunk",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("paper_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column(
            "section",
            sa.Enum(
                *_SECTION_KINDS,
                native_enum=False,
                create_constraint=True,
                length=32,
                name="ck_chunk_section",
            ),
            nullable=False,
        ),
        sa.Column("section_title", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["paper_id"], ["paper.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("paper_id", "chunk_index", name="uq_chunk_paper_index"),
        sa.CheckConstraint("page_number >= 1", name="ck_chunk_page_number_positive"),
        sa.CheckConstraint("chunk_index >= 0", name="ck_chunk_index_non_negative"),
    )
    op.create_index("ix_chunk_paper_id", "chunk", ["paper_id"], unique=False)
    op.create_index("ix_chunk_paper_id_section", "chunk", ["paper_id", "section"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chunk_paper_id_section", table_name="chunk")
    op.drop_index("ix_chunk_paper_id", table_name="chunk")
    op.drop_table("chunk")

    op.drop_index("ix_index_version_collection_name", table_name="index_version")
    op.drop_table("index_version")

    op.drop_index("ix_paper_status", table_name="paper")
    op.drop_index("ix_paper_checksum", table_name="paper")
    op.drop_table("paper")

    # create_table emits CREATE TYPE for a native enum but drop_table does not
    # drop it, so an un-dropped paper_status would break a re-upgrade.
    sa.Enum(name="paper_status").drop(op.get_bind(), checkfirst=True)
