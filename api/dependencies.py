"""Dependency injection: what a router is handed, and where it comes from.

Everything here resolves through :mod:`core.services`, the composition root the
CLI also uses. No router builds a pipeline, opens a session, or reads an
environment variable -- it declares what it needs and receives it built.

**The expensive things are cached for the process, not per request.** An
embedder holds model weights and a vector store holds a Chroma client;
rebuilding either per request would reload weights and reopen a database on
every question. ``lru_cache`` on the providers below is what makes the first
request slow and the rest fast, and overriding them in a test is one
``app.dependency_overrides`` entry either way.

**The engine is *not* cached.** It is cheap to assemble on top of a cached
vector store, and building it per request is what will let a future
``?pipeline=agentic`` parameter switch strategies without a process restart --
where a cached engine would pin whichever strategy the first caller chose.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from rq import Queue
from sqlalchemy.orm import Session, sessionmaker

from api.config import ApiSettings
from core.db.unit_of_work import UnitOfWorkFactory
from core.engine import RAGEngine
from core.jobs import JobService, build_queue
from core.retrieval.vector_store.base import VectorStore
from core.services import AppSettings, build_engine, build_vector_store
from core.services import session_factory as core_session_factory
from core.services import unit_of_work as core_unit_of_work

__all__ = [
    "ApiSettingsDep",
    "AppSettingsDep",
    "EngineDep",
    "JobServiceDep",
    "UnitOfWorkDep",
    "get_api_settings",
    "get_app_settings",
    "get_engine",
    "get_job_service",
    "get_session_factory",
    "get_unit_of_work",
    "get_vector_store",
]


@lru_cache(maxsize=1)
def get_api_settings() -> ApiSettings:
    """Server configuration -- key, origins, limits."""
    return ApiSettings()


@lru_cache(maxsize=1)
def get_app_settings() -> AppSettings:
    """Platform configuration -- embedder, retriever, model, strategy."""
    return AppSettings()


def get_session_factory() -> sessionmaker[Session]:
    """One connection pool for the process, not one per request.

    Delegates to the composition root rather than caching its own, so the
    request handlers and the lexical index share a pool. Two caches here would
    mean two pools, and a connection limit reached at half the configured
    concurrency.
    """
    return core_session_factory()


@lru_cache(maxsize=1)
def get_vector_store() -> VectorStore:
    """The vector index, holding its embedder and so its model weights."""
    return build_vector_store(get_app_settings())


@lru_cache(maxsize=1)
def get_job_service() -> JobService:
    """Writes job rows and hands work to the queue."""
    return JobService(get_session_factory(), build_queue())


@lru_cache(maxsize=1)
def get_queue() -> Queue:
    """The RQ queue, for the readiness probe to ping."""
    return build_queue()


def get_unit_of_work() -> UnitOfWorkFactory:
    """Opens a transaction and yields the repositories in it."""
    return core_unit_of_work()


def get_engine() -> RAGEngine:
    """The question-answering engine, built per request. See the module docstring."""
    return build_engine(get_app_settings())


ApiSettingsDep = Annotated[ApiSettings, Depends(get_api_settings)]
AppSettingsDep = Annotated[AppSettings, Depends(get_app_settings)]
EngineDep = Annotated[RAGEngine, Depends(get_engine)]
JobServiceDep = Annotated[JobService, Depends(get_job_service)]
UnitOfWorkDep = Annotated[UnitOfWorkFactory, Depends(get_unit_of_work)]
