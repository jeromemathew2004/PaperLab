"""Answer generation, literature review, paper comparison, and citation logic.

Importing this package registers every bundled pipeline strategy under the
``pipeline`` category, so ``registry.get("pipeline", "linear")`` resolves without
the caller importing the module that defines it.
"""

from core.generation.answer import Answer, Citation
from core.generation.base import PipelineStrategy
from core.generation.citations import CITATION_PATTERN, extract_citations, render_context
from core.generation.linear import NO_CONTEXT_ANSWER, QA_PROMPT_ID, LinearPipeline
from core.generation.prompts import PROMPTS_DIR, Prompt, PromptError, load_prompt

__all__ = [
    "CITATION_PATTERN",
    "NO_CONTEXT_ANSWER",
    "PROMPTS_DIR",
    "QA_PROMPT_ID",
    "Answer",
    "Citation",
    "LinearPipeline",
    "PipelineStrategy",
    "Prompt",
    "PromptError",
    "extract_citations",
    "load_prompt",
    "render_context",
]
