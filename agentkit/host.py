"""Private subprocess used by the notebooks. Only the kernel owns its input pipe."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
from contextlib import ExitStack, contextmanager

from .services import Router, Worker
from .wire import Peer, serve


_NGROK_PACKAGE = "https://ngrok-agent.s3.amazonaws.com/pool/main/n/ngrok/ngrok_3.39.17-0_amd64.deb"
_PACKAGE_SHA = "42c314cc8f64977496f4100fa0f756e2a8c4bdff883963dcf3317d17de460623"
_BINARY_SHA = "b7afee3e2ef4bb4bbb8c5ee50e32e9a8a225bdee8174f9a78eedcfacd0b19fe3"


def _ngrok_binary(root):
    import requests

    binary = root / "ngrok"
    if binary.exists():
        if binary.is_symlink() or hashlib.sha256(binary.read_bytes()).hexdigest() != _BINARY_SHA:
            raise RuntimeError("The ngrok binary differs from the verified release")
        return binary
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        package = Path(tmp, "ngrok.deb")
        with requests.get(_NGROK_PACKAGE, stream=True, timeout=(15, 60)) as response:
            response.raise_for_status()
            raw = response.raw.read(10 * 1024**2)
        if hashlib.sha256(raw).hexdigest() != _PACKAGE_SHA:
            raise RuntimeError("ngrok package integrity check failed")
        package.write_bytes(raw)
        # Extract a single package privately without root, dpkg installation or hooks.
        subprocess.run(["dpkg-deb", "--extract", str(package), tmp], check=True, timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        extracted = Path(tmp, "usr/local/bin/ngrok")
        if hashlib.sha256(extracted.read_bytes()).hexdigest() != _BINARY_SHA:
            raise RuntimeError("ngrok binary integrity check failed")
        extracted.chmod(0o700)
        extracted.replace(binary)
    return binary


@contextmanager
def _tunnel(root, port, token, domain):
    from pyngrok import conf, ngrok

    if not token or len(token) > 1024 or any(c.isspace() for c in token):
        raise ValueError("Invalid ngrok token")
    if domain and not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,250}[a-z0-9]", domain):
        raise ValueError("Enter a hostname without a scheme")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        admin_port = sock.getsockname()[1]
    config = root / "ngrok.yml"
    config.write_text(f'version: "2"\nweb_addr: 127.0.0.1:{admin_port}\n', encoding="utf-8")
    cfg = conf.PyngrokConfig(ngrok_path=str(_ngrok_binary(root)), config_path=str(config),
                             config_version="2", max_logs=5, startup_timeout=30, request_timeout=15)
    # Pass the token only through the tunnel child's environment, never a
    # command-line argument, config file, notebook output or Ollama process.
    cfg.auth_token = None
    options = dict(schemes=["https"], inspect=False)
    if domain:
        options["domain"] = domain
    try:
        os.environ["NGROK_AUTHTOKEN"] = token
        try:
            active = ngrok.connect(f"http://127.0.0.1:{port}", "http", pyngrok_config=cfg, **options)
        finally:
            os.environ.pop("NGROK_AUTHTOKEN", None)
        if not active.public_url.startswith("https://"):
            raise RuntimeError("Missing authenticated HTTPS endpoint")
        yield active.public_url
    finally:
        ngrok.kill(pyngrok_config=cfg)


class NotebookHost:
    """One runtime owns one service and only its own tunnel and model processes."""
    def __init__(self, root, role, name):
        self.root = Path(root)
        self.peer = Peer(role, name)
        self.service = self.engine = self.url = None
        self.resources = ExitStack()

    def prepare(self, codes, progress):
        if self.service is not None:
            raise RuntimeError("Service is already running")
        if self.peer.role == "worker":
            from .engine import OllamaEngine
            self.engine = OllamaEngine(self.root)
            self.resources.callback(self.engine.close)
            self.engine.start(progress)
            self.service = Worker(self.peer, self.engine)
        else:
            progress("Checking the worker invitations")
            self.service = Router(self.peer, codes)
        self.resources.callback(self.service.close)
        workers = self.status()
        if self.peer.role == "router":
            self._report_pairing(progress, len(workers), len(codes))
        return workers

    @staticmethod
    def _report_pairing(progress, paired, requested):
        if paired < requested:
            progress(f"Paired {paired} of {requested} workers. Check the missing tunnels, then "
                     "use Add or replace workers with fresh invitations for the missing workers.")

    def open(self, token, domain):
        if self.service is None or self.url is not None:
            raise RuntimeError("Check the session state")
        with ExitStack() as staged:
            listener = serve(self.peer, self.service)
            staged.callback(listener.close)
            url = staged.enter_context(_tunnel(self.root, listener.port, token, domain))
            self.resources.enter_context(staged.pop_all())
            self.url = url

    def status(self):
        if self.peer.role == "worker":
            row = self.service({"op": "health"})
            if not row.get("ready"):
                row = {"name": self.peer.name, "ready": False}
            workers = [row]
        else:
            # Notebook status and invitation checks cannot mint or renew desktop access.
            workers = self.service.status()
        fields = ("name", "ready", "gpu", "model", "digest", "vision", "busy", "context")
        return [{k: row[k] for k in fields if k in row} for row in workers]

    def command(self, data, progress):
        op = data["op"]
        if op == "prepare":
            return dict(workers=self.prepare(data.get("codes", []), progress))
        if op == "open":
            self.open(data["token"], data.get("domain", ""))
            return {}
        if op == "add" and self.peer.role == "router":
            paired = self.service.add_codes(data["codes"])
            self._report_pairing(progress, len(paired), len(data["codes"]))
            return dict(workers=self.status())
        if op == "status":
            return dict(workers=self.status())
        if op == "invite":
            if not self.url:
                raise RuntimeError("Open the tunnel first")
            workers = self.status()
            if not any(w.get("ready") for w in workers):
                raise RuntimeError("No compatible workers are ready")
            return dict(code=self.peer.invite(self.url))
        raise ValueError("Unknown notebook operation")

    def close(self):
        self.peer.revoke()
        self.resources.close()
        self.url = self.service = self.engine = None


def main():
    # Tunnel library logging can include URL and connection diagnostics.
    logging.disable(logging.CRITICAL)
    host = NotebookHost(Path.cwd(), sys.argv[1], sys.argv[2])

    def send(**data):
        print(json.dumps(data), flush=True)

    def progress(step):
        send(progress=step)

    try:
        for line in sys.stdin:
            msg = json.loads(line)
            if msg.get("op") == "stop":
                break
            try:
                reply = host.command(msg, progress)
                send(ok=True, **reply)
                del reply
            except Exception as exc:
                # Exceptions from third-party libraries can contain secrets.
                # Only expose a stage and generic type to the kernel.
                send(ok=False, error=type(exc).__name__)
            finally:
                del msg, line
    finally:
        host.close()


if __name__ == "__main__":
    main()
