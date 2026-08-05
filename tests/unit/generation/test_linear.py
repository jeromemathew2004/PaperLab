"""Unit tests for the ``linear`` pipeline strategy.

Every dependency is a stub, so these assert on the *wiring* the strategy owns
rather than on retrieval, ranking or generation quality -- each of which has its
own suite. What is easy to get silently wrong here, and is therefore what these
pin: that retrieval depth changes with the reranker (so a reranking experiment
is not confounded by context length), that the passages the model saw are the
same ones citations resolve against, that an empty corpus costs no model call,
and that the audit trail an `Answer` carries is actually populated.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence

import pytest
from langchain_core.language_models.chat_models import BaseChatModel

from core import registry
from core.chunking.chunk import Chunk, make_chunk_id
from core.generation.answer import Answer
from core.generation.base import PipelineStrategy
from core.generation.linear import NO_CONTEXT_ANSWER, LinearPipeline
from core.generation.prompts import Prompt
from core.llm.base import LLMProvider
from core.parser.document import SectionKind
from core.reranking.base import Reranker
from core.retrieval.base import Retriever
from core.retrieval.vector_store.base import SearchResult

CHECKSUM = "a" * 64

PROMPT = Prompt(
    id="test-qa",
    version=1,
    description="Test prompt.",
    system="Cite with [1].",
    template="Passages:\n{context}\n\nQuestion: {question}",
)


def passages(*texts: str) -> tuple[SearchResult, ...]:
    return tuple(
        SearchResult(
            chunk=Chunk(
                id=make_chunk_id(CHECKSUM, i),
                document_checksum=CHECKSUM,
                index=i,
                text=text,
                page_number=i + 1,
                section=SectionKind.METHODOLOGY,
                section_title="Methods",
            ),
            score=1.0 - i / 100,
        )
        for i, text in enumerate(texts)
    )


class StubRetriever(Retriever):
    """Returns a fixed ranking, recording what it was asked for."""

    def __init__(self, results: Sequence[SearchResult]) -> None:
        self._results = tuple(results)
        self.requested_k: int | None = None
        self.requested_query: str | None = None
        self.requested_checksums: Sequence[str] | None = None
        self.requested_sections: Sequence[SectionKind] | None = None

    def retrieve(
        self,
        query: str,
        k: int = 10,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> tuple[SearchResult, ...]:
        self.requested_query = query
        self.requested_k = k
        self.requested_checksums = document_checksums
        self.requested_sections = sections
        return self._results[:k]


class ReversingReranker(Reranker):
    """Reverses the shortlist, so any reordering is unmistakably the reranker's."""

    def __init__(self) -> None:
        self.calls = 0

    def rerank(
        self, query: str, results: Sequence[SearchResult], top_n: int = 5
    ) -> tuple[SearchResult, ...]:
        self.calls += 1
        return tuple(reversed(results))[:top_n]


class ScriptedProvider(LLMProvider):
    """Answers with a fixed string, recording the prompt and system it was given."""

    def __init__(self, response: str = "Grounded in [1].") -> None:
        self.response = response
        self.prompts: list[str] = []
        self.systems: list[str | None] = []

    @property
    def name(self) -> str:
        return "scripted"

    @property
    def model_id(self) -> str:
        return "scripted-model"

    @property
    def supports_tools(self) -> bool:
        return False

    @property
    def chat_model(self) -> BaseChatModel:  # pragma: no cover - never reached
        raise AssertionError("The linear pipeline must go through complete().")

    def validate(self) -> None:
        return None

    def complete(self, prompt: str, *, system: str | None = None) -> str:
        self.prompts.append(prompt)
        self.systems.append(system)
        return self.response

    def stream(self, prompt: str, *, system: str | None = None) -> Iterator[str]:
        raise AssertionError("The linear pipeline does not stream.")


def build(
    *,
    results: Sequence[SearchResult] | None = None,
    reranker: Reranker | None = None,
    response: str = "Grounded in [1].",
    **kwargs: object,
) -> tuple[LinearPipeline, StubRetriever, ScriptedProvider]:
    retriever = StubRetriever(results if results is not None else passages("alpha", "beta"))
    provider = ScriptedProvider(response)
    pipeline = LinearPipeline(
        retriever,
        provider,
        reranker=reranker,
        prompt=PROMPT,
        **kwargs,  # type: ignore[arg-type]
    )
    return pipeline, retriever, provider


class TestRegistration:
    def test_the_linear_strategy_is_registered(self) -> None:
        assert "linear" in registry.available("pipeline")

    def test_the_config_name_resolves(self) -> None:
        assert registry.get("pipeline", "linear") is LinearPipeline

    def test_it_is_a_pipeline_strategy(self) -> None:
        pipeline, _, _ = build()
        assert isinstance(pipeline, PipelineStrategy)
        assert pipeline.name == "linear"


class TestRetrievalDepth:
    def test_without_a_reranker_it_retrieves_exactly_what_the_prompt_takes(self) -> None:
        _, retriever, _ = build(top_n=5)
        assert retriever.requested_k is None
        pipeline, retriever, _ = build(top_n=5)
        pipeline.run("Why?")
        assert retriever.requested_k == 5

    def test_with_a_reranker_it_retrieves_deep(self) -> None:
        """Retrieve deep, rerank shallow -- the shape core/reranking exists for."""
        pipeline, retriever, _ = build(reranker=ReversingReranker(), top_n=5, candidate_k=40)
        pipeline.run("Why?")
        assert retriever.requested_k == 40

    def test_both_paths_put_the_same_number_of_passages_in_the_prompt(self) -> None:
        """Otherwise a with-versus-without-reranking experiment measures context
        length as much as ranking quality, and cannot answer what it was run to
        answer."""
        many = passages(*[f"p{i}" for i in range(30)])
        without, _, _ = build(results=many, top_n=4)
        with_, _, _ = build(results=many, reranker=ReversingReranker(), top_n=4, candidate_k=30)
        assert len(without.run("Why?").reranked_chunks) == 4
        assert len(with_.run("Why?").reranked_chunks) == 4

    def test_the_question_reaches_the_retriever_unmodified(self) -> None:
        pipeline, retriever, _ = build()
        pipeline.run("  How does attention scale?  ")
        assert retriever.requested_query == "  How does attention scale?  "

    def test_filters_are_passed_through(self) -> None:
        pipeline, retriever, _ = build()
        pipeline.run("Why?", document_checksums=["b" * 64], sections=[SectionKind.RESULTS])
        assert retriever.requested_checksums == ("b" * 64,)
        assert retriever.requested_sections == (SectionKind.RESULTS,)

    def test_empty_filters_are_normalised_to_none(self) -> None:
        """An absent filter and a filter naming nothing both mean no restriction."""
        pipeline, retriever, _ = build()
        pipeline.run("Why?", document_checksums=[], sections=[])
        assert retriever.requested_checksums is None
        assert retriever.requested_sections is None


class TestReranking:
    def test_the_reranker_decides_prompt_order(self) -> None:
        pipeline, _, provider = build(
            results=passages("alpha", "beta"), reranker=ReversingReranker(), top_n=2
        )
        answer = pipeline.run("Why?")
        assert [r.chunk.text for r in answer.reranked_chunks] == ["beta", "alpha"]
        assert provider.prompts[0].index("beta") < provider.prompts[0].index("alpha")

    def test_the_pre_rerank_ranking_is_kept(self) -> None:
        """Both lists are what make "did reranking help?" answerable at all."""
        pipeline, _, _ = build(
            results=passages("alpha", "beta"), reranker=ReversingReranker(), top_n=2
        )
        answer = pipeline.run("Why?")
        assert [r.chunk.text for r in answer.retrieved_chunks] == ["alpha", "beta"]

    def test_no_reranker_is_a_supported_configuration(self) -> None:
        pipeline, _, _ = build(results=passages("alpha", "beta"), top_n=2)
        answer = pipeline.run("Why?")
        assert [r.chunk.text for r in answer.reranked_chunks] == ["alpha", "beta"]
        assert answer.metadata["reranker"] == "none"


class TestGeneration:
    def test_the_prompt_carries_the_numbered_passages(self) -> None:
        pipeline, _, provider = build(results=passages("alpha"), top_n=1)
        pipeline.run("Why?")
        assert "[1] (page 1, methodology)" in provider.prompts[0]
        assert "alpha" in provider.prompts[0]

    def test_instructions_are_sent_separately_from_the_passages(self) -> None:
        """The mechanism keeping untrusted chunk text out of the instruction slot
        (PRD.md §13): rules go in the system message, passages in the user one."""
        pipeline, _, provider = build()
        pipeline.run("Why?")
        assert provider.systems[0] == PROMPT.system
        assert PROMPT.system not in provider.prompts[0]

    def test_the_exact_prompt_is_recorded(self) -> None:
        """Faithfulness scoring needs the context the model actually saw; a
        prompt reconstructed later from config is a guess (PRD.md §12)."""
        pipeline, _, provider = build()
        answer = pipeline.run("Why?")
        assert answer.final_prompt == provider.prompts[0]

    def test_the_answer_text_is_the_model_output(self) -> None:
        pipeline, _, _ = build(response="Self-attention is O(1) [1].")
        assert pipeline.run("Why?").text == "Self-attention is O(1) [1]."


class TestCitations:
    def test_markers_resolve_against_the_reranked_passages(self) -> None:
        """Not the retrieved ones. Numbering follows prompt order, so resolving
        against the pre-rerank list would cite the wrong chunk whenever the
        reranker moved anything."""
        pipeline, _, _ = build(
            results=passages("alpha", "beta"),
            reranker=ReversingReranker(),
            response="See [1].",
            top_n=2,
        )
        answer = pipeline.run("Why?")
        assert answer.citations[0].chunk.text == "beta"

    def test_an_invented_marker_yields_no_citation(self) -> None:
        pipeline, _, _ = build(results=passages("alpha"), response="See [4].", top_n=1)
        answer = pipeline.run("Why?")
        assert answer.citations == ()
        assert answer.is_grounded is False

    def test_an_answer_citing_a_real_passage_is_grounded(self) -> None:
        pipeline, _, _ = build(response="See [1].")
        assert pipeline.run("Why?").is_grounded is True


class TestEmptyCorpus:
    def test_retrieving_nothing_costs_no_model_call(self) -> None:
        """A question against an empty index must not pay for generation, and a
        small model given no passages is exactly the case that answers from
        prior knowledge instead."""
        pipeline, _, provider = build(results=())
        answer = pipeline.run("Why?")
        assert provider.prompts == []
        assert answer.text == NO_CONTEXT_ANSWER

    def test_it_is_a_normal_answer_rather_than_an_error(self) -> None:
        """The evaluation harness has to be able to score this outcome."""
        pipeline, _, _ = build(results=())
        answer = pipeline.run("Why?")
        assert isinstance(answer, Answer)
        assert answer.citations == ()
        assert answer.final_prompt == ""


class TestProvenance:
    def test_metadata_identifies_the_run(self) -> None:
        """Without this an answer cannot be attributed to a strategy, prompt
        version or model after the fact -- which is what a linear-versus-agentic
        comparison reads back."""
        pipeline, _, _ = build()
        metadata = pipeline.run("Why?").metadata
        assert metadata["pipeline"] == "linear"
        assert metadata["prompt"] == "test-qa@1"
        assert metadata["provider"] == "scripted"
        assert metadata["model"] == "scripted-model"

    def test_the_reranker_is_named_when_present(self) -> None:
        pipeline, _, _ = build(reranker=ReversingReranker())
        assert pipeline.run("Why?").metadata["reranker"] == "ReversingReranker"

    def test_the_question_is_carried_on_the_answer(self) -> None:
        pipeline, _, _ = build()
        assert pipeline.run("How does attention scale?").question == "How does attention scale?"


class TestValidation:
    @pytest.mark.parametrize("question", ["", "   ", "\n\t"])
    def test_an_empty_question_is_rejected(self, question: str) -> None:
        pipeline, _, provider = build()
        with pytest.raises(ValueError, match="empty question"):
            pipeline.run(question)
        assert provider.prompts == []

    @pytest.mark.parametrize("top_n", [0, -1])
    def test_non_positive_top_n_is_rejected(self, top_n: int) -> None:
        with pytest.raises(ValueError, match="top_n must be at least 1"):
            build(top_n=top_n)

    def test_candidate_k_below_top_n_is_rejected(self) -> None:
        """Reranking fewer candidates than the prompt wants can only return short."""
        with pytest.raises(ValueError, match="must be at least top_n"):
            build(reranker=ReversingReranker(), top_n=10, candidate_k=5)

    def test_candidate_k_is_irrelevant_without_a_reranker(self) -> None:
        """Nothing is reranked, so a shallow candidate pool cannot starve it."""
        pipeline, _, _ = build(top_n=10, candidate_k=1)
        assert pipeline.run("Why?") is not None
