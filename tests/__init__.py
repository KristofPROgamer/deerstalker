"""Process-wide isolation for imports performed by unittest discovery.

The desktop modules initialize settings, a file logger and the default store
at import time. Set the test profile before test modules import application
code. Keep the directory alive until interpreter shutdown on Windows.
"""

import atexit
import logging
import os
import tempfile
from pathlib import Path

_runtime = tempfile.TemporaryDirectory(prefix="deerstalker-tests-")
for _name in tuple(os.environ):
    if _name.startswith(("OLLAMA_", "GEMINI_", "PORTABLE_", "MAX_ARCHIVE_")) or _name in {
        "APP_PORT", "APP_MAX_ACTIVE_CASES", "GOOGLE_API_KEYS", "WORKER_POOL_MAX_SLOTS", "MAX_FILE_READ_MB", "MAX_CASE_COPY_MB"
    }:
        del os.environ[_name]
os.environ.update(
    APP_DATA_DIR=_runtime.name,
    PORTABLE_STAGE_DIR=str(Path(_runtime.name) / "staging"),
    PYTHON_DOTENV_DISABLED="1",
    OLLAMA_HOST="http://127.0.0.1:11434",
    NO_PROXY="localhost,127.0.0.1",
)


@atexit.register
def _close_test_store():
    # Windows refuses to remove the directory while its log is open.
    for handler in list(logging.getLogger("deerstalker").handlers):
        if isinstance(handler, logging.FileHandler):
            handler.close()
            logging.getLogger("deerstalker").removeHandler(handler)
    _runtime.cleanup()
