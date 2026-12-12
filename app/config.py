"""Desktop settings loaded from the process environment and an optional .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - normal installs use python-dotenv
    def load_dotenv(*_args: object, **_kwargs: object) -> bool:
        """Keep local CLI tools usable if the optional .env helper is absent."""
        return False

from app.destinations import OLLAMA_CLOUD, local_origin, model_name


def _integer(name: str, default: int | None, *, optional: bool = False) -> int | None:
    value = os.getenv(name)
    if value is None or (optional and not value.strip()):
        return default
    try:
        return int(value)
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None


def _keys(name: str) -> list[str]:
    return list(dict.fromkeys(key.strip() for key in os.getenv(name, "").split(",") if key.strip()))


@dataclass
class Settings:
    """Runtime configuration for the whole app. See PLAN.md §4 for the
    authoritative list of env vars this mirrors."""

    ollama_host: str
    ollama_model: str
    ollama_fast_model: str | None
    ollama_detailed_model: str | None
    ollama_timeout_seconds: int
    ollama_max_concurrency: int

    app_data_dir: str
    max_archive_depth: int
    max_archive_total_mb: int
    max_file_read_mb: int

    app_port: int

    # Windows portable-device staging. Empty uses {APP_DATA_DIR}/tmp.
    portable_stage_dir: str | None = None
    portable_stage_batch_gib: int = 5

    # Each key authorizes availability of one explicitly selectable destination.
    ollama_cloud_host: str = "https://ollama.com"
    ollama_cloud_api_keys: list[str] = field(default_factory=list, repr=False)
    gemini_model: str = "gemini-flash-latest"
    gemini_timeout_seconds: int = 120
    google_api_keys: list[str] = field(default_factory=list, repr=False)
    # Optional hard cap on total slots (Ollama Cloud + Gemini combined).
    # None = uncapped. This is the only place a slot COUNT is ever capped
    # by a literal anywhere in v1.5 -- slot counts themselves are always
    # len(ollama_cloud_api_keys) + len(google_api_keys).
    worker_pool_max_slots: int | None = None
    max_active_cases: int = 4
    max_case_copy_mb: int = 5120

    def __post_init__(self) -> None:
        for name in ("ollama_timeout_seconds", "gemini_timeout_seconds", "ollama_max_concurrency",
                     "max_archive_total_mb", "max_file_read_mb", "portable_stage_batch_gib", "max_case_copy_mb"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name.upper()} must be positive")
        if not 1 <= self.app_port <= 65535:
            raise ValueError("APP_PORT must be between 1 and 65535")
        if not 1 <= self.max_active_cases <= 16:
            raise ValueError("APP_MAX_ACTIVE_CASES must be between 1 and 16")
        if self.max_archive_depth < 0:
            raise ValueError("MAX_ARCHIVE_DEPTH must be nonnegative")
        if self.worker_pool_max_slots is not None and self.worker_pool_max_slots < 0:
            raise ValueError("WORKER_POOL_MAX_SLOTS must be nonnegative")
        if not self.app_data_dir.strip():
            raise ValueError("APP_DATA_DIR must be a nonempty directory")
        self.ollama_host = local_origin(self.ollama_host)
        if self.ollama_cloud_host.rstrip("/") != OLLAMA_CLOUD:
            raise ValueError("OLLAMA_CLOUD_HOST must identify the approved Ollama Cloud origin")
        for name in ("ollama_model", "ollama_fast_model", "ollama_detailed_model", "gemini_model"):
            value = getattr(self, name)
            if value is not None:
                try:
                    model_name(value)
                except ValueError:
                    raise ValueError(f"{name.upper()} must be a valid model name") from None

    @classmethod
    def load(cls, env_file: str | None = ".env") -> Settings:
        """Build a Settings object from environment variables (+ .env file
        if present). Creates `app_data_dir` if it doesn't exist yet.

        Args:
            env_file: path to a dotenv file to load before reading
                os.environ. Pass None to skip dotenv loading entirely
                (useful in tests that set os.environ directly).

        Returns:
            A populated Settings instance.
        """
        if env_file is not None and os.path.exists(env_file):
            load_dotenv(env_file, override=False)


        settings = cls(
            ollama_host=os.getenv("OLLAMA_HOST", "http://localhost:11434"),
            ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2-vision"),
            ollama_fast_model=os.getenv("OLLAMA_FAST_MODEL") or None,
            ollama_detailed_model=os.getenv("OLLAMA_DETAILED_MODEL") or None,
            ollama_timeout_seconds=_integer("OLLAMA_TIMEOUT_SECONDS", 120),
            ollama_max_concurrency=_integer("OLLAMA_MAX_CONCURRENCY", 2),
            app_data_dir=os.getenv("APP_DATA_DIR", "./data"),
            max_archive_depth=_integer("MAX_ARCHIVE_DEPTH", 3),
            max_archive_total_mb=_integer("MAX_ARCHIVE_TOTAL_MB", 2000),
            max_file_read_mb=_integer("MAX_FILE_READ_MB", 25),
            app_port=_integer("APP_PORT", 8731),
            max_active_cases=_integer("APP_MAX_ACTIVE_CASES", 4),
            max_case_copy_mb=_integer("MAX_CASE_COPY_MB", 5120),
            portable_stage_dir=os.getenv("PORTABLE_STAGE_DIR") or None,
            portable_stage_batch_gib=_integer("PORTABLE_STAGE_BATCH_GIB", 5),
            ollama_cloud_host=os.getenv("OLLAMA_CLOUD_HOST", "https://ollama.com"),
            ollama_cloud_api_keys=_keys("OLLAMA_API_KEYS"),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-flash-latest"),
            gemini_timeout_seconds=_integer("GEMINI_TIMEOUT_SECONDS", 120),
            google_api_keys=_keys("GOOGLE_API_KEYS"),
            worker_pool_max_slots=_integer("WORKER_POOL_MAX_SLOTS", None, optional=True),
        )
        os.makedirs(settings.app_data_dir, exist_ok=True)
        return settings


_settings: Settings | None = None


def get_settings() -> Settings:
    """Process-wide Settings singleton, lazily built on first call.

    Most modules should just call this. Segments/tests that need an
    isolated or overridden config should construct `Settings.load(...)` or
    `Settings(...)` directly instead of going through the singleton.
    """
    global _settings
    if _settings is None:
        _settings = Settings.load()
    return _settings
