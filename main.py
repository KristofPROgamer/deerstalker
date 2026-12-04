"""Desktop entry point for Deerstalker.

The FastAPI app stays local to this machine and is served to a pywebview
window. Run ``python main.py`` after installing ``requirements.txt``.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import uvicorn

from app.desktop_session import OwnedDesktop
from app.config import Settings, get_settings
from app.log import logger


_HOST = "127.0.0.1"
_READINESS_TIMEOUT_SECONDS = 15.0
_WINDOW_TITLE = "Deerstalker - Local File Investigation"


_sessions: dict[int, OwnedDesktop] = {}


def start_backend(settings: Settings) -> tuple[uvicorn.Server, threading.Thread]:
    """Bind before starting the server so readiness cannot attach to another process."""
    from app.api import app

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((_HOST, settings.app_port))
        listener.listen()
    except OSError:
        listener.close()
        raise RuntimeError(f"APP_PORT {settings.app_port} is unavailable. Choose a free port in .env.") from None
    session = OwnedDesktop(app, settings.app_port)
    config = uvicorn.Config(session, host=_HOST, port=settings.app_port, log_level="warning",
                            access_log=False, proxy_headers=False)
    server = uvicorn.Server(config)
    def serve() -> None:
        try:
            server.run(sockets=[listener])
        finally:
            listener.close()
            _sessions.pop(settings.app_port, None)
    thread = threading.Thread(target=serve, daemon=True, name="deerstalker-api")
    _sessions[settings.app_port] = session
    thread.start()
    return server, thread


def wait_for_backend(port: int, timeout_seconds: float = _READINESS_TIMEOUT_SECONDS) -> bool:
    session = _sessions.get(port)
    if session is None:
        return False
    deadline = time.monotonic() + timeout_seconds
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(f"http://{_HOST}:{port}/api/health",
                                     headers={"Authorization": "Bearer " + session.token})
    while time.monotonic() < deadline:
        if _sessions.get(port) is not session:
            return False
        try:
            with opener.open(request, timeout=1.0) as response:
                return response.status == 200 and response.read(64) == b'{"ready":true}'
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.1)
    return False


def stop_backend(server: uvicorn.Server, thread: threading.Thread) -> None:
    """Release the session socket only after active jobs and their store writes drain."""
    server.should_exit = True
    thread.join()


def start_local_ollama(settings: Settings) -> None:
    """Start an installed daemon on the configured loopback port if it is offline."""
    endpoint = urlsplit(settings.ollama_host)
    if endpoint.scheme != "http":
        return
    try:
        with socket.create_connection((endpoint.hostname, endpoint.port or 80), timeout=.4):
            return
    except OSError:
        pass
    binary = shutil.which("ollama.exe")
    if binary is None:
        return
    env = dict(os.environ, OLLAMA_HOST=settings.ollama_host, OLLAMA_NO_CLOUD="1")
    for secret in ("GOOGLE_API_KEYS", "OLLAMA_API_KEYS"):
        env.pop(secret, None)
    try:
        subprocess.Popen([binary, "serve"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        logger.warning("Local Ollama could not be started")


def run() -> None:
    """Start the local service, show the desktop window, and clean up."""
    try:
        import webview
    except ImportError as exc:  # pragma: no cover - installation issue
        raise RuntimeError("pywebview is required. Run: python -m pip install -r requirements.txt") from exc

    settings = get_settings()
    server, thread = start_backend(settings)
    if not wait_for_backend(settings.app_port):
        stop_backend(server, thread)
        raise RuntimeError(
            f"Deerstalker could not start its local server on port {settings.app_port}. "
            "Choose a free APP_PORT in .env and try again."
        )

    def on_window_closed(*_args: object) -> None:
        server.should_exit = True

    try:
        window = webview.create_window(
            _WINDOW_TITLE,
            f"http://{_HOST}:{settings.app_port}/cases.html#session={_sessions[settings.app_port].token}",
            min_size=(900, 650),
        )
        window.events.closed += on_window_closed
        webview.start()
    finally:
        stop_backend(server, thread)
        logger.info("Deerstalker desktop shell closed")


if __name__ == "__main__":
    if "--start-ollama" in sys.argv:
        start_local_ollama(get_settings())
    run()
