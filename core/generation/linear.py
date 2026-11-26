"""The ``linear`` pipeline strategy: retrieve → rerank → generate → cite.

The baseline every agentic claim is measured against, and the known-good path
that keeps working if the agent layer is cut (ADR-0010, and the triage order in
``docs/build-plan.md``). It is deliberately the *simplest* thing that produces a
cited answer: one retrieval, one optional rerank, one model call, no loops and no
model-driven control flow.

**Why a LangGraph graph for four sequential steps.** Nothing here needs
branching, so a plain function would run identically today. What the graph buys
is that the linear and agentic strategies share one execution substrate: the same
node signatures, the same typed state, and -- when the API needs them -- the same
streaming and tracing hooks, rather than two mechanisms to instrument separately.
``add_sequence`` is the library's own name for a straight chain (ADR-0008), so
the wiring is four lines rather than a hand-rolled edge list.

**Retrieval depth follows the reranker.** With a reranker the graph retrieves
:data:`~core.retrieval.hybrid.DEFAULT_CANDIDATE_K` candidates and cuts them to
:data:`~core.reranking.base.DEFAULT_TOP_N`; without one it retrieves ``top_n``
directly. Both paths therefore put the *same number* of passages in the prompt,
which is what makes "does reranking help?" a question about ranking quality
rather than about context length -- the two would otherwise be confounded in
exactly the experiment the project exists to run.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict, cast

from langgraph.graph import StateGraph
from langgraph.graph.state import CompiledStateGraph

from core.generation.answer import Answer, Citation
from core.generation.base import PipelineStrategy
from core.generation.citations import extract_citations, render_context
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider
from core.parser.document import SectionKind
from core.registry import register
from core.reranking.base import DEFAULT_TOP_N, Reranker
from core.retrieval.base import Retriever
from core.retrieval.hybrid import DEFAULT_CANDIDATE_K
from core.retrieval.vector_store.base import SearchResult

__all__ = ["QA_PROMPT_ID", "LinearPipeline"]

QA_PROMPT_ID = "qa"
"""The prompt this strategy answers with, loaded from ``prompts/qa.yaml``."""

NO_CONTEXT_ANSWER = "I could not find anything in the indexed papers that addresses this question."
"""Returned when retrieval finds nothing.

A deterministic string rather than a model call: with no passages the prompt's
own rule ("if the passages do not answer the question, say so") can only be
satisfied by this sentence, so paying a model call to hear it back -- and risking
a small model answering from prior knowledge instead -- buys nothing.
"""


class _State(TypedDict):
    """What flows between the graph's nodes.

    A ``TypedDict`` because that is what LangGraph's ``StateGraph`` is
    parametrized by; the values it carries are the project's frozen dataclasses,
    so ADR-0007's "dataclasses inside" still holds where the data lives.
    """

    question: str
    document_checksums: tuple[str, ...] | None
    sections: tuple[SectionKind, ...] | None
    retrieved: tuple[SearchResult, ...]
    reranked: tuple[SearchResult, ...]
    final_prompt: str
    text: str
    citations: tuple[Citation, ...]


@register("pipeline", "linear")
class LinearPipeline(PipelineStrategy):
    """Answers a question in one pass over the corpus.

    Args:
        retriever: Any registered retrieval strategy -- dense, BM25 or hybrid.
        provider: The LLM provider generating the answer.
        reranker: Optional second-stage ranker. ``None`` is a supported
            configuration, not a degraded one: running with and without a
            reranker is one of the comparisons the evaluation harness makes.
        prompt: The prompt to answer with. ``None`` loads ``qa.yaml``.
        top_n: Passages placed in the prompt, and so the highest citation number
            the model can legitimately use.
        candidate_k: Passages retrieved before reranking. Ignored when
            ``reranker`` is ``None``, where ``top_n`` is retrieved directly.

    Raises:
        ValueError: If ``top_n`` or ``candidate_k`` is less than 1, or
            ``candidate_k`` is smaller than ``top_n`` -- reranking fewer
            candidates than the prompt wants is a configuration that can only
            return short.
        core.generation.prompts.PromptError: If the prompt file is missing or
            malformed.
    """

    def __init__(
        self,
        retriever: Retriever,
        provider: LLMProvider,
        *,
        reranker: Reranker | None = None,
        prompt: Prompt | None = None,
        top_n: int = DEFAULT_TOP_N,
        candidate_k: int = DEFAULT_CANDIDATE_K,
    ) -> None:
        if top_n < 1:
            raise ValueError(f"top_n must be at least 1; got {top_n}.")
        if candidate_k < 1:
            raise ValueError(f"candidate_k must be at least 1; got {candidate_k}.")
        if reranker is not None and candidate_k < top_n:
            raise ValueError(
                f"candidate_k ({candidate_k}) must be at least top_n ({top_n}); "
                "reranking fewer candidates than the prompt wants can only return short."
            )
        self._retriever = retriever
        self._provider = provider
        self._reranker = reranker
        self._prompt = prompt if prompt is not None else load_prompt(QA_PROMPT_ID)
        self._top_n = top_n
        self._candidate_k = candidate_k
        self._graph = self._build_graph()

    @property
    def name(self) -> str:
        """The registry name: ``linear``."""
        return "linear"

    @property
    def prompt(self) -> Prompt:
        """The prompt in use, so an experiment can record its id and version."""
        return self._prompt

    def run(
        self,
        question: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Answer:
        """Retrieve, rerank, generate and cite. See :meth:`PipelineStrategy.run`."""
        if not question.strip():
            raise ValueError("Cannot answer an empty question.")
        # `invoke` is typed as returning the state schema loosely; the graph's
        # own nodes are what guarantee the keys, so narrowing here is honest.
        final = cast(
            "_State",
            self._graph.invoke(
                {
                    "question": question,
                    "document_checksums": (
                        tuple(document_checksums) if document_checksums else None
                    ),
                    "sections": tuple(sections) if sections else None,
                    "retrieved": (),
                    "reranked": (),
                    "final_prompt": "",
                    "text": "",
                    "citations": (),
                }
            ),
        )
        return Answer(
            question=question,
            text=final["text"],
            citations=final["citations"],
            retrieved_chunks=final["retrieved"],
            reranked_chunks=final["reranked"],
            final_prompt=final["final_prompt"],
            metadata={
                "pipeline": self.name,
                "prompt": self._prompt.identity,
                "provider": self._provider.name,
                "model": self._provider.model_id,
                "reranker": type(self._reranker).__name__ if self._reranker else "none",
            },
        )

    def _build_graph(self) -> CompiledStateGraph[_State, None, _State, _State]:
        """Compile the four-node chain once, at construction."""
        builder: StateGraph[_State, None, _State, _State] = StateGraph(_State)
        builder.add_sequence(
            [
                ("retrieve", self._retrieve),
                ("rerank", self._rerank),
                ("generate", self._generate),
                ("cite", self._cite),
            ]
        )
        builder.set_entry_point("retrieve")
        return builder.compile()

    def _retrieve(self, state: _State) -> dict[str, object]:
        """Fetch candidates -- deep if a reranker will cut them, shallow if not."""
        k = self._candidate_k if self._reranker is not None else self._top_n
        return {
            "retrieved": self._retriever.retrieve(
                state["question"],
                k=k,
                document_checksums=state["document_checksums"],
                sections=state["sections"],
            )
        }

    def _rerank(self, state: _State) -> dict[str, object]:
        """Cut the candidates to what fits a prompt, by the best judgement available."""
        retrieved = state["retrieved"]
        if self._reranker is None:
            # Already retrieved at top_n, but slicing keeps the invariant local:
            # whatever reaches the prompt is at most top_n long.
            return {"reranked": retrieved[: self._top_n]}
        return {"reranked": self._reranker.rerank(state["question"], retrieved, self._top_n)}

    def _generate(self, state: _State) -> dict[str, object]:
        """Ask the model, with the passages as data and the rules as instruction."""
        reranked = state["reranked"]
        if not reranked:
            return {"final_prompt": "", "text": NO_CONTEXT_ANSWER}
        final_prompt = self._prompt.render(
            context=render_context(reranked),
            question=state["question"],
        )
        return {
            "final_prompt": final_prompt,
            "text": self._provider.complete(final_prompt, system=self._prompt.system),
        }

    def _cite(self, state: _State) -> dict[str, object]:
        """Resolve the markers the model used against the passages it was given."""
        return {"citations": extract_citations(state["text"], state["reranked"])}
