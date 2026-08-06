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

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

__all__ = [
    "DatabaseSettings",
    "build_engine",
    "build_session_factory",
    "normalize_database_url",
    "session_scope",
]

_DRIVER = "postgresql+psycopg"
"""psycopg 3, the only driver this project installs (``pyproject.toml``)."""

_DRIVERLESS_SCHEMES = ("postgresql://", "postgres://")
"""Schemes that name PostgreSQL without naming a driver.

Both are what real tooling hands you -- ``postgresql://`` from psql, pgAdmin and
connection strings generally, ``postgres://`` from the older Heroku-style form
that several hosts still emit. Neither says which DBAPI to use, so SQLAlchemy
picks its default, which is psycopg2: a package this project does not install and
never will. The resulting ``ModuleNotFoundError: No module named 'psycopg2'``
names a dependency that appears nowhere in the project, which is close to the
least actionable error a configuration mistake can produce.
"""


def normalize_database_url(url: str) -> str:
    """Point a PostgreSQL URL at psycopg 3, or explain why it cannot be used.

    Args:
        url: A SQLAlchemy or libpq connection URL.

    Returns:
        The URL with a driverless PostgreSQL scheme rewritten to
        ``postgresql+psycopg``. A URL that already names a driver is returned
        untouched -- an explicit ``+psycopg2`` is a statement of intent, and
        silently overriding it would hide a real disagreement about what is
        installed behind a working connection.

    Raises:
        ValueError: If the URL names a database that is not PostgreSQL. There is
            deliberately no SQLite fallback (``system_design_document.md`` §8):
            the schema uses JSONB, native enums and ``TIMESTAMPTZ``, so a URL
            pointing elsewhere cannot work and should say so at configuration
            time rather than at the first query.
    """
    for scheme in _DRIVERLESS_SCHEMES:
        if url.startswith(scheme):
            return f"{_DRIVER}://{url[len(scheme) :]}"
    if not url.startswith(("postgresql+", "postgres+")):
        raise ValueError(
            f"PostgreSQL is the only supported database, but DATABASE_URL is {url[:32]!r}. "
            f"Use a URL of the form {_DRIVER}://user:password@host:5432/dbname."
        )
    return url


class DatabaseSettings(BaseSettings):
    """Database connection configuration, read from the environment and ``.env``.

    Validated through Pydantic because configuration is a process edge
    (``docs/adr/0007-pydantic-at-the-edges.md``). The default points at a local
    Postgres so a developer with one running needs no environment at all; there
    is no default password worth shipping, so anything real must be set
    explicitly.

    ``env_file`` is not optional here, and its absence was a real defect: this
    class was the only one of the project's four settings classes without it, so
    a ``DATABASE_URL`` written into ``.env`` was silently ignored and the default
    below was used instead. That fails as an authentication error against a
    ``.env`` that looks correct -- and because ``alembic/env.py`` and
    :func:`build_engine` both resolve through this class, it takes the migrations
    down with it.
    """

    model_config = SettingsConfigDict(env_prefix="", extra="ignore", env_file=".env")

    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/research_rag",
        description="PostgreSQL URL. A driverless postgresql:// is upgraded to psycopg 3.",
    )

    @field_validator("database_url")
    @classmethod
    def _use_psycopg3(cls, url: str) -> str:
        """Normalize at the edge, where ADR-0007 says validation belongs."""
        return normalize_database_url(url)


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
