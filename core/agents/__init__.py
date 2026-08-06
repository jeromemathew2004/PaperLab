"""The multi-agent query layer (``docs/adr/0010-multi-agent-architecture.md``).

Three layers, and this package is the bottom two-thirds of them:

* **Specialist agents** -- :class:`~core.agents.retrieval.RetrievalAgent`,
  :class:`~core.agents.synthesis.SynthesisAgent` and
  :class:`~core.agents.critique.CritiqueAgent`. Each does one job, holds no
  state between calls, and returns a frozen result carrying its own trace.
* **Tools** -- :mod:`core.agents.tools`, deterministic and non-LLM, wrapping the
  already-built ``core/`` modules. The agent layer sits *on top of* the
  retrieval engine and never replaces it, which is what keeps
  ``core/retrieval/`` and ``core/reranking/`` independently benchmarkable.
* **Shared state** -- :mod:`core.agents.state`, the ``ResearchState`` the
  orchestrator will hold and the ``TraceEvent`` every agent emits into it.

The supervisor and the research orchestrator (routing, decomposition,
fan-out, budget) land on Day 14 and register ``agentic`` as a pipeline strategy
alongside ``linear``. Until then nothing here is reachable from
:class:`~core.engine.RAGEngine`: these are the parts the orchestrator is
assembled from, built and tested first so its graph is wiring rather than
wiring *and* behaviour.

**Why the agents are not themselves registered.** :mod:`core.registry` names
things configuration selects between; an experiment selects ``linear`` or
``agentic``, never an individual agent. The roster is a property of the
strategy, and the triage order in ``docs/build-plan.md`` cuts agents by
dropping them from that roster, not by a config flag.
"""
