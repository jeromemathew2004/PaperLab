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

* **The layers above** -- :class:`~core.agents.supervisor.Supervisor` (intent
  routing only, no tools) and
  :class:`~core.agents.orchestrator.ResearchOrchestrator` (decomposition,
  parallel fan-out, budget, partial-failure handling, trace emission), with
  :class:`~core.agents.pipeline.AgenticPipeline` adapting a run to the same
  :class:`~core.generation.base.PipelineStrategy` interface ``linear``
  implements.

Importing this package registers ``agentic`` under the ``pipeline`` category, so
``registry.get("pipeline", "agentic")`` resolves without the caller importing
the module that defines it -- the same contract ``core/generation/__init__.py``
offers for ``linear``.

**Why the individual agents are not registered.** :mod:`core.registry` names
things configuration selects between; an experiment selects ``linear`` or
``agentic``, never an individual agent. The roster is a property of the
strategy, and the triage order in ``docs/build-plan.md`` cuts agents by
dropping them from that roster, not by a config flag.

**Why the dependency runs this way.** ``core/agents/`` imports
``core/generation/`` and never the reverse. That is what keeps the triage
order's last resort real: shipping ``linear`` alone means not importing this
package, not unpicking it from one.
"""

from core.agents.critique import Critique, CritiqueAgent
from core.agents.orchestrator import Budget, ResearchOrchestrator, ResearchResult
from core.agents.pipeline import AgenticPipeline
from core.agents.retrieval import RetrievalAgent
from core.agents.state import Finding, ResearchState
from core.agents.supervisor import Intent, Routing, Supervisor
from core.agents.synthesis import Synthesis, SynthesisAgent
from core.agents.tools import PaperSummary, fetch_paper_metadata, search_papers
from core.trace import TraceEvent

__all__ = [
    "AgenticPipeline",
    "Budget",
    "Critique",
    "CritiqueAgent",
    "Finding",
    "Intent",
    "PaperSummary",
    "ResearchOrchestrator",
    "ResearchResult",
    "ResearchState",
    "RetrievalAgent",
    "Routing",
    "Supervisor",
    "Synthesis",
    "SynthesisAgent",
    "TraceEvent",
    "fetch_paper_metadata",
    "search_papers",
]
