"""Give a paper somewhere to record where it was published.

Extraction reads the venue off the same front-matter line it takes the year
from, so the fact was already being computed and thrown away. Nullable with no
default, because a paper whose front matter states no venue genuinely has none
recorded -- an empty string would be indistinguishable from a preprint that
never named one.

Existing rows keep ``NULL``. Nothing backfills them: re-extraction requires
re-reading the PDF, which is the reindex operation's job rather than a
migration's.

Revision ID: 0005_paper_venue
Revises: 0004_job_type_comparison
Create Date: 2026-08-07
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0005_paper_venue"
down_revision = "0004_job_type_comparison"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("paper", sa.Column("venue", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("paper", "venue")
