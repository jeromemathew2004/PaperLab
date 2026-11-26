"""Every settings class must read ``.env``, and this is the only thing that checks.

A missing ``env_file`` does not raise -- it silently falls back to the field's
default. That is what made this a real defect rather than a typo:
``DatabaseSettings`` was the one class of four without it, so a ``DATABASE_URL``
written into ``.env`` was ignored and the built-in ``postgres:postgres`` default
was used instead, surfacing much later as an authentication failure against a
file that looked correct. ``alembic/env.py`` resolves through the same class, so
the migrations went down with it.

Nothing about that is visible by reading a call site, and no other test would
catch it: the unit suite never reads ``.env``, and the integration suite is
excluded from the default run. Hence these.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic_settings import BaseSettings

from api.config import ApiSettings
from core.db.session import DatabaseSettings, normalize_database_url
from core.jobs import QueueSettings
from core.llm.credentials import ProviderCredentials
from core.services import AppSettings

SETTINGS_CLASSES = [
    ApiSettings,
    AppSettings,
    DatabaseSettings,
    ProviderCredentials,
    QueueSettings,
]
"""Every ``BaseSettings`` subclass the application ships.

Listed explicitly rather than discovered by walking subclasses: a new settings
class should require a deliberate line here, which is the moment someone asks
whether it needs ``.env`` too.
"""


class TestEveryClassReadsDotenv:
    @pytest.mark.parametrize("settings_class", SETTINGS_CLASSES, ids=lambda c: c.__name__)
    def test_declares_the_env_file(self, settings_class: type[BaseSettings]) -> None:
        assert settings_class.model_config.get("env_file") == ".env"

    def test_the_list_covers_what_the_application_defines(self) -> None:
        """A settings class absent from the list above is one nothing checks."""
        defined = {
            subclass
            for subclass in BaseSettings.__subclasses__()
            if subclass.__module__.startswith(("core.", "api."))
        }

        assert defined == set(SETTINGS_CLASSES)


class TestTheMechanismActuallyWorks:
    """Declaring ``env_file`` and *reading* the file are different claims."""

    def test_database_url_is_read_from_dotenv(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env_file = tmp_path / ".env"
        env_file.write_text(
            "DATABASE_URL=postgresql+psycopg://someone:secret@db.example:5432/from_dotenv\n",
            encoding="utf-8",
        )
        monkeypatch.chdir(tmp_path)
        # A real DATABASE_URL in the environment would take precedence over the
        # file and make this pass for the wrong reason.
        monkeypatch.delenv("DATABASE_URL", raising=False)

        assert DatabaseSettings().database_url.endswith("/from_dotenv")

    def test_the_environment_still_wins_over_the_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Precedence matters: a deployment sets variables, not files."""
        (tmp_path / ".env").write_text(
            "DATABASE_URL=postgresql+psycopg://a:b@localhost:5432/from_dotenv\n",
            encoding="utf-8",
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv(
            "DATABASE_URL", "postgresql+psycopg://a:b@localhost:5432/from_environment"
        )

        assert DatabaseSettings().database_url.endswith("/from_environment")

    def test_the_default_is_still_there_when_nothing_is_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An untouched checkout must still resolve to something runnable."""
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("DATABASE_URL", raising=False)

        assert DatabaseSettings().database_url.startswith("postgresql+psycopg://")


class TestDatabaseUrlNormalization:
    """A URL copied from psql or pgAdmin must work, not fail on a missing driver."""

    @pytest.mark.parametrize("scheme", ["postgresql", "postgres"])
    def test_a_driverless_scheme_is_pointed_at_psycopg3(self, scheme: str) -> None:
        normalized = normalize_database_url(f"{scheme}://user:pw@localhost:5432/db")

        assert normalized == "postgresql+psycopg://user:pw@localhost:5432/db"

    def test_the_rest_of_the_url_is_untouched(self) -> None:
        """Passwords with punctuation, ports and query parameters must survive."""
        normalized = normalize_database_url(
            "postgresql://u:p%40ss!@host.example:5433/db?sslmode=require"
        )

        assert normalized.endswith("u:p%40ss!@host.example:5433/db?sslmode=require")

    def test_an_explicit_driver_is_left_alone(self) -> None:
        """Overriding a stated intent would hide a real disagreement about
        what is installed behind a connection that happens to work."""
        url = "postgresql+psycopg2://user:pw@localhost:5432/db"

        assert normalize_database_url(url) == url

    @pytest.mark.parametrize("url", ["sqlite:///local.db", "mysql://u:p@localhost/db", "nonsense"])
    def test_a_non_postgres_url_is_refused_at_configuration_time(self, url: str) -> None:
        """There is no SQLite fallback -- the schema cannot run anywhere else."""
        with pytest.raises(ValueError, match="only supported database"):
            normalize_database_url(url)

    def test_settings_normalize_on_the_way_in(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@localhost:5432/research_rag")

        assert DatabaseSettings().database_url.startswith("postgresql+psycopg://")
