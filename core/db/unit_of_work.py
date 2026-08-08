"""Bundles the repositories that must commit together into one transaction.

Ingestion writes a paper, its chunks, and an index version as a single logical
act. Handing the service a :class:`UnitOfWork` instead of a
:class:`~sqlalchemy.orm.Session` does two things: it keeps session plumbing out
of the orchestration logic, and it makes that logic testable without a database
-- a fake unit of work is three in-memory objects, whereas faking a ``Session``
means faking SQLAlchemy.

This is the seam the project's testing strategy depends on: business logic is
unit-tested against a stand-in, and the SQL underneath is covered by
``integration``-marked tests against a live PostgreSQL.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from core.db.repositories import (
    ChunkRepository,
    ExperimentRepository,
    IndexVersionRepository,
    PaperRepository,
)
from core.db.session import session_scope

__all__ = ["UnitOfWork", "UnitOfWorkFactory", "sqlalchemy_unit_of_work"]


@dataclass(frozen=True, slots=True)
class UnitOfWork:
    """The repositories participating in one transaction."""

    papers: PaperRepository
    chunks: ChunkRepository
    index_versions: IndexVersionRepository
    experiments: ExperimentRepository


UnitOfWorkFactory = Callable[[], AbstractContextManager[UnitOfWork]]
"""Opens a transaction and yields its repositories.

Committing on success and rolling back on error is the factory's
responsibility, not the caller's -- so a service using one cannot forget.
"""


def sqlalchemy_unit_of_work(session_factory: sessionmaker[Session]) -> UnitOfWorkFactory:
    """Build a :data:`UnitOfWorkFactory` backed by PostgreSQL.

    Args:
        session_factory: From :func:`core.db.session.build_session_factory`.

    Returns:
        A factory whose context manager commits on clean exit and rolls back on
        any exception.
    """

    @contextmanager
    def factory() -> Iterator[UnitOfWork]:
        with session_scope(session_factory) as session:
            yield UnitOfWork(
                papers=PaperRepository(session),
                chunks=ChunkRepository(session),
                index_versions=IndexVersionRepository(session),
                experiments=ExperimentRepository(session),
            )

    return factory
