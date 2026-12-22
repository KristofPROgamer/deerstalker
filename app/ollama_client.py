"""Generate text and vision replies through an authorized Ollama recipient.

Local dispatch verifies the installed tag and capability before sending evidence.
The generation envelope supplies the reported model name. The tag list supplies
a separate digest observation that describes the model registry before dispatch.

Connection errors and transient server failures share a three-attempt budget.
Exhaustion stops further requests in a local case. A commercial credential slot
instead reports failure to its pool, which may try another authorized slot.
"""

from __future__ import annotations

from app.provider_reply import AdapterReply, reported_identifier

import json
import time
from typing import Any

import requests

from app.destinations import OLLAMA_CLOUD, local_origin, model_name, request_direct
from app.config import Settings, get_settings
from app.log import logger
from app.provider_errors import ProviderOutageError, ProviderRateLimitedError, ProviderUnavailableError

_MAX_ATTEMPTS = 3
_BACKOFF_BASE_SECONDS = 1.0
_HEALTH_CHECK_TIMEOUT_SECONDS = 5

# Transient server-side error responses -- the backend responded, but with
# a status that usually means "try again," not "something about this
# request is wrong" (that's the other 4xx codes, which stay unretried).
# Ollama Cloud and local Ollama both surface these under real load; not
# retrying them wastes a worker-pool slot's fallback capacity on exactly
# the kind of blip the pool exists to absorb. See module docstring's
# "Real-world addition" paragraph.
_RETRYABLE_SERVER_ERROR_STATUS_CODES = frozenset({500, 502, 503, 504})


class OllamaUnavailableError(ProviderOutageError):
    """The local Ollama recipient is unavailable after bounded retries."""


def _explicit_tag(model: str) -> str:
    return model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"


class OllamaClient:
    """Thin wrapper around Ollama's `/api/generate` HTTP endpoint."""

    def __init__(
        self,
        settings: Settings,
        *,
        host_override: str | None = None,
        api_key: str | None = None,
        label: str = "ollama-local",
        hybrid_digests: dict[str, str] | None = None,
    ) -> None:
        """`host_override`/`api_key`/`label` are all optional and default
        to plain local-Ollama behavior (no override host, no auth header,
        label purely cosmetic for logs). Set all three to point this same
        client at one Ollama Cloud slot: `host_override=settings
        .ollama_cloud_host`, `api_key=<one entry from settings
        .ollama_cloud_api_keys>`, `label=<something identifying that
        slot>`."""
        self._settings = settings
        self._local = api_key is None
        self._base_url = (local_origin(host_override or settings.ollama_host) if self._local
                          else (host_override or settings.ollama_cloud_host).rstrip("/"))
        if not self._local and self._base_url != OLLAMA_CLOUD:
            raise ValueError("Unapproved Ollama Cloud recipient")
        self._api_key = api_key
        self._label = label
        self._hybrid_digests = hybrid_digests

    def _headers(self) -> dict[str, str]:
        """`Authorization: Bearer {api_key}` on every request (generate
        calls and `health_check`) when this instance has an `api_key` --
        i.e. an Ollama Cloud slot. Local Ollama (no `api_key`, the
        default) sends no auth header, identical to pre-v1.5 behavior."""
        if self._api_key:
            return {"Authorization": f"Bearer {self._api_key}"}
        return {}

    # ----------------------------------------------------------------
    # Public API
    # ----------------------------------------------------------------

    def generate_text(
        self,
        system: str,
        prompt: str,
        json_mode: bool = True,
        model: str | None = None,
    ) -> dict | str:
        """Text-only generation. Returns a parsed `dict` when
        `json_mode=True` (or `{"_parse_error": True, "raw": <text>}` if the
        model's output couldn't be parsed as JSON), otherwise the raw
        response `str`.

        `model` overrides the model used for this one call; if omitted,
        falls back to `settings.ollama_model`. Picking between
        `settings.ollama_fast_model` / `settings.ollama_detailed_model` /
        the base model is the caller's job (Segment 8/9), not this
        client's — this method has no opinion on fast vs. detailed.
        """
        return self._generate(system=system, prompt=prompt, images_b64=None, json_mode=json_mode, model=model)

    def generate_vision(
        self,
        system: str,
        prompt: str,
        images_b64: list[str],
        json_mode: bool = True,
        model: str | None = None,
    ) -> dict | str:
        """Same as `generate_text`, plus one or more images. `images_b64`
        entries must be raw base64 (no `data:image/...;base64,` prefix) —
        the same shape `ContentPayload.images_b64` already stores them in.
        """
        return self._generate(system=system, prompt=prompt, images_b64=images_b64, json_mode=json_mode, model=model)

    def health_check(self) -> bool:
        """Lightweight reachability probe — `GET /api/tags`. Returns
        `True`/`False`, never raises, and uses a short fixed timeout
        (independent of `OLLAMA_TIMEOUT_SECONDS`, which governs generation
        calls) so a dead host doesn't stall a startup check."""
        try:
            response = request_direct(
                "GET", self._base_url, "/api/tags",
                timeout=_HEALTH_CHECK_TIMEOUT_SECONDS,
                headers=self._headers(),
            )
            response.raise_for_status()
            if self._local:
                for model in {self._settings.ollama_fast_model or self._settings.ollama_model,
                              self._settings.ollama_detailed_model or self._settings.ollama_model}:
                    self._installed_model(model, response.json())
            return True
        except (ValueError, requests.exceptions.RequestException) as exc:
            logger.debug("ollama health_check failed: %s", exc)
            return False

    # ----------------------------------------------------------------
    # Internals
    # ----------------------------------------------------------------

    def _installed_model(self, model: str, tags: dict) -> dict:
        model_name(model, local=True)
        requested = _explicit_tag(model)
        for entry in tags.get("models", []):
            if entry.get("name") in {model, requested}:
                if entry.get("remote_model") or entry.get("remote_host") or not entry.get("digest"):
                    break
                return entry
        raise ValueError(f"Ollama requires an installed local model: {model}")

    def _check_dispatch(self, model: str, vision: bool) -> tuple[str, str] | None:
        model_name(model, local=self._local)
        if not self._local:
            return None
        timeout = min(self._settings.ollama_timeout_seconds, _HEALTH_CHECK_TIMEOUT_SECONDS)
        tags = request_direct("GET", self._base_url, "/api/tags", timeout=timeout)
        tags.raise_for_status()
        installed = self._installed_model(model, tags.json())
        show = request_direct("POST", self._base_url, "/api/show", json={"model": model}, timeout=timeout)
        show.raise_for_status()
        spec = show.json()
        if spec.get("remote_model") or spec.get("remote_host") or not spec.get("model_info"):
            raise ValueError(f"Ollama cannot verify local weights for {model}")
        required = "vision" if vision else "completion"
        if required not in spec.get("capabilities", []):
            raise ValueError(f"Ollama model {model} lacks the required {required} capability")
        return installed["name"], installed["digest"]

    def _generate(
        self,
        *,
        system: str,
        prompt: str,
        images_b64: list[str] | None,
        json_mode: bool,
        model: str | None,
    ) -> dict | str:
        payload: dict[str, Any] = {
            "model": model or self._settings.ollama_model,
            "prompt": prompt,
            "system": system,
            "stream": False,
        }
        if images_b64:
            payload["images"] = images_b64
        if json_mode:
            payload["format"] = "json"

        response_body, observation = self._post_with_retry("/api/generate", payload)
        text = response_body.get("response", "")

        if json_mode:
            requested = payload["model"]
            reported = reported_identifier(response_body.get("model"))
            observed_model, observed_digest = observation or (None, None)
            identity = "not_reported"
            if reported:
                identity = "reported"
                if self._local:
                    identity = ("request_consistent" if _explicit_tag(reported) == _explicit_tag(requested)
                                else "mismatch")
            return AdapterReply(
                _parse_json_response(text), provider=self._base_url, model=reported or requested,
                requested_model=requested, reported_model=reported, observed_model=observed_model,
                observed_model_digest=observed_digest,
                model_digest_source="ollama_tags_preflight" if observed_digest else None,
                model_identity=identity,
            )
        return text

    def _post_with_retry(self, path: str, payload: dict) -> tuple[dict, tuple[str, str] | None]:
        """Bound retries for preflight and generation together, per authorized recipient."""
        if self._hybrid_digests is not None:
            # Only a definitive failure before sending input may be reassigned.
            try:
                observation = self._check_dispatch(payload["model"], bool(payload.get("images")))
            except requests.RequestException as exc:
                raise ValueError("Hybrid local preflight failed") from exc
            if not observation or self._hybrid_digests.get(payload["model"]) != observation[1]:
                raise ValueError("Hybrid local model differs from the approved digest")
            try:
                response = request_direct("POST", self._base_url, path, json=payload,
                                          timeout=self._settings.ollama_timeout_seconds)
                response.raise_for_status()
                return response.json(), observation
            except (requests.RequestException, ValueError) as exc:
                raise OllamaUnavailableError("Hybrid local reply could not be confirmed") from exc
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            status = None
            try:
                observation = self._check_dispatch(payload["model"], bool(payload.get("images")))
                response = request_direct(
                    "POST", self._base_url, path,
                    json=payload,
                    headers=self._headers(),
                    timeout=self._settings.ollama_timeout_seconds,
                )
                response.raise_for_status()
                return response.json(), observation
            except requests.HTTPError as exc:
                if exc.response is None:
                    raise
                status = exc.response.status_code
                if status == 429:
                    if self._local:
                        raise OllamaUnavailableError("Local Ollama is rate limited", status_code=429) from exc
                    retry_after = exc.response.headers.get("Retry-After")
                    detail = f"; Retry-After={retry_after}" if retry_after else ""
                    raise ProviderRateLimitedError(f"Ollama slot rate limited (HTTP 429){detail}") from exc
                if status not in _RETRYABLE_SERVER_ERROR_STATUS_CODES:
                    raise
                last_error = exc
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
                last_error = exc
            if attempt < _MAX_ATTEMPTS:
                backoff = _BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
                logger.warning("Ollama request failed on attempt %d/%d (HTTP %s); retry in %.2fs",
                               attempt, _MAX_ATTEMPTS, status, backoff)
                time.sleep(backoff)

        message = f"Ollama transport unavailable after {_MAX_ATTEMPTS} attempts"
        if self._local:
            raise OllamaUnavailableError(message, status_code=status) from last_error
        raise ProviderUnavailableError(message) from last_error


# --------------------------------------------------------------------------
# Robust JSON parsing
# --------------------------------------------------------------------------


def _parse_json_response(text: str) -> dict:
    """Best-effort JSON parsing of a model's text response.

    Tries a straight `json.loads()` first (the common case when
    `format: "json"` did its job), then falls back to locating the first
    balanced `{...}` block in case the model wrapped its JSON in prose
    (e.g. "Sure, here's the analysis: {...}"). Never raises — on total
    failure returns `{"_parse_error": True, "raw": text}` so callers can
    detect and handle it (log + skip, mark the file `status="error"`,
    whatever's appropriate) without wrapping every call in a try/except.
    """
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except (json.JSONDecodeError, ValueError):
        pass

    extracted = _extract_first_json_object(stripped)
    if extracted is not None:
        try:
            return json.loads(extracted)
        except (json.JSONDecodeError, ValueError):
            pass

    logger.warning("could not parse JSON from model response (%d chars)", len(text))
    return {"_parse_error": True, "raw": text}


def _extract_first_json_object(text: str) -> str | None:
    """Find the first balanced `{...}` substring in `text`, tracking
    quoted strings (with escape handling) so a `}` inside a string value
    doesn't end the match early. Returns `None` if no balanced object is
    found."""
    start = text.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


# --------------------------------------------------------------------------
# Self-test: `python -m app.ollama_client --ping`
# --------------------------------------------------------------------------


def _run_ping() -> None:
    settings = get_settings()
    client = OllamaClient(settings)
    if client.health_check():
        print(f"OK — Ollama reachable at {settings.ollama_host}")
    else:
        print(f"FAIL — Ollama not reachable at {settings.ollama_host}")
        raise SystemExit(1)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Deerstalker Ollama client utility")
    parser.add_argument("--ping", action="store_true", help="health-check the configured Ollama host")
    args = parser.parse_args()

    if args.ping:
        _run_ping()
    else:
        parser.print_help()
