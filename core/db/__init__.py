"""PostgreSQL persistence: models, session management, and repositories.

PostgreSQL is the only supported database (``system_design_document.md`` §8).
The schema uses Postgres-native types deliberately, so there is no SQLite
fallback — see :mod:`core.db.session`.
"""

from core.db.models import Base, Chunk, IndexVersion, Paper, PaperStatus
from core.db.repositories import ChunkRepository, IndexVersionRepository, PaperRepository
from core.db.session import (
    DatabaseSettings,
    build_engine,
    build_session_factory,
    session_scope,
)
from core.db.unit_of_work import UnitOfWork, UnitOfWorkFactory, sqlalchemy_unit_of_work

__all__ = [
    "Base",
    "Chunk",
    "ChunkRepository",
    "DatabaseSettings",
    "IndexVersion",
    "IndexVersionRepository",
    "Paper",
    "PaperRepository",
    "PaperStatus",
    "UnitOfWork",
    "UnitOfWorkFactory",
    "build_engine",
    "build_session_factory",
    "session_scope",
    "sqlalchemy_unit_of_work",
]
