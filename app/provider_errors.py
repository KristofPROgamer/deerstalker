"""Distinguish a failed credential slot from loss of the case's recipient."""

from __future__ import annotations


class AgentInputTooLarge(ValueError):
    """The approved workers cannot fit this input without reducing its coverage."""


class ProviderRateLimitedError(Exception):
    """One specific credential/slot returned HTTP 429, or the provider's
    response otherwise indicated a quota/rate-limit rejection, for this
    call.

    This means only that *slot* is temporarily unusable -- not that the
    provider or the pass as a whole is down. The worker pool should put
    that slot on a short cooldown and retry the same call on a different,
    not-yet-tried slot rather than failing the call outright.
    """


class ProviderUnavailableError(Exception):
    """One specific credential/slot could not be used for this call, after
    that client's own internal retry logic (e.g.
    `OllamaClient._post_with_retry`) was already exhausted -- either
    because it couldn't be reached at all (connection error, timeout, DNS
    failure), or because it kept returning a transient server-side error
    (HTTP 500/502/503/504) instead of actually processing the request.

    Handled identically to `ProviderRateLimitedError` by the worker pool --
    kept as a separate class purely so logs (and any future metrics) can
    distinguish "rate limited" from "network/connectivity/server problem"
    on a per-slot basis.
    """


class ProviderOutageError(RuntimeError):
    """The selected case recipient exhausted its available transport retries."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code
