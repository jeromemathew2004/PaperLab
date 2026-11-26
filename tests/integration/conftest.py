"""Fixtures for tests that need a real PostgreSQL.

Everything here is used only by ``integration``-marked tests, which are excluded
from the default run. PostgreSQL is the only supported database
(``docs/adr/...`` / ``system_design_document.md`` §8), so these tests exercise
the real schema rather than a portable approximation.

The database is chosen by ``TEST_DATABASE_URL``, falling back to
``DATABASE_URL``, and both are read from ``.env`` as well as the environment --
the same edge every other settings class in the project reads. **These fixtures
truncate every table between tests**, so the separate variable exists to make
pointing them at a development database a deliberate act rather than an
accident.

A missing or unreachable server is a hard failure, not a skip: a silent skip in
CI would look identical to a passing suite while testing nothing.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from alembic.config import Config
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from core.db.models import Base
from core.db.session import build_engine, build_session_factory, normalize_database_url

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _DatabaseUrlSettings(BaseSettings):
    """Where the ``postgres``-marked tests point.

    A settings class rather than two ``os.environ.get`` calls so ``.env`` is
    honoured here exactly as it is everywhere else. Reading the environment
    directly was a real defect: a developer who put ``TEST_DATABASE_URL`` in
    ``.env``, as the other three settings classes invite, got a bare "set
    TEST_DATABASE_URL" failure against a file that already had it.

    It lives in the tests rather than beside
    :class:`~core.db.session.DatabaseSettings` because a test-only field on a
    production settings class is a field someone will eventually set in
    production.
    """

    model_config = SettingsConfigDict(env_prefix="", extra="ignore", env_file=".env")

    test_database_url: str = Field(default="", description="The throwaway test database.")
    database_url: str = Field(default="", description="Fallback when the above is unset.")


def _database_url() -> str:
    """The test database, normalized to psycopg 3 the way the application's is."""
    settings = _DatabaseUrlSettings()
    url = settings.test_database_url or settings.database_url
    return normalize_database_url(url) if url else ""


@pytest.fixture(scope="session")
def postgres_engine() -> Iterator[Engine]:
    """A connected engine with the migrated schema applied.

    Runs ``alembic upgrade head`` rather than ``metadata.create_all`` so the
    migration itself is exercised. A migration that drifts from the models would
    otherwise only be discovered in production.
    """
    url = _database_url()
    if not url:
        pytest.fail(
            "Integration tests need PostgreSQL. Set TEST_DATABASE_URL (or DATABASE_URL), "
            "e.g. postgresql+psycopg://postgres:postgres@localhost:5432/research_rag_test"
        )

    engine = build_engine(url)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as error:  # pragma: no cover - environment failure
        pytest.fail(f"Could not connect to PostgreSQL at {url!r}: {error}")

    config = Config(os.path.join(_PROJECT_ROOT, "alembic.ini"))
    config.set_main_option("script_location", os.path.join(_PROJECT_ROOT, "alembic"))

    # `alembic/env.py` deliberately takes its URL from DATABASE_URL and
    # overwrites whatever `sqlalchemy.url` holds, so that migrations can never
    # run against a different database than the application. Setting the option
    # here would therefore be silently ignored -- the environment variable is
    # the only lever -- and is scoped to these two calls so the rest of the
    # session cannot accidentally inherit a database-shaped environment.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", url)
        command.downgrade(config, "base")
        command.upgrade(config, "head")

    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(postgres_engine: Engine) -> sessionmaker[Session]:
    return build_session_factory(postgres_engine)


@pytest.fixture(autouse=True)
def clean_tables(request: pytest.FixtureRequest) -> Iterator[None]:
    """Empty every table before each ``postgres``-marked test.

    ``TRUNCATE ... CASCADE`` rather than dropping and recreating: it is far
    faster per test and keeps the migrated schema (including the enum type)
    exactly as the migration built it.

    Autouse, because a database test that forgets to ask for cleaning does not
    fail -- it contaminates whichever test runs next. But autouse applies to
    every test in this directory, and most of them (embeddings, reranking, LLM
    providers) never touch a database. So the database is resolved lazily and
    only for tests carrying the ``postgres`` marker: the marker that selects
    them in CI is the same one that opts them into truncation. Requesting
    ``postgres_engine`` as a parameter instead would make a running PostgreSQL a
    precondition for running a model-weights test, which is how those tests
    quietly became unrunnable on a machine without one.
    """
    if "postgres" not in request.keywords:
        yield
        return
    engine: Engine = request.getfixturevalue("postgres_engine")
    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield
