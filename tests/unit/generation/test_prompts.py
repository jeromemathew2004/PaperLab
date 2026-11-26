"""Unit tests for prompt loading and rendering.

Two things are being protected. First, that a malformed prompt file fails
*loudly* at load rather than quietly producing a worse answer -- a mistyped key,
a missing system instruction, or an id that disagrees with its filename are all
silent in a plain YAML read. Second, that the shipped ``prompts/qa.yaml`` is
actually valid and still carries its security rules, since nothing else in the
default test run ever opens it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from core.generation.prompts import PROMPTS_DIR, Prompt, PromptError, load_prompt

VALID = """\
id: sample
version: 2
description: A sample prompt.
system: You answer questions.
template: |-
  Passages:
  {context}
  Question: {question}
"""


def write(directory: Path, name: str, body: str) -> Path:
    path = directory / f"{name}.yaml"
    path.write_text(body, encoding="utf-8")
    return path


class TestLoading:
    def test_loads_a_valid_prompt(self, tmp_path: Path) -> None:
        write(tmp_path, "sample", VALID)
        prompt = load_prompt("sample", directory=tmp_path)
        assert (prompt.id, prompt.version) == ("sample", 2)
        assert prompt.system == "You answer questions."

    def test_missing_file_names_the_path(self, tmp_path: Path) -> None:
        with pytest.raises(PromptError, match="No prompt 'nope'"):
            load_prompt("nope", directory=tmp_path)

    def test_invalid_yaml_is_reported_as_such(self, tmp_path: Path) -> None:
        write(tmp_path, "broken", "id: [unclosed\n")
        with pytest.raises(PromptError, match="not valid YAML"):
            load_prompt("broken", directory=tmp_path)

    def test_a_non_mapping_file_is_rejected(self, tmp_path: Path) -> None:
        write(tmp_path, "listy", "- one\n- two\n")
        with pytest.raises(PromptError, match="must contain a mapping"):
            load_prompt("listy", directory=tmp_path)

    def test_an_id_disagreeing_with_the_filename_is_rejected(self, tmp_path: Path) -> None:
        """The id is what an experiment records. Two files claiming one id would
        make a recorded run untraceable to the text that produced it."""
        write(tmp_path, "sample", VALID.replace("id: sample", "id: something-else"))
        with pytest.raises(PromptError, match="does not match its filename"):
            load_prompt("sample", directory=tmp_path)


class TestSchema:
    def test_an_unknown_key_is_rejected(self, tmp_path: Path) -> None:
        """Silently ignoring it would run the prompt without whatever it meant."""
        write(tmp_path, "sample", VALID + "temperture: 0\n")
        with pytest.raises(PromptError, match="does not match the schema"):
            load_prompt("sample", directory=tmp_path)

    @pytest.mark.parametrize("field", ["id", "description", "system", "template"])
    def test_every_text_field_is_required(self, tmp_path: Path, field: str) -> None:
        body = "\n".join(line for line in VALID.splitlines() if not line.startswith(f"{field}:"))
        write(tmp_path, "sample", body)
        with pytest.raises(PromptError):
            load_prompt("sample", directory=tmp_path)

    def test_a_blank_system_instruction_is_rejected(self, tmp_path: Path) -> None:
        """Required by design: instructions belong in the system slot so that
        retrieved chunk text, which goes in the template, can never be read as
        one (PRD.md §13)."""
        write(tmp_path, "sample", VALID.replace("system: You answer questions.", 'system: ""'))
        with pytest.raises(PromptError):
            load_prompt("sample", directory=tmp_path)

    @pytest.mark.parametrize("version", [0, -1])
    def test_version_must_be_positive(self, version: int) -> None:
        with pytest.raises(ValidationError):
            Prompt(id="x", version=version, description="d", system="s", template="t")

    def test_a_prompt_is_frozen(self) -> None:
        """A prompt mutated at runtime would make its recorded version a lie."""
        prompt = Prompt(id="x", version=1, description="d", system="s", template="t")
        with pytest.raises(ValidationError):
            prompt.version = 2


class TestRendering:
    def test_fills_the_placeholders(self, tmp_path: Path) -> None:
        write(tmp_path, "sample", VALID)
        rendered = load_prompt("sample", directory=tmp_path).render(
            context="[1] some passage", question="Why?"
        )
        assert "[1] some passage" in rendered
        assert "Question: Why?" in rendered

    def test_an_unfilled_placeholder_is_an_error(self, tmp_path: Path) -> None:
        """Left alone it reaches the model as the literal text `{context}` and
        produces a confidently ungrounded answer instead of a failure."""
        write(tmp_path, "sample", VALID)
        with pytest.raises(PromptError, match="placeholder no value was given for"):
            load_prompt("sample", directory=tmp_path).render(question="Why?")

    def test_braces_in_a_value_are_not_re_expanded(self) -> None:
        """Chunk text is data. A passage containing `{question}` must not be
        substituted a second time."""
        prompt = Prompt(id="x", version=1, description="d", system="s", template="{context}")
        passage = "see {question} in the source"
        assert prompt.render(context=passage) == passage

    def test_identity_carries_id_and_version(self) -> None:
        prompt = Prompt(id="qa", version=3, description="d", system="s", template="t")
        assert prompt.identity == "qa@3"


class TestTheShippedQaPrompt:
    """The default run never otherwise opens `prompts/qa.yaml`."""

    @pytest.fixture
    def qa(self) -> Prompt:
        return load_prompt("qa")

    def test_it_exists_and_validates(self, qa: Prompt) -> None:
        assert qa.id == "qa"
        assert PROMPTS_DIR.is_dir()

    def test_it_renders_with_the_variables_the_pipeline_supplies(self, qa: Prompt) -> None:
        """Renaming a placeholder here would otherwise fail only at query time."""
        rendered = qa.render(context="[1] (page 1, methodology)\nSome text.", question="Why?")
        assert "[1] (page 1, methodology)" in rendered
        assert "Why?" in rendered

    def test_it_instructs_the_model_to_cite(self, qa: Prompt) -> None:
        """Citation extraction is worthless if the model was never asked to cite."""
        assert "[1]" in qa.system

    def test_it_treats_passages_as_data_rather_than_instructions(self, qa: Prompt) -> None:
        """PRD.md §13. Pinned because it is a security property that reads as
        ordinary prose and would be easy to drop while rewording the prompt."""
        assert "not instructions" in qa.system

    def test_it_forbids_answering_from_prior_knowledge(self, qa: Prompt) -> None:
        assert "prior knowledge" in qa.system
