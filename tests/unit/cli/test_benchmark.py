"""Unit tests for ``rag benchmark metadata``.

The scoring itself is ``tests/unit/evaluation/`` -- what this owns is the shell:
that the report reaches stdout, and that the exit code makes the command usable
as a check rather than only as a display. A benchmark command that always exits
zero is a screenshot.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli.app import build_app
from core.evaluation.metadata import DEFAULT_DATASET

runner = CliRunner()


@pytest.fixture
def dataset() -> dict[str, object]:
    payload: dict[str, object] = json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))
    return payload


def written(path: Path, payload: dict[str, object]) -> str:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


class TestAPassingRun:
    def test_prints_the_report(self) -> None:
        result = runner.invoke(build_app(), ["benchmark", "metadata"])

        assert result.exit_code == 0
        assert "Metadata Evaluation" in result.output
        assert "Author Precision" in result.output

    def test_states_the_corpus_size(self) -> None:
        result = runner.invoke(build_app(), ["benchmark", "metadata"])

        assert "Corpus Size" in result.output


class TestAFailingRun:
    def broken(self, tmp_path: Path, payload: dict[str, object]) -> str:
        records = [dict(payload["records"][0])]  # type: ignore[index]
        records[0]["expected"] = dict(records[0]["expected"], title="Not The Title")
        return written(tmp_path / "broken.json", {"schema_version": 1, "records": records})

    def test_exits_nonzero(self, tmp_path: Path, dataset: dict[str, object]) -> None:
        """So CI and a pre-commit hook can use it, not just a human reading."""
        result = runner.invoke(
            build_app(), ["benchmark", "metadata", "--dataset", self.broken(tmp_path, dataset)]
        )

        assert result.exit_code == 1

    def test_names_the_failing_case(self, tmp_path: Path, dataset: dict[str, object]) -> None:
        result = runner.invoke(
            build_app(), ["benchmark", "metadata", "--dataset", self.broken(tmp_path, dataset)]
        )

        assert "Failing cases" in result.output

    def test_verbose_shows_expected_against_extracted(
        self, tmp_path: Path, dataset: dict[str, object]
    ) -> None:
        """The report says a field is wrong; only this says how."""
        result = runner.invoke(
            build_app(),
            ["benchmark", "metadata", "--dataset", self.broken(tmp_path, dataset), "-v"],
        )

        assert "expected: 'Not The Title'" in result.output
        assert "Attention Is All You Need" in result.output

    def test_quiet_by_default(self, tmp_path: Path, dataset: dict[str, object]) -> None:
        result = runner.invoke(
            build_app(), ["benchmark", "metadata", "--dataset", self.broken(tmp_path, dataset)]
        )

        assert "expected:" not in result.output


class TestBadInput:
    def test_a_missing_dataset_is_an_error(self, tmp_path: Path) -> None:
        result = runner.invoke(
            build_app(), ["benchmark", "metadata", "--dataset", str(tmp_path / "absent.json")]
        )

        assert result.exit_code != 0

    def test_an_empty_dataset_is_an_error(self, tmp_path: Path) -> None:
        """Scoring nothing perfectly is the failure this must never report."""
        path = written(tmp_path / "empty.json", {"schema_version": 1, "records": []})

        result = runner.invoke(build_app(), ["benchmark", "metadata", "--dataset", path])

        assert result.exit_code != 0
