"""Unit tests for the :class:`RAGEngine` facade.

The engine is deliberately thin, so there is little to test and these say
exactly what that little is: that it forwards faithfully (a facade that quietly
reshapes its arguments is worse than none), and that the input validation it
owns happens *before* the strategy runs, so a blank question costs neither a
retrieval nor a model call regardless of which strategy is configured.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from core.engine import RAGEngine
from core.generation.answer import Answer
from core.generation.base import PipelineStrategy
from core.parser.document import SectionKind


class RecordingStrategy(PipelineStrategy):
    """Stands in for any strategy, recording exactly what it was handed."""

    def __init__(self, strategy_name: str = "linear") -> None:
        self._name = strategy_name
        self.calls: list[tuple[str, object, object]] = []
        self.answer = Answer(question="", text="stubbed")

    @property
    def name(self) -> str:
        return self._name

    def run(
        self,
        question: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Answer:
        self.calls.append((question, document_checksums, sections))
        return self.answer


class TestDelegation:
    def test_the_question_is_forwarded_unmodified(self) -> None:
        strategy = RecordingStrategy()
        RAGEngine(strategy).ask("  How does attention scale?  ")
        assert strategy.calls[0][0] == "  How does attention scale?  "

    def test_filters_are_forwarded(self) -> None:
        strategy = RecordingStrategy()
        RAGEngine(strategy).ask(
            "Why?", document_checksums=["a" * 64], sections=[SectionKind.ABSTRACT]
        )
        assert strategy.calls[0][1] == ["a" * 64]
        assert strategy.calls[0][2] == [SectionKind.ABSTRACT]

    def test_absent_filters_stay_absent(self) -> None:
        strategy = RecordingStrategy()
        RAGEngine(strategy).ask("Why?")
        assert strategy.calls[0][1:] == (None, None)

    def test_the_answer_is_returned_unchanged(self) -> None:
        """The engine adds nothing to the answer; the strategy owns its contents."""
        strategy = RecordingStrategy()
        assert RAGEngine(strategy).ask("Why?") is strategy.answer


class TestConfiguration:
    def test_the_configured_strategy_is_visible(self) -> None:
        """What an experiment record and a linear-versus-agentic comparison read."""
        assert RAGEngine(RecordingStrategy("agentic")).strategy_name == "agentic"

    def test_any_strategy_is_accepted(self) -> None:
        """Swapping strategies is a configuration change, not a code change."""
        for name in ("linear", "agentic"):
            assert RAGEngine(RecordingStrategy(name)).strategy_name == name


class TestValidation:
    @pytest.mark.parametrize("question", ["", "   ", "\n\t"])
    def test_an_empty_question_is_rejected(self, question: str) -> None:
        with pytest.raises(ValueError, match="empty question"):
            RAGEngine(RecordingStrategy()).ask(question)

    def test_nothing_runs_when_validation_fails(self) -> None:
        """Checked here so every strategy inherits it rather than repeating it."""
        strategy = RecordingStrategy()
        with pytest.raises(ValueError):
            RAGEngine(strategy).ask("")
        assert strategy.calls == []
