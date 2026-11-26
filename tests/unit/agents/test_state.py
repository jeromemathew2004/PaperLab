"""Unit tests for the shared research state.

There is one thing here worth a test and it is invisible by inspection: the
reducers. ``findings`` and ``trace`` are written concurrently by the
orchestrator's fan-out, and a LangGraph key without a reducer raises
``InvalidUpdateError`` on the second concurrent write rather than merging. That
failure would surface on Day 14 as a mysterious parallel-execution error, so it
is pinned here with the two-writer graph that provokes it.
"""

from __future__ import annotations

import time
from typing import cast

from langgraph.graph import END, START, StateGraph

from core.agents.state import Finding, ResearchState, TraceEvent
from tests.unit.agents.stubs import passages


def make_finding(task: str) -> Finding:
    return Finding(
        task=task,
        queries=(task,),
        passages=passages(f"support for {task}"),
        sufficient=True,
        trace=(TraceEvent(agent="retrieval", step="retrieve", detail={"query": task}),),
    )


def write_first(state: ResearchState) -> dict[str, object]:
    return {
        "findings": [make_finding("first")],
        "trace": [TraceEvent(agent="orchestrator", step="fan_out", detail={"task": "first"})],
    }


def write_second(state: ResearchState) -> dict[str, object]:
    return {
        "findings": [make_finding("second")],
        "trace": [TraceEvent(agent="orchestrator", step="fan_out", detail={"task": "second"})],
    }


def initial_state() -> ResearchState:
    return {
        "question": "What is measured?",
        "document_checksums": None,
        "sections": None,
        "deadline": time.monotonic() + 60,
        "tasks": ("first", "second"),
        "findings": [],
        "passages": (),
        "text": "",
        "citations": (),
        "prompt": "",
        "critique": None,
        "trace": [],
    }


class TestReducers:
    def test_parallel_writers_merge_rather_than_collide(self) -> None:
        builder: StateGraph[ResearchState, None, ResearchState, ResearchState] = StateGraph(
            ResearchState
        )
        builder.add_node("first", write_first)
        builder.add_node("second", write_second)
        builder.add_edge(START, "first")
        builder.add_edge(START, "second")
        builder.add_edge("first", END)
        builder.add_edge("second", END)

        final = cast("ResearchState", builder.compile().invoke(initial_state()))

        assert {finding.task for finding in final["findings"]} == {"first", "second"}
        assert len(final["trace"]) == 2


class TestFinding:
    def test_carries_the_query_history_that_produced_it(self) -> None:
        """A finding reached on the third rewrite is not the same result as one
        reached immediately, and only the history distinguishes them."""
        finding = Finding(
            task="How is forgetting mitigated?",
            queries=("How is forgetting mitigated?", "elastic weight consolidation"),
            passages=passages("EWC penalizes drift"),
            sufficient=True,
        )

        assert len(finding.queries) == 2
        assert finding.trace == ()


class TestTraceEvent:
    def test_detail_defaults_to_empty_rather_than_shared(self) -> None:
        first = TraceEvent(agent="retrieval", step="retrieve")
        second = TraceEvent(agent="retrieval", step="grade")
        first.detail["query"] = "one"

        assert second.detail == {}
