"""The Day 12 checkpoint: ``engine.ask()`` end to end against a real model.

Excluded from the default run; needs a running Ollama with the default model::

    ollama pull llama3.2:3b
    uv run pytest -m integration -k pipeline

The unit suite proves the wiring with every dependency stubbed. What it cannot
prove is that a real 3B model, given this project's real prompt, actually
*follows* it -- and the whole citation mechanism rests on that. A model that
answers well but never emits ``[1]`` yields an answer with no citations, which
would pass every unit test here and be useless in the product.

Retrieval is BM25 over a handful of hand-written chunks rather than the full
ingestion path: this is a test of generation and citation, and involving PDF
parsing, embedding and a vector store would make a failure ambiguous about which
stage caused it. The end-to-end ingestion path has its own suite.
"""

from __future__ import annotations

import pytest

from core.chunking.chunk import Chunk, make_chunk_id
from core.engine import RAGEngine
from core.generation import LinearPipeline
from core.generation.linear import NO_CONTEXT_ANSWER
from core.llm import OllamaProvider
from core.parser.document import SectionKind
from core.retrieval.bm25 import BM25Retriever

pytestmark = pytest.mark.integration

CHECKSUM = "a" * 64

PASSAGES = [
    (
        "Self-attention connects every pair of positions with a constant number of "
        "operations, so the path length between two distant tokens does not grow with "
        "distance. This makes long-range dependencies easier to learn."
    ),
    (
        "The models are trained with the Adam optimizer and a linear warmup schedule "
        "over the first four thousand steps of training."
    ),
    (
        "We evaluate on the WMT 2014 English-to-German translation task and report "
        "BLEU scores for long sentences."
    ),
]


def corpus() -> list[Chunk]:
    return [
        Chunk(
            id=make_chunk_id(CHECKSUM, i),
            document_checksum=CHECKSUM,
            index=i,
            text=text,
            page_number=i + 1,
            section=SectionKind.METHODOLOGY,
            section_title="Methods",
        )
        for i, text in enumerate(PASSAGES)
    ]


@pytest.fixture(scope="module")
def engine() -> RAGEngine:
    """The shipped defaults: the real `qa.yaml`, the default local model."""
    provider = OllamaProvider()
    provider.validate()
    return RAGEngine(LinearPipeline(BM25Retriever(corpus()), provider, top_n=3))


QUESTION = "How does self-attention help with long-range dependencies?"


class TestTheCheckpoint:
    def test_a_question_produces_a_cited_answer(self, engine: RAGEngine) -> None:
        """Day 12's checkpoint in one assertion: retrieve, generate, cite."""
        answer = engine.ask(QUESTION)
        assert answer.text.strip()
        assert answer.is_grounded, f"model cited nothing: {answer.text!r}"

    def test_the_model_follows_the_citation_format(self, engine: RAGEngine) -> None:
        """The prompt asks for [1]-style markers, and every downstream citation
        feature depends on a 3B model actually complying."""
        answer = engine.ask(QUESTION)
        assert all(1 <= c.marker <= len(answer.reranked_chunks) for c in answer.citations)

    def test_citations_resolve_to_the_passage_that_supports_the_claim(
        self, engine: RAGEngine
    ) -> None:
        """Not merely to *a* passage. Only the first mentions self-attention."""
        answer = engine.ask(QUESTION)
        assert any("self-attention" in c.chunk.text.lower() for c in answer.citations)

    def test_the_answer_is_grounded_in_the_passages(self, engine: RAGEngine) -> None:
        answer = engine.ask(QUESTION)
        assert "path length" in answer.text.lower() or "distance" in answer.text.lower()


class TestAuditTrail:
    def test_the_recorded_prompt_is_what_was_sent(self, engine: RAGEngine) -> None:
        """Faithfulness scoring reads this back; a reconstruction would be a guess."""
        answer = engine.ask(QUESTION)
        assert "Passages:" in answer.final_prompt
        assert QUESTION in answer.final_prompt
        for citation in answer.citations:
            assert f"[{citation.marker}]" in answer.final_prompt

    def test_provenance_names_the_real_provider_and_model(self, engine: RAGEngine) -> None:
        metadata = engine.ask(QUESTION).metadata
        assert metadata["provider"] == "ollama"
        assert metadata["model"] == "llama3.2:3b"
        assert metadata["prompt"] == "qa@2"


class TestRefusal:
    def test_an_empty_corpus_is_answered_without_a_model_call(self) -> None:
        """The retriever finds nothing, so the deterministic refusal stands in --
        the case where a small model would otherwise answer from memory."""
        provider = OllamaProvider()
        engine = RAGEngine(LinearPipeline(BM25Retriever([]), provider, top_n=3))
        assert engine.ask(QUESTION).text == NO_CONTEXT_ANSWER

    def test_the_model_declines_when_retrieved_passages_do_not_answer(
        self, engine: RAGEngine
    ) -> None:
        """The harder refusal, and the one the prompt's "no prior knowledge" rule
        actually governs: passages *are* retrieved and are on-topic, but none
        answers the question. A model falling back on what it knows about the
        Transformer paper would answer confidently and wrongly.

        The first assertion is load-bearing. An earlier version of this test
        asked about authorship, which shares no lexical term with the corpus --
        so BM25 returned nothing, the deterministic refusal fired before any
        model call, and the test passed while proving nothing about the model.
        """
        answer = engine.ask("How many GPUs were used to train the models?")
        assert answer.retrieved_chunks, "retrieved nothing; this exercises the wrong path"

        text = answer.text.lower()
        assert any(
            phrase in text
            for phrase in ("do not", "does not", "not mention", "not provide", "cannot")
        ), f"expected a refusal, got: {answer.text!r}"
