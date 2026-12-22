"""Case-scoped inference destinations and direct, redirect-free HTTP transport."""
from __future__ import annotations

import ipaddress
import re
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

import requests

if TYPE_CHECKING:
    from app.config import Settings

Destination = Literal["local", "ollama-cloud", "gemini", "agents", "hybrid"]
AGENT_DESTINATIONS = frozenset({"agents", "hybrid"})
OLLAMA_CLOUD = "https://ollama.com"
GEMINI = "https://generativelanguage.googleapis.com"


def local_origin(value: str) -> str:
    """Only numeric loopback or localhost; resolve localhost without DNS."""
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        address = ipaddress.ip_address("127.0.0.1" if host == "localhost" else host)
        port = parts.port
        if (not address.is_loopback or "%" in host or parts.scheme not in {"http", "https"}
                or parts.username is not None or parts.password is not None or parts.path not in ("", "/")
                or parts.query or parts.fragment or port == 0):
            raise ValueError
        host = f"[{address}]" if address.version == 6 else str(address)
        return f"{parts.scheme}://{host}" + (f":{port}" if port else "")
    except (ValueError, TypeError):
        raise ValueError("OLLAMA_HOST must be an HTTP(S) loopback origin") from None


def model_name(value: str, *, local: bool = False) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]*", value) or ".." in value or "//" in value:
        raise ValueError("Invalid inference model name")
    if local and ("cloud" in re.split(r"[/.:_-]", value.lower()) or "/" in value and "." in value.split("/")[0]):
        raise ValueError("Local-only cases require a local Ollama model")
    return value


@dataclass(frozen=True)
class CasePolicy:
    destination: Destination
    recipient: str
    fast_model: str
    detailed_model: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def case_policy(settings: Settings, destination: Destination = "local") -> CasePolicy:
    if destination == "local":
        return CasePolicy("local", local_origin(settings.ollama_host),
                          model_name(settings.ollama_fast_model or settings.ollama_model, local=True),
                          model_name(settings.ollama_detailed_model or settings.ollama_model, local=True))
    if destination == "ollama-cloud" and settings.ollama_cloud_api_keys and settings.worker_pool_max_slots != 0:
        if settings.ollama_cloud_host.rstrip("/") != OLLAMA_CLOUD:
            raise ValueError("OLLAMA_CLOUD_HOST must identify the approved Ollama Cloud origin")
        model = model_name(settings.ollama_model)
        return CasePolicy(destination, OLLAMA_CLOUD, model, model)
    if destination == "gemini" and settings.google_api_keys and settings.worker_pool_max_slots != 0:
        model = model_name(settings.gemini_model)
        return CasePolicy(destination, GEMINI, model, model)
    raise ValueError("This inference destination is unavailable")


def request_direct(method: str, origin: str, path: str, **kwargs) -> requests.Response:
    """Use only the admitted origin, including on each adapter retry."""
    if origin not in {OLLAMA_CLOUD, GEMINI} and local_origin(origin) != origin:
        raise ValueError("Invalid inference origin")
    if not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path:
        raise ValueError("Invalid inference route")
    with requests.Session() as session:
        session.trust_env = False
        response = session.request(method, origin + path, allow_redirects=False, **kwargs)
    if 300 <= response.status_code < 400:
        raise ValueError("Inference destination returned a redirect")
    return response
