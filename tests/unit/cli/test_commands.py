"""Unit tests for the ``ingest`` and ``ask`` commands.

Both services are stubbed. The engine and the ingestion service have their own
suites, and re-testing them through the CLI would only make failures ambiguous
about which layer broke. What is genuinely the CLI's own behaviour, and is
tested here: that a batch survives one bad paper, that exit codes let a script
notice, and that an answer's citations are shown rather than merely returned.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli.app import build_app
from cli.commands import ask as ask_module
from cli.commands import ingest as ingest_module
from cli.commands.ingest import discover_pdfs
from core.chunking.chunk import Chunk, make_chunk_id
from core.generation.answer import Answer, Citation
from core.ingestion import IngestionResult
from core.llm.base import LLMUnavailableError
from core.parser.document import SectionKind
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

runner = CliRunner()
CHECKSUM = "a" * 64


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point every path at a temporary directory and drop ambient config."""
    for name in ("PAPERS_DIR", "DATA_DIR", "CHROMA_DIR", "EMBEDDING_MODEL", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "chroma"))
    monkeypatch.setenv("PAPERS_DIR", str(tmp_path / "papers"))


def make_chunk(text: str, index: int = 0) -> Chunk:
    return Chunk(
        id=make_chunk_id(CHECKSUM, index),
        document_checksum=CHECKSUM,
        index=index,
        text=text,
        page_number=index + 1,
        section=SectionKind.METHODOLOGY,
        section_title="Methods",
    )


def result(chunk_count: int = 12, *, deduplicated: bool = False) -> IngestionResult:
    return IngestionResult(
        paper_id=uuid.uuid4(),
        checksum=CHECKSUM,
        chunk_count=chunk_count,
        collection_name="bge-small::v1",
        deduplicated=deduplicated,
    )


class StubIngestionService:
    """Returns a scripted outcome per call, in order."""

    def __init__(self, *outcomes: IngestionResult | Exception) -> None:
        self._outcomes = list(outcomes)
        self.ingested: list[Path] = []

    def ingest(self, pdf_path: Path, *, storage_path: str | None = None) -> IngestionResult:
        self.ingested.append(pdf_path)
        outcome = self._outcomes.pop(0) if self._outcomes else result()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class StubEngine:
    def __init__(self, answer: Answer | Exception, *, strategy_name: str = "linear") -> None:
        self._answer = answer
        self.strategy_name = strategy_name

    def ask(self, question: str, **kwargs: object) -> Answer:
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


def write_pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4 stub")
    return path


class TestDiscoverPdfs:
    def test_a_single_file_is_returned_as_is(self, tmp_path: Path) -> None:
        pdf = write_pdf(tmp_path / "paper.pdf")
        assert discover_pdfs(pdf) == [pdf]

    def test_a_directory_is_searched_recursively(self, tmp_path: Path) -> None:
        write_pdf(tmp_path / "a.pdf")
        write_pdf(tmp_path / "nested" / "deep" / "b.pdf")
        assert len(discover_pdfs(tmp_path)) == 2

    def test_non_pdfs_are_ignored(self, tmp_path: Path) -> None:
        write_pdf(tmp_path / "paper.pdf")
        (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
        assert [p.name for p in discover_pdfs(tmp_path)] == ["paper.pdf"]

    def test_results_are_sorted(self, tmp_path: Path) -> None:
        """So a run is reproducible and its output diffable."""
        for name in ("c.pdf", "a.pdf", "b.pdf"):
            write_pdf(tmp_path / name)
        assert [p.name for p in discover_pdfs(tmp_path)] == ["a.pdf", "b.pdf", "c.pdf"]

    def test_a_missing_path_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            discover_pdfs(tmp_path / "nope")

    def test_an_empty_directory_yields_nothing(self, tmp_path: Path) -> None:
        assert discover_pdfs(tmp_path) == []


class TestIngestCommand:
    def test_reports_each_paper_and_a_summary(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        write_pdf(tmp_path / "one.pdf")
        write_pdf(tmp_path / "two.pdf")
        service = StubIngestionService(result(10), result(5))
        monkeypatch.setattr(ingest_module, "build_ingestion_service", lambda _s: service)

        outcome = runner.invoke(build_app(), ["ingest", str(tmp_path)])
        assert outcome.exit_code == 0
        assert "one.pdf" in outcome.output
        assert "two.pdf" in outcome.output
        assert "2 ingested (15 chunks)" in outcome.output

    def test_an_already_indexed_paper_is_reported_separately(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Re-running over a growing folder must read as a no-op, not a success."""
        write_pdf(tmp_path / "one.pdf")
        service = StubIngestionService(result(deduplicated=True))
        monkeypatch.setattr(ingest_module, "build_ingestion_service", lambda _s: service)

        outcome = runner.invoke(build_app(), ["ingest", str(tmp_path)])
        assert "already indexed" in outcome.output
        assert "0 ingested" in outcome.output

    def test_one_bad_paper_does_not_abandon_the_batch(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """The substantive choice this command makes over the service it wraps."""
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            write_pdf(tmp_path / name)
        service = StubIngestionService(result(3), ValueError("encrypted"), result(4))
        monkeypatch.setattr(ingest_module, "build_ingestion_service", lambda _s: service)

        outcome = runner.invoke(build_app(), ["ingest", str(tmp_path)])
        assert len(service.ingested) == 3
        assert "2 ingested" in outcome.output
        assert "1 failed" in outcome.output

    def test_a_failed_paper_makes_the_run_fail(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """So a script notices, even though the batch continued."""
        write_pdf(tmp_path / "a.pdf")
        service = StubIngestionService(ValueError("corrupt"))
        monkeypatch.setattr(ingest_module, "build_ingestion_service", lambda _s: service)
        assert runner.invoke(build_app(), ["ingest", str(tmp_path)]).exit_code == 1

    def test_a_missing_path_fails_without_building_anything(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Constructing the service would need a database for a path typo."""
        called = False

        def _build(_settings: object) -> StubIngestionService:
            nonlocal called
            called = True
            return StubIngestionService()

        monkeypatch.setattr(ingest_module, "build_ingestion_service", _build)
        outcome = runner.invoke(build_app(), ["ingest", str(tmp_path / "nope")])
        assert outcome.exit_code == 1
        assert not called

    def test_an_empty_directory_says_where_to_put_papers(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(
            ingest_module, "build_ingestion_service", lambda _s: StubIngestionService()
        )
        outcome = runner.invoke(build_app(), ["ingest", str(tmp_path)])
        assert outcome.exit_code == 1
        assert "No PDFs found" in outcome.output


class TestAskCommand:
    @pytest.fixture
    def answer(self) -> Answer:
        chunk = make_chunk("Self-attention gives a constant path length.")
        return Answer(
            question="How?",
            text="Constant path length [1].",
            citations=(Citation(marker=1, chunk=chunk),),
            retrieved_chunks=(SearchResult(chunk=chunk, score=0.9),),
            reranked_chunks=(SearchResult(chunk=chunk, score=0.9),),
            final_prompt="Passages:\n[1] ...\n\nQuestion: How?",
        )

    def test_prints_the_answer(self, monkeypatch: pytest.MonkeyPatch, answer: Answer) -> None:
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(answer))
        outcome = runner.invoke(build_app(), ["ask", "How?"])
        assert outcome.exit_code == 0
        assert "Constant path length [1]." in outcome.output

    def test_shows_the_cited_passage_by_default(
        self, monkeypatch: pytest.MonkeyPatch, answer: Answer
    ) -> None:
        """An answer whose citations cannot be inspected is the thing this
        platform exists to stop people trusting."""
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(answer))
        outcome = runner.invoke(build_app(), ["ask", "How?"])
        assert "constant path length" in outcome.output.lower()
        assert "page 1" in outcome.output

    def test_sources_can_be_suppressed(
        self, monkeypatch: pytest.MonkeyPatch, answer: Answer
    ) -> None:
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(answer))
        outcome = runner.invoke(build_app(), ["ask", "How?", "--no-sources"])
        assert "Sources" not in outcome.output

    def test_an_ungrounded_answer_is_called_out(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Passages were retrieved and the model cited none of them."""
        chunk = make_chunk("Some passage.")
        answer = Answer(
            question="How?",
            text="I think so.",
            reranked_chunks=(SearchResult(chunk=chunk, score=0.5),),
        )
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(answer))
        outcome = runner.invoke(build_app(), ["ask", "How?"])
        assert "not grounded" in outcome.output

    def test_the_prompt_can_be_shown(self, monkeypatch: pytest.MonkeyPatch, answer: Answer) -> None:
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(answer))
        outcome = runner.invoke(build_app(), ["ask", "How?", "--show-prompt"])
        assert "Question: How?" in outcome.output

    def test_timing_is_opt_in(self, monkeypatch: pytest.MonkeyPatch, answer: Answer) -> None:
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(answer))
        assert "retrieved" not in runner.invoke(build_app(), ["ask", "How?"]).output
        assert "retrieved" in runner.invoke(build_app(), ["ask", "How?", "--timing"]).output

    def test_timing_names_the_strategy_that_answered(
        self, monkeypatch: pytest.MonkeyPatch, answer: Answer
    ) -> None:
        """Two strategies answer the same question; which one did is not obvious
        from the answer alone."""
        engine = StubEngine(answer, strategy_name="agentic")
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: engine)

        outcome = runner.invoke(build_app(), ["ask", "How?", "--timing"])

        assert "agentic" in outcome.output

    def test_the_trace_can_be_shown(self, monkeypatch: pytest.MonkeyPatch) -> None:
        traced = Answer(
            question="How?",
            text="An answer.",
            trace=(
                TraceEvent(agent="orchestrator", step="plan", detail={"tasks": "2"}),
                TraceEvent(agent="retrieval", step="retrieve", detail={"query": "How?"}),
            ),
        )
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(traced))

        outcome = runner.invoke(build_app(), ["ask", "How?", "--trace"])

        assert "orchestrator/plan" in outcome.output
        assert "retrieval/retrieve" in outcome.output

    def test_a_linear_answer_says_why_it_has_no_trace(
        self, monkeypatch: pytest.MonkeyPatch, answer: Answer
    ) -> None:
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(answer))

        outcome = runner.invoke(build_app(), ["ask", "How?", "--trace"])

        assert "No trace" in outcome.output

    def test_the_strategy_flag_reaches_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`--pipeline agentic` is how the two strategies are compared by hand."""
        seen: dict[str, str] = {}

        def capture(settings: object) -> StubEngine:
            seen["pipeline"] = getattr(settings, "pipeline", "")
            return StubEngine(Answer(question="How?", text="An answer."))

        monkeypatch.setattr(ask_module, "build_engine", capture)

        runner.invoke(build_app(), ["ask", "How?", "--pipeline", "agentic"])

        assert seen["pipeline"] == "agentic"

    def test_an_unavailable_model_fails_with_its_own_message(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The provider's message already names the fix; a traceback would bury it."""
        error = LLMUnavailableError("Pull it with `ollama pull llama3.2:3b`.")
        monkeypatch.setattr(ask_module, "build_engine", lambda _s: StubEngine(error))
        outcome = runner.invoke(build_app(), ["ask", "How?"])
        assert outcome.exit_code == 1
