"""Unit tests for the CLI shell and settings resolution.

The CLI is deliberately thin, so these test the shell rather than the platform:
that every declared command actually loads and registers (a mistyped module name
in ``COMMAND_MODULES`` would otherwise produce a CLI silently missing a command),
and that flag-over-environment-over-default precedence holds, since that is the
rule every future command inherits by calling one function.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli.app import COMMAND_MODULES, build_app
from cli.context import resolve_settings
from core.services import build_one_provider

runner = CliRunner()


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's own configuration out of the assertions."""
    for name in ("PAPERS_DIR", "DATA_DIR", "CHROMA_DIR", "EMBEDDING_MODEL", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)


class TestCommandRegistration:
    def test_every_declared_command_module_loads(self) -> None:
        """A typo in COMMAND_MODULES must fail loudly, not drop a command."""
        for name in COMMAND_MODULES:
            module = importlib.import_module(f"cli.commands.{name}")
            assert callable(module.register)

    def test_the_mvp_commands_are_present(self) -> None:
        result = runner.invoke(build_app(), ["--help"])
        assert result.exit_code == 0
        assert "ingest" in result.output
        assert "ask" in result.output

    def test_bare_invocation_shows_help_rather_than_failing(self) -> None:
        """Someone typing `rag` should be taught the commands, not scolded."""
        assert "Commands" in runner.invoke(build_app(), []).output

    def test_an_unknown_command_is_an_error(self) -> None:
        assert runner.invoke(build_app(), ["frobnicate"]).exit_code != 0

    def test_each_command_carries_its_own_help(self) -> None:
        for name in COMMAND_MODULES:
            result = runner.invoke(build_app(), [name, "--help"])
            assert result.exit_code == 0, name


class TestSettingsResolution:
    def test_defaults_match_the_documented_layout(self, tmp_path: Path) -> None:
        settings = resolve_settings(
            papers_dir=tmp_path / "papers",
            chroma_dir=tmp_path / "chroma",
        )
        assert settings.embedding_model == "bge-small"
        assert settings.llm_provider == "ollama"
        # Unset rather than a literal: each provider declares its own free-tier
        # default, so no model name is written down outside the provider module
        # and switching provider does not mean also knowing its catalogue.
        assert settings.llm_model is None
        assert build_one_provider("ollama", settings).model_id == "llama3.2:3b"

    def test_the_environment_supplies_paths(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "from-env"))
        assert resolve_settings().chroma_dir == tmp_path / "from-env"

    def test_a_flag_beats_the_environment(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "from-env"))
        resolved = resolve_settings(chroma_dir=tmp_path / "from-flag")
        assert resolved.chroma_dir == tmp_path / "from-flag"

    def test_an_unset_flag_defers_rather_than_nulling(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Passing None must not overwrite the environment with a null."""
        monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "from-env"))
        assert resolve_settings(chroma_dir=None).chroma_dir == tmp_path / "from-env"

    def test_directories_are_created(self, tmp_path: Path) -> None:
        """A first run must not fail on a directory nobody was told to make."""
        papers, chroma = tmp_path / "p", tmp_path / "c"
        resolve_settings(papers_dir=papers, chroma_dir=chroma)
        assert papers.is_dir()
        assert chroma.is_dir()

    def test_creation_can_be_declined(self, tmp_path: Path) -> None:
        papers = tmp_path / "untouched"
        resolve_settings(papers_dir=papers, create_directories=False)
        assert not papers.exists()
