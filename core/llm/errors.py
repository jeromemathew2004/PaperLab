"""Telling "try somewhere else" apart from "stop", across provider SDKs.

Every backend fails in the same two ways that matter to this project, and
confusing them is expensive in opposite directions:

*A rate limit or exhausted free quota* is temporary and **not about this
request**. The same prompt would succeed on another free backend a second later,
so a run that gives up here wastes an evaluation that was going to work.

*A model that is gone, refused, or would cost money* is permanent and **is**
about this request. Retrying it elsewhere is how a system quietly starts
spending money on a paid model after a free one is retired -- which this project
forbids outright: a configured model that becomes unavailable or paid must fail
with a clear error rather than be silently substituted.

So the two get separate exception types, and only one of them is retryable.

**Classification is best-effort and says so.** Each SDK raises its own types --
``openai.RateLimitError``, ``google.api_core.exceptions.ResourceExhausted`` --
and LangChain wraps some of them. Rather than importing every vendor's exception
tree, this reads the HTTP status where one is exposed and falls back to matching
the message. A misclassification is possible; it is bounded by the rule that
anything unrecognised is treated as *not* retryable, so the failure mode is a
run that stops rather than one that spends.
"""

from __future__ import annotations

import re

from core.llm.base import LLMUnavailableError

__all__ = [
    "LLMModelUnavailableError",
    "LLMRateLimitError",
    "classify_provider_error",
    "is_retryable",
]


class LLMRateLimitError(LLMUnavailableError):
    """The backend refused this request for rate or quota reasons.

    Retryable *elsewhere*: another provider, or the same one later. This is the
    only condition :class:`~core.llm.fallback.FallbackProvider` moves on from.
    """


class LLMModelUnavailableError(LLMUnavailableError):
    """The configured model cannot serve this request, and no retry will help.

    Retired, renamed, not visible to this key, or gated behind payment.
    Deliberately **not** retryable: falling through to the next backend on a
    "this model is gone" error is exactly how a pipeline configured for free
    models starts billing someone.
    """


_RATE_LIMIT_STATUSES = frozenset({413, 429})
"""429 too many requests, and 413 payload too large.

413 is here because a free tier's *token*-per-minute ceiling arrives as a
rejected payload rather than as a rate limit: Groq answers a prompt above its
8000 TPM allowance with ``413 Request too large ... tokens per minute (TPM):
Limit 8000``. That is a quota refusal by any other name, and treating it as
unrecognised meant a fallback chain gave up on precisely the condition it exists
to survive. Reading it as retryable is also right for the other 413 -- a prompt
past this model's context window -- since the next backend in the chain may have
a larger one. Neither reading can reach a paid model: a chain is an explicit list
of providers the operator configured.
"""

_UNAVAILABLE_STATUSES = frozenset({402, 403, 404})
"""402 payment required, 403 forbidden, 404 no such model.

All three mean *this configuration is wrong or would cost money*, and all three
must stop rather than cascade. 401 is deliberately absent: a bad key is a
deployment error that :class:`~core.llm.base.LLMUnavailableError` already
describes, and treating it as model-unavailable would misname it.
"""

_RATE_LIMIT_PATTERN = re.compile(
    r"rate.?limit|too many requests|quota|resource.?exhausted|429",
    re.IGNORECASE,
)
_UNAVAILABLE_PATTERN = re.compile(
    r"no longer available|not found|does not exist|deprecated|decommissioned"
    r"|insufficient.?(quota|credit|balance)|payment required|requires more credits",
    re.IGNORECASE,
)
"""Matched only when no status code is exposed. ``insufficient_quota`` is
listed under *unavailable* rather than rate-limit on purpose: OpenAI-compatible
backends use it for "you have no credits", which is a billing state a retry
cannot clear, not a burst limit that time will.

**Bare ``billing`` was here and is deliberately gone.** Gemini's plain
``RESOURCE_EXHAUSTED`` 429 -- a same-day-retryable rate limit -- reads "You
exceeded your current quota, please check your plan **and billing details**."
That sentence is Google's generic help text on *every* quota error, retryable
or not, so matching on the bare word promoted an ordinary rate limit to
permanently unavailable and made a real fallback chain (Groq to Gemini to
NVIDIA NIM) give up on the second link before ever reaching the third --
observed live, not hypothetical. ``payment required`` alone still catches a genuine
billing block (Cerebras's ``402 payment_required_error`` among them) without
that false positive."""


def classify_provider_error(error: Exception, *, provider: str, model: str) -> Exception:
    """Map a backend's exception onto this project's two retry categories.

    Args:
        error: Whatever the SDK raised.
        provider: Registry name, for a message that names the backend.
        model: The model that was asked for, likewise.

    Returns:
        An :class:`LLMRateLimitError` or :class:`LLMModelUnavailableError` when
        the cause is recognised, otherwise the original exception unchanged --
        an unrecognised failure is not silently promoted into a retryable one.
    """
    status = _status_of(error)
    detail = str(error).strip() or type(error).__name__

    if status is not None:
        # A status code is unambiguous, so it wins outright: a 429 whose text
        # happens to say "not found" is still a rate limit.
        if status in _RATE_LIMIT_STATUSES:
            return _rate_limited(provider, model, detail)
        if status in _UNAVAILABLE_STATUSES:
            return _unavailable(provider, model, detail)
        return error

    # Message matching checks *unavailable* first, because the two vocabularies
    # overlap on the word "quota" and only one direction of confusion is safe:
    # "insufficient_quota" is a billing state no retry clears, and reading it as
    # a rate limit would cascade a run onto the next backend looking for a
    # paid-tier answer.
    if _UNAVAILABLE_PATTERN.search(detail):
        return _unavailable(provider, model, detail)
    if _RATE_LIMIT_PATTERN.search(detail):
        return _rate_limited(provider, model, detail)
    return error


def _rate_limited(provider: str, model: str, detail: str) -> LLMRateLimitError:
    return LLMRateLimitError(
        f"{provider} rate-limited or out of free quota for {model!r}: {detail}"
    )


def _unavailable(provider: str, model: str, detail: str) -> LLMModelUnavailableError:
    return LLMModelUnavailableError(
        f"{provider} cannot serve model {model!r}: {detail}. The model may have been "
        f"retired, renamed, or moved behind a paid plan. Configure a model that is "
        f"available on your plan -- this will not fall back to a paid one."
    )


def is_retryable(error: BaseException) -> bool:
    """Whether another backend is worth trying for this failure."""
    return isinstance(error, LLMRateLimitError)


def _status_of(error: Exception) -> int | None:
    """Read an HTTP status off an SDK exception, if it exposes one.

    ``openai`` puts it on ``status_code``; ``httpx`` errors carry a
    ``response``; ``google.api_core`` uses ``code``. Checked in that order and
    given up on quietly, because the message-matching fallback exists precisely
    for the SDKs that expose nothing.
    """
    for attribute in ("status_code", "http_status"):
        value = getattr(error, attribute, None)
        if isinstance(value, int):
            return value
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        return status
    code = getattr(error, "code", None)
    return code if isinstance(code, int) else None
