"""Engine and session plumbing for the PostgreSQL database.

Sync SQLAlchemy rather than async: the RQ workers that run ingestion are sync
processes, and FastAPI runs sync dependencies in a threadpool without ceremony.
An async stack would add colour to every call site in the engine for no benefit
the MVP can currently spend.

PostgreSQL is the only supported database (``system_design_document.md`` §8).
There is deliberately no SQLite fallback: a fallback that is never exercised in
production is a second schema to keep correct, and the schema uses ``JSONB``,
native enums, and ``TIMESTAMPTZ`` that SQLite cannot represent faithfully.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

__all__ = [
    "DatabaseSettings",
    "build_engine",
    "build_session_factory",
    "session_scope",
]


class DatabaseSettings(BaseSettings):
    """Database connection configuration, read from the environment.

    Validated through Pydantic because configuration is a process edge
    (``docs/adr/0007-pydantic-at-the-edges.md``). The default points at a local
    Postgres so a developer with one running needs no environment at all; there
    is no default password worth shipping, so anything real must be set
    explicitly.
    """

    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/research_rag",
        description="SQLAlchemy URL. Must be a PostgreSQL driver URL.",
    )


def build_engine(url: str | None = None, *, echo: bool = False) -> Engine:
    """Create an engine for ``url``, or for ``DATABASE_URL`` from the environment.

    Args:
        url: SQLAlchemy connection URL. ``None`` reads :class:`DatabaseSettings`.
        echo: Log every statement. Useful when debugging a migration locally.

    Returns:
        An engine with pre-ping enabled, so a connection dropped by the server
        (or by a laptop sleeping) is detected and replaced rather than surfacing
        as a stale-connection error on the next query.
    """
    resolved = url if url is not None else DatabaseSettings().database_url
    return create_engine(resolved, echo=echo, pool_pre_ping=True, future=True)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a session factory bound to ``engine``.

    ``expire_on_commit=False`` so that objects stay readable after the
    transaction closes -- the ingestion path commits and then returns the
    ``Paper`` it just wrote, which would otherwise trigger a lazy reload against
    a finished session.
    """
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Run a block in one transaction, committing on success and rolling back on error.

    Args:
        factory: A factory from :func:`build_session_factory`.

    Yields:
        The session for the duration of the block.
    """
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
