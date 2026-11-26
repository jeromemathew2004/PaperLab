"""Versioned prompts, loaded from ``prompts/*.yaml``.

Prompts are versioned from day one because a prompt change moves generation
metrics exactly as much as a retrieval or model change does. An experiment that
records its chunker, embedder and model but not its prompt is not reproducible,
so every :class:`Prompt` carries an id and a version, and
``system_design_document.md`` §8's ``PromptTemplate`` table mirrors this shape
once experiments land.

Prompt files are a process edge, so Pydantic validates them
(``docs/adr/0007-pydantic-at-the-edges.md``) -- with ``extra="forbid"``, because
a mistyped key in a YAML file is otherwise silently ignored and the prompt
quietly runs without whatever the key was meant to change.

**The ``system`` field is required, and that is a security decision.** Retrieved
chunk content is untrusted data and must never reach the model as instruction
(``PRD.md`` §13, ``system_design_document.md`` §14). The mechanism enforcing that
is the split between the two slots: instructions live in ``system``, retrieved
text is interpolated only into ``template``. A prompt allowed to omit ``system``
would put its instructions in the same message as the untrusted text by default,
which is the arrangement the rule exists to prevent.

Templates use ``str.format`` placeholders (``{context}``, ``{question}``). A
literal brace in a prompt must therefore be doubled. LangChain's
``PromptTemplate`` is deliberately not used here despite the library-first
default (ADR-0008): it would introduce a second templating dialect and an object
to cache for a substitution the standard library performs in one call, and none
of its additions -- partials, output parsers, dialect selection -- are wanted.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

__all__ = ["PROMPTS_DIR", "Prompt", "PromptError", "load_prompt"]

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"
"""The repository's prompt directory.

Resolved relative to this file rather than the working directory, so an RQ
worker started anywhere finds the same prompts. It sits outside the ``core``
package (and so outside the built wheel) because prompts are edited and
version-controlled as content, not shipped as code -- the Docker image and the
release allowlist both copy the directory.
"""


class PromptError(Exception):
    """A prompt file is missing, unreadable, or does not match the schema."""


class Prompt(BaseModel):
    """A versioned prompt: metadata, a system instruction, and a template."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1, description="Stable identifier, matching the filename.")
    version: int = Field(ge=1, description="Bumped on any change to system or template.")
    description: str = Field(min_length=1, description="What this prompt is for.")
    system: str = Field(
        min_length=1,
        description=(
            "The instruction slot. Everything the model is told to *do* belongs here, "
            "and never in template -- see the module docstring."
        ),
    )
    template: str = Field(
        min_length=1,
        description="The user-side message, with str.format placeholders.",
    )

    def render(self, **values: str) -> str:
        """Fill the template's placeholders.

        Args:
            **values: One value per placeholder in the template.

        Returns:
            The user-side prompt, ready to send.

        Raises:
            PromptError: If a placeholder has no value. Left unfilled, it would
                reach the model as the literal text ``{context}`` and produce a
                confidently ungrounded answer rather than a failure.
        """
        try:
            return self.template.format(**values)
        except (KeyError, IndexError) as error:
            raise PromptError(
                f"Prompt {self.id!r} v{self.version} has a placeholder no value was "
                f"given for: {error}. Supplied: {sorted(values)}."
            ) from error

    @property
    def identity(self) -> str:
        """``"qa@1"`` -- what an ``Answer`` and an experiment record."""
        return f"{self.id}@{self.version}"


def load_prompt(prompt_id: str, *, directory: Path | None = None) -> Prompt:
    """Load and validate ``{directory}/{prompt_id}.yaml``.

    Args:
        prompt_id: The prompt's id, which is also its filename stem.
        directory: Where to look. ``None`` uses :data:`PROMPTS_DIR`.

    Returns:
        The validated prompt.

    Raises:
        PromptError: If the file is missing, is not valid YAML, does not match
            the schema, or declares an ``id`` other than its filename. That last
            check exists because the id is what an experiment records: two files
            claiming one id would make a recorded run untraceable to the text
            that produced it.
    """
    path = (directory or PROMPTS_DIR) / f"{prompt_id}.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise PromptError(f"No prompt {prompt_id!r} at {path}.") from error
    except yaml.YAMLError as error:
        raise PromptError(f"Prompt file {path} is not valid YAML: {error}") from error

    if not isinstance(raw, dict):
        raise PromptError(f"Prompt file {path} must contain a mapping; got {type(raw).__name__}.")

    try:
        prompt = Prompt.model_validate(raw)
    except ValidationError as error:
        raise PromptError(f"Prompt file {path} does not match the schema: {error}") from error

    if prompt.id != prompt_id:
        raise PromptError(
            f"Prompt file {path} declares id {prompt.id!r}, which does not match its "
            f"filename. The id is what experiments record, so the two must agree."
        )
    return prompt
