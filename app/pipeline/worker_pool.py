"""Bounded pool of keys for a single explicitly authorized case destination."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from app.config import Settings
from app.destinations import Destination, case_policy
from app.gemini_client import GeminiClient
from app.log import logger
from app.ollama_client import OllamaClient
from app.provider_errors import ProviderOutageError, ProviderRateLimitedError, ProviderUnavailableError

_DEFAULT_COOLDOWN_SECONDS = 45.0
_MIN_COOLDOWN_SECONDS = 5.0
_MAX_COOLDOWN_SECONDS = 300.0

# Both `OllamaClient` and `GeminiClient` embed a parsed `Retry-After` value
# into their `ProviderRateLimitedError` message text as `Retry-After=<val>`
# when the response header was present (see each module's `_post_with_retry`)
# -- neither exception class carries it as a structured attribute (a
# deliberate Segment 19/20 choice -- see PROJECT_STATE.md -- since
# `provider_errors.py` is outside both of those segments' file lists, and
# is outside this one too). Opportunistically parsed back out here rather
# than guessed at.
_RETRY_AFTER_RE = re.compile(r"Retry-After=(\S+)")

_HEALTH_CHECK_MAX_WORKERS = 8


@dataclass
class _Slot:
    """One worker-pool slot: one backend client instance (an Ollama-Cloud-
    flavored `OllamaClient` or a `GeminiClient`) plus its own cooldown
    state. `label` is purely cosmetic (logs, and the `_provider_used` tag
    Segment 23 reads) -- never derived from or containing the slot's API
    key."""

    client: Any
    label: str
    cooldown_until: float = field(default=0.0)
    failed: bool = False


def _build_ollama_cloud_slots(settings: Settings) -> list[_Slot]:
    """One `OllamaClient` slot per entry in `settings.ollama_cloud_api_keys`
    -- count is whatever `len()` of that list is *today*, never a literal
    here. Each slot points at `settings.ollama_cloud_host` with that one
    key's Bearer auth (Segment 19)."""
    slots: list[_Slot] = []
    for index, api_key in enumerate(settings.ollama_cloud_api_keys):
        label = f"ollama-cloud-{index}"
        client = OllamaClient(
            settings,
            host_override=settings.ollama_cloud_host,
            api_key=api_key,
            label=label,
        )
        slots.append(_Slot(client=client, label=label))
    return slots


def _build_gemini_slots(settings: Settings) -> list[_Slot]:
    """One `GeminiClient` slot per entry in `settings.google_api_keys` --
    same "count follows the list" rule as the Ollama Cloud side. Each slot
    gets its own key plus the shared `settings.gemini_model`/
    `settings.gemini_timeout_seconds` (Segment 20's constructor takes
    plain values, not a `Settings` object -- see PROJECT_STATE.md's
    Segment 20 handoff notes for why)."""
    slots: list[_Slot] = []
    for index, api_key in enumerate(settings.google_api_keys):
        label = f"gemini-{index}"
        client = GeminiClient(
            api_key=api_key,
            model=settings.gemini_model,
            timeout_seconds=settings.gemini_timeout_seconds,
            label=label,
        )
        slots.append(_Slot(client=client, label=label))
    return slots


def _cooldown_seconds_for(exc: Exception) -> float:
    """Pick a cooldown duration for a slot that just raised
    `ProviderRateLimitedError`/`ProviderUnavailableError`: try to recover a
    `Retry-After` value the raising client embedded in its message text,
    clamped to a sane range; otherwise fall back to a fixed default.
    Never raises -- a malformed/missing value just means "use the
    default," not a crash."""
    match = _RETRY_AFTER_RE.search(str(exc))
    if match:
        try:
            seconds = float(match.group(1))
        except ValueError:
            return _DEFAULT_COOLDOWN_SECONDS
        return max(_MIN_COOLDOWN_SECONDS, min(seconds, _MAX_COOLDOWN_SECONDS))
    return _DEFAULT_COOLDOWN_SECONDS


class MultiProviderClient:
    """Multiple keys may retry within one recipient; capacity waits have a deadline."""

    def __init__(self, settings: Settings, destination: Destination) -> None:
        policy = case_policy(settings, destination)
        if policy.destination == "local":
            raise ValueError("Select a commercial destination for this adapter")
        slots = (_build_ollama_cloud_slots(settings) if destination == "ollama-cloud" else _build_gemini_slots(settings))

        if settings.worker_pool_max_slots is not None:
            # The one place a slot count is ever clamped by a config
            # value rather than purely `len(...)` -- and even here, the
            # *source* counts above are still `len()` reads; this only
            # trims the combined result. Guard against a negative cap
            # (e.g. a stray `WORKER_POOL_MAX_SLOTS=-1`) meaning something
            # other than "zero slots."
            cap = max(0, settings.worker_pool_max_slots)
            slots = slots[:cap]

        self._slots: list[_Slot] = slots
        self._available = threading.Condition()
        self._borrowed: set[int] = set()
        self.cancelled = threading.Event()
        self._timeout = (settings.ollama_timeout_seconds if destination == "ollama-cloud"
                         else settings.gemini_timeout_seconds)

        ollama_cloud_count = sum(1 for s in self._slots if s.label.startswith("ollama-cloud-"))
        gemini_count = sum(1 for s in self._slots if s.label.startswith("gemini-"))
        logger.info(
            "worker pool built with %d slot(s) (%d ollama-cloud + %d gemini)%s",
            len(self._slots),
            ollama_cloud_count,
            gemini_count,
            " -- capped by WORKER_POOL_MAX_SLOTS" if settings.worker_pool_max_slots is not None else "",
        )

    @property
    def slot_count(self) -> int:
        """Number of slots actually built (post-cap). Segment 22 sizes
        `ollama_max_concurrency` off this directly, so this must reflect
        reality, not the pre-cap total."""
        return len(self._slots)

    # ------------------------------------------------------------------
    # Public API -- matches the Provider contract (PLAN_v1_5.md §4)
    # exactly, so this class drops into `run_fast_pass`/`run_detailed_pass`
    # `client:` parameter with zero changes to either pass engine.
    # ------------------------------------------------------------------

    def generate_text(
        self,
        system: str,
        prompt: str,
        json_mode: bool = True,
        model: str | None = None,
    ) -> dict | str:
        """Use the slot's model pinned by the authorized case settings."""
        return self._call_with_retry(lambda client: client.generate_text(system, prompt, json_mode=json_mode))

    def generate_vision(
        self,
        system: str,
        prompt: str,
        images_b64: list[str],
        json_mode: bool = True,
        model: str | None = None,
    ) -> dict | str:
        """Same `model`-is-ignored posture as `generate_text` -- see module
        docstring."""
        return self._call_with_retry(
            lambda client: client.generate_vision(system, prompt, images_b64, json_mode=json_mode)
        )

    def health_check(self) -> bool:
        """`True` if at least one configured slot is reachable, `False` if
        every slot fails its own `health_check()` (which itself never
        raises) or there are zero slots. This is a pool-level "is there
        *any* usable backend right now" probe, not a per-slot report --
        the plan doesn't specify exact pool-level `health_check` semantics
        beyond matching the three-method Provider shape, so this is a
        straightforward design choice, not a spec requirement. Short-
        circuits on the first healthy slot rather than checking all of
        them."""
        return any(self._safe_health_check(slot) for slot in self._slots)

    @staticmethod
    def _safe_health_check(slot: _Slot) -> bool:
        try:
            return bool(slot.client.health_check())
        except Exception as exc:  # noqa: BLE001 - defensive; client contracts say this never raises
            logger.debug("worker-pool slot '%s' health_check raised unexpectedly: %s", slot.label, exc)
            return False

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _call_with_retry(self, invoke: Callable[[Any], dict | str]) -> dict | str:
        tried: set[int] = set()
        deadline = time.monotonic() + self._timeout
        last_error = None
        while len(tried) < self.slot_count:
            with self._available:
                while True:
                    if self.cancelled.is_set():
                        raise RuntimeError("Provider wait cancelled")
                    now = time.monotonic()
                    if not self._borrowed and all(slot.failed and slot.cooldown_until > now for slot in self._slots):
                        raise ProviderOutageError("All authorized provider slots failed and are cooling")
                    if now >= deadline:
                        raise TimeoutError("Timed out waiting for an available provider slot")
                    index = next((i for i, slot in enumerate(self._slots)
                                  if i not in tried and i not in self._borrowed and slot.cooldown_until <= now), None)
                    if index is not None:
                        self._borrowed.add(index)
                        break
                    self._available.wait(min(0.1, deadline - now))
            slot = self._slots[index]
            cooldown = 0.0
            failed = False
            try:
                return invoke(slot.client)
            except (ProviderRateLimitedError, ProviderUnavailableError, ProviderOutageError) as exc:
                tried.add(index)
                last_error = exc
                failed = True
                cooldown = _cooldown_seconds_for(exc)
                logger.warning("Provider slot unavailable; cooldown %.0f seconds", cooldown)
            finally:
                with self._available:
                    self._borrowed.remove(index)
                    slot.cooldown_until = time.monotonic() + cooldown
                    slot.failed = failed
                    self._available.notify_all()
        raise ProviderOutageError("All authorized provider slots failed for this request") from last_error


def build_client(settings: Settings, destination: Destination = "local") -> OllamaClient | MultiProviderClient:
    policy = case_policy(settings, destination)
    if policy.destination == "local":
        return OllamaClient(settings)
    return MultiProviderClient(settings, destination)
