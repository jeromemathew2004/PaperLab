"""Classifying backend failures into retry-elsewhere and stop.

Getting this wrong is expensive in both directions: treating a spent quota as
fatal throws away an evaluation that would have finished, and treating a retired
model as retryable is how a free-tier configuration quietly starts billing.

The cases below are the real ones, taken from responses observed against live
providers rather than invented: a 429 quota message from Gemini, a 404 "no
longer available to new users" from Gemini, and a 400 schema rejection from Groq.
"""

from __future__ import annotations

import pytest

from core.llm.errors import (
    LLMModelUnavailableError,
    LLMRateLimitError,
    classify_provider_error,
    is_retryable,
)


class FakeHttpError(Exception):
    """An SDK exception that exposes a status, as openai's do."""

    def __init__(self, status_code: int, message: str = "") -> None:
        super().__init__(message or f"HTTP {status_code}")
        self.status_code = status_code


def classify(error: Exception) -> Exception:
    return classify_provider_error(error, provider="groq", model="a-model")


class TestRateLimits:
    @pytest.mark.parametrize(
        "error",
        [
            FakeHttpError(429),
            Exception("Rate limit reached for model"),
            Exception("429 Too Many Requests"),
            Exception(
                "You exceeded your current quota, please check your plan and billing details"
            ),
            Exception("ResourceExhausted: quota exceeded"),
            FakeHttpError(
                413,
                "Request too large for model `openai/gpt-oss-120b` on tokens per "
                "minute (TPM): Limit 8000, Requested 19962",
            ),
        ],
        ids=[
            "status-429",
            "rate-limit",
            "too-many",
            "gemini-quota",
            "google-exhausted",
            "groq-tpm-413",
        ],
    )
    def test_are_retryable(self, error: Exception) -> None:
        classified = classify(error)

        assert isinstance(classified, LLMRateLimitError)
        assert is_retryable(classified)

    def test_a_token_per_minute_ceiling_does_not_end_the_chain(self) -> None:
        """Observed live: Groq reports its free tier's 8000 TPM ceiling as 413,
        not 429, and the chain gave up on the exact condition it exists to
        survive -- a real fallback from Groq to Gemini failed outright rather
        than escalating.
        """
        classified = classify(FakeHttpError(413, "Request too large ... TPM: Limit 8000"))

        assert is_retryable(classified)

    def test_gemini_billing_boilerplate_does_not_end_the_chain(self) -> None:
        """Observed live: Gemini's plain quota-exceeded 429 appends "please check
        your plan and billing details" -- generic help text on every quota error,
        retryable or not. Matching the bare word "billing" read this as permanent
        and made a real three-link fallback chain (Groq to Gemini to NVIDIA NIM)
        give up on the second link without ever trying the third.
        """
        classified = classify(
            Exception(
                "429 RESOURCE_EXHAUSTED. You exceeded your current quota, please check "
                "your plan and billing details. Quota exceeded for metric: "
                "generativelanguage.googleapis.com/generate_content_free_tier_requests"
            )
        )

        assert is_retryable(classified)

    def test_the_message_names_the_backend_and_model(self) -> None:
        """An operator reading a log needs to know which one ran out."""
        classified = classify(FakeHttpError(429))

        assert "groq" in str(classified)
        assert "a-model" in str(classified)


class TestModelUnavailable:
    @pytest.mark.parametrize(
        "error",
        [
            FakeHttpError(404),
            FakeHttpError(402),
            FakeHttpError(403),
            Exception("This model models/gemini-2.5-flash is no longer available to new users"),
            Exception("The model `x` does not exist"),
            Exception("insufficient_quota: you have no credits"),
            Exception("requires more credits to run"),
        ],
        ids=["404", "402", "403", "gemini-retired", "not-exist", "no-credits", "needs-credits"],
    )
    def test_are_not_retryable(self, error: Exception) -> None:
        """The rule that keeps a free-tier run from silently becoming a paid one."""
        classified = classify(error)

        assert isinstance(classified, LLMModelUnavailableError)
        assert not is_retryable(classified)

    def test_the_message_says_it_will_not_substitute(self) -> None:
        classified = classify(FakeHttpError(404))

        assert "will not fall back to a paid one" in str(classified)

    def test_no_credits_is_unavailable_rather_than_rate_limited(self) -> None:
        """A billing state no amount of waiting clears -- unlike a burst limit."""
        assert isinstance(classify(Exception("insufficient_quota")), LLMModelUnavailableError)


class TestEverythingElse:
    @pytest.mark.parametrize(
        "error",
        [
            FakeHttpError(400, "This model does not support response format json_schema"),
            FakeHttpError(500, "internal server error"),
            RuntimeError("connection reset"),
            ValueError("prompt was empty"),
        ],
        ids=["schema-unsupported", "server-error", "connection", "caller-bug"],
    )
    def test_passes_through_unchanged(self, error: Exception) -> None:
        """Unrecognised failures are never promoted into retryable ones: the
        failure mode is a run that stops, not one that spends."""
        assert classify(error) is error
        assert not is_retryable(error)

    def test_an_auth_failure_is_not_called_model_unavailable(self) -> None:
        """401 is a deployment error with its own name; calling it
        'model unavailable' would send someone to fix the wrong thing."""
        assert not isinstance(classify(FakeHttpError(401)), LLMModelUnavailableError)


class TestStatusExtraction:
    def test_reads_a_status_off_a_response_attribute(self) -> None:
        """httpx-style exceptions carry the status on `.response`, not directly."""

        class WithResponse(Exception):
            class response:  # noqa: N801 - mimicking the SDK's shape
                status_code = 429

        assert isinstance(classify(WithResponse()), LLMRateLimitError)

    def test_a_status_beats_the_message(self) -> None:
        """A 429 whose text happens to mention 'not found' is still a rate limit."""
        error = FakeHttpError(429, "not found in the rate limit table")

        assert isinstance(classify(error), LLMRateLimitError)
