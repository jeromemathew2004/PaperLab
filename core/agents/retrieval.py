"""The retrieval specialist: retrieve → rerank → grade → rewrite, until good enough.

This is the agent the whole layer is justified by. Every other specialist could
be a function call; this one changes the *result* rather than the plumbing,
because it is allowed to notice that a search went badly and try again with
different words. A user asking about "catastrophic forgetting" over a corpus that
calls it "stability-plasticity" gets nothing from the linear pipeline and gets a
second attempt from this one -- and whether that actually moves Recall@K is a
measured question, which is why ``linear`` stays a first-class strategy
(ADR-0010).

**The grade is over the passage set, not per passage.** Grading each chunk
separately is the textbook shape and costs one model call per candidate; grading
the shortlist as a whole costs one call per attempt. With a local 3B default and
a per-run budget, that difference is the difference between a usable loop and an
unusable one, and the decision the grade actually drives -- search again, or
stop -- is a property of the set regardless.

**Reranking scores against the original task, never the rewritten query.** The
rewrite is a retrieval device: it exists to *find* passages the user's phrasing
missed. What the passages must finally be good for is the question that was
asked, so that is what the cross-encoder is given. Ranking against the rewrite
would let the loop drift -- each attempt optimizing for the query the previous
attempt invented.

**The attempt cap is the only bound, deliberately.** No wall clock, no tool-call
budget: those are per-*run* limits spanning every agent in a fan-out, and they
belong to the orchestrator that owns the run (Day 14). An agent enforcing its own
share of a budget it cannot see would be guessing at it.
"""

from __future__ import annotations

import operator
from collections.abc import Sequence
from typing import Annotated, TypedDict, cast

from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, Field

from core.agents.state import Finding
from core.generation.citations import render_context
from core.generation.prompts import Prompt, load_prompt
from core.llm.base import LLMProvider
from core.parser.document import SectionKind
from core.reranking.base import DEFAULT_TOP_N, Reranker
from core.retrieval.base import Retriever
from core.retrieval.hybrid import DEFAULT_CANDIDATE_K
from core.retrieval.vector_store.base import SearchResult
from core.trace import TraceEvent

__all__ = [
    "AGENT_NAME",
    "DEFAULT_MAX_ATTEMPTS",
    "GRADE_PROMPT_ID",
    "REWRITE_PROMPT_ID",
    "PassageGrade",
    "RetrievalAgent",
    "RewrittenQuery",
]

AGENT_NAME = "retrieval"
"""What this agent calls itself in a :class:`~core.agents.state.TraceEvent`."""

GRADE_PROMPT_ID = "retrieval_grade"
REWRITE_PROMPT_ID = "query_rewrite"

DEFAULT_MAX_ATTEMPTS = 2
"""Search attempts before the agent settles for what it has.

Two -- the original query and one rewrite. A third attempt costs another grade
and another rewrite call for a query two removes from the user's words, and the
first rewrite is where the vocabulary mismatch this loop exists to fix is
already addressed. Raise it per-agent when a corpus turns out to need it; that
is a measurement, not a default.
"""

NO_PASSAGES_REASON = "Retrieval returned no passages at all."
"""The grade for an empty shortlist, decided without a model call.

An empty set cannot support an answer, so there is nothing for a grader to
judge and no verdict it could return that would change what happens next. The
same reasoning keeps an empty retrieval out of the generator in
:mod:`core.generation.linear`.
"""


class PassageGrade(BaseModel):
    """The grader's verdict on one retrieval attempt.

    Field descriptions reach the model as the schema (see
    :meth:`~core.llm.base.LLMProvider.structured`), so they are prompt text.
    """

    sufficient: bool = Field(
        description=(
            "True if these passages contain enough information to answer the question, "
            "false if they do not."
        )
    )
    reason: str = Field(
        description=(
            "One short sentence naming the information that is missing. This is used to "
            "rewrite the search query, so name the missing thing rather than restating "
            "the question. When sufficient is true, say briefly what covers it."
        )
    )


class RewrittenQuery(BaseModel):
    """A second attempt at the search text."""

    query: str = Field(
        description=(
            "The new search query: the terminology and noun phrases a paper would use. "
            "Not a question, not a sentence, and not a query already tried."
        )
    )


class _State(TypedDict):
    """What flows between this agent's nodes."""

    task: str
    """The sub-question, unchanged for the whole run. Rewrites do not touch it:
    it is what the passages are finally graded and ranked against."""

    query: str
    """The search text of the current attempt."""

    queries: tuple[str, ...]
    """Every query issued so far, appended as each search is made."""

    document_checksums: tuple[str, ...] | None
    sections: tuple[SectionKind, ...] | None
    candidates: tuple[SearchResult, ...]
    passages: tuple[SearchResult, ...]
    sufficient: bool
    reason: str
    trace: Annotated[list[TraceEvent], operator.add]


class RetrievalAgent:
    """Finds passages that answer a question, correcting its own search once.

    Args:
        retriever: Any registered retrieval strategy.
        provider: The LLM provider that grades and rewrites. Both calls go
            through :meth:`~core.llm.base.LLMProvider.structured`, so a backend
            that cannot honour a schema fails loudly rather than returning prose
            to be regex'd.
        reranker: Optional second-stage ranker, on the same terms as
            :class:`~core.generation.linear.LinearPipeline` -- ``None`` is a
            supported configuration, not a degraded one.
        grade_prompt: ``None`` loads ``prompts/retrieval_grade.yaml``.
        rewrite_prompt: ``None`` loads ``prompts/query_rewrite.yaml``.
        top_n: Passages kept per attempt, and so what a finding carries.
        candidate_k: Passages retrieved before reranking. Ignored without a
            reranker, where ``top_n`` is retrieved directly -- the same
            depth rule the linear pipeline follows, and for the same reason:
            both paths must put the same number of passages downstream or a
            reranking experiment measures context length instead of ranking.
        max_attempts: Searches before settling. 1 disables the loop, which makes
            this agent a retrieval call with a grade attached -- useful as an
            ablation.

    Raises:
        ValueError: If ``top_n``, ``candidate_k`` or ``max_attempts`` is less
            than 1, or ``candidate_k`` is smaller than ``top_n``.
        core.generation.prompts.PromptError: If a prompt file is missing or
            malformed.
    """

    def __init__(
        self,
        retriever: Retriever,
        provider: LLMProvider,
        *,
        reranker: Reranker | None = None,
        grade_prompt: Prompt | None = None,
        rewrite_prompt: Prompt | None = None,
        top_n: int = DEFAULT_TOP_N,
        candidate_k: int = DEFAULT_CANDIDATE_K,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> None:
        if top_n < 1:
            raise ValueError(f"top_n must be at least 1; got {top_n}.")
        if candidate_k < 1:
            raise ValueError(f"candidate_k must be at least 1; got {candidate_k}.")
        if reranker is not None and candidate_k < top_n:
            raise ValueError(
                f"candidate_k ({candidate_k}) must be at least top_n ({top_n}); "
                "reranking fewer candidates than the caller wants can only return short."
            )
        if max_attempts < 1:
            raise ValueError(f"max_attempts must be at least 1; got {max_attempts}.")
        self._retriever = retriever
        self._provider = provider
        self._reranker = reranker
        self._grade_prompt = (
            grade_prompt if grade_prompt is not None else load_prompt(GRADE_PROMPT_ID)
        )
        self._rewrite_prompt = (
            rewrite_prompt if rewrite_prompt is not None else load_prompt(REWRITE_PROMPT_ID)
        )
        self._top_n = top_n
        self._candidate_k = candidate_k
        self._max_attempts = max_attempts
        self._graph = self._build_graph()

    def run(
        self,
        task: str,
        *,
        document_checksums: Sequence[str] | None = None,
        sections: Sequence[SectionKind] | None = None,
    ) -> Finding:
        """Search for passages answering ``task``, rewriting the query if needed.

        Args:
            task: The sub-question to find support for.
            document_checksums: Restrict to these papers. ``None`` or empty
                searches all of them.
            sections: Restrict to these section kinds, same handling.

        Returns:
            A :class:`~core.agents.state.Finding`. Finding nothing, or finding
            only weak passages, is a reported outcome rather than an error --
            :attr:`~core.agents.state.Finding.sufficient` says which, and the
            orchestrator decides what a weak finding is worth.

        Raises:
            ValueError: If ``task`` is empty or whitespace-only.
            core.llm.base.LLMUnavailableError: If the provider cannot serve the
                grade or the rewrite. Left to propagate: a specialist that
                cannot reach its model has no partial result to report, and
                partial failure across a fan-out is the orchestrator's to
                handle (ADR-0010).
        """
        if not task.strip():
            raise ValueError("Cannot retrieve for an empty task.")
        final = cast(
            "_State",
            self._graph.invoke(
                {
                    "task": task,
                    "query": task,
                    "queries": (),
                    "document_checksums": (
                        tuple(document_checksums) if document_checksums else None
                    ),
                    "sections": tuple(sections) if sections else None,
                    "candidates": (),
                    "passages": (),
                    "sufficient": False,
                    "reason": "",
                    "trace": [],
                },
                # LangGraph's default recursion limit (25 super-steps) is below
                # what a generously configured loop needs: four nodes an attempt.
                {"recursion_limit": 4 * self._max_attempts + 4},
            ),
        )
        return Finding(
            task=task,
            queries=final["queries"],
            passages=final["passages"],
            sufficient=final["sufficient"],
            trace=tuple(final["trace"]),
        )

    def _build_graph(self) -> CompiledStateGraph[_State, None, _State, _State]:
        """Compile the loop once, at construction."""
        builder: StateGraph[_State, None, _State, _State] = StateGraph(_State)
        builder.add_node("retrieve", self._retrieve)
        builder.add_node("rerank", self._rerank)
        builder.add_node("grade", self._grade)
        builder.add_node("rewrite", self._rewrite)
        builder.set_entry_point("retrieve")
        builder.add_edge("retrieve", "rerank")
        builder.add_edge("rerank", "grade")
        builder.add_conditional_edges("grade", self._route, {"rewrite": "rewrite", END: END})
        builder.add_edge("rewrite", "retrieve")
        return builder.compile()

    def _retrieve(self, state: _State) -> dict[str, object]:
        """Search with the current query -- deep if a reranker will cut it."""
        k = self._candidate_k if self._reranker is not None else self._top_n
        candidates = self._retriever.retrieve(
            state["query"],
            k=k,
            document_checksums=state["document_checksums"],
            sections=state["sections"],
        )
        return {
            "candidates": candidates,
            "queries": (*state["queries"], state["query"]),
            "trace": [
                TraceEvent(
                    agent=AGENT_NAME,
                    step="retrieve",
                    detail={
                        "query": state["query"],
                        "k": str(k),
                        "hits": str(len(candidates)),
                    },
                )
            ],
        }

    def _rerank(self, state: _State) -> dict[str, object]:
        """Cut the candidates to what a prompt can hold, by the best judgement available."""
        candidates = state["candidates"]
        if self._reranker is None:
            return {"passages": candidates[: self._top_n]}
        return {
            "passages": self._reranker.rerank(state["task"], candidates, self._top_n),
            "trace": [
                TraceEvent(
                    agent=AGENT_NAME,
                    step="rerank",
                    detail={"candidates": str(len(candidates)), "kept": str(self._top_n)},
                )
            ],
        }

    def _grade(self, state: _State) -> dict[str, object]:
        """Ask whether this shortlist can answer the task at all."""
        passages = state["passages"]
        if not passages:
            return {
                "sufficient": False,
                "reason": NO_PASSAGES_REASON,
                "trace": [
                    TraceEvent(
                        agent=AGENT_NAME,
                        step="grade",
                        detail={"sufficient": "false", "reason": NO_PASSAGES_REASON},
                    )
                ],
            }
        grade = self._provider.structured(
            self._grade_prompt.render(
                context=render_context(passages),
                question=state["task"],
            ),
            PassageGrade,
            system=self._grade_prompt.system,
        )
        return {
            "sufficient": grade.sufficient,
            "reason": grade.reason,
            "trace": [
                TraceEvent(
                    agent=AGENT_NAME,
                    step="grade",
                    detail={
                        "sufficient": str(grade.sufficient).lower(),
                        "reason": grade.reason,
                        "passages": str(len(passages)),
                    },
                )
            ],
        }

    def _route(self, state: _State) -> str:
        """Stop when the passages are good enough, or when the attempts run out."""
        if state["sufficient"] or len(state["queries"]) >= self._max_attempts:
            return END
        return "rewrite"

    def _rewrite(self, state: _State) -> dict[str, object]:
        """Rephrase the search in the vocabulary a paper would use."""
        rewritten = self._provider.structured(
            self._rewrite_prompt.render(
                question=state["task"],
                previous_queries="\n".join(f"- {query}" for query in state["queries"]),
                reason=state["reason"],
            ),
            RewrittenQuery,
            system=self._rewrite_prompt.system,
        )
        # A blank rewrite would make the next retrieval raise on an empty query,
        # turning a weak search into a failed run. Keeping the current query
        # spends the remaining attempt on a repeat, which is the milder outcome.
        query = rewritten.query.strip() or state["query"]
        return {
            "query": query,
            "trace": [
                TraceEvent(agent=AGENT_NAME, step="rewrite", detail={"query": query}),
            ],
        }
